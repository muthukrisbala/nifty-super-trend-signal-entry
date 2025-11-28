import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


def load_env_file(path: str = ".env") -> None:
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _get_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() == "true"


@dataclass
class StrategyConfig:
    earliest_signal_time: str = field(default_factory=lambda: os.getenv("EARLIEST_SIGNAL_TIME", "10:15"))
    latest_signal_time: str = field(default_factory=lambda: os.getenv("LATEST_SIGNAL_TIME", "14:15"))
    eod_time: str = field(default_factory=lambda: os.getenv("EOD_TIME", "15:15"))
    tf_minutes: int = field(default_factory=lambda: int(os.getenv("TF_MINUTES", "5")))
    st_len: int = field(default_factory=lambda: int(os.getenv("ST_LEN", "7")))
    st_mul: float = field(default_factory=lambda: float(os.getenv("ST_MUL", "3")))
    rsi_len: int = field(default_factory=lambda: int(os.getenv("RSI_LEN", "14")))
    rsi_long_min: float = field(default_factory=lambda: float(os.getenv("RSI_LONG_MIN", "70")))
    rsi_short_max: float = field(default_factory=lambda: float(os.getenv("RSI_SHORT_MAX", "30")))
    pt_atr: float = field(default_factory=lambda: float(os.getenv("PT_ATR", "6.0")))
    sl_atr: float = field(default_factory=lambda: float(os.getenv("SL_ATR", "3.0")))
    base_qty: int = field(default_factory=lambda: int(os.getenv("BASE_QTY", "75")))
    lot_multiplier: int = field(default_factory=lambda: max(1, int(os.getenv("LOT_MULTIPLIER", "1"))))
    underlying_name: str = field(default_factory=lambda: os.getenv("UNDERLYING_NAME", "NIFTY"))
    nifty_index_token: int = field(default_factory=lambda: int(os.getenv("NIFTY_INDEX_TOKEN", "256265")))
    nifty_spot_symbol: str = field(default_factory=lambda: os.getenv("NIFTY_SPOT_SYMBOL", "NSE:NIFTY 50"))
    ddb_table: str = field(default_factory=lambda: os.getenv("DDB_TABLE", "nifty_st_signal_state"))
    trade_mode: str = field(default_factory=lambda: os.getenv("TRADE_MODE", "paper").lower())
    entry_on_signal_bar: bool = field(default_factory=lambda: _get_bool("ENTRY_ON_SIGNAL_BAR", "true"))
    loop_interval_seconds: int = field(default_factory=lambda: int(os.getenv("LOOP_INTERVAL_SECONDS", "5")))
    log_file: str = field(default_factory=lambda: os.getenv("LOG_FILE", ""))

    @classmethod
    def from_env(cls, env_file: Optional[str] = None) -> "StrategyConfig":
        if env_file:
            load_env_file(env_file)
        else:
            load_env_file()
        return cls()
