# app/database.py
import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy.exc import SQLAlchemyError
from dotenv import load_dotenv
import logging

load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://user:password@localhost/dbname")

# Initialize the async SQLAlchemy engine
# pool_pre_ping=True helps reconnect dropped connections
# pool_size and max_overflow can be tuned for production load
try:
    engine = create_async_engine(DATABASE_URL, echo=False, pool_pre_ping=True, future=True)
    logging.info("SQLAlchemy engine created successfully.")
except Exception as e:
    logging.critical(f"Failed to create SQLAlchemy engine: {e}")
    # Consider raising an error here if db connection is critical at startup

# Configure AsyncSessionLocal factory
# expire_on_commit=False prevents objects from expiring after commit,
# allowing them to be used after a session close in some patterns (e.g., detached objects).
# Adjust based on how you interact with objects after commit.
AsyncSessionLocal = async_sessionmaker(
    autocommit=False, autoflush=False, bind=engine, class_=AsyncSession, expire_on_commit=False
)

# Base class for declarative models
Base = declarative_base()

async def init_db():
    """Initializes the database by creating tables."""
    async with engine.begin() as conn:
        # Create all tables if they don't exist
        await conn.run_sync(Base.metadata.create_all)
        logging.info("Database tables initialized (created if not exist).")

async def get_db():
    """
    Dependency to get a database session.
    Yields an AsyncSession for each request.
    """
    db = AsyncSessionLocal()
    try:
        yield db
    except SQLAlchemyError as e:
        await db.rollback() # Rollback in case of an error
        logging.error(f"Database session error: {e}")
        raise # Re-raise to let FastAPI handle it or a custom exception handler
    finally:
        await db.close()

if __name__ == '__main__':
    # This block allows running init_db.py as a script to create tables
    # You would typically run 'python -m app.database'
    import asyncio
    asyncio.run(init_db())
    print("Database initialization script finished. Tables created/checked.")
    print(f"DATABASE_URL: {DATABASE_URL}") # For debugging env var