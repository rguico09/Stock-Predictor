# Feature engineering. Every model feature is scale-free (a ratio, return or
# oscillator) so it means the same thing at $20 or $200, and so data from
# different tickers can be pooled into one training set.

import numpy as np
import pandas as pd

from src import config

PRICE_COLUMNS = ["open", "high", "low", "close", "volume"]
TARGET_COLUMNS = ["future_return", "target", "next_day_return"]


# ---------------------------------------------------------------- loading

def load_prices(ticker: str) -> pd.DataFrame:
    path = config.processed_path(ticker)
    if not path.exists():
        raise FileNotFoundError(f"Cleaned data not found for {ticker} at {path}")
    return pd.read_csv(path, index_col="date", parse_dates=True).sort_index()


def load_market_data() -> pd.DataFrame:
    """Closing prices of the market index and the volatility index."""
    missing = [t for t in config.MARKET_TICKERS if not config.processed_path(t).exists()]
    if missing:
        raise FileNotFoundError(
            f"Market context data missing for {missing}. Sync data first "
            "(python3 -m src.raw_data && python3 -m src.process_data)."
        )
    return pd.DataFrame({
        "mkt_close": load_prices(config.MARKET_INDEX)["close"],
        "vix_close": load_prices(config.VOLATILITY_INDEX)["close"],
    })


# ---------------------------------------------------------------- shared indicator maths

def bollinger(close: pd.Series, window: int = 20, num_std: float = 2.0):
    mid = close.rolling(window).mean()
    std = close.rolling(window).std()
    return mid, mid + num_std * std, mid - num_std * std


def macd(close: pd.Series):
    line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    signal = line.ewm(span=9, adjust=False).mean()
    return line, signal, line - signal


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    delta = close.diff()
    avg_gain = delta.clip(lower=0).ewm(com=window - 1, adjust=False).mean()
    avg_loss = (-delta.clip(upper=0)).ewm(com=window - 1, adjust=False).mean()
    return 100 - 100 / (1 + avg_gain / avg_loss)


def atr(df: pd.DataFrame, window: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    true_range = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return true_range.ewm(span=window, adjust=False).mean()


# ---------------------------------------------------------------- model features

def add_trend_features(df: pd.DataFrame, sma_windows=(5, 10, 20, 50), ema_windows=(5, 10, 20)) -> pd.DataFrame:
    # Distance of the close from its moving averages, as a fraction
    close = df["close"]
    for w in sma_windows:
        df[f"close_sma_{w}"] = close / close.rolling(w).mean() - 1
    for w in ema_windows:
        df[f"close_ema_{w}"] = close / close.ewm(span=w, adjust=False).mean() - 1
    return df


def add_momentum_features(df: pd.DataFrame, roc_windows=(5, 10, 20)) -> pd.DataFrame:
    close = df["close"]
    line, signal, hist = macd(close)
    df["macd_pct"] = line / close
    df["macd_signal_pct"] = signal / close
    df["macd_hist_pct"] = hist / close
    df["rsi"] = rsi(close)
    for w in roc_windows:
        df[f"roc_{w}"] = close.pct_change(w)
    return df


def add_volatility_features(df: pd.DataFrame, daily_return: pd.Series, windows=(5, 20)) -> pd.DataFrame:
    for w in windows:
        df[f"volatility_{w}"] = daily_return.rolling(w).std()
    df["volatility_ratio"] = df[f"volatility_{windows[0]}"] / df[f"volatility_{windows[-1]}"]

    mid, upper, lower = bollinger(df["close"])
    df["bb_width_pct"] = (upper - lower) / mid
    df["bb_pct_b"] = (df["close"] - lower) / (upper - lower)
    df["atr_pct"] = atr(df) / df["close"]
    return df


def add_volume_features(df: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    volume = df["volume"]
    signed_volume = np.sign(df["close"].diff()) * volume
    # Net OBV flow over the window as a share of total volume: -1 (all selling) .. 1 (all buying)
    df["obv_flow"] = signed_volume.rolling(window).sum() / volume.rolling(window).sum()
    df["volume_ratio"] = volume / volume.rolling(window).mean()
    return df


def add_lag_features(df: pd.DataFrame, daily_return: pd.Series, lags=(1, 2, 5, 10)) -> pd.DataFrame:
    df["return_1"] = daily_return
    for lag in lags:
        df[f"return_lag_{lag}"] = daily_return.shift(lag)
    return df


def add_calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    df["day_of_week"] = df.index.dayofweek
    df["month"] = df.index.month
    return df


def add_market_features(df: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
    # Align market series to this ticker's trading days (futures trade on some extra days)
    market = market.reindex(market.index.union(df.index)).ffill().reindex(df.index)
    mkt, vix = market["mkt_close"], market["vix_close"]

    df["mkt_return_1"] = mkt.pct_change()
    df["mkt_roc_5"] = mkt.pct_change(5)
    df["mkt_close_sma_20"] = mkt / mkt.rolling(20).mean() - 1
    df["rel_strength_5"] = df["roc_5"] - df["mkt_roc_5"]
    df["rel_strength_20"] = df["roc_20"] - mkt.pct_change(20)
    df["vix_level"] = vix
    df["vix_change_5"] = vix.pct_change(5)
    df["vix_sma_ratio"] = vix / vix.rolling(20).mean()
    return df


def add_all_features(df: pd.DataFrame, market: pd.DataFrame | None = None) -> pd.DataFrame:
    """Return a copy of a price DataFrame (date index) with every model feature added.
    Warm-up rows are dropped; the latest rows are kept even though they have no target yet."""
    if market is None:
        market = load_market_data()

    df = df[PRICE_COLUMNS].copy()
    daily_return = df["close"].pct_change()

    df = add_trend_features(df)
    df = add_momentum_features(df)
    df = add_volatility_features(df, daily_return)
    df = add_volume_features(df)
    df = add_lag_features(df, daily_return)
    df = add_calendar_features(df)
    df = add_market_features(df, market)

    df = df.replace([np.inf, -np.inf], np.nan)
    return df.dropna(subset=feature_columns(df))


def feature_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c not in PRICE_COLUMNS + TARGET_COLUMNS]


# ---------------------------------------------------------------- target

def add_target(df: pd.DataFrame, horizon: int = config.HORIZON) -> pd.DataFrame:
    """target = 1 if the close is higher `horizon` days later, 0 if not, NaN if unknown yet."""
    future_return = df["close"].shift(-horizon) / df["close"] - 1
    df["future_return"] = future_return
    df["target"] = (future_return > 0).astype(float).where(future_return.notna())
    df["next_day_return"] = df["close"].pct_change().shift(-1)  # used by the backtest
    return df


def build_dataset(ticker: str, horizon: int = config.HORIZON, market: pd.DataFrame | None = None) -> pd.DataFrame:
    return add_target(add_all_features(load_prices(ticker), market), horizon)


# ---------------------------------------------------------------- chart-only indicators

def add_chart_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Price-level indicators for plotting (not model inputs)."""
    df = df.copy()
    df["sma_20"], df["bb_upper"], df["bb_lower"] = bollinger(df["close"])
    df["macd"], df["macd_signal"], df["macd_histogram"] = macd(df["close"])
    return df


if __name__ == "__main__":
    featured = build_dataset("NQ=F")
    print(f"Shape: {featured.shape}")
    print(f"\nFeature columns ({len(feature_columns(featured))}):\n{feature_columns(featured)}")
    print(featured.tail())
