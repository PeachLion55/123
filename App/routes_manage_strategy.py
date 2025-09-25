# app/routes_manage_strategy.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update

from ..database import get_db
from ..models import User, Strategy # Your SQLAlchemy models
from ..schemas import StrategyCreate # Pydantic schema for strategy creation
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    award_xp_and_update_db
)
from .. import constants # Although not directly used by Strategy itself, good to include.

router = APIRouter(
    prefix="/manage-strategy",
    tags=["Manage My Strategy"]
)

# Jinja2Templates dependency from main.py
async def get_templates_dependency(request: Request):
    return request.app.state.templates


# Main GET route for the Manage Strategy page
@router.get("/", response_class=HTMLResponse, name="manage_strategy_page")
async def read_manage_strategy(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session) # Ensures authentication
):
    page_info = {
        'title': 'Manage My Strategy',
        'icon': 'strategy.png', # Placeholder icon
        'caption': 'Define, review, and refine your trading strategies.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Fetch all strategies for the current user
    strategies_result = await db.execute(
        select(Strategy)
        .where(Strategy.user_id == current_user.id)
        .order_by(Strategy.date_added.desc(), Strategy.id.desc())
    )
    strategies = strategies_result.scalars().all()

    # Prepare strategies for display in the template
    processed_strategies = []
    for strat in strategies:
        strat_dict = strat.model_dump() # Use Pydantic's model_dump for easy conversion
        strat_dict['formatted_date_added'] = strat.date_added.strftime('%Y-%m-%d')
        processed_strategies.append(strat_dict)

    # Handle editing mode state
    editing_strategy_id = request.session.pop("editing_strategy_id", None)
    editing_strategy_data: Optional[Dict[str, Any]] = None

    if editing_strategy_id:
        strategy_to_edit_result = await db.execute(
            select(Strategy).where(Strategy.id == editing_strategy_id, Strategy.user_id == current_user.id)
        )
        strategy_to_edit_model = strategy_to_edit_result.scalars().first()
        if strategy_to_edit_model:
            editing_strategy_data = strategy_to_edit_model.model_dump()
            editing_strategy_data['date_added_str'] = strategy_to_edit_model.date_added.strftime('%Y-%m-%d')
        else:
            request.session["message"] = "Strategy not found for editing or permission denied."
            request.session["message_type"] = "error"
            editing_strategy_id = None # Clear invalid state

    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "strategies": processed_strategies,
        
        "editing_strategy_id": editing_strategy_id, # ID of the strategy being edited
        "editing_strategy_data": editing_strategy_data, # Data to pre-fill the edit form

        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("manage_strategy.html", context)


# POST endpoint for adding a new strategy
@router.post("/add_strategy", response_class=RedirectResponse, name="add_strategy_post")
async def add_strategy(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    name: str = Form(...),
    description: Optional[str] = Form(None),
    entry_rules: Optional[str] = Form(None),
    exit_rules: Optional[str] = Form(None),
    risk_management: Optional[str] = Form(None)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    if not name.strip():
        request.session["message"] = "Strategy name cannot be empty."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)

    new_strategy_data = StrategyCreate(
        name=name.strip(),
        description=description.strip() if description else None,
        entry_rules=entry_rules.strip() if entry_rules else None,
        exit_rules=exit_rules.strip() if exit_rules else None,
        risk_management=risk_management.strip() if risk_management else None
    )

    new_strategy = Strategy(user_id=current_user.id, **new_strategy_data.model_dump())
    
    db.add(new_strategy)
    await db.commit()
    await db.refresh(new_strategy)

    await award_xp_and_update_db(db, current_user, 10, f"Defined a new strategy: '{new_strategy.name}'")

    request.session["message"] = f"Strategy '{new_strategy.name}' added successfully! 🎉 You gained 10 XP!"
    request.session["message_type"] = "success"
    request.session["balloons"] = True # For client-side confetti

    return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)


# POST endpoint to enable editing for a specific strategy (stores strategy_id in session)
@router.post("/edit_strategy/{strategy_id}", response_class=RedirectResponse, name="enable_edit_strategy_mode")
async def enable_edit_strategy_mode(
    request: Request,
    strategy_id: int, # SQLAlchemy primary key ID
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    request.session["editing_strategy_id"] = strategy_id
    return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)


# POST endpoint for updating an existing strategy
@router.post("/update_strategy/{strategy_id}", response_class=RedirectResponse, name="update_strategy_post")
async def update_strategy(
    request: Request,
    strategy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    name: str = Form(...),
    description: Optional[str] = Form(None),
    entry_rules: Optional[str] = Form(None),
    exit_rules: Optional[str] = Form(None),
    risk_management: Optional[str] = Form(None)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    strategy_to_update_result = await db.execute(
        select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == current_user.id)
    )
    strategy_to_update = strategy_to_update_result.scalars().first()

    if not strategy_to_update:
        request.session["message"] = "Strategy not found for update or you don't have permission."
        request.session["message_type"] = "error"
        request.session.pop("editing_strategy_id", None) # Clear edit mode if error
        return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)

    if not name.strip():
        request.session["message"] = "Strategy name cannot be empty."
        request.session["message_type"] = "error"
        request.session["editing_strategy_id"] = strategy_id # Keep editing mode open on validation error
        return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)

    strategy_to_update.name = name.strip()
    strategy_to_update.description = description.strip() if description else None
    strategy_to_update.entry_rules = entry_rules.strip() if entry_rules else None
    strategy_to_update.exit_rules = exit_rules.strip() if exit_rules else None
    strategy_to_update.risk_management = risk_management.strip() if risk_management else None

    db.add(strategy_to_update)
    await db.commit()
    await db.refresh(strategy_to_update)

    await award_xp_and_update_db(db, current_user, 3, f"Updated strategy: '{strategy_to_update.name}'")

    request.session["message"] = f"Strategy '{strategy_to_update.name}' updated successfully! You gained 3 XP for refinement!"
    request.session["message_type"] = "success"
    request.session.pop("editing_strategy_id", None) # Exit editing mode on successful update

    return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)


# POST endpoint to delete a strategy
@router.post("/delete_strategy/{strategy_id}", response_class=RedirectResponse, name="delete_strategy_post")
async def delete_strategy(
    request: Request,
    strategy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    strategy_to_delete_result = await db.execute(
        select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == current_user.id)
    )
    strategy_to_delete = strategy_to_delete_result.scalars().first()

    if not strategy_to_delete:
        request.session["message"] = "Strategy not found for deletion or you don't have permission."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)

    deleted_strategy_name = strategy_to_delete.name
    
    await db.delete(strategy_to_delete)
    await db.commit()

    request.session["message"] = f"Strategy '{deleted_strategy_name}' deleted."
    request.session["message_type"] = "info"
    request.session.pop("editing_strategy_id", None) # Clear edit mode if it was active for this item

    return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)


# POST endpoint to cancel editing without saving (clears session state)
@router.post("/cancel_edit_strategy", response_class=RedirectResponse, name="cancel_edit_strategy_post")
async def cancel_edit_strategy(
    request: Request,
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    request.session.pop("editing_strategy_id", None) 
    request.session["message"] = "Strategy editing cancelled."
    request.session["message_type"] = "info"

    return RedirectResponse(url=request.url_for("manage_strategy_page"), status_code=302)