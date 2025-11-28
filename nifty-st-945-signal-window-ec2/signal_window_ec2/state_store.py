import boto3
from decimal import Decimal, getcontext
import math
import datetime
from typing import Any, Dict, Optional

try:
    import numpy as np

    _HAS_NUMPY = True
except Exception:
    _HAS_NUMPY = False

getcontext().prec = 38


def _is_number(x: Any) -> bool:
    if isinstance(x, (int, Decimal)):
        return True
    if isinstance(x, float):
        return True
    if _HAS_NUMPY and isinstance(x, (np.integer, np.floating)):
        return True
    return False


def _to_decimal(x: Any) -> Optional[Decimal]:
    if x is None:
        return None
    if isinstance(x, Decimal):
        return x
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return Decimal(x)
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return Decimal(str(x))
    if _HAS_NUMPY and isinstance(x, (np.integer,)):
        return Decimal(int(x))
    if _HAS_NUMPY and isinstance(x, (np.floating,)):
        xf = float(x)
        if not math.isfinite(xf):
            return None
        return Decimal(str(xf))
    return None


def _to_ddb(value: Any) -> Any:
    if value is None:
        return None

    if isinstance(value, (str, bytes, bytearray, bool, Decimal, int)):
        return value

    if _is_number(value):
        return _to_decimal(value)

    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()

    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            vv = _to_ddb(v)
            if vv is not None:
                out.append(vv)
        return out

    if isinstance(value, set):
        converted = []
        for v in value:
            vv = _to_ddb(v)
            if vv is not None:
                converted.append(vv)
        return set(converted)

    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            vv = _to_ddb(v)
            if vv is not None:
                out[k] = vv
        return out

    return str(value)


dynamodb = boto3.resource("dynamodb")


class TradeState:
    def __init__(self, table_name: str):
        self.tbl = dynamodb.Table(table_name)

    def get(self, day: str):
        r = self.tbl.get_item(Key={"day": day})
        return r.get("Item")

    def put(self, item: dict):
        marshalled = _to_ddb(item)
        self.tbl.put_item(Item=marshalled)

    def update_exit(self, day: str, update: dict):
        fields: Dict[str, Any] = {
            "status": update.get("status", "CLOSED"),
            "exit_reason": update.get("exit_reason"),
            "ts_exit": update.get("ts_exit"),
            "spot_close_bar": update.get("spot_close_bar"),
            "spot_close": update.get("spot_close"),
            "order_id_exit": update.get("order_id_exit"),
            "exit_option_price": update.get("exit_option_price"),
            "paper_pnl": update.get("paper_pnl", None),
        }

        clean_fields: Dict[str, Any] = {}
        for k, v in fields.items():
            if _is_number(v):
                dv = _to_decimal(v)
                if dv is not None:
                    clean_fields[k] = dv
            else:
                vv = _to_ddb(v)
                if vv is not None:
                    clean_fields[k] = vv

        if not clean_fields:
            return

        expr_parts = []
        expr_attr_names: Dict[str, str] = {}
        expr_attr_vals: Dict[str, Any] = {}

        i = 0
        for k, v in clean_fields.items():
            name_token = f"#n{i}"
            value_token = f":v{i}"
            expr_attr_names[name_token] = k
            expr_attr_vals[value_token] = v
            expr_parts.append(f"{name_token} = {value_token}")
            i += 1

        self.tbl.update_item(
            Key={"day": day},
            UpdateExpression="SET " + ", ".join(expr_parts),
            ExpressionAttributeNames=expr_attr_names,
            ExpressionAttributeValues=expr_attr_vals,
        )
