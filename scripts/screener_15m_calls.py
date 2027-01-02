from dataclasses import dataclass
from datetime import datetime, timedelta
import os
from typing import Optional
from zoneinfo import ZoneInfo
import pandas as pd
import requests
import yfinance as yf

# --- Screener Config ---
WORK_INTERVAL = "15m"
PERIOD = "2d"  # Enough for prev H4, current H4, and weekend/gap cushion
BAR_DURATION = timedelta(minutes=15)
RETRY_WINDOW = timedelta(minutes=30)
NY_TZ = ZoneInfo("America/New_York")

EXTRA_CHAT_IDS: list[str] = [
    "1537117431",  # Vera (@Veradiva)
    "5709666702",  # James (@jamescrypt0x1)
]

INSTRUMENTS: dict[str, list[str]] = {
    "EURUSD": ["EURUSD=X"],
    "GBPUSD": ["GBPUSD=X"],
    "BTCUSD": ["BTC-USD"],
    "ETHUSD": ["ETH-USD"],
    "USOIL": ["CL=F", "WTI=F"],
    "SP500": ["ES=F", "^GSPC"],
    "US30": ["YM=F", "^DJI"],
    "DAX": ["^GDAXI"],
}

SHORT_NAMES: dict[str, str] = {
    "EURUSD": "EU",
    "GBPUSD": "GU",
    "BTCUSD": "XBT",
    "ETHUSD": "X-ETH",
    "USOIL": "WTI",
    "SP500": "ES",
    "US30": "YM",
    "DAX": "GERTEC",
}

PRICE_DECIMALS: dict[str, str] = {
    "EURUSD": ".5f",
    "GBPUSD": ".5f",
    "BTCUSD": ".2f",
    "ETHUSD": ".2f",
    "USOIL": ".2f",
    "SP500": ".2f",
    "US30": ".2f",
    "DAX": ".2f",
}


@dataclass
class Bar:
    ts_ny: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass
class H4Block:
    idx: int
    start_ny: datetime
    high: float
    low: float
    bars: list[Bar]


@dataclass
class LongSignal:
    instrument: str
    ticker: str
    prev_h4: H4Block
    origin_h4: H4Block
    break_h4: H4Block
    swing_bar: Bar
    break_bar: Bar


def h4_bucket_start_ny(ts_ny: datetime) -> datetime:
    """Maps any NY timestamp into 5pm, 9pm, 1am, 5am, 9am, or 1pm H4 buckets."""
    shifted = ts_ny - timedelta(hours=17)
    slot_hour = (shifted.hour // 4) * 4
    bucket = datetime(
        shifted.year, shifted.month, shifted.day, slot_hour, 0, tzinfo=NY_TZ
    )
    return bucket + timedelta(hours=17)


def fmt_short_dt(dt: datetime) -> str:
    day = dt.strftime("%a %b").lower()
    dom = dt.day
    hour = dt.strftime("%I").lstrip("0")
    minute = dt.strftime("%M")
    ampm = dt.strftime("%p").lower()
    t = f"{hour}:{minute}{ampm}" if minute != "00" else f"{hour}{ampm}"
    return f"{day} {dom}, {t}"


def df_to_bars(df: pd.DataFrame) -> list[Bar]:
    if df is None or df.empty:
        return []
    bars: list[Bar] = []
    for idx, row in df.iterrows():
        ts = idx.to_pydatetime()
        ts_ny = (
            ts.replace(tzinfo=ZoneInfo("UTC")) if ts.tzinfo is None else ts
        ).astimezone(NY_TZ)
        o, h, l, c = (
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
        )
        if any(v != v for v in (o, h, l, c)) or h <= l:
            continue
        bars.append(Bar(ts_ny=ts_ny, open=o, high=h, low=l, close=c))
    bars.sort(key=lambda b: b.ts_ny)
    return bars


def extract_ticker_df(batch_df: pd.DataFrame, ticker: str) -> Optional[pd.DataFrame]:
    if batch_df is None or batch_df.empty:
        return None
    if not isinstance(batch_df.columns, pd.MultiIndex):
        return batch_df.dropna(how="all")

    level0 = set(batch_df.columns.get_level_values(0))
    if ticker in level0:
        sub = batch_df[ticker].dropna(how="all")
        return sub if not sub.empty else None

    level1 = set(batch_df.columns.get_level_values(1))
    if ticker in level1:
        sub = batch_df.xs(ticker, level=1, axis=1).dropna(how="all")
        return sub if not sub.empty else None

    return None


def fetch_all_m15_ny() -> dict[str, tuple[str, list[Bar]]]:
    primary_tickers = [candidates[0] for candidates in INSTRUMENTS.values()]
    results: dict[str, tuple[str, list[Bar]]] = {}

    try:
        batch_df = yf.download(
            tickers=primary_tickers,
            period=PERIOD,
            interval=WORK_INTERVAL,
            group_by="ticker",
            threads=True,
            prepost=True,
            auto_adjust=False,
            progress=False,
        )
    except Exception:
        batch_df = pd.DataFrame()

    missing: list[str] = []
    for inst, candidates in INSTRUMENTS.items():
        primary = candidates[0]
        bars = df_to_bars(extract_ticker_df(batch_df, primary))
        if len(bars) >= 16:
            results[inst] = (primary, bars)
        elif len(candidates) > 1:
            missing.append(inst)

    for inst in missing:
        for fallback in INSTRUMENTS[inst][1:]:
            try:
                df = yf.download(
                    fallback,
                    period=PERIOD,
                    interval=WORK_INTERVAL,
                    prepost=True,
                    auto_adjust=False,
                    progress=False,
                )
            except Exception:
                continue
            if (
                df is not None
                and hasattr(df.columns, "nlevels")
                and df.columns.nlevels > 1
            ):
                df.columns = df.columns.get_level_values(0)
            bars = df_to_bars(df)
            if len(bars) >= 16:
                results[inst] = (fallback, bars)
                break

    return results


def build_h4_blocks(bars: list[Bar]) -> list[H4Block]:
    grouped: dict[datetime, list[Bar]] = {}
    for b in bars:
        grouped.setdefault(h4_bucket_start_ny(b.ts_ny), []).append(b)
    return [
        H4Block(
            idx=i,
            start_ny=k,
            high=max(x.high for x in grouped[k]),
            low=min(x.low for x in grouped[k]),
            bars=grouped[k],
        )
        for i, k in enumerate(sorted(grouped.keys()))
    ]


def scan_live_h4_longs(
    instrument: str, ticker: str, bars: list[Bar]
) -> list[LongSignal]:
    """Evaluates only the active prev/curr/next H4 window for live BUY alerts."""
    blocks = build_h4_blocks(bars)
    if len(blocks) < 2:
        return []

    ts_to_idx = {b.ts_ny: i for i, b in enumerate(bars)}
    signals: list[LongSignal] = []

    start_h_idx = max(1, len(blocks) - 2)
    for h_idx in range(start_h_idx, len(blocks)):
        prev_h4 = blocks[h_idx - 1]
        curr_h4 = blocks[h_idx]

        # First 3-bar M15 swing high inside curr_h4 (using full-stream neighbors) > prev_h4.high
        swing_bar: Optional[Bar] = None
        for b in curr_h4.bars:
            i = ts_to_idx.get(b.ts_ny)
            if i is None or i == 0 or i >= len(bars) - 1:
                continue
            prev_b, next_b = bars[i - 1], bars[i + 1]
            if b.high > prev_b.high and b.high > next_b.high and b.high > prev_h4.high:
                swing_bar = b
                break

        if swing_bar is None:
            continue

        # Check remaining bars of curr_h4 after swing_bar, then all bars of next_h4
        candidates: list[tuple[H4Block, Bar]] = [
            (curr_h4, b) for b in curr_h4.bars if b.ts_ny > swing_bar.ts_ny
        ]
        if h_idx + 1 < len(blocks):
            next_h4 = blocks[h_idx + 1]
            candidates.extend((next_h4, b) for b in next_h4.bars)

        for break_h4, break_bar in candidates:
            if break_bar.high > swing_bar.high:
                signals.append(
                    LongSignal(
                        instrument=instrument,
                        ticker=ticker,
                        prev_h4=prev_h4,
                        origin_h4=curr_h4,
                        break_h4=break_h4,
                        swing_bar=swing_bar,
                        break_bar=break_bar,
                    )
                )
                break

    return signals


def is_within_retry_window(sig: LongSignal, now_ny: datetime) -> bool:
    """Allow alerts from break bar close up to 30 minutes later (stateless retries)."""
    break_close_ny = sig.break_bar.ts_ny + BAR_DURATION
    age = now_ny - break_close_ny
    return timedelta(0) <= age < RETRY_WINDOW


def format_signal_text(sig: LongSignal) -> str:
    fmt = PRICE_DECIMALS.get(sig.instrument, ".5f")
    code = SHORT_NAMES.get(sig.instrument, sig.instrument)
    return "\n".join([
        f"{code} | BUY",
        f"  prev h4 bar : {fmt_short_dt(sig.prev_h4.start_ny)}  ({sig.prev_h4.high:{fmt}})",
        f"  first swing high above prev h4 at {fmt_short_dt(sig.swing_bar.ts_ny)} ({sig.swing_bar.high:{fmt}})",
        f"  first swing high broken at {fmt_short_dt(sig.break_bar.ts_ny)} ({sig.break_bar.high:{fmt}})",
    ])


def parse_chat_ids(raw: str) -> list[str]:
    seen: list[str] = []
    for part in raw.split(","):
        cid = part.strip()
        if cid and cid not in seen:
            seen.append(cid)
    return seen


def send_telegram_messages(
    token: str, chat_ids: list[str], header: str, blocks: list[str]
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks: list[str] = []
    current = header

    for block in blocks:
        candidate = f"{current}\n\n{block}"
        if len(candidate) > 3900:
            chunks.append(current)
            current = block
        else:
            current = candidate
    chunks.append(current)

    for chat_id in chat_ids:
        for chunk in chunks:
            try:
                resp = requests.post(
                    url,
                    json={"chat_id": chat_id, "text": chunk},
                    timeout=20,
                )
                resp.raise_for_status()
            except Exception as exc:
                print(f"  [warn] Telegram send failed for {chat_id}: {exc}")


def main() -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_ids = list(
        dict.fromkeys(
            parse_chat_ids(os.environ.get("TELEGRAM_CHAT_ID", "")) + EXTRA_CHAT_IDS
        )
    )
    if not chat_ids:
        raise ValueError("No Telegram chat IDs configured.")

    send_on_empty = os.environ.get("SEND_ON_EMPTY", "false").lower() == "true"

    now_ny = datetime.now(NY_TZ)
    curr_block = h4_bucket_start_ny(now_ny)

    header = (
        f"M15 BUY Screener | NY {now_ny.strftime('%Y-%m-%d %H:%M')} | "
        f"H4 {fmt_short_dt(curr_block)}"
    )
    print(header)

    fetched = fetch_all_m15_ny()
    active_signals: list[LongSignal] = []

    for inst in INSTRUMENTS:
        if inst not in fetched:
            print(f"  [skip] {inst}: no data")
            continue
        ticker, bars = fetched[inst]
        sigs = scan_live_h4_longs(inst, ticker, bars)
        for sig in sigs:
            if is_within_retry_window(sig, now_ny):
                active_signals.append(sig)

    if active_signals:
        blocks = [format_signal_text(sig) for sig in active_signals]
        send_telegram_messages(token, chat_ids, header, blocks)
        print(
            f"Sent {len(active_signals)} active BUY signal(s) to {len(chat_ids)} chat(s)."
        )
    elif send_on_empty:
        send_telegram_messages(
            token, chat_ids, header, ["No active BUY setups right now."]
        )
        print(f"Sent empty status to {len(chat_ids)} chat(s).")
    else:
        print("No active BUY setups in retry window; skipping Telegram.")


if __name__ == "__main__":
    main()
