import base64, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, time, urllib.parse, urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import streamlit as st

try:
    import qrcode
    HAS_QR = True
except ImportError:
    HAS_QR = False

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import psycopg2, psycopg2.extras
    HAS_PG = True
except ImportError:
    HAS_PG = False

try:
    from streamlit_cookies_controller import CookieController
    HAS_COOKIE = True
except ImportError:
    HAS_COOKIE = False

try:
    import docx
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False

st.set_page_config(page_title="SCRIPT MANDI - स्क्रिप्ट और ई-बुक बाज़ार", page_icon="🎬", layout="centered", initial_sidebar_state="collapsed")

DB_FILE = os.getenv("SCRIPT_MANDI_DB_PATH", "script_mandi_final.db")
UPLOAD_DIR = os.getenv("SCRIPT_MANDI_UPLOAD_DIR", "uploads")
PG_URL = os.getenv("DATABASE_URL", "").strip()
try:
    if "DATABASE_URL" in st.secrets and not PG_URL:
        PG_URL = str(st.secrets["DATABASE_URL"]).strip()
except Exception:
    pass

MAX_USERS_LIMIT, MAX_DOCX_BYTES, MAX_CONTENT_CHARS, MAX_COVER_BYTES = 10000, 1024 * 1024, 50000, 35 * 1024
MAX_DAILY_POSTS, COMM_RATE, MIN_WITHDRAW_AMT = 6, 20, 200
IST_TZ = timezone(timedelta(hours=5, minutes=30))

SUBJECTS = ["माइक्रो-ड्रामा", "रील्स व शॉर्ट्स", "यूट्यूब वीडियो", "कहानी / नॉवेल", "एजुकेशन / गाइड", "मोटिवेशन / बिजनेस", "सस्पेंस / थ्रिलर"]
SCRIPT_SUBCATS = ["वीडियो स्क्रिप्ट (Video Script)", "ऑडियो स्क्रिप्ट (Audio Script)", "माइक्रोड्रामा स्क्रिप्ट (Micro-Drama)", "यूट्यूब/रील्स स्क्रिप्ट"]
REJECT_REASONS = ["कॉपीराइट कंटेंट", "अधूरी जानकारी", "कवर फोटो सही नहीं है", "अन्य"]
COVER_THEMES = {
    "माइक्रो-ड्रामा": ("#3a0808", "#8e1111", "#E50914"),
    "रील्स व शॉर्ट्स": ("#2b0a3d", "#6c1d7a", "#FF2E93"),
    "यूट्यूब वीडियो": ("#3b0a0a", "#9e1c0e", "#FF4500"),
    "कहानी / नॉवेल": ("#0a1d3d", "#16427d", "#38BDF8"),
    "एजुकेशन / गाइड": ("#062e24", "#0d634d", "#10B981"),
    "मोटिवेशन / बिजनेस": ("#2e1f05", "#7a520b", "#F59E0B"),
    "सस्पेंस / थ्रिलर": ("#111827", "#374151", "#EF4444"),
}

now_str = lambda: datetime.now(IST_TZ).strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: datetime.now(IST_TZ).strftime("%d-%m-%Y")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

def hash_pwd(pwd: str) -> str:
    salt = os.urandom(16)
    return f"pbkdf2${salt.hex()}${hashlib.pbkdf2_hmac('sha256', str(pwd).encode(), salt, 150_000).hex()}"

def verify_pwd(pwd: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, s, e = stored.split("$")
            return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), bytes.fromhex(s), 150_000), bytes.fromhex(e))
        except Exception:
            return False
    return hmac.compare_digest(hashlib.sha256(str(pwd).strip().encode()).hexdigest(), stored)

# --- Database Adapter ---
class DualCur:
    def __init__(self, cur, pg):
        self._c, self._pg, self.lastrowid, self.rowcount = cur, pg, None, 0

    def execute(self, sql: str, params=()):
        s = sql
        if self._pg:
            s = s.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY").replace(" BLOB", " BYTEA")
            out, sq = [], False
            for ch in s:
                if ch == "'":
                    sq = not sq
                    out.append(ch)
                elif ch == "%" and params:
                    out.append("%%")
                elif ch == "?" and not sq:
                    out.append("%s")
                else:
                    out.append(ch)
            s = "".join(out)
            if s.lstrip().upper().startswith("INSERT OR IGNORE INTO "):
                s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", s, flags=re.I) + " ON CONFLICT DO NOTHING"
        if params:
            self._c.execute(s, params)
        else:
            self._c.execute(s)
        self.rowcount = self._c.rowcount
        if not self._pg:
            self.lastrowid = self._c.lastrowid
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
        raw = psycopg2.connect(PG_URL, connect_timeout=10); dc = DualConn(raw, True)
    else:
        raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15); raw.row_factory = sqlite3.Row; dc = DualConn(raw, False)
    try:
        yield dc; raw.commit()
    except Exception:
        raw.rollback(); raise
    finally:
        raw.close()

def db_insert(c: DualConn, sql: str, params=()) -> int:
    if c._pg:
        return int(c.execute(sql.rstrip(";") + " RETURNING id", params).fetchone()["id"])
    return int(c.execute(sql, params).lastrowid)

def _add_cols(c: DualConn, tbl: str, cols: list[tuple[str, str]]):
    ex = {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()} if c._pg else {r["name"] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in cols:
        if n not in ex:
            c.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")

@st.cache_data(ttl=60, show_spinner=False)
def get_all_settings() -> dict:
    with db_session() as c:
        return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings").fetchall()}

def get_set(k: str, d: str = "") -> str:
    return get_all_settings().get(k, d)

def set_set(k: str, v: str):
    with db_session() as c:
        c.execute("INSERT INTO app_settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    get_all_settings.clear()

@st.cache_resource(show_spinner=False)
def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', withdrawal_password TEXT DEFAULT '', password_hash TEXT NOT NULL, wallet_balance INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Script', sub_category TEXT DEFAULT '', subject TEXT DEFAULT 'माइक्रो-ड्रामा', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Script', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, seller_earning INTEGER NOT NULL, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, req_type TEXT NOT NULL, amount INTEGER NOT NULL, upi_or_utr TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Up to 24 hours)', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)")
        _add_cols(c, "sm_users", [("withdrawal_password", "TEXT DEFAULT ''")])
        _add_cols(c, "scripts", [("item_type", "TEXT DEFAULT 'Script'"), ("sub_category", "TEXT DEFAULT ''"), ("subject", "TEXT DEFAULT 'माइक्रो-ड्रामा'"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_path", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''")])
        _add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Script'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'upi'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0")])
        c.execute("UPDATE orders SET commission_rate=20 WHERE commission_rate IS NULL")
        c.execute("UPDATE orders SET admin_cut=commission_amount WHERE (admin_cut IS NULL OR admin_cut=0) AND commission_amount>0")
        if not c.execute("SELECT value FROM app_settings WHERE key='init_v2'").fetchone():
            for k, v in [("init_v2", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"), ("commission_rate", "20"), ("admin_pass_hash", ""), ("razorpay_key_id", ""), ("razorpay_key_secret", "")]:
                c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        if not c.execute("SELECT value FROM app_settings WHERE key='init_v3_comm20'").fetchone():
            c.execute("INSERT INTO app_settings (key,value) VALUES ('commission_rate','20') ON CONFLICT(key) DO UPDATE SET value='20'")
            c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES ('init_v3_comm20','1')")
    return True

# --- Free Built-in Copyright, Plagiarism & Quality Detector ---
def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    if len(words) < n:
        return set(words)
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_and_quality(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, list[str], str]:
    """Returns (block_upload, warnings_list, summary_badge_text)."""
    all_txt = f"{title}\n{preview}\n{full_text}".lower()
    words = re.findall(r"\w+", full_text.lower())
    uniq_words = set(words)
    warnings = []

    if len(words) < 12 or len(uniq_words) < 8:
        return True, ["❌ जानकारी बहुत कम या स्पैम लग रही है (कम से कम 12 सही शब्द लिखें)।"], "Spam / Low Info"
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18:
        return True, ["❌ टेक्स्ट में एक ही शब्द बार-बार दोहराया गया है (Spam Detected)।"], "Repetitive Spam"

    piracy_pats = [
        (r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह (© / ISBN / All Rights Reserved) मिला"),
        (r"pocket\s*fm|kukufm|kuku\s*fm|pratlipi|wattpad|scribd|pdfdrive|oceanofpdf", "दूसरे प्लेटफॉर्म (PocketFM/KukuFM/Pratilipi आदि) का नाम मिला"),
        (r"https?://|www\.|t\.me/|telegram\.me", "बाहरी वेबसाइट या Telegram लिंक मिला"),
    ]
    for pat, msg in piracy_pats:
        if re.search(pat, all_txt, flags=re.I):
            warnings.append(msg)

    max_sim, match_id = 0, None
    if existing_rows:
        s_new = _shingles(full_text, 4)
        if s_new:
            for er in existing_rows:
                s_old = _shingles(er["full_content"], 4)
                if not s_old:
                    continue
                inter = len(s_new & s_old)
                sim = int(round(100 * inter / max(1, min(len(s_new), len(s_old)))))
                if sim > max_sim:
                    max_sim, match_id = sim, int(er["id"])

    if max_sim >= 70:
        return True, [f"🚫 कॉपीराइट ब्लॉक: यह कंटेंट पहले से मौजूद पोस्ट #{match_id} से {max_sim}% मिलता-जुलता है!"], f"Blocked ({max_sim}% match)"
    if max_sim >= 35:
        warnings.append(f"पोस्ट #{match_id} से {max_sim}% समानता (Similarity) मिली")

    if warnings:
        return False, warnings, "⚠️ " + " | ".join(warnings)
    return False, [], "✅ Safe / Original (0% कॉपीराइट मैच)"

# --- Auth & Google Login Helpers ---
def _sign_secret() -> str:
    sec = get_set("cookie_secret", "")
    if not sec:
        sec = secrets.token_hex(32)
        set_set("cookie_secret", sec)
    return sec

def make_auth_token(sub: str, days: int = 7) -> str:
    exp = int(time.time()) + days * 86400
    msg = f"{sub}:{exp}"
    return f"{msg}:{hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()}"

def verify_auth_token(token: str, expected_prefix: str = "") -> str:
    try:
        sub, exp_s, sig = str(token).split(":", 2)
        if int(exp_s) < int(time.time()) or (expected_prefix and not sub.startswith(expected_prefix)):
            return ""
        exp_sig = hmac.new(_sign_secret().encode(), f"{sub}:{exp_s}".encode(), hashlib.sha256).hexdigest()
        return sub if hmac.compare_digest(sig, exp_sig) else ""
    except Exception:
        return ""

def trigger_google_login():
    try:
        st.login()
    except Exception as e:
        st.error(f"⚠️ Google Login त्रुटि: {e}")

def get_or_create_google_user():
    u_obj = getattr(st, "user", None)
    if not (u_obj and getattr(u_obj, "is_logged_in", False)):
        return None, ""
    g_email = str(getattr(u_obj, "email", "") or "").strip().lower()
    if not g_email:
        return None, "Google से ईमेल प्राप्त नहीं हुआ।"
    g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
    with db_session() as c:
        row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
        if row:
            return row, ""
        cnt_now = int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"])
        if cnt_now >= MAX_USERS_LIMIT:
            return None, "नए रजिस्ट्रेशन अस्थायी रूप से बंद हैं (10,000 यूज़र सीमा पूरी हो चुकी है)।"
        ph_key = f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}"
        nid = db_insert(c, "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,created_at) VALUES (?,?,?,'','',?,0,?)", (g_name, ph_key, g_email, hash_pwd(secrets.token_hex(16)), now_str()))
        return c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone(), ""

# --- Payment, QR & Order Approval ---
def make_qr(upi: str, amt: int, note: str):
    uri = f"upi://pay?pa={upi}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def rzp_link(amt: int, desc: str, name: str, phone: str, ref_id: str, kid: str, ksec: str):
    if not (kid and ksec):
        return False, "Razorpay Keys सेट नहीं हैं।"
    pl = {"amount": int(amt) * 100, "currency": "INR", "description": desc[:150], "reference_id": ref_id[:40], "customer": {"name": name[:60], "contact": f"+91{clean_phone(phone) or '9999999999'}"}}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request("https://api.razorpay.com/v1/payment_links", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e:
        return False, str(e)

def rzp_check(plink_id: str, kid: str, ksec: str):
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(f"https://api.razorpay.com/v1/payment_links/{plink_id}", headers={"Authorization": f"Basic {auth}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e:
        return False, {"error": str(e)}

def approve_order_db(oid: int, new_utr: str = "") -> str:
    code = f"SM-{secrets.token_hex(3).upper()}"
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or o["payment_status"] == "approved":
            return o["unlock_code"] if o else code
        if new_utr:
            c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=?,utr_number=? WHERE id=?", (code, now_str(), new_utr, oid))
        else:
            c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=? WHERE id=?", (code, now_str(), oid))
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (int(o["script_id"]),))
        c.execute("UPDATE sm_users SET wallet_balance=wallet_balance+? WHERE id=?", (int(o["seller_earning"]), int(o["seller_id"])))
        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:30]} (#{oid})", now_str()))
    return code

def load_file(rel: str):
    if rel and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f:
            return f.read()
    return None

def delete_local_cover(rel: str):
    if rel and not rel.startswith(("data:image/", "http://", "https://")):
        p = os.path.join(UPLOAD_DIR, rel)
        if os.path.isfile(p):
            try:
                os.remove(p)
            except Exception:
                pass

def delete_user_script(sid: int, uid: int, u_wh: str, cov_path: str = "", is_admin_override: bool = False):
    with db_session() as c:
        if is_admin_override:
            c.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
        else:
            c.execute("DELETE FROM scripts WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(sid), int(uid), str(u_wh)))
    delete_local_cover(str(cov_path or ""))

def is_item_owner(item, u) -> bool:
    if not u:
        return False
    return int(item["seller_id"]) == int(u["id"]) or (str(item["seller_whatsapp"]) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_"))

def render_three_dot_menu(item, u, key_prefix: str, state_key: str):
    sid = int(item["id"])
    st.markdown('<div style="background:#151515;border:1px solid #E50914;border-radius:10px;padding:0.65rem 0.75rem;margin-bottom:0.55rem;">', unsafe_allow_html=True)
    st.caption(f"⚙️ पोस्ट मैनेज करें: #{sid} — {item['title'][:45]}")
    ec1, ec2 = st.columns([1.4, 1])
    new_pr = ec1.number_input("नई कीमत (₹)", 10, 50000, int(item["price"] or 99), 10, key=f"{key_prefix}_epr_{sid}")
    if ec2.button("💾 कीमत बदलें", key=f"{key_prefix}_esav_{sid}", type="secondary", use_container_width=True):
        with db_session() as c:
            c.execute("UPDATE scripts SET price=? WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(new_pr), sid, int(u["id"]), u["whatsapp"]))
        st.session_state[state_key] = None; st.toast("✅ कीमत अपडेट हो गई!", icon="✅"); st.rerun()
    unlocks = int(item["unlocks_count"] or 0)
    if unlocks > 0:
        st.warning(f"⚠️ इस पुस्तक की {unlocks} बिक्री हो चुकी है। डिलीट करने से यह बाज़ार से हट जाएगी।")
    dc1, dc2 = st.columns(2)
    if dc1.button("🗑️ हाँ, डिलीट करें", key=f"{key_prefix}_del_{sid}", type="primary", use_container_width=True):
        delete_user_script(sid, int(u["id"]), u["whatsapp"], str(item.get("cover_path") or ""))
        st.session_state[state_key] = None; st.toast("🗑️ पोस्ट डिलीट हो गई!", icon="🗑️"); st.rerun()
    if dc2.button("✖️ बंद करें", key=f"{key_prefix}_cls_{sid}", type="secondary", use_container_width=True):
        st.session_state[state_key] = None; st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)

def compress_cover_b64(raw_bytes: bytes, max_bytes: int = MAX_COVER_BYTES) -> str:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (18, 18, 18)); rgba = img.convert("RGBA"); bg.paste(rgba, mask=rgba.split()[3]); img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((600, 800))
    best = None
    for _ in range(5):
        for q in (82, 70, 58, 46, 35, 25):
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=q, optimize=True); data = buf.getvalue(); best = data
            if len(data) <= max_bytes:
                return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        img = img.resize((max(120, int(img.width * 0.75)), max(160, int(img.height * 0.75))))
    return "data:image/jpeg;base64," + base64.b64encode(best).decode("ascii")

def extract_docx_text(raw_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(raw_bytes))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            rt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if rt:
                parts.append(rt)
    return "\n\n".join(parts)

def render_cover(item):
    cov = str(item["cover_path"] or "").strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" alt="Cover" style="width:195px;height:255px;object-fit:cover;border-radius:10px;border:1.5px solid #E50914;"></div>', unsafe_allow_html=True)
        return
    old_bytes = load_file(cov)
    if old_bytes:
        st.image(old_bytes, width=210); return
    bg1, bg2, accent = COVER_THEMES.get(item["subject"], ("#1f1c2c", "#524a7a", "#E50914"))
    t, sub, auth = html.escape(str(item["title"] or "")), html.escape(str(item["subject"] or "")), html.escape(str(item["author"] or ""))
    itype = "📘 eBook" if item["item_type"] == "eBook" else "🎬 Script"
    st.markdown(
        f"""<div style="width:215px;min-height:275px;background:linear-gradient(155deg,{bg1},{bg2});border:2px solid {accent};border-left:10px solid {accent};border-radius:12px;padding:1.05rem 1rem;margin:0.5rem 0 0.85rem 0;display:flex;flex-direction:column;justify-content:space-between;box-shadow:0 8px 24px rgba(0,0,0,0.65);">
        <div><div style="font-size:0.72rem;font-weight:800;color:#FFD700;">{itype}</div><div style="font-size:0.78rem;color:#F0F0F0;background:rgba(0,0,0,0.35);display:inline-block;padding:0.15rem 0.5rem;border-radius:5px;margin-top:0.3rem;">{sub}</div></div>
        <div style="font-size:1.2rem;font-weight:900;color:#FFFFFF;line-height:1.3;margin:1rem 0;word-wrap:break-word;">{t}</div>
        <div style="border-top:1px solid rgba(255,255,255,0.25);padding-top:0.5rem;font-size:0.82rem;font-weight:700;color:#F5F5F5;">✍️ {auth}</div></div>""",
        unsafe_allow_html=True,
    )

def render_yt_list_card(item):
    cov = str(item["cover_path"] or "").strip()
    bg1, bg2, accent = COVER_THEMES.get(item["subject"], ("#1f1c2c", "#524a7a", "#E50914"))
    t, auth = html.escape(str(item["title"] or "")), html.escape(str(item["author"] or ""))
    sub_lbl = str(item.get("sub_category") or "") if item["item_type"] == "Script" else ""
    cat_txt = html.escape(sub_lbl or str(item["subject"] or ""))
    itype_icon = "📘" if item["item_type"] == "eBook" else "🎬"
    if cov.startswith(("data:image/", "http://", "https://")):
        thumb = f'<img src="{html.escape(cov, quote=True)}" alt="Thumb" style="width:115px;height:68px;object-fit:cover;border-radius:8px;border:1px solid #E50914;display:block;">'
    else:
        ob = load_file(cov)
        if ob:
            thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" alt="Thumb" style="width:115px;height:68px;object-fit:cover;border-radius:8px;border:1px solid #E50914;display:block;">'
        else:
            thumb = (
                f'<div style="width:115px;height:68px;border-radius:8px;background:linear-gradient(135deg,{bg1},{bg2});border:1px solid {accent};padding:5px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;">'
                f'<div style="font-size:0.65rem;color:#FFD700;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(item["subject"] or ""))}</div>'
                f'<div style="font-size:0.72rem;color:#FFFFFF;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
            )
    st.markdown(
        f"""<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div>
        <div class="sm-yt-meta"><div class="sm-yt-title">{t}</div><div class="sm-yt-sub">{cat_txt} • ✍️ {auth}</div>
        <div class="sm-yt-price">₹{int(item['price'] or 0)} <span class="sm-yt-unlock">• 🔓 {int(item['unlocks_count'] or 0)}</span></div></div></div>""",
        unsafe_allow_html=True,
    )

def _popup_inner_body(nid: int):
    st.markdown(
        f"""<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;">
        <div style="font-size:2.8rem;line-height:1.1;margin-bottom:0.45rem;">✅</div>
        <div style="font-size:1.12rem;font-weight:900;color:#FFD700;margin-bottom:0.5rem;">सबमिट सफल! (#{nid})</div>
        <div style="font-size:0.9rem;line-height:1.45;color:#FFFFFF;">आपकी पुस्तक/स्क्रिप्ट <b>Pending</b> में भेज दी गई है। एडमिन अप्रूव करने के बाद यह लाइव हो जाएगी।</div></div>""",
        unsafe_allow_html=True,
    )
    if st.button("ठीक है (OK)", key=f"popup_ok_{nid}", type="primary", use_container_width=True):
        st.session_state._create_popup_id = None; st.rerun()

if hasattr(st, "dialog"):
    @st.dialog(" ")
    def show_upload_popup(nid: int): _popup_inner_body(nid)
else:
    def show_upload_popup(nid: int):
        st.markdown('<div style="max-width:300px;margin:0.8rem auto;">', unsafe_allow_html=True)
        with st.container(border=True): _popup_inner_body(nid)
        st.markdown("</div>", unsafe_allow_html=True)

init_db()
cookie_ctrl = CookieController() if HAS_COOKIE else None

def get_cookie_val(name: str) -> str:
    try:
        if hasattr(st, "context") and name in st.context.cookies: return str(st.context.cookies[name])
    except Exception: pass
    if cookie_ctrl:
        try: return str(cookie_ctrl.get(name) or "")
        except Exception: pass
    return ""

def set_cookie_val(name: str, val: str, days: int):
    if cookie_ctrl:
        try: cookie_ctrl.set(name, val, max_age=days * 86400); time.sleep(0.4)
        except Exception: pass

def remove_cookie_val(name: str):
    if cookie_ctrl:
        try: cookie_ctrl.remove(name); time.sleep(0.4)
        except Exception: pass

st.markdown("""
<style>
#MainMenu, header, footer, [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"] { display: none !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #090909 !important; color: #FFFFFF !important; }
.block-container { max-width: 680px !important; padding: 0.65rem 0.85rem 3rem 0.85rem !important; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp li { color: #FFFFFF !important; }
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, label, label p { color: #FFD700 !important; font-weight: 700 !important; }
[data-testid="stRadio"] div[role="radiogroup"] label, [data-testid="stRadio"] div[role="radiogroup"] label p, [data-testid="stRadio"] div[role="radiogroup"] label span, [data-testid="stCheckbox"] label, [data-testid="stCheckbox"] label p { color: #FFFFFF !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption, small { color: #FFD700 !important; opacity: 1 !important; }
input, textarea, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="textarea"], [data-baseweb="textarea"] > div, [data-baseweb="select"] > div { background-color: #161616 !important; color: #FFFFFF !important; border-color: #444444 !important; }
[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: #FFFFFF !important; fill: #FFFFFF !important; }
input::placeholder, textarea::placeholder { color: #BDBDBD !important; opacity: 1 !important; }
[data-baseweb="popover"], [data-baseweb="menu"], ul[role="listbox"] { background-color: #161616 !important; border: 1px solid #E50914 !important; }
li[role="option"] { background-color: #161616 !important; color: #FFFFFF !important; }
li[role="option"]:hover, li[role="option"][aria-selected="true"] { background-color: #E50914 !important; color: #FFFFFF !important; }
[data-testid="stNumberInputStepDown"], [data-testid="stNumberInputStepUp"] { background-color: #222222 !important; color: #FFFFFF !important; border-color: #444444 !important; }
button[data-baseweb="tab"], button[data-baseweb="tab"] p { color: #FFFFFF !important; font-weight: 700 !important; }
button[data-baseweb="tab"][aria-selected="true"], button[data-baseweb="tab"][aria-selected="true"] p { color: #FFD700 !important; }
[data-testid="stExpander"] { background-color: #121212 !important; border: 1px solid #333333 !important; border-radius: 10px !important; }
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary p, [data-testid="stExpander"] svg { color: #FFD700 !important; fill: #FFD700 !important; }
div[role="alert"], div[role="alert"] > div, [data-testid="stAlert"], [data-testid="stAlert"] div { background-color: #161616 !important; border-color: #FFD700 !important; color: #FFFFFF !important; }
[data-testid="stAlert"] { border: 1.5px solid #FFD700 !important; border-radius: 10px !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] span, div[role="alert"] p, div[role="alert"] span { color: #FFFFFF !important; }
[data-testid="stAlert"] strong, [data-testid="stAlert"] b, div[role="alert"] strong, div[role="alert"] b { color: #FFD700 !important; }
[data-testid="stAlert"] svg, div[role="alert"] svg { fill: #FFD700 !important; color: #FFD700 !important; }
[data-testid="stDialog"] div[role="dialog"] { background-color: #121212 !important; border: 2px solid #E50914 !important; border-radius: 22px !important; width: 300px !important; max-width: 92vw !important; min-height: 295px !important; color: #FFFFFF !important; box-shadow: 0 12px 36px rgba(229, 9, 20, 0.35) !important; }
[data-testid="stDialog"] div[role="dialog"] button[aria-label="Close"] { color: #FFD700 !important; }
[data-testid="stFileUploaderDropzone"] { background-color: #161616 !important; border: 1.5px dashed #E50914 !important; border-radius: 10px !important; color: #FFD700 !important; }
[data-testid="stFileUploaderDropzone"] *, [data-testid="stFileUploaderDropzoneInstructions"] span, [data-testid="stFileUploaderFileName"], [data-testid="stFileUploader"] small { color: #FFD700 !important; }
[data-testid="stFileUploaderDropzone"] svg { fill: #FFD700 !important; color: #FFD700 !important; }
[data-testid="stFileUploaderDropzone"] button { background-color: #E50914 !important; color: #FFFFFF !important; border: none !important; font-weight: 700 !important; }
[data-testid="stFileUploaderDropzoneInstructions"] small, [data-testid="stFileUploaderDropzoneInstructions"] span:nth-of-type(2), [data-testid="stFileUploaderDropzoneInstructions"] > div > span:last-child { display: none !important; font-size: 0 !important; visibility: hidden !important; }
[data-testid="stFileUploaderDropzoneInstructions"] > div::after { content: "अधिकतम 1 MB"; display: block !important; color: #FFD700 !important; font-size: 0.84rem !important; font-weight: 700 !important; margin-top: 0.25rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_wal_btn"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 0.4rem !important; margin-bottom: 0.35rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_wal_btn"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_wal_btn"]) > [data-testid="stColumn"]:first-child { flex: 1 1 70% !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_wal_btn"]) > [data-testid="stColumn"]:last-child { flex: 0 0 98px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_wal_btn"]) button { padding: 0.28rem 0.5rem !important; min-height: 2.15rem !important; font-size: 0.82rem !important; }
.sm-yt-card { display: flex; flex-direction: row; align-items: center; gap: 10px; background: #131313; border: 1px solid #2C2C2C; border-radius: 10px; padding: 7px 9px; margin-bottom: 4px; }
.sm-yt-thumb { flex: 0 0 115px; width: 115px; height: 68px; }
.sm-yt-meta { flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center; }
.sm-yt-title { font-size: 0.92rem; font-weight: 800; color: #FFFFFF; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sm-yt-sub { font-size: 0.74rem; color: #FFD700; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sm-yt-price { font-size: 0.84rem; font-weight: 900; color: #E50914; margin-top: 2px; }
.sm-yt-unlock { color: #BDBDBD; font-weight: 500; font-size: 0.72rem; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]), [data-testid="stHorizontalBlock"]:has([class*="st-key-hcat_"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 0.35rem !important; margin-bottom: 0.45rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"], [data-testid="stHorizontalBlock"]:has([class*="st-key-hcat_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"]:has([class*="st-key-cardact_dot_"]) { flex: 0 0 42px !important; width: 42px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) button { padding: 0.22rem 0.4rem !important; min-height: 1.95rem !important; font-size: 0.78rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-subc_"]) { display: flex !important; flex-direction: row !important; flex-wrap: wrap !important; gap: 0.35rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-subc_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 110px !important; flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-subc_"]) button { padding: 0.25rem 0.45rem !important; min-height: 2rem !important; font-size: 0.76rem !important; }
.sm-banner { background: #000000; border: 2px solid #E50914; border-radius: 14px; padding: 0.72rem 0.95rem; margin-bottom: 0.5rem; }
.sm-title { font-size: 1.65rem; font-weight: 900; letter-spacing: 1px; margin: 0; color: #FFFFFF; }
.sm-title span { color: #E50914; }
.sm-wallet-box { background: linear-gradient(135deg, #1A0505, #0D0D0D); border: 1.5px solid #E50914; border-radius: 12px; padding: 0.85rem 1rem; margin-bottom: 0.8rem; }
.sm-author-box { background: linear-gradient(135deg, #161616, #0A0A0A); border: 2px solid #E50914; border-radius: 14px; padding: 1rem 1.1rem; margin: 0.6rem 0 1rem 0; }
.sm-kpi-grid { display: flex; gap: 0.6rem; flex-wrap: wrap; margin: 0.6rem 0 1rem 0; }
.sm-kpi-card { flex: 1 1 160px; background: linear-gradient(145deg, #161616, #0B0B0B); border: 1.5px solid #E50914; border-radius: 12px; padding: 0.85rem 0.9rem; text-align: center; }
.sm-kpi-lbl { font-size: 0.78rem; color: #FFD700; font-weight: 700; margin-bottom: 0.25rem; }
.sm-kpi-val { font-size: 1.55rem; color: #FFFFFF; font-weight: 900; }
.sm-table-wrap { overflow-x: auto; border: 1px solid #333; border-radius: 10px; margin-top: 0.5rem; }
.sm-table { width: 100%; border-collapse: collapse; background: #121212; font-size: 0.82rem; }
.sm-table th { background: #1F0608; color: #FFD700; padding: 0.55rem 0.45rem; text-align: left; border-bottom: 1.5px solid #E50914; white-space: nowrap; }
.sm-table td { color: #FFFFFF; padding: 0.5rem 0.45rem; border-bottom: 1px solid #262626; }
.sm-badge { display: inline-block; padding: 0.16rem 0.55rem; border-radius: 6px; font-size: 0.75rem; font-weight: 700; background: #E50914; color: #FFFFFF; margin-right: 0.35rem; }
.sm-badge-dark { background: #222222; color: #FFD700; border: 1px solid #555; }
.sm-badge-live { background: #0D5C3E; color: #FFFFFF; border: 1px solid #10B981; }
.sm-badge-pend { background: #5C4304; color: #FFD700; border: 1px solid #F59E0B; }
div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button { background-color: #E50914 !important; color: #FFFFFF !important; border: none !important; border-radius: 8px !important; font-weight: 700 !important; }
div.stButton > button[kind="secondary"], [data-testid="stDownloadButton"] > button { background-color: #161616 !important; color: #FFFFFF !important; border: 1px solid #E50914 !important; border-radius: 8px !important; font-weight: 600 !important; }
div.stButton > button:disabled { opacity: 0.45 !important; cursor: not-allowed !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-nav_"]) { display: flex !important; flex-direction: row !important; flex-wrap: wrap !important; gap: 0.35rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-nav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 95px !important; flex: 1 1 18% !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-nav_"]) button { padding: 0.32rem 0.4rem !important; min-height: 2.2rem !important; font-size: 0.84rem !important; }
</style>
""", unsafe_allow_html=True)

for k, v in {
    "nav": "🏠 Home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None, "wal_confirm_id": None,
    "home_main_cat": "eBook", "script_sub_cat": "सभी स्क्रिप्ट", "rejecting_sid": None,
    "del_confirm_sid": None, "home_menu_sid": None, "lib_menu_sid": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.nav == "🛡️ Admin":
    st.session_state.nav = "🏠 Home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin":
        st.session_state.is_admin = True

user, g_err = get_or_create_google_user()
if g_err:
    st.error(g_err)

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
RZP_ID = os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")
RZP_SEC = os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")

st.markdown("""<div class="sm-banner"><div class="sm-title">🎬 SCRIPT <span>MANDI</span></div>
<div style="font-size:0.82rem;color:#FFD700;">स्क्रिप्ट और ई-बुक का सबसे आसान व सुरक्षित बाज़ार</div></div>""", unsafe_allow_html=True)

if user:
    c_top1, c_top2 = st.columns([2.8, 1])
    if c_top1.button(f"💰 ₹{user['wallet_balance']} • {user['name']}", key="top_wal_btn", type="secondary", use_container_width=True):
        st.session_state.nav = "👛 Wallet"; st.session_state.open_id = None; st.session_state.author_id = None; st.session_state.wal_confirm_id = None; st.rerun()
    if c_top2.button("🚪 Logout", key="top_g_logout", type="secondary", use_container_width=True):
        st.logout()
else:
    if st.button("🔵 Continue with Google", key="top_g_login", type="secondary", use_container_width=True):
        trigger_google_login()

nav_items = [("🏠 Home", "🏠 Home"), ("➕ Create", "➕ Create"), ("📚 Library", "📚 Library"), ("📊 Reports", "📊 Reports"), ("👛 Wallet", "👛 Wallet")]
if show_admin_tab:
    nav_items.append(("🛡️ Admin", "🛡️ Admin"))
nav_cols = st.columns(len(nav_items))
for idx, (lbl, val) in enumerate(nav_items):
    if nav_cols[idx].button(lbl, key=f"nav_{idx}", type=("primary" if st.session_state.nav == val else "secondary"), use_container_width=True):
        st.session_state.nav = val
        for rk in ("open_id", "author_id", "wal_confirm_id", "del_confirm_sid", "home_menu_sid", "lib_menu_sid"):
            st.session_state[rk] = None
        st.rerun()

st.divider()
pg = st.session_state.nav

# =========================================================
# 1. HOME
# =========================================================
if pg == "🏠 Home":
    if st.session_state.open_id:
        with db_session() as c:
            item = c.execute("SELECT * FROM scripts WHERE id=? AND status='approved'", (int(st.session_state.open_id),)).fetchone()
        b_col1, b_col2 = st.columns(2)
        if b_col1.button("⬅️ वापस Home पर जाएं", use_container_width=True):
            st.session_state.open_id = None; st.session_state.author_id = None; st.session_state.wal_confirm_id = None; st.rerun()
        if item and st.session_state.author_id:
            if b_col2.button("👤 लेखक प्रोफाइल पर जाएं", use_container_width=True):
                st.session_state.open_id = None; st.session_state.wal_confirm_id = None; st.rerun()
        if not item:
            st.error("आइटम नहीं मिला।")
        else:
            sid = int(item["id"])
            is_un = sid in st.session_state.unlocked
            if not is_un and user:
                with db_session() as c:
                    if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone():
                        is_un = True
            sub_txt = f" • {item['sub_category']}" if item.get("sub_category") else ""
            st.markdown(f"<span class='sm-badge'>{item['item_type']}{html.escape(sub_txt)}</span><span class='sm-badge sm-badge-dark'>{item['subject']}</span>", unsafe_allow_html=True)
            st.markdown(f"## {item['title']} — ₹{item['price']}")
            st.caption(f"✍️ लेखक: {item['author']} | 🔓 {item['unlocks_count']} बार खरीदा गया")
            if st.button(f"लेखक: {item['author']} की प्रोफाइल देखें", key=f"det_auth_{sid}", type="secondary"):
                st.session_state.author_id = int(item["seller_id"]); st.session_state.open_id = None; st.session_state.wal_confirm_id = None; st.rerun()
            render_cover(item)
            st.info(f"**मुफ्त सैंपल (Preview):**\n\n{item['preview']}")
            if is_un:
                st.success("🎉 यह आइटम अनलॉक है!")
                st.text_area("पूरी स्क्रिप्ट / ई-बुक:", item["full_content"], height=260)
                st.download_button("⬇️ टेक्स्ट डाउनलोड (.txt)", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_{sid}.txt")
                pdf_b = load_file(item["pdf_path"])
                if pdf_b:
                    st.download_button("📕 eBook PDF डाउनलोड करें", pdf_b, f"ScriptMandi_Book_{sid}.pdf", mime="application/pdf")
            else:
                pt1, pt2 = st.tabs(["👛 Pay from Wallet", "🏦 बैंक / डायरेक्ट UPI पेमेंट"])
                with pt1:
                    if not user:
                        st.warning("वॉलेट से भुगतान करने के लिए पहले Google से लॉगिन करें।")
                        if st.button("🔵 Continue with Google", key=f"pay_g_log_{sid}", type="primary"):
                            trigger_google_login()
                    else:
                        w_bal, item_price = int(user["wallet_balance"] or 0), int(item["price"] or 0)
                        st.write(f"आपका वॉलेट बैलेंस: **₹{w_bal}** | कीमत: **₹{item_price}**")
                        if w_bal <= 0 or w_bal < item_price:
                            st.error("Insufficient Balance (वॉलेट में पर्याप्त बैलेंस नहीं है!)")
                            st.info("कृपया बगल वाले **'🏦 बैंक / डायरेक्ट UPI पेमेंट'** टैब से खरीदारी करें।")
                            st.button("Confirm Wallet Purchase", key=f"wal_dis_{sid}", type="primary", disabled=True, use_container_width=True)
                        elif st.session_state.wal_confirm_id != sid:
                            if st.button(f"👛 ₹{item_price} वॉलेट से खरीदें", key=f"wal_ask_{sid}", type="primary", use_container_width=True):
                                st.session_state.wal_confirm_id = sid; st.rerun()
                        else:
                            st.warning(f"क्या आप वाकई अपने वॉलेट से **₹{item_price}** कटवाकर यह पुस्तक खरीदना चाहते हैं?")
                            wc1, wc2 = st.columns(2)
                            if wc1.button("Confirm Wallet Purchase", key=f"wal_yes_{sid}", type="primary", use_container_width=True):
                                comm_rate = 20; admin_cut = int(round(item_price * comm_rate / 100.0)); earn = int(item_price - admin_cut); paid_ok = False
                                with db_session() as c:
                                    cur = c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (item_price, user["id"], item_price))
                                    if cur.rowcount == 1:
                                        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -item_price, f"Bought #{sid}", now_str()))
                                        oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,?,?,'pending',?)",
                                                        (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", item_price, comm_rate, admin_cut, admin_cut, earn, now_str()))
                                        paid_ok = True
                                if paid_ok:
                                    approve_order_db(oid); st.session_state.wal_confirm_id = None; st.session_state.unlocked[sid] = user["name"]; st.success("🎉 पेमेंट सफल!"); st.rerun()
                                else:
                                    st.session_state.wal_confirm_id = None; st.error("Insufficient Balance (वॉलेट में पर्याप्त बैलेंस नहीं है!)")
                            if wc2.button("❌ रद्द करें", key=f"wal_no_{sid}", type="secondary", use_container_width=True):
                                st.session_state.wal_confirm_id = None; st.rerun()
                with pt2:
                    st.markdown("#### 📱 UPI QR स्कैन करें व UTR सबमिट करें")
                    qrb, uri = make_qr(ADM_UPI, item["price"], f"SM_{sid}")
                    c1, c2 = st.columns([1, 1.6])
                    if qrb: c1.image(qrb, caption=f"₹{item['price']} स्कैन करें", width=170)
                    else: c1.link_button("📱 UPI ऐप खोलें", uri)
                    c1.markdown(f"**UPI:** `{ADM_UPI}`")
                    def_ph = user["whatsapp"] if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                    with c2.form("upi_buy_f", clear_on_submit=True):
                        bn = st.text_input("नाम*", value=(user["name"] if user else ""))
                        bw = st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                        bu = st.text_input("12 अंकों का UTR नंबर*", placeholder="412589632145")
                        if st.form_submit_button("✅ पेमेंट प्रूफ सबमिट करें", type="primary"):
                            cw = clean_phone(bw); utr_c = re.sub(r"\s+", "", bu)
                            if not (bn.strip() and len(cw) == 10 and re.match(r"^\d{12}$", utr_c)):
                                st.error("⚠️ सही नाम, 10 अंकों का नंबर और 12 अंकों का UTR डालें।")
                            else:
                                comm_rate = 20; admin_cut = int(round(item["price"] * comm_rate / 100.0)); earn = int(item["price"] - admin_cut)
                                try:
                                    with db_session() as c:
                                        oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,'pending',?)",
                                                        (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"] if user else None, bn.strip(), cw, utr_c, int(item["price"]), comm_rate, admin_cut, admin_cut, earn, now_str()))
                                    st.success(f"🎉 ऑर्डर `#{oid}` सबमिट! एडमिन अप्रूव करते ही Library में अनलॉक कोड मिल जाएगा।")
                                except Exception as e:
                                    st.error("❌ यह UTR नंबर पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")
                    if RZP_ID and RZP_SEC:
                        st.write("---"); st.markdown("#### 💳 Razorpay द्वारा भुगतान")
                        with st.form("rzp_b_f"):
                            rn, rw = st.text_input("नाम*", value=(user["name"] if user else ""), key="rzp_n"), st.text_input("10 अंकों का WhatsApp*", value=def_ph, key="rzp_w")
                            if st.form_submit_button("💳 Razorpay पेमेंट लिंक बनाएं", type="primary"):
                                cw = clean_phone(rw)
                                if rn.strip() and len(cw) == 10:
                                    comm_rate = 20; admin_cut = int(round(item["price"] * comm_rate / 100.0)); earn = int(item["price"] - admin_cut)
                                    with db_session() as c:
                                        oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,?,'pending',?)",
                                                        (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"] if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", int(item["price"]), comm_rate, admin_cut, admin_cut, earn, now_str()))
                                    ok, ld = rzp_link(item["price"], item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                    if ok and ld.get("short_url"):
                                        with db_session() as c: c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (ld["id"], oid))
                                        st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                    else: st.error(f"त्रुटि: {ld}")
                        if st.session_state.get("rzp_wait"):
                            roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                            st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary")
                            if st.button("🔄 पेमेंट वेरिफाई करें"):
                                okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                                if okc and fd.get("status") == "paid":
                                    approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                    st.session_state.unlocked[sid] = rbn; st.session_state.pop("rzp_wait", None); st.rerun()
                                else: st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
                    st.write("---")
                    uc_ph = st.text_input("10 अंकों का मोबाइल (अनलॉक कोड हेतु):", value=def_ph)
                    uc_cd = st.text_input("अनलॉक कोड:", placeholder="SM-XXXXXX")
                    if st.button("🔑 कोड से अनलॉक करें"):
                        with db_session() as c:
                            vo = c.execute("SELECT buyer_name FROM orders WHERE script_id=? AND buyer_whatsapp=? AND unlock_code=? AND payment_status='approved'", (sid, clean_phone(uc_ph), uc_cd.strip().upper())).fetchone()
                        if vo: st.session_state.unlocked[sid] = vo["buyer_name"]; st.rerun()
                        else: st.error("❌ मोबाइल या कोड गलत है।")

    elif st.session_state.author_id:
        aid = int(st.session_state.author_id)
        if st.button("⬅️ वापस Home पर जाएं", key="back_home_from_author", type="secondary"):
            st.session_state.author_id = None; st.rerun()
        with db_session() as c:
            au = c.execute("SELECT id, name FROM sm_users WHERE id=?", (aid,)).fetchone()
            a_items = c.execute("SELECT * FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC", (aid,)).fetchall()
        author_name = au["name"] if au else (a_items[0]["author"] if a_items else "अज्ञात लेखक")
        st.markdown(f"""<div class="sm-author-box"><div style="font-size:0.8rem;color:#FFD700;font-weight:700;">✍️ पब्लिक लेखक प्रोफाइल</div>
        <div style="font-size:1.65rem;font-weight:900;color:#FFFFFF;margin:0.2rem 0 0.5rem 0;">{html.escape(author_name)}</div>
        <div style="display:flex;gap:1.2rem;flex-wrap:wrap;font-size:0.9rem;color:#FFFFFF;"><span>📚 प्रकाशित: <b style="color:#FFD700;">{len(a_items)}</b></span>
        <span>🔥 कुल बिक्री: <b style="color:#FFD700;">{sum(int(x['unlocks_count'] or 0) for x in a_items)}</b></span></div></div>""", unsafe_allow_html=True)
        if not a_items:
            st.info("इस लेखक की अभी कोई प्रकाशित Script या eBook उपलब्ध नहीं है।")
        for r in a_items:
            render_yt_list_card(r)
            ac1, ac2 = st.columns(2)
            ac1.markdown("<span style='font-size:0.75rem;color:#FFD700;'>👁️ डेमो अंदर देखें</span>", unsafe_allow_html=True)
            if ac2.button("View / Buy ➡️", key=f"cardact_abuy_{r['id']}", type="primary", use_container_width=True):
                st.session_state.open_id = int(r["id"]); st.session_state.wal_confirm_id = None; st.rerun()

    else:
        hc1, hc2 = st.columns(2)
        if hc1.button("📘 ई-बुक (E-Books)", key="hcat_0", type=("primary" if st.session_state.home_main_cat == "eBook" else "secondary"), use_container_width=True):
            st.session_state.home_main_cat = "eBook"; st.rerun()
        if hc2.button("🎬 स्क्रिप्ट (Scripts)", key="hcat_1", type=("primary" if st.session_state.home_main_cat == "Script" else "secondary"), use_container_width=True):
            st.session_state.home_main_cat = "Script"; st.rerun()
        if st.session_state.home_main_cat == "Script":
            sub_opts = ["सभी स्क्रिप्ट"] + SCRIPT_SUBCATS
            sc_cols = st.columns(len(sub_opts))
            for i, sc_val in enumerate(sub_opts):
                if sc_cols[i].button(sc_val, key=f"subc_{i}", type=("primary" if st.session_state.script_sub_cat == sc_val else "secondary"), use_container_width=True):
                    st.session_state.script_sub_cat = sc_val; st.rerun()
        fc1, fc2 = st.columns([1.1, 1.9])
        sf, qf = fc1.selectbox("विषय", ["सभी"] + SUBJECTS), fc2.text_input("🔍 खोजें...", placeholder="शीर्षक या लेखक का नाम")
        with db_session() as c:
            sql, pr = "SELECT * FROM scripts WHERE status='approved' AND item_type=?", [st.session_state.home_main_cat]
            if st.session_state.home_main_cat == "Script" and st.session_state.script_sub_cat != "सभी स्क्रिप्ट":
                sql += " AND sub_category=?"; pr.append(st.session_state.script_sub_cat)
            if sf != "सभी": sql += " AND subject=?"; pr.append(sf)
            if qf.strip():
                lk = f"%{qf.strip()}%"; sql += " AND (LOWER(title) LIKE LOWER(?) OR LOWER(preview) LIKE LOWER(?) OR LOWER(author) LIKE LOWER(?))"; pr.extend([lk, lk, lk])
            rows = c.execute(sql + " ORDER BY id DESC", pr).fetchall()
        if not rows:
            st.info("इस सेक्शन में अभी कोई आइटम नहीं है। **➕ Create** से अपनी पहली रचना डालें!")
        for r in rows:
            rid = int(r["id"]); render_yt_list_card(r)
            if is_item_owner(r, user):
                ca1, ca2, ca3 = st.columns([1.25, 1.15, 0.35])
                if ca1.button(f"👤 {r['author'][:14]}", key=f"cardact_auth_{rid}", type="secondary", use_container_width=True):
                    st.session_state.author_id = int(r["seller_id"]); st.session_state.open_id = None; st.session_state.wal_confirm_id = None; st.rerun()
                if ca2.button("View / Buy ➡️", key=f"cardact_buy_{rid}", type="primary", use_container_width=True):
                    st.session_state.open_id = rid; st.session_state.wal_confirm_id = None; st.rerun()
                if ca3.button("⋮", key=f"cardact_dot_{rid}", type="secondary", use_container_width=True):
                    st.session_state.home_menu_sid = None if st.session_state.home_menu_sid == rid else rid; st.rerun()
                if st.session_state.home_menu_sid == rid:
                    render_three_dot_menu(r, user, "hmenu", "home_menu_sid")
            else:
                ca1, ca2 = st.columns([1.3, 1])
                if ca1.button(f"👤 {r['author'][:18]}", key=f"cardact_auth_{rid}", type="secondary", use_container_width=True):
                    st.session_state.author_id = int(r["seller_id"]); st.session_state.open_id = None; st.session_state.wal_confirm_id = None; st.rerun()
                if ca2.button("View / Buy ➡️", key=f"cardact_buy_{rid}", type="primary", use_container_width=True):
                    st.session_state.open_id = rid; st.session_state.wal_confirm_id = None; st.rerun()

# =========================================================
# 2. CREATE + (Max 6/Day + Free Copyright/Spam Detector + Pop-up)
# =========================================================
elif pg == "➕ Create":
    st.markdown("## ➕ नई Script या eBook अपलोड करें")
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid:
        show_upload_popup(int(pop_nid))
    if not user:
        st.warning("अपलोड करने के लिए पहले Google से लॉगिन करें।")
        if st.button("🔵 Continue with Google", key="crt_g_login", type="primary"): trigger_google_login()
    else:
        today_pfx = today_str() + "%"
        with db_session() as c:
            today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
        fv = int(st.session_state.docx_up_ver)
        st.info(f"✍️ लेखक: **{user['name']}** | कमाई: **{100 - COMM_RATE}%** | 📊 आज के अपलोड: **{today_cnt} / {MAX_DAILY_POSTS} पोस्ट**")
        if today_cnt >= MAX_DAILY_POSTS:
            st.error(f"🚫 आप एक दिन में अधिकतम {MAX_DAILY_POSTS} पोस्ट ही अपलोड कर सकते हैं। आज की सीमा पूरी हो चुकी है — कृपया कल फिर कोशिश करें।")
        else:
            itype_lbl = st.radio("मुख्य प्रकार चुनें*", ["ई-बुक (eBook)", "स्क्रिप्ट (Script)"], horizontal=True, key=f"create_type_{fv}")
            is_script = itype_lbl == "स्क्रिप्ट (Script)"; itype = "Script" if is_script else "eBook"
            u_docx = st.file_uploader("📄 Word फाइल (.docx) से टेक्स्ट निकालें (वैकल्पिक, अधिकतम 1 MB)", type=["docx"], key=f"docx_up_{fv}")
            if u_docx is not None:
                raw_docx = u_docx.getvalue()
                if len(raw_docx) > MAX_DOCX_BYTES: st.error("❌ फाइल का साइज 1 MB से ज़्यादा है!")
                elif not HAS_DOCX: st.error("❌ python-docx लाइब्रेरी इंस्टॉल नहीं है।")
                else:
                    file_sig = f"{fv}:{u_docx.name}:{len(raw_docx)}"
                    if st.session_state.get("_last_docx_sig") != file_sig:
                        try:
                            extracted = extract_docx_text(raw_docx)
                            if not extracted.strip(): st.warning("⚠️ इस .docx फाइल में कोई सादा टेक्स्ट नहीं मिला।")
                            else:
                                if len(extracted) > MAX_CONTENT_CHARS: st.warning(f"⚠️ टेक्स्ट पहले {MAX_CONTENT_CHARS:,} अक्षर तक लिया गया है।")
                                st.session_state[f"create_content_{fv}"] = extracted[:MAX_CONTENT_CHARS]
                                st.session_state["_last_docx_sig"] = file_sig
                                st.success(f"✅ .docx फाइल से {len(st.session_state[f'create_content_{fv}']):,} अक्षर भर दिए गए!")
                        except Exception as e: st.error(f"❌ .docx त्रुटि: {e}")

            with st.form(f"create_item_f_{fv}", clear_on_submit=False):
                sub_cat = st.selectbox("स्क्रिप्ट की उप-श्रेणी (Sub-Category)*", SCRIPT_SUBCATS, key=f"create_subcat_{fv}") if is_script else ""
                c1, c2 = st.columns(2)
                isub = c1.selectbox("विषय / Subject*", SUBJECTS, key=f"create_sub_{fv}")
                iprice = c2.number_input("कीमत (₹)*", 10, 50000, 99, 10, key=f"create_price_{fv}")
                ititle = st.text_input("शीर्षक / Title*", placeholder="जैसे: गरीब किसान का सच / सफलता के 10 नियम", key=f"create_title_{fv}")
                iprev = st.text_area("मुफ्त सैंपल (Preview - जो सबको दिखेगा)*", height=90, key=f"create_prev_{fv}")
                icontent = st.text_area("पूरी Script या eBook का टेक्स्ट (पेमेंट के बाद खुलेगा)*", height=200, max_chars=MAX_CONTENT_CHARS, key=f"create_content_{fv}")
                u_cov = st.file_uploader("🖼️ कवर फोटो अपलोड करें (वैकल्पिक — ≤35 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
                upi_in = st.text_input("आपकी UPI ID (कमाई निकालने हेतु)*", value=user["upi_id"] or "", key=f"create_upi_{fv}")
                if st.form_submit_button("🚀 अभी सबमिट करें", type="primary", use_container_width=True):
                    if not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30 and upi_in.strip()):
                        st.error("⚠️ कृपया Title, Preview, UPI ID और कम से कम 30 अक्षरों का Content भरें।")
                    elif len(icontent) > MAX_CONTENT_CHARS:
                        st.error(f"⚠️ कंटेंट {MAX_CONTENT_CHARS:,} अक्षरों से ज़्यादा नहीं हो सकता।")
                    elif u_cov is not None and not HAS_PIL:
                        st.error("❌ Pillow (PIL) लाइब्रेरी उपलब्ध नहीं है।")
                    else:
                        cov_b64, cov_err = "", ""
                        if u_cov is not None:
                            try: cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES)
                            except Exception as e: cov_err = f"कवर फोटो त्रुटि: {e}"
                        if cov_err:
                            st.error(f"❌ {cov_err}")
                        else:
                            ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest()
                            err_blk = ""
                            with db_session() as c:
                                cnt_day = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
                                dup_row = c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone()
                                other_rows = c.execute("SELECT id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                                blk_cpy, cpy_warns, _ = check_copyright_and_quality(ititle, iprev, icontent, other_rows)
                                if cnt_day >= MAX_DAILY_POSTS:
                                    err_blk = f"🚫 आप एक दिन में अधिकतम {MAX_DAILY_POSTS} पोस्ट ही अपलोड कर सकते हैं।"
                                elif dup_row:
                                    err_blk = f"⚠️ यह स्क्रिप्ट/ई-बुक पहले से ही अपलोड है (ID: #{dup_row['id']})!"
                                elif blk_cpy:
                                    err_blk = cpy_warns[0]
                                else:
                                    c.execute("UPDATE sm_users SET upi_id=? WHERE id=?", (upi_in.strip(), user["id"]))
                                    nid = db_insert(c, "INSERT INTO scripts (seller_id,item_type,sub_category,subject,title,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,pdf_path,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?)",
                                                    (user["id"], itype, sub_cat, isub, ititle.strip(), user["name"], isub, int(iprice), iprev.strip(), icontent.strip(), ch, user["whatsapp"], upi_in.strip(), cov_b64, "", now_str()))
                            if err_blk:
                                st.error(err_blk)
                            else:
                                for fk in list(st.session_state.keys()):
                                    if fk.startswith(("create_", "_last_docx_sig")): st.session_state.pop(fk, None)
                                st.session_state.docx_up_ver = fv + 1; st.session_state._create_popup_id = nid; st.rerun()

# =========================================================
# 3. LIBRARY (2 Tabs: Purchased + My Uploads with ⋮)
# =========================================================
elif pg == "📚 Library":
    st.markdown("## 📚 मेरी Library")
    if user:
        lt1, lt2 = st.tabs(["🛒 खरीदी हुई (Purchased)", "✍️ मेरी अपलोड की गई (My Uploads)"])
        with lt1:
            with db_session() as c:
                my_o = c.execute("SELECT o.*, s.full_content, s.pdf_path FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (user["id"], user["whatsapp"])).fetchall()
            if not my_o: st.info("आपने अभी तक कोई Script या eBook नहीं खरीदी है।")
            for o in my_o:
                with st.container(border=True):
                    st.markdown(f"**#{o['id']} — {o['script_title']}** (`{o['item_type']}` | ₹{o['amount']}) | स्टेटस: **{o['payment_status'].upper()}**")
                    if o["payment_status"] == "approved":
                        st.success(f"✅ अनलॉक कोड: `{o['unlock_code']}`")
                        if o["full_content"]:
                            with st.expander("📖 पढ़ें / डाउनलोड करें"):
                                st.text_area("कंटेंट:", o["full_content"], height=200, key=f"lib_{o['id']}")
                                st.download_button("⬇️ .txt डाउनलोड", o["full_content"], f"ScriptMandi_{o['script_id']}.txt", key=f"ldt_{o['id']}")
                                pdf_b = load_file(o["pdf_path"])
                                if pdf_b: st.download_button("📕 PDF डाउनलोड", pdf_b, f"Book_{o['script_id']}.pdf", key=f"ldp_{o['id']}")
        with lt2:
            with db_session() as c:
                my_up = c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()
            if not my_up: st.info("आपने अभी तक कोई पुस्तक या स्क्रिप्ट अपलोड नहीं की है।")
            for up in my_up:
                upid = int(up["id"]); stt = str(up["status"] or "pending").lower()
                stt_badge = "✅ Live" if stt == "approved" else ("❌ Rejected" if stt == "rejected" else "⏳ Pending")
                render_yt_list_card(up)
                la1, la2 = st.columns([2.2, 0.4])
                la1.markdown(f"<span style='font-size:0.78rem;color:#FFD700;'>स्टेटस: <b>{stt_badge}</b> • #{upid}</span>", unsafe_allow_html=True)
                if la2.button("⋮", key=f"cardact_dot_lib_{upid}", type="secondary", use_container_width=True):
                    st.session_state.lib_menu_sid = None if st.session_state.lib_menu_sid == upid else upid; st.rerun()
                if st.session_state.lib_menu_sid == upid:
                    render_three_dot_menu(up, user, "lmenu", "lib_menu_sid")
    else:
        st.info("Google से लॉगिन करें या 10-अंकों के WhatsApp नंबर से अपना ऑर्डर खोजें:")
        if st.button("🔵 Continue with Google", key="lib_g_login", type="secondary"): trigger_google_login()
        tr_w = st.text_input("WhatsApp नंबर:")
        if st.button("🔍 खोजें", type="primary") and clean_phone(tr_w):
            with db_session() as c: found = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC", (clean_phone(tr_w),)).fetchall()
            if not found: st.warning("कोई ऑर्डर नहीं मिला।")
            for o in found: st.write(f"• **#{o['id']} {o['script_title']}** (₹{o['amount']}) — `{o['payment_status'].upper()}` | कोड: `{o['unlock_code'] or '-'}`")

# =========================================================
# 4. REPORTS
# =========================================================
elif pg == "📊 Reports":
    st.markdown("## 📊 लेखक रिपोर्ट और कमाई डैशबोर्ड")
    if not user:
        st.warning("अपनी बिक्री और कमाई रिपोर्ट देखने के लिए कृपया Google से Login करें।")
        if st.button("🔵 Continue with Google", key="rep_g_login", type="primary"): trigger_google_login()
    else:
        st.caption(f"✍️ लेखक: {user['name']} ({user['email'] or user['whatsapp']}) — केवल आपका निजी विवरण")
        with db_session() as c:
            my_scripts = c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()
            my_sales = c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()
        st.markdown(f"""<div class="sm-kpi-grid">
        <div class="sm-kpi-card"><div class="sm-kpi-lbl">🛒 कुल बिक्री (Total Orders)</div><div class="sm-kpi-val">{len(my_sales)}</div></div>
        <div class="sm-kpi-card"><div class="sm-kpi-lbl">💰 कुल कमाई (80% Earning)</div><div class="sm-kpi-val">₹{sum(int(o['seller_earning'] or 0) for o in my_sales)}</div></div>
        <div class="sm-kpi-card"><div class="sm-kpi-lbl">👛 वर्तमान वॉलेट बैलेंस</div><div class="sm-kpi-val">₹{int(user['wallet_balance'] or 0)}</div></div></div>""", unsafe_allow_html=True)

        rt1, rt2 = st.tabs(["📚 मेरी पुस्तकें", "💰 कमाई रिपोर्ट (Sales Report)"])
        with rt1:
            if not my_scripts: st.info("आपने अभी तक कोई पुस्तक या स्क्रिप्ट अपलोड नहीं की है।")
            seen_rejected = []
            for ms in my_scripts:
                ms_id = int(ms["id"]); stt = str(ms["status"] or "pending").lower()
                badge_cls, badge_lbl = ("sm-badge-live", "✅ Approved / Live") if stt == "approved" else (("sm-badge", "❌ Rejected") if stt == "rejected" else ("sm-badge-pend", "⏳ Pending"))
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1.3])
                    c1.markdown(f"<span class='sm-badge {badge_cls}'>{badge_lbl}</span><span class='sm-badge sm-badge-dark'>{html.escape(str(ms['item_type']))}</span>", unsafe_allow_html=True)
                    c1.markdown(f"### #{ms_id} {ms['title']}")
                    c1.caption(f"विषय: {ms['subject']} | कीमत: ₹{ms['price']} | अपलोड: {ms['created_at']}")
                    c2.markdown(f"<div style='text-align:right;margin-top:0.5rem;'><div style='font-size:0.75rem;color:#FFD700;'>कुल बिक्री</div><div style='font-size:1.5rem;font-weight:900;color:#FFFFFF;'>{int(ms['unlocks_count'] or 0)}</div></div>", unsafe_allow_html=True)
                    if stt == "rejected":
                        st.error(f"🚫 एडमिन द्वारा अस्वीकृत — कारण: **{ms.get('reject_reason') or 'नियमों के विरुद्ध'}**\n\n*(नीचे बटन से तुरंत हटाएं; देखने के बाद यह स्वतः भी हट जाती है।)*")
                        seen_rejected.append((ms_id, str(ms.get("cover_path") or "")))
                        if st.button("🗑️ फाइल डिलीट करें (हटाएं)", key=f"del_rej_{ms_id}", type="primary", use_container_width=True):
                            delete_user_script(ms_id, int(user["id"]), user["whatsapp"], str(ms.get("cover_path") or ""))
                            st.toast("🗑️ अस्वीकृत फाइल डिलीट हो गई!", icon="🗑️"); st.rerun()
                    elif st.session_state.del_confirm_sid != ms_id:
                        if st.button("🗑️ डिलीट करें", key=f"del_ask_{ms_id}", type="secondary"):
                            st.session_state.del_confirm_sid = ms_id; st.rerun()
                    else:
                        st.warning("क्या आप वाकई यह पुस्तक/स्क्रिप्ट हमेशा के लिए डिलीट करना चाहते हैं?")
                        dc1, dc2 = st.columns(2)
                        if dc1.button("✅ हाँ, डिलीट करें", key=f"del_yes_{ms_id}", type="primary", use_container_width=True):
                            delete_user_script(ms_id, int(user["id"]), user["whatsapp"], str(ms.get("cover_path") or ""))
                            st.session_state.del_confirm_sid = None; st.toast("🗑️ डिलीट हो गई!", icon="🗑️"); st.rerun()
                        if dc2.button("❌ रद्द करें", key=f"del_no_{ms_id}", type="secondary", use_container_width=True):
                            st.session_state.del_confirm_sid = None; st.rerun()
            if seen_rejected:
                with db_session() as c:
                    for rid, rcov in seen_rejected:
                        c.execute("DELETE FROM scripts WHERE id=? AND status='rejected'", (rid,)); delete_local_cover(rcov)
        with rt2:
            if not my_sales: st.info("अभी तक आपकी कोई सफल बिक्री नहीं हुई है।")
            else:
                rows_html = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#10B981;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in my_sales]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक का नाम</th><th>बिक्री कीमत</th><th>20% शुल्क</th><th>शुद्ध कमाई (80%)</th></tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>", unsafe_allow_html=True)

# =========================================================
# 5. WALLET
# =========================================================
elif pg == "👛 Wallet":
    if not user:
        st.markdown("## 🔵 Google से लॉगिन करें")
        st.info("अपना वॉलेट बैलेंस, खरीदारी, UPI सेटिंग और कमाई देखने के लिए Google से जुड़ें।")
        if st.button("🔵 Continue with Google", key="wal_g_login", type="primary", use_container_width=True): trigger_google_login()
    else:
        with db_session() as c:
            pend_row = c.execute("SELECT COALESCE(SUM(amount), 0) AS pamt FROM sm_withdrawals WHERE user_id=? AND status LIKE 'Pending%'", (int(user["id"]),)).fetchone()
            pend_wd_amt = int(pend_row["pamt"] or 0) if pend_row else 0
        st.markdown(f"""<div class="sm-wallet-box"><div style="font-size:0.85rem;color:#FFD700;">नमस्ते, <b style="color:#FFF;">{html.escape(user['name'])}</b> ({html.escape(user['email'] or '')})</div>
        <div style="font-size:2.1rem;font-weight:900;color:#FFFFFF;margin:0.2rem 0;">₹{user['wallet_balance']}</div>
        <div style="font-size:0.82rem;color:#FFD700;font-weight:700;">उपलब्ध Wallet Balance • Pending Withdrawal: ₹{pend_wd_amt}</div></div>""", unsafe_allow_html=True)
        if st.button("🚪 Logout", key="wal_g_logout"): st.logout()

        wt1, wt2, wt3, wt4 = st.tabs(["➕ Add Money", "💸 Withdraw (UPI)", "📜 Passbook", "🔗 Link Old Account"])
        with wt1:
            amt_add = st.number_input("Wallet में कितना ₹ जोड़ना है?", 10, 50000, 100, 50)
            qrb, _ = make_qr(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}")
            if qrb: st.image(qrb, width=160)
            st.markdown(f"**Admin UPI:** `{ADM_UPI}`")
            with st.form("add_m_f", clear_on_submit=True):
                utr_t = st.text_input("पेमेंट के बाद 12-अंकों का UTR डालें*")
                if st.form_submit_button("✅ Top-up सबमिट करें", type="primary"):
                    if not re.match(r"^\d{12}$", utr_t.strip()): st.error("⚠️ सही 12-अंकों का UTR डालें।")
                    else:
                        with db_session() as c: c.execute("INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,created_at) VALUES (?,?,?,'topup',?,?,?)", (user["id"], user["name"], user["whatsapp"], int(amt_add), utr_t.strip(), now_str()))
                        st.success("✅ Top-up अनुरोध भेज दिया गया!")
        with wt2:
            st.markdown("### 1️⃣ UPI ID और Withdrawal Password सेट करें")
            has_wd_pwd = bool(str(user.get("withdrawal_password") or "").strip())
            st.caption(f"सेव की गई UPI ID: `{user['upi_id'] or 'सेट नहीं'}` | सुरक्षा पासवर्ड: `{'✅ सेट है' if has_wd_pwd else '⚠️ सेट नहीं'}`")
            with st.form("set_upi_pwd_f", clear_on_submit=True):
                u_upi_in = st.text_input("आपकी UPI ID*", value=user["upi_id"] or "", placeholder="example@upi")
                u_wd_pwd = st.text_input("Set Withdrawal Password (सुरक्षा पासवर्ड/पिन)*", type="password", placeholder="कम से कम 4 अक्षर/अंक")
                if st.form_submit_button("💾 UPI और विड्रॉल पासवर्ड सेव करें", type="secondary", use_container_width=True):
                    if not u_upi_in.strip() or len(u_wd_pwd.strip()) < 4: st.error("⚠️ सही UPI ID और कम से कम 4 अक्षर/अंकों का पासवर्ड डालें।")
                    else:
                        with db_session() as c: c.execute("UPDATE sm_users SET upi_id=?, withdrawal_password=? WHERE id=?", (u_upi_in.strip(), hash_pwd(u_wd_pwd.strip()), int(user["id"])))
                        st.success("✅ आपकी UPI ID और Withdrawal Password सेव हो गए!"); st.rerun()
            st.write("---"); st.markdown("### 2️⃣ पैसे निकालें (Withdraw)")
            st.info("⏱️ **भुगतान समय: Up to 24 hours (24 घंटे के भीतर)** | न्यूनतम विड्रॉल राशि: **₹200**")
            bal_now = int(user["wallet_balance"] or 0)
            if not (user["upi_id"] and has_wd_pwd):
                st.warning("⚠️ पहले ऊपर अपनी **UPI ID** और **Set Withdrawal Password** सेव करें।")
            elif bal_now < MIN_WITHDRAW_AMT:
                st.error(f"⚠️ न्यूनतम विड्रॉल राशि ₹{MIN_WITHDRAW_AMT} है। (आपका बैलेंस: ₹{bal_now})")
                st.number_input("निकालने की राशि ₹*", min_value=MIN_WITHDRAW_AMT, max_value=MIN_WITHDRAW_AMT, value=MIN_WITHDRAW_AMT, disabled=True, key="wd_dis_amt")
                st.text_input("Withdrawal Password*", type="password", disabled=True, key="wd_dis_pwd")
                st.button("💸 Withdraw करें (Up to 24 hours)", disabled=True, use_container_width=True, key="wd_dis_btn")
            else:
                with st.form("wd_f", clear_on_submit=True):
                    w_amt = st.number_input("निकालने की राशि (₹)*", min_value=MIN_WITHDRAW_AMT, max_value=bal_now, value=MIN_WITHDRAW_AMT, step=10)
                    w_pwd_check = st.text_input("Withdrawal Password दर्ज करें*", type="password")
                    st.caption("⏱️ भुगतान समय: Up to 24 hours (24 घंटे के भीतर)")
                    if st.form_submit_button("💸 Withdraw रिक्वेस्ट सबमिट करें", type="primary", use_container_width=True):
                        if not verify_pwd(w_pwd_check.strip(), user["withdrawal_password"]):
                            st.error("❌ गलत विड्रॉल पासवर्ड")
                        else:
                            debited = False
                            with db_session() as c:
                                cur = c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (int(w_amt), int(user["id"]), int(w_amt)))
                                if cur.rowcount == 1:
                                    c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,created_at) VALUES (?,?,?,?,?,?,'Pending (Up to 24 hours)',?)", (int(user["id"]), user["name"], user["email"], user["whatsapp"], user["upi_id"], int(w_amt), now_str()))
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -int(w_amt), f"Withdrawal Pending ({user['upi_id']})", now_str()))
                                    debited = True
                            if debited:
                                st.success("✅ विड्रॉल रिक्वेस्ट दर्ज! स्टेटस: **Pending (Up to 24 hours)** — भुगतान समय: Up to 24 hours (24 घंटे के भीतर)"); time.sleep(1.5); st.rerun()
                            else: st.error("❌ अपर्याप्त बैलेंस।")
            with db_session() as c: my_wds = c.execute("SELECT * FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
            if my_wds:
                st.markdown("#### 📋 मेरी विड्रॉल रिक्वेस्ट")
                for wd in my_wds: st.write(f"• **#{wd['id']} ₹{wd['amount']}** (`{wd['upi_id']}`) — `{wd['status']}` ({wd['created_at']})")
        with wt3:
            with db_session() as c: ldg = c.execute("SELECT * FROM wallet_ledger WHERE user_id=? ORDER BY id DESC LIMIT 20", (user["id"],)).fetchall()
            if not ldg: st.info("अभी कोई लेन-देन नहीं है।")
            for x in ldg: st.write(f"• `{x['tx_type'].upper()}` **₹{x['amount']}** — {x['note']} ({x['created_at']})")
        with wt4:
            st.markdown("#### 🔗 पुराना WhatsApp अकाउंट मर्ज करें")
            st.caption("यदि आपका Google लॉगिन से पहले वाला WhatsApp अकाउंट था, तो उसका बैलेंस और किताबें यहाँ जोड़ें:")
            with st.form("merge_old_f", clear_on_submit=True):
                old_ph, old_pw = st.text_input("पुराना 10-अंकों का WhatsApp नंबर*"), st.text_input("पुराना पासवर्ड*", type="password")
                if st.form_submit_button("🔗 पुराना अकाउंट लिंक करें", type="primary"):
                    cw = clean_phone(old_ph)
                    if len(cw) != 10 or not old_pw.strip(): st.error("⚠️ सही 10 अंकों का नंबर और पासवर्ड डालें।")
                    else:
                        with db_session() as c:
                            old_u = c.execute("SELECT * FROM sm_users WHERE whatsapp=? AND id!=?", (cw, int(user["id"]))).fetchone()
                            if not old_u or not verify_pwd(old_pw, old_u["password_hash"]):
                                st.error("❌ पुराना नंबर या पासवर्ड गलत है (या पहले से मर्ज है)।")
                            else:
                                old_bal = int(old_u["wallet_balance"] or 0)
                                c.execute("UPDATE sm_users SET wallet_balance=wallet_balance+? WHERE id=?", (old_bal, int(user["id"])))
                                c.execute("UPDATE sm_users SET wallet_balance=0 WHERE id=?", (int(old_u["id"]),))
                                c.execute("UPDATE scripts SET seller_id=?, seller_whatsapp=? WHERE seller_id=?", (int(user["id"]), user["whatsapp"], int(old_u["id"])))
                                c.execute("UPDATE orders SET seller_id=? WHERE seller_id=?", (int(user["id"]), int(old_u["id"])))
                                c.execute("UPDATE orders SET buyer_id=? WHERE buyer_id=?", (int(user["id"]), int(old_u["id"])))
                                if old_bal > 0:
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(user["id"]), old_bal, f"Merged old account ({cw})", now_str()))
                                st.success(f"✅ पुराना अकाउंट जुड़ गया! ₹{old_bal} वॉलेट में ट्रांसफर हो गए।"); time.sleep(1.2); st.rerun()

# =========================================================
# 6. ADMIN PANEL (?admin=true)
# =========================================================
elif pg == "🛡️ Admin" and show_admin_tab:
    st.markdown("## 🛡️ Admin Control Panel")
    if not st.session_state.is_admin:
        sh = get_set("admin_pass_hash", "")
        with st.form("adm_l"):
            ap = st.text_input("Admin Password" + (" (पहली बार नया पासवर्ड सेट करें)" if not sh else ""), type="password")
            if st.form_submit_button("🔐 Admin Login", type="primary"):
                if not sh and len(ap.strip()) >= 6:
                    set_set("admin_pass_hash", hash_pwd(ap)); st.session_state.is_admin = True; st.session_state._adm_logged_out = False; set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7); st.rerun()
                elif sh and verify_pwd(ap, sh):
                    st.session_state.is_admin = True; st.session_state._adm_logged_out = False; set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7); st.rerun()
                else: st.error("❌ गलत पासवर्ड (कम से कम 6 अक्षर)।")
    else:
        if st.button("🚪 Admin Logout"):
            st.session_state.is_admin = False; st.session_state._adm_logged_out = True; remove_cookie_val("sm_adm"); st.rerun()
        at1, at2, at3, at4, at5, at6 = st.tabs(["🔔 Orders", "📝 Pending", "📚 Live Books", "💸 Withdrawals", "📊 कमीशन रिपोर्ट", "⚙️ Settings"])
        with db_session() as c:
            po = c.execute("SELECT * FROM orders WHERE payment_status='pending' ORDER BY id DESC").fetchall()
            ps = c.execute("SELECT * FROM scripts WHERE status='pending' ORDER BY id DESC").fetchall()
            live_s = c.execute("SELECT * FROM scripts WHERE status='approved' ORDER BY id DESC").fetchall()
            other_live = c.execute("SELECT id, full_content FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 120").fetchall()
            pwd_reqs = c.execute("SELECT * FROM sm_withdrawals WHERE status LIKE 'Pending%' ORDER BY id DESC").fetchall()
            ptop = c.execute("SELECT * FROM wallet_requests WHERE status='pending' AND req_type='topup' ORDER BY id DESC").fetchall()
            ao_all = c.execute("SELECT * FROM orders WHERE payment_status='approved' ORDER BY id DESC").fetchall()

        with at1:
            if not po: st.info("कोई पेंडिंग ऑर्डर नहीं।")
            for o in po:
                c1, c2 = st.columns([3, 1.2])
                c1.write(f"**#{o['id']} {o['script_title']}** (₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | UTR: `{o['utr_number']}`")
                if c2.button("✅ Approve", key=f"ao_{o['id']}", type="primary"): approve_order_db(int(o["id"])); st.rerun()
                if c2.button("❌ Reject", key=f"ro_{o['id']}"):
                    with db_session() as c: c.execute("UPDATE orders SET payment_status='rejected' WHERE id=?", (int(o["id"]),))
                    st.rerun()
        with at2:
            if not ps: st.info("कोई पेंडिंग Script/eBook नहीं।")
            for s in ps:
                sid_p = int(s["id"])
                with st.container(border=True):
                    sub_s = f" • {s['sub_category']}" if s.get("sub_category") else ""
                    st.write(f"**#{sid_p} {s['title']}** (`{s['item_type']}{sub_s}` | ₹{s['price']}) — {s['author']}")
                    _, det_warns, det_badge = check_copyright_and_quality(s["title"], s["preview"], s["full_content"], [r for r in other_live if int(r["id"]) != sid_p])
                    if det_warns: st.warning(f"🔍 **Copyright / Quality Detector:** {det_badge}")
                    else: st.success(f"🔍 **Copyright / Quality Detector:** {det_badge}")
                    render_cover(s)
                    st.text_area("कंटेंट जांचें:", s["full_content"][:600], height=90, key=f"apv_{sid_p}")
                    b1, b2 = st.columns(2)
                    if b1.button("✅ Live करें", key=f"as_{sid_p}", type="primary", use_container_width=True):
                        with db_session() as c: c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid_p,))
                        st.session_state.rejecting_sid = None; st.rerun()
                    if b2.button("❌ Reject", key=f"rs_{sid_p}", use_container_width=True):
                        st.session_state.rejecting_sid = sid_p; st.rerun()
                    if st.session_state.rejecting_sid == sid_p:
                        with st.form(f"rej_form_{sid_p}"):
                            r_drop, r_msg = st.selectbox("रिजेक्शन का कारण चुनें*", REJECT_REASONS, key=f"rdrop_{sid_p}"), st.text_input("कस्टम मैसेज (वैकल्पिक)", key=f"rmsg_{sid_p}")
                            rf1, rf2 = st.columns(2)
                            if rf1.form_submit_button("🚫 रिजेक्शन कन्फर्म करें", type="primary", use_container_width=True):
                                full_reason = r_drop + (f" — {r_msg.strip()}" if r_msg.strip() else "")
                                with db_session() as c: c.execute("UPDATE scripts SET status='rejected', reject_reason=? WHERE id=?", (full_reason, sid_p))
                                st.session_state.rejecting_sid = None; st.rerun()
                            if rf2.form_submit_button("रद्द करें", use_container_width=True):
                                st.session_state.rejecting_sid = None; st.rerun()
        with at3:
            st.markdown("### 📚 सभी लाइव (Live) पुस्तकें / स्क्रिप्ट्स")
            if not live_s: st.info("कोई लाइव आइटम नहीं है।")
            for ls in live_s:
                lsid = int(ls["id"])
                with st.container(border=True):
                    lc1, lc2 = st.columns([3, 1])
                    lc1.write(f"**#{lsid} {ls['title']}** (`{ls['item_type']}` | ₹{ls['price']}) — {ls['author']} | 🔓 {ls['unlocks_count']}")
                    if lc2.button("🗑️ Delete", key=f"adm_ldel_{lsid}", type="secondary", use_container_width=True):
                        delete_user_script(lsid, 0, "", str(ls.get("cover_path") or ""), is_admin_override=True); st.rerun()
        with at4:
            st.markdown("### 💸 Pending Withdrawal Requests")
            if not pwd_reqs: st.info("कोई पेंडिंग Withdrawal रिक्वेस्ट नहीं।")
            for w in pwd_reqs:
                wid = int(w["id"])
                with st.container(border=True):
                    st.write(f"**#{wid} ₹{w['amount']}** — **{w['user_name']}** (`{w['user_email'] or w['user_whatsapp']}`) | UPI: `{w['upi_id']}`")
                    wb1, wb2 = st.columns(2)
                    if wb1.button("✅ Approve / Paid", key=f"wd_ok_{wid}", type="primary", use_container_width=True):
                        with db_session() as c: c.execute("UPDATE sm_withdrawals SET status='Approved / Paid', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                        st.rerun()
                    if wb2.button("❌ Reject (रिफंड करें)", key=f"wd_rej_{wid}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            cur = c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                            if cur.rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=wallet_balance+? WHERE id=?", (int(w["amount"]), int(w["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(w["user_id"]), int(w["amount"]), f"Withdrawal Rejected Refund (#{wid})", now_str()))
                        st.rerun()
            if ptop:
                st.write("---"); st.markdown("### ➕ Pending Wallet Top-ups")
                for tp in ptop:
                    c1, c2 = st.columns([3, 1.2])
                    c1.write(f"**#{tp['id']} TOPUP** ₹{tp['amount']} | {tp['user_name']} | UTR: `{tp['upi_or_utr']}`")
                    if c2.button("✅ Approve", key=f"aw_{tp['id']}", type="primary"):
                        with db_session() as c:
                            cur = c.execute("UPDATE wallet_requests SET status='approved' WHERE id=? AND status='pending'", (int(tp["id"]),))
                            if cur.rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=wallet_balance+? WHERE id=?", (int(tp["amount"]), int(tp["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(tp["user_id"]), int(tp["amount"]), f"Wallet Top-up #{tp['id']}", now_str()))
                        st.rerun()
        with at5:
            st.markdown("### 📊 एडमिन कमीशन और 20%-80% बंटवारा डैशबोर्ड")
            tot_sales = sum(int(o["amount"] or 0) for o in ao_all)
            tot_adm = sum(int(o["admin_cut"] or o["commission_amount"] or 0) for o in ao_all)
            tot_sel = sum(int(o["seller_earning"] or 0) for o in ao_all)
            st.markdown(f"""<div class="sm-kpi-grid">
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">📦 कुल प्लेटफॉर्म बिक्री</div><div class="sm-kpi-val">₹{tot_sales}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ एडमिन (20%)</div><div class="sm-kpi-val" style="color:#FFD700;">₹{tot_adm}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">✍️ लेखक (80%)</div><div class="sm-kpi-val" style="color:#10B981;">₹{tot_sel}</div></div></div>""", unsafe_allow_html=True)
            if not ao_all: st.info("अभी तक कोई सफल ऑर्डर नहीं हुआ है।")
            else:
                adm_rows = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>{html.escape(str(o['buyer_name'] or ''))}</td><td>{html.escape(str(o['seller_name'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td style='color:#FFD700;font-weight:800;'>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#10B981;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in ao_all]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक</th><th>खरीदार</th><th>लेखक</th><th>राशि</th><th>एडमिन 20%</th><th>लेखक 80%</th></tr></thead><tbody>" + "".join(adm_rows) + "</tbody></table></div>", unsafe_allow_html=True)
        with at6:
            with st.form("adm_s_f"):
                nu, nc, rk, rs = st.text_input("Admin UPI*", ADM_UPI), st.number_input("Commission %", 0, 50, COMM_RATE), st.text_input("Razorpay Key ID", RZP_ID), st.text_input("Razorpay Key Secret", "", type="password")
                if st.form_submit_button("💾 Save", type="primary"):
                    set_set("admin_upi", nu.strip()); set_set("commission_rate", str(int(nc))); set_set("razorpay_key_id", rk.strip())
                    if rs.strip(): set_set("razorpay_key_secret", rs.strip())
                    st.success("✅ Saved!"); st.rerun()
# END OF app.py