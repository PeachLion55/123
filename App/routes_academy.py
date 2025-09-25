# app/routes_academy.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from ..database import get_db
from ..models import User
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    award_xp_and_update_db
)
from .. import constants

router = APIRouter(
    prefix="/academy",
    tags=["Zenvo Academy"]
)

# Jinja2Templates dependency from main.py
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# --- Mock Academy Content (Replace with DB-driven content in a real app) ---
ACADEMY_COURSES = {
    "Beginner Trader": {
        "description": "Foundational concepts for new traders.",
        "topics": [
            {"id": "BT-001", "title": "Introduction to Forex", "xp_reward": 5, "content": "Learn what forex is, major players, and basic terminology."},
            {"id": "BT-002", "title": "Understanding Currency Pairs", "xp_reward": 5, "content": "Base vs. quote currency, pips, lots, and leverage."},
            {"id": "BT-003", "title": "Trading Platforms Overview", "xp_reward": 10, "content": "MetaTrader 4/5, TradingView basics, and order types."},
            {"id": "BT-004", "title": "Fundamental Analysis Basics", "xp_reward": 10, "content": "How economic news affects currencies (CPI, NFP, Interest Rates)."},
            {"id": "BT-005", "title": "Technical Analysis Fundamentals", "xp_reward": 10, "content": "Support & Resistance, Candlestick patterns, Trendlines."},
        ]
    },
    "Intermediate Strategies": {
        "description": "Develop and backtest advanced trading strategies.",
        "topics": [
            {"id": "IS-001", "title": "Price Action Mastery", "xp_reward": 15, "content": "Deep dive into price action strategies like supply/demand."},
            {"id": "IS-002", "title": "Fibonacci Retracements & Extensions", "xp_reward": 15, "content": "Using Fibonacci tools for entry, exit, and targets."},
            {"id": "IS-003", "title": "Indicator-Based Strategies", "xp_reward": 15, "content": "Advanced uses of RSI, MACD, Moving Averages."},
            {"id": "IS-004", "title": "Multi-Timeframe Analysis", "xp_reward": 20, "content": "Aligning higher timeframe trends with lower timeframe entries."},
            {"id": "IS-005", "title": "Correlation Trading", "xp_reward": 20, "content": "Understanding currency correlations to manage risk and find opportunities."},
        ]
    },
    "Trading Psychology & Risk Management": {
        "description": "Master the mental game and protect your capital.",
        "topics": [
            {"id": "PS-001", "title": "The Trader's Mindset", "xp_reward": 10, "content": "Emotional discipline, avoiding common psychological pitfalls."},
            {"id": "PS-002", "title": "Risk-Reward Ratios & Position Sizing", "xp_reward": 15, "content": "Calculate appropriate lot sizes and R:R."},
            {"id": "PS-003", "title": "Developing a Trading Plan", "xp_reward": 20, "content": "Structured approach to defining rules, goals, and journaling."},
            {"id": "PS-004", "title": "Journaling for Improvement", "xp_reward": 15, "content": "Using trade journal data for consistent learning and improvement."},
        ]
    }
}


@router.get("/", response_class=HTMLResponse, name="academy_page")
async def read_academy_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session) # Handles auth & daily XP
):
    page_info = {
        'title': 'Zenvo Academy',
        'icon': 'academy_icon.png', # Placeholder icon
        'caption': 'Learn, grow, and master the art of trading.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Get completed topics from the user's profile
    completed_topics = set(current_user.completed_courses_json or []) # Ensure it's a set for efficient lookup

    # Add completion status to each topic
    courses_with_completion_status = {}
    for course_name, course_data in ACADEMY_COURSES.items():
        processed_topics = []
        for topic in course_data["topics"]:
            topic_unique_id = f"{course_name}::{topic['id']}" # Unique identifier for topic
            topic_copy = topic.copy()
            topic_copy['is_completed'] = topic_unique_id in completed_topics
            topic_copy['unique_id'] = topic_unique_id # Add unique ID to topic for form submission
            processed_topics.append(topic_copy)
        
        courses_with_completion_status[course_name] = {
            "description": course_data["description"],
            "topics": processed_topics
        }

    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "academy_courses": courses_with_completion_status, # Includes completion status
        
        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("academy.html", context)


@router.post("/complete_topic", response_class=RedirectResponse, name="complete_academy_topic")
async def complete_academy_topic(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    topic_unique_id: str = Form(...) # The "CourseName::TopicID" string
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    course_name, topic_id = topic_unique_id.split('::', 1) # Split into course and topic ID

    # Find the topic in our mock ACADEMY_COURSES
    xp_reward = 0
    topic_title = "Unknown Topic"
    if course_name in ACADEMY_COURSES:
        for topic in ACADEMY_COURSES[course_name]["topics"]:
            if topic['id'] == topic_id:
                xp_reward = topic['xp_reward']
                topic_title = topic['title']
                break

    if topic_unique_id in current_user.completed_courses_json:
        request.session["message"] = f"Topic '{topic_title}' already marked as complete."
        request.session["message_type"] = "info"
        return RedirectResponse(url=request.url_for("academy_page"), status_code=302)

    # Add to completed topics and award XP
    current_user.completed_courses_json.append(topic_unique_id)
    # Using 'award_xp_and_update_db' which will also handle level ups and logging.
    await award_xp_and_update_db(db, current_user, xp_reward, f"Completed Academy topic: '{topic_title}'")
    
    # We commit XP and completed_courses_json separately or rely on award_xp_and_update_db handling the full User object.
    # `award_xp_and_update_db` does add(user) and commit() for XP-related changes, 
    # but since `completed_courses_json` is part of the `User` object, adding `user` and `commit` again here
    # ensures this specific change (to `completed_courses_json`) is saved, as the XP function
    # doesn't inherently know about all potential modifications to the `User` object
    # that occur outside its XP calculations.
    # To be safest, we commit `user` changes after modifying other parts, then call XP.
    # OR, ensure `award_xp_and_update_db` updates the *same* `user` object in the session.
    db.add(current_user) # Add updated user object to session for persistence
    await db.commit() # Commit changes to completed_courses_json
    await db.refresh(current_user) # Refresh in case other things (XP, level) were changed.


    request.session["message"] = f"Congratulations! You completed '{topic_title}' and gained {xp_reward} XP! 🎉"
    request.session["message_type"] = "success"
    request.session["balloons"] = True # Trigger client-side confetti

    return RedirectResponse(url=request.url_for("academy_page"), status_code=302)