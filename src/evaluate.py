# Classification metrics, probability calibration and a simple long/flat backtest.

from typing import Any, Optional

import numpy as np
import pandas as pd
from sklearn.metrics import (accuracy_score, brier_score_loss, confusion_matrix,
                             f1_score, log_loss, roc_auc_score)

from src import config


def calculate_metrics(y_true, y_pred, y_prob: Optional[np.ndarray] = None) -> dict[str, Any]:
    metrics = {
        "accuracy": accuracy_score(y_true, y_pred),
        "f1_score": f1_score(y_true, y_pred, zero_division=0),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
        "roc_auc": None,
        "log_loss": None,
        "brier": None,
    }
    if y_prob is not None:
        metrics["log_loss"] = log_loss(y_true, y_prob, labels=[0, 1])
        metrics["brier"] = brier_score_loss(y_true, y_prob)
        if len(np.unique(y_true)) > 1:  # AUC is undefined when a fold has only one class
            metrics["roc_auc"] = roc_auc_score(y_true, y_prob)
    return metrics


def average_metrics(fold_metrics: list[dict]) -> dict[str, Optional[float]]:
    out = {}
    for key in ["accuracy", "f1_score", "roc_auc", "log_loss", "brier"]:
        values = [m[key] for m in fold_metrics if m.get(key) is not None]
        out[key] = float(np.mean(values)) if values else None
    return out


def calibration_table(y_true, y_prob, n_bins: int = 5) -> list[dict]:
    """Average predicted P(up) vs. how often it actually went up, per probability quantile."""
    df = pd.DataFrame({"y": np.asarray(y_true), "p": np.asarray(y_prob)})
    df["bin"] = pd.qcut(df["p"], q=n_bins, duplicates="drop")
    table = df.groupby("bin", observed=True).agg(predicted=("p", "mean"), actual=("y", "mean"), count=("y", "size"))
    return [
        {"predicted": float(r.predicted), "actual": float(r.actual), "count": int(r.count)}
        for r in table.itertuples()
    ]


def backtest(probs, next_day_returns, dates=None,
             threshold: float = config.SIGNAL_THRESHOLD,
             cost: float = config.COST_PER_TRADE) -> dict[str, Any]:
    """Long when P(up) > threshold, otherwise in cash; the position is held for the next day."""
    returns = pd.Series(np.asarray(next_day_returns, dtype=float), index=dates)
    position = pd.Series((np.asarray(probs) > threshold).astype(float), index=returns.index)
    trades = position.diff().abs().fillna(position.iloc[0])
    strategy = position * returns - trades * cost

    def summarize(r: pd.Series) -> dict[str, float]:
        equity = (1 + r).cumprod()
        years = len(r) / config.TRADING_DAYS
        std = r.std()
        return {
            "total_return": float(equity.iloc[-1] - 1),
            "annual_return": float(equity.iloc[-1] ** (1 / years) - 1) if years > 0 else 0.0,
            "sharpe": float(r.mean() / std * np.sqrt(config.TRADING_DAYS)) if std > 0 else 0.0,
            "max_drawdown": float((equity / equity.cummax() - 1).min()),
        }

    return {
        "threshold": threshold,
        "cost_per_trade": cost,
        "days": int(len(returns)),
        "exposure": float(position.mean()),
        "n_trades": int(trades.sum()),
        "strategy": summarize(strategy),
        "buy_and_hold": summarize(returns),
        "equity_curve": {
            "dates": [str(d.date()) if hasattr(d, "date") else str(d) for d in returns.index],
            "strategy": (1 + strategy).cumprod().round(5).tolist(),
            "buy_and_hold": (1 + returns).cumprod().round(5).tolist(),
        },
    }


def _fmt(value, pct=False):
    if value is None:
        return "N/A"
    return f"{value:.2%}" if pct else f"{value:.4f}"


def print_evaluation_summary(metrics: dict[str, Any], title: str = "Evaluation Summary") -> None:
    print(f"\n{'=' * 10} {title} {'=' * 10}")
    print(f"Accuracy: {_fmt(metrics['accuracy'])}")
    print(f"F1 Score: {_fmt(metrics['f1_score'])}")
    print(f"ROC AUC:  {_fmt(metrics.get('roc_auc'))}")
    print(f"Log loss: {_fmt(metrics.get('log_loss'))}")
    print(f"Brier:    {_fmt(metrics.get('brier'))}")

    cm = metrics["confusion_matrix"]
    print("\nConfusion Matrix:")
    print("                 Pred Down/Flat  Pred Up")
    print(f"True Down/Flat   {cm[0][0]:<15} {cm[0][1]}")
    print(f"True Up          {cm[1][0]:<15} {cm[1][1]}")
    print("=" * (len(title) + 22))


def print_backtest_summary(result: dict[str, Any]) -> None:
    print(f"\nBacktest (long when P(up) > {result['threshold']:.2f}, "
          f"{result['cost_per_trade'] * 1e4:.0f} bps per trade, {result['days']} days, "
          f"exposure {result['exposure']:.0%}, {result['n_trades']} trades)")
    for name in ["strategy", "buy_and_hold"]:
        s = result[name]
        print(f"  {name:13s} | total {s['total_return']:+.2%} | annual {s['annual_return']:+.2%} "
              f"| Sharpe {s['sharpe']:.2f} | max DD {s['max_drawdown']:.2%}")


if __name__ == "__main__":
    y_true = np.array([1, 0, 1, 1, 0, 1, 0, 0, 1, 0])
    y_prob = np.array([0.9, 0.1, 0.4, 0.85, 0.2, 0.75, 0.6, 0.15, 0.95, 0.3])
    print_evaluation_summary(calculate_metrics(y_true, (y_prob > 0.5).astype(int), y_prob), "Sample Model Evaluation")
    print(calibration_table(y_true, y_prob))
