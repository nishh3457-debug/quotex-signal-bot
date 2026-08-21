import csv
from datetime import datetime
import json
import os
from threading import Thread

from flask import Flask
import pandas as pd
import requests
import ta
import websocket

# ==========================================
# CONFIGURATION
# ==========================================
TELEGRAM_BOT_TOKEN = os.getenv(
    "TELEGRAM_BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE"
)
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "YOUR_TELEGRAM_CHAT_ID_HERE")

SYMBOLS = ["eurusd", "btcusdt", "ethusdt"]
TIMEFRAME = "1m"
CSV_FILE = "trading_log.csv"

candles = {s: [] for s in SYMBOLS}
trade_counter = 1
session_signals = 0
pre_alert_sent = {s: False for s in SYMBOLS}

app = Flask(__name__)


@app.route("/")
def home():
    return "Quotex Signal Engine Live 24/7!"


if not os.path.exists(CSV_FILE):
    with open(CSV_FILE, mode="w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "Trade_ID",
                "Timestamp",
                "Symbol",
                "Direction",
                "Entry_Price",
                "RSI",
                "MACD",
                "Outcome",
            ]
        )


def calculate_session_winrate():
    if not os.path.exists(CSV_FILE):
        return "0/0 (0%)"
    try:
        df = pd.read_csv(CSV_FILE)
        wins = len(df[df["Outcome"] == "WIN"])
        losses = len(df[df["Outcome"] == "LOSS"])
        total = wins + losses
        if total == 0:
            return "0 Wins, 0 Losses (0.0% Win Rate)"
        winrate = (wins / total) * 100
        return f"{wins}W - {losses}L ({winrate:.1f}% Win Rate)"
    except Exception:
        return "N/A"


def log_signal_to_csv(trade_id, timestamp, symbol, direction, price, rsi, macd):
    with open(CSV_FILE, mode="a", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                trade_id,
                timestamp,
                symbol,
                direction,
                price,
                round(rsi, 2),
                round(macd, 5),
                "PENDING",
            ]
        )


def send_telegram_prealert(pair, direction):
    signal_type = "CALL / UP" if direction == "UP" else "PUT / DOWN"
    message = f"⚡ PRE-ALERT ({pair.upper()}): Get ready for a {signal_type} entry in 15s!"
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": message}
    try:
        requests.post(url, json=payload)
    except Exception as e:
        print(f"[-] Pre-alert error: {e}")


def send_telegram_signal(trade_id, pair, direction, price, rsi, macd, reasoning):
    signal_type = "CALL / UP" if direction == "UP" else "PUT / DOWN"
    stats_summary = calculate_session_winrate()

    message = f"""
NEW SIGNAL DETECTED #{trade_id}

Asset: {pair.upper()}
Entry Price: {price}
Expiry: 1 Minute
Direction: {signal_type}

Indicators:
- RSI (14): {rsi:.2f}
- MACD Line: {macd:.5f}
- Strategy: {reasoning}

Session Count: Signal #{session_signals} Today
Current Log Stats: {stats_summary}

Open Quotex now and place trade!
"""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "WIN", "callback_data": f"win_{trade_id}"},
                {"text": "LOSS", "callback_data": f"loss_{trade_id}"},
            ]
        ]
    }
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "reply_markup": reply_markup,
    }

    try:
        response = requests.post(url, json=payload)
        res_data = response.json()
        if res_data.get("ok"):
            print(f"[+] Signal #{trade_id} [{pair.upper()}] sent successfully!")
        else:
            print(f"[-] Telegram API Error: {res_data.get('description')}")
    except Exception as e:
        print(f"[-] Dispatch error: {e}")


def process_signals(symbol, df, is_candle_closed):
    global trade_counter, pre_alert_sent, session_signals

    bb = ta.volatility.BollingerBands(close=df["close"], window=20, window_dev=2)
    df["bb_high"] = bb.bollinger_hband()
    df["bb_low"] = bb.bollinger_lband()
    df["rsi"] = ta.momentum.rsi(df["close"], window=14)
    macd_ind = ta.trend.MACD(close=df["close"])
    df["macd"] = macd_ind.macd()
    df["macd_signal"] = macd_ind.macd_signal()

    latest = df.iloc[-1]
    previous = df.iloc[-2]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    buy_confluence = (
        (latest["close"] <= latest["bb_low"] or latest["rsi"] < 35)
        and (
            previous["macd"] <= previous["macd_signal"]
            and latest["macd"] > latest["macd_signal"]
        )
        and latest["rsi"] < 50
    )

    sell_confluence = (
        (latest["close"] >= latest["bb_high"] or latest["rsi"] > 65)
        and (
            previous["macd"] >= previous["macd_signal"]
            and latest["macd"] < latest["macd_signal"]
        )
        and latest["rsi"] > 50
    )

    if not is_candle_closed and not pre_alert_sent[symbol]:
        if buy_confluence:
            send_telegram_prealert(symbol, "UP")
            pre_alert_sent[symbol] = True
        elif sell_confluence:
            send_telegram_prealert(symbol, "DOWN")
            pre_alert_sent[symbol] = True

    if is_candle_closed:
        if buy_confluence:
            session_signals += 1
            reason = "Bollinger Rebound + MACD Bullish Cross"
            log_signal_to_csv(
                trade_counter,
                now_str,
                symbol.upper(),
                "UP",
                latest["close"],
                latest["rsi"],
                latest["macd"],
            )
            send_telegram_signal(
                trade_counter,
                symbol,
                "UP",
                latest["close"],
                latest["rsi"],
                latest["macd"],
                reason,
            )
            trade_counter += 1

        elif sell_confluence:
            session_signals += 1
            reason = "Bollinger Rejection + MACD Bearish Cross"
            log_signal_to_csv(
                trade_counter,
                now_str,
                symbol.upper(),
                "DOWN",
                latest["close"],
                latest["rsi"],
                latest["macd"],
            )
            send_telegram_signal(
                trade_counter,
                symbol,
                "DOWN",
                latest["close"],
                latest["rsi"],
                latest["macd"],
                reason,
            )
            trade_counter += 1

        pre_alert_sent[symbol] = False


def on_message(ws, message):
    data = json.loads(message)
    if "k" in data:
        kline = data["k"]
        sym = kline["s"].lower()
        is_closed = kline["x"]

        candle = {
            "time": kline["t"],
            "open": float(kline["o"]),
            "high": float(kline["h"]),
            "low": float(kline["l"]),
            "close": float(kline["c"]),
            "volume": float(kline["v"]),
        }

        temp_candles = candles[sym].copy()
        temp_candles.append(candle)

        if len(temp_candles) >= 30:
            df = pd.DataFrame(temp_candles)
            process_signals(sym, df, is_candle_closed=is_closed)

        if is_closed:
            candles[sym].append(candle)
            if len(candles[sym]) > 100:
                candles[sym].pop(0)


def start_websocket():
    streams = "/".join([f"{s}@kline_{TIMEFRAME}" for s in SYMBOLS])
    stream_url = f"wss://stream.binance.com:9443/ws/{streams}"
    ws = websocket.WebSocketApp(stream_url, on_message=on_message)
    print(f"[*] Signal Engine Live for {SYMBOLS}...")
    ws.run_forever()


# Automatically start background engine when Gunicorn imports this module
Thread(target=start_websocket, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
