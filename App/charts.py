# app/charts.py
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.offline import plot # To output HTML if needed, but we want JSON
from plotly.utils import PlotlyJSONEncoder
import json # To convert Plotly figure to JSON
import numpy as np # For numpy ops if needed (e.g., NaN handling)
from typing import Dict, Any, Optional

def configure_plotly_template() -> None:
    """Sets a global Plotly template for consistent styling."""
    # This configuration is crucial for consistent theme, if applied globally, or specific charts can override.
    # plotly_dark provides a good base.
    plotly_config = {
        "layout": {
            "paper_bgcolor": "#0d1117",  # App background
            "plot_bgcolor": "#161b22",   # Chart background
            "font_color": "#c9d1d9",     # Default text color
            "title_font_color": "#ffffff",
            "xaxis": {"gridcolor": "#30363d", "zerolinecolor": "#30363d", "color": "#8b949e"},
            "yaxis": {"gridcolor": "#30363d", "zerolinecolor": "#30363d", "color": "#8b949e"},
            "hovermode": "x unified", # Improves hover interaction
            "modebar_bgcolor": "#161b22", # Toolbar background
            "modebar_color": "#c9d1d9", # Toolbar icons
            "modebar_activecolor": "#58a6ff" # Toolbar active icons
        }
    }
    # You might register a custom theme, but for this, updating defaults is often easier.
    go.layout.Template().layout.update(plotly_config['layout'])


configure_plotly_template() # Apply this once at module import

def _serialize_figure(fig: go.Figure) -> str:
    """Helper to serialize Plotly figure to JSON for Jinja2 embedding."""
    return json.dumps(fig.to_json(), cls=PlotlyJSONEncoder)

def generate_equity_curve(df: pd.DataFrame, title: str = "Equity Curve") -> Optional[str]:
    """
    Generates a cumulative PnL equity curve from trade data.
    Assumes df has 'Close Time' (or similar date column) and 'Profit'.
    Returns JSON string of the Plotly figure.
    """
    if df.empty or 'profit' not in df.columns:
        return None

    df_copy = df.copy()
    if 'close_time' not in df_copy.columns: # Adjust column name to match model
        return None
        
    df_copy = df_copy.sort_values(by='close_time').reset_index(drop=True)
    df_copy['cumulative_profit'] = df_copy['profit'].cumsum()

    fig = px.line(
        df_copy, 
        x='close_time', 
        y='cumulative_profit', 
        title=title,
        template="plotly_dark", # Ensure dark theme applied if not globally configured
        labels={"close_time": "Date", "cumulative_profit": "Cumulative PnL ($)"}
    )
    fig.update_layout(xaxis_title="Date", yaxis_title="Cumulative PnL ($)")
    
    # Customize positive/negative PnL color
    fig.update_traces(line_color="#50fa7b", mode="lines+markers", marker=dict(size=4)) # Default to green line

    # Optionally add horizontal line at zero
    fig.add_hline(y=0, line_dash="dash", line_color="#8b949e", annotation_text="Break Even", annotation_position="bottom right")

    return _serialize_figure(fig)

def generate_pnl_by_symbol_chart(df: pd.DataFrame, title: str = "Profit by Symbol") -> Optional[str]:
    """
    Generates a bar chart showing PnL summed by currency symbol.
    Returns JSON string of the Plotly figure.
    """
    if df.empty or 'profit' not in df.columns or 'symbol' not in df.columns:
        return None

    pnl_by_symbol = df.groupby('symbol')['profit'].sum().reset_index()
    # Apply color based on profit (green for positive, red for negative)
    pnl_by_symbol['color'] = pnl_by_symbol['profit'].apply(lambda x: '#50fa7b' if x >= 0 else '#ff5555')

    fig = go.Figure(go.Bar(
        x=pnl_by_symbol['symbol'],
        y=pnl_by_symbol['profit'],
        marker_color=pnl_by_symbol['color']
    ))
    
    fig.update_layout(
        title_text=title,
        xaxis_title="Currency Symbol",
        yaxis_title="Net PnL ($)",
        template="plotly_dark", # Apply theme
        bargap=0.3 # Adjust bar gap
    )
    return _serialize_figure(fig)

def generate_trades_by_type_pie(df: pd.DataFrame, title: str = "Trades by Type") -> Optional[str]:
    """
    Generates a pie chart for trade types (Buy/Sell).
    Returns JSON string of the Plotly figure.
    """
    if df.empty or 'trade_type' not in df.columns:
        return None

    trade_types = df['trade_type'].value_counts().reset_index(name='count')
    trade_types.columns = ['type', 'count']

    colors_map = {
        'Buy': '#32a852',  # Green for long
        'Sell': '#eb4034', # Red for short
        'Long': '#32a852',
        'Short': '#eb4034',
        # Add more if needed based on `trade_type` column content
    }
    
    fig = px.pie(
        trade_types, 
        names='type', 
        values='count', 
        title=title, 
        hole=0.3, # Donut chart style
        color='type',
        color_discrete_map=colors_map
    )
    
    fig.update_layout(
        template="plotly_dark", # Apply theme
        showlegend=True
    )
    fig.update_traces(textposition='inside', textinfo='percent+label') # Show percentage and label inside

    return _serialize_figure(fig)

def generate_edge_finder_bar_chart(df: pd.DataFrame, group_col: str, title: str = "Profit by Category") -> Optional[str]:
    """
    Generates a bar chart for Edge Finder, showing total profit grouped by a selected column.
    Returns JSON string of the Plotly figure.
    """
    if df.empty or 'profit' not in df.columns or group_col not in df.columns:
        return None

    grouped_data = df.groupby(group_col)['profit'].agg(['sum', 'count', 'mean']).reset_index()
    
    # Dynamic coloring based on profit sum
    grouped_data['color'] = grouped_data['sum'].apply(lambda x: '#50fa7b' if x >= 0 else '#ff5555')

    fig = go.Figure(go.Bar(
        x=grouped_data[group_col],
        y=grouped_data['sum'],
        marker_color=grouped_data['color']
    ))
    fig.update_layout(
        title_text=title,
        xaxis_title=group_col,
        yaxis_title="Total Profit ($)",
        template="plotly_dark" # Apply theme
    )
    return _serialize_figure(fig)


# You can add more chart functions as needed (e.g., Drawdown, Win/Loss by Hour, etc.)