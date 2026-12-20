# Single source of truth for tickers, paths and modelling settings.

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
MODELS_DIR = ROOT / "models"

# Tickers the pipeline downloads and pools for training
TICKERS = ["AAPL", "NVDA", "AMZN", "QQQ", "NQ=F", "ES=F"]

# Market context series used as features for every ticker
MARKET_INDEX = "QQQ"
VOLATILITY_INDEX = "^VIX"
MARKET_TICKERS = [MARKET_INDEX, VOLATILITY_INDEX]

# Data
HISTORY_YEARS = 20

# Target: did the close rise over the next HORIZON trading days?
HORIZON = 5
# Training rows whose forward return is within +/- DEAD_ZONE are dropped (noise).
# Evaluation always uses every row.
DEAD_ZONE = 0.005

# Validation
TEST_FRACTION = 0.2
N_SPLITS = 5
EARLY_STOPPING_FRACTION = 0.15
RANDOM_STATE = 42

# Feature pruning: always keep at least this many features
MIN_FEATURES = 8

# Backtest
SIGNAL_THRESHOLD = 0.55     # go long when P(up) is above this
COST_PER_TRADE = 0.0005     # 5 bps each time the position changes
TRADING_DAYS = 252

XGB_BASE_PARAMS = dict(
    n_estimators=1000,          # upper bound; early stopping picks the real number
    learning_rate=0.03,
    subsample=0.8,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    eval_metric="logloss",
    early_stopping_rounds=50,
    random_state=RANDOM_STATE,
    n_jobs=-1,
)

# Small grid searched with walk-forward CV (selected by mean log loss)
XGB_PARAM_GRID = [
    dict(max_depth=2, min_child_weight=20),
    dict(max_depth=3, min_child_weight=20),
    dict(max_depth=3, min_child_weight=50),
    dict(max_depth=4, min_child_weight=100),
]

RF_PARAMS = dict(
    n_estimators=300,
    max_depth=6,
    min_samples_leaf=50,
    max_features="sqrt",
    random_state=RANDOM_STATE,
    n_jobs=-1,
)


def raw_path(ticker: str) -> Path:
    return RAW_DIR / f"{ticker}.csv"


def processed_path(ticker: str) -> Path:
    return PROCESSED_DIR / f"{ticker}_cleaned.csv"


def model_path(ticker: str) -> Path:
    return MODELS_DIR / f"xgb_{ticker}.pkl"


def metrics_path(ticker: str) -> Path:
    return MODELS_DIR / f"{ticker}_metrics.json"
