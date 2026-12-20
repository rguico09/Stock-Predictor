# Train, validate, tune and save a per-ticker direction model.
#
#   1. Build scale-free features for the chosen ticker (and, by default, every other
#      ticker in config.TICKERS, pooled into one training set).
#   2. Hold out the last TEST_FRACTION of the chosen ticker's dates as a test set, with a
#      HORIZON-day purge gap so no training label overlaps the test period.
#   3. Walk-forward CV (also purged) compares a baseline, a random forest and a small grid
#      of early-stopped XGBoost models, scored on the chosen ticker only.
#   4. Features with no permutation importance are pruned if that doesn't hurt CV log loss.
#   5. The final model is evaluated once on the test set (metrics, calibration, backtest)
#      and saved to models/xgb_{ticker}.pkl with its metadata in models/{ticker}_metrics.json.

import argparse
import datetime
import json

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import log_loss
from sklearn.model_selection import TimeSeriesSplit

from src import config
from src.evaluate import (average_metrics, backtest, calculate_metrics, calibration_table,
                          print_backtest_summary, print_evaluation_summary)
from src.features import build_dataset, feature_columns, load_market_data


# ---------------------------------------------------------------- data

def load_datasets(ticker: str, horizon: int, pool: bool) -> pd.DataFrame:
    """Labelled rows for the ticker (plus the pool), indexed by (ticker, date)."""
    market = load_market_data()
    tickers = [ticker] + ([t for t in config.TICKERS if t != ticker] if pool else [])

    frames = {}
    for t in tickers:
        try:
            frames[t] = build_dataset(t, horizon, market).dropna(subset=["target"])
        except FileNotFoundError:
            if t == ticker:
                raise
            print(f"  (skipping {t} in pool: no processed data)")
    return pd.concat(frames, names=["ticker", "date"])


def dates_of(df: pd.DataFrame) -> pd.Index:
    return df.index.get_level_values("date")


def holdout_split(data: pd.DataFrame, ticker: str, horizon: int):
    target_dates = data.loc[ticker].index
    split = int(len(target_dates) * (1 - config.TEST_FRACTION))
    test_start = target_dates[split]
    train_end = target_dates[split - horizon - 1]  # last label window ends before the test set

    dev = data[dates_of(data) <= train_end]
    test = data.loc[[ticker]]
    test = test[dates_of(test) >= test_start]
    return dev, test


def walk_forward_folds(dev: pd.DataFrame, ticker: str, horizon: int):
    """Yield (train rows from every pooled ticker, validation rows of `ticker`)."""
    target_dates = dev.loc[ticker].index
    tscv = TimeSeriesSplit(n_splits=config.N_SPLITS, gap=horizon)
    for train_idx, val_idx in tscv.split(target_dates):
        train = dev[dates_of(dev) <= target_dates[train_idx[-1]]]
        val = dev.loc[[ticker]]
        val = val[dates_of(val).isin(target_dates[val_idx])]
        yield train, val


def drop_dead_zone(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["future_return"].abs() > config.DEAD_ZONE]


# ---------------------------------------------------------------- models

def make_xgb(params: dict, early_stopping: bool = True, **overrides) -> xgb.XGBClassifier:
    kwargs = {**config.XGB_BASE_PARAMS, **params, **overrides}
    if not early_stopping:
        kwargs["early_stopping_rounds"] = None
    return xgb.XGBClassifier(**kwargs)


def fit_xgb(train: pd.DataFrame, features: list[str], params: dict, horizon: int) -> xgb.XGBClassifier:
    """Fit with early stopping on the most recent slice of the training window."""
    train = drop_dead_zone(train)
    unique_dates = dates_of(train).unique().sort_values()
    cut = int(len(unique_dates) * (1 - config.EARLY_STOPPING_FRACTION))
    inner = train[dates_of(train) < unique_dates[max(cut - horizon, 1)]]
    stop = train[dates_of(train) >= unique_dates[cut]]

    model = make_xgb(params)
    model.fit(inner[features], inner["target"], eval_set=[(stop[features], stop["target"])], verbose=False)
    return model


def fit_sklearn(estimator):
    def fit(train: pd.DataFrame, features: list[str]):
        train = drop_dead_zone(train)
        return estimator.fit(train[features], train["target"])
    return fit


def cross_validate(dev, ticker, horizon, features, fit_fn, label):
    folds, models, vals = [], [], []
    for train, val in walk_forward_folds(dev, ticker, horizon):
        model = fit_fn(train, features)
        probs = model.predict_proba(val[features])[:, 1]
        folds.append(calculate_metrics(val["target"], (probs > 0.5).astype(int), probs))
        models.append(model)
        vals.append(val)

    summary = average_metrics(folds)
    auc = f"{summary['roc_auc']:.4f}" if summary["roc_auc"] is not None else "N/A"
    print(f"  {label:28s} | acc {summary['accuracy']:.4f} | F1 {summary['f1_score']:.4f} "
          f"| AUC {auc} | log loss {summary['log_loss']:.4f}")
    return summary, models, vals


def permutation_importance(model, X: pd.DataFrame, y: pd.Series, n_repeats: int = 5) -> np.ndarray:
    """Mean increase in log loss when each feature is shuffled (higher = more useful).
    Written out by hand because sklearn's scorer can't inspect xgboost 2.1 models under sklearn 1.6."""
    rng = np.random.default_rng(config.RANDOM_STATE)
    baseline = log_loss(y, model.predict_proba(X)[:, 1], labels=[0, 1])
    importances = np.zeros(X.shape[1])
    for j, col in enumerate(X.columns):
        shuffled = X.copy()
        for _ in range(n_repeats):
            shuffled[col] = rng.permutation(X[col].to_numpy())
            importances[j] += log_loss(y, model.predict_proba(shuffled)[:, 1], labels=[0, 1]) - baseline
    return importances / n_repeats


def cv_permutation_importance(models, vals, features) -> pd.Series:
    scores = [permutation_importance(m, v[features], v["target"]) for m, v in zip(models, vals)]
    return pd.Series(np.mean(scores, axis=0), index=features).sort_values(ascending=False)


# ---------------------------------------------------------------- pipeline

def train_and_save(ticker: str, horizon: int = config.HORIZON, pool: bool = True) -> dict:
    data = load_datasets(ticker, horizon, pool)
    dev, test = holdout_split(data, ticker, horizon)
    all_features = feature_columns(data)
    pooled = sorted(data.index.get_level_values("ticker").unique())

    print(f"\n{ticker}: {horizon}-day direction | training pool {pooled}")
    print(f"  dev rows {len(dev):,} (through {dates_of(dev).max().date()}) | "
          f"test rows {len(test):,} ({dates_of(test).min().date()} .. {dates_of(test).max().date()})")
    print(f"\nWalk-forward validation ({config.N_SPLITS} purged folds, scored on {ticker}):")

    cv = {}
    cv["Baseline (prior)"], _, _ = cross_validate(
        dev, ticker, horizon, all_features, fit_sklearn(DummyClassifier(strategy="prior")), "Baseline (prior)")
    cv["Random Forest"], _, _ = cross_validate(
        dev, ticker, horizon, all_features, fit_sklearn(RandomForestClassifier(**config.RF_PARAMS)), "Random Forest")

    # Tune XGBoost over the grid
    best = None
    for params in config.XGB_PARAM_GRID:
        label = "XGBoost " + ", ".join(f"{k}={v}" for k, v in params.items())
        summary, models, vals = cross_validate(
            dev, ticker, horizon, all_features, lambda tr, f, p=params: fit_xgb(tr, f, p, horizon), label)
        if best is None or summary["log_loss"] < best["summary"]["log_loss"]:
            best = dict(params=params, summary=summary, models=models, vals=vals)
    cv["XGBoost (tuned)"] = best["summary"]

    # Prune features with no permutation importance
    importance = cv_permutation_importance(best["models"], best["vals"], all_features)
    kept = importance[importance > 0].index.tolist()
    if len(kept) < config.MIN_FEATURES:
        kept = importance.index[:config.MIN_FEATURES].tolist()
    pruned_summary, pruned_models, _ = cross_validate(
        dev, ticker, horizon, kept, lambda tr, f: fit_xgb(tr, f, best["params"], horizon),
        f"XGBoost (pruned to {len(kept)})")
    cv["XGBoost (tuned + pruned)"] = pruned_summary

    use_pruned = pruned_summary["log_loss"] <= best["summary"]["log_loss"]
    features = kept if use_pruned else all_features
    fold_models = pruned_models if use_pruned else best["models"]
    selected = "XGBoost (tuned + pruned)" if use_pruned else "XGBoost (tuned)"
    n_estimators = int(np.median([m.best_iteration for m in fold_models])) + 1
    print(f"\nSelected {selected}: {best['params']}, {len(features)} features, {n_estimators} trees")

    # Final fit on the whole development window, then one look at the test set
    train = drop_dead_zone(dev)
    final_model = make_xgb(best["params"], early_stopping=False, n_estimators=n_estimators)
    final_model.fit(train[features], train["target"])

    test_probs = final_model.predict_proba(test[features])[:, 1]
    test_metrics = calculate_metrics(test["target"], (test_probs > 0.5).astype(int), test_probs)
    always_up_accuracy = float(test["target"].mean())
    print_evaluation_summary(test_metrics, f"Test set ({ticker}, {horizon}-day direction)")
    print(f"Always-up baseline accuracy on test: {always_up_accuracy:.4f}")

    bt = backtest(test_probs, test["next_day_return"], dates_of(test))
    print_backtest_summary(bt)

    metadata = {
        "ticker": ticker,
        "horizon": horizon,
        "dead_zone": config.DEAD_ZONE,
        "trained_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "trained_through": str(dates_of(dev).max().date()),
        "test_period": [str(dates_of(test).min().date()), str(dates_of(test).max().date())],
        "pooled_tickers": pooled,
        "selected_model": selected,
        "params": {**best["params"], "n_estimators": n_estimators},
        "features": features,
        "cv": cv,
        "test": {**test_metrics, "always_up_accuracy": always_up_accuracy},
        "calibration": calibration_table(test["target"], test_probs),
        "backtest": bt,
        "feature_importance": importance.round(6).to_dict(),
    }

    config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final_model, "features": features, "horizon": horizon, "ticker": ticker},
                config.model_path(ticker))
    with open(config.metrics_path(ticker), "w") as f:
        json.dump(metadata, f, indent=2, default=float)
    print(f"\nSaved {config.model_path(ticker).relative_to(config.ROOT)} and "
          f"{config.metrics_path(ticker).relative_to(config.ROOT)}\n")
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and evaluate a stock direction model.")
    parser.add_argument("--ticker", default="NQ=F", help="Ticker symbol (e.g. AAPL, NVDA, NQ=F)")
    parser.add_argument("--all", action="store_true", help="Train one model per ticker in config.TICKERS")
    parser.add_argument("--horizon", type=int, default=config.HORIZON, help="Days ahead to predict")
    parser.add_argument("--no-pool", action="store_true", help="Train on this ticker's data only")
    args = parser.parse_args()

    for t in (config.TICKERS if args.all else [args.ticker]):
        train_and_save(t, horizon=args.horizon, pool=not args.no_pool)
