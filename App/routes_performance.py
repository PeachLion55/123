# app/routes_performance.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import logging
import pandas as pd
import numpy as np
import json # For charts serialization

from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ..database import get_db
from ..models import User, Trade # User model for settings, Trade for data
from ..auth import get_current_user_from_session
from ..utils import (
    get_active_market_sessions, get_next_session_end_info, image_to_base_64,
    format_currency_amount, format_percentage, calculate_percent_gain_to_recover,
    check_and_award_performance_milestones # To ensure milestones are checked on this page
)
from ..charts import (
    generate_equity_curve, 
    generate_pnl_by_symbol_chart, 
    generate_trades_by_type_pie,
    generate_edge_finder_bar_chart # Reusable for other groupings too
)
from .. import constants

router = APIRouter(
    prefix="/performance",
    tags=["Performance Dashboard"]
)

# Jinja2Templates dependency from main.py
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# Helper function to encapsulate performance metrics calculation.
# It returns the dataframe along with the calculated metrics,
# avoiding redundant DB queries or dataframe creations within the route.
async def _calculate_all_performance_metrics(db: AsyncSession, user_id: int) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    trades_result = await db.execute(select(Trade).where(Trade.user_id == user_id))
    trades_list = trades_result.scalars().all()
    
    # Initialize metrics
    metrics = {
        'total_pnl': 0.0,
        'total_trades_count': 0,
        'win_rate': 0.0,
        'profit_factor': 0.0,
        'avg_win': 0.0,
        'avg_loss': 0.0,
        'sharpe_ratio': 0.0,
        'max_drawdown': 0.0,
        'recovery_gain_needed': 0.0,
        'cumulative_pnl_df': pd.DataFrame(), # Store DF for equity curve charting
    }

    if not trades_list:
        return pd.DataFrame(), metrics

    # Convert to DataFrame for easier numeric calculations
    df_raw = pd.DataFrame([t.model_dump() for t in trades_list])
    
    # Ensure necessary columns exist and are numeric/datetime
    numeric_cols = ['pnl', 'rr']
    for col in numeric_cols:
        if col in df_raw.columns:
            df_raw[col] = pd.to_numeric(df_raw[col], errors='coerce').fillna(0.0)
    
    if 'trade_date' in df_raw.columns:
        df_raw['trade_date'] = pd.to_datetime(df_raw['trade_date'], errors='coerce')
        df_raw.sort_values(by='trade_date', inplace=True)
    else: # Fallback if 'trade_date' is somehow missing
        df_raw['trade_date'] = pd.to_datetime(dt.date.today()) # Default to today if date column is bad
        df_raw.sort_values(by='trade_date', inplace=True) # Sort to ensure PnL cumulative makes sense

    # Filter for 'Win' or 'Loss' for certain analytics where breakeven/no-trade distort metrics
    df_analytics = df_raw[df_raw['outcome'].isin(['Win', 'Loss'])].copy()

    if df_analytics.empty or len(df_analytics) < 1: # Require at least one relevant trade
        return df_raw, metrics # Return raw DF even if no analytics, as charts might use it

    metrics['total_trades_count'] = len(df_raw) # Total count includes all outcomes
    
    # PnL & Win Rate Calculations (using df_analytics for pure win/loss trades)
    if not df_analytics.empty:
        total_pnl = df_analytics['pnl'].sum()
        wins = df_analytics[df_analytics['outcome'] == 'Win']
        losses = df_analytics[df_analytics['outcome'] == 'Loss']
        
        metrics['total_pnl'] = total_pnl
        metrics['win_rate'] = (len(wins) / len(df_analytics)) * 100 if len(df_analytics) > 0 else 0.0
        
        if not wins.empty:
            metrics['avg_win'] = wins['pnl'].mean()
        if not losses.empty:
            metrics['avg_loss'] = losses['pnl'].mean() # This will be negative
        
        total_wins_sum = wins['pnl'].sum()
        total_losses_sum_abs = abs(losses['pnl'].sum())
        metrics['profit_factor'] = total_wins_sum / total_losses_sum_abs if total_losses_sum_abs > 0 else (float('inf') if total_wins_sum > 0 else 0.0)

        # Equity Curve and Drawdown
        if not df_raw.empty:
            df_raw['cumulative_pnl'] = df_raw['pnl'].cumsum()
            metrics['cumulative_pnl_df'] = df_raw[['trade_date', 'cumulative_pnl']].copy()

            if not metrics['cumulative_pnl_df'].empty:
                max_equity = metrics['cumulative_pnl_df']['cumulative_pnl'].expanding().max()
                current_equity = metrics['cumulative_pnl_df']['cumulative_pnl']
                drawdown = max_equity - current_equity
                if not drawdown.empty:
                    metrics['max_drawdown'] = drawdown.max()
                    # Calculate gain needed to recover. Assuming drawdown here is abs value.
                    if current_equity.iloc[-1] is not None and current_equity.iloc[-1] != 0:
                        # Percentage drawdown: (max_equity - current_equity) / max_equity
                        # if at max_drawdown: percentage of equity needed from that point
                        if metrics['max_drawdown'] > 0 and max_equity.iloc[-1] > 0 : # only if there was a peak to drawdown from
                            # Simplified approximation: how much percent current equity needs to rise to recover highest peak
                            percentage_drawdown_current = metrics['max_drawdown'] / (max_equity.iloc[-1])
                            metrics['recovery_gain_needed'] = calculate_percent_gain_to_recover(percentage_drawdown_current)
                    
        # Sharpe Ratio (Simplified from daily trade PnL variance)
        if len(df_raw['pnl']) > 1 and df_raw['pnl'].std() > 0:
            metrics['sharpe_ratio'] = (df_raw['pnl'].mean() - 0) / df_raw['pnl'].std() # Assuming risk-free rate 0

    return df_raw, metrics


@router.get("/", response_class=HTMLResponse, name="performance_dashboard_page")
async def read_performance_dashboard(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session), # Handles auth & daily XP
):
    page_info = {
        'title': 'Performance Dashboard',
        'icon': 'performance_metrics.png',
        'caption': 'Detailed insights into your trading performance.'
    }
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None

    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Fetch and calculate all performance metrics
    trades_df, metrics = await _calculate_all_performance_metrics(db, current_user.id)
    
    # Check and award performance milestones after calculation
    await check_and_award_performance_milestones(db, current_user) # Pass user object
    
    # Generate charts (only if there's enough data for meaningful charts)
    cumulative_pnl_chart_json = None
    pnl_by_symbol_chart_json = None
    trades_by_type_pie_json = None

    if not trades_df.empty:
        # Pass df_raw for cumulative_pnl (contains all trades including breakeven for smooth curve)
        cumulative_pnl_chart_json = generate_equity_curve(trades_df)
        pnl_by_symbol_chart_json = generate_pnl_by_symbol_chart(trades_df)
        trades_by_type_pie_json = generate_trades_by_type_pie(trades_df)

    # Context for Jinja2 template
    context = {
        "request": request,
        "user": current_user,
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,

        # Formatted Metrics for display
        "total_pnl": format_currency_amount(metrics['total_pnl']),
        "total_trades_count": metrics['total_trades_count'],
        "win_rate": format_percentage(metrics['win_rate'] / 100), # /100 because helper expects 0.0-1.0
        "profit_factor": f"{metrics['profit_factor']:,.2f}" if metrics['profit_factor'] != float('inf') else "∞",
        "avg_win": format_currency_amount(metrics['avg_win']),
        "avg_loss": format_currency_amount(metrics['avg_loss']),
        "sharpe_ratio": f"{metrics['sharpe_ratio']:.2f}",
        "max_drawdown": format_currency_amount(metrics['max_drawdown']), # Now passed as absolute positive for display logic
        "recovery_gain_needed": format_percentage(metrics['recovery_gain_needed']) if metrics['recovery_gain_needed'] != float('inf') else "Impossible",
        
        # Chart JSON strings
        "cumulative_pnl_chart_json": cumulative_pnl_chart_json,
        "pnl_by_symbol_chart_json": pnl_by_symbol_chart_json,
        "trades_by_type_pie_json": trades_by_type_pie_json,

        # Flash messages
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False),
        "notification": request.session.pop("notification", None),
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("performance.html", context)