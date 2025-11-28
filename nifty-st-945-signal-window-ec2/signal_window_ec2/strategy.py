import datetime as dt
import json
import logging
from dataclasses import dataclass
from typing import Optional

import pytz

from .broker_kite import KiteBroker as Broker
from .config import StrategyConfig
from .indicators import compute_atr, compute_rsi, compute_supertrend_tv
from .state_store import TradeState

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def parse_hhmm(s: str) -> dt.time:
    hh, mm = map(int, s.split(":"))
    return dt.time(hh, mm)


def now_ist() -> dt.datetime:
    return dt.datetime.now(tz=IST)


def nearest_weekly_expiry_ist(t: dt.datetime, eod_time: dt.time) -> dt.date:
    t_ist = t.astimezone(IST)
    d = t_ist.date()
    wd = t_ist.weekday()
    target_wd = 1
    days_ahead = (target_wd - wd) % 7
    if days_ahead == 0 and t_ist.time() > eod_time:
        days_ahead = 7
    return d + dt.timedelta(days=days_ahead)


def round_strike(x: float, step: int = 50):
    return int(round(x / step) * step)


def compute_levels(entry_px: float, entry_atr: float, direction: int, pt_atr: float, sl_atr: float):
    if direction == 1:
        tp = entry_px + pt_atr * entry_atr
        sl = entry_px - sl_atr * entry_atr
    else:
        tp = entry_px - pt_atr * entry_atr
        sl = entry_px + sl_atr * entry_atr
    return round(tp), round(sl)


@dataclass
class SchedulerController:
    def request_stop(self, reason: str):
        logger.info("Scheduler stop requested (%s)", reason)


class StrategyEngine:
    def __init__(
        self,
        config: StrategyConfig,
        broker: Optional[Broker] = None,
        state: Optional[TradeState] = None,
        scheduler: Optional[SchedulerController] = None,
    ):
        self.config = config
        self.broker = broker or Broker()
        self.state = state or TradeState(config.ddb_table)
        self.scheduler = scheduler or SchedulerController()

        self.earliest_t = parse_hhmm(self.config.earliest_signal_time)
        self.latest_t = parse_hhmm(self.config.latest_signal_time)
        self.eod_t = parse_hhmm(self.config.eod_time)

    def run_cycle(self, now: Optional[dt.datetime] = None) -> dict:
        t0 = now or now_ist()
        now_time = t0.time()
        day_key = t0.strftime("%Y-%m-%d")

        resp = {"now": str(t0), "mode": self.config.trade_mode, "broker": "kite"}

        try:
            candles = self._load_candles(t0)
            if candles.empty:
                return {"ok": True, "data": {"note": "no candles"}}

            df = candles.set_index("date")

            # Drop in-progress bar to avoid mid-bar RSI/ST.
            t0_ist = t0.astimezone(IST)
            last_bar_start = df.index[-1]
            if last_bar_start.tzinfo is None:
                last_bar_start_ist = IST.localize(last_bar_start)
            else:
                last_bar_start_ist = last_bar_start.astimezone(IST)
            last_bar_end_ist = last_bar_start_ist + dt.timedelta(minutes=self.config.tf_minutes)
            if t0_ist < last_bar_end_ist and len(df.index) > 1:
                df = df.iloc[:-1]

            if df.empty:
                return {"ok": True, "data": {"note": "no closed bars"}}

            rsi = compute_rsi(df["close"], self.config.rsi_len)
            st_line, st_dir = compute_supertrend_tv(
                df["high"], df["low"], df["close"], atr_len=self.config.st_len, factor=self.config.st_mul
            )
            atr = compute_atr(df, 14)

            if self.config.entry_on_signal_bar:
                if len(df.index) < 1:
                    return {"ok": True, "data": {"note": "not enough bars"}}
                signal_bar = df.index[-1]
                entry_bar = signal_bar
                last_close_bar = signal_bar
            else:
                if len(df.index) < 2:
                    return {"ok": True, "data": {"note": "not enough bars"}}
                entry_bar = df.index[-1]
                signal_bar = df.index[-2]
                last_close_bar = signal_bar

            have_position, day_closed, day_skipped = self._fetch_day_state(day_key)

            if day_closed:
                self._stop_scheduler("already_closed")
                resp["entry"] = {"skipped": True, "reason": "already_traded"}
            elif day_skipped:
                self._stop_scheduler("already_skipped")
                resp["entry"] = {"skipped": True, "reason": "gate_failed"}
            elif not have_position:
                if now_time < self.earliest_t:
                    resp["entry"] = {"waiting": True, "reason": "before_window", "earliest": str(self.earliest_t)}
                elif now_time >= self.latest_t:
                    skip_doc = {
                        "day": day_key,
                        "status": "SKIPPED",
                        "ts_skip": str(t0),
                        "entry_bar": str(signal_bar),
                        "reason": "window_expired",
                    }
                    self.state.put(skip_doc)
                    self._stop_scheduler("entry_window_expired")
                    resp["entry"] = {"skipped": True, "reason": "window_expired"}
                else:
                    signal_time = signal_bar.time()
                    rsi_signal = float(rsi.loc[signal_bar])
                    st_signal = int(st_dir.loc[signal_bar])
                    atr_signal = float(atr.loc[signal_bar])

                    direction = None
                    if (signal_time >= self.earliest_t) and (signal_time < self.latest_t):
                        if st_signal == 1 and rsi_signal >= self.config.rsi_long_min:
                            direction = 1
                        elif st_signal == -1 and rsi_signal <= self.config.rsi_short_max:
                            direction = -1

                    if direction is not None:
                        entry_px = float(df.loc[entry_bar, "open"])
                        entry_atr = atr_signal

                        tp_spot, sl_spot = compute_levels(entry_px, entry_atr, direction, self.config.pt_atr, self.config.sl_atr)

                        strike_basis = entry_px
                        strike = round_strike(strike_basis, 50)

                        expiry = nearest_weekly_expiry_ist(t0, self.eod_t)
                        ce_opt = self.broker.find_option(self.config.underlying_name, expiry, strike, "CE")
                        pe_opt = self.broker.find_option(self.config.underlying_name, expiry, strike, "PE")
                        if not ce_opt or not pe_opt:
                            raise RuntimeError("Option discovery (CE/PE) failed")

                        lot_ce = int(ce_opt.get("lot_size", 75))
                        lot_pe = int(pe_opt.get("lot_size", 75))
                        lot = max(lot_ce, lot_pe)
                        base_qty_aligned = max(lot, ((self.config.base_qty + lot - 1) // lot) * lot)
                        qty = base_qty_aligned * self.config.lot_multiplier

                        if direction == 1:
                            leg_specs = [
                                {"opt": ce_opt, "side": 1, "otype": "CE"},
                                {"opt": pe_opt, "side": -1, "otype": "PE"},
                            ]
                        else:
                            leg_specs = [
                                {"opt": ce_opt, "side": -1, "otype": "CE"},
                                {"opt": pe_opt, "side": 1, "otype": "PE"},
                            ]

                        legs_state = []
                        entry_order_ids = []
                        net_entry_value = 0.0
                        for spec in leg_specs:
                            opt = spec["opt"]
                            symbol = opt["tradingsymbol"]
                            entry_opt_px = self.broker.get_option_ltp(symbol)
                            net_entry_value += entry_opt_px * spec["side"]

                            if self.config.trade_mode == "live":
                                if spec["side"] == 1:
                                    order_id = self.broker.buy_option_market(symbol, qty)
                                else:
                                    order_id = self.broker.sell_option_market(symbol, qty)
                            else:
                                action = "BUY" if spec["side"] == 1 else "SELL"
                                order_id = f"PAPER-ENTRY-{action}"

                            entry_order_ids.append(order_id)
                            legs_state.append(
                                {
                                    "symbol": symbol,
                                    "token": opt["instrument_token"],
                                    "side": spec["side"],
                                    "qty": qty,
                                    "option_type": spec["otype"],
                                    "entry_price": entry_opt_px,
                                    "entry_order_id": order_id,
                                }
                            )

                        new_state = {
                            "day": day_key,
                            "status": "OPEN",
                            "ts_entry": str(t0),
                            "dir": direction,
                            "entry_spot": entry_px,
                            "entry_atr": entry_atr,
                            "tp_spot": tp_spot,
                            "sl_spot": sl_spot,
                            "entry_bar": str(entry_bar),
                            "signal_bar": str(signal_bar),
                            "signal_time": str(signal_time),
                            "rsi_entry": rsi_signal,
                            "st_dir_entry": st_signal,
                            "option_symbol": f"{ce_opt['tradingsymbol']}|{pe_opt['tradingsymbol']}",
                            "option_token": f"{ce_opt['instrument_token']}|{pe_opt['instrument_token']}",
                            "qty": qty,
                            "lot_multiplier": self.config.lot_multiplier,
                            "order_id_entry": "|".join(entry_order_ids),
                            "entry_option_price": net_entry_value,
                            "paper": self.config.trade_mode != "live",
                            "legs": legs_state,
                            "synthetic_type": "LONG" if direction == 1 else "SHORT",
                        }
                        self.state.put(new_state)
                        resp["entry"] = new_state
                    else:
                        resp["entry"] = {
                            "waiting": True,
                            "reason": "no_signal",
                            "signal_bar": str(signal_bar),
                            "signal_time": str(signal_time),
                            "st_dir": st_signal,
                            "rsi": rsi_signal,
                        }

            st_doc = self.state.get(day_key)
            if st_doc and st_doc.get("status") == "OPEN":
                direction = int(st_doc["dir"])
                bar_t = last_close_bar
                spot_close = float(df.loc[bar_t, "close"])
                paper_trade = bool(st_doc.get("paper", self.config.trade_mode != "live"))

                hit_pt = (spot_close >= st_doc["tp_spot"]) if direction == 1 else (spot_close <= st_doc["tp_spot"])
                hit_sl = (spot_close <= st_doc["sl_spot"]) if direction == 1 else (spot_close >= st_doc["sl_spot"])

                cur_dir = int(st_dir.loc[bar_t])
                reversed_sig = cur_dir != direction

                exit_reason = None
                if hit_pt:
                    exit_reason = "PT"
                elif hit_sl:
                    exit_reason = "SL"
                elif reversed_sig:
                    exit_reason = "Reversal"
                elif now_time >= self.eod_t:
                    exit_reason = "EOD"

                if exit_reason:
                    legs = st_doc.get("legs")
                    exit_order_ids = []
                    exit_option_price = None
                    exit_leg_details = None
                    paper_pnl_val = None

                    if legs:
                        exit_leg_details = []
                        net_exit_value = 0.0
                        total_pnl = 0.0
                        for leg in legs:
                            symbol = leg.get("symbol")
                            if not symbol:
                                continue
                            side = int(leg.get("side", 1))
                            leg_qty = int(leg.get("qty", st_doc.get("qty", self.config.base_qty * self.config.lot_multiplier)))
                            exit_px = self.broker.get_option_ltp(symbol)
                            net_exit_value += exit_px * side

                            entry_price = float(leg.get("entry_price", exit_px))
                            leg_pnl = (exit_px - entry_price) * leg_qty * (1 if side == 1 else -1)

                            if not paper_trade:
                                if side == 1:
                                    order_id = self.broker.sell_option_market(symbol, leg_qty)
                                else:
                                    order_id = self.broker.buy_option_market(symbol, leg_qty)
                            else:
                                action = "SELL" if side == 1 else "BUY"
                                order_id = f"PAPER-EXIT-{action}"

                            exit_order_ids.append(order_id)
                            exit_leg_details.append(
                                {
                                    "symbol": symbol,
                                    "side": side,
                                    "qty": leg_qty,
                                    "exit_price": exit_px,
                                    "exit_order_id": order_id,
                                }
                            )

                            if st_doc.get("paper", paper_trade):
                                total_pnl += leg_pnl

                        exit_option_price = net_exit_value
                        if st_doc.get("paper", paper_trade):
                            paper_pnl_val = total_pnl
                    else:
                        exit_opt_px = self.broker.get_option_ltp(st_doc["option_symbol"])
                        exit_option_price = exit_opt_px

                        if not paper_trade:
                            order_id = self.broker.sell_option_market(st_doc["option_symbol"], st_doc["qty"])
                        else:
                            order_id = "PAPER-EXIT"
                        exit_order_ids.append(order_id)

                        if st_doc.get("paper", True):
                            try:
                                pnl = (exit_opt_px - float(st_doc.get("entry_option_price", exit_opt_px))) * int(
                                    st_doc.get("qty", 0)
                                )
                                paper_pnl_val = pnl
                            except Exception:
                                paper_pnl_val = None

                    out = {
                        "day": day_key,
                        "status": "CLOSED",
                        "exit_reason": exit_reason,
                        "ts_exit": str(t0),
                        "spot_close_bar": str(bar_t),
                        "spot_close": spot_close,
                        "order_id_exit": "|".join(exit_order_ids),
                        "exit_option_price": exit_option_price,
                    }
                    if paper_pnl_val is not None:
                        out["paper_pnl"] = paper_pnl_val
                    self.state.update_exit(day_key, out)

                    resp_exit = dict(out)
                    if exit_leg_details:
                        resp_exit["legs"] = exit_leg_details
                    logger.info("Exit %s triggered at %s (spot %.2f).", exit_reason, bar_t, spot_close)
                    self._stop_scheduler(f"exit_{exit_reason.lower()}")
                    resp["exit"] = resp_exit
                else:
                    resp["manage"] = {
                        "bar": str(bar_t),
                        "spot_close": spot_close,
                        "tp_spot": st_doc["tp_spot"],
                        "sl_spot": st_doc["sl_spot"],
                        "dir": direction,
                        "st_dir_now": cur_dir,
                    }

            self._log_heartbeat(resp)
            return {"ok": True, "data": resp}
        except Exception as exc:
            logger.exception("Strategy cycle failed")
            return {"ok": False, "err": str(exc)}

    def _load_candles(self, now: dt.datetime):
        from_dt = (now - dt.timedelta(days=5)).astimezone(IST).replace(hour=9, minute=0, second=0, microsecond=0)
        return self.broker.get_ohlc_5m(self.config.nifty_index_token, from_dt, now)

    def _fetch_day_state(self, day_key: str):
        st_doc = self.state.get(day_key)
        have_position = bool(st_doc and st_doc.get("status") == "OPEN")
        day_closed = bool(st_doc and st_doc.get("status") == "CLOSED")
        day_skipped = bool(st_doc and st_doc.get("status") == "SKIPPED")
        return have_position, day_closed, day_skipped

    def _stop_scheduler(self, reason: str):
        self.scheduler.request_stop(reason)

    @staticmethod
    def _log_heartbeat(payload: dict):
        try:
            logger.info("HEARTBEAT %s", json.dumps(payload, default=str))
        except Exception as exc:
            logger.warning("Failed to serialize heartbeat: %s", exc)
