# takes the raw OHLCV data of each ticker, cleans it and saves it to data/processed

import time

import pandas as pd

from src import config
from src.raw_data import download_raw


def clean_data(ticker: str) -> pd.DataFrame:
    df = pd.read_csv(config.raw_path(ticker), index_col=0)

    # Older yfinance exports have extra header rows (e.g. ",AAPL,AAPL,...");
    # anything whose index isn't a date is dropped.
    df.index = pd.to_datetime(df.index, errors="coerce")
    df = df[df.index.notna()]
    df.index.name = "date"

    df.columns = [col.lower().replace(" ", "_") for col in df.columns]
    df = df[["open", "high", "low", "close", "volume"]].apply(pd.to_numeric, errors="coerce")
    df = df[~df.index.duplicated(keep="last")].sort_index().ffill()

    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(config.processed_path(ticker))
    return df


def sync_ticker(ticker: str) -> bool:
    """Download and clean a ticker plus the market context series its features need."""
    if not download_raw(ticker):
        return False
    clean_data(ticker)

    for market_ticker in config.MARKET_TICKERS:
        if market_ticker != ticker:
            time.sleep(1)
            if download_raw(market_ticker):
                clean_data(market_ticker)
    return True


if __name__ == "__main__":
    for ticker in dict.fromkeys(config.TICKERS + config.MARKET_TICKERS):
        if config.raw_path(ticker).exists():
            clean_data(ticker)
            print(f"cleaned {ticker}")
        else:
            print(f"skipped {ticker} (no raw file; run src.raw_data first)")
