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
PAGE_READ_SECONDS, CHARS_PER_PAGE = 180, 1200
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

now_ist = lambda: datetime.now(IST_TZ)
now_str = lambda: now_ist().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: now_ist().strftime("%d-%m-%Y")
today_iso = lambda: now_ist().strftime("%Y-%m-%d")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

def rget(row, key: str, default=""):
    if row is None:
        return default
    try:
        val = row[key]
        return default if val is None else val
    except (KeyError, IndexError, TypeError):
        return default

def fmt_wallet(u) -> str:
    rs = int(rget(u, "wallet_balance", 0) or 0)
    ps = int(rget(u, "wallet_paise", 0) or 0)
    total = rs + (ps / 100.0)
    return f"₹{int(total)}" if ps == 0 else f"₹{total:.2f}"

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
                    sq = not sq; out.append(ch)
                elif ch == "%" and params:
                    out.append("%%")
                elif ch == "?" and not sq:
                    out.append("%s")
                else:
                    out.append(ch)
            s = "".join(out)
            if s.lstrip().upper().startswith("INSERT OR IGNORE INTO "):
                s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", s, flags=re.I) + " ON CONFLICT DO NOTHING"
        self._c.execute(s, params) if params else self._c.execute(s)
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

@st.cache_data(ttl=120, show_spinner=False)
def get_all_settings() -> dict:
    with db_session() as c:
        out = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings").fetchall()}
        for r in c.execute("SELECT key, value FROM settings").fetchall():
            out[r["key"]] = r["value"]
        return out

def get_set(k: str, d: str = "") -> str:
    return get_all_settings().get(k, d)

def set_set(k: str, v: str, in_kdp_settings: bool = False):
    tbl = "settings" if in_kdp_settings else "app_settings"
    with db_session() as c:
        c.execute(f"INSERT INTO {tbl} (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    get_all_settings.clear()

@st.cache_data(ttl=120, show_spinner=False)
def get_approved_scripts_cached() -> list[dict]:
    with db_session() as c:
        rows = c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,category,price,preview,seller_whatsapp,status,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads,created_at FROM scripts WHERE status='approved' ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

@st.cache_data(ttl=120, show_spinner=False)
def get_script_by_id_cached(sid: int):
    with db_session() as c:
        r = c.execute("SELECT * FROM scripts WHERE id=? AND status='approved'", (int(sid),)).fetchone()
        return dict(r) if r else None

@st.cache_data(ttl=120, show_spinner=False)
def get_author_info_cached(aid: int) -> tuple[str, list[dict]]:
    with db_session() as c:
        au = c.execute("SELECT id, name FROM sm_users WHERE id=?", (int(aid),)).fetchone()
        rows = c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,price,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC", (int(aid),)).fetchall()
        items = [dict(r) for r in rows]
        aname = au["name"] if au else (items[0]["author"] if items else "अज्ञात लेखक")
        return aname, items

@st.cache_data(ttl=300, show_spinner=False)
def load_file(rel: str):
    if rel and not str(rel).startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f:
            return f.read()
    return None

def clear_script_caches():
    get_approved_scripts_cached.clear(); get_script_by_id_cached.clear(); get_author_info_cached.clear()

@st.cache_resource(show_spinner=False)
def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', withdrawal_password TEXT DEFAULT '', password_hash TEXT NOT NULL, wallet_balance INTEGER DEFAULT 0, wallet_paise INTEGER DEFAULT 0, sub_expires_at TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Script', sub_category TEXT DEFAULT '', subject TEXT DEFAULT 'माइक्रो-ड्रामा', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', is_enrolled_sub INTEGER DEFAULT 0, sub_page_reads INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Script', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, seller_earning INTEGER NOT NULL, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS subscription_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, amount INTEGER NOT NULL, payment_method TEXT NOT NULL DEFAULT 'upi', utr_number TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'pending', days INTEGER NOT NULL DEFAULT 30, created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS page_reads (id INTEGER PRIMARY KEY AUTOINCREMENT, reader_id INTEGER NOT NULL, script_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, page_no INTEGER NOT NULL, duration_sec INTEGER NOT NULL, rate_paise INTEGER NOT NULL, read_date TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, req_type TEXT NOT NULL, amount INTEGER NOT NULL, upi_or_utr TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Up to 24 hours)', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)")
        _add_cols(c, "sm_users", [("withdrawal_password", "TEXT DEFAULT ''"), ("wallet_paise", "INTEGER DEFAULT 0"), ("sub_expires_at", "TEXT DEFAULT ''")])
        _add_cols(c, "scripts", [("item_type", "TEXT DEFAULT 'Script'"), ("sub_category", "TEXT DEFAULT ''"), ("subject", "TEXT DEFAULT 'माइक्रो-ड्रामा'"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_path", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''"), ("is_enrolled_sub", "INTEGER DEFAULT 0"), ("sub_page_reads", "INTEGER DEFAULT 0")])
        _add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Script'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'upi'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0")])
        c.execute("UPDATE orders SET commission_rate=20 WHERE commission_rate IS NULL")
        c.execute("UPDATE orders SET admin_cut=commission_amount WHERE (admin_cut IS NULL OR admin_cut=0) AND commission_amount>0")
        if not c.execute("SELECT value FROM app_settings WHERE key='init_v2'").fetchone():
            for k, v in [("init_v2", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"), ("commission_rate", "20"), ("admin_pass_hash", ""), ("razorpay_key_id", ""), ("razorpay_key_secret", "")]:
                c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        for k, v in [("subscription_price", "199"), ("per_page_rate", "0.30")]:
            c.execute("INSERT OR IGNORE INTO settings (key,value) VALUES (?,?)", (k, v))
    return True

def get_sub_price() -> int:
    try: return max(10, int(float(get_set("subscription_price", "199"))))
    except Exception: return 199

def get_per_page_rate() -> float:
    try: return max(0.01, float(get_set("per_page_rate", "0.30")))
    except Exception: return 0.30

def has_active_sub(u) -> tuple[bool, str]:
    exp_s = str(rget(u, "sub_expires_at", "")).strip()
    if not exp_s: return False, ""
    try:
        exp_dt = datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
        if exp_dt > now_ist(): return True, exp_dt.strftime("%d-%m-%Y %I:%M %p")
    except Exception: pass
    return False, ""

def activate_user_subscription(c: DualConn, uid: int, days: int = 30) -> str:
    row = c.execute("SELECT sub_expires_at FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    base = now_ist()
    if row and str(row["sub_expires_at"] or "").strip():
        try:
            old_dt = datetime.strptime(row["sub_expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
            if old_dt > base: base = old_dt
        except Exception: pass
    new_exp = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE sm_users SET sub_expires_at=? WHERE id=?", (new_exp, int(uid)))
    return new_exp

def split_content_pages(text: str, max_chars: int = CHARS_PER_PAGE) -> list[str]:
    clean = str(text or "").strip()
    if not clean: return [""]
    pages, cur = [], ""
    for p in clean.split("\n"):
        if len(cur) + len(p) + 1 <= max_chars:
            cur = f"{cur}\n{p}".strip() if cur else p
        else:
            if cur: pages.append(cur); cur = ""
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars); cut = cut if cut > max_chars // 2 else max_chars
                pages.append(p[:cut].strip()); p = p[cut:].strip()
            cur = p
    if cur: pages.append(cur)
    return pages or [clean]

def credit_page_read_earning(reader_id: int, script_id: int, seller_id: int, script_title: str, page_no: int, elapsed_sec: int, rate_rs: float) -> tuple[bool, str]:
    if elapsed_sec < PAGE_READ_SECONDS:
        return False, f"⏳ अभी {elapsed_sec} सेकंड हुए हैं। कृपया कम से कम 3 मिनट ({PAGE_READ_SECONDS} सेकंड) पढ़ें।"
    if int(reader_id) == int(seller_id):
        return False, "ℹ️ लेखक के स्वयं के पढ़ने पर कमाई नहीं जुड़ती।"
    rate_paise = max(1, int(round(float(rate_rs) * 100)))
    rdate = today_iso()
    with db_session() as c:
        if c.execute("SELECT id FROM page_reads WHERE reader_id=? AND script_id=? AND page_no=? AND read_date=?", (int(reader_id), int(script_id), int(page_no), rdate)).fetchone():
            return False, "✅ आज इस पेज का रीड व्यू पहले ही गिना जा चुका है।"
        c.execute("INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,rate_paise,read_date,created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (int(reader_id), int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rate_paise, rdate, now_str()))
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
        sel = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(seller_id),)).fetchone()
        if sel:
            tot_paise = int(rget(sel, "wallet_paise", 0) or 0) + rate_paise
            add_rs, rem_ps = tot_paise // 100, tot_paise % 100
            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+?, wallet_paise=? WHERE id=?", (add_rs, rem_ps, int(seller_id)))
            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)",
                      (int(seller_id), add_rs, f"KDP Read (+₹{rate_paise/100:.2f} | +{rem_ps}p): {script_title[:22]} P.{page_no}", now_str()))
    clear_script_caches()
    return True, f"🎉 3 मिनट पूरे! 1 पेज व्यू गिना गया (लेखक को ₹{rate_paise/100:.2f} जुड़े)।"

def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    return set(words) if len(words) < n else {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_and_quality(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, list[str], str]:
    all_txt, words = f"{title}\n{preview}\n{full_text}".lower(), re.findall(r"\w+", full_text.lower())
    uniq_words, warnings = set(words), []
    if len(words) < 12 or len(uniq_words) < 8:
        return True, ["❌ जानकारी बहुत कम या स्पैम लग रही है (कम से कम 12 सही शब्द लिखें)।"], "Spam / Low Info"
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18:
        return True, ["❌ टेक्स्ट में एक ही शब्द बार-बार दोहराया गया है (Spam Detected)।"], "Repetitive Spam"
    for pat, msg in [
        (r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह (© / ISBN / All Rights Reserved) मिला"),
        (r"pocket\s*fm|kukufm|kuku\s*fm|pratlipi|wattpad|scribd|pdfdrive|oceanofpdf", "दूसरे प्लेटफॉर्म का नाम मिला"),
        (r"https?://|www\.|t\.me/|telegram\.me", "बाहरी वेबसाइट या Telegram लिंक मिला"),
    ]:
        if re.search(pat, all_txt, flags=re.I): warnings.append(msg)
    max_sim, match_id = 0, None
    if existing_rows:
        s_new = _shingles(full_text, 4)
        if s_new:
            for er in existing_rows:
                s_old = _shingles(er["full_content"], 4)
                if s_old:
                    sim = int(round(100 * len(s_new & s_old) / max(1, min(len(s_new), len(s_old)))))
                    if sim > max_sim: max_sim, match_id = sim, int(er["id"])
    if max_sim >= 70:
        return True, [f"🚫 कॉपीराइट ब्लॉक: यह कंटेंट पहले से मौजूद पोस्ट #{match_id} से {max_sim}% मिलता-जुलता है!"], f"Blocked ({max_sim}% match)"
    if max_sim >= 35: warnings.append(f"पोस्ट #{match_id} से {max_sim}% समानता मिली")
    return (False, warnings, "⚠️ " + " | ".join(warnings)) if warnings else (False, [], "✅ Safe / Original (0% कॉपीराइट मैच)")

def _sign_secret() -> str:
    sec = get_set("cookie_secret", "")
    if not sec: sec = secrets.token_hex(32); set_set("cookie_secret", sec)
    return sec

def make_auth_token(sub: str, days: int = 7) -> str:
    exp = int(time.time()) + days * 86400; msg = f"{sub}:{exp}"
    return f"{msg}:{hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()}"

def verify_auth_token(token: str, expected_prefix: str = "") -> str:
    try:
        sub, exp_s, sig = str(token).split(":", 2)
        if int(exp_s) < int(time.time()) or (expected_prefix and not sub.startswith(expected_prefix)): return ""
        return sub if hmac.compare_digest(sig, hmac.new(_sign_secret().encode(), f"{sub}:{exp_s}".encode(), hashlib.sha256).hexdigest()) else ""
    except Exception: return ""

def trigger_google_login():
    try: st.login()
    except Exception as e: st.error(f"⚠️ Google Login त्रुटि: {e}")

def get_or_create_google_user():
    u_obj = getattr(st, "user", None)
    if not (u_obj and getattr(u_obj, "is_logged_in", False)): return None, ""
    g_email = str(getattr(u_obj, "email", "") or "").strip().lower()
    if not g_email: return None, "Google से ईमेल प्राप्त नहीं हुआ।"
    g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
    with db_session() as c:
        row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
        if row: return dict(row), ""
        if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT:
            return None, "नए रजिस्ट्रेशन अस्थायी रूप से बंद हैं।"
        ph_key = f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}"
        nid = db_insert(c, "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,'','',?,0,0,'',?)", (g_name, ph_key, g_email, hash_pwd(secrets.token_hex(16)), now_str()))
        return dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone()), ""

def make_upi_uri(upi: str, amt: int, note: str) -> str:
    return f"upi://pay?pa={urllib.parse.quote(str(upi).strip())}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"

@st.cache_data(ttl=300, show_spinner=False)
def make_qr_cached(upi: str, amt: int, note: str):
    uri = make_upi_uri(upi, amt, note)
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def render_direct_upi_button(upi: str, amt: int, note: str, key_id: str):
    uri = make_upi_uri(upi, int(amt), note)
    st.markdown(
        f"""<a id="upi_btn_{html.escape(key_id, quote=True)}" href="{html.escape(uri, quote=True)}" style="display:block;width:100%;text-align:center;background:linear-gradient(135deg,#5f259f,#7c3aed);color:#FFFFFF;font-weight:900;font-size:0.98rem;padding:0.72rem 0.9rem;border-radius:10px;text-decoration:none;border:2px solid #FFD700;margin:0.45rem 0 0.6rem 0;box-shadow:0 4px 14px rgba(124,58,237,0.45);">
        📲 PhonePe / UPI ऐप से सीधे ₹{int(amt)} पेमेंट करें ➡️</a>""",
        unsafe_allow_html=True,
    )

def rzp_link(amt: int, desc: str, name: str, phone: str, ref_id: str, kid: str, ksec: str):
    if not (kid and ksec): return False, "Razorpay Keys सेट नहीं हैं।"
    pl = {"amount": int(amt) * 100, "currency": "INR", "description": desc[:150], "reference_id": ref_id[:40], "customer": {"name": name[:60], "contact": f"+91{clean_phone(phone) or '9999999999'}"}}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request("https://api.razorpay.com/v1/payment_links", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r: return True, json.loads(r.read().decode())
    except Exception as e: return False, str(e)

def rzp_check(plink_id: str, kid: str, ksec: str):
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(f"https://api.razorpay.com/v1/payment_links/{plink_id}", headers={"Authorization": f"Basic {auth}"})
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
        c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(o["seller_earning"]), int(o["seller_id"])))
        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:30]} (#{oid})", now_str()))
    clear_script_caches()
    return code

def delete_local_cover(rel: str):
    if rel and not rel.startswith(("data:image/", "http://", "https://")):
        p = os.path.join(UPLOAD_DIR, rel)
        if os.path.isfile(p):
            try: os.remove(p)
            except Exception: pass

def delete_user_script(sid: int, uid: int, u_wh: str, cov_path: str = "", is_admin_override: bool = False):
    with db_session() as c:
        if is_admin_override: c.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
        else: c.execute("DELETE FROM scripts WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(sid), int(uid), str(u_wh)))
    delete_local_cover(str(cov_path or "")); clear_script_caches()

def is_item_owner(item, u) -> bool:
    if not u: return False
    return int(rget(item, "seller_id", 0)) == int(u["id"]) or (str(rget(item, "seller_whatsapp", "")) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_"))

def render_three_dot_menu(item, u, key_prefix: str, state_key: str):
    sid = int(item["id"])
    st.markdown('<div style="background:#151515;border:1px solid #E50914;border-radius:10px;padding:0.65rem 0.75rem;margin-bottom:0.55rem;">', unsafe_allow_html=True)
    st.caption(f"⚙️ पोस्ट मैनेज करें: #{sid} — {str(item['title'])[:45]}")
    ec1, ec2 = st.columns([1.4, 1])
    new_pr = ec1.number_input("नई कीमत (₹)", 10, 50000, int(item["price"] or 99), 10, key=f"{key_prefix}_epr_{sid}")
    if ec2.button("💾 कीमत बदलें", key=f"{key_prefix}_esav_{sid}", type="secondary", use_container_width=True):
        with db_session() as c: c.execute("UPDATE scripts SET price=? WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(new_pr), sid, int(u["id"]), u["whatsapp"]))
        clear_script_caches(); st.session_state[state_key] = None; st.toast("✅ कीमत अपडेट हो गई!", icon="✅"); st.rerun()
    is_enr = int(rget(item, "is_enrolled_sub", 0) or 0) == 1
    if st.button(("🚫 Subscription से हटाएं" if is_enr else "🎟️ Enroll in Subscription करें"), key=f"{key_prefix}_esub_{sid}", type="secondary", use_container_width=True):
        with db_session() as c: c.execute("UPDATE scripts SET is_enrolled_sub=? WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (0 if is_enr else 1, sid, int(u["id"]), u["whatsapp"]))
        clear_script_caches(); st.session_state[state_key] = None; st.toast("✅ Subscription स्थिति बदली गई!", icon="✅"); st.rerun()
    dc1, dc2 = st.columns(2)
    if dc1.button("🗑️ हाँ, डिलीट करें", key=f"{key_prefix}_del_{sid}", type="primary", use_container_width=True):
        delete_user_script(sid, int(u["id"]), u["whatsapp"], str(rget(item, "cover_path", "")))
        st.session_state[state_key] = None; st.toast("🗑️ पोस्ट डिलीट हो गई!", icon="🗑️"); st.rerun()
    if dc2.button("✖️ बंद करें", key=f"{key_prefix}_cls_{sid}", type="secondary", use_container_width=True):
        st.session_state[state_key] = None; st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)

def compress_cover_b64(raw_bytes: bytes, max_bytes: int = MAX_COVER_BYTES) -> str:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (18, 18, 18)); rgba = img.convert("RGBA"); bg.paste(rgba, mask=rgba.split()[3]); img = bg
    else: img = img.convert("RGB")
    img.thumbnail((600, 800)); best = None
    for _ in range(5):
        for q in (82, 70, 58, 46, 35, 25):
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=q, optimize=True); data = buf.getvalue(); best = data
            if len(data) <= max_bytes: return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        img = img.resize((max(120, int(img.width * 0.75)), max(160, int(img.height * 0.75))))
    return "data:image/jpeg;base64," + base64.b64encode(best).decode("ascii")

def extract_docx_text(raw_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(raw_bytes))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            rt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if rt: parts.append(rt)
    return "\n\n".join(parts)

def render_cover(item):
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" alt="Cover" style="width:195px;height:255px;object-fit:cover;border-radius:10px;border:1.5px solid #E50914;"></div>', unsafe_allow_html=True); return
    old_bytes = load_file(cov)
    if old_bytes: st.image(old_bytes, width=210); return
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#1f1c2c", "#524a7a", "#E50914"))
    t, sub, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "subject", ""))), html.escape(str(rget(item, "author", "")))
    itype = "📘 eBook" if rget(item, "item_type", "") == "eBook" else "🎬 Script"
    st.markdown(f"""<div style="width:215px;min-height:275px;background:linear-gradient(155deg,{bg1},{bg2});border:2px solid {accent};border-left:10px solid {accent};border-radius:12px;padding:1.05rem 1rem;margin:0.5rem 0 0.85rem 0;display:flex;flex-direction:column;justify-content:space-between;box-shadow:0 8px 24px rgba(0,0,0,0.65);"><div><div style="font-size:0.72rem;font-weight:800;color:#FFD700;">{itype}</div><div style="font-size:0.78rem;color:#F0F0F0;background:rgba(0,0,0,0.35);display:inline-block;padding:0.15rem 0.5rem;border-radius:5px;margin-top:0.3rem;">{sub}</div></div><div style="font-size:1.2rem;font-weight:900;color:#FFFFFF;line-height:1.3;margin:1rem 0;word-wrap:break-word;">{t}</div><div style="border-top:1px solid rgba(255,255,255,0.25);padding-top:0.5rem;font-size:0.82rem;font-weight:700;color:#F5F5F5;">✍️ {auth}</div></div>""", unsafe_allow_html=True)

def render_yt_list_card(item):
    cov = str(rget(item, "cover_path", "")).strip()
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#1f1c2c", "#524a7a", "#E50914"))
    t, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "author", "")))
    sub_lbl = str(rget(item, "sub_category", "")) if rget(item, "item_type", "") == "Script" else ""
    cat_txt, itype_icon = html.escape(sub_lbl or str(rget(item, "subject", ""))), ("📘" if rget(item, "item_type", "") == "eBook" else "🎬")
    sub_badge = '<span class="sm-subfree-badge">🎟️ Subscription Free</span>' if int(rget(item, "is_enrolled_sub", 0) or 0) == 1 else ""
    if cov.startswith(("data:image/", "http://", "https://")):
        thumb = f'<img src="{html.escape(cov, quote=True)}" alt="Thumb" style="width:115px;height:68px;object-fit:cover;border-radius:8px;border:1px solid #E50914;display:block;">'
    else:
        ob = load_file(cov)
        if ob: thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" alt="Thumb" style="width:115px;height:68px;object-fit:cover;border-radius:8px;border:1px solid #E50914;display:block;">'
        else: thumb = f'<div style="width:115px;height:68px;border-radius:8px;background:linear-gradient(135deg,{bg1},{bg2});border:1px solid {accent};padding:5px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;"><div style="font-size:0.65rem;color:#FFD700;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(rget(item, "subject", "")))}</div><div style="font-size:0.72rem;color:#FFFFFF;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
    st.markdown(f"""<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div><div class="sm-yt-meta"><div class="sm-yt-title">{t}</div><div class="sm-yt-sub">{cat_txt} • ✍️ {auth}</div><div class="sm-yt-price">₹{int(rget(item, 'price', 0) or 0)} <span class="sm-yt-unlock">• 🔓 {int(rget(item, 'unlocks_count', 0) or 0)}</span> {sub_badge}</div></div></div>""", unsafe_allow_html=True)

def _popup_inner_body(nid: int):
    st.markdown(f"""<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;"><div style="font-size:2.8rem;line-height:1.1;margin-bottom:0.45rem;">✅</div><div style="font-size:1.12rem;font-weight:900;color:#FFD700;margin-bottom:0.5rem;">सबमिट सफल! (#{nid})</div><div style="font-size:0.9rem;line-height:1.45;color:#FFFFFF;">आपकी पुस्तक/स्क्रिप्ट <b>Pending</b> में भेज दी गई है। एडमिन अप्रूव करने के बाद यह लाइव हो जाएगी।</div></div>""", unsafe_allow_html=True)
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

APP_CSS = """<style>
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
.sm-subfree-badge { display: inline-block; background: #0D5C3E; color: #FFFFFF; border: 1px solid #10B981; border-radius: 5px; padding: 0.08rem 0.42rem; font-size: 0.68rem; font-weight: 800; margin-left: 0.35rem; vertical-align: middle; }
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
.sm-reader-box { background: #111111; border: 1.5px solid #2C2C2C; border-radius: 12px; padding: 1rem 1.05rem; line-height: 1.75; font-size: 1rem; color: #F5F5F5; white-space: pre-wrap; margin: 0.5rem 0; }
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
[data-testid="stHorizontalBlock"]:has([class*="st-key-nav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 90px !important; flex: 1 1 15% !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-nav_"]) button { padding: 0.32rem 0.35rem !important; min-height: 2.2rem !important; font-size: 0.8rem !important; }
</style>"""