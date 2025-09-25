# app/routes_account.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from ..database import get_db
from ..models import User # User model contains all account-related settings
from ..schemas import UserPasswordResetRequest, UserPasswordReset # Pydantic for password reset
from ..auth import get_current_user_from_session, request_password_reset, reset_password, get_password_hash
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    award_xp_and_update_db
)
from .. import constants # Not heavily used here, but keeps pattern.

router = APIRouter(
    prefix="/account",
    tags=["My Account"]
)

# Jinja2Templates dependency from main.py
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# Available timezones for user selection (simplified list for example)
AVAILABLE_TIMEZONES = [
    "UTC", "America/New_York", "Europe/London", "Asia/Tokyo", "Australia/Sydney",
    "Asia/Shanghai", "Europe/Berlin", "Europe/Paris"
]

@router.get("/", response_class=HTMLResponse, name="account_settings_page")
async def read_account_settings(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session) # Handles auth & daily XP
):
    page_info = {
        'title': 'My Account',
        'icon': 'profile_icon.png', # Placeholder icon
        'caption': 'Manage your profile, settings, and track your progress.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)
    
    # Process XP Log for display
    processed_xp_log = []
    for entry in current_user.xp_log_json:
        entry_copy = entry.copy()
        if 'date' in entry_copy and isinstance(entry_copy['date'], str):
            # Convert string date back to date object for Jinja2's date formatting
            entry_copy['date'] = datetime.strptime(entry_copy['date'], '%Y-%m-%d').date()
        processed_xp_log.append(entry_copy)
    # Sort by date for chronological display (if not already sorted by model)
    processed_xp_log.sort(key=lambda x: x['date'], reverse=True)


    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        
        "available_timezones": AVAILABLE_TIMEZONES,
        "xp_log": processed_xp_log,
        "badges": current_user.badges_json, # Already list of strings

        # For rendering default session timing form fields (using safe .get() on JSONB dict)
        "sydney_start": current_user.session_timings_json.get("Sydney", {}).get("start"),
        "sydney_end": current_user.session_timings_json.get("Sydney", {}).get("end"),
        "tokyo_start": current_user.session_timings_json.get("Tokyo", {}).get("start"),
        "tokyo_end": current_user.session_timings_json.get("Tokyo", {}).get("end"),
        "london_start": current_user.session_timings_json.get("London", {}).get("start"),
        "london_end": current_user.session_timings_json.get("London", {}).get("end"),
        "new_york_start": current_user.session_timings_json.get("New York", {}).get("start"),
        "new_york_end": current_user.session_timings_json.get("New York", {}).get("end"),


        # Placeholder for subscription status (replace with actual logic)
        "subscription_status": "Free Tier", 

        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("account.html", context)


@router.post("/update_profile", response_class=RedirectResponse, name="update_user_profile")
async def update_user_profile(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    nickname: str = Form(...),
    user_timezone: str = Form(...),
    sydney_start: int = Form(...), sydney_end: int = Form(...),
    tokyo_start: int = Form(...), tokyo_end: int = Form(...),
    london_start: int = Form(...), london_end: int = Form(...),
    new_york_start: int = Form(...), new_york_end: int = Form(...),
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    # Basic validation
    if not nickname.strip():
        request.session["message"] = "Nickname cannot be empty."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("account_settings_page"), status_code=302)
    
    # Update simple fields
    current_user.nickname = nickname.strip()
    current_user.user_timezone = user_timezone
    
    # Update complex JSONB for session timings
    new_session_timings = {
        "Sydney": {"start": sydney_start, "end": sydney_end},
        "Tokyo": {"start": tokyo_start, "end": tokyo_end},
        "London": {"start": london_start, "end": london_end},
        "New York": {"start": new_york_start, "end": new_york_end}
    }
    current_user.session_timings_json = new_session_timings

    db.add(current_user)
    await db.commit()
    await db.refresh(current_user) # Refresh the user object after commit

    await award_xp_and_update_db(db, current_user, 5, "Updated profile settings")

    request.session["message"] = "Profile updated successfully! (+5 XP)"
    request.session["message_type"] = "success"
    request.session["notification"] = "Your profile settings have been updated!"

    return RedirectResponse(url=request.url_for("account_settings_page"), status_code=302)


@router.get("/reset-password", response_class=HTMLResponse, name="request_password_reset_page")
async def show_request_password_reset_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
):
    context = {
        "request": request,
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "token_sent": request.session.pop("token_sent", False), # Flag to show success message if token sent
    }
    return templates.TemplateResponse("password_reset.html", context)

@router.post("/request_password_reset", response_class=RedirectResponse, name="post_request_password_reset")
async def post_request_password_reset(
    request: Request,
    db: AsyncSession = Depends(get_db),
    email: str = Form(...)
):
    # This function uses the auth.py placeholder. In a real app, this sends an email.
    success = await request_password_reset(db, email) 
    
    if success:
        request.session["message"] = "If an account with that email exists, a password reset link has been sent."
        request.session["message_type"] = "info"
        request.session["token_sent"] = True # To update UI on redirect
    else:
        # This branch might only be hit if internal error in placeholder, not for user not found
        request.session["message"] = "Failed to process password reset request."
        request.session["message_type"] = "error"
    
    return RedirectResponse(url=request.url_for("request_password_reset_page"), status_code=302)

@router.get("/reset-password-confirm", response_class=HTMLResponse, name="confirm_password_reset_page")
async def show_confirm_password_reset_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    token: str = "mock_reset_token" # Query parameter or hidden field. IMPORTANT: Real app requires dynamic token validation
):
    context = {
        "request": request,
        "token": token, # Pass token to form to be submitted with new password
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
    }
    # For now, assumes /reset-password-confirm?token=<valid_token> or hidden token.
    return templates.TemplateResponse("password_reset_confirm.html", context)


@router.post("/reset_password_confirm", response_class=RedirectResponse, name="post_reset_password_confirm")
async def post_reset_password_confirm(
    request: Request,
    db: AsyncSession = Depends(get_db),
    token: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...)
):
    if new_password != confirm_password:
        request.session["message"] = "Passwords do not match."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("confirm_password_reset_page") + f"?token={token}", status_code=302)
    
    # Validate password complexity here if desired (e.g., length, characters)
    if len(new_password) < 8:
        request.session["message"] = "Password must be at least 8 characters long."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("confirm_password_reset_page") + f"?token={token}", status_code=302)

    success = await reset_password(db, token, new_password) # Uses the auth.py placeholder logic
    
    if success:
        request.session["message"] = "Your password has been reset successfully. Please log in."
        request.session["message_type"] = "success"
        # Redirect to login page after successful password reset
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    else:
        request.session["message"] = "Invalid or expired password reset token."
        request.session["message_type"] = "error"
        # If reset failed, send back to confirm page to re-try or link back to request page
        return RedirectResponse(url=request.url_for("confirm_password_reset_page") + f"?token={token}", status_code=302)