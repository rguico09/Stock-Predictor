# Stock Direction Predictor

A machine learning pipeline that predicts whether a stock or index will be **higher or lower 5 trading days from now** (the horizon is configurable). Built with Python, Scikit-Learn, XGBoost, and Streamlit.

> **Disclaimer:** This project is for learning and educational purposes only. It is not financial advice and should not be used to make real investment decisions.

---

## What it does

1. **Ingests 20 years of daily price data** from Yahoo Finance via `yfinance` for six tickers plus QQQ and the VIX as market context ([raw_data.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/raw_data.py)).
2. **Cleans and structures** the raw data ([process_data.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/process_data.py)).
3. **Engineers scale-free technical and market features**: ratios, returns and oscillators that mean the same thing at any price level ([features.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/features.py)).
4. **Pools every ticker into one training set**, then uses purged walk-forward validation to compare a baseline, a random forest and a small grid of early-stopped XGBoost models. It also prunes features with no permutation importance ([model.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/model.py)).
5. **Evaluates the final model once on a held-out test period**: accuracy vs. an always-UP baseline, ROC-AUC, log loss, Brier score, calibration, and a long/cash backtest against buy-and-hold ([evaluate.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/evaluate.py)).
6. **Predicts from the latest trading day** with the ticker's own saved model ([predict.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/predict.py)).
7. **Serves forecasts, charts, model diagnostics and the backtest** in a Streamlit dashboard ([dashboard.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/app/dashboard.py)).

All tickers, paths and modelling settings live in [config.py](file:///Users/rianelaurenceguico/Personal/Projects/Stock%20Predictor/Stock-Predictor/src/config.py).

---

## Project Structure

```
stock-predictor/
│
├── data/
│   ├── raw/                  # Downloaded price data (untouched CSV files)
│   └── processed/            # Cleaned dataframes with date indexes
│
├── src/
│   ├── config.py             # Tickers, paths and modelling settings
│   ├── raw_data.py           # Ingests raw data from yfinance
│   ├── process_data.py       # Cleans OHLCV columns and handles indexes
│   ├── features.py           # Technical indicators & feature engineering logic
│   ├── evaluate.py           # Computes classification performance metrics
│   ├── model.py              # Chronological splits, validation folds, and model training
│   └── predict.py            # Model loader and standalone predictor
│
├── app/
│   └── dashboard.py          # Streamlit UI with Plotly charts and sync capabilities
│
├── models/
│   ├── xgb_{TICKER}.pkl      # One saved model (plus its feature list) per ticker
│   └── {TICKER}_metrics.json # CV, test, calibration, backtest and feature importance
│
├── notebooks/
│   └── 01_testing.ipynb      # Interactive testing notebook
│
├── requirements.txt          # Requirements/dependencies list
└── README.md                 # Project README (This file)
```

---

## Getting Started

### 1. Installation

```bash
# Clone the repository
git clone https://github.com/your-username/stock-predictor.git
cd stock-predictor

# Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate        # macOS/Linux
# venv\Scripts\activate         # Windows (cmd)

# Install dependencies
pip install -r requirements.txt
```

*Note for macOS users:* XGBoost requires the OpenMP library to run. If you run into missing library errors, run:
```bash
brew install libomp
```

---

## Usage & CLI Guide

Run the pipeline steps sequentially from the project root:

### 1. Ingest Data
```bash
python3 -m src.raw_data
```
Fetches 20 years of daily data for the tickers in `config.TICKERS` (`AAPL`, `NVDA`, `AMZN`, `QQQ`, `NQ=F`, `ES=F`) plus `^VIX`, and saves them to `data/raw/`.

### 2. Clean & Format Data
```bash
python3 -m src.process_data
```
Normalises columns, indexes on dates, and saves files to `data/processed/`.

### 3. Train Model
```bash
python3 -m src.model --ticker AAPL                         # one ticker
python3 -m src.model --all                                 # every ticker in config.TICKERS
python3 -m src.model --ticker AAPL --horizon 1 --no-pool   # next-day target, AAPL data only
```
Runs purged walk-forward validation, tunes and prunes XGBoost, evaluates once on the holdout test set, and saves `models/xgb_AAPL.pkl` and `models/AAPL_metrics.json`.

### 4. Standalone Predict
```bash
python3 -m src.predict --ticker AAPL
```
Loads the ticker's model and prints the predicted direction, P(up) and confidence for the latest trading day.

### 5. Launch the Dashboard
```bash
python3 -m streamlit run app/dashboard.py
```
Launches the interactive dashboard in your default browser at `http://localhost:8501`.

---

## Features Engineered

Every feature is scale-free, so a model can learn from 2006 and 2026 prices alike and from several tickers at once.

* **Trend**: distance of the close from its 5/10/20/50-day SMAs and 5/10/20-day EMAs.
* **Momentum**: MACD line, signal and histogram as a fraction of price, RSI (14), Rate of Change (5, 10, 20 days).
* **Volatility**: rolling standard deviation of returns (5, 20 days) and their ratio, Bollinger Band width and %b, ATR as a fraction of price.
* **Volume**: 20-day OBV flow (net signed volume ÷ total volume) and volume ratio.
* **Returns & Calendar**: today's return, lags (1, 2, 5, 10 days), day of week, month.
* **Market Context**: QQQ return, trend and 5-day change, the ticker's relative strength vs. QQQ, and the VIX level, 5-day change and ratio to its 20-day average.

---

## Evaluation Approach

Time-series data cannot use randomised splits since they cause **data leakage** by letting models look into the future.

1. **Chronological holdout**: the last 20% of the ticker's dates are the test set. Training stops `horizon` days earlier, so no training label looks into the test period.
2. **Purged walk-forward validation**: `TimeSeriesSplit(n_splits=5, gap=horizon)` on the training period. Models train on all pooled tickers up to each fold and are scored on the chosen ticker only.
3. **Dead zone**: training rows whose forward return is within ±0.5% are dropped as noise. Evaluation keeps every row.
4. **Tuning and pruning**: XGBoost uses early stopping inside each fold and a small hyperparameter grid chosen by log loss. Features with no permutation importance are dropped if that doesn't hurt CV log loss.
5. **Honest scoring**: test accuracy is reported next to the always-UP baseline, together with ROC-AUC, log loss, Brier score and a calibration table. A long/cash backtest (5 bps per trade) is compared with buy-and-hold.

**What the current results show:** across all six tickers, test ROC-AUC is between 0.48 and 0.52, and every model ends up predicting UP almost every day. Technical indicators on these large, heavily traded instruments carry little or no edge over a 5-day horizon. The pipeline is built to show that honestly instead of reporting a flattering accuracy figure.

---

## Potential Extensions

* Support multiple tickers with a portfolio view.
* Add a React + Recharts frontend for a richer, customised dashboard interface.
* Experiment with LSTM or Transformer-based deep learning models for time-series forecasting.
