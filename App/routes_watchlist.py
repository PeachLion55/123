# app/routes_watchlist.py
import datetime as dt
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import logging
import json # For JSONB conversion to/from dicts in SQLAlchemy
import os
import uuid # For unique IDs

from fastapi import APIRouter, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update

from ..database import get_db
from ..models import User, WatchlistItem # Your SQLAlchemy models
from ..schemas import WatchlistItemAnalysis # Pydantic model for nested analysis
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, 
    image_to_base_64, save_uploaded_image, delete_image_file, 
    ordinal, award_xp_and_update_db
)
from .. import constants # For ALL_CURRENCY_PAIRS, TIME_FRAMES etc.

router = APIRouter(
    prefix="/watchlist",
    tags=["My Watchlist"]
)

# Jinja2Templates must be initialized in main.py. Using dependency injection.
async def get_templates_dependency(request: Request):
    return request.app.state.templates


# Main GET route for the Watchlist page
@router.get("/", response_class=HTMLResponse, name="watchlist_page")
async def read_watchlist(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session) # Ensures authentication
):
    # get_current_user_from_session already handles redirect for unauthenticated users.

    page_info = {
        'title': 'My Watchlist',
        'icon': 'watchlist_icon.png',
        'caption': 'Track potential trade setups and monitor key currency pairs.'
    }
    
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None
    
    # User's session timings are sourced from their DB settings
    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Fetch watchlist items for the current user
    watchlist_items_result = await db.execute(
        select(WatchlistItem)
        .where(WatchlistItem.user_id == current_user.id)
        .order_by(WatchlistItem.created_at.desc())
    )
    watchlist_items = watchlist_items_result.scalars().all()
    
    # Pre-process watchlist items for easier Jinja2 rendering
    processed_watchlist_items = []
    for item in watchlist_items:
        item_dict = item.model_dump() # Using Pydantic's model_dump() for cleanliness
        item_dict['formatted_created_at'] = None
        if item.created_at:
            day_with_ordinal = ordinal(item.created_at.day)
            item_dict['formatted_created_at'] = item.created_at.strftime(f"%A {day_with_ordinal} %B %Y")
        # analyses_json is already a list of dicts, no further processing for Jinja is usually needed here
        processed_watchlist_items.append(item_dict)

    # Pop temporary form data/states from session if they exist
    # This simulates Streamlit's `st.form(clear_on_submit=True)` and also
    # carries state during partial form fills (like adding multiple analyses).
    # These would typically be cleared on a full item submit.
    new_analyses_temp = request.session.pop("new_analyses_temp", []) # Analyses temporarily staged for a new item
    editing_item_id = request.session.pop("editing_watchlist_item_id", None) # ID of item currently being edited

    # Retrieve data for item being edited if `editing_item_id` is set
    editing_item_data: Optional[Dict[str, Any]] = None
    if editing_item_id:
        item_to_edit_result = await db.execute(
            select(WatchlistItem).where(WatchlistItem.id == editing_item_id, WatchlistItem.user_id == current_user.id)
        )
        item_to_edit_model = item_to_edit_result.scalars().first()
        if item_to_edit_model:
            editing_item_data = item_to_edit_model.model_dump()
            # If the user clicks 'edit' then tries to add new analyses without saving the original,
            # this clears potential "new_analyses_temp" confusion which is for *new* items only.
            # Analyses for existing item will come directly from item_to_edit_model.analyses_json.
        else:
            # If editing_item_id was set but item not found/unauthorized
            request.session["message"] = "Watchlist item not found for editing."
            request.session["message_type"] = "error"
            request.session.pop("editing_watchlist_item_id", None) # Clear invalid state

    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "watchlist_items": processed_watchlist_items,
        "all_currency_pairs": constants.ALL_CURRENCY_PAIRS,
        "timeframe_options": constants.TIME_FRAMES,
        
        "new_analyses_temp": new_analyses_temp, # For showing pending analyses in ADD form
        "editing_item_id": editing_item_id, # For highlighting or enabling edit mode for a specific item
        "editing_item_data": editing_item_data, # For pre-filling the edit form

        # Flash messages from redirects
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False), # To trigger client-side confetti
        "notification": request.session.pop("notification", None), # For general notices like daily XP
        "notification_type": request.session.pop("notification_type", "info"),
    }

    return templates.TemplateResponse("watchlist.html", context)


# Endpoint for adding a new watchlist item (Main form submission)
@router.post("/add_item", response_class=RedirectResponse, name="add_watchlist_item_post")
async def add_watchlist_item(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    pair: str = Form(...),
    image: Optional[UploadFile] = File(None), # Handles file upload
    when_to_enter: Optional[str] = Form(None),
    when_to_exit: Optional[str] = Form(None),
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    # Retrieve temporary analyses that might have been added separately via JS or partial form submits
    analyses_data_from_session = request.session.pop("new_analyses_temp", []) 
    
    if not pair.strip():
        request.session["message"] = "Currency Pair is a required field."
        request.session["message_type"] = "error"
        # Restore temporary analyses for re-rendering form, if not empty
        if analyses_data_from_session:
            request.session["new_analyses_temp"] = analyses_data_from_session 
        return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

    image_path: Optional[str] = None
    if image and image.filename:
        image_path = await save_uploaded_image(image, current_user.id, "watchlist_images")
        if not image_path:
            request.session["message"] = "Failed to upload image for the new watchlist item. Item saved without image."
            request.session["message_type"] = "warning"
    
    db_item = WatchlistItem(
        user_id=current_user.id,
        pair=pair.upper(),
        analyses_json=analyses_data_from_session, # Using validated data from session
        image_path=image_path,
        when_to_enter=when_to_enter.strip() if when_to_enter else None,
        when_to_exit=when_to_exit.strip() if when_to_exit else None
    )
    db.add(db_item)
    await db.commit()
    await db.refresh(db_item) # Get auto-generated ID etc.

    await award_xp_and_update_db(db, current_user, 5, f"Added {db_item.pair} to watchlist")

    request.session["message"] = f"Watchlist item '{db_item.pair}' added! You gained 5 XP! 🎉"
    request.session["message_type"] = "success"
    request.session["balloons"] = True # To trigger client-side confetti

    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

# Endpoint for adding temporary analyses to session for the "Add new item" form
# This acts as an "Add analysis to current new item form" button and is not for updating existing items.
@router.post("/add_temp_analysis", response_class=RedirectResponse, name="add_temp_analysis_post")
async def add_temp_analysis_to_session(
    request: Request,
    current_user: User = Depends(get_current_user_from_session),
    timeframe: str = Form(...),
    description: str = Form(...)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    if description.strip():
        # Store in session state as Pydantic validated object for consistency
        new_analysis = WatchlistItemAnalysis(timeframe=timeframe, description=description.strip()).model_dump()
        current_temp_analyses = request.session.setdefault("new_analyses_temp", [])
        current_temp_analyses.append(new_analysis)
        request.session["new_analyses_temp"] = current_temp_analyses
        request.session["message"] = f"Analysis for {timeframe} added to new item."
        request.session["message_type"] = "info"
    else:
        request.session["message"] = "Please provide a description for the timeframe analysis."
        request.session["message_type"] = "warning"

    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)


# Endpoint for enabling edit mode for a specific watchlist item
@router.post("/enable_edit_item/{item_id}", response_class=RedirectResponse, name="enable_edit_watchlist_item_post")
async def enable_edit_watchlist_item(
    request: Request,
    item_id: int, # This is the DB ID, not the external UUID from Streamlit
    current_user: User = Depends(get_current_user_from_session) # Ensures authentication
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
        
    request.session["editing_watchlist_item_id"] = item_id # Store DB ID of item to edit
    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)


# Endpoint for saving edits to a watchlist item
@router.post("/update_item/{item_id}", response_class=RedirectResponse, name="update_watchlist_item_post")
async def update_watchlist_item(
    request: Request,
    item_id: int, # SQLAlchemy primary key ID
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    pair: str = Form(...), # Include pair to allow editing if necessary (though primary key lookup handles)
    updated_analyses_json_str: str = Form(..., alias="analyses_json"), # JSON string from client-side JS
    when_to_enter: Optional[str] = Form(None),
    when_to_exit: Optional[str] = Form(None),
    new_image: Optional[UploadFile] = File(None),
    delete_current_image: bool = Form(False) # Checkbox from client
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    item_to_update_result = await db.execute(
        select(WatchlistItem).where(WatchlistItem.id == item_id, WatchlistItem.user_id == current_user.id)
    )
    item_to_update = item_to_update_result.scalars().first()

    if not item_to_update:
        request.session["message"] = "Watchlist item not found or you don't have permission."
        request.session["message_type"] = "error"
        request.session["editing_watchlist_item_id"] = item_id # Keep editing mode open if error related to ID
        return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

    try:
        updated_analyses_data_list = json.loads(updated_analyses_json_str)
        # Validate each item in the list against WatchlistItemAnalysis schema
        validated_analyses = [WatchlistItemAnalysis.model_validate(a).model_dump() for a in updated_analyses_data_list]
    except (json.JSONDecodeError, ValueError) as e:
        request.session["message"] = f"Invalid analysis data provided: {e}"
        request.session["message_type"] = "error"
        request.session["editing_watchlist_item_id"] = item_id # Keep editing mode open on error
        return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

    # Handle image deletion/new upload
    if delete_current_image and item_to_update.image_path:
        delete_image_file(item_to_update.image_path)
        item_to_update.image_path = None
    
    if new_image and new_image.filename:
        # If there's an existing image not marked for deletion, replace it.
        # This covers cases where `delete_current_image` is false but a `new_image` is provided.
        if item_to_update.image_path:
            delete_image_file(item_to_update.image_path) 
        new_image_path = await save_uploaded_image(new_image, current_user.id, "watchlist_images")
        if not new_image_path:
            request.session["message"] = "Failed to upload new image. Updates partially saved."
            request.session["message_type"] = "warning"
        else:
            item_to_update.image_path = new_image_path
    
    # Update other fields
    item_to_update.pair = pair.upper()
    item_to_update.analyses_json = validated_analyses
    item_to_update.when_to_enter = when_to_enter.strip() if when_to_enter else None
    item_to_update.when_to_exit = when_to_exit.strip() if when_to_exit else None

    db.add(item_to_update)
    await db.commit()
    await db.refresh(item_to_update)

    # Optionally award XP for updating complex item (if it's a significant edit)
    # This might require comparing old vs new hashes of content to avoid spamming XP
    # For now, simple text updates don't trigger specific XP to keep it lean.
    # Awarded on initial creation, so a manual update could get a minor XP if a change log is maintained.
    # A generic "Watchlist Item Update" XP (e.g. 2-3 XP) could be added here.

    request.session["message"] = f"Watchlist item '{item_to_update.pair}' updated successfully!"
    request.session["message_type"] = "success"
    request.session.pop("editing_watchlist_item_id", None) # Exit editing mode on success

    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)


# Endpoint for deleting a watchlist item
@router.post("/delete_item/{item_id}", response_class=RedirectResponse, name="delete_watchlist_item_post")
async def delete_watchlist_item(
    request: Request,
    item_id: int, # SQLAlchemy primary key
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    item_to_delete_result = await db.execute(
        select(WatchlistItem).where(WatchlistItem.id == item_id, WatchlistItem.user_id == current_user.id)
    )
    item_to_delete = item_to_delete_result.scalars().first()

    if not item_to_delete:
        request.session["message"] = "Watchlist item not found or you don't have permission."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

    deleted_pair_name = item_to_delete.pair
    if item_to_delete.image_path:
        delete_image_file(item_to_delete.image_path) # Delete associated image file

    await db.delete(item_to_delete)
    await db.commit()

    request.session["message"] = f"Watchlist item '{deleted_pair_name}' deleted."
    request.session["message_type"] = "info"
    request.session.pop("editing_watchlist_item_id", None) # Clear edit mode if it was active for this item

    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)

# Endpoint to cancel editing without saving (exit edit mode)
@router.post("/cancel_edit", response_class=RedirectResponse, name="cancel_edit_watchlist_item_post")
async def cancel_edit_watchlist_item(
    request: Request,
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    # Remove the editing flag from session
    request.session.pop("editing_watchlist_item_id", None) 
    request.session["message"] = "Editing cancelled."
    request.session["message_type"] = "info"

    return RedirectResponse(url=request.url_for("watchlist_page"), status_code=302)