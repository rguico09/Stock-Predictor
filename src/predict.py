# Load a ticker's saved model and predict its direction from the latest trading day.

import argparse
import json

import joblib
import pandas as pd

from src import config
from src.features import build_dataset


def load_model_bundle(ticker: str) -> dict:
    path = config.model_path(ticker)
    if not path.exists():
        raise FileNotFoundError(f"No model trained for {ticker} (expected {path})")
    # joblib unpickles: only load model files this project wrote itself (src/model.py).
    return joblib.load(path)


def load_model_metrics(ticker: str) -> dict | None:
    path = config.metrics_path(ticker)
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def predict(ticker: str, dataset: pd.DataFrame | None = None) -> dict:
    """Predict from the latest row. Pass `dataset` (from build_dataset) to avoid rebuilding features."""
    bundle = load_model_bundle(ticker)
    model, features, horizon = bundle["model"], bundle["features"], bundle["horizon"]

    if dataset is None:
        dataset = build_dataset(ticker, horizon)
    if dataset.empty:
        raise ValueError("Not enough data to calculate features.")

    latest = dataset.iloc[[-1]]
    prob_up = float(model.predict_proba(latest[features])[0, 1])
    is_up = prob_up > 0.5

    return {
        "prediction_label": int(is_up),
        "prediction_text": "UP" if is_up else "DOWN/FLAT",
        "latest_trading_date": latest.index[0].strftime("%Y-%m-%d"),
        "horizon": horizon,
        "probability_up": prob_up,
        "confidence": prob_up if is_up else 1 - prob_up,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Predict direction from the latest trading day.")
    parser.add_argument("--ticker", default="NQ=F")
    args = parser.parse_args()

    result = predict(args.ticker)
    print(f"{args.ticker} as of {result['latest_trading_date']}: {result['prediction_text']} over the next "
          f"{result['horizon']} trading days (P(up) = {result['probability_up']:.2%}, "
          f"confidence {result['confidence']:.2%})")
