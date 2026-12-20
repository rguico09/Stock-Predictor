# downloads raw OHLCV data for specified tickers and saves it to data/raw

import datetime
import time

import pandas as pd
import yfinance as yf

from src import config


def load_data(ticker: str, years: int = config.HISTORY_YEARS) -> pd.DataFrame:
    end_date = datetime.datetime.today()
    start_date = end_date - datetime.timedelta(days=years * 365)

    return yf.download(
        ticker,
        start=start_date,
        end=end_date,
        auto_adjust=True,
        multi_level_index=False,
        progress=False,
    )


def download_raw(ticker: str, years: int = config.HISTORY_YEARS) -> bool:
    """Download a ticker and save it to data/raw. Returns False if nothing came back."""
    df = load_data(ticker, years)
    if df.empty:
        return False

    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    df.reset_index().to_csv(config.raw_path(ticker), index=False)
    return True


if __name__ == "__main__":
    for ticker in dict.fromkeys(config.TICKERS + config.MARKET_TICKERS):
        ok = download_raw(ticker)
        print(f"{ticker:6s} {'ok' if ok else 'NO DATA'}")
        time.sleep(1)  # slight delay to avoid rate limiting
