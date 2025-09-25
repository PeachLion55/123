# app/routes_forex_fundamentals.py
import datetime as dt
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import logging
import pytz
import pandas as pd
import feedparser # For RSS feed parsing
from textblob import TextBlob # For sentiment analysis
import json # For serializing any complex data

from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates # Must be imported correctly from your main app setup
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ..database import get_db
from ..models import User # For user info and timezone config
from ..auth import get_current_user_from_session
from ..utils import get_active_market_sessions, get_next_session_end_info, image_to_base_64
from .. import constants # Import constants for data like ALL_CURRENCY_PAIRS, etc.

router = APIRouter(
    prefix="/fundamentals",
    tags=["Forex Fundamentals"]
)

# This get_templates() will be replaced by the actual Jinja2Templates instance from main.py
# when it includes this router. For now, it's a placeholder function to avoid import errors.
async def get_templates_dependency(request: Request):
    return request.app.state.templates

# News and Economic Calendar Helpers (adapted from your Streamlit app)
# Re-defined locally in Streamlit code; globalized for FastAPI to prevent duplicate caching mechanisms
_fxstreet_news_cache = {"data": pd.DataFrame(), "timestamp": None}
_cache_ttl_seconds = 600 # 10 minutes

def get_fxstreet_forex_news_fastapi() -> pd.DataFrame: # Renamed to avoid collision with Streamlit's old definition
    global _fxstreet_news_cache
    current_time = datetime.now()

    if _fxstreet_news_cache["timestamp"] and (current_time - _fxstreet_news_cache["timestamp"]).total_seconds() < _cache_ttl_seconds:
        return _fxstreet_news_cache["data"]

    RSS_URL = "https://www.fxstreet.com/rss/news"
    rows = []
    try:
        feed = feedparser.parse(RSS_URL)
        logging.info("Successfully parsed FXStreet RSS feed")
        for entry in getattr(feed, "entries", []):
            title = entry.title
            
            # Safely get published date
            published_parsed = getattr(entry, "published_parsed", None)
            date_str = datetime(*published_parsed[:6]).strftime("%Y-%m-%d") if published_parsed else None
            
            if not date_str: # Skip entries without a parseable date
                continue

            currency = constants.detect_currency(title) # Use global helper from constants
            polarity = TextBlob(title).sentiment.polarity
            impact = constants.rate_impact(polarity) # Use global helper from constants
            summary = getattr(entry, "summary", "")
            
            rows.append({
                "Date": date_str,
                "Currency": currency,
                "Headline": title,
                "Polarity": polarity,
                "Impact": impact,
                "Summary": summary,
                "Link": entry.link
            })
    except Exception as e:
        logging.error(f"Failed to parse FXStreet RSS feed: {e}", exc_info=True)

    df = pd.DataFrame(rows)
    if not df.empty:
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        # Filter for news within the last 3 days
        cutoff = pd.Timestamp.utcnow().normalize() - timedelta(days=3)
        df = df[df["Date"] >= cutoff]
        df = df.sort_values(by="Date", ascending=False).reset_index(drop=True)
    
    _fxstreet_news_cache["data"] = df
    _fxstreet_news_cache["timestamp"] = current_time
    return df


# Main GET route for the Forex Fundamentals page
@router.get("/", response_class=HTMLResponse, name="forex_fundamentals_page")
async def read_forex_fundamentals(
    request: Request,
    templates: Jinja2Templates = Depends(get_templates_dependency),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_session), # This handles authentication & daily XP
    # Query parameters for filters, retain state on redirect
    selected_currency_1: Optional[str] = None, 
    selected_currency_2: Optional[str] = None
):
    # The `Depends(get_current_user_from_session)` handles redirection to login if user is not authenticated.
    # So, no need for explicit `if not current_user` check here beyond the dependency.
    # The `current_user` object will contain up-to-date XP, level, session timings, etc.

    page_info = {
        'title': 'Forex Fundamentals',
        'icon': 'forex_fundamentals.png', # Just filename for header component
        'caption': 'Macro snapshot, calendar highlights, and policy rates.'
    }
    
    # Get common header data
    icon_base64_src = image_to_base_64(f"static/icons/{page_info['icon']}") if page_info['icon'] else None
    
    # Use user's session timings from DB
    active_sessions_str, active_sessions_list = get_active_market_sessions(current_user.session_timings_json)
    next_session_name, timer_str = get_next_session_end_info(active_sessions_list, current_user.session_timings_json)

    # Economic Calendar data (from constants)
    econ_calendar = []
    for entry in constants.STATIC_ECON_CALENDAR:
        # Convert date string from constants to datetime.date object for consistent rendering/sorting in templates
        entry_copy = entry.copy()
        entry_copy['Date'] = datetime.strptime(entry_copy['Date'], '%Y-%m-%d').date() if isinstance(entry_copy['Date'], str) else entry_copy['Date']
        econ_calendar.append(entry_copy)

    interest_rates = constants.STATIC_INTEREST_RATES
    forex_high_impact_events = constants.FOREX_HIGH_IMPACT_EVENTS

    # Fetch dynamic news data
    df_news = get_fxstreet_forex_news_fastapi() # Use the FastAPI-specific cache
    
    # Generate unique currency options for filters
    unique_currencies_news = sorted(df_news['Currency'].unique().tolist()) if not df_news.empty else []
    unique_currencies_econ = sorted(list(set([d["Currency"] for d in econ_calendar])))
    all_currencies_for_filter = ["None"] + sorted(list(set(unique_currencies_news + unique_currencies_econ)))

    # Process filters for both the static calendar and the dynamic news.
    filtered_econ_calendar = econ_calendar
    if selected_currency_1 and selected_currency_1 != "None":
        filtered_econ_calendar = [e for e in filtered_econ_calendar if e['Currency'] == selected_currency_1]
    if selected_currency_2 and selected_currency_2 != "None":
        filtered_econ_calendar = [e for e in filtered_econ_calendar if e['Currency'] == selected_currency_2]

    # Filtering for news also based on `selected_currency_1` and `selected_currency_2`
    filtered_news = df_news.to_dict(orient="records") # Convert DataFrame to list of dicts for template
    if selected_currency_1 and selected_currency_1 != "None":
        filtered_news = [n for n in filtered_news if n['Currency'] == selected_currency_1]
    if selected_currency_2 and selected_currency_2 != "None":
        filtered_news = [n for n in filtered_news if n['Currency'] == selected_currency_2]


    # Context for Jinja2 template
    context = {
        "request": request,
        "user": current_user, # User object now includes all XP/level/session timings
        "page_info": page_info,
        "icon_base64_src": icon_base64_src,
        "active_sessions_str": active_sessions_str,
        "next_session_name": next_session_name,
        "timer_str": timer_str,
        "econ_calendar": filtered_econ_calendar,
        "interest_rates": interest_rates,
        "forex_events": forex_high_impact_events,
        "available_currencies_filter": all_currencies_for_filter, # Filter options
        "current_selected_currency_1": selected_currency_1, # Current selection
        "current_selected_currency_2": selected_currency_2, # Current selection
        "news_data": filtered_news, # Dynamic news content
        # Flash messages/notifications from redirects
        "message": request.session.pop("message", None),
        "message_type": request.session.pop("message_type", "info"),
        "balloons_trigger": request.session.pop("balloons", False), # Trigger confetti
        "notification": request.session.pop("notification", None), # For general notices like daily XP
        "notification_type": request.session.pop("notification_type", "info"),
    }
    return templates.TemplateResponse("forex_fundamentals.html", context)

# POST endpoint to apply currency filters (redirects back to GET to display filtered data)
@router.post("/", response_class=RedirectResponse)
async def post_forex_fundamentals_filters(
    request: Request,
    currency_filter_1: Optional[str] = Form(None),
    currency_filter_2: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user_from_session) # Authentication handled here
):
    if not current_user: # Should ideally be caught by dependency if using strict redirects
        return RedirectResponse(url=request.url_for("login_page"), status_code=302)
    
    # Construct URL parameters for redirection
    query_params = []
    if currency_filter_1 and currency_filter_1 != "None":
        query_params.append(f"selected_currency_1={currency_filter_1}")
    if currency_filter_2 and currency_filter_2 != "None":
        query_params.append(f"selected_currency_2={currency_filter_2}")
    
    redirect_url = request.url_for("forex_fundamentals_page") # Use named route
    if query_params:
        redirect_url += "?" + "&".join(query_params)
        
    return RedirectResponse(url=redirect_url, status_code=302)