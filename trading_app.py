import streamlit as st
from fyers_apiv3 import fyersModel
import urllib.parse as urlparse
from datetime import datetime
import pytz
import time
import json
import os
import requests
import pandas as pd
from PIL import Image

try:
    from kiteconnect import KiteConnect
    KITE_AVAILABLE = True
except ImportError:
    KITE_AVAILABLE = False

LOGO_PATH = None
for ext in ["mft_logo.jpg", "mft_logo.jpeg", "mft_logo.png"]:
    if os.path.exists(ext):
        LOGO_PATH = ext
        break

page_icon_img = Image.open(LOGO_PATH) if LOGO_PATH else "📈"

st.set_page_config(
    page_title="Mind Free Trading",
    page_icon=page_icon_img,
    layout="centered"
)

# --- Password Lock ---
def check_password():
    app_pwd = st.secrets.get("APP_PASSWORD", "")
    if not app_pwd:
        return True
    if st.session_state.get("authenticated", False):
        return True

    col_l, col_t = st.columns([1, 4])
    with col_l:
        if LOGO_PATH:
            st.image(LOGO_PATH, width=80)
    with col_t:
        st.title("Mind Free Trading")

    st.subheader("🔒 ലോഗിൻ ചെയ്യുക")
    entered_pwd = st.text_input("ആപ്പ് പാസ്‌വേഡ് നൽകുക:", type="password")
    if st.button("🔓 Unlock App", type="primary"):
        if entered_pwd == app_pwd:
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("❌ പാസ്‌വേഡ് തെറ്റാണ്! വീണ്ടും ശ്രമിക്കുക.")
    return False

if not check_password():
    st.stop()
# ---------------------

col_logo, col_title = st.columns([1, 4])
with col_logo:
    if LOGO_PATH:
        st.image(LOGO_PATH, width=90)
with col_title:
    st.title("Mind Free Trading")

CONFIG_FILE = "mft_config.json"
JOURNAL_FILE = "trading_journal.csv"

def load_config():
    defaults = {
        "fyers_app_id": st.secrets.get("FYERS_APP_ID", ""),
        "fyers_secret_id": st.secrets.get("FYERS_SECRET_ID", ""),
        "kite_api_key": st.secrets.get("KITE_API_KEY", ""),
        "kite_api_secret": st.secrets.get("KITE_API_SECRET", ""),
        "tg_bot_token": st.secrets.get("TG_BOT_TOKEN", ""),
        "tg_chat_id": st.secrets.get("TG_CHAT_ID", ""),
        "capital": 100000,
        "max_loss_pct": 1.5,
        "target_pct": 3.0,
        "exit_time": "15:15"
    }
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            saved = json.load(f)
            for k, v in saved.items():
                if v != "":
                    defaults[k] = v
    return defaults

def save_config(data):
    with open(CONFIG_FILE, "w") as f:
        json.dump(data, f)

def send_telegram(message, cfg):
    token = cfg.get("tg_bot_token", "").strip()
    chat_id = cfg.get("tg_chat_id", "").strip()
    if not token or not chat_id:
        return False
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        resp = requests.post(url, json={"chat_id": chat_id, "text": message}, timeout=5)
        return resp.status_code == 200
    except Exception:
        return False

def log_journal(broker, mtm, reason, capital):
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    pct = (mtm / capital) * 100 if capital else 0
    new_row = pd.DataFrame([{
        "Date": now.strftime("%Y-%m-%d"),
        "Time (IST)": now.strftime("%H:%M:%S"),
        "Broker": broker,
        "Capital (₹)": capital,
        "MTM (₹)": round(mtm, 2),
        "Return (%)": round(pct, 2),
        "Exit Reason": reason
    }])
    if os.path.exists(JOURNAL_FILE):
        df = pd.read_csv(JOURNAL_FILE)
        df = pd.concat([df, new_row], ignore_index=True)
    else:
        df = new_row
    df.to_csv(JOURNAL_FILE, index=False)

def get_live_mtm(broker):
    if broker == "Fyers":
        fyers = st.session_state['broker_client']
        pos = fyers.positions()
        return pos.get("overall", {}).get("pl_total", 0.0)
    elif broker == "Zerodha":
        kite = st.session_state['broker_client']
        positions = kite.positions().get("net", [])
        return sum(p.get("pnl", 0.0) for p in positions)
    return 0.0

def exit_all_positions(broker):
    if broker == "Fyers":
        fyers = st.session_state['broker_client']
        fyers.exit_positions(data={})
    elif broker == "Zerodha":
        kite = st.session_state['broker_client']
        for order in kite.orders():
            if order.get("status") in ["OPEN", "TRIGGER PENDING"]:
                try:
                    kite.cancel_order(variety=order["variety"], order_id=order["order_id"])
                except Exception:
                    pass
        for p in kite.positions().get("net", []):
            qty = p.get("quantity", 0)
            if qty != 0:
                tx_type = kite.TRANSACTION_TYPE_SELL if qty > 0 else kite.TRANSACTION_TYPE_BUY
                kite.place_order(
                    variety=kite.VARIETY_REGULAR,
                    exchange=p["exchange"],
                    tradingsymbol=p["tradingsymbol"],
                    transaction_type=tx_type,
                    quantity=abs(qty),
                    product=p["product"],
                    order_type=kite.ORDER_TYPE_MARKET
                )

config = load_config()

# Sidebar: 1. Broker Login
st.sidebar.header("1. Broker Login")
broker = st.sidebar.selectbox("ബ്രോക്കർ തിരഞ്ഞെടുക്കുക", ["Fyers", "Zerodha"])

if broker == "Fyers":
    app_id = st.sidebar.text_input("Fyers App ID", value=config.get("fyers_app_id", ""))
    secret_id = st.sidebar.text_input("Fyers Secret ID", value=config.get("fyers_secret_id", ""), type="password")
    redirect_uri = "https://127.0.0.1"

    if app_id and secret_id:
        session = fyersModel.SessionModel(
            client_id=app_id,
            secret_key=secret_id,
            redirect_uri=redirect_uri,
            response_type="code",
            grant_type="authorization_code"
        )
        auth_url = session.generate_authcode()
        st.sidebar.markdown(f"👉 *[ഇവിടെ ക്ലിക്ക് ചെയ്ത് Fyers-ൽ ലോഗിൻ ചെയ്യുക]({auth_url})*")
        redirected_url = st.sidebar.text_input("Fyers ലോഗിൻ URL ഇവിടെ പേസ്റ്റ് ചെയ്യുക:")

        if st.sidebar.button("Connect to Fyers"):
            try:
                parsed = urlparse.urlparse(redirected_url)
                auth_code = urlparse.parse_qs(parsed.query)['auth_code'][0]
                session.set_token(auth_code)
                response = session.generate_token()
                if "access_token" in response:
                    client = fyersModel.FyersModel(
                        client_id=app_id,
                        token=response['access_token'],
                        is_async=False,
                        log_path=""
                    )
                    st.session_state['broker_client'] = client
                    st.session_state['connected_broker'] = "Fyers"
                    st.sidebar.success("✅ Fyers കണക്ട് ആയി!")
                else:
                    st.sidebar.error(f"ലോഗിൻ എറർ: {response}")
            except Exception:
                st.sidebar.error("URL ശരിയല്ല. മുഴുവൻ ലിങ്കും പേസ്റ്റ് ചെയ്യുക.")

elif broker == "Zerodha":
    if not KITE_AVAILABLE:
        st.sidebar.warning("⚠️ Zerodha സപ്പോർട്ട് ചേർക്കാൻ ⁠ requirements.txt ⁠-ൽ ⁠ kiteconnect ⁠ ചേർക്കുക.")
    else:
        api_key = st.sidebar.text_input("Zerodha API Key", value=config.get("kite_api_key", ""))
        api_secret = st.sidebar.text_input("Zerodha API Secret", value=config.get("kite_api_secret", ""), type="password")

        if api_key and api_secret:
            kite = KiteConnect(api_key=api_key)
            st.sidebar.markdown(f"👉 *[ഇവിടെ ക്ലിക്ക് ചെയ്ത് Zerodha-ൽ ലോഗിൻ ചെയ്യുക]({kite.login_url()})*")
            redirected_url = st.sidebar.text_input("Zerodha ലോഗിൻ URL ഇവിടെ പേസ്റ്റ് ചെയ്യുക:")

            if st.sidebar.button("Connect to Zerodha"):
                try:
                    parsed = urlparse.urlparse(redirected_url)
                    request_token = urlparse.parse_qs(parsed.query)['request_token'][0]
                    data = kite.generate_session(request_token, api_secret=api_secret)
                    kite.set_access_token(data["access_token"])
                    st.session_state['broker_client'] = kite
                    st.session_state['connected_broker'] = "Zerodha"
                    st.sidebar.success("✅ Zerodha കണക്ട് ആയി!")
                except Exception as e:
                    st.sidebar.error(f"Zerodha ലോഗിൻ എറർ: {e}")

# Sidebar: 2. Telegram Alert Setup
st.sidebar.markdown("---")
with st.sidebar.expander("🔔 Telegram Alert Setup"):
    tg_token = st.text_input("Bot Token", value=config.get("tg_bot_token", ""), type="password")
    tg_chat_id = st.text_input("Chat ID", value=config.get("tg_chat_id", ""))
    if st.button("📤 Test Alert"):
        config["tg_bot_token"] = tg_token.strip()
        config["tg_chat_id"] = tg_chat_id.strip()
        if send_telegram("✅ Mind Free Trading (Cloud): Telegram അലർട്ട് കൃത്യമായി പ്രവർത്തിക്കുന്നു!", config):
            st.success("മെസ്സേജ് അയച്ചു!")
        else:
            st.error("അയക്കാനായില്ല. Token/Chat ID ചെക്ക് ചെയ്യുക.")

st.sidebar.markdown("---")
if st.sidebar.button("🔒 Lock App"):
    st.session_state["authenticated"] = False
    st.rerun()

# Main Tabs
tab1, tab2 = st.tabs(["⚡ Live Auto-Exit", "📊 Trading Journal"])

with tab1:
    if 'broker_client' in st.session_state:
        active_broker = st.session_state['connected_broker']
        st.success(f"🟢 കണക്ട് ചെയ്തിരിക്കുന്ന ബ്രോക്കർ: *{active_broker}*")

        st.subheader("2. റിസ്ക് & എക്സിറ്റ് സെറ്റിംഗുകൾ")
        col1, col2 = st.columns(2)
        with col1:
            capital = st.number_input("ആകെ ക്യാപിറ്റൽ (₹)", value=int(config.get("capital", 100000)), step=10000)
            max_loss_pct = st.number_input("മാക്സിമം ലോസ് (%)", value=float(config.get("max_loss_pct", 1.5)), step=0.5)
        with col2:
            target_pct = st.number_input("ടാർഗറ്റ് പ്രോഫിറ്റ് (%)", value=float(config.get("target_pct", 3.0)), step=0.5)
            exit_time_str = st.text_input("ടൈം എക്സിറ്റ് (IST - 24hr)", value=config.get("exit_time", "15:15"))

        if st.button("💾 Save Settings"):
            config.update({"capital": capital, "max_loss_pct": max_loss_pct, "target_pct": target_pct, "exit_time": exit_time_str})
            save_config(config)
            st.success("സെറ്റിംഗുകൾ സേവ് ചെയ്തു!")

        max_loss_amt = -(capital * (max_loss_pct / 100))
        target_amt = capital * (target_pct / 100)

        st.info(f"🔴 *Max Loss:* ₹{max_loss_amt:,.2f} | 🟢 *Target:* ₹{target_amt:,.2f} | ⏰ *Time Exit:* {exit_time_str} IST")

        col_btn1, col_btn2 = st.columns(2)
        with col_btn1:
            if st.button("🚨 EXIT ALL POSITIONS NOW", type="primary"):
                mtm = get_live_mtm(active_broker)
                exit_all_positions(active_broker)
                log_journal(active_broker, mtm, "Manual Emergency Exit", capital)
                send_telegram(f"🚨 Mind Free Trading ({active_broker})\nManual Emergency Exit!\nMTM: ₹{mtm:,.2f}", config)
                st.warning(f"എല്ലാ പൊസിഷനുകളും ക്ലോസ് ചെയ്ത് ജേണലിൽ സേവ് ചെയ്തു (MTM: ₹{mtm:,.2f})")
        with col_btn2:
            if st.button("📝 ഇന്നത്തെ MTM ജേണലിൽ സേവ് ചെയ്യുക"):
                mtm = get_live_mtm(active_broker)
                log_journal(active_broker, mtm, "Manual Log", capital)
                st.success(f"ജേണലിൽ സേവ് ചെയ്തു (MTM: ₹{mtm:,.2f})")

        if st.checkbox("🟢 Auto-Watchdog ഓൺ ആക്കുക (ഓട്ടോമാറ്റിക് എക്സിറ്റ്)"):
            st.caption("☁️ Cloud Mode ആക്ടീവ് ആണ് — ബ്രൗസർ ടാബ് ക്ലോസ് ചെയ്യാതിരിക്കാൻ ശ്രദ്ധിക്കുക.")
            status_box = st.empty()
            ist = pytz.timezone('Asia/Kolkata')

            while True:
                now_ist = datetime.now(ist).strftime("%H:%M")
                mtm = get_live_mtm(active_broker)

                status_box.metric(label=f"Live MTM - {active_broker} (IST: {now_ist})", value=f"₹{mtm:,.2f}")

                if mtm <= max_loss_amt:
                    exit_all_positions(active_broker)
                    log_journal(active_broker, mtm, f"Max Loss ({max_loss_pct}%)", capital)
                    send_telegram(f"🛑 Mind Free Trading ({active_broker})\nMax Loss ({max_loss_pct}%) ഹിറ്റ് ആയി!\nMTM: ₹{mtm:,.2f}\nഎല്ലാ പൊസിഷനുകളും ക്ലോസ് ചെയ്തു.", config)
                    st.error(f"🛑 {max_loss_pct}% ലോസ് (₹{mtm:,.2f}) എത്തി! പൊസിഷനുകൾ ക്ലോസ് ചെയ്ത് ജേണലിൽ സേവ് ചെയ്തു.")
                    break
                elif mtm >= target_amt:
                    exit_all_positions(active_broker)
                    log_journal(active_broker, mtm, f"Target ({target_pct}%)", capital)
                    send_telegram(f"🎯 Mind Free Trading ({active_broker})\nTarget ({target_pct}%) ഹിറ്റ് ആയി!\nMTM: ₹{mtm:,.2f}\nഎല്ലാ പൊസിഷനുകളും ക്ലോസ് ചെയ്തു.", config)
                    st.success(f"🎯 ടാർഗറ്റ് (₹{mtm:,.2f}) എത്തി! പൊസിഷനുകൾ ക്ലോസ് ചെയ്ത് ജേണലിൽ സേവ് ചെയ്തു.")
                    break
                elif now_ist >= exit_time_str:
                    exit_all_positions(active_broker)
                    log_journal(active_broker, mtm, f"Time Exit ({exit_time_str} IST)", capital)
                    send_telegram(f"⏰ Mind Free Trading ({active_broker})\nTime Exit ({exit_time_str} IST) ആയി!\nMTM: ₹{mtm:,.2f}\nഎല്ലാ പൊസിഷനുകളും ക്ലോസ് ചെയ്തു.", config)
                    st.warning(f"⏰ എക്സിറ്റ് സമയം ({exit_time_str} IST) ആയി! പൊസിഷനുകൾ ക്ലോസ് ചെയ്ത് ജേണലിൽ സേവ് ചെയ്തു.")
                    break

                time.sleep(2)
    else:
        st.write("👈 തുടങ്ങാൻ ഇടതുവശത്തെ ബാറിൽ *Fyers* അല്ലെങ്കിൽ *Zerodha* തിരഞ്ഞെടുത്ത് ലോഗിൻ ചെയ്യുക.")

with tab2:
    st.subheader("📊 നിങ്ങളുടെ ട്രേഡിംഗ് ജേണൽ")
    if os.path.exists(JOURNAL_FILE):
        df = pd.read_csv(JOURNAL_FILE)
        total_pnl = df["MTM (₹)"].sum()
        st.metric("ആകെ ലാഭം / നഷ്ടം (Total P&L)", f"₹{total_pnl:,.2f}")
        st.dataframe(df.iloc[::-1], use_container_width=True)
    else:
        st.info("ഇതുവരെ ജേണലിൽ ട്രേഡുകളൊന്നും സേവ് ആയിട്ടില്ല. ആദ്യത്തെ എക്സിറ്റ് നടക്കുമ്പോൾ ഇവിടെ തനിയെ വരും.")
