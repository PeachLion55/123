# app/app.py
import os
import datetime as dt
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, Depends, status, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware # For server-side session management

from dotenv import load_dotenv

# --- Internal Imports ---
from .database import init_db, get_db
from .models import User # Required for User type hinting in dependencies
from .schemas import UserCreate # For user registration validation
from .auth import (
    login_user_ui, logout_user_ui, create_user as auth_create_user,
    get_user, get_current_user_from_session, # `get_current_user_from_session` includes daily XP logic
    get_password_hash # Used in password reset forms if needed for direct hash verification (not currently used)
)
from .utils import image_to_base_64, award_xp_and_update_db # Directly used in root/dashboard routes
from .utils import get_active_market_sessions, get_next_session_end_info # For dashboard header info

# --- Import all page routers ---
from .routes_forex_fundamentals import router as forex_fundamentals_router
from .routes_watchlist import router as watchlist_router
from .routes_trading_journal import router as trading_journal_router
from .routes_performance import router as performance_router
from .routes_trading_tools import router as trading_tools_router
from .routes_manage_strategy import router as manage_strategy_router
from .routes_community import router as community_router
from .routes_academy import router as academy_router
from .routes_account import router as account_router # This also handles password reset forms

# Load environment variables from .env file
load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY")
# Provide a warning if SECRET_KEY is not set (crucial for SessionMiddleware)
if not SECRET_KEY:
    raise ValueError("SECRET_KEY environment variable not set. Please set it in your .env file for session security.")


# --- Application Lifespan Context ---
# This ensures database tables are created when the application starts up.
@asynccontextmanager
async def lifespan(app: FastAPI):
    print("FastAPI application starting up...")
    await init_db() # Initialize database tables
    print("Database initialization complete.")
    yield # Application runs
    print("FastAPI application shutting down.")


# --- FastAPI App Initialization ---
app = FastAPI(
    title="Zenvo Dashboard",
    description="Next-generation trading journal and performance analytics powered by FastAPI.",
    version="0.1.0",
    docs_url="/api/docs", # OpenAPI (Swagger UI) documentation path
    redoc_url=None, # Disable ReDoc interface if not desired
    lifespan=lifespan # Connect the defined lifespan manager
)

# --- Jinja2 Templates Configuration ---
templates = Jinja2Templates(directory="templates")
# Store the templates instance in app.state for dependency injection into routers
app.state.templates = templates 

# --- Static Files Configuration ---
# Serves files from the "static" directory at the "/static" URL path.
# Files like CSS, JS, images (e.g., logo, icons) are served from here.
app.mount("/static", StaticFiles(directory="static"), name="static")

# --- Middleware ---
# SessionMiddleware manages user sessions using signed cookies.
# `secret_key` is essential for securely signing session cookies.
# `max_age` defines how long the session cookie remains valid (e.g., 7 days here).
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, max_age=3600 * 24 * 7) # 7 days


# --- Global Context Processor for Templates (runs before any route) ---
# This middleware prepares common data (like `user` info for header/sidebar, and flash messages)
# to be available in the request state before it hits specific route handlers.
# Route handlers can then use `request.state.user` if populated, or specific dependencies.
@app.middleware("http")
async def add_global_template_vars_middleware(request: Request, call_next):
    # Retrieve user and related common data if available in session
    # This specifically aims to ensure `request.state.user` is available for `base.html` if passed directly
    # and for consistency, even though `get_current_user_from_session` will also do a DB fetch.
    user: Optional[User] = None
    db_session: Optional[AsyncSession] = None
    
    # Manually try to get user data from session *before* route execution, similar to get_current_user_from_session
    # This prevents an extra database hit if a protected route already runs get_current_user_from_session later.
    # But it also means that the XP-awarding logic MUST reside solely in `get_current_user_from_session`
    # if we want to ensure it is handled robustly as a dependency that is fully aware of auth context.
    
    # Instead of duplicating user loading logic in middleware, which can lead to inconsistency or double DB fetches
    # when using `Depends(get_current_user_from_session)` in actual routes, we streamline:
    # 1. Middleware populates basic session/flash messages to `request.state`.
    # 2. `get_current_user_from_session` (the dependency) handles user retrieval (with XP update) and redirection
    #    for protected routes, returning the fully hydrated user object.
    
    request.state.message = request.session.pop("message", None)
    request.state.message_type = request.session.pop("message_type", "info")
    request.state.notification = request.session.pop("notification", None)
    request.state.notification_type = request.session.pop("notification_type", "info")
    request.state.balloons_trigger = request.session.pop("balloons", False)
    
    # The actual user object with `current_user` will come from the dependency resolver if a route needs it.
    # For now, this middleware primarily handles flash messages universally.
    # The `base.html` template uses `user` which will come from the main route function itself through its context.
    
    response = await call_next(request)

    return response


# --- Dependency to inject Jinja2Templates into routes ---
# This centralizes how templates are accessed.
def get_templates_dependency(request: Request) -> Jinja2Templates:
    return request.app.state.templates


# --- Authentication/Core UI Pages ---

# Root redirect for the application.
@app.get("/", response_class=RedirectResponse, name="root_redirect")
async def root_redirect(
    request: Request,
    current_user: Optional[User] = Depends(get_current_user_from_session)
):
    if current_user:
        return RedirectResponse(url=request.url_for("dashboard_page"), status_code=status.HTTP_302_FOUND)
    return RedirectResponse(url=request.url_for("login_page"), status_code=status.HTTP_302_FOUND)


# Login page (GET request)
@app.get("/login", response_class=HTMLResponse, name="login_page")
async def login_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency)
):
    context = {
        "request": request,
        "message": request.state.message, # Use message from request.state
        "message_type": request.state.message_type,
    }
    return templates.TemplateResponse("login.html", context)

# Login endpoint (POST request)
@app.post("/login", response_class=RedirectResponse, name="login_post")
async def login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db)
):
    # The `login_user_ui` utility function handles session creation,
    # flash messages (via `request.session`), and redirects on success/failure.
    response = await login_user_ui(request, db, username, password)
    return response


# Register page (GET request)
@app.get("/register", response_class=HTMLResponse, name="register_page")
async def register_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency)
):
    context = {
        "request": request,
        "message": request.state.message,
        "message_type": request.state.message_type,
    }
    return templates.TemplateResponse("register.html", context)

# Register endpoint (POST request)
@app.post("/register", response_class=RedirectResponse, name="register_post")
async def register_post(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db)
):
    existing_user = await get_user(db, username)
    if existing_user:
        request.session["message"] = "Username already registered."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("register_page"), status_code=status.HTTP_302_FOUND)
    
    if len(password) < 8: # Basic password length check
        request.session["message"] = "Password must be at least 8 characters long."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("register_page"), status_code=status.HTTP_302_FOUND)
    
    try:
        user_in = UserCreate(username=username, email=email, password=password)
        new_user = await auth_create_user(db, user_in)
        
        # Award initial XP for successful registration
        await award_xp_and_update_db(db, new_user, 10, "Account Registration Bonus")
        
        request.session["message"] = f"Account for {username} created successfully! You gained 10 XP! 🎉 Please login."
        request.session["message_type"] = "success"
        request.session["balloons"] = True # Trigger confetti on client side
        return RedirectResponse(url=request.url_for("login_page"), status_code=status.HTTP_302_FOUND)
    except Exception as e:
        # Generic error handling
        print(f"Error during registration: {e}")
        request.session["message"] = f"Error during registration: {e}"
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("register_page"), status_code=status.HTTP_302_FOUND)


# Logout endpoint (POST request)
@app.post("/logout", response_class=RedirectResponse, name="logout_post")
async def logout_post(request: Request):
    # The `logout_user_ui` utility function clears the session and provides feedback.
    response = await logout_user_ui(request)
    return response


# Main Dashboard home page (requires authentication)
@app.get("/dashboard", response_class=HTMLResponse, name="dashboard_page")
async def dashboard_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    current_user: User = Depends(get_current_user_from_session), # Ensures user is logged in and loads current user object (including latest XP, level etc.)
):
    # This page uses the `current_user` object for display and `request.state` for flash messages.

    active_sessions_str = ""
    next_session_name = None
    timer_str = None

    if current_user:
        # Get active market sessions based on the user's customized `session_timings_json`
        active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
        next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    context = {
        "request": request,
        "user": current_user, # Passed to base.html for global display & dashboard specific logic
        "page_info": { # Specific page information for the dashboard page
            'title': 'My Dashboard',
            'icon': 'dashboard_icon.png', # Placeholder icon
            'caption': 'Quick overview of your trading activity and progress.'
        },
        "icon_base64_src": image_to_base_64("static/icons/dashboard_icon.png"), # Load base64 encoded icon
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        # Pop all notifications and triggers from session (via request.state due to middleware logic).
        "message": request.state.message,
        "message_type": request.state.message_type,
        "notification": request.state.notification,
        "notification_type": request.state.notification_type,
        "balloons_trigger": request.state.balloons_trigger,
    }
    return templates.TemplateResponse("dashboard.html", context)


# --- Include all sub-routers (page-specific functionalities) ---
app.include_router(forex_fundamentals_router)
app.include_router(watchlist_router)
app.include_router(trading_journal_router)
app.include_router(performance_router)
app.include_router(trading_tools_router)
app.include_router(manage_strategy_router)
app.include_router(community_router)
app.include_router(academy_router)
# The `account_router` includes "My Account" page and password reset forms.
app.include_router(account_router) 