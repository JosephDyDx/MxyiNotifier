import os
import sys
from datetime import datetime, timezone
import requests

BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
SYMBOL = "BTCUSDT"
INTERVAL = "5m"


def fetch_last_closed_candle() -> dict:
    resp = requests.get(
        BINANCE_KLINES_URL,
        params={"symbol": SYMBOL, "interval": INTERVAL, "limit": 2},
        timeout=15,
    )
    resp.raise_for_status()
    candles = resp.json()
    if len(candles) < 2:
        raise RuntimeError("Unexpected klines response from Binance")

    # candles[-1] is currently forming; candles[-2] is the most recently closed 5m candle
    c = candles[-2]
    open_dt = datetime.fromtimestamp(c[0] / 1000, tz=timezone.utc)
    close_dt = datetime.fromtimestamp(c[6] / 1000, tz=timezone.utc)

    return {
        "open_time": c[0],
        "open_str": open_dt.strftime("%Y-%m-%d %H:%M UTC"),
        "close_str": close_dt.strftime("%H:%M UTC"),
        "open": float(c[1]),
        "high": float(c[2]),
        "low": float(c[3]),
        "close": float(c[4]),
    }


def send_telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()
    
def send_telegram2(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": "1537117431",
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()

def send_telegram3(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": "5709666702",
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()

def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID", file=sys.stderr)
        sys.exit(1)

    candle = fetch_last_closed_candle()
    direction = "🟢" if candle["close"] >= candle["open"] else "🔴"

    message = (
        f"{direction} <b>BTC 5m OHLC Closed</b>\n"
        f"Window: {candle['open_str']} – {candle['close_str']}\n"
        f"O: <code>{candle['open']:,.2f}</code>\n"
        f"H: <code>{candle['high']:,.2f}</code>\n"
        f"L: <code>{candle['low']:,.2f}</code>\n"
        f"C: <code>{candle['close']:,.2f}</code>"
    )
    send_telegram(token, chat_id, message)


if __name__ == "__main__":
    main()
