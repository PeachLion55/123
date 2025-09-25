# app/auth.py
import os
from datetime import datetime, timedelta, date
from typing import Optional

from fastapi import Depends, HTTPException, status, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from passlib.context import CryptContext
from jose import JWTError, jwt
from pydantic import ValidationError
from starlette.middleware.sessions import SessionMiddleware # For UI session management
from dotenv import load_dotenv

from .database import get_db
from .models import User
from .schemas import UserCreate, UserInDB, TokenData

load_dotenv()

# --- Security Configuration ---
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# JWT configuration (if used for API tokens)
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 30))

if not SECRET_KEY:
    raise ValueError("SECRET_KEY environment variable not set. Please set it in your .env file.")

# --- Password Hashing Functions ---
def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

# --- JWT Token Functions (if stateless API endpoints are desired) ---
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def decode_access_token(token: str) -> Optional[TokenData]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
        return token_data
    except (JWTError, ValidationError):
        raise credentials_exception

# --- Database User Functions ---
async def get_user(db: AsyncSession, username: str) -> Optional[User]:
    """Fetch user from database by username."""
    result = await db.execute(select(User).where(User.username == username))
    return result.scalars().first()

async def create_user(db: AsyncSession, user: UserCreate) -> User:
    """Register a new user with hashed password and initial data."""
    hashed_password = get_password_hash(user.password)
    db_user = User(
        username=user.username,
        email=user.email,
        hashed_password=hashed_password,
        nickname=user.username, # Default nickname to username
        last_journal_date=None, # Will be set on first journal
        last_login_xp_date=None # Will be set on first login for XP
        # Default JSONB fields will be handled by model defaults
    )
    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)
    return db_user

async def authenticate_user(db: AsyncSession, username: str, password: str) -> Optional[UserInDB]:
    """Authenticates a user against the database."""
    user = await get_user(db, username)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    # Use UserInDB schema to match existing type hints in FastAPI examples
    # (Although, we can just return User and Pydantic will serialize it based on schema)
    return UserInDB.model_validate(user) 

# --- Session Management for UI (Cookie-based) ---
async def login_user_ui(request: Request, db: AsyncSession, username: str, password: str) -> RedirectResponse:
    """Handles UI login, setting session cookie, and redirecting."""
    user = await authenticate_user(db, username, password)
    if not user:
        # Flash message or add error to session for display on login page
        request.session["message"] = "Invalid username or password."
        request.session["message_type"] = "error"
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    
    request.session["user_id"] = user.id
    request.session["username"] = user.username
    request.session["nickname"] = user.nickname if user.nickname else user.username
    request.session["message"] = f"Welcome back, {request.session['nickname']}!"
    request.session["message_type"] = "success"
    
    # Update last_login_xp_date if it's a new day for daily XP (done in utils now)
    # The actual XP awarding happens when get_current_user_from_session loads the user.
    
    return RedirectResponse(url="/dashboard", status_code=status.HTTP_302_FOUND)

async def logout_user_ui(request: Request) -> RedirectResponse:
    """Handles UI logout by clearing the session."""
    request.session.clear()
    request.session["message"] = "You have been logged out."
    request.session["message_type"] = "info"
    return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

# Dependency to get the current user from session
async def get_current_user_from_session(
    request: Request,
    db: AsyncSession = Depends(get_db)
) -> Optional[User]:
    """Retrieves user from database based on session. Awards daily XP."""
    user_id = request.session.get("user_id")
    if user_id:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalars().first()
        if user:
            # Award daily login XP only once per day (this logic moves from Streamlit initialize_and_load_session_state)
            today = date.today()
            if user.last_login_xp_date is None or user.last_login_xp_date < today:
                from .utils import award_xp_and_update_db # Deferred import to avoid circular dependency
                # We save this date directly *before* award_xp_and_update_db, to prevent multiple awards in one day
                user.last_login_xp_date = today
                # This await and db.commit is essential to ensure the last_login_xp_date update persists
                # even if other parts of award_xp_and_update_db have more complex interactions.
                db.add(user) 
                await db.commit()
                await db.refresh(user) # Refresh to ensure `user.last_login_xp_date` is the latest in current object.
                
                # award_xp_and_update_db is responsible for appending to xp_log_json and updating other XP metrics
                await award_xp_and_update_db(db, user, 10, "Daily Login Bonus")
                # Storing notification in session for display in template
                request.session["notification"] = "Daily Login Bonus! +10 XP!"
                request.session["notification_type"] = "success"
                
            return user
    return None

# Placeholder for password reset logic (needs external email service usually)
async def request_password_reset(db: AsyncSession, email: EmailStr):
    user_result = await db.execute(select(User).where(User.email == email))
    user = user_result.scalars().first()
    if not user:
        # Important: Don't reveal if user doesn't exist to prevent enumeration attacks
        return True # Return true even if user not found to not expose email existence
    
    # In a real app: generate a unique token, save it to DB (with expiration), and email it
    # For now, just a placeholder success
    print(f"Password reset requested for {email}. (No actual email sent in this mock).")
    return True

async def reset_password(db: AsyncSession, token: str, new_password: str):
    # In a real app: Validate token, find user by token, hash new password, update user
    # For now, assume a mock token and change for a specific user.
    # This is HIGHLY INSECURE and purely illustrative for project structure.
    # DO NOT USE THIS IN PRODUCTION.
    if token == "mock_reset_token":
        user_result = await db.execute(select(User).where(User.username == "testuser"))
        user = user_result.scalars().first()
        if user:
            user.hashed_password = get_password_hash(new_password)
            db.add(user)
            await db.commit()
            await db.refresh(user)
            return True
    return False

# Middleware setup for main.py (added in main.py)
# from starlette.middleware.sessions import SessionMiddleware
# app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY"))