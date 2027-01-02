import os
import sys
from datetime import datetime, timezone
import requests

BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
SYMBOL = "BTCUSDT"
INTERVAL = "5m"

EXTRA_CHAT_IDS: list[str] = [
    "1537117431",  # Vera (@Veradiva)
    "5709666702",  # James (@jamescrypt0x1)
]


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

    # candles[-1] is currently forming; candles[-2] is the most recently closed candle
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


def parse_chat_ids(raw: str) -> list[str]:
    ids: list[str] = []
    for part in raw.split(","):
        cid = part.strip()
        if cid and cid not in ids:
            ids.append(cid)
    return ids


def send_telegram_all(token: str, chat_ids: list[str], text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    failures = 0

    for chat_id in chat_ids:
        try:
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
        except Exception as exc:
            failures += 1
            print(f"[warn] Failed to send to {chat_id}: {exc}", file=sys.stderr)

    if failures == len(chat_ids):
        raise RuntimeError("Telegram delivery failed for all configured chat IDs")


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    raw_chat_ids = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token:
        print("Missing TELEGRAM_BOT_TOKEN", file=sys.stderr)
        sys.exit(1)

    chat_ids = list(dict.fromkeys(parse_chat_ids(raw_chat_ids) + EXTRA_CHAT_IDS))
    if not chat_ids:
        print("Missing TELEGRAM_CHAT_ID and no extra chat IDs configured", file=sys.stderr)
        sys.exit(1)

    candle = fetch_last_closed_candle()
    direction = "🟢" if candle["close"] >= candle["open"] else "🔴"

    message = (
        f"{direction} <b>BTC OHLC Closed ({INTERVAL})</b>\n"
        f"Window: {candle['open_str']} – {candle['close_str']}\n"
        f"O: <code>{candle['open']:,.2f}</code>\n"
        f"H: <code>{candle['high']:,.2f}</code>\n"
        f"L: <code>{candle['low']:,.2f}</code>\n"
        f"C: <code>{candle['close']:,.2f}</code>"
    )
    send_telegram_all(token, chat_ids, message)
    print(f"Sent {INTERVAL} candle to {len(chat_ids)} chat(s).")


if __name__ == "__main__":
    main()
