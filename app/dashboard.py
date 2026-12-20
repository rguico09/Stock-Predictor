import os
import sys

# Ensure root directory is in sys.path for robust imports
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from src import config
from src.features import add_chart_indicators, build_dataset, feature_columns, load_prices
from src.model import train_and_save
from src.predict import load_model_metrics, predict
from src.process_data import sync_ticker

# Set Streamlit page config
st.set_page_config(
    page_title="Stock Direction Predictor",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom premium styling
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700&family=JetBrains+Mono:wght@400;700&display=swap');
    
    html, body, [class*="css"], .stMarkdown {
        font-family: 'Outfit', sans-serif;
    }
    code, pre, [class*="code"] {
        font-family: 'JetBrains Mono', monospace !important;
    }
    
    .dashboard-card {
        background: rgba(28, 30, 41, 0.7);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 16px;
        padding: 24px;
        backdrop-filter: blur(10px);
        box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.25);
        margin-bottom: 20px;
    }
    
    .pred-card-up {
        background: linear-gradient(135deg, rgba(0, 184, 148, 0.12) 0%, rgba(0, 206, 201, 0.2) 100%);
        border: 1px solid rgba(0, 206, 201, 0.35);
        box-shadow: 0 0 25px rgba(0, 206, 201, 0.12);
        border-radius: 16px;
        padding: 24px;
        margin-bottom: 20px;
    }
    .pred-card-down {
        background: linear-gradient(135deg, rgba(250, 177, 160, 0.12) 0%, rgba(225, 112, 85, 0.2) 100%);
        border: 1px solid rgba(225, 112, 85, 0.35);
        box-shadow: 0 0 25px rgba(225, 112, 85, 0.12);
        border-radius: 16px;
        padding: 24px;
        margin-bottom: 20px;
    }
    
    .badge-up {
        background-color: #00b894;
        color: #ffffff;
        padding: 6px 16px;
        border-radius: 50px;
        font-weight: 700;
        font-size: 1.1em;
        text-shadow: 0 2px 4px rgba(0,0,0,0.15);
    }
    .badge-down {
        background-color: #d63031;
        color: #ffffff;
        padding: 6px 16px;
        border-radius: 50px;
        font-weight: 700;
        font-size: 1.1em;
        text-shadow: 0 2px 4px rgba(0,0,0,0.15);
    }
    
    /* Subtitle labels */
    .card-title {
        color: #a4b0be;
        font-size: 0.9rem;
        text-transform: uppercase;
        letter-spacing: 1.5px;
        font-weight: 600;
        margin-bottom: 8px;
    }
    .card-value {
        font-size: 2.2rem;
        font-weight: 700;
        line-height: 1.2;
    }
    </style>
    """,
    unsafe_allow_html=True
)

# Header Section
st.markdown(
    """
    <div style="background: linear-gradient(90deg, #1e1e2f 0%, #2d3436 100%); padding: 30px; border-radius: 16px; border: 1px solid rgba(255, 255, 255, 0.05); margin-bottom: 30px;">
        <h1 style="color: #ffffff; margin: 0; font-weight: 700; font-size: 2.8rem; letter-spacing: -1px;">
            Stock Direction Predictor
        </h1>
        <p style="color: #a4b0be; margin: 10px 0 0 0; font-size: 1.15rem; font-weight: 300;">
            An end-to-end Machine Learning pipeline utilising technical feature engineering, walk-forward time-series validation, and XGBoost to predict next-day stock price direction.
        </p>
    </div>
    """,
    unsafe_allow_html=True
)

CARD = """
<div class="{cls}">
    <div class="card-title">{title}</div>
    {body}
</div>
"""
MUTED = "color: #a4b0be; font-size: 0.9rem; margin-top: 5px;"
CHART_LAYOUT = dict(
    template="plotly_dark",
    margin=dict(l=50, r=50, t=10, b=10),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
)


def card(title: str, body: str, cls: str = "dashboard-card") -> None:
    st.markdown(CARD.format(cls=cls, title=title, body=body), unsafe_allow_html=True)


def file_stamp(*paths) -> tuple:
    """Modification times, so cached data refreshes after a sync or retrain."""
    return tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in paths)


@st.cache_data(show_spinner=False)
def cached_prices(ticker: str, stamp: tuple) -> pd.DataFrame:
    return load_prices(ticker)


@st.cache_data(show_spinner=False)
def cached_dataset(ticker: str, horizon: int, stamp: tuple) -> pd.DataFrame:
    return build_dataset(ticker, horizon)


def pct(value) -> str:
    return f"{value:.2%}" if value is not None else "N/A"


# ---------------------------------------------------------------- sidebar

st.sidebar.markdown("### Settings & Pipeline")
ticker_selection = st.sidebar.selectbox("Choose a Ticker", config.TICKERS + ["Custom Ticker"])
if ticker_selection == "Custom Ticker":
    ticker = st.sidebar.text_input("Enter Ticker symbol (e.g. MSFT)", "").upper().strip()
else:
    ticker = ticker_selection

st.sidebar.markdown("---")
st.sidebar.subheader("Actions")


def sync_ticker_data(t: str) -> bool:
    with st.spinner(f"Downloading {config.HISTORY_YEARS} years of data for {t} (plus market context)..."):
        try:
            if not sync_ticker(t):
                st.error("No data found for this ticker. Please check the spelling.")
                return False
        except Exception as ex:
            st.error(f"Error syncing data: {ex}")
            return False
    st.cache_data.clear()
    return True


def retrain_model(t: str) -> None:
    with st.spinner(f"Training {t} (pooled data, walk-forward CV, tuning, pruning)..."):
        try:
            train_and_save(t)
        except Exception as ex:
            st.error(f"Error training model: {ex}")
            return
    st.cache_data.clear()


processed_file_exists = bool(ticker) and config.processed_path(ticker).exists()

if ticker:
    if st.sidebar.button("Sync & Clean Latest Data"):
        if sync_ticker_data(ticker):
            st.rerun()

    if processed_file_exists and st.sidebar.button("Re-train Model on Ticker"):
        retrain_model(ticker)
        st.rerun()

st.sidebar.markdown(
    """
    <div style="background: rgba(255,255,255,0.05); padding: 15px; border-radius: 8px; font-size: 0.85rem; color: #a4b0be; margin-top: 20px;">
        <strong>Note:</strong><br>
        Walk-forward validation with a purge gap prevents temporal data leakage: no training label
        ever overlaps the period it is evaluated on.
    </div>
    """,
    unsafe_allow_html=True
)

# ---------------------------------------------------------------- main

if not ticker:
    st.info("Please select or enter a ticker symbol in the sidebar to begin.")
    st.stop()

if not processed_file_exists:
    st.warning(f"No processed data found for **{ticker}**. Let's download it now.")
    if st.button("Fetch Data & Setup Ticker") and sync_ticker_data(ticker):
        st.rerun()
    st.stop()

metrics = load_model_metrics(ticker)
model_loaded = config.model_path(ticker).exists()
horizon = metrics["horizon"] if metrics else config.HORIZON

data_files = [config.processed_path(ticker)] + [config.processed_path(t) for t in config.MARKET_TICKERS]
prices = cached_prices(ticker, file_stamp(config.processed_path(ticker)))
try:
    dataset = cached_dataset(ticker, horizon, file_stamp(*data_files))
except FileNotFoundError as ex:
    st.warning(f"{ex}")
    if st.button("Sync Market Data") and sync_ticker_data(ticker):
        st.rerun()
    st.stop()

prediction = predict(ticker, dataset) if model_loaded else None

latest_close, prev_close = prices["close"].iloc[-1], prices["close"].iloc[-2]
price_change = latest_close - prev_close
price_pct = price_change / prev_close * 100

col1, col2, col3, col4 = st.columns(4)

with col1:
    color = "#00b894" if price_change >= 0 else "#d63031"
    arrow = "▲" if price_change >= 0 else "▼"
    card("Latest Close Price",
         f'<div class="card-value">${latest_close:,.2f}</div>'
         f'<div style="color: {color}; font-weight: 600; margin-top: 5px;">'
         f'{arrow} {price_change:+.2f} ({price_pct:+.2f}%)</div>')

with col2:
    if prediction:
        is_up = prediction["prediction_label"] == 1
        card(f"Next {horizon}-Day Direction",
             f'<div class="card-value" style="margin-bottom: 10px;">'
             f'<span class="{"badge-up" if is_up else "badge-down"}">{prediction["prediction_text"]}</span></div>'
             f'<div style="{MUTED}">As of {prediction["latest_trading_date"]}</div>',
             cls="pred-card-up" if is_up else "pred-card-down")
    else:
        card(f"Next {horizon}-Day Direction",
             '<div style="font-size: 1.15rem; color: #fab1a0; margin-top: 10px; font-weight: 600;">Model not trained.</div>'
             f'<div style="{MUTED}">Click "Re-train Model" in the sidebar.</div>')

with col3:
    if prediction:
        card("Model Confidence",
             f'<div class="card-value">{prediction["confidence"]:.2%}</div>'
             f'<div style="{MUTED}">P(up): {prediction["probability_up"]:.2%}</div>')
    else:
        card("Model Confidence", '<div class="card-value" style="font-size: 1.5rem; color:#a4b0be; padding-top: 10px;">N/A</div>')

with col4:
    latest_rsi = dataset["rsi"].iloc[-1]
    rsi_label = "Overbought" if latest_rsi >= 70 else "Oversold" if latest_rsi <= 30 else "Neutral"
    card("RSI (14-day)",
         f'<div class="card-value">{latest_rsi:.1f}</div>'
         f'<div style="font-weight: 600; margin-top: 5px; color: #a4b0be;">State: {rsi_label}</div>')

if metrics:
    te = metrics["test"]
    edge = te["accuracy"] - te["always_up_accuracy"]
    st.caption(
        f"Out-of-sample ({metrics['test_period'][0]} to {metrics['test_period'][1]}): accuracy {te['accuracy']:.2%} "
        f"vs. {te['always_up_accuracy']:.2%} for always predicting UP ({edge:+.2%}), ROC-AUC {te['roc_auc']:.3f}. "
        "An AUC near 0.50 means the model has no real edge. Treat the prediction accordingly."
    )

# ---------------------------------------------------------------- charts

st.subheader("Financial Charts & Technical Indicators")
df_chart = add_chart_indicators(prices).tail(150).reset_index()  # last 150 days
show_overlays = st.checkbox("Overlay Bollinger Bands & SMA 20", value=True)

fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.7, 0.3])
fig.add_trace(go.Candlestick(x=df_chart["date"], open=df_chart["open"], high=df_chart["high"],
                             low=df_chart["low"], close=df_chart["close"], name="OHLC Price"), row=1, col=1)
if show_overlays:
    fig.add_trace(go.Scatter(x=df_chart["date"], y=df_chart["sma_20"], mode="lines",
                             line=dict(color="#ff7f50", width=1.5), name="SMA 20"), row=1, col=1)
    fig.add_trace(go.Scatter(x=df_chart["date"], y=df_chart["bb_upper"], mode="lines",
                             line=dict(color="#a4b0be", width=1, dash="dash"), name="BB Upper"), row=1, col=1)
    fig.add_trace(go.Scatter(x=df_chart["date"], y=df_chart["bb_lower"], mode="lines",
                             line=dict(color="#a4b0be", width=1, dash="dash"), fill="tonexty",
                             fillcolor="rgba(164, 176, 190, 0.05)", name="BB Lower"), row=1, col=1)
fig.add_trace(go.Bar(x=df_chart["date"], y=df_chart["volume"], name="Volume",
                     marker_color=np.where(df_chart["close"] >= df_chart["open"], "#00b894", "#d63031")),
              row=2, col=1)
fig.update_layout(height=600, xaxis_rangeslider_visible=False, **CHART_LAYOUT)
st.plotly_chart(fig, use_container_width=True)

if st.checkbox("Show MACD Technical Subplot", value=False):
    fig_macd = go.Figure()
    fig_macd.add_trace(go.Scatter(x=df_chart["date"], y=df_chart["macd"], line=dict(color="#17a2b8", width=1.5), name="MACD"))
    fig_macd.add_trace(go.Scatter(x=df_chart["date"], y=df_chart["macd_signal"], line=dict(color="#ffc107", width=1.5), name="Signal Line"))
    fig_macd.add_trace(go.Bar(x=df_chart["date"], y=df_chart["macd_histogram"], name="Histogram",
                              marker_color=np.where(df_chart["macd_histogram"] >= 0, "#00b894", "#d63031")))
    fig_macd.update_layout(height=300, **CHART_LAYOUT)
    st.plotly_chart(fig_macd, use_container_width=True)

# ---------------------------------------------------------------- details

st.subheader("🔍 Details & Pipelines Analysis")
tab1, tab2, tab3 = st.tabs(["Model Performance", "Backtest", "Engineered Features Data"])

with tab1:
    if not metrics:
        st.warning("No model metrics for this ticker. Click 'Re-train Model' in the sidebar.")
    else:
        st.markdown(
            f"**{metrics['selected_model']}** · {metrics['params']} · {len(metrics['features'])} features · "
            f"trained {metrics['trained_at']} on {', '.join(metrics['pooled_tickers'])} through {metrics['trained_through']}"
        )
        left, right = st.columns(2)
        with left:
            st.markdown("#### Walk-Forward Validation (average over folds)")
            st.dataframe(pd.DataFrame([
                {"Model": name, "Accuracy": pct(s["accuracy"]), "F1": pct(s["f1_score"]),
                 "ROC-AUC": f"{s['roc_auc']:.4f}" if s["roc_auc"] is not None else "N/A",
                 "Log loss": f"{s['log_loss']:.4f}"}
                for name, s in metrics["cv"].items()
            ]), hide_index=True, use_container_width=True)
            st.caption("Lower log loss is better. A model is only useful if it beats the Baseline row.")

            st.markdown("#### Holdout Test Set")
            te = metrics["test"]
            st.dataframe(pd.DataFrame([
                {"Metric": "Accuracy", "Value": pct(te["accuracy"])},
                {"Metric": "Always-UP accuracy", "Value": pct(te["always_up_accuracy"])},
                {"Metric": "F1", "Value": pct(te["f1_score"])},
                {"Metric": "ROC-AUC", "Value": f"{te['roc_auc']:.4f}"},
                {"Metric": "Log loss", "Value": f"{te['log_loss']:.4f}"},
                {"Metric": "Brier score", "Value": f"{te['brier']:.4f}"},
            ]), hide_index=True, use_container_width=True)

        with right:
            st.markdown("#### Calibration (test set)")
            cal = pd.DataFrame(metrics["calibration"])
            fig_cal = go.Figure()
            fig_cal.add_trace(go.Scatter(x=[0.3, 0.8], y=[0.3, 0.8], mode="lines",
                                         line=dict(color="#a4b0be", dash="dash"), name="Perfect"))
            fig_cal.add_trace(go.Scatter(x=cal["predicted"], y=cal["actual"], mode="lines+markers",
                                         line=dict(color="#00cec9"), name="Model",
                                         text=cal["count"], hovertemplate="pred %{x:.2f} / actual %{y:.2f} (n=%{text})"))
            fig_cal.update_layout(height=280, xaxis_title="Predicted P(up)", yaxis_title="Actual up rate", **CHART_LAYOUT)
            st.plotly_chart(fig_cal, use_container_width=True)

            st.markdown("#### Permutation Importance (top 15)")
            imp = pd.Series(metrics["feature_importance"]).sort_values().tail(15)
            fig_imp = go.Figure(go.Bar(x=imp.values, y=imp.index, orientation="h",
                                       marker_color=np.where(imp.values > 0, "#00b894", "#d63031")))
            fig_imp.update_layout(height=420, xaxis_title="Increase in log loss when shuffled", **CHART_LAYOUT)
            st.plotly_chart(fig_imp, use_container_width=True)

with tab2:
    if not metrics:
        st.warning("Train a model to see its backtest.")
    else:
        bt = metrics["backtest"]
        st.markdown(
            f"Long when P(up) > **{bt['threshold']:.2f}**, otherwise in cash; {bt['cost_per_trade'] * 1e4:.0f} bps per trade. "
            f"{bt['days']} test days, {bt['exposure']:.0%} of days invested, {bt['n_trades']} trades."
        )
        st.dataframe(pd.DataFrame([
            {"": label, "Total return": pct(s["total_return"]), "Annual return": pct(s["annual_return"]),
             "Sharpe": f"{s['sharpe']:.2f}", "Max drawdown": pct(s["max_drawdown"])}
            for label, s in [("Strategy", bt["strategy"]), ("Buy & hold", bt["buy_and_hold"])]
        ]), hide_index=True, use_container_width=True)

        curve = bt["equity_curve"]
        fig_eq = go.Figure()
        fig_eq.add_trace(go.Scatter(x=curve["dates"], y=curve["strategy"], name="Strategy", line=dict(color="#00cec9")))
        fig_eq.add_trace(go.Scatter(x=curve["dates"], y=curve["buy_and_hold"], name="Buy & hold", line=dict(color="#a4b0be")))
        fig_eq.update_layout(height=380, yaxis_title="Growth of $1", **CHART_LAYOUT)
        st.plotly_chart(fig_eq, use_container_width=True)

with tab3:
    st.markdown("#### Latest Model Features (last 5 days)")
    st.dataframe(dataset[feature_columns(dataset)].tail(5).style.format(precision=4))
