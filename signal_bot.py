import csv
from datetime import datetime
import json
import os
import pandas as pd
import requests
import ta
import websocket

# ==========================================
# CONFIGURATION
# ==========================================
TELEGRAM_BOT_TOKEN = "8778948537:AAFiwnIw4p0NfOiHQ06SqNi9ZjK_1cAC4Ek"
TELEGRAM_CHAT_ID = "1828530991"

SYMBOL = "EURUSD"
TIMEFRAME = "1m"
CSV_FILE = "trading_log.csv"

candles = []
trade_counter = 1
session_signals = 0
pre_alert_sent = False

# Ensure CSV File Exists with Headers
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
    """Reads CSV to calculate total wins, losses, and win rate percentage."""
    if not os.path.exists(CSV_FILE):
        return "0/0 (0%)"

    try:
        df = pd.read_csv(CSV_FILE)
        wins = len(df[df["Outcome"] == "WIN"])
        losses = len(df[df["Outcome"] == "LOSS"])
        total_decided = wins + losses

        if total_decided == 0:
            return "0 Wins, 0 Losses (0.0% Win Rate)"

        winrate = (wins / total_decided) * 100
        return f"{wins}W - {losses}L ({winrate:.1f}% Win Rate)"
    except Exception:
        return "N/A"


def log_signal_to_csv(trade_id, timestamp, symbol, direction, price, rsi, macd):
    """Logs initial trade data to CSV."""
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
    """Sends a fast heads-up alert before candle close."""
    signal_type = "CALL / UP" if direction == "UP" else "PUT / DOWN"
    message = f"⚡ PRE-ALERT: Get ready for a {signal_type} entry on {pair} in 15 seconds!"

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": message}
    try:
        requests.post(url, json=payload)
    except Exception as e:
        print(f"[-] Pre-alert error: {e}")


def send_telegram_signal(trade_id, pair, direction, price, rsi, macd, reasoning):
    """Sends signal with interactive buttons and current live stats."""
    signal_type = "CALL / UP" if direction == "UP" else "PUT / DOWN"
    stats_summary = calculate_session_winrate()

    message = f"""
NEW SIGNAL DETECTED #{trade_id}

Asset: {pair}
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
            print(f"[+] Signal #{trade_id} sent! (Session Total: {session_signals})")
        else:
            print(f"[-] Telegram API Error: {res_data.get('description')}")
    except Exception as e:
        print(f"[-] Dispatch error: {e}")


def process_signals(df, is_candle_closed):
    """Calculates confluence strategy, handles pre-alerts, and logs session count."""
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

    # 1. Check for Pre-Alert during live candle
    if not is_candle_closed and not pre_alert_sent:
        if buy_confluence:
            send_telegram_prealert(SYMBOL, "UP")
            pre_alert_sent = True
        elif sell_confluence:
            send_telegram_prealert(SYMBOL, "DOWN")
            pre_alert_sent = True

    # 2. Main Signal Dispatch on Candle Close
    if is_candle_closed:
        if buy_confluence:
            session_signals += 1
            reason = "Bollinger Rebound + MACD Bullish Cross"
            log_signal_to_csv(
                trade_counter,
                now_str,
                SYMBOL,
                "UP",
                latest["close"],
                latest["rsi"],
                latest["macd"],
            )
            send_telegram_signal(
                trade_counter,
                SYMBOL,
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
                SYMBOL,
                "DOWN",
                latest["close"],
                latest["rsi"],
                latest["macd"],
            )
            send_telegram_signal(
                trade_counter,
                SYMBOL,
                "DOWN",
                latest["close"],
                latest["rsi"],
                latest["macd"],
                reason,
            )
            trade_counter += 1

        # Reset pre-alert status for next candle
        pre_alert_sent = False


def on_message(ws, message):
    global candles
    data = json.loads(message)

    if "k" in data:
        kline = data["k"]
        is_closed = kline["x"]

        candle = {
            "time": kline["t"],
            "open": float(kline["o"]),
            "high": float(kline["h"]),
            "low": float(kline["l"]),
            "close": float(kline["c"]),
            "volume": float(kline["v"]),
        }

        temp_candles = candles.copy()
        temp_candles.append(candle)

        if len(temp_candles) >= 30:
            df = pd.DataFrame(temp_candles)
            process_signals(df, is_candle_closed=is_closed)

        if is_closed:
            candles.append(candle)
            print(f"[{SYMBOL}] Candle Closed: {candle['close']}")
            if len(candles) > 100:
                candles.pop(0)


def run_bot():
    stream_url = f"wss://stream.binance.com:9443/ws/{SYMBOL.lower()}usdt@kline_{TIMEFRAME}"
    ws = websocket.WebSocketApp(stream_url, on_message=on_message)
    print(f"[*] Signal Engine Live for {SYMBOL}. Logs saving to {CSV_FILE}...")
    ws.run_forever()


if __name__ == "__main__":
    run_bot()