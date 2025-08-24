from flask import Flask, render_template_string, request, redirect, url_for
import yfinance as yf
import pandas as pd
import matplotlib.pyplot as plt
import io, base64, datetime, sqlite3

app = Flask(__name__)

DB_FILE = "signals.db"

ASSETS = {
    "EUR/USD": "EURUSD=X",
    "GBP/USD": "GBPUSD=X",
    "USD/JPY": "USDJPY=X",
    "GBP/JPY": "GBPJPY=X",
    "AUD/USD": "AUDUSD=X"
}

current_asset = "EUR/USD"
last_signal = None
win_count = 0
loss_count = 0

# --- БАЗА ДАННИ ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset TEXT,
            signal TEXT,
            timestamp TEXT
        )
    """)
    conn.commit()
    conn.close()

def save_signal(asset, signal):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("INSERT INTO signals (asset, signal, timestamp) VALUES (?, ?, ?)",
                (asset, signal, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()

def load_history(limit=10):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT timestamp, signal FROM signals WHERE asset=? ORDER BY id DESC LIMIT ?", (current_asset, limit))
    rows = cur.fetchall()
    conn.close()
    return rows

def load_daily_stats():
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT signal FROM signals WHERE asset=? AND timestamp LIKE ?", (current_asset, today+"%"))
    rows = cur.fetchall()
    conn.close()
    total = len(rows)
    buy_count = sum(1 for r in rows if r[0] == "BUY")
    sell_count = sum(1 for r in rows if r[0] == "SELL")
    acc = 0
    if total > 0:
        acc = (buy_count + sell_count) / total * 100  # placeholder, реално тук може да е win/loss
    return total, buy_count, sell_count, acc

# --- ИНДИКАТОРИ ---
def compute_indicators(data):
    data["EMA5"] = data["Close"].ewm(span=5, adjust=False).mean()
    data["EMA20"] = data["Close"].ewm(span=20, adjust=False).mean()
    data["EMA200"] = data["Close"].ewm(span=200, adjust=False).mean()
    delta = data["Close"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
    rs = gain / loss
    data["RSI"] = 100 - (100 / (1 + rs))
    ema12 = data["Close"].ewm(span=12, adjust=False).mean()
    ema26 = data["Close"].ewm(span=26, adjust=False).mean()
    data["MACD"] = ema12 - ema26
    data["Signal"] = data["MACD"].ewm(span=9, adjust=False).mean()
    high_low = data["High"] - data["Low"]
    high_close = (data["High"] - data["Close"].shift()).abs()
    low_close = (data["Low"] - data["Close"].shift()).abs()
    ranges = pd.concat([high_low, high_close, low_close], axis=1)
    tr = ranges.max(axis=1)
    data["ATR"] = tr.rolling(14).mean()
    return data

def get_signal(symbol):
    try:
        data = yf.download(symbol, interval="1m", period="1d")
        if len(data) < 200:
            return None, data
        data = compute_indicators(data)

        ema5 = data["EMA5"].iloc[-1]
        ema20 = data["EMA20"].iloc[-1]
        ema200 = data["EMA200"].iloc[-1]
        rsi = data["RSI"].iloc[-1]
        macd = data["MACD"].iloc[-1]
        signal_line = data["Signal"].iloc[-1]
        atr = data["ATR"].iloc[-1]
        price = data["Close"].iloc[-1]

        signal = None
        if price > ema200 and ema5 > ema20 and rsi > 55 and macd > signal_line and atr > 0:
            signal = "BUY"
        elif price < ema200 and ema5 < ema20 and rsi < 45 and macd < signal_line and atr > 0:
            signal = "SELL"

        return signal, data
    except Exception as e:
        print(f"[ERROR] {e}")
        return None, pd.DataFrame()

@app.route("/", methods=["GET", "POST"])
def index():
    global last_signal, win_count, loss_count, current_asset

    if request.method == "POST":
        selected = request.form.get("asset")
        if selected in ASSETS:
            current_asset = selected
        return redirect(url_for("index"))

    signal, data = get_signal(ASSETS[current_asset])

    if not data.empty and signal and signal != last_signal:
        if last_signal is not None:
            last_close = data["Close"].iloc[-2]
            new_close = data["Close"].iloc[-1]
            if last_signal == "BUY" and new_close > last_close:
                win_count += 1
            elif last_signal == "SELL" and new_close < last_close:
                win_count += 1
            else:
                loss_count += 1

        last_signal = signal
        save_signal(current_asset, signal)

    graph_url = ""
    if not data.empty:
        fig, ax = plt.subplots(figsize=(7,4))
        ax.plot(data.index, data["Close"], label="Цена", color="white")
        ax.plot(data.index, data["EMA5"], label="EMA 5", color="green")
        ax.plot(data.index, data["EMA20"], label="EMA 20", color="red")
        ax.plot(data.index, data["EMA200"], label="EMA 200", color="yellow")
        ax.legend()
        fig.patch.set_facecolor("black")
        ax.set_facecolor("black")
        ax.tick_params(colors="white")
        img = io.BytesIO()
        plt.savefig(img, format="png", bbox_inches="tight", facecolor="black")
        plt.close(fig)
        img.seek(0)
        graph_url = base64.b64encode(img.getvalue()).decode()

    total = win_count + loss_count
    accuracy = (win_count / total) * 100 if total > 0 else 0

    history = load_history(10)
    daily_total, daily_buy, daily_sell, daily_acc = load_daily_stats()

    html = """
    <html class="bg-gray-900 text-gray-200 font-sans">
    <head>
        <title>Trading Bot Pro</title>
        <script src="https://cdn.tailwindcss.com"></script>
    </head>
    <body class="p-6">
        <h1 class="text-3xl font-bold text-center mb-6">Trading Bot Pro (Advanced)</h1>
        
        <form method="POST" class="text-center mb-4">
            <label for="asset" class="mr-2">Избери актив:</label>
            <select name="asset" onchange="this.form.submit()" class="bg-gray-800 text-white p-2 rounded">
                {% for a in assets %}
                    <option value="{{a}}" {% if a == asset %}selected{% endif %}>{{a}}</option>
                {% endfor %}
            </select>
        </form>

        <div class="text-center my-6">
            <h2 class="text-xl mb-2">Актив: {{asset}}</h2>
            <div class="text-5xl font-bold {% if signal=='BUY' %}text-green-400{% elif signal=='SELL' %}text-red-400{% else %}text-gray-300{% endif %}">
                {{signal if signal else "---"}}
            </div>
        </div>

        {% if graph_url %}
            <div class="flex justify-center mb-6">
                <img src="data:image/png;base64,{{graph_url}}" class="rounded-lg shadow-lg">
            </div>
        {% endif %}

        <div class="grid grid-cols-2 md:grid-cols-3 gap-4 text-center mb-6">
            <div class="bg-gray-800 p-4 rounded">Win: {{win}}</div>
            <div class="bg-gray-800 p-4 rounded">Loss: {{loss}}</div>
            <div class="bg-gray-800 p-4 rounded">Accuracy: {{accuracy}}%</div>
        </div>

        <div class="bg-gray-800 p-4 rounded text-center mb-6">
            <h3 class="text-lg font-bold">Дневна статистика</h3>
            <p>Сигнали: {{daily_total}} | BUY: {{daily_buy}} | SELL: {{daily_sell}} | Accuracy: {{daily_acc}}%</p>
        </div>

        <h3 class="text-lg mb-2">История на сигналите:</h3>
        <table class="table-auto w-full bg-gray-800 rounded mb-6">
            <thead>
                <tr class="text-green-300">
                    <th class="px-4 py-2">Час</th>
                    <th class="px-4 py-2">Сигнал</th>
                </tr>
            </thead>
            <tbody>
                {% for ts, sig in history %}
                <tr class="text-center">
                    <td class="px-4 py-2">{{ts}}</td>
                    <td class="px-4 py-2 {% if sig=='BUY' %}text-green-400{% elif sig=='SELL' %}text-red-400{% endif %}">
                        {% if sig=='BUY' %}⬆ BUY{% elif sig=='SELL' %}⬇ SELL{% else %}---{% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>

        <div class="w-full bg-gray-700 rounded-full h-4 mb-4">
            <div id="progress" class="bg-blue-500 h-4 rounded-full" style="width:100%"></div>
        </div>
        <h3 id="timer" class="text-center">Обновяване след: 60 сек.</h3>

        <script>
            let t = 60;
            setInterval(() => {
                if(t >= 0){
                    document.getElementById("timer").innerText = "Обновяване след: " + t + " сек.";
                    document.getElementById("progress").style.width = (t/60*100) + "%";
                    t--;
                } else {
                    location.reload();
                }
            }, 1000);
        </script>
    </body>
    </html>
    """

    return render_template_string(html,
        assets=ASSETS.keys(),
        asset=current_asset,
        signal=signal,
        graph_url=graph_url,
        win=win_count,
        loss=loss_count,
        accuracy=f"{accuracy:.2f}",
        history=history,
        daily_total=daily_total,
        daily_buy=daily_buy,
        daily_sell=daily_sell,
        daily_acc=f"{daily_acc:.2f}"
    )

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000)
