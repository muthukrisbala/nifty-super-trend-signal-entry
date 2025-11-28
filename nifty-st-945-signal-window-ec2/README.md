# NIFTY ST 7/3 + RSI Signal-Window (EC2 Runner)

Continuous (looping) EC2-friendly runner that mirrors `src/handler_signal_window.py` logic:
- Uses 5m candles, Supertrend(7,3) + RSI gates with earliest/latest signal window.
- Entry price = signal bar open (or next-bar open if `ENTRY_ON_SIGNAL_BAR=false`).
- Exits on PT/SL/ST reversal/EOD.
- Drops the in-progress 5m bar so only CLOSED bars drive signals (fix for mid-bar RSI spikes).

## Quick start
1) Copy `.env.example` to `.env` and fill secrets/table names.
2) `python -m venv .venv && source .venv/bin/activate`
3) `pip install -r requirements.txt`
4) Run continuous loop:
   ```bash
   python -m signal_window_ec2.runner loop --env .env --interval 5
   ```
   (`--interval` is seconds between cycles; default from `LOOP_INTERVAL_SECONDS`.)

## Key env vars (defaults)
- `EARLIEST_SIGNAL_TIME=10:15`, `LATEST_SIGNAL_TIME=14:15`, `EOD_TIME=15:15`
- `TF_MINUTES=5`, `ST_LEN=7`, `ST_MUL=3`
- `RSI_LEN=14`, `RSI_LONG_MIN=70`, `RSI_SHORT_MAX=30`
- `PT_ATR=6`, `SL_ATR=3`
- `BASE_QTY=75`, `LOT_MULTIPLIER=1`
- `UNDERLYING_NAME=NIFTY`, `NIFTY_INDEX_TOKEN=256265`, `NIFTY_SPOT_SYMBOL="NSE:NIFTY 50"`
- `DDB_TABLE=nifty_st_signal_state`, `TRADE_MODE=paper|live`
- `ENTRY_ON_SIGNAL_BAR=true` (set false to use next-bar entry)
- `LOOP_INTERVAL_SECONDS=5` (sleep between cycles)

## Notes
- Uses the same DynamoDB schema/fields as the Lambda handler for state.
- Heartbeats are logged to stdout; hook into CloudWatch/Fluent Bit as needed.
