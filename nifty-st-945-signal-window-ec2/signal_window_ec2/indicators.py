import numpy as np
import pandas as pd


def rma(series: pd.Series, length: int):
    return series.ewm(alpha=1.0 / length, adjust=False).mean()


def compute_atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return rma(tr, length).rename("ATR")


def compute_rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    up = np.where(delta > 0, delta, 0.0)
    dn = np.where(delta < 0, -delta, 0.0)
    rs = rma(pd.Series(up, index=close.index), length) / rma(pd.Series(dn, index=close.index), length)
    rsi = 100 - (100 / (1 + rs))
    return rsi.rename(f"RSI{length}")


def compute_supertrend_tv(high: pd.Series, low: pd.Series, close: pd.Series, atr_len=7, factor=3.0):
    df = pd.DataFrame({"h": high, "l": low, "c": close})
    atr = compute_atr(pd.DataFrame({"high": high, "low": low, "close": close}), atr_len)
    hl2 = (df["h"] + df["l"]) / 2.0
    upper_basic = hl2 + factor * atr
    lower_basic = hl2 - factor * atr

    final_upper = upper_basic.copy()
    final_lower = lower_basic.copy()

    for i in range(1, len(df)):
        if not np.isnan(upper_basic.iat[i]) and not np.isnan(final_upper.iat[i - 1]):
            final_upper.iat[i] = (
                min(upper_basic.iat[i], final_upper.iat[i - 1])
                if df["c"].iat[i - 1] <= final_upper.iat[i - 1]
                else upper_basic.iat[i]
            )
        if not np.isnan(lower_basic.iat[i]) and not np.isnan(final_lower.iat[i - 1]):
            final_lower.iat[i] = (
                max(lower_basic.iat[i], final_lower.iat[i - 1])
                if df["c"].iat[i - 1] >= final_lower.iat[i - 1]
                else lower_basic.iat[i]
            )

    direction = np.full(len(df), 1, dtype=int)
    st_line = pd.Series(np.nan, index=df.index)
    for i in range(1, len(df)):
        if df["c"].iat[i] > final_upper.iat[i - 1]:
            direction[i] = 1
        elif df["c"].iat[i] < final_lower.iat[i - 1]:
            direction[i] = -1
        else:
            direction[i] = direction[i - 1]

        st_line.iat[i] = final_lower.iat[i] if direction[i] == 1 else final_upper.iat[i]

    st_line.name = "Supertrend"
    dir_series = pd.Series(direction, index=df.index, name="ST_dir")
    return st_line, dir_series
