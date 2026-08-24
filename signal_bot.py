import asyncio
from datetime import datetime
import threading
from flask import Flask
import pandas as pd
import requests
import ta

# ==========================================
# FLASK WEB SERVER (For Render Health Checks)
# ==========================================
app = Flask(__name__)


@app.route("/")
def home():
    return "Binance Real-Market Signal Engine is Running Live!"


def run_flask():
    app.run(host="0.0.0.0", port=10000)


# Start Flask web server in a background thread
threading.Thread(target=run_flask, daemon=True).start()

# ==========================================
# CONFIGURATION
# ==========================================
TELEGRAM_BOT_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"
TELEGRAM_CHAT_ID = "YOUR_TELEGRAM_CHAT_ID"

# Real Market Pairs on Binance (Crypto & Synthetic/Fiat Crosses)
REAL_MARKET_ASSETS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "DOGEUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "DOTUSDT",
    "LTCUSDT",
    "NEARUSDT",
    "MATICUSDT",
    "UNIUSDT",
    "BCHUSDT",
    "APTUSDT",
    "FILUSDT",
    "ARBUSDT",
    "OPUSDT",
    "INJUSDT",
]

TIMEFRAME = "1m"  # 1-Minute Candles for Binary Options
processed_signals = {}


def send_telegram_alert(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message})
        print(f"[+] Telegram Dispatch Sent")
    except Exception as e:
        print(f"[-] Telegram dispatch error: {e}")


async def fetch_binance_candles(symbol, interval="1m", limit=100):
    """Fetches real market candle data directly from Binance public API (No Auth/Cloudflare issues)"""
    url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    try:
        res = requests.get(url, timeout=5)
        if res.status_code == 200:
            data = res.json()
            # Format into pandas dataframe
            df = pd.DataFrame(
                data,
                columns=[
                    "time",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "close_time",
                    "q_vol",
                    "trades",
                    "b_base",
                    "b_quote",
                    "ignore",
                ],
            )
            df["close"] = df["close"].astype(float)
            return df
    except Exception as e:
        print(f"[-] Binance fetch error for {symbol}: {e}")
    return None


def analyze_market(df):
    # Calculate Bollinger Bands
    bb = ta.volatility.BollingerBands(close=df["close"], window=20, window_dev=2)
    df["bb_high"] = bb.bollinger_hband()
    df["bb_low"] = bb.bollinger_lband()

    # Calculate RSI
    df["rsi"] = ta.momentum.rsi(df["close"], window=14)

    # Calculate MACD
    macd = ta.trend.MACD(close=df["close"])
    df["macd"] = macd.macd()
    df["macd_signal"] = macd.macd_signal()

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    # Indicator Confluence Signals
    # BUY: Price <= BB Lower, RSI < 35, MACD Bullish Crossover
    buy_confluence = (
        latest["close"] <= latest["bb_low"]
        and latest["rsi"] < 35
        and (prev["macd"] < prev["macd_signal"])
        and (latest["macd"] > latest["macd_signal"])
    )

    # SELL: Price >= BB Upper, RSI > 65, MACD Bearish Crossover
    sell_confluence = (
        latest["close"] >= latest["bb_high"]
        and latest["rsi"] > 65
        and (prev["macd"] > prev["macd_signal"])
        and (latest["macd"] < latest["macd_signal"])
    )

    if buy_confluence:
        return "CALL / UP", latest["close"], latest["rsi"]
    elif sell_confluence:
        return "PUT / DOWN", latest["close"], latest["rsi"]

    return None, None, None


def format_signal_message(asset, direction, price, rsi, is_pre_alert=False):
    now_str = datetime.now().strftime("%H:%M:%S")
    status = "🚨 PRE-ALERT (15s Left)" if is_pre_alert else "⚡ FINAL SIGNAL ENTRY"

    return f"""
{status}

Asset: {asset}
Time: {now_str}
Direction: {direction}
Entry Price: {price}
RSI (14): {rsi:.2f}

Confluence: BB + RSI + MACD Crossover
Expiry: 1 Minute
    """


async def main():
    print(
        f"[*] Starting Real-Market Binance Engine on {len(REAL_MARKET_ASSETS)} Pairs..."
    )

    while True:
        for asset in REAL_MARKET_ASSETS:
            try:
                df = await fetch_binance_candles(asset, interval=TIMEFRAME)
                if df is None or len(df) < 30:
                    continue

                direction, price, rsi = analyze_market(df)

                if direction:
                    sig_id = f"{asset}_{df.iloc[-1]['time']}"

                    # Pre-Alert Trigger
                    if sig_id + "_pre" not in processed_signals:
                        msg = format_signal_message(
                            asset, direction, price, rsi, is_pre_alert=True
                        )
                        send_telegram_alert(msg)
                        processed_signals[sig_id + "_pre"] = True

                    # Final Signal Trigger
                    if sig_id + "_final" not in processed_signals:
                        msg = format_signal_message(
                            asset, direction, price, rsi, is_pre_alert=False
                        )
                        send_telegram_alert(msg)
                        processed_signals[sig_id + "_final"] = True

            except Exception as e:
                print(f"[-] Error analyzing {asset}: {e}")

        # Stagger requests to stay light on Binance API limits
        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())
