import base64, hashlib, hmac, io, json, os, re, secrets, sqlite3, urllib.parse, urllib.request
from contextlib import contextmanager
from datetime import datetime
import streamlit as st
import streamlit.components.v1 as components

try:
    import qrcode
    HAS_QR = True
except ImportError:
    HAS_QR = False

try:
    import psycopg2, psycopg2.extras
    HAS_PG = True
except ImportError:
    HAS_PG = False

st.set_page_config(page_title="SCRIPT MANDI - स्क्रिप्ट और ई-बुक बाज़ार", page_icon="🎬", layout="centered", initial_sidebar_state="collapsed")

DB_FILE = os.getenv("SCRIPT_MANDI_DB_PATH", "script_mandi_final.db")
UPLOAD_DIR = os.getenv("SCRIPT_MANDI_UPLOAD_DIR", "uploads")
PG_URL = os.getenv("DATABASE_URL", "").strip()
SUBJECTS = ["माइक्रो-ड्रामा", "रील्स व शॉर्ट्स", "यूट्यूब वीडियो", "कहानी / नॉवेल", "एजुकेशन / गाइड", "मोटिवेशन / बिजनेस", "सस्पेंस / थ्रिलर"]

now_str = lambda: datetime.now().strftime("%d-%m-%Y %I:%M %p")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

def hash_pwd(pwd: str) -> str:
    salt = os.urandom(16)
    return f"pbkdf2${salt.hex()}${hashlib.pbkdf2_hmac('sha256', str(pwd).encode(), salt, 150_000).hex()}"

def verify_pwd(pwd: str, stored: str) -> bool:
    if not stored: return False
    if stored.startswith("pbkdf2$"):
        try: _, s, e = stored.split("$"); return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), bytes.fromhex(s), 150_000), bytes.fromhex(e))
        except Exception: return False
    return hmac.compare_digest(hashlib.sha256(str(pwd).strip().encode()).hexdigest(), stored)

# --- Database Adapter ---
class DualCur:
    def __init__(self, cur, pg): self._c, self._pg, self.lastrowid, self.rowcount = cur, pg, None, 0
    def execute(self, sql: str, params=()):
        s = sql
        if self._pg:
            s = s.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY").replace(" BLOB", " BYTEA")
            out, sq = [], False
            for ch in s:
                if ch == "'": sq = not sq; out.append(ch)
                elif ch == "%" and params: out.append("%%")
                elif ch == "?" and not sq: out.append("%s")
                else: out.append(ch)
            s = "".join(out)
            if s.lstrip().upper().startswith("INSERT OR IGNORE INTO "):
                s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", s, flags=re.I) + " ON CONFLICT DO NOTHING"
        self._c.execute(s, params) if params else self._c.execute(s)
        self.rowcount = self._c.rowcount
        if not self._pg: self.lastrowid = self._c.lastrowid
        return self
    def fetchone(self): return self._c.fetchone()
    def fetchall(self): return self._c.fetchall()

class DualConn:
    def __init__(self, raw, pg): self._r, self._pg = raw, pg
    def execute(self, sql, params=()):
        cur = self._r.cursor(cursor_factory=psycopg2.extras.RealDictCursor) if self._pg else self._r.cursor()
        return DualCur(cur, self._pg).execute(sql, params)

@contextmanager
def db_session():
    if is_pg():
        raw = psycopg2.connect(PG_URL); dc = DualConn(raw, True)
    else:
        raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15); raw.row_factory = sqlite3.Row; dc = DualConn(raw, False)
    try: yield dc; raw.commit()
    except Exception: raw.rollback(); raise
    finally: raw.close()

def db_insert(c: DualConn, sql: str, params=()) -> int:
    if c._pg: return int(c.execute(sql.rstrip(";") + " RETURNING id", params).fetchone()["id"])
    return int(c.execute(sql, params).lastrowid)

def _add_cols(c: DualConn, tbl: str, cols: list[tuple[str, str]]):
    ex = {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()} if c._pg else {r["name"] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in cols:
        if n not in ex: c.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")

def get_set(k: str, d: str = "") -> str:
    with db_session() as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (k,)).fetchone()
        return r["value"] if r else d

def set_set(k: str, v: str):
    with db_session() as c:
        c.execute("INSERT INTO app_settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))

def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', password_hash TEXT NOT NULL, wallet_balance INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Script', subject TEXT DEFAULT 'माइक्रो-ड्रामा', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Script', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, commission_amount INTEGER NOT NULL, seller_earning INTEGER NOT NULL, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, req_type TEXT NOT NULL, amount INTEGER NOT NULL, upi_or_utr TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)")
        _add_cols(c, "scripts", [("item_type", "TEXT DEFAULT 'Script'"), ("subject", "TEXT DEFAULT 'माइक्रो-ड्रामा'"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_path", "TEXT DEFAULT ''")])
        _add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Script'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'upi'"), ("gateway_order_id", "TEXT DEFAULT ''")])
        if not c.execute("SELECT value FROM app_settings WHERE key='init_v2'").fetchone():
            for k, v in [("init_v2", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"), ("commission_rate", "15"), ("admin_pass_hash", ""), ("razorpay_key_id", ""), ("razorpay_key_secret", "")]:
                c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        # Demo item ताकि बाज़ार खाली न दिखे और अंदर का रेट/कंटेंट तुरंत चेक हो सके
        if not c.execute("SELECT id FROM scripts LIMIT 1").fetchone():
            c.execute("INSERT INTO scripts (seller_id,item_type,subject,title,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,created_at) VALUES (0,'Script','माइक्रो-ड्रामा','गरीब किसान का ईमान (डेमो स्क्रिप्ट)','Script Mandi Team','माइक्रो-ड्रामा',49,'सीन 1: गाँव की पगडंडी पर एक बुज़ुर्ग किसान थैला लेकर जा रहा है...','सीन 1: गाँव की पगडंडी पर एक बुज़ुर्ग किसान थैला लेकर जा रहा है।\nसीन 2: रास्ते में उसे हीरों से भरा बटुआ मिलता है, जिसे वह मालिक को लौटा देता है।','demo_hash_1','9876543210','scriptmandi@upi','approved',?)", (now_str(),))

# --- Payment, QR & Order Approval ---
def make_qr(upi: str, amt: int, note: str):
    uri = f"upi://pay?pa={upi}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def rzp_link(amt: int, desc: str, name: str, phone: str, ref_id: str, kid: str, ksec: str):
    if not (kid and ksec): return False, "Razorpay Keys सेट नहीं हैं।"
    pl = {"amount": int(amt) * 100, "currency": "INR", "description": desc[:150], "reference_id": ref_id[:40], "customer": {"name": name[:60], "contact": f"+91{clean_phone(phone)}"}}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request("https://razorpay.com", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r: return True, json.loads(r.read().decode())
    except Exception as e: return False, str(e)

def rzp_check(plink_id: str, kid: str, ksec: str):
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(f"https://razorpay.com{plink_id}", headers={"Authorization": f"Basic {auth}"})
        with urllib.request.urlopen(req, timeout=10) as r: return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}

def approve_order_db(oid: int, new_utr: str = "") -> str:
    code = f"SM-{secrets.token_hex(3).upper()}"
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or o["payment_status"] == "approved": return o["unlock_code"] if o else code
        if new_utr: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=?,utr_number=? WHERE id=?", (code, now_str(), new_utr, oid))
        else: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=? WHERE id=?", (code, now_str(), oid))
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (int(o["script_id"]),))
        if int(o["seller_id"]) > 0:
            c.execute("UPDATE sm_users SET wallet_balance=wallet_balance+? WHERE id=?", (int(o["seller_earning"]), int(o["seller_id"])))
            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:30]} (#{oid})", now_str()))
    return code

def save_file(folder: str, data: bytes, ext: str) -> str:
    os.makedirs(os.path.join(UPLOAD_DIR, folder), exist_ok=True)
    rel = os.path.join(folder, f"{secrets.token_hex(8)}.{ext}")
    with open(os.path.join(UPLOAD_DIR, rel), "wb") as f: f.write(data)
    return rel

def load_file(rel: str):
    if rel and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f: return f.read()
    return None

try:
    if "DATABASE_URL" in st.secrets and not PG_URL: PG_URL = str(st.secrets["DATABASE_URL"]).strip()
except Exception: pass
init_db()

# --- Black & Red Theme + Auto-Zoom & None Fix ---
st.markdown("""
<style>
#MainMenu, header, footer, [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"], [data-testid="stDecoration"] { display: none !important; }
html, body { touch-action: manipulation; overflow-x: hidden; }
input, select, textarea, button, [data-baseweb="select"] { font-size: 16px !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #090909 !important; color: #F5F5F5 !important; }
.block-container { max-width: 680px !important; padding: 0.6rem 0.8rem 3rem 0.8rem !important; }
.sm-banner {
    background: #000000; border: 2px solid #E50914; border-radius: 14px;
    padding: 0.9rem 1rem; margin-bottom: 0.7rem; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem;
}
.sm-title { font-size: 1.85rem; font-weight: 900; letter-spacing: 1px; margin: 0; color: #FFFFFF; }
.sm-title span { color: #E50914; }
.sm-wallet-box {
    background: linear-gradient(135deg, #1A0505, #0D0D0D); border: 1.5px solid #E50914;
    border-radius: 12px; padding: 0.85rem 1rem; margin-bottom: 0.8rem;
}
.sm-badge {
    display: inline-block; padding: 0.16rem 0.55rem; border-radius: 6px; font-size: 0.75rem;
    font-weight: 700; background: #E50914; color: #FFFFFF; margin-right: 0.35rem;
}
.sm-badge-dark { background: #222222; color: #F5F5F5; border: 1px solid #444; }
div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button {
    background-color: #E50914 !important; color: #FFFFFF !important; border: none !important;
    border-radius: 8px !important; font-weight: 700 !important; min-height: 42px !important;
}
div.stButton > button[kind="secondary"] {
    background-color: #161616 !important; color: #FFFFFF !important;
    border: 1px solid #E50914 !important; border-radius: 8px !important; font-weight: 600 !important; min-height: 42px !important;
}
</style>
""", unsafe_allow_html=True)

# Prevent mobile pinch/focus zoom via viewport
components.html("""
<script>
const meta = window.parent.document.querySelector('meta[name="viewport"]');
if (meta) { meta.setAttribute('content', 'width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no'); }
</script>
""", height=0)

for k, v in {"uid": None, "nav": "🏠 Home", "open_id": None, "unlocked": {}, "is_admin": False, "scroll_down": False}.items():
    if k not in st.session_state: st.session_state[k] = v

user = None
if st.session_state.uid:
    with db_session() as c: user = c.execute("SELECT * FROM sm_users WHERE id=?", (int(st.session_state.uid),)).fetchone()

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
COMM_RATE = int(get_set("commission_rate", "15") or 15)
RZP_ID = os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")
RZP_SEC = os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")

# --- Top Banner ---
bal_txt = f"💰 Wallet: ₹{user['wallet_balance']}" if user else "🔐 Login / Register"
st.markdown(f"""
<div class="sm-banner">
    <div>
        <div class="sm-title">🎬 SCRIPT <span>MANDI</span></div>
        <div style="font-size:0.82rem;color:#B3B3B3;">स्क्रिप्ट और ई-बुक का सबसे आसान व सुरक्षित बाज़ार</div>
    </div>
    <div style="background:#161616;border:1px solid #E50914;padding:0.4rem 0.8rem;border-radius:10px;font-weight:800;color:#FFFFFF;">
        {bal_txt}
    </div>
</div>
""", unsafe_allow_html=True)

# --- Navigation Buttons ---
nav_cols = st.columns(5)
nav_items = [("🏠 Home", "🏠 Home"), ("➕ Create", "➕ Create"), ("📚 Library", "📚 Library"), ("👛 Wallet", "👛 Wallet"), ("🛡️ Admin", "🛡️ Admin")]
for idx, (lbl, val) in enumerate(nav_items):
    with nav_cols[idx]:
        if st.button(lbl, key=f"nav_{idx}", type=("primary" if st.session_state.nav == val else "secondary"), use_container_width=True):
            st.session_state.nav = val
            st.session_state.scroll_down = True
            if val != "🏠 Home": st.session_state.open_id = None
            st.rerun()

st.markdown('<div id="content-anchor"></div>', unsafe_allow_html=True)
if st.session_state.scroll_down:
    st.session_state.scroll_down = False
    components.html("""<script>const el = window.parent.document.getElementById('content-anchor'); if(el){el.scrollIntoView({behavior:'smooth'});}</script>""", height=0)

pg = st.session_state.nav

# =========================================================
# 1. HOME
# =========================================================
if pg == "🏠 Home":
    if st.session_state.open_id:
        with db_session() as c: item = c.execute("SELECT * FROM scripts WHERE id=? AND status='approved'", (int(st.session_state.open_id),)).fetchone()
        if st.button("⬅️ वापस बाज़ार पर जाएं"): st.session_state.open_id = None; st.rerun()
        if not item:
            st.error("आइटम नहीं मिला।")
        else:
            sid = int(item["id"])
            is_un = sid in st.session_state.unlocked
            if not is_un and user:
                with db_session() as c:
                    if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone():
                        is_un = True
            st.markdown(f"<span class='sm-badge'>{item['item_type']}</span><span class='sm-badge sm-badge-dark'>{item['subject']}</span>", unsafe_allow_html=True)
            st.markdown(f"## {item['title']} — ₹{item['price']}")
            st.caption(f"✍️ लेखक: {item['author']} | 🔓 {item['unlocks_count']} बार खरीदा गया")
            cov = load_file(item["cover_path"])
            if cov: st.image(cov, width=320)
            st.info(f"**मुफ्त सैंपल (Preview):**\n\n{item['preview']}")

            if is_un:
                st.success("🎉 यह आइटम अनलॉक है!")
                st.text_area("पूरी स्क्रिप्ट / ई-बुक:", item["full_content"], height=260)
                st.download_button("⬇️ टेक्स्ट डाउनलोड (.txt)", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_{sid}.txt")
                pdf_b = load_file(item["pdf_path"])
                if pdf_b: st.download_button("📕 eBook PDF डाउनलोड करें", pdf_b, f"ScriptMandi_Book_{sid}.pdf", mime="application/pdf")
            else:
                pt1, pt2, pt3 = st.tabs(["👛 Pay from Wallet", "📱 UPI QR + UTR", "💳 Razorpay / 🔑 Code"])
                with pt1:
                    if not user:
                        st.warning("वॉलेट से तुरंत पेमेंट करने के लिए **👛 Wallet** टैब में लॉगिन करें।")
                    else:
                        st.write(f"आपका वॉलेट बैलेंस: **₹{user['wallet_balance']}** | कीमत: **₹{item['price']}**")
                        if st.button(f"⚡ ₹{item['price']} अभी पे करें व अनलॉक करें", type="primary", use_container_width=True):
                            if user["wallet_balance"] < item["price"]:
                                st.error("❌ वॉलेट में बैलेंस कम है! '👛 Wallet' में जाकर पैसे जोड़ें या UPI से पे करें।")
                            else:
                                comm = int(round(item["price"] * COMM_RATE / 100.0))
                                earn = int(item["price"] - comm)
                                with db_session() as c:
                                    c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (int(item["price"]), user["id"], int(item["price"])))
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -int(item["price"]), f"Bought #{sid}", now_str()))
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_amount,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", int(item["price"]), comm, earn, now_str()))
                                approve_order_db(oid)
                                st.session_state.unlocked[sid] = user["name"]
                                st.success("🎉 पेमेंट सफल! अब ऊपर पूर# END OF app.py
