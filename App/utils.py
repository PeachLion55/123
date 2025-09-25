# app/utils.py
import os
import io
import base64
import logging
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Tuple, Optional
import uuid
import hashlib
import pytz
import json

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from .models import User, Trade # Import models to interact with the database
from .schemas import XPLogEntry, GamificationFlags # Import schemas for type safety if needed

# Setup basic logging if not already configured globally
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- File Utilities ---
def image_to_base_64(path: str) -> Optional[str]:
    """Converts a local image file to a base64 string for embedding in HTML."""
    try:
        # Ensure path is handled robustly; here assuming it's an absolute path or relative from CWD
        if not os.path.exists(path):
            logging.warning(f"Warning: Image file not found at path: {path}")
            return None
        with open(path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode()
    except Exception as e:
        logging.error(f"Error converting image to base64 for path {path}: {e}")
        return None

# Path where user-uploaded images will be stored
UPLOAD_FOLDER = "static/uploads" 

async def save_uploaded_image(file: Any, user_id: int, subdirectory: str) -> Optional[str]:
    """
    Saves an uploaded image to a specific user subdirectory.
    Args:
        file: The uploaded file-like object from FastAPI's UploadFile.
        user_id: The ID of the user uploading the image.
        subdirectory: e.g., "journal_images", "watchlist_images", "community_images"
    Returns:
        The path to the saved image relative to the static folder, or None on error.
    """
    if not file:
        return None
    try:
        user_upload_dir = os.path.join(UPLOAD_FOLDER, f"user_{user_id}", subdirectory)
        os.makedirs(user_upload_dir, exist_ok=True)
        
        file_extension = file.filename.split(".")[-1] if "." in file.filename else "png"
        unique_filename = f"{uuid.uuid4().hex}.{file_extension}"
        file_path = os.path.join(user_upload_dir, unique_filename)
        
        # Read file contents and save
        contents = await file.read()
        with open(file_path, "wb") as f:
            f.write(contents)
        
        # Return path relative to the `static` directory, e.g., "uploads/user_1/journal_images/image.png"
        # The `static` path is implicitly known by FastAPI's StaticFiles mount.
        relative_path = os.path.join("uploads", f"user_{user_id}", subdirectory, unique_filename)
        logging.info(f"Image saved to: {relative_path}")
        return relative_path
    except Exception as e:
        logging.error(f"Failed to save uploaded image for user {user_id}: {e}")
        return None

def delete_image_file(relative_path: Optional[str]):
    """Deletes an image file from the file system given its relative path (from static)."""
    if not relative_path:
        return
    full_path = os.path.join("static", relative_path)
    if os.path.exists(full_path):
        try:
            os.remove(full_path)
            logging.info(f"Successfully deleted image file: {full_path}")
        except OSError as e:
            logging.error(f"Error deleting image file {full_path}: {e}")
    else:
        logging.warning(f"Attempted to delete non-existent image file: {full_path}")


# --- Date and Time Utilities ---
def ordinal(n: int) -> str:
    """Returns the ordinal string for a number (e.g., 1st, 2nd, 3rd)."""
    if 10 <= n % 100 <= 20:
        return str(n) + 'th'
    else:
        return str(n) + {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')

def get_active_market_sessions(session_timings_config: Dict[str, Dict[str, int]]) -> Tuple[str, List[str]]:
    """
    Determines active forex sessions based on UTC hours from a configuration dictionary.
    Includes a 1-hour correction for the server's clock if desired.
    """
    # Using datetime.utcnow() directly (which is naive but often behaves as UTC) or
    # datetime.now(pytz.utc) for timezone-awareness.
    current_utc_time = datetime.now(pytz.utc) # Always use UTC for base comparison
    
    # Apply a server-side "correction" if specifically requested in the original Streamlit code
    # This might indicate an observed offset or adjustment. Review if truly needed.
    # For robust UTC, typically no "correction" needed. Keeping for consistency with original code.
    corrected_utc_time = current_utc_time + timedelta(hours=1)
    current_utc_hour = corrected_utc_time.hour
    
    active_sessions = []
    for session_name, timings in session_timings_config.items():
        start, end = timings['start'], timings['end']
        
        if start > end: # Overnight session (e.g., Sydney, where end is next day UTC)
            if current_utc_hour >= start or current_utc_hour < end:
                active_sessions.append(session_name)
        else: # Same-day session (e.g., London)
            if start <= current_utc_hour < end:
                active_sessions.append(session_name)

    if not active_sessions:
        return "Markets Closed", []
    return ", ".join(active_sessions), active_sessions

def get_next_session_end_info(active_sessions_list: List[str], session_timings_config: Dict[str, Dict[str, int]]) -> Tuple[Optional[str], Optional[str]]:
    """
    Calculates which active session will end next and returns its name
    and the remaining time as a formatted string (H:M:S).
    """
    if not active_sessions_list:
        return None, None

    now_utc = datetime.now(pytz.utc) # Correct base UTC time
    corrected_now_utc = now_utc + timedelta(hours=1) # Apply server correction for display if relevant
    
    next_end_times = []

    for session_name in active_sessions_list:
        if session_name in session_timings_config:
            end_hour = session_timings_config[session_name]['end']
            start_hour = session_timings_config[session_name]['start'] # Used for accurate day rollover logic
            
            # Start with a candidate end time for the current (or next) day
            # Adjust 'now_utc' to make an initial `end_time_candidate`
            end_time_candidate = now_utc.replace(hour=end_hour, minute=0, second=0, microsecond=0)

            # Logic to ensure the end_time_candidate is in the future
            if start_hour > end_hour: # Session crosses midnight UTC
                # If current hour is AFTER the start of session (e.g., Sydney starting 22:00, it's 23:00 now),
                # the end is actually in the *next* day.
                if now_utc.hour >= start_hour:
                    end_time_candidate = now_utc.replace(hour=end_hour, minute=0, second=0, microsecond=0) + timedelta(days=1)
                # If current hour is BEFORE the end of session but still in the "after midnight" portion
                # (e.g., Sydney ends 07:00, it's 04:00 now), then today's end time is still valid.
            elif now_utc > end_time_candidate: # Regular session (starts & ends same UTC day) but today's has passed
                end_time_candidate += timedelta(days=1) # The end time must be for the next day
            
            # Critical final check to always ensure future time
            while end_time_candidate < now_utc:
                end_time_candidate += timedelta(days=1)

            next_end_times.append((end_time_candidate, session_name))
    
    if not next_end_times:
        return None, None
        
    next_end_times.sort(key=lambda x: x[0]) # Sort by soonest end time
    soonest_end_time, soonest_session_name = next_end_times[0]
    
    remaining = soonest_end_time - corrected_now_utc # Calculate remaining vs corrected current time
    
    # Handle negative remaining time (should be caught by logic above but for safety)
    if remaining.total_seconds() <= 0:
        return soonest_session_name, "Closing..."

    hours, remainder = divmod(int(remaining.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    
    time_str = f"{hours:02}:{minutes:02}:{seconds:02}"
    return soonest_session_name, time_str


# --- Data Formatting and Calculation Helpers ---
def format_currency_amount(amount: float, decimal_places: int = 2) -> str:
    """Formats a float as a currency string, handling sign and potential NaN."""
    if amount is None or (isinstance(amount, float) and (amount != amount)): # Check for NaN
        return "N/A"
    return f"${amount:,.{decimal_places}f}"

def format_percentage(value: float, decimal_places: int = 1) -> str:
    """Formats a float as a percentage string, handling NaN."""
    if value is None or (isinstance(value, float) and (value != value)):
        return "N/A"
    return f"{value * 100:.{decimal_places}f}%"

def calculate_percent_gain_to_recover(drawdown_pct: float) -> float:
    """Calculates the percentage gain needed to recover from a drawdown."""
    if drawdown_pct <= 0:
        return 0.0
    if drawdown_pct >= 0.99: # Almost 100% drawdown, impossible to recover mathematically
        return float("inf")
    return drawdown_pct / (1 - drawdown_pct)


# --- Gamification Logic ---

# Instead of `st.session_state` or a global dictionary, these functions take
# a database session and a User object.
# The `notifications` list is temporary, used by routes to render messages via Jinja.
GLOBAL_NOTIFICATIONS: List[str] = [] # Not ideal, but mock notification system
GLOBAL_BALLOON_TRIGGER = False

def show_notification(message: str, type: str = "info"):
    """
    Mock function to capture notifications for display in the next rendered page.
    This should be processed by Jinja2 templates via `request.session`.
    """
    GLOBAL_NOTIFICATIONS.append(f"{type}: {message}")
    logging.info(f"Notification queued: {type.upper()}: {message}")

async def award_xp_and_update_db(db: AsyncSession, user: User, amount: int, description: str):
    """
    Updates user XP, checks for level up, logs the transaction, and persists data.
    """
    if user is None:
        logging.warning("Attempted to award XP to a None user.")
        return

    # Update XP
    user.xp = user.xp + amount

    # Check for Level Up
    new_level = user.xp // 100 # Assuming 100 XP per level
    if new_level > user.level:
        user.level = new_level
        badge_name = f"Level {new_level}"
        if badge_name not in user.badges_json:
            user.badges_json.append(badge_name)
            # You might trigger a global flag here to make `main.py` add `request.session["balloons"] = True`
            # For now, just logging or an internal notification system.
            global GLOBAL_BALLOON_TRIGGER
            GLOBAL_BALLOON_TRIGGER = True
            show_notification(f"🎉 Level Up! You are now level {new_level}! New Badge: '{badge_name}'", type="success")
        else:
             show_notification(f"🎉 Level Up! You are now level {new_level}!", type="success")


    # Log XP transaction
    xp_log_entry = XPLogEntry(date=date.today(), amount=amount, description=description)
    user.xp_log_json.append(xp_log_entry.model_dump()) # Store as JSON object in JSONB field

    db.add(user)
    await db.commit()
    await db.refresh(user)
    logging.info(f"User {user.username} XP updated by {amount}. New XP: {user.xp}. Description: {description}")
    
    # Notifications for client-side
    if amount != 0:
        # These are simple direct notifications for display via JS.
        # In a real app, you might push these to a message queue or use WebSockets.
        show_notification(f"⭐ +{amount} XP Earned! {description}", type="xp")

async def award_badge_and_update_db(db: AsyncSession, user: User, badge_name: str):
    """Awards a badge to the user and persists it."""
    if user is None:
        logging.warning("Attempted to award badge to a None user.")
        return

    if badge_name not in user.badges_json:
        user.badges_json.append(badge_name)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        show_notification(f"🏅 New Badge Earned: **{badge_name}**!", type="toast")
        logging.info(f"User {user.username} awarded badge: {badge_name}")
    else:
        logging.info(f"User {user.username} already has badge: {badge_name}")


async def update_journaling_streak(db: AsyncSession, user: User, trade_date: date):
    """
    Updates journaling streak, awards streak badges and XP, and persists data.
    """
    if user is None:
        logging.warning("Attempted to update streak for a None user.")
        return

    today = date.today() # Server's current date
    
    last_journal_date = user.last_journal_date # from DB

    current_streak = user.streak
    awarded_today = False

    if last_journal_date is None: # First journal entry ever
        current_streak = 1
        awarded_today = True
    elif last_journal_date == trade_date: # Already journaled on the same trade_date, no change
        # This implies that `trade_date` (which is often `date.today()`)
        # must be equal to `user.last_journal_date` to prevent re-awarding.
        # We assume `trade_date` here is the *actual day the entry was made*.
        if last_journal_date == today: # Only consider the current system's 'today'
            logging.info(f"User {user.username} already journaled today. Streak unchanged.")
            return # Don't re-award or re-calculate for the same day.
        # If it's a new day and user just edited an old trade without adding new trade: 
        # still don't award streak from just 'update' if they already logged new one today.
        
    elif last_journal_date == (today - timedelta(days=1)): # Consecutive day
        current_streak += 1
        awarded_today = True
    else: # Streak broken, or first journal after a break
        current_streak = 1
        awarded_today = True

    # Update `user.last_journal_date` to current `today` *only if new entry or continuation*.
    # If the `trade_date` provided is earlier than last journal date, this isn't for streak calculation
    # but actual new journal entry. 
    user.last_journal_date = today # Mark current real-world 'today' as the last journal date.
    user.streak = current_streak

    # Award streak badges and XP (only if new entry/continuation was made today)
    if awarded_today and current_streak > 0 and current_streak % 7 == 0:
        badge_name = f"{current_streak}-Day Streak"
        await award_badge_and_update_db(db, user, badge_name) # Uses the global award badge function.
        await award_xp_and_update_db(db, user, 15, f"Unlocked: {badge_name} Discipline Badge") # Bonus XP for streak badge
        # You would queue a client-side confetti/balloon event here.
        global GLOBAL_BALLOON_TRIGGER
        GLOBAL_BALLOON_TRIGGER = True
    
    db.add(user) # Update user object
    await db.commit() # Commit the streak and last_journal_date changes
    await db.refresh(user) # Refresh the user object
    logging.info(f"User {user.username} streak updated. Current streak: {user.streak}.")


async def award_xp_for_notes_added_if_changed(db: AsyncSession, user: User, trade_id_external: str, current_notes: Optional[str]):
    """
    Awards XP if notes are added or significantly changed for a trade.
    Uses a content hash in gamification_flags to prevent repeat awards for the same notes content.
    """
    if user is None: return

    gamification_flags = user.gamification_flags_json
    notes_award_key = f"xp_notes_for_trade_{trade_id_external}_content_hash"

    current_notes_stripped = current_notes.strip() if current_notes else ""
    current_notes_hash = hashlib.md5(current_notes_stripped.encode()).hexdigest() if current_notes_stripped else ""
    last_awarded_notes_hash = gamification_flags.get(notes_award_key)

    if current_notes_stripped and current_notes_hash != last_awarded_notes_hash:
        gamification_flags[notes_award_key] = current_notes_hash
        user.gamification_flags_json = gamification_flags # Update the JSONB field
        db.add(user)
        await db.commit()
        await db.refresh(user) # Important to refresh for future checks

        await award_xp_and_update_db(db, user, 5, f"Added/updated notes for trade {trade_id_external}")
        show_notification(f"➕ Earned 5 XP for notes on Trade {trade_id_external}!", type="toast")
        return True
    return False


async def check_and_award_trade_milestones(db: AsyncSession, user: User):
    """
    Checks if trade count milestones have been hit and awards XP/badges.
    Prevents re-awarding by checking gamification_flags.
    """
    if user is None: return

    result = await db.execute(select(Trade).where(Trade.user_id == user.id))
    user_trades = result.scalars().all()
    current_total_trades = len(user_trades)
    
    trade_milestones = {
        10: {"xp": 20, "badge_name": "Ten Trades Novice"},
        50: {"xp": 50, "badge_name": "Fifty Trades Apprentice"},
        100: {"xp": 100, "badge_name": "Centurion Trader"}
    }

    gamification_flags: Dict[str, Any] = user.gamification_flags_json
    # Ensure nested dict exists
    if "trade_milestones_awarded" not in gamification_flags or not isinstance(gamification_flags["trade_milestones_awarded"], dict):
        gamification_flags["trade_milestones_awarded"] = {}
    
    for milestone_count, details in trade_milestones.items():
        badge_name = details["badge_name"]
        milestone_flag_key = f"trade_count_{milestone_count}_awarded" # Unique flag key for this milestone
        
        # Check if already awarded (using the nested dict)
        if current_total_trades >= milestone_count and not gamification_flags["trade_milestones_awarded"].get(milestone_flag_key):
            gamification_flags["trade_milestones_awarded"][milestone_flag_key] = True
            user.gamification_flags_json = gamification_flags
            db.add(user)
            await db.commit() # Persist flag change
            await db.refresh(user) # Refresh the user object immediately after committing changes

            await award_badge_and_update_db(db, user, badge_name)
            await award_xp_and_update_db(db, user, details["xp"], f"Achieved '{badge_name}' trade milestone")
            show_notification(f"🏆 Trade Milestone: **{badge_name}** unlocked!", type="success")
            global GLOBAL_BALLOON_TRIGGER
            GLOBAL_BALLOON_TRIGGER = True # For bigger milestones

            logging.info(f"User {user.username} hit trade milestone {badge_name}. Awarded {details['xp']} XP.")

# These functions assume that trades in the DB contain enough data for calculations
# You would need to load the user's trades (Trade objects) to pass into these for calculation
async def calculate_trade_performance_metrics(db: AsyncSession, user: User):
    """
    Helper to fetch and process user's trades for performance metrics.
    Returns a DataFrame for consistency, or calculated raw metrics.
    """
    trades_result = await db.execute(select(Trade).where(Trade.user_id == user.id))
    trades_list = trades_result.scalars().all()
    
    if not trades_list:
        return None, 0.0, 0.0, 0.0 # No data, return default metrics

    # Convert to DataFrame for easier numeric calculations
    trades_df = Trade.__dict__
    trades_data = [t.__dict__ for t in trades_list]
    df_temp = pd.DataFrame(trades_data)
    
    # Ensure numerical columns are correctly typed
    for col in ['pnl', 'rr']:
        if col in df_temp.columns:
            df_temp[col] = pd.to_numeric(df_temp[col], errors='coerce').fillna(0.0)
    
    # Filter for 'Win' or 'Loss' for certain analytics
    df_analytics = df_temp[df_temp['outcome'].isin(['Win', 'Loss'])].copy()

    if df_analytics.empty or len(df_analytics) < 5: # Require minimum trades for meaningful stats
        return None, 0.0, 0.0, 0.0

    # PnL calculations for profit factor
    total_wins_sum = df_analytics[df_analytics['outcome'] == 'Win']['pnl'].sum()
    total_losses_sum_abs = abs(df_analytics[df_analytics['outcome'] == 'Loss']['pnl'].sum())

    profit_factor_val = total_wins_sum / total_losses_sum_abs if total_losses_sum_abs > 0 else (float('inf') if total_wins_sum > 0 else 0)
    avg_rr = df_analytics['rr'].mean()
    
    win_rate = (len(df_analytics[df_analytics['outcome'] == 'Win']) / len(df_analytics)) * 100 if len(df_analytics) > 0 else 0.0
    
    return df_analytics, profit_factor_val, avg_rr, win_rate

async def check_and_award_performance_milestones(db: AsyncSession, user: User):
    """
    Checks and awards XP for performance milestones (Profit Factor, Avg R:R, Win Rate).
    Prevents re-awarding by checking gamification_flags.
    """
    if user is None: return

    df_analytics, profit_factor_val, avg_rr, win_rate = await calculate_trade_performance_metrics(db, user)

    if df_analytics is None: # Not enough data
        return

    gamification_flags = user.gamification_flags_json
    if "performance_milestones_awarded" not in gamification_flags or not isinstance(gamification_flags["performance_milestones_awarded"], dict):
        gamification_flags["performance_milestones_awarded"] = {}
    
    # Milestone 1: High Profit Factor
    profit_factor_threshold = 2.0
    pf_milestone_key = 'milestone_high_profit_factor_2.0_awarded' # Unique flag key
    if profit_factor_val >= profit_factor_threshold and not gamification_flags["performance_milestones_awarded"].get(pf_milestone_key):
        gamification_flags["performance_milestones_awarded"][pf_milestone_key] = True
        user.gamification_flags_json = gamification_flags
        db.add(user)
        await db.commit()
        await db.refresh(user)
        
        await award_xp_and_update_db(db, user, 30, f"Achieved Profit Factor of {profit_factor_val:.2f} milestone")
        show_notification(f"Performance Milestone: Achieved Profit Factor of {profit_factor_val:.2f}! Bonus 30 XP!", type="success")

    # Milestone 2: High Average R:R
    avg_rr_threshold = 1.5
    avg_rr_milestone_key = 'milestone_high_avg_rr_1.5_awarded' # Unique flag key
    if avg_rr >= avg_rr_threshold and not gamification_flags["performance_milestones_awarded"].get(avg_rr_milestone_key):
        gamification_flags["performance_milestones_awarded"][avg_rr_milestone_key] = True
        user.gamification_flags_json = gamification_flags
        db.add(user)
        await db.commit()
        await db.refresh(user)
        
        await award_xp_and_update_db(db, user, 25, f"Achieved average R:R of {avg_rr:.2f} milestone")
        show_notification(f"Performance Milestone: Achieved average R:R of {avg_rr:.2f}! Bonus 25 XP!", type="success")

    # Milestone 3: High Win Rate
    win_rate_threshold = 60 # 60% win rate
    wr_milestone_key = 'milestone_high_win_rate_60_percent_awarded' # Unique flag key
    if win_rate >= win_rate_threshold and not gamification_flags["performance_milestones_awarded"].get(wr_milestone_key):
        gamification_flags["performance_milestones_awarded"][wr_milestone_key] = True
        user.gamification_flags_json = gamification_flags
        db.add(user)
        await db.commit()
        await db.refresh(user)
        
        await award_xp_and_update_db(db, user, 20, f"Achieved {win_rate:.1f}% Win Rate milestone")
        show_notification(f"Performance Milestone: Achieved {win_rate:.1f}% Win Rate! Bonus 20 XP!", type="success")

async def get_user_chat_nickname_color(db: AsyncSession, user_id: int) -> Tuple[str, List[str]]:
    """
    Returns the user's chat nickname and their consistent color for the chatroom.
    """
    NICKNAME_COLORS = [
        "#8be9fd", "#50fa7b", "#ff79c6", "#bd93f9", "#ffb86c", 
        "#f1fa8c", "#A8C8F7", "#FFE599", "#A7D9B4", "#CBA6C2",
    ]
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    
    if not user:
        return "Unknown", NICKNAME_COLORS[0]
        
    nickname = user.nickname if user.nickname else user.username
    hash_value = int(hashlib.sha256(nickname.encode('utf-8')).hexdigest(), 16)
    color = NICKNAME_COLORS[hash_value % len(NICKNAME_COLORS)]
    return nickname, color