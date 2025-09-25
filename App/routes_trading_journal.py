# app/routes_trading_journal.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import logging
import uuid
import os
import json # For JSON parsing from form submissions
import math

import pandas as pd
import numpy as np

from fastapi import APIRouter, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update

from ..database import get_db
from ..models import User, Trade # Your SQLAlchemy models
from ..schemas import TradeCreate, TradeUpdate # Pydantic schemas for validation/response
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, 
    image_to_base_64, save_uploaded_image, delete_image_file,
    award_xp_and_update_db, update_journaling_streak,
    award_xp_for_notes_added_if_changed, check_and_award_trade_milestones,
    check_and_award_performance_milestones,
    format_currency_amount, format_percentage, calculate_percent_gain_to_recover
)
from ..charts import (
    generate_equity_curve, 
    generate_pnl_by_symbol_chart,
    generate_trades_by_type_pie, # Assuming you also want to show this
    generate_edge_finder_bar_chart, # For future extension in performance if needed
)
from .. import constants # For ALL_CURRENCY_PAIRS, TRADE_OUTCOMES etc.

router = APIRouter(
    prefix="/trading-journal",
    tags=["My Trading Journal"]
)

# Jinja2Templates must be initialized in main.py. Using dependency injection.
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# Main GET route for the Trading Journal page
@router.get("/", response_class=HTMLResponse, name="trading_journal_page")
async def read_trading_journal(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session), # Ensures authentication
    active_tab: str = "log_new_trade", # Query param for active tab. Streamlit usually default to first element.
    # Filter parameters as query parameters to allow redirect to keep filters
    filter_outcome: Optional[List[str]] = None, # Can be multiple, e.g., ?filter_outcome=Win&filter_outcome=Loss
    filter_symbol: Optional[List[str]] = None,
    filter_direction: Optional[List[str]] = None,
    filter_tag: Optional[List[str]] = None
):
    # Dependency `get_current_user_from_session` handles redirect if not authenticated.
    page_info = {
        'title': 'My Trading Journal',
        'icon': 'trading_journal.png',
        'caption': 'A streamlined interface for professional trade analysis.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    # Top header / Sidebar context (XP, Level, Market Sessions)
    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)
    
    # --- Data for Log New Trade Form ---
    all_pairs_options = constants.ALL_CURRENCY_PAIRS
    all_directions_options = constants.TRADE_DIRECTIONS
    all_outcomes_options = constants.TRADE_OUTCOMES

    # --- Data for Trade Playbook (All User Trades) ---
    all_user_trades_result = await db.execute(
        select(Trade).where(Trade.user_id == current_user.id)
        .order_by(Trade.trade_date.desc(), Trade.id.desc()) # Order latest first
    )
    all_user_trades_models: List[Trade] = all_user_trades_result.scalars().all()
    
    # Pre-process `all_user_trades_models` into a DataFrame for efficient analytics and to gather filter options
    trades_df_all = pd.DataFrame([trade.model_dump() for trade in all_user_trades_models])
    
    # Extract unique filter options from *all* trades (before filtering)
    unique_symbols = sorted(trades_df_all['symbol'].unique().tolist()) if not trades_df_all.empty else []
    unique_directions = sorted(trades_df_all['direction'].unique().tolist()) if not trades_df_all.empty else []
    unique_outcomes = sorted(trades_df_all['outcome'].unique().tolist()) if not trades_df_all.empty else []
    
    all_unique_tags = []
    if not trades_df_all.empty and 'tags_json' in trades_df_all.columns:
        for tags_list in trades_df_all['tags_json'].dropna():
            all_unique_tags.extend(tags_list)
    all_unique_tags = sorted(list(set(all_unique_tags)))

    # Apply filters passed as query parameters for the "Trade Playbook" and "Analytics" tabs
    filtered_trades_df = trades_df_all.copy()
    
    if filter_outcome:
        filtered_trades_df = filtered_trades_df[filtered_trades_df['outcome'].isin(filter_outcome)]
    if filter_symbol:
        filtered_trades_df = filtered_trades_df[filtered_trades_df['symbol'].isin(filter_symbol)]
    if filter_direction:
        filtered_trades_df = filtered_trades_df[filtered_trades_df['direction'].isin(filter_direction)]
    if filter_tag:
        # Check if any tag in `filter_tag` is present in the trade's `tags_json` list
        filtered_trades_df = filtered_trades_df[
            filtered_trades_df['tags_json'].apply(lambda trade_tags: any(tag in trade_tags for tag in filter_tag))
        ]

    # Convert filtered DataFrame back to list of dicts for template rendering
    # Also fetch the original Trade model objects for `editing_trade_info` later
    # and to display full details from the database.
    filtered_trade_ids = filtered_trades_df['id'].tolist() if not filtered_trades_df.empty else []
    
    # Retrieve SQLAlchemy models for filtered trades in order for full data access including images
    # We fetch them in the desired order, using `in_` for the IDs.
    filtered_user_trades_result = await db.execute(
        select(Trade).where(Trade.id.in_(filtered_trade_ids)).order_by(Trade.trade_date.desc(), Trade.id.desc())
    )
    filtered_user_trades_models: List[Trade] = filtered_user_trades_result.scalars().all()

    formatted_filtered_trades = []
    for trade_model in filtered_user_trades_models:
        trade_display_data = trade_model.model_dump()
        trade_display_data['trade_date_str'] = trade_model.trade_date.strftime('%A, %d %B %Y')
        trade_display_data['tags_str'] = ', '.join(trade_model.tags_json) if trade_model.tags_json else 'None'
        
        # UI/CSS classes for display logic
        trade_display_data['outcome_label_class'] = "text-success" if trade_model.outcome == 'Win' else ("text-danger" if trade_model.outcome == 'Loss' else "text-info")
        trade_display_data['card_border_class'] = "border-success" if trade_model.outcome == 'Win' else ("border-danger" if trade_model.outcome == 'Loss' else "border-secondary")
        trade_display_data['pnl_display_color'] = "var(--bs-success-rgb)" if trade_model.pnl >= 0 else "var(--bs-danger-rgb)" # CSS custom properties
        
        trade_display_data['rr_formatted'] = f"{trade_model.rr:.2f}R" if trade_model.rr is not None else "N/A"
        trade_display_data['pnl_formatted'] = format_currency_amount(trade_model.pnl)
        trade_display_data['lots_formatted'] = f"{trade_model.lots:,.2f} lots" if trade_model.lots is not None else "N/A"

        formatted_filtered_trades.append(trade_display_data)

    # --- Handling Editing Trade Mode (Session state for form pre-fill) ---
    editing_trade_id = request.session.pop("editing_trade_id", None)
    editing_trade_info: Optional[Dict[str, Any]] = None

    if editing_trade_id:
        # Fetch the full trade data for the one being edited
        editing_trade_result = await db.execute(
            select(Trade).where(Trade.id == editing_trade_id, Trade.user_id == current_user.id)
        )
        trade_to_edit_model = editing_trade_result.scalars().first()
        if trade_to_edit_model:
            editing_trade_info = trade_to_edit_model.model_dump()
            # Special formatting/defaults for form fields
            editing_trade_info['trade_date_str'] = trade_to_edit_model.trade_date.strftime('%Y-%m-%d')
            editing_trade_info['tags_json_str'] = ', '.join(trade_to_edit_model.tags_json) # For text input
        else:
            request.session["message"] = "Trade not found for editing or permission denied."
            request.session["message_type"] = "error"
            editing_trade_id = None # Clear editing state if trade not found

    # --- Data for Analytics Dashboard ---
    df_for_analytics = filtered_trades_df.copy() # Use the filtered DF for analytics if filters are applied

    # Initialize all metrics to default values
    total_pnl = 0.0
    win_rate_val = 0.0
    profit_factor_val = 0.0
    avg_win_val = 0.0
    avg_loss_val = 0.0
    total_trades_count = 0
    sharpe_ratio_val = 0.0
    max_drawdown = 0.0
    recovery_gain_needed = 0.0

    cumulative_pnl_chart_json = None
    pnl_by_symbol_chart_json = None
    trades_by_type_pie_json = None

    if not df_for_analytics.empty and 'pnl' in df_for_analytics.columns:
        df_for_analytics['pnl'] = pd.to_numeric(df_for_analytics['pnl'], errors='coerce').fillna(0.0)
        df_for_analytics['rr'] = pd.to_numeric(df_for_analytics['rr'], errors='coerce').fillna(0.0)
        df_for_analytics['trade_date'] = pd.to_datetime(df_for_analytics['trade_date'], errors='coerce')
        
        # Filter for Win/Loss for performance specific metrics
        df_metrics = df_for_analytics[df_for_analytics['outcome'].isin(['Win', 'Loss'])].copy()

        if not df_metrics.empty and len(df_metrics) >= 1: # At least one valid trade
            total_trades_count = len(df_metrics)
            total_pnl = df_metrics['pnl'].sum()
            wins = df_metrics[df_metrics['outcome'] == 'Win']
            losses = df_metrics[df_metrics['outcome'] == 'Loss']
            
            # Profitability Metrics
            win_rate_val = (len(wins) / total_trades_count) * 100 if total_trades_count > 0 else 0.0
            
            if not wins.empty:
                avg_win_val = wins['pnl'].mean()
            
            if not losses.empty:
                avg_loss_val = losses['pnl'].mean() # This will typically be negative
            
            total_wins_sum = wins['pnl'].sum()
            total_losses_sum_abs = abs(losses['pnl'].sum()) # Ensure positive for PF denominator
            profit_factor_val = total_wins_sum / total_losses_sum_abs if total_losses_sum_abs > 0 else (float('inf') if total_wins_sum > 0 else 0.0)
            
            # Risk-Adjusted Returns
            equity_curve = df_for_analytics.sort_values(by='trade_date')['pnl'].cumsum()
            if not equity_curve.empty:
                rolling_max = equity_curve.expanding().max()
                drawdown = rolling_max - equity_curve
                if not drawdown.empty:
                    max_drawdown = drawdown.max()
                    if max_drawdown > 0 and equity_curve.max() > 0: # Ensure not dividing by zero/negative total profit
                        # Calculate gain needed to recover from maximum drawdown point to initial capital (not max equity)
                        # More precisely: from the specific point of the max drawdown back to previous peak.
                        # For a dashboard metric, simplify: if current PnL is total_pnl. 
                        # This typically needs to be tied to capital, not just pnl percentage.
                        # If max_drawdown refers to largest dip *from peak* (equity_curve.expanding().max()),
                        # and total_pnl is final balance (which max_drawdown percentage would apply *to*),
                        # this logic needs proper financial modeling for a true account drawdown %.
                        # For simplification for Streamlit like display: max_drawdown could be just max absolute negative sum.
                        
                        # Let's interpret max_drawdown as a percentage of *peak* equity, not just absolute value
                        # If it's defined as max_drawdown (float of total_pnl percentage, e.g. 0.1 for 10%), then:
                        drawdown_percentage_for_recovery = max_drawdown / (max(equity_curve) - max_drawdown) if max(equity_curve) > max_drawdown else 0.0
                        if drawdown_percentage_for_recovery < 1: # Avoid inf
                            recovery_gain_needed = calculate_percent_gain_to_recover(drawdown_percentage_for_recovery) # Function expecting float between 0 and 1
                    else:
                        recovery_gain_needed = 0.0
                
                # Sharpe Ratio: (Average daily return - Risk-free rate) / Std Dev of daily return
                # Simplified: (Average trade PnL) / Std Dev of trade PnL (for this period)
                # Assumes PnL here is 'daily return' for a portfolio perspective; adjust if trades are sporadic
                daily_returns = df_for_analytics.set_index('trade_date')['pnl'].resample('D').sum().fillna(0)
                if len(daily_returns) > 1 and daily_returns.std() > 0:
                    sharpe_ratio_val = (daily_returns.mean() - 0) / daily_returns.std() # Assume 0 risk-free rate for simplicity

            # Generate Plotly Charts (returns JSON strings)
            cumulative_pnl_chart_json = generate_equity_curve(df_for_analytics.sort_values(by='trade_date'))
            pnl_by_symbol_chart_json = generate_pnl_by_symbol_chart(df_for_analytics)
            trades_by_type_pie_json = generate_trades_by_type_pie(df_for_analytics)


    # Context for Jinja2 template
    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,

        # For "Log New Trade" Form
        "all_currency_pairs": all_pairs_options,
        "all_trade_directions": all_directions_options,
        "all_trade_outcomes": all_outcomes_options,
        
        # For "Trade Playbook" and Analytics filters
        "unique_symbols_filter": unique_symbols,
        "unique_directions_filter": unique_directions,
        "unique_outcomes_filter": unique_outcomes,
        "all_unique_tags": all_unique_tags,
        "selected_filter_outcome": filter_outcome or [], # Pass current filters back to UI
        "selected_filter_symbol": filter_symbol or [],
        "selected_filter_direction": filter_direction or [],
        "selected_filter_tag": filter_tag or [],
        "formatted_filtered_trades": formatted_filtered_trades,

        # For "Analytics Dashboard"
        "total_pnl": format_currency_amount(total_pnl),
        "total_trades_count": total_trades_count,
        "win_rate_val": format_percentage(win_rate_val / 100), # Already percentage, divide to fit formatter
        "profit_factor_val": f"{profit_factor_val:,.2f}" if profit_factor_val != float('inf') else "∞",
        "avg_win_val": format_currency_amount(avg_win_val),
        "avg_loss_val": format_currency_amount(avg_loss_val),
        "sharpe_ratio_val": f"{sharpe_ratio_val:,.2f}",
        "max_drawdown": format_currency_amount(max_drawdown * -1), # Display as positive for visual context of loss
        "recovery_gain_needed": format_percentage(recovery_gain_needed) if recovery_gain_needed != float('inf') else "Impossible",

        "cumulative_pnl_chart_json": cumulative_pnl_chart_json,
        "pnl_by_symbol_chart_json": pnl_by_symbol_chart_json,
        "trades_by_type_pie_json": trades_by_type_pie_json,

        # Tab control and Editing Mode
        "active_tab": active_tab, # Keep the active tab
        "editing_trade_id": editing_trade_id, # Which trade ID is being edited
        "editing_trade_info": editing_trade_info, # Data for pre-filling edit form
        
        # Flash messages/notifications from redirects
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False), # Trigger confetti
        "notification": request.session.pop("notification", None), # For general notices like daily XP
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("trading_journal.html", context)

# POST endpoint for adding a new trade entry
@router.post("/add_trade", response_class=RedirectResponse, name="add_new_trade_entry")
async def add_new_trade(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    trade_date: dt.date = Form(...),
    symbol: str = Form(...),
    direction: str = Form(...),
    outcome: str = Form(...),
    pnl: float = Form(0.0),
    rr: float = Form(0.0),
    strategy_name: Optional[str] = Form(None),
    tags_input: Optional[str] = Form(None), # Comma-separated tags
    entry_price: float = Form(0.0),
    stop_loss: float = Form(0.0),
    final_exit: float = Form(0.0),
    lots: float = Form(0.0),
    entry_rationale: Optional[str] = Form(None),
    trade_journal_notes: Optional[str] = Form(None),
    entry_screenshot: Optional[UploadFile] = File(None),
    exit_screenshot: Optional[UploadFile] = File(None)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    # Basic validation
    if not symbol or not direction or not outcome:
        request.session["message"] = "Symbol, Direction, and Outcome are required fields."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "log_new_trade"
        return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)

    tags_list = [tag.strip() for tag in tags_input.split(',')] if tags_input else []
    tags_list = [tag for tag in tags_list if tag] # Remove empty strings

    entry_screenshot_path: Optional[str] = None
    if entry_screenshot and entry_screenshot.filename:
        entry_screenshot_path = await save_uploaded_image(entry_screenshot, current_user.id, "journal_images")
        if not entry_screenshot_path:
            request.session["message"] = "Failed to upload entry screenshot."
            request.session["message_type"] = "warning"

    exit_screenshot_path: Optional[str] = None
    if exit_screenshot and exit_screenshot.filename:
        exit_screenshot_path = await save_uploaded_image(exit_screenshot, current_user.id, "journal_images")
        if not exit_screenshot_path:
            request.session["message"] = "Failed to upload exit screenshot."
            request.session["message_type"] = "warning"

    trade_data = TradeCreate(
        trade_date=trade_date,
        symbol=symbol,
        direction=direction,
        outcome=outcome,
        pnl=pnl,
        rr=rr,
        strategy_name=strategy_name,
        tags_json=tags_list,
        entry_price=entry_price,
        stop_loss=stop_loss,
        final_exit=final_exit,
        lots=lots,
        entry_rationale=entry_rationale,
        trade_journal_notes=trade_journal_notes
    )

    new_trade = Trade(user_id=current_user.id, **trade_data.model_dump())
    new_trade.entry_screenshot_path = entry_screenshot_path
    new_trade.exit_screenshot_path = exit_screenshot_path
    
    db.add(new_trade)
    await db.commit()
    await db.refresh(new_trade)

    # --- Gamification hooks ---
    # Award XP for adding a new trade
    await award_xp_and_update_db(db, current_user, 10, f"Logged trade {new_trade.symbol} - {new_trade.trade_id_external}")
    # Update journaling streak
    await update_journaling_streak(db, current_user, new_trade.trade_date)
    # Award XP for detailed notes (initial submission check)
    if new_trade.trade_journal_notes:
        await award_xp_for_notes_added_if_changed(db, current_user, new_trade.trade_id_external, new_trade.trade_journal_notes)
    # Check for trade count milestones
    await check_and_award_trade_milestones(db, current_user)
    # Check for performance milestones (will reload all trades and re-calculate)
    await check_and_award_performance_milestones(db, current_user)

    request.session["message"] = f"Trade {new_trade.trade_id_external} logged successfully!"
    request.session["message_type"] = "success"
    request.session["balloons"] = True
    request.session["active_tab"] = "trade_playbook" # Switch to playbook tab after logging

    return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)

# POST endpoint for updating an existing trade entry
@router.post("/update_trade/{trade_id}", response_class=RedirectResponse, name="update_existing_trade")
async def update_trade(
    request: Request,
    trade_id: int, # SQLAlchemy primary key ID
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    trade_date: dt.date = Form(...),
    symbol: str = Form(...),
    direction: str = Form(...),
    outcome: str = Form(...),
    pnl: float = Form(0.0),
    rr: float = Form(0.0),
    strategy_name: Optional[str] = Form(None),
    tags_input: Optional[str] = Form(None),
    entry_price: float = Form(0.0),
    stop_loss: float = Form(0.0),
    final_exit: float = Form(0.0),
    lots: float = Form(0.0),
    entry_rationale: Optional[str] = Form(None),
    trade_journal_notes: Optional[str] = Form(None),
    new_entry_screenshot: Optional[UploadFile] = File(None),
    new_exit_screenshot: Optional[UploadFile] = File(None),
    delete_entry_screenshot: bool = Form(False), # Checkbox value, comes as "on" or False
    delete_exit_screenshot: bool = Form(False)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    existing_trade_result = await db.execute(
        select(Trade).where(Trade.id == trade_id, Trade.user_id == current_user.id)
    )
    existing_trade = existing_trade_result.scalars().first()

    if not existing_trade:
        request.session["message"] = "Trade not found for update or you don't have permission."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "trade_playbook"
        request.session.pop("editing_trade_id", None) # Clear edit mode
        return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)
    
    tags_list = [tag.strip() for tag in tags_input.split(',')] if tags_input else []
    tags_list = [tag for tag in tags_list if tag] # Remove empty strings

    # Handle entry screenshot
    if delete_entry_screenshot and existing_trade.entry_screenshot_path:
        delete_image_file(existing_trade.entry_screenshot_path)
        existing_trade.entry_screenshot_path = None
    elif new_entry_screenshot and new_entry_screenshot.filename:
        if existing_trade.entry_screenshot_path:
            delete_image_file(existing_trade.entry_screenshot_path)
        existing_trade.entry_screenshot_path = await save_uploaded_image(new_entry_screenshot, current_user.id, "journal_images")
        if not existing_trade.entry_screenshot_path:
            request.session["message"] = "Failed to upload new entry screenshot."
            request.session["message_type"] = "warning"

    # Handle exit screenshot
    if delete_exit_screenshot and existing_trade.exit_screenshot_path:
        delete_image_file(existing_trade.exit_screenshot_path)
        existing_trade.exit_screenshot_path = None
    elif new_exit_screenshot and new_exit_screenshot.filename:
        if existing_trade.exit_screenshot_path:
            delete_image_file(existing_trade.exit_screenshot_path)
        existing_trade.exit_screenshot_path = await save_uploaded_image(new_exit_screenshot, current_user.id, "journal_images")
        if not existing_trade.exit_screenshot_path:
            request.session["message"] = "Failed to upload new exit screenshot."
            request.session["message_type"] = "warning"

    # Capture original notes for XP comparison
    original_notes = existing_trade.trade_journal_notes

    # Update trade details
    existing_trade.trade_date = trade_date
    existing_trade.symbol = symbol
    existing_trade.direction = direction
    existing_trade.outcome = outcome
    existing_trade.pnl = pnl
    existing_trade.rr = rr
    existing_trade.strategy_name = strategy_name
    existing_trade.tags_json = tags_list
    existing_trade.entry_price = entry_price
    existing_trade.stop_loss = stop_loss
    existing_trade.final_exit = final_exit
    existing_trade.lots = lots
    existing_trade.entry_rationale = entry_rationale
    existing_trade.trade_journal_notes = trade_journal_notes

    db.add(existing_trade)
    await db.commit()
    await db.refresh(existing_trade)

    # --- Gamification hooks (only for notes, others covered by initial add/delete or global recalculations) ---
    if trade_journal_notes != original_notes: # Check if notes actually changed
        await award_xp_for_notes_added_if_changed(db, current_user, existing_trade.trade_id_external, trade_journal_notes)
    
    # Re-check overall performance and trade count milestones after update if necessary
    # (award_xp_for_notes handles its own commit/refresh, so get user again if needed or make a global check function that reuses a refreshed user object)
    # Or, the next page load (due to redirect) will trigger the check in get_current_user_from_session via app.py
    # and if relevant, award relevant XP.

    request.session["message"] = f"Trade {existing_trade.trade_id_external} updated successfully!"
    request.session["message_type"] = "success"
    request.session.pop("editing_trade_id", None) # Clear edit mode on successful update
    request.session["active_tab"] = "trade_playbook"

    return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)

# POST endpoint for deleting a trade entry
@router.post("/delete_trade/{trade_id}", response_class=RedirectResponse, name="delete_trade_entry")
async def delete_trade(
    request: Request,
    trade_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    trade_to_delete_result = await db.execute(
        select(Trade).where(Trade.id == trade_id, Trade.user_id == current_user.id)
    )
    trade_to_delete = trade_to_delete_result.scalars().first()

    if not trade_to_delete:
        request.session["message"] = "Trade not found for deletion or you don't have permission."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "trade_playbook"
        return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)

    deleted_trade_id_external = trade_to_delete.trade_id_external
    
    # Delete associated image files if they exist
    if trade_to_delete.entry_screenshot_path:
        delete_image_file(trade_to_delete.entry_screenshot_path)
    if trade_to_delete.exit_screenshot_path:
        delete_image_file(trade_to_delete.exit_screenshot_path)

    await db.delete(trade_to_delete)
    await db.commit()

    # Gamification hooks: Re-check trade milestones (if deletion drops count below milestone)
    # Or, simpler: rely on the fact that these are re-evaluated globally periodically
    # The milestone checks will occur on next page load anyway through `get_current_user_from_session` -> `check_and_award_trade_milestones` (indirectly via performance calculation).

    request.session["message"] = f"Trade {deleted_trade_id_external} deleted successfully."
    request.session["message_type"] = "info"
    request.session.pop("editing_trade_id", None) # Clear edit mode
    request.session["active_tab"] = "trade_playbook"

    return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)


# POST endpoint to enable editing for a specific trade (stores trade_id in session and redirects)
@router.post("/edit_trade/{trade_id}", response_class=RedirectResponse, name="enable_edit_trade_mode")
async def enable_edit_trade_mode(
    request: Request,
    trade_id: int,
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    request.session["editing_trade_id"] = trade_id
    request.session["active_tab"] = "trade_playbook" # Ensure we land on playbook with edit form open

    return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)


# POST endpoint to cancel editing (clears session state for editing)
@router.post("/cancel_edit", response_class=RedirectResponse, name="cancel_edit_trade")
async def cancel_edit_trade(
    request: Request,
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    request.session.pop("editing_trade_id", None) # Clear the editing state
    request.session["message"] = "Trade editing cancelled."
    request.session["message_type"] = "info"
    request.session["active_tab"] = "trade_playbook"

    return RedirectResponse(url=request.url_for("trading_journal_page"), status_code=302)


# POST endpoint to apply filters for the playbook/analytics, then redirect back to GET with query params
@router.post("/apply_filters", response_class=RedirectResponse, name="apply_journal_filters")
async def apply_journal_filters(
    request: Request,
    active_tab: str = Form("trade_playbook"), # Allow switching tab with filter
    filter_outcome: Optional[List[str]] = Form(None, alias="filter_outcome"),
    filter_symbol: Optional[List[str]] = Form(None, alias="filter_symbol"),
    filter_direction: Optional[List[str]] = Form(None, alias="filter_direction"),
    filter_tag: Optional[List[str]] = Form(None, alias="filter_tag"),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    query_params = [f"active_tab={active_tab}"]
    
    # Filter for `None` if `filter_outcome` is empty, indicating "no filter"
    # Ensure lists are used, even if single items
    if filter_outcome:
        for f in filter_outcome:
            if f and f != "None": # Check if the actual value is meaningful
                query_params.append(f"filter_outcome={f}")
    
    if filter_symbol:
        for f in filter_symbol:
            if f and f != "None":
                query_params.append(f"filter_symbol={f}")

    if filter_direction:
        for f in filter_direction:
            if f and f != "None":
                query_params.append(f"filter_direction={f}")
    
    if filter_tag:
        for f in filter_tag:
            if f and f != "None":
                query_params.append(f"filter_tag={f}")

    redirect_url = request.url_for("trading_journal_page")
    if query_params:
        redirect_url += "?" + "&".join(query_params)
    
    return RedirectResponse(url=redirect_url, status_code=302)