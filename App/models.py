# app/models.py
from datetime import datetime, date
from typing import List, Optional
import uuid

from sqlalchemy import (
    Column, Integer, String, Text, Float, DateTime, Boolean, ForeignKey, Date,
    JSON # For PostgreSQL JSONB support, you might need specific import if using raw JSON
)
from sqlalchemy.dialects.postgresql import JSONB # Recommended for complex JSON data in Postgres
from sqlalchemy.orm import relationship, Mapped, mapped_column

from .database import Base

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True) # New: Optional Email for password reset
    hashed_password: Mapped[str] = mapped_column(String, nullable=False)
    
    # User profile data, mostly moved from Streamlit session_state
    nickname: Mapped[Optional[str]] = mapped_column(String(50)) # User's display name
    user_timezone: Mapped[str] = mapped_column(String(50), default="Europe/London")
    session_timings_json: Mapped[dict] = mapped_column(JSONB, default=lambda: {
        "Sydney": {"start": 22, "end": 7},
        "Tokyo": {"start": 0, "end": 9},
        "London": {"start": 8, "end": 17},
        "New York": {"start": 13, "end": 22}
    })
    
    # Gamification
    xp: Mapped[int] = mapped_column(Integer, default=0)
    level: Mapped[int] = mapped_column(Integer, default=0)
    streak: Mapped[int] = mapped_column(Integer, default=0)
    last_journal_date: Mapped[Optional[date]] = mapped_column(Date)
    last_login_xp_date: Mapped[Optional[date]] = mapped_column(Date)
    gamification_flags_json: Mapped[dict] = mapped_column(JSONB, default={}) # To track various awarded flags/hashes
    xp_log_json: Mapped[list] = mapped_column(JSONB, default=lambda: []) # List of XP transactions
    badges_json: Mapped[list] = mapped_column(JSONB, default=lambda: []) # List of awarded badges
    completed_courses_json: Mapped[list] = mapped_column(JSONB, default=lambda: []) # For Zenvo Academy

    # Chatroom settings
    chatroom_rules_accepted: Mapped[bool] = mapped_column(Boolean, default=False)

    # General account status
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    
    # Relationships
    trades: Mapped[List["Trade"]] = relationship("Trade", back_populates="owner", cascade="all, delete-orphan")
    strategies: Mapped[List["Strategy"]] = relationship("Strategy", back_populates="owner", cascade="all, delete-orphan")
    emotions: Mapped[List["EmotionLog"]] = relationship("EmotionLog", back_populates="owner", cascade="all, delete-orphan")
    reflections: Mapped[List["ReflectionLog"]] = relationship("ReflectionLog", back_populates="owner", cascade="all, delete-orphan")
    watchlist_items: Mapped[List["WatchlistItem"]] = relationship("WatchlistItem", back_populates="owner", cascade="all, delete-orphan")
    trade_ideas: Mapped[List["TradeIdea"]] = relationship("TradeIdea", back_populates="owner", cascade="all, delete-orphan")
    community_templates: Mapped[List["CommunityTemplate"]] = relationship("CommunityTemplate", back_populates="owner", cascade="all, delete-orphan")
    price_alerts: Mapped[List["PriceAlert"]] = relationship("PriceAlert", back_populates="owner", cascade="all, delete-orphan")
    mt5_trades: Mapped[List["MT5Trade"]] = relationship("MT5Trade", back_populates="owner", cascade="all, delete-orphan")


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    trade_id_external: Mapped[str] = mapped_column(String(20), default=lambda: f"TRD-{uuid.uuid4().hex[:6].upper()}", unique=True, index=True) # Streamlit TradeID
    
    # Core Trade Data
    trade_date: Mapped[date] = mapped_column(Date, nullable=False) # Changed from 'Date' to 'trade_date' to avoid SQL keyword
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    direction: Mapped[str] = mapped_column(String(50), nullable=False)
    outcome: Mapped[str] = mapped_column(String(50), nullable=False)
    pnl: Mapped[float] = mapped_column(Float, default=0.0)
    rr: Mapped[float] = mapped_column(Float, default=0.0)
    strategy_name: Mapped[Optional[str]] = mapped_column(String(100)) # Link to Strategy name, or make a ForeignKey
    tags_json: Mapped[list] = mapped_column(JSONB, default=lambda: []) # Stored as list of strings
    entry_price: Mapped[float] = mapped_column(Float, default=0.0)
    stop_loss: Mapped[float] = mapped_column(Float, default=0.0)
    final_exit: Mapped[float] = mapped_column(Float, default=0.0)
    lots: Mapped[float] = mapped_column(Float, default=0.0)
    entry_rationale: Mapped[Optional[str]] = mapped_column(Text)
    trade_journal_notes: Mapped[Optional[str]] = mapped_column(Text)
    entry_screenshot_path: Mapped[Optional[str]] = mapped_column(String) # Path to saved image file
    exit_screenshot_path: Mapped[Optional[str]] = mapped_column(String) # Path to saved image file
    
    owner: Mapped["User"] = relationship("User", back_populates="trades")


class Strategy(Base):
    __tablename__ = "strategies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    entry_rules: Mapped[Optional[str]] = mapped_column(Text)
    exit_rules: Mapped[Optional[str]] = mapped_column(Text)
    risk_management: Mapped[Optional[str]] = mapped_column(Text)
    date_added: Mapped[date] = mapped_column(Date, default=date.today)

    owner: Mapped["User"] = relationship("User", back_populates="strategies")


class EmotionLog(Base):
    __tablename__ = "emotion_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    log_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today) # Changed from 'Date'
    emotion: Mapped[str] = mapped_column(String(100), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    owner: Mapped["User"] = relationship("User", back_populates="emotions")


class ReflectionLog(Base):
    __tablename__ = "reflection_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    log_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today) # Changed from 'Date'
    reflection: Mapped[Optional[str]] = mapped_column(Text)

    owner: Mapped["User"] = relationship("User", back_populates="reflections")


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    external_id: Mapped[str] = mapped_column(String(50), default=lambda: str(uuid.uuid4())) # For consistency with Streamlit's old "id": datetime.now().isoformat()
    pair: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    analyses_json: Mapped[list] = mapped_column(JSONB, default=lambda: []) # List of {"timeframe": "1H", "description": "..."}
    image_path: Mapped[Optional[str]] = mapped_column(String) # Path to saved image file
    when_to_enter: Mapped[Optional[str]] = mapped_column(Text)
    when_to_exit: Mapped[Optional[str]] = mapped_column(Text)

    owner: Mapped["User"] = relationship("User", back_populates="watchlist_items")


class TradeIdea(Base):
    __tablename__ = "trade_ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    username_display: Mapped[str] = mapped_column(String(50), nullable=False) # For display purposes if user deletes account
    pair: Mapped[str] = mapped_column(String(20), nullable=False)
    direction: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    external_idea_id: Mapped[str] = mapped_column(String(20), default=lambda: uuid.uuid4().hex[:6].upper(), unique=True, index=True) # Streamlit IdeaID
    image_path: Mapped[Optional[str]] = mapped_column(String) # Path to saved image file

    owner: Mapped["User"] = relationship("User", back_populates="trade_ideas")


class CommunityTemplate(Base):
    __tablename__ = "community_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    username_display: Mapped[str] = mapped_column(String(50), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False) # e.g., "Journaling Template"
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    external_template_id: Mapped[str] = mapped_column(String(20), default=lambda: uuid.uuid4().hex[:6].upper(), unique=True, index=True) # Streamlit ID

    owner: Mapped["User"] = relationship("User", back_populates="community_templates")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    channel: Mapped[str] = mapped_column(String(100), nullable=False, index=True) # e.g., "General Discussion"
    nickname_display: Mapped[str] = mapped_column(String(50), nullable=False) # User's chat nickname
    content: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    message_type: Mapped[str] = mapped_column(String(50), default="regular") # e.g., "regular", "win_trade", "loss_trade"

    owner: Mapped["User"] = relationship("User")


class PriceAlert(Base):
    __tablename__ = "price_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    pair: Mapped[str] = mapped_column(String(20), nullable=False)
    target_price: Mapped[float] = mapped_column(Float, nullable=False)
    triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    owner: Mapped["User"] = relationship("User", back_populates="price_alerts")


# Model for storing parsed MyFxBook/MT5 trade history.
# This might need more columns if you want to save every detail from MyFxbook API response
# or CSV for later reprocessing/re-analysis by the user.
class MT5Trade(Base):
    __tablename__ = "mt5_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    
    # Core columns as found in Streamlit df and Myfxbook response
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    trade_type: Mapped[str] = mapped_column(String(50), nullable=False) # 'Buy' or 'Sell'
    profit: Mapped[float] = mapped_column(Float, default=0.0)
    volume: Mapped[float] = mapped_column(Float, default=0.0)
    open_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    close_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    trade_duration_hours: Mapped[Optional[float]] = mapped_column(Float) # Calculated from close-open time
    
    # Additional optional columns if useful for future MyFxbook/MT5 data
    open_price: Mapped[Optional[float]] = mapped_column(Float)
    close_price: Mapped[Optional[float]] = mapped_column(Float)
    
    owner: Mapped["User"] = relationship("User", back_populates="mt5_trades")