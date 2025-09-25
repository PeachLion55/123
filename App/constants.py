# app/constants.py

import re
from typing import Optional

# Universal Settings for dropdowns/select boxes
ALL_CURRENCY_PAIRS = [
    "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "USD/CAD", "AUD/USD", "NZD/USD",
    "EUR/GBP", "EUR/AUD", "EUR/JPY", "EUR/CHF", "EUR/CAD", "EUR/NZD",
    "GBP/JPY", "GBP/CHF", "GBP/AUD", "GBP/CAD", "GBP/NZD",
    "AUD/JPY", "AUD/CAD", "AUD/CHF", "AUD/NZD",
    "CAD/JPY", "CAD/CHF", "CHF/JPY", "NZD/JPY", "NZD/CHF", "NZD/CAD"
]

ALL_ACCOUNT_CURRENCIES = ["USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "NZD"]

TRADING_VIEW_PAIR_MAP = { # To potentially generate TradingView embed codes if that's still a requirement.
    "EUR/USD": "FX_IDC:EURUSD", "USD/JPY": "FX_IDC:USDJPY", "GBP/USD": "FX_IDC:GBPUSD",
    "USD/CHF": "FX_IDC:USDCHF", "AUD/USD": "FX_IDC:AUDUSD", "NZD/USD": "FX_IDC:NZDUSD",
    "USD/CAD": "FX_IDC:USDCAD", "EUR/GBP": "FX_IDC:EURGBP", "EUR/AUD": "FX_IDC:EURAUD",
    "EUR/JPY": "FX_IDC:EURJPY", "EUR/CHF": "FX_IDC:EURCHF", "EUR/CAD": "FX_IDC:EURCAD",
    "EUR/NZD": "FX_IDC:EURNZD", "GBP/JPY": "FX_IDC:GBPJPY", "GBP/CHF": "FX_IDC:GBPCHF",
    "GBP/AUD": "FX_IDC:GBPAUD", "GBP/CAD": "FX_IDC:GBPCAD", "GBP/NZD": "FX_IDC:GBPNZD",
    "AUD/JPY": "FX_IDC:AUDJPY", "AUD/CAD": "FX_IDC:AUDCAD", "AUD/CHF": "FX_IDC:AUDCHF",
    "AUD/NZD": "FX_IDC:AUDNZD", "CAD/JPY": "FX_IDC:CADJPY", "CAD/CHF": "FX_IDC:CADCHF",
    "CHF/JPY": "FX_IDC:CHFJPY", "NZD/JPY": "FX_IDC:NZDJPY", "NZD/CHF": "FX_IDC:NZDCHF",
    "NZD/CAD": "FX_IDC:NZDCAD",
}

TIME_FRAMES = ["1m", "5m", "15m", "30m", "1H", "4H", "1D", "1W", "1M"]
TRADE_DIRECTIONS = ["Long", "Short"]
TRADE_OUTCOMES = ["Win", "Loss", "Breakeven", "No Trade/Study"]

# Dummy Economic Calendar Data (Replace with API call in a real app)
# Note: Dates stored as date objects, converted to strings/specific format in template
STATIC_ECON_CALENDAR = [
    {"Date": "2025-08-22", "Time": "14:30", "Currency": "USD", "Event": "Non-Farm Payrolls", "Actual": "", "Forecast": "200K", "Previous": "185K", "Impact": "High"},
    {"Date": "2025-08-23", "Time": "09:00", "Currency": "EUR", "Event": "CPI Flash Estimate YoY", "Actual": "", "Forecast": "2.2%", "Previous": "2.1%", "Impact": "High"},
    {"Date": "2025-08-24", "Time": "12:00", "Currency": "GBP", "Event": "Bank of England Interest Rate Decision", "Actual": "", "Forecast": "5.00%", "Previous": "5.00%", "Impact": "High"},
    {"Date": "2025-08-25", "Time": "23:50", "Currency": "JPY", "Event": "Trade Balance", "Actual": "", "Forecast": "1000B", "Previous": "950B", "Impact": "Medium"},
    {"Date": "2025-08-26", "Time": "01:30", "Currency": "AUD", "Event": "Retail Sales MoM", "Actual": "", "Forecast": "0.3%", "Previous": "0.2%", "Impact": "Medium"},
    {"Date": "2025-08-27", "Time": "13:30", "Currency": "CAD", "Event": "GDP MoM", "Actual": "", "Forecast": "0.1%", "Previous": "0.0%", "Impact": "Medium"},
    {"Date": "2025-08-28", "Time": "08:00", "Currency": "CHF", "Event": "CPI YoY", "Actual": "", "Forecast": "1.5%", "Previous": "1.4%", "Impact": "Medium"}
]

STATIC_INTEREST_RATES = [
    {"Currency": "USD", "Current": "3.78%", "Previous": "4.00%", "Changed": "2025-07-17", "Next Meeting": "2025-09-18"},
    {"Currency": "GBP", "Current": "3.82%", "Previous": "4.00%", "Changed": "2025-08-07", "Next Meeting": "2025-09-19"},
    {"Currency": "EUR", "Current": "1.82%", "Previous": "2.00%", "Changed": "2025-07-10", "Next Meeting": "2025-09-12"},
    {"Currency": "JPY", "Current": "0.50%", "Previous": "0.25%", "Changed": "2025-07-31", "Next Meeting": "2025-09-20"},
    {"Currency": "AUD", "Current": "3.60%", "Previous": "3.85%", "Changed": "2025-08-12", "Next Meeting": "2025-09-24"},
    {"Currency": "CAD", "Current": "2.75%", "Previous": "3.00%", "Changed": "2025-03-12", "Next Meeting": "2025-09-04"},
    {"Currency": "NZD", "Current": "3.25%", "Previous": "3.50%", "Changed": "2025-05-28", "Next Meeting": "2025-10-09"},
    {"Currency": "CHF", "Current": "0.00%", "Previous": "0.25%", "Changed": "2025-06-19", "Next Meeting": "2025-09-26"},
]

FOREX_HIGH_IMPACT_EVENTS = [
    {
        "event": "Non-Farm Payrolls (NFP)",
        "description": "Monthly report showing U.S. jobs added or lost, excluding farming, households, and non-profits.",
        "why_it_matters": "Indicates economic health; strong jobs → stronger USD, weak jobs → weaker USD.",
        "impact_positive": {
            "USD": "↑ Stronger USD due to strong labor market",
            "EUR/USD": "↓ EUR weakens vs USD",
            "GBP/USD": "↓ GBP weakens vs USD",
            "USD/JPY": "↑ USD strengthens vs JPY",
            "AUD/USD": "↓ AUD weakens vs USD",
            "USD/CAD": "↑ USD strengthens vs CAD"
        },
        "impact_negative": {
            "USD": "↓ Weaker USD due to weak labor market",
            "EUR/USD": "↑ EUR strengthens vs USD",
            "GBP/USD": "↑ GBP strengthens vs USD",
            "USD/JPY": "↓ USD weakens vs JPY",
            "AUD/USD": "↑ AUD strengthens vs USD",
            "USD/CAD": "↓ USD weakens vs CAD"
        },
    },
    {
        "event": "Consumer Price Index (CPI)",
        "description": "Measures changes in consumer prices; gauges inflation.",
        "why_it_matters": "Higher inflation → potential rate hikes → currency strengthens; lower inflation → dovish expectations → currency weakens.",
        "impact_positive": {
            "Currency": "↑ Higher rates likely → currency strengthens",
            "EUR/USD": "↓ Currency strengthens vs EUR",
            "GBP/USD": "↓ Currency strengthens vs GBP",
            "USD/JPY": "↑ USD strengthens vs JPY",
            "AUD/USD": "↓ Currency strengthens vs AUD",
            "USD/CAD": "↑ USD strengthens vs CAD"
        },
        "impact_negative": {
            "Currency": "↓ Lower inflation → dovish → currency weakens",
            "EUR/USD": "↑ Currency weakens vs EUR",
            "GBP/USD": "↑ Currency weakens vs GBP",
            "USD/JPY": "↓ USD weakens vs JPY",
            "AUD/USD": "↑ Currency weakens vs AUD",
            "USD/CAD": "↓ USD weakens vs CAD"
        },
    },
    {
        "event": "Interest Rate Decision",
        "description": "Central bank sets the official interest rate.",
        "why_it_matters": "Rate hikes or hawkish guidance → currency strengthens; rate cuts or dovish guidance → currency weakens.",
        "impact_positive": {
            "Currency": "↑ if hike or hawkish guidance → strengthens vs majors",
            "EUR/USD": "↓ Currency strengthens vs EUR",
            "GBP/USD": "↓ Currency strengthens vs GBP",
            "USD/JPY": "↑ USD strengthens vs JPY",
            "AUD/USD": "↓ Currency strengthens vs AUD",
            "USD/CAD": "↑ USD strengthens vs CAD"
        },
        "impact_negative": {
            "Currency": "↓ if cut or dovish guidance → weakens vs majors",
            "EUR/USD": "↑ Currency weakens vs EUR",
            "GBP/USD": "↑ Currency weakens vs GBP",
            "USD/JPY": "↓ USD weakens vs JPY",
            "AUD/USD": "↑ Currency weakens vs AUD",
            "USD/CAD": "↓ USD weakens vs CAD"
        },
    },
]

# Trade Analytics defaults / constants for consistency
DEFAULT_MT5_COLUMNS = ["Symbol", "Type", "Profit", "Volume", "Open Time", "Close Time", "Trade Duration", "Open Price", "Close Price"]

# --- Helper functions moved from Streamlit code to here ---

def detect_currency(text: str) -> str:
    """
    Detects the main currency involved in a headline based on keywords.
    More advanced NLP or predefined mappings would be used for high accuracy.
    """
    text_upper = text.upper()
    
    # Common single currencies mentioned first
    if "USD" in text_upper or "DOLLAR" in text_upper or "U.S." in text_upper:
        return "USD"
    if "EUR" in text_upper or "EURO" in text_upper:
        return "EUR"
    if "GBP" in text_upper or "POUND" in text_upper or "UK" in text_upper or "BOE" in text_upper:
        return "GBP"
    if "JPY" in text_upper or "YEN" in text_upper:
        return "JPY"
    if "AUD" in text_upper or "AUSTRALIAN DOLLAR" in text_upper:
        return "AUD"
    if "CAD" in text_upper or "CANADIAN DOLLAR" in text_upper:
        return "CAD"
    if "CHF" in text_upper or "SWISS FRANC" in text_upper:
        return "CHF"
    if "NZD" in text_upper or "NEW ZEALAND DOLLAR" in text_upper:
        return "NZD"

    # Match common pairs if no single currency detected as primary
    for pair in ALL_CURRENCY_PAIRS:
        if re.search(r'\b' + pair.replace('/', '[/\\\\]') + r'\b', text_upper):
            return pair.split('/')[0] # Return the base currency if pair matches, e.g. EUR for EUR/USD
    
    # Generic catch-all or default if nothing is specific
    return "Various"

def rate_impact(polarity: float) -> str:
    """
    Converts sentiment polarity into a simplified 'Impact' rating.
    Assumes polarity is from TextBlob, ranging from -1 (negative) to +1 (positive).
    """
    if polarity >= 0.2:
        return "High Positive"
    elif polarity <= -0.2:
        return "High Negative"
    elif polarity > 0:
        return "Medium Positive"
    elif polarity < 0:
        return "Medium Negative"
    else:
        return "Neutral"