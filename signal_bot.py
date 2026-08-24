import asyncio
from datetime import datetime
import pandas as pd
import requests
import ta

# ==========================================
# CONFIGURATION
# ==========================================
TELEGRAM_BOT_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"
TELEGRAM_CHAT_ID = "YOUR_TELEGRAM_CHAT_ID"

# 20 Real Market Pairs (Forex Majors, Minors & Crypto)
REAL_MARKET_ASSETS = [
    # Forex Majors
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "NZDUSD",
    # Forex Minors & Crosses
    "EURGBP",
    "EURJPY",
    "GBPJPY",
    "AUDJPY",
    "CADJPY",
    "CHFJPY",
    "NZDJPY",
    "EURAUD",
    "EURCAD",
    "GBPAUD",
    "GBPCAD",
    # Crypto
    "BTCUSD",
    "ETHUSD",
]

TIMEFRAME = 60  # 1-Minute Candles
PRE_ALERT_SECONDS = 15  # Pre-alert window before candle close
processed_signals = {}


def send_telegram_alert(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message})
        print(f"[+] Telegram Dispatch Sent")
    except Exception as e:
        print(f"[-] Telegram dispatch error: {e}")


def analyze_market(df, asset):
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


# Placeholder function for real market fetcher
async def fetch_candles(asset):
    # Simulated structure: replace with your local data feed provider
    return []


async def main():
    print(
        f"[*] Starting signal_bot.py on {len(REAL_MARKET_ASSETS)} Real Market Assets..."
    )

    while True:
        for asset in REAL_MARKET_ASSETS:
            try:
                candles = await fetch_candles(asset)
                if not candles or len(candles) < 30:
                    continue

                df = pd.DataFrame(candles)
                direction, price, rsi = analyze_market(df, asset)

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

        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())
