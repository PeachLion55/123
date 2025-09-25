# app/schemas.py
from datetime import datetime, date
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, EmailStr

# Base Schemas (common fields)
class TimedBaseModel(BaseModel):
    created_at: datetime

# --- User Schemas ---
class UserBase(BaseModel):
    username: str
    email: Optional[EmailStr] = None

class UserCreate(UserBase):
    password: str
    
class UserPublic(UserBase):
    id: int
    nickname: Optional[str] = None
    xp: int = 0
    level: int = 0
    streak: int = 0
    # Add other public profile data here

    class Config:
        from_attributes = True

class UserInDB(UserBase):
    id: int
    hashed_password: str
    nickname: Optional[str] = None
    user_timezone: str = "Europe/London"
    session_timings_json: Dict[str, Any] = {}
    xp: int = 0
    level: int = 0
    streak: int = 0
    last_journal_date: Optional[date] = None
    last_login_xp_date: Optional[date] = None
    gamification_flags_json: Dict[str, Any] = {}
    xp_log_json: List[Dict[str, Any]] = []
    badges_json: List[str] = []
    chatroom_rules_accepted: bool = False
    completed_courses_json: List[str] = []
    is_active: bool = True
    is_admin: bool = False
    created_at: datetime

    class Config:
        from_attributes = True # Allow SQLAlchemy models to be passed directly to Pydantic

class UserUpdate(BaseModel):
    nickname: Optional[str] = None
    user_timezone: Optional[str] = None
    session_timings_json: Optional[Dict[str, Any]] = None
    chatroom_rules_accepted: Optional[bool] = None

class UserPasswordResetRequest(BaseModel):
    email: EmailStr

class UserPasswordReset(BaseModel):
    token: str # Password reset token
    new_password: str

# --- Trade Schemas ---
class TradeBase(BaseModel):
    trade_date: date
    symbol: str
    direction: str
    outcome: str
    pnl: float = 0.0
    rr: float = 0.0
    strategy_name: Optional[str] = None
    tags_json: List[str] = [] # Use list[str] directly for tags
    entry_price: float = 0.0
    stop_loss: float = 0.0
    final_exit: float = 0.0
    lots: float = 0.0
    entry_rationale: Optional[str] = None
    trade_journal_notes: Optional[str] = None

class TradeCreate(TradeBase):
    pass # No extra fields for creation
    # entry_screenshot and exit_screenshot would be file uploads handled separately

class TradeUpdate(TradeBase):
    pass # Can allow all fields to be updated

class TradeOut(TradeBase):
    id: int
    trade_id_external: str
    user_id: int
    entry_screenshot_path: Optional[str] = None
    exit_screenshot_path: Optional[str] = None

    class Config:
        from_attributes = True

# --- Strategy Schemas ---
class StrategyBase(BaseModel):
    name: str
    description: Optional[str] = None
    entry_rules: Optional[str] = None
    exit_rules: Optional[str] = None
    risk_management: Optional[str] = None

class StrategyCreate(StrategyBase):
    pass

class StrategyOut(StrategyBase):
    id: int
    user_id: int
    date_added: date

    class Config:
        from_attributes = True

# --- EmotionLog Schemas ---
class EmotionLogBase(BaseModel):
    log_date: date
    emotion: str
    notes: Optional[str] = None

class EmotionLogCreate(EmotionLogBase):
    pass

class EmotionLogOut(EmotionLogBase):
    id: int
    user_id: int

    class Config:
        from_attributes = True

# --- ReflectionLog Schemas ---
class ReflectionLogBase(BaseModel):
    log_date: date
    reflection: Optional[str] = None

class ReflectionLogCreate(ReflectionLogBase):
    pass

class ReflectionLogOut(ReflectionLogBase):
    id: int
    user_id: int

    class Config:
        from_attributes = True

# --- WatchlistItem Schemas ---
class WatchlistItemAnalysis(BaseModel):
    timeframe: str
    description: str

class WatchlistItemBase(BaseModel):
    pair: str
    analyses_json: List[WatchlistItemAnalysis] = [] # Use embedded Pydantic model for structure
    when_to_enter: Optional[str] = None
    when_to_exit: Optional[str] = None

class WatchlistItemCreate(WatchlistItemBase):
    # image would be uploaded as bytes or MultipartForm data, not directly in this schema
    pass

class WatchlistItemUpdate(WatchlistItemBase):
    pass

class WatchlistItemOut(WatchlistItemBase):
    id: int
    external_id: str
    user_id: int
    created_at: datetime
    image_path: Optional[str] = None

    class Config:
        from_attributes = True


# --- TradeIdea Schemas ---
class TradeIdeaBase(BaseModel):
    pair: str
    direction: str
    description: Optional[str] = None

class TradeIdeaCreate(TradeIdeaBase):
    # image would be uploaded separately
    pass

class TradeIdeaOut(TradeIdeaBase):
    id: int
    user_id: int
    username_display: str
    timestamp: datetime
    external_idea_id: str
    image_path: Optional[str] = None

    class Config:
        from_attributes = True

# --- CommunityTemplate Schemas ---
class CommunityTemplateBase(BaseModel):
    type: str
    name: str
    content: Optional[str] = None

class CommunityTemplateCreate(CommunityTemplateBase):
    pass

class CommunityTemplateOut(CommunityTemplateBase):
    id: int
    user_id: int
    username_display: str
    timestamp: datetime
    external_template_id: str

    class Config:
        from_attributes = True

# --- ChatMessage Schemas ---
class ChatMessageBase(BaseModel):
    channel: str
    content: str
    message_type: str = "regular"

class ChatMessageCreate(ChatMessageBase):
    pass

class ChatMessageOut(ChatMessageBase):
    id: int
    user_id: int
    nickname_display: str
    timestamp: datetime

    class Config:
        from_attributes = True

# --- PriceAlert Schemas ---
class PriceAlertBase(BaseModel):
    pair: str
    target_price: float

class PriceAlertCreate(PriceAlertBase):
    pass

class PriceAlertOut(PriceAlertBase):
    id: int
    user_id: int
    triggered: bool
    created_at: datetime

    class Config:
        from_attributes = True

# --- MT5Trade Schemas ---
class MT5TradeBase(BaseModel):
    symbol: str
    trade_type: str
    profit: float
    volume: float
    open_time: datetime
    close_time: datetime
    trade_duration_hours: Optional[float] = None
    open_price: Optional[float] = None
    close_price: Optional[float] = None

class MT5TradeCreate(MT5TradeBase):
    pass

class MT5TradeOut(MT5TradeBase):
    id: int
    user_id: int

    class Config:
        from_attributes = True

# --- Authentication/Token Schemas (for JWT if implemented, or for session info) ---
class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    username: Optional[str] = None

# Used for XP log entries (stored in JSONB for User model)
class XPLogEntry(BaseModel):
    date: date
    amount: int
    description: str

class GamificationFlags(BaseModel):
    xp_notes_for_trade: Optional[Dict[str, str]] = None # {trade_id: content_hash}
    trade_milestones_awarded: Optional[Dict[str, bool]] = None # {milestone_key: True}
    performance_milestones_awarded: Optional[Dict[str, bool]] = None # {milestone_key: True}