import os, json, datetime as dt, pytz, logging
from typing import Optional, Dict
import pandas as pd
from kiteconnect import KiteConnect
import boto3

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

SECRETS_ARN = os.getenv("KITE_SECRETS_ARN")
secrets = boto3.client("secretsmanager")


class KiteBroker:
    def __init__(self):
        sec = json.loads(secrets.get_secret_value(SecretId=SECRETS_ARN)["SecretString"])
        self.api_key = sec["api_key"]
        self.access_token = sec["access_token"]  # refresh daily
        self.kite = KiteConnect(api_key=self.api_key)
        self.kite.set_access_token(self.access_token)
        self._instruments_cache = None

    # ---------- Market Data ----------
    def get_ohlc_5m(self, instrument_token: int, from_dt: dt.datetime, to_dt: dt.datetime) -> pd.DataFrame:
        fr = from_dt.astimezone(IST)
        to = to_dt.astimezone(IST)
        data = self.kite.historical_data(instrument_token, fr, to, interval="5minute", continuous=False, oi=False)
        df = pd.DataFrame(data)
        if df.empty:
            return df
        return df.rename(columns={"date": "date", "open": "open", "high": "high", "low": "low", "close": "close"})

    def get_spot_ltp(self, spot_symbol: str) -> float:
        out = self.kite.ltp([spot_symbol])
        return float(out[spot_symbol]["last_price"])

    def get_option_ltp(self, tradingsymbol: str) -> float:
        key = f"NFO:{tradingsymbol}"
        out = self.kite.ltp([key])
        return float(out[key]["last_price"])

    # ---------- Instruments / Options ----------
    def _load_instruments(self):
        if self._instruments_cache is None:
            self._instruments_cache = self.kite.instruments("NFO")
        return self._instruments_cache

    def find_option(self, underlying_name: str, expiry_date: dt.date, strike: int, opt_type: str) -> Optional[Dict]:
        inst = self._load_instruments()
        res = []
        for r in inst:
            if r.get("name") != underlying_name:
                continue
            if r.get("segment") != "NFO-OPT":
                continue
            if r.get("instrument_type") != opt_type.upper():
                continue
            exp = r.get("expiry")
            if isinstance(exp, str):
                try:
                    exp = dt.datetime.strptime(exp, "%Y-%m-%d").date()
                except Exception:
                    continue
            if exp != expiry_date:
                continue
            try:
                if int(float(r.get("strike", 0))) != int(strike):
                    continue
            except Exception:
                continue
            res.append(r)
        if not res:
            return None
        r = res[0]
        return {"tradingsymbol": r["tradingsymbol"], "instrument_token": r["instrument_token"], "lot_size": r.get("lot_size", 50)}

    # ---------- Orders ----------
    def buy_option_market(self, tradingsymbol: str, qty: int) -> str:
        order = self.kite.place_order(
            variety=self.kite.VARIETY_REGULAR,
            exchange="NFO",
            tradingsymbol=tradingsymbol,
            transaction_type=self.kite.TRANSACTION_TYPE_BUY,
            quantity=qty,
            product=self.kite.PRODUCT_MIS,
            order_type=self.kite.ORDER_TYPE_MARKET,
            validity=self.kite.VALIDITY_DAY,
        )
        return order["order_id"] if isinstance(order, dict) else order

    def sell_option_market(self, tradingsymbol: str, qty: int) -> str:
        order = self.kite.place_order(
            variety=self.kite.VARIETY_REGULAR,
            exchange="NFO",
            tradingsymbol=tradingsymbol,
            transaction_type=self.kite.TRANSACTION_TYPE_SELL,
            quantity=qty,
            product=self.kite.PRODUCT_MIS,
            order_type=self.kite.ORDER_TYPE_MARKET,
            validity=self.kite.VALIDITY_DAY,
        )
        return order["order_id"] if isinstance(order, dict) else order
