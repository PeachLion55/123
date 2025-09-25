# app/routes_community.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional
import logging
import pytz # For potential timezone specific filtering of messages later
import uuid # For unique IDs

from fastapi import APIRouter, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import User, TradeIdea, CommunityTemplate, ChatMessage
from ..schemas import TradeIdeaCreate, CommunityTemplateCreate, ChatMessageCreate
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    save_uploaded_image, delete_image_file, award_xp_and_update_db,
    get_user_chat_nickname_color # This utility must exist in utils.py
)
from .. import constants

router = APIRouter(
    prefix="/community",
    tags=["Community Chatroom & Sharing"]
)

# Jinja2Templates dependency from main.py
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# --- Global Chat Channel Configuration ---
CHAT_CHANNELS = ["General Discussion", "Trade Setups", "Daily Reflections", "Psychology Talk"]


@router.get("/", response_class=HTMLResponse, name="community_page")
async def read_community_page(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session), # Ensures authentication
    active_tab: str = "chatroom", # Default to chatroom tab
    chat_channel: str = CHAT_CHANNELS[0] # Default chat channel, or from query param
):
    page_info = {
        'title': 'Community',
        'icon': 'community_icon.png', # Placeholder icon
        'caption': 'Connect with fellow traders, share ideas, and grow together.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)
    
    # --- Chatroom Data ---
    chatroom_rules_accepted = current_user.chatroom_rules_accepted
    current_user_nickname, current_user_color = await get_user_chat_nickname_color(db, current_user.id)

    # Fetch recent messages for the active channel (or default channel)
    chat_messages_result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.channel == chat_channel)
        .order_by(ChatMessage.timestamp.asc()) # Display older messages first in the log
        .limit(100) # Limit messages for performance
    )
    chat_messages = chat_messages_result.scalars().all()
    
    # Process messages for display, adding dynamic nickname color
    processed_chat_messages = []
    for msg in chat_messages:
        # Re-get the color for each message author to handle dynamic assignment and display
        _, author_color = await get_user_chat_nickname_color(db, msg.user_id) 
        msg_dict = msg.model_dump()
        msg_dict['author_display_name'] = msg.nickname_display
        msg_dict['author_color'] = author_color
        msg_dict['formatted_timestamp'] = msg.timestamp.strftime('%H:%M:%S')
        processed_chat_messages.append(msg_dict)


    # --- Trade Ideas Data ---
    # Fetch all trade ideas, for a public/community board. If you want *only* user's ideas, add user_id filter.
    trade_ideas_result = await db.execute(
        select(TradeIdea)
        .order_by(TradeIdea.timestamp.desc()) # Order latest first
        .limit(50) # Limit total ideas to display
    )
    trade_ideas = trade_ideas_result.scalars().all()


    # --- Community Templates Data ---
    # Fetch all community templates for display.
    community_templates_result = await db.execute(
        select(CommunityTemplate)
        .order_by(CommunityTemplate.timestamp.desc())
        .limit(50) # Limit total templates to display
    )
    community_templates = community_templates_result.scalars().all()
    
    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "active_tab": active_tab, # Passed back to Jinja for active tab UI

        # Chatroom context
        "chat_channels": CHAT_CHANNELS,
        "current_chat_channel": chat_channel,
        "chatroom_rules_accepted": chatroom_rules_accepted,
        "chat_messages": processed_chat_messages,
        "current_user_nickname": current_user_nickname, # For own messages
        "current_user_chat_color": current_user_color, # For own messages
        
        # Trade Ideas context
        "trade_ideas": trade_ideas, # All recent ideas from community
        "all_currency_pairs": constants.ALL_CURRENCY_PAIRS,
        "trade_directions": constants.TRADE_DIRECTIONS,

        # Community Templates context
        "community_templates": community_templates, # All recent community templates
        "template_types": ["Journaling Template", "Watchlist Structure", "Risk Management Plan", "Educational Content"], # Example types

        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("community.html", context)

# --- Chatroom Endpoints ---

@router.post("/chat/message", response_class=RedirectResponse, name="post_chat_message")
async def post_chat_message_post(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    channel: str = Form(...),
    message_content: str = Form(...),
    message_type: str = Form("regular")
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    if not current_user.chatroom_rules_accepted:
        request.session["message"] = "You must accept the chatroom rules to post messages."
        request.session["message_type"] = "warning"
        return RedirectResponse(url=request.url_for("community_page") + "?active_tab=chatroom", status_code=302)

    if not message_content.strip():
        request.session["message"] = "Message cannot be empty."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("community_page") + f"?active_tab=chatroom&chat_channel={channel}", status_code=302)
    
    # Get nickname from current user for message
    nickname, _ = await get_user_chat_nickname_color(db, current_user.id) # For displaying with message
    
    new_message = ChatMessage(
        user_id=current_user.id,
        channel=channel.strip(),
        nickname_display=nickname,
        content=message_content.strip(),
        message_type=message_type.strip()
    )
    db.add(new_message)
    await db.commit()
    await db.refresh(new_message)

    # Decided to give very minimal XP for *every* chat message to prevent farming.
    # Perhaps milestone XP for first message, or X messages over time handled by separate cron.
    await award_xp_and_update_db(db, current_user, 1, "Sent a message in the community chat") # Small XP for engagement

    request.session["message"] = "Message sent!"
    request.session["message_type"] = "success"
    return RedirectResponse(url=request.url_for("community_page") + f"?active_tab=chatroom&chat_channel={channel}", status_code=302)


@router.post("/chat/accept_rules", response_class=RedirectResponse, name="accept_chatroom_rules")
async def accept_chatroom_rules_post(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    if not current_user.chatroom_rules_accepted:
        current_user.chatroom_rules_accepted = True
        db.add(current_user)
        await db.commit()
        await db.refresh(current_user)
        await award_xp_and_update_db(db, current_user, 5, "Accepted community chatroom rules")
        request.session["message"] = "Chatroom rules accepted! You can now participate in discussions. (+5 XP)"
        request.session["message_type"] = "success"
    else:
        request.session["message"] = "You have already accepted the chatroom rules."
        request.session["message_type"] = "info"

    return RedirectResponse(url=request.url_for("community_page") + "?active_tab=chatroom", status_code=302)


# --- Trade Idea Endpoints ---

@router.post("/trade_ideas/submit", response_class=RedirectResponse, name="submit_trade_idea")
async def submit_trade_idea_post(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    pair: str = Form(...),
    direction: str = Form(...),
    description: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    if not pair.strip() or not direction.strip():
        request.session["message"] = "Pair and Direction are required for a trade idea."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("community_page") + "?active_tab=trade_ideas", status_code=302)

    image_path: Optional[str] = None
    if image and image.filename:
        image_path = await save_uploaded_image(image, current_user.id, "community_images") # Images in "community_images" subfolder
        if not image_path:
            request.session["message"] = "Failed to upload image for trade idea. Idea saved without image."
            request.session["message_type"] = "warning"

    new_idea_data = TradeIdeaCreate(
        pair=pair.upper().strip(),
        direction=direction.strip(),
        description=description.strip() if description else None
    )

    new_idea = TradeIdea(
        user_id=current_user.id,
        username_display=current_user.nickname if current_user.nickname else current_user.username,
        image_path=image_path,
        **new_idea_data.model_dump()
    )
    
    db.add(new_idea)
    await db.commit()
    await db.refresh(new_idea)

    await award_xp_and_update_db(db, current_user, 15, f"Shared a trade idea for {new_idea.pair}")

    request.session["message"] = f"Trade idea for {new_idea.pair} submitted! (+15 XP) 🎉"
    request.session["message_type"] = "success"
    request.session["balloons"] = True
    return RedirectResponse(url=request.url_for("community_page") + "?active_tab=trade_ideas", status_code=302)

@router.post("/trade_ideas/delete/{idea_id}", response_class=RedirectResponse, name="delete_trade_idea")
async def delete_trade_idea_post(
    request: Request,
    idea_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    idea_to_delete_result = await db.execute(
        select(TradeIdea).where(TradeIdea.id == idea_id, TradeIdea.user_id == current_user.id)
    )
    idea_to_delete = idea_to_delete_result.scalars().first()

    if not idea_to_delete:
        request.session["message"] = "Trade idea not found or you don't have permission to delete."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("community_page") + "?active_tab=trade_ideas", status_code=302)
    
    if idea_to_delete.image_path:
        delete_image_file(idea_to_delete.image_path)

    deleted_pair = idea_to_delete.pair
    await db.delete(idea_to_delete)
    await db.commit()

    request.session["message"] = f"Trade idea for {deleted_pair} deleted."
    request.session["message_type"] = "info"
    return RedirectResponse(url=request.url_for("community_page") + "?active_tab=trade_ideas", status_code=302)


# --- Community Template Endpoints ---

@router.post("/templates/submit", response_class=RedirectResponse, name="submit_community_template")
async def submit_community_template_post(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    template_type: str = Form(...), # e.g., "Journaling", "Watchlist", "Mindset"
    name: str = Form(...),
    content: Optional[str] = Form(None)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    if not name.strip() or not template_type.strip() or not content.strip():
        request.session["message"] = "Template Type, Name, and Content are required fields."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("community_page") + "?active_tab=community_templates", status_code=302)

    new_template = CommunityTemplate(
        user_id=current_user.id,
        username_display=current_user.nickname if current_user.nickname else current_user.username,
        type=template_type.strip(),
        name=name.strip(),
        content=content.strip() if content else None
    )
    db.add(new_template)
    await db.commit()
    await db.refresh(new_template)

    await award_xp_and_update_db(db, current_user, 20, f"Contributed a community template: '{new_template.name}'")

    request.session["message"] = f"Community template '{new_template.name}' shared! (+20 XP) 🎉"
    request.session["message_type"] = "success"
    request.session["balloons"] = True
    return RedirectResponse(url=request.url_for("community_page") + "?active_tab=community_templates", status_code=302)

@router.post("/templates/delete/{template_id}", response_class=RedirectResponse, name="delete_community_template")
async def delete_community_template_post(
    request: Request,
    template_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    template_to_delete_result = await db.execute(
        select(CommunityTemplate).where(CommunityTemplate.id == template_id, CommunityTemplate.user_id == current_user.id)
    )
    template_to_delete = template_to_delete_result.scalars().first()

    if not template_to_delete:
        request.session["message"] = "Community template not found or you don't have permission to delete."
        request.session["message_type"] = "error"
        return RedirectResponse(url=request.url_for("community_page") + "?active_tab=community_templates", status_code=302)

    deleted_template_name = template_to_delete.name
    
    await db.delete(template_to_delete)
    await db.commit()

    request.session["message"] = f"Community template '{deleted_template_name}' deleted."
    request.session["message_type"] = "info"
    return RedirectResponse(url=request.url_for("community_page") + "?active_tab=community_templates", status_code=302)