# app/routes_trading_tools.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import logging
import io # For file processing
import pandas as pd
import pytz

from fastapi import APIRouter, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from ..database import get_db
from ..models import User, MT5Trade, PriceAlert, Trade # Trade for cross-referencing on import to journal if needed
from ..schemas import PriceAlertCreate, MT5TradeCreate
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    award_xp_and_update_db
)
from .. import constants

router = APIRouter(
    prefix="/trading-tools",
    tags=["Trading Tools"]
)

async def get_templates_dependency(request: Request):
    return request.app.state.templates


@router.get("/", response_class=HTMLResponse, name="trading_tools_page")
async def read_trading_tools(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    active_tab: str = "mt5_importer" # Default tab for trading tools
):
    page_info = {
        'title': 'Trading Tools',
        'icon': 'tools.png', # Placeholder icon
        'caption': 'Leverage powerful tools to enhance your trading workflow.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Fetch existing MT5 trades (summary info for display)
    mt5_trades_count_result = await db.execute(select(MT5Trade).where(MT5Trade.user_id == current_user.id))
    mt5_trades = mt5_trades_count_result.scalars().all() # Get all for count & basic stats
    mt5_trades_df = pd.DataFrame([t.model_dump() for t in mt5_trades])

    total_imported_mt5_trades = len(mt5_trades)
    last_mt5_import_date = None
    if not mt5_trades_df.empty and 'close_time' in mt5_trades_df.columns:
        last_mt5_import_date = mt5_trades_df['close_time'].max().strftime('%Y-%m-%d %H:%M')

    # Fetch existing Price Alerts
    price_alerts_result = await db.execute(select(PriceAlert).where(PriceAlert.user_id == current_user.id).order_by(PriceAlert.created_at.desc()))
    price_alerts = price_alerts_result.scalars().all()
    
    # Process price alerts for display
    formatted_price_alerts = []
    for alert in price_alerts:
        alert_data = alert.model_dump()
        alert_data['formatted_created_at'] = alert.created_at.strftime('%Y-%m-%d %H:%M UTC')
        formatted_price_alerts.append(alert_data)

    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "active_tab": active_tab,

        # For MT5 Importer tab
        "all_currency_pairs": constants.ALL_CURRENCY_PAIRS,
        "default_mt5_columns": constants.DEFAULT_MT5_COLUMNS,
        "total_imported_mt5_trades": total_imported_mt5_trades,
        "last_mt5_import_date": last_mt5_import_date,

        # For Price Alerts tab
        "available_pairs_for_alerts": constants.ALL_CURRENCY_PAIRS,
        "price_alerts": formatted_price_alerts,
        
        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("trading_tools.html", context)


# POST endpoint for MT5 Trade History Importer
@router.post("/import-mt5-trades", response_class=RedirectResponse, name="import_mt5_trades_post")
async def import_mt5_trades(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    mt5_file: UploadFile = File(...),
    column_mapping_json: str = Form("{}") # JSON string mapping file columns to DB fields
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    if not mt5_file.filename.lower().endswith(('.csv', '.xls', '.xlsx', '.htm', '.html')):
        request.session["message"] = "Invalid file type. Please upload a CSV, Excel, or HTML file."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "mt5_importer"
        return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)

    try:
        # Assuming the form for MT5 import offers column mapping based on standard fields
        # Example default mapping:
        column_map = {
            'Symbol': 'symbol', 'Type': 'trade_type', 'Profit': 'profit',
            'Volume': 'volume', 'Open Time': 'open_time', 'Close Time': 'close_time',
            'Open Price': 'open_price', 'Close Price': 'close_price',
            # Adjust these for MyFxBook reports which have "Entry time", "Exit time"
            # Or make a smart parser for different types
        }
        custom_mapping = json.loads(column_mapping_json) # Allow user-provided JSON for mapping
        column_map.update(custom_mapping) # Overwrite defaults with custom

        content = await mt5_file.read()
        file_buffer = io.BytesIO(content)

        if mt5_file.filename.lower().endswith('.csv'):
            df = pd.read_csv(file_buffer)
        elif mt5_file.filename.lower().endswith(('.xls', '.xlsx')):
            df = pd.read_excel(file_buffer)
        elif mt5_file.filename.lower().endswith(('.htm', '.html')):
            # Read HTML tables. This can return a list of DataFrames.
            tables = pd.read_html(file_buffer, match='Profit') # Use 'Profit' as a robust column to match against
            if not tables:
                raise ValueError("No tables found in HTML file containing 'Profit' column.")
            df = tables[0] # Assume the first table with 'Profit' is the correct one.
        else:
             raise ValueError("Unsupported file format for parsing.")
        
        # Normalize column names to a consistent format (lowercase, snake_case) if needed,
        # but here we're using a direct mapping approach.
        df.rename(columns=column_map, inplace=True)
        
        required_cols = ['symbol', 'trade_type', 'profit', 'volume', 'open_time', 'close_time']
        if not all(col in df.columns for col in required_cols):
            missing = [col for col in required_cols if col not in df.columns]
            raise ValueError(f"Missing required columns in imported file: {', '.join(missing)}")

        # Convert date/time columns
        for col in ['open_time', 'close_time']:
            if col in df.columns:
                # Attempt to parse common date formats; coercing errors means failed parses become NaT
                df[col] = pd.to_datetime(df[col], errors='coerce', utc=True)
        
        # Remove rows where crucial datetime columns failed to parse
        df.dropna(subset=['open_time', 'close_time'], inplace=True)
        
        df['trade_duration_hours'] = (df['close_time'] - df['open_time']).dt.total_seconds() / 3600.0

        # Create MT5Trade objects and save
        new_mt5_trades = []
        for _, row in df.iterrows():
            trade_data = MT5TradeCreate(
                symbol=str(row['symbol']),
                trade_type=str(row['trade_type']),
                profit=float(row['profit']),
                volume=float(row['volume']),
                open_time=row['open_time'].to_pydatetime(),
                close_time=row['close_time'].to_pydatetime(),
                trade_duration_hours=row.get('trade_duration_hours'),
                open_price=float(row['open_price']) if 'open_price' in row else None,
                close_price=float(row['close_price']) if 'close_price' in row else None,
            )
            new_mt5_trades.append(MT5Trade(user_id=current_user.id, **trade_data.model_dump()))
        
        if new_mt5_trades:
            db.add_all(new_mt5_trades)
            await db.commit()
            
            # Award XP for importing trades
            await award_xp_and_update_db(db, current_user, len(new_mt5_trades), f"Imported {len(new_mt5_trades)} trades from MT5/MyFxBook")
            
            request.session["message"] = f"Successfully imported {len(new_mt5_trades)} trades!"
            request.session["message_type"] = "success"
            request.session["balloons"] = True
        else:
            request.session["message"] = "No valid trades found in the imported file."
            request.session["message_type"] = "warning"

    except Exception as e:
        logging.error(f"Error importing MT5 trades for user {current_user.id}: {e}", exc_info=True)
        request.session["message"] = f"Failed to import trades: {e}"
        request.session["message_type"] = "error"
    
    request.session["active_tab"] = "mt5_importer"
    return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)


# POST endpoint to add a new price alert
@router.post("/add-price-alert", response_class=RedirectResponse, name="add_price_alert_post")
async def add_price_alert(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session),
    pair: str = Form(...),
    target_price: float = Form(...)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    if not pair.strip() or target_price <= 0:
        request.session["message"] = "Currency Pair and a positive Target Price are required."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "price_alerts"
        return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)
    
    try:
        new_alert = PriceAlert(
            user_id=current_user.id,
            pair=pair.upper(),
            target_price=target_price
        )
        db.add(new_alert)
        await db.commit()
        await db.refresh(new_alert)

        await award_xp_and_update_db(db, current_user, 2, f"Set a price alert for {new_alert.pair}")

        request.session["message"] = f"Price alert for {new_alert.pair} at {new_alert.target_price} set successfully! (+2 XP)"
        request.session["message_type"] = "success"
        request.session["notification"] = "New price alert added!"
        request.session["notification_type"] = "info"
    except Exception as e:
        logging.error(f"Error adding price alert for user {current_user.id}: {e}", exc_info=True)
        request.session["message"] = f"Failed to add price alert: {e}"
        request.session["message_type"] = "error"
    
    request.session["active_tab"] = "price_alerts"
    return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)


# POST endpoint to delete a price alert
@router.post("/delete-price-alert/{alert_id}", response_class=RedirectResponse, name="delete_price_alert_post")
async def delete_price_alert(
    request: Request,
    alert_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session)
):
    if not current_user:
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)

    alert_to_delete_result = await db.execute(
        select(PriceAlert).where(PriceAlert.id == alert_id, PriceAlert.user_id == current_user.id)
    )
    alert_to_delete = alert_to_delete_result.scalars().first()

    if not alert_to_delete:
        request.session["message"] = "Price alert not found or you don't have permission."
        request.session["message_type"] = "error"
        request.session["active_tab"] = "price_alerts"
        return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)

    deleted_pair = alert_to_delete.pair
    deleted_price = alert_to_delete.target_price
    
    await db.delete(alert_to_delete)
    await db.commit()

    request.session["message"] = f"Price alert for {deleted_pair} at {deleted_price} deleted successfully."
    request.session["message_type"] = "info"
    request.session["active_tab"] = "price_alerts"
    return RedirectResponse(url=request.url_for("trading_tools_page"), status_code=302)