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

MAX_USERS_LIMIT = 10000
MAX_DOCX_BYTES = 1024 * 1024
MAX_CONTENT_WORDS = 50000
MAX_COVER_BYTES = 50 * 1024        # 50 KB
MAX_SCREENSHOT_BYTES = 80 * 1024   # 80 KB
MIN_DP_BYTES = 1024                # 1 KB
MAX_DP_BYTES = 3 * 1024            # 3 KB
MAX_DAILY_POSTS = 3                # प्रति दिन अधिकतम 3 नई पोस्ट
MAX_MONTHLY_EDITS = 2              # प्रति माह अधिकतम 2 एडिट
COMM_RATE = 20
MIN_WITHDRAW_AMT = 200
PAGE_READ_SECONDS = 180
CHARS_PER_PAGE = 1200
IST_TZ = timezone(timedelta(hours=5, minutes=30))

SUBJECTS = [
    "माइक्रो-ड्रामा",
    "रील्स व शॉर्ट्स",
    "यूट्यूब वीडियो",
    "कहानी / नॉवेल",
    "एजुकेशन / गाइड",
    "मोटिवेशन / बिजनेस",
    "सस्पेंस / थ्रिलर",
]
SCRIPT_SUBCATS = [
    "वीडियो स्क्रिप्ट",
    "ऑडियो स्क्रिप्ट",
    "माइक्रो-ड्रामा",
    "यूट्यूब वीडियो",
    "रील्स व शॉर्ट्स",
]
MENU_CATEGORIES = [
    "सभी आइटम",
    "सभी ई-बुक्स",
    "सभी स्क्रिप्ट्स",
    "वीडियो स्क्रिप्ट",
    "ऑडियो स्क्रिप्ट",
    "माइक्रो-ड्रामा",
    "यूट्यूब वीडियो",
    "रील्स व शॉर्ट्स",
    "कहानी / नॉवेल",
    "एजुकेशन / गाइड",
    "मोटिवेशन / बिजनेस",
    "सस्पेंस / थ्रिलर",
]
REJECT_REASONS = ["कॉपीराइट कंटेंट", "अधूरी जानकारी", "कवर फोटो सही नहीं है", "अन्य"]
COVER_THEMES = {
    "माइक्रो-ड्रामा": ("#2C0B0E", "#6E1423", "#D4AF37"),
    "रील्स व शॉर्ट्स": ("#1E0B2E", "#4D176E", "#F5B942"),
    "यूट्यूब वीडियो": ("#2E0E0B", "#7A1E14", "#E11D48"),
    "कहानी / नॉवेल": ("#0B192E", "#153863", "#D4AF37"),
    "एजुकेशन / गाइड": ("#08241C", "#0F4D3C", "#F5B942"),
    "मोटिवेशन / बिजनेस": ("#241A06", "#5E430A", "#D4AF37"),
    "सस्पेंस / थ्रिलर": ("#11151F", "#262F42", "#E11D48"),
}

now_ist = lambda: datetime.now(IST_TZ)
now_str = lambda: now_ist().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: now_ist().strftime("%d-%m-%Y")
today_iso = lambda: now_ist().strftime("%Y-%m-%d")
cur_month_str = lambda: now_ist().strftime("%Y-%m")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

# =========================================================
# PREMIUM SVG LOGOS (Royal Gold & Crimson)
# =========================================================
SVG_ICONS = {
    "brand": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#F5B942"/><stop offset="100%" stop-color="#D4AF37"/></linearGradient></defs><rect x="4" y="8" width="56" height="48" rx="12" fill="#151A23" stroke="url(#g1)" stroke-width="3"/><path d="M18 22h20l6 6v16H18z" fill="#0B0E14" stroke="#F5B942" stroke-width="2.5"/><path d="M24 30h14M24 36h10" stroke="#E11D48" stroke-width="3" stroke-linecap="round"/><circle cx="48" cy="18" r="7" fill="#E11D48" stroke="#F5B942" stroke-width="2"/></svg>',
    "crown": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="cg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#FFE082"/><stop offset="50%" stop-color="#F5B942"/><stop offset="100%" stop-color="#B8860B"/></linearGradient></defs><path d="M8 46L12 18L24 30L32 12L40 30L52 18L56 46Z" fill="url(#cg)" stroke="#FFF3C4" stroke-width="2" stroke-linejoin="round"/><rect x="10" y="48" width="44" height="7" rx="3" fill="#D4AF37" stroke="#FFF3C4" stroke-width="1.5"/><circle cx="32" cy="11" r="4" fill="#E11D48" stroke="#FFF" stroke-width="1.2"/><circle cx="11" cy="17" r="3" fill="#E11D48"/><circle cx="53" cy="17" r="3" fill="#E11D48"/></svg>',
    "ebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M12 12h18c4 0 6 2 6 6v34c-2-2-5-3-8-3H12z" fill="#151A23" stroke="#F5B942" stroke-width="3"/><path d="M52 12H34c-4 0-6 2-6 6v34c2-2 5-3 8-3h16z" fill="#1F2735" stroke="#D4AF37" stroke-width="3"/><path d="M18 22h10M18 30h10M38 22h8M38 30h8" stroke="#E11D48" stroke-width="3" stroke-linecap="round"/></svg>',
    "script": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="20" width="44" height="32" rx="6" fill="#151A23" stroke="#F5B942" stroke-width="3"/><path d="M10 20l4-10h36l4 10z" fill="#E11D48" stroke="#F5B942" stroke-width="2.5"/><path d="M20 10l4 10M32 10l4 10M44 10l4 10" stroke="#FFF" stroke-width="2.5"/><polygon points="27,29 27,43 40,36" fill="#F5B942"/></svg>',
    "wallet": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="16" width="48" height="34" rx="8" fill="#151A23" stroke="#F5B942" stroke-width="3"/><path d="M14 16l6-6h28l2 6" fill="#E11D48" stroke="#F5B942" stroke-width="2"/><rect x="38" y="27" width="18" height="12" rx="4" fill="#D4AF37"/><circle cx="44" cy="33" r="2.5" fill="#0B0E14"/></svg>',
    "reports": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="10" width="48" height="44" rx="8" fill="#151A23" stroke="#F5B942" stroke-width="3"/><rect x="17" y="34" width="7" height="12" rx="2" fill="#D4AF37"/><rect x="28" y="24" width="7" height="22" rx="2" fill="#F5B942"/><rect x="39" y="17" width="7" height="29" rx="2" fill="#E11D48"/></svg>',
    "refer": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="24" cy="24" r="9" fill="#F5B942"/><path d="M10 48c0-8 6-13 14-13s14 5 14 13" fill="#151A23" stroke="#F5B942" stroke-width="3"/><circle cx="45" cy="22" r="7" fill="#E11D48" stroke="#F5B942" stroke-width="2"/><path d="M36 46c1-6 5-10 11-10s10 4 10 10" fill="none" stroke="#E11D48" stroke-width="3" stroke-linecap="round"/></svg>',
    "profile": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="26" fill="#151A23" stroke="#F5B942" stroke-width="3"/><circle cx="32" cy="24" r="9" fill="#F5B942"/><path d="M16 50c3-9 9-13 16-13s13 4 16 13" fill="#E11D48"/></svg>',
    "follow": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="25" fill="#151A23" stroke="#F5B942" stroke-width="3"/><path d="M32 46s-14-9-14-19a8 8 0 0114-5 8 8 0 0114 5c0 10-14 19-14 19z" fill="#E11D48" stroke="#F5B942" stroke-width="2"/></svg>',
    "telegram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="tg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38BDF8"/><stop offset="100%" stop-color="#0284C7"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#tg)" stroke="#F5B942" stroke-width="3"/><path d="M47 19L15 31.5l10 3.6 3.8 11.9 5.9-6.1 9.5 7.1z" fill="#FFFFFF"/><path d="M25 35.1l17-12.5-13.2 15.1-.9 7.8z" fill="#CBD5E1"/></svg>',
    "instagram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="ig" x1="0" y1="1" x2="1" y2="0"><stop offset="0%" stop-color="#F59E0B"/><stop offset="50%" stop-color="#E11D48"/><stop offset="100%" stop-color="#7C3AED"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#ig)" stroke="#F5B942" stroke-width="3"/><rect x="17" y="17" width="30" height="30" rx="8" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="32" cy="32" r="7" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="41" cy="23" r="2.2" fill="#FFFFFF"/></svg>',
    "facebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="fb" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#3B82F6"/><stop offset="100%" stop-color="#1D4ED8"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#fb)" stroke="#F5B942" stroke-width="3"/><path d="M36 52V35h6l1-7h-7v-4c0-2 1-4 4-4h3v-6h-5c-6 0-9 4-9 10v4h-5v7h5v17z" fill="#FFFFFF"/></svg>',
}

def svg_img_tag(name: str, size: int = 36) -> str:
    raw = SVG_ICONS.get(name, SVG_ICONS["brand"])
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f'<img src="data:image/svg+xml;base64,{b64}" width="{size}" height="{size}" style="vertical-align:middle;display:inline-block;filter:drop-shadow(0 2px 6px rgba(212,175,55,0.45));"/>'

def render_header_logo_html() -> str:
    return (
        f'<div style="display:flex;align-items:center;justify-content:center;gap:7px;padding:2px 0;">'
        f'{svg_img_tag("brand", 32)}'
        f'<div style="line-height:1.05;text-align:left;">'
        f'<div style="font-size:1.12rem;font-weight:900;letter-spacing:0.8px;color:#FFFFFF;">SCRIPT <span style="color:#F5B942;">MANDI</span></div>'
        f'<div style="font-size:0.62rem;color:#D4AF37;font-weight:700;">ROYAL MARKETPLACE</div>'
        f'</div></div>'
    )

def render_glossy_social_html(tg_url: str, ig_url: str, fb_url: str) -> str:
    cards = []
    for key, label, url in (
        ("telegram", "Telegram", tg_url),
        ("instagram", "Instagram", ig_url),
        ("facebook", "Facebook", fb_url),
    ):
        clean_u = str(url or "").strip()
        if clean_u and not clean_u.startswith(("http://", "https://")):
            clean_u = "https://" + clean_u
        href = html.escape(clean_u, quote=True) if clean_u else "#"
        target = 'target="_blank" rel="noopener"' if clean_u else ""
        status = "जुड़ें ➡️" if clean_u else "जल्द आ रहा है"
        cards.append(
            f'<a href="{href}" {target} style="flex:1 1 110px;text-decoration:none;background:linear-gradient(145deg,#1A202C,#11151E);'
            f'border:1.5px solid #D4AF37;border-radius:16px;padding:0.9rem 0.5rem;text-align:center;'
            f'box-shadow:0 6px 18px rgba(0,0,0,0.55), inset 0 1px 0 rgba(255,255,255,0.12);">'
            f'<div style="margin-bottom:0.45rem;">{svg_img_tag(key, 58)}</div>'
            f'<div style="font-size:0.92rem;font-weight:900;color:#FFFFFF;">{label}</div>'
            f'<div style="font-size:0.74rem;font-weight:700;color:#F5B942;margin-top:2px;">{status}</div></a>'
        )
    return f'<div style="display:flex;gap:0.7rem;flex-wrap:wrap;margin:0.6rem 0 1rem 0;">{"".join(cards)}</div>'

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
        self._c.execute(s, params) if params else self._c.execute(s)
        self.rowcount = self._c.rowcount
        if not self._pg:
            self.lastrowid = self._c.lastrowid
        return self

    def fetchone(self):
        return self._c.fetchone()

    def fetchall(self):
        return self._c.fetchall()

class DualConn:
    def __init__(self, raw, pg):
        self._r, self._pg = raw, pg

    def execute(self, sql, params=()):
        cur = self._r.cursor(cursor_factory=psycopg2.extras.RealDictCursor) if self._pg else self._r.cursor()
        return DualCur(cur, self._pg).execute(sql, params)

@contextmanager
def db_session():
    if is_pg():
        raw = psycopg2.connect(PG_URL, connect_timeout=10)
        dc = DualConn(raw, True)
    else:
        raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15)
        raw.row_factory = sqlite3.Row
        dc = DualConn(raw, False)
    try:
        yield dc
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()

def db_insert(c: DualConn, sql: str, params=()) -> int:
    if c._pg:
        return int(c.execute(sql.rstrip(";") + " RETURNING id", params).fetchone()["id"])
    return int(c.execute(sql, params).lastrowid)

def _add_cols(c: DualConn, tbl: str, cols: list[tuple[str, str]]):
    ex = (
        {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()}
        if c._pg
        else {r["name"] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
    )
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
        rows = c.execute(
            "SELECT id,seller_id,item_type,sub_category,subject,title,author,category,price,preview,seller_whatsapp,status,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads,edit_month,monthly_edits,created_at FROM scripts WHERE status='approved' ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

@st.cache_data(ttl=120, show_spinner=False)
def get_script_by_id_cached(sid: int):
    with db_session() as c:
        r = c.execute("SELECT * FROM scripts WHERE id=? AND status='approved'", (int(sid),)).fetchone()
        return dict(r) if r else None

@st.cache_data(ttl=120, show_spinner=False)
def get_author_info_cached(aid: int) -> tuple[dict, list[dict]]:
    with db_session() as c:
        au = c.execute(
            "SELECT id,name,dp_b64,pen_name,bio,genres,languages,experience,social_links FROM sm_users WHERE id=?",
            (int(aid),),
        ).fetchone()
        rows = c.execute(
            "SELECT id,seller_id,item_type,sub_category,subject,title,author,price,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC",
            (int(aid),),
        ).fetchall()
        items = [dict(r) for r in rows]
        prof = dict(au) if au else {"id": aid, "name": (items[0]["author"] if items else "अज्ञात लेखक")}
        return prof, items

@st.cache_data(ttl=300, show_spinner=False)
def load_file(rel: str):
    if rel and not str(rel).startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f:
            return f.read()
    return None

def clear_script_caches():
    get_approved_scripts_cached.clear()
    get_script_by_id_cached.clear()
    get_author_info_cached.clear()

@st.cache_resource(show_spinner=False)
def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute(
            "CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', withdrawal_password TEXT DEFAULT '', password_hash TEXT NOT NULL, wallet_balance INTEGER DEFAULT 0, wallet_paise INTEGER DEFAULT 0, sub_expires_at TEXT DEFAULT '', dp_b64 TEXT DEFAULT '', pen_name TEXT DEFAULT '', bio TEXT DEFAULT '', genres TEXT DEFAULT '', languages TEXT DEFAULT '', experience TEXT DEFAULT '', social_links TEXT DEFAULT '', full_name TEXT DEFAULT '', dob_age TEXT DEFAULT '', address_village TEXT DEFAULT '', address_city TEXT DEFAULT '', address_district TEXT DEFAULT '', address_state TEXT DEFAULT '', pincode TEXT DEFAULT '', referral_code TEXT DEFAULT '', referred_by INTEGER, referral_deals_used INTEGER DEFAULT 0, created_at TEXT NOT NULL)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Script', sub_category TEXT DEFAULT '', subject TEXT DEFAULT 'माइक्रो-ड्रामा', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', is_enrolled_sub INTEGER DEFAULT 0, sub_page_reads INTEGER DEFAULT 0, edit_month TEXT DEFAULT '', monthly_edits INTEGER DEFAULT 0, created_at TEXT NOT NULL)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Script', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, orig_amount INTEGER DEFAULT 0, discount_amount INTEGER DEFAULT 0, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, seller_earning INTEGER NOT NULL, referrer_id INTEGER, referral_commission INTEGER DEFAULT 0, referral_rewarded INTEGER DEFAULT 0, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', refund_phone TEXT DEFAULT '', refund_status TEXT DEFAULT 'none', refunded_at TEXT DEFAULT '', screenshot_b64 TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS subscription_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, amount INTEGER NOT NULL, payment_method TEXT NOT NULL DEFAULT 'upi', utr_number TEXT NOT NULL UNIQUE, screenshot_b64 TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', days INTEGER NOT NULL DEFAULT 30, created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS page_reads (id INTEGER PRIMARY KEY AUTOINCREMENT, reader_id INTEGER NOT NULL, script_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, page_no INTEGER NOT NULL, duration_sec INTEGER NOT NULL, rate_paise INTEGER NOT NULL, read_date TEXT NOT NULL, created_at TEXT NOT NULL)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS wallet_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, req_type TEXT NOT NULL, amount INTEGER NOT NULL, upi_or_utr TEXT NOT NULL, screenshot_b64 TEXT DEFAULT '', status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Up to 24 hours)', req_date TEXT DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS wallet_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)"
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS order_proof_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT, orig_order_id INTEGER NOT NULL UNIQUE,
                script_id INTEGER NOT NULL, script_title TEXT NOT NULL, buyer_name TEXT NOT NULL,
                buyer_whatsapp TEXT NOT NULL, refund_phone TEXT DEFAULT '', utr_number TEXT NOT NULL,
                payment_method TEXT DEFAULT 'upi', amount INTEGER NOT NULL, payment_status TEXT NOT NULL,
                refund_status TEXT DEFAULT 'none', unlock_code TEXT DEFAULT '', order_created_at TEXT DEFAULT '',
                refunded_at TEXT DEFAULT '', archived_at TEXT NOT NULL, note TEXT DEFAULT ''
            )"""
        )

        _add_cols(c, "sm_users", [
            ("withdrawal_password", "TEXT DEFAULT ''"), ("wallet_paise", "INTEGER DEFAULT 0"),
            ("sub_expires_at", "TEXT DEFAULT ''"), ("dp_b64", "TEXT DEFAULT ''"),
            ("pen_name", "TEXT DEFAULT ''"), ("bio", "TEXT DEFAULT ''"),
            ("genres", "TEXT DEFAULT ''"), ("languages", "TEXT DEFAULT ''"),
            ("experience", "TEXT DEFAULT ''"), ("social_links", "TEXT DEFAULT ''"),
            ("full_name", "TEXT DEFAULT ''"), ("dob_age", "TEXT DEFAULT ''"),
            ("address_village", "TEXT DEFAULT ''"), ("address_city", "TEXT DEFAULT ''"),
            ("address_district", "TEXT DEFAULT ''"), ("address_state", "TEXT DEFAULT ''"),
            ("pincode", "TEXT DEFAULT ''"), ("referral_code", "TEXT DEFAULT ''"),
            ("referred_by", "INTEGER"), ("referral_deals_used", "INTEGER DEFAULT 0"),
        ])
        _add_cols(c, "scripts", [
            ("item_type", "TEXT DEFAULT 'Script'"), ("sub_category", "TEXT DEFAULT ''"),
            ("subject", "TEXT DEFAULT 'माइक्रो-ड्रामा'"), ("cover_path", "TEXT DEFAULT ''"),
            ("pdf_path", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''"),
            ("is_enrolled_sub", "INTEGER DEFAULT 0"), ("sub_page_reads", "INTEGER DEFAULT 0"),
            ("edit_month", "TEXT DEFAULT ''"), ("monthly_edits", "INTEGER DEFAULT 0"),
        ])
        _add_cols(c, "orders", [
            ("item_type", "TEXT DEFAULT 'Script'"), ("buyer_id", "INTEGER"),
            ("payment_method", "TEXT DEFAULT 'upi'"), ("gateway_order_id", "TEXT DEFAULT ''"),
            ("orig_amount", "INTEGER DEFAULT 0"), ("discount_amount", "INTEGER DEFAULT 0"),
            ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0"),
            ("referrer_id", "INTEGER"), ("referral_commission", "INTEGER DEFAULT 0"),
            ("referral_rewarded", "INTEGER DEFAULT 0"), ("refund_phone", "TEXT DEFAULT ''"),
            ("refund_status", "TEXT DEFAULT 'none'"), ("refunded_at", "TEXT DEFAULT ''"),
            ("screenshot_b64", "TEXT DEFAULT ''"),
        ])
        _add_cols(c, "subscription_orders", [("screenshot_b64", "TEXT DEFAULT ''")])
        _add_cols(c, "wallet_requests", [("screenshot_b64", "TEXT DEFAULT ''")])
        _add_cols(c, "sm_withdrawals", [("req_date", "TEXT DEFAULT ''")])

        c.execute("UPDATE orders SET commission_rate=20 WHERE commission_rate IS NULL")
        c.execute("UPDATE orders SET admin_cut=commission_amount WHERE (admin_cut IS NULL OR admin_cut=0) AND commission_amount>0")
        for k, v in [
            ("init_v2", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"),
            ("commission_rate", "20"), ("admin_pass_hash", ""), ("razorpay_key_id", ""),
            ("razorpay_key_secret", ""), ("ref_enabled", "1"), ("ref_discount_pct", "20"),
            ("ref_max_deals", "2"), ("ref_min_order", "50"), ("ref_comm_pct", "10"),
            ("social_telegram", ""), ("social_instagram", ""), ("social_facebook", ""),
        ]:
            c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        for k, v in [("subscription_price", "199"), ("per_page_rate", "0.30")]:
            c.execute("INSERT OR IGNORE INTO settings (key,value) VALUES (?,?)", (k, v))
    return True

# =========================================================
# CATEGORY NORMALIZATION (BUG FIX)
# =========================================================
_CAT_ALIASES = {
    "वीडियो स्क्रिप्ट": ("वीडियो स्क्रिप्ट", "video"),
    "वीडियो स्क्रिप्ट (video script)": ("वीडियो स्क्रिप्ट", "video"),
    "ऑडियो स्क्रिप्ट": ("ऑडियो स्क्रिप्ट", "audio"),
    "ऑडियो स्क्रिप्ट (audio script)": ("ऑडियो स्क्रिप्ट", "audio"),
    "माइक्रो-ड्रामा": ("माइक्रो-ड्रामा", "micro"),
    "माइक्रोड्रामा स्क्रिप्ट (micro-drama)": ("माइक्रो-ड्रामा", "micro"),
    "यूट्यूब वीडियो": ("यूट्यूब वीडियो", "youtube"),
    "यूट्यूब/रील्स स्क्रिप्ट": ("यूट्यूब वीडियो", "youtube_reels"),
    "रील्स व शॉर्ट्स": ("रील्स व शॉर्ट्स", "reels"),
}

def normalize_cat_match(row: dict, selected_cat: str) -> bool:
    if not selected_cat or selected_cat == "सभी आइटम":
        return True
    it = str(row.get("item_type") or "").strip()
    if selected_cat == "सभी ई-बुक्स":
        return it == "eBook"
    if selected_cat == "सभी स्क्रिप्ट्स":
        return it == "Script"

    sub_cat = str(row.get("sub_category") or "").strip()
    subj = str(row.get("subject") or "").strip()
    sel_low = selected_cat.strip().lower()
    sub_low = sub_cat.lower()
    subj_low = subj.lower()

    if sel_low == sub_low or sel_low == subj_low:
        return True
    if selected_cat == "वीडियो स्क्रिप्ट" and ("वीडियो स्क्रिप्ट" in sub_low or "video script" in sub_low):
        return True
    if selected_cat == "ऑडियो स्क्रिप्ट" and ("ऑडियो स्क्रिप्ट" in sub_low or "audio script" in sub_low):
        return True
    if selected_cat == "माइक्रो-ड्रामा" and ("माइक्रो" in sub_low or "micro" in sub_low or "माइक्रो" in subj_low):
        return True
    if selected_cat == "यूट्यूब वीडियो" and ("यूट्यूब" in sub_low or "youtube" in sub_low or "यूट्यूब" in subj_low):
        return True
    if selected_cat == "रील्स व शॉर्ट्स" and ("रील्स" in sub_low or "reels" in sub_low or "रील्स" in subj_low):
        return True
    return False

# =========================================================
# PROFILE, REFERRAL & SUBSCRIPTION HELPERS
# =========================================================
def is_profile_complete_for_withdrawal(u) -> tuple[bool, list[str]]:
    if not u:
        return False, ["लॉगिन आवश्यक"]
    missing = []
    if not str(rget(u, "full_name", "")).strip():
        missing.append("असली पूरा नाम")
    if len(clean_phone(rget(u, "whatsapp", ""))) != 10:
        missing.append("10-अंकों का मोबाइल नंबर")
    for fld, lbl in (
        ("address_village", "गाँव/मोहल्ला"),
        ("address_city", "शहर/तहसील"),
        ("address_district", "ज़िला"),
        ("address_state", "राज्य"),
    ):
        if not str(rget(u, fld, "")).strip():
            missing.append(lbl)
    if not re.match(r"^\d{6}$", str(rget(u, "pincode", "")).strip()):
        missing.append("6-अंकों का पिन कोड")
    if "@" not in str(rget(u, "upi_id", "")).strip():
        missing.append("सही UPI ID")
    if not str(rget(u, "withdrawal_password", "")).strip():
        missing.append("Withdrawal Password")
    return (len(missing) == 0), missing

def get_ref_settings() -> dict:
    return {
        "enabled": get_set("ref_enabled", "1") == "1",
        "discount_pct": max(0, min(80, int(float(get_set("ref_discount_pct", "20") or 20)))),
        "max_deals": max(0, min(20, int(float(get_set("ref_max_deals", "2") or 2)))),
        "min_order": max(1, int(float(get_set("ref_min_order", "50") or 50))),
        "comm_pct": max(0, min(50, int(float(get_set("ref_comm_pct", "10") or 10)))),
    }

def generate_unique_ref_code(c: DualConn, uid: int) -> str:
    row = c.execute("SELECT referral_code FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    if row and str(row["referral_code"] or "").strip():
        return str(row["referral_code"]).strip().upper()
    for _ in range(8):
        cand = f"SM{int(uid)}{secrets.token_hex(2).upper()}"
        if not c.execute("SELECT id FROM sm_users WHERE referral_code=?", (cand,)).fetchone():
            c.execute("UPDATE sm_users SET referral_code=? WHERE id=?", (cand, int(uid)))
            return cand
    cand = f"SM{secrets.token_hex(3).upper()}"
    c.execute("UPDATE sm_users SET referral_code=? WHERE id=?", (cand, int(uid)))
    return cand

def _same_identity(u1, u2) -> bool:
    if int(u1["id"]) == int(u2["id"]):
        return True
    e1, e2 = str(rget(u1, "email", "")).strip().lower(), str(rget(u2, "email", "")).strip().lower()
    if e1 and e2 and e1 == e2:
        return True
    w1, w2 = clean_phone(rget(u1, "whatsapp", "")), clean_phone(rget(u2, "whatsapp", ""))
    if w1 and w2 and w1 == w2:
        return True
    up1, up2 = str(rget(u1, "upi_id", "")).strip().lower(), str(rget(u2, "upi_id", "")).strip().lower()
    if up1 and up2 and up1 == up2:
        return True
    return False

def apply_referral_code_to_user(uid: int, code: str) -> tuple[bool, str]:
    clean_c = re.sub(r"[^A-Z0-9]", "", str(code or "").strip().upper())
    if not clean_c:
        return False, "सही रेफ़रल कोड डालें।"
    with db_session() as c:
        me = c.execute("SELECT * FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not me:
            return False, "यूज़र नहीं मिला।"
        if rget(me, "referred_by", None):
            return False, "आपका रेफ़रल कोड पहले से लिंक है।"
        if c.execute("SELECT id FROM orders WHERE buyer_id=? AND payment_status IN ('approved','pending') LIMIT 1", (int(uid),)).fetchone():
            return False, "रेफ़रल कोड केवल नए यूज़र की पहली डील से पहले ही लागू होता है।"
        ref_u = c.execute("SELECT * FROM sm_users WHERE UPPER(referral_code)=?", (clean_c,)).fetchone()
        if not ref_u:
            return False, "❌ यह रेफ़रल कोड अमान्य है।"
        if _same_identity(me, ref_u):
            return False, "🚫 एंटी-फ़्रॉड: आप खुद का रेफ़रल कोड या समान मोबाइल/ईमेल/UPI से रेफ़रल इस्तेमाल नहीं कर सकते!"
        c.execute("UPDATE sm_users SET referred_by=? WHERE id=?", (int(ref_u["id"]), int(uid)))
        return True, f"🎉 रेफ़रल कोड {clean_c} लागू! आपकी शुरुआती डील्स पर ऑटोमैटिक छूट मिलेगी।"

def calculate_discounted_price(user, orig_price: int, promo_code: str = "") -> dict:
    rs = get_ref_settings()
    orig = max(1, int(orig_price or 0))
    res = {
        "orig_price": orig, "final_price": orig, "discount_amt": 0, "discount_pct": 0,
        "referrer_id": None, "ref_comm_amt": 0, "eligible": False, "note": "",
    }
    if not user or not rs["enabled"]:
        return res
    ref_by = rget(user, "referred_by", None)
    deals_used = int(rget(user, "referral_deals_used", 0) or 0)
    if not ref_by or deals_used >= rs["max_deals"]:
        return res
    if str(promo_code or "").strip():
        res["note"] = "रेफ़रल छूट के साथ कोई दूसरा प्रोमो कोड लागू नहीं होगा।"
        return res
    if orig < rs["min_order"]:
        res["note"] = f"रेफ़रल छूट केवल ₹{rs['min_order']} या उससे अधिक के ऑर्डर पर लागू है।"
        return res
    with db_session() as c:
        ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_by),)).fetchone()
        if not ref_u or _same_identity(user, ref_u):
            return res
    disc = int(round(orig * rs["discount_pct"] / 100.0))
    final_p = max(1, orig - disc)
    comm_amt = int(round(final_p * rs["comm_pct"] / 100.0)) if rs["comm_pct"] > 0 else 0
    res.update({
        "final_price": final_p,
        "discount_amt": orig - final_p,
        "discount_pct": rs["discount_pct"],
        "referrer_id": int(ref_by),
        "ref_comm_amt": comm_amt,
        "eligible": True,
        "note": f"🎁 रेफ़रल डील #{deals_used + 1}/{rs['max_deals']}: {rs['discount_pct']}% छूट लागू!",
    })
    return res

def get_sub_price() -> int:
    try:
        return max(10, int(float(get_set("subscription_price", "199"))))
    except Exception:
        return 199

def get_per_page_rate() -> float:
    try:
        return max(0.01, float(get_set("per_page_rate", "0.30")))
    except Exception:
        return 0.30

def has_active_sub(u) -> tuple[bool, str]:
    exp_s = str(rget(u, "sub_expires_at", "")).strip()
    if not exp_s:
        return False, ""
    try:
        exp_dt = datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
        if exp_dt > now_ist():
            return True, exp_dt.strftime("%d-%m-%Y %I:%M %p")
    except Exception:
        pass
    return False, ""

def activate_user_subscription(c: DualConn, uid: int, days: int = 30) -> str:
    row = c.execute("SELECT sub_expires_at FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    base = now_ist()
    if row and str(row["sub_expires_at"] or "").strip():
        try:
            old_dt = datetime.strptime(row["sub_expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
            if old_dt > base:
                base = old_dt
        except Exception:
            pass
    new_exp = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE sm_users SET sub_expires_at=? WHERE id=?", (new_exp, int(uid)))
    return new_exp

def split_content_pages(text: str, max_chars: int = CHARS_PER_PAGE) -> list[str]:
    clean = str(text or "").strip()
    if not clean:
        return [""]
    pages, cur = [], ""
    for p in clean.split("\n"):
        if len(cur) + len(p) + 1 <= max_chars:
            cur = f"{cur}\n{p}".strip() if cur else p
        else:
            if cur:
                pages.append(cur)
                cur = ""
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars)
                cut = cut if cut > max_chars // 2 else max_chars
                pages.append(p[:cut].strip())
                p = p[cut:].strip()
            cur = p
    if cur:
        pages.append(cur)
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
        c.execute(
            "INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,rate_paise,read_date,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (int(reader_id), int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rate_paise, rdate, now_str()),
        )
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
        sel = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(seller_id),)).fetchone()
        if sel:
            tot_paise = int(rget(sel, "wallet_paise", 0) or 0) + rate_paise
            add_rs, rem_ps = tot_paise // 100, tot_paise % 100
            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+?, wallet_paise=? WHERE id=?", (add_rs, rem_ps, int(seller_id)))
            c.execute(
                "INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)",
                (int(seller_id), add_rs, f"KDP Read (+₹{rate_paise/100:.2f}): {script_title[:22]} P.{page_no}", now_str()),
            )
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
        if re.search(pat, all_txt, flags=re.I):
            warnings.append(msg)
    max_sim, match_id = 0, None
    if existing_rows:
        s_new = _shingles(full_text, 4)
        if s_new:
            for er in existing_rows:
                s_old = _shingles(er["full_content"], 4)
                if s_old:
                    sim = int(round(100 * len(s_new & s_old) / max(1, min(len(s_new), len(s_old)))))
                    if sim > max_sim:
                        max_sim, match_id = sim, int(er["id"])
    if max_sim >= 70:
        return True, [f"🚫 कॉपीराइट ब्लॉक: यह कंटेंट पहले से मौजूद पोस्ट #{match_id} से {max_sim}% मिलता-जुलता है!"], f"Blocked ({max_sim}% match)"
    if max_sim >= 35:
        warnings.append(f"पोस्ट #{match_id} से {max_sim}% समानता मिली")
    return (False, warnings, "⚠️ " + " | ".join(warnings)) if warnings else (False, [], "✅ Safe / Original (0% कॉपीराइट मैच)")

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
        return sub if hmac.compare_digest(sig, hmac.new(_sign_secret().encode(), f"{sub}:{exp_s}".encode(), hashlib.sha256).hexdigest()) else ""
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
            if not str(rget(row, "referral_code", "")).strip():
                generate_unique_ref_code(c, int(row["id"]))
                row = c.execute("SELECT * FROM sm_users WHERE id=?", (int(row["id"]),)).fetchone()
            return dict(row), ""
        if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT:
            return None, "नए रजिस्ट्रेशन अस्थायी रूप से बंद हैं।"
        ph_key = f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}"
        nid = db_insert(
            c,
            "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,'','',?,0,0,'',?)",
            (g_name, ph_key, g_email, hash_pwd(secrets.token_hex(16)), now_str()),
        )
        generate_unique_ref_code(c, nid)
        return dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone()), ""

def make_upi_uri(upi: str, amt: int, note: str) -> str:
    return f"upi://pay?pa={urllib.parse.quote(str(upi).strip())}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"

@st.cache_data(ttl=300, show_spinner=False)
def make_qr_cached(upi: str, amt: int, note: str):
    uri = make_upi_uri(upi, amt, note)
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(uri)
        qr.make(fit=True)
        buf = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def render_direct_upi_button(upi: str, amt: int, note: str, key_id: str):
    uri = make_upi_uri(upi, int(amt), note)
    st.markdown(
        f'<a id="upi_btn_{html.escape(key_id, quote=True)}" href="{html.escape(uri, quote=True)}" '
        f'style="display:block;width:100%;text-align:center;background:linear-gradient(135deg,#E11D48,#9F1239);'
        f'color:#FFFFFF;font-weight:900;font-size:0.95rem;padding:0.7rem 0.9rem;border-radius:10px;'
        f'text-decoration:none;border:2px solid #F5B942;margin:0.45rem 0 0.6rem 0;">'
        f'📲 PhonePe / UPI ऐप से सीधे ₹{int(amt)} पेमेंट करें ➡️</a>',
        unsafe_allow_html=True,
    )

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

# =========================================================
# ORDER PROOF ARCHIVE & APPROVAL (WITH REFERRAL REWARD)
# =========================================================
def save_order_proof_row(c: DualConn, o, note: str = ""):
    if not o:
        return
    c.execute(
        """INSERT INTO order_proof_archive
        (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(orig_order_id) DO UPDATE SET
            refund_phone=excluded.refund_phone,payment_status=excluded.payment_status,
            refund_status=excluded.refund_status,unlock_code=excluded.unlock_code,
            refunded_at=excluded.refunded_at,archived_at=excluded.archived_at,
            note=CASE WHEN excluded.note!='' THEN excluded.note ELSE order_proof_archive.note END""",
        (
            int(o["id"]), int(rget(o, "script_id", 0) or 0), str(rget(o, "script_title", "") or ""),
            str(rget(o, "buyer_name", "") or ""), str(rget(o, "buyer_whatsapp", "") or ""),
            str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or ""),
            str(rget(o, "utr_number", "") or ""), str(rget(o, "payment_method", "upi") or "upi"),
            int(rget(o, "amount", 0) or 0), str(rget(o, "payment_status", "pending") or "pending"),
            str(rget(o, "refund_status", "none") or "none"), str(rget(o, "unlock_code", "") or ""),
            str(rget(o, "created_at", "") or ""), str(rget(o, "refunded_at", "") or ""),
            now_str(), str(note or ""),
        ),
    )

def sync_orders_to_proof_archive():
    try:
        with db_session() as c:
            for o in c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall():
                save_order_proof_row(c, o)
    except Exception:
        pass

def cleanup_old_refunded_orders(force: bool = False):
    now_ts = time.time()
    last_chk = float(st.session_state.get("_last_refund_cleanup_ts", 0.0) or 0.0)
    if not force and (now_ts - last_chk) < 300:
        return
    st.session_state["_last_refund_cleanup_ts"] = now_ts
    cutoff = now_ist() - timedelta(hours=24)
    try:
        with db_session() as c:
            rows = c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall()
            for r in rows:
                ts_str, dt = str(rget(r, "refunded_at", "") or "").strip(), None
                if ts_str:
                    try:
                        dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
                    except Exception:
                        dt = None
                if dt is None:
                    cr_str = str(rget(r, "created_at", "") or "").strip()
                    if cr_str:
                        try:
                            dt = datetime.strptime(cr_str, "%d-%m-%Y %I:%M %p").replace(tzinfo=IST_TZ)
                        except Exception:
                            dt = None
                if dt is not None and dt <= cutoff:
                    save_order_proof_row(c, r, note="Auto-archived after 24h refund completion")
                    c.execute("DELETE FROM orders WHERE id=? AND payment_status='rejected' AND refund_status='refunded'", (int(r["id"]),))
    except Exception:
        pass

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
        c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(o["seller_earning"]), int(o["seller_id"])))
        c.execute(
            "INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)",
            (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:30]} (#{oid})", now_str()),
        )
        # रेफ़रल बोनस केवल ऑर्डर Approve होने के बाद + एंटी-फ़्रॉड जांच के साथ
        ref_id = rget(o, "referrer_id", None)
        ref_comm = int(rget(o, "referral_commission", 0) or 0)
        buyer_id = rget(o, "buyer_id", None)
        if buyer_id and int(rget(o, "discount_amount", 0) or 0) > 0:
            c.execute("UPDATE sm_users SET referral_deals_used=COALESCE(referral_deals_used,0)+1 WHERE id=?", (int(buyer_id),))
        if ref_id and ref_comm > 0 and int(rget(o, "referral_rewarded", 0) or 0) == 0:
            ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_id),)).fetchone()
            buy_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(buyer_id),)).fetchone() if buyer_id else None
            if ref_u and (not buy_u or not _same_identity(ref_u, buy_u)):
                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (ref_comm, int(ref_id)))
                c.execute("UPDATE orders SET referral_rewarded=1 WHERE id=?", (int(oid),))
                c.execute(
                    "INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)",
                    (int(ref_id), ref_comm, f"Referral Bonus (#{oid}: {o['script_title'][:22]})", now_str()),
                )
        o_upd = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
        save_order_proof_row(c, o_upd, note="Approved")
    clear_script_caches()
    return code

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
    clear_script_caches()

def is_item_owner(item, u) -> bool:
    if not u:
        return False
    return int(rget(item, "seller_id", 0)) == int(u["id"]) or (
        str(rget(item, "seller_whatsapp", "")) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_")
    )

# =========================================================
# IMAGE COMPRESSION (1-3 KB DP, 50 KB COVER, 80 KB SCREENSHOT)
# =========================================================
def _prepare_rgb(raw_bytes: bytes) -> Image.Image:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (11, 14, 20))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    return img.convert("RGB")

def compress_image_b64(raw_bytes: bytes, max_bytes: int, max_dim: tuple[int, int] = (600, 800)) -> str:
    img = _prepare_rgb(raw_bytes)
    img.thumbnail(max_dim)
    best = None
    for _ in range(5):
        for q in (82, 70, 58, 46, 35, 25, 18):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            best = data
            if len(data) <= max_bytes:
                return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        img = img.resize((max(100, int(img.width * 0.75)), max(120, int(img.height * 0.75))))
    return "data:image/jpeg;base64," + base64.b64encode(best).decode("ascii")

def compress_cover_b64(raw_bytes: bytes, max_bytes: int = MAX_COVER_BYTES) -> str:
    return compress_image_b64(raw_bytes, max_bytes=max_bytes, max_dim=(600, 800))

def compress_screenshot_b64(raw_bytes: bytes, max_bytes: int = MAX_SCREENSHOT_BYTES) -> str:
    return compress_image_b64(raw_bytes, max_bytes=max_bytes, max_dim=(900, 1200))

def compress_dp_1_to_3kb(raw_bytes: bytes) -> str:
    """किसी भी साइज की फ़ोटो को 1 KB से 3 KB के बीच JPEG DP में कम्प्रेस करता है (3 KB से ऊपर कभी नहीं)।"""
    base_img = _prepare_rgb(raw_bytes)
    best_under_3k = None
    for side in (96, 84, 72, 64, 56, 48, 40, 120, 144):
        sq = ImageOps.fit(base_img, (side, side))
        for q in (82, 70, 58, 46, 36, 26, 18, 12, 92):
            buf = io.BytesIO()
            sq.save(buf, format="JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            sz = len(data)
            if MIN_DP_BYTES <= sz <= MAX_DP_BYTES:
                return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
            if sz <= MAX_DP_BYTES and (best_under_3k is None or sz > len(best_under_3k)):
                best_under_3k = data
    if best_under_3k is None:
        sq = ImageOps.fit(base_img, (32, 32))
        buf = io.BytesIO()
        sq.save(buf, format="JPEG", quality=10, optimize=True)
        best_under_3k = buf.getvalue()[:MAX_DP_BYTES]
    return "data:image/jpeg;base64," + base64.b64encode(best_under_3k).decode("ascii")

def extract_docx_text(raw_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(raw_bytes))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            rt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if rt:
                parts.append(rt)
    return "\n\n".join(parts)

# =========================================================
# UI RENDERERS (ROYAL CHARCOAL & GOLD)
# =========================================================
def render_cover(item):
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" alt="Cover" style="width:195px;height:255px;object-fit:cover;border-radius:12px;border:2px solid #D4AF37;"></div>', unsafe_allow_html=True)
        return
    old_bytes = load_file(cov)
    if old_bytes:
        st.image(old_bytes, width=210)
        return
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#151A23", "#262F42", "#D4AF37"))
    t, sub, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "subject", ""))), html.escape(str(rget(item, "author", "")))
    itype = "📘 eBook" if rget(item, "item_type", "") == "eBook" else "🎬 Script"
    st.markdown(
        f'<div style="width:215px;min-height:275px;background:linear-gradient(155deg,{bg1},{bg2});border:2px solid {accent};border-left:10px solid {accent};'
        f'border-radius:12px;padding:1.05rem 1rem;margin:0.5rem 0 0.85rem 0;display:flex;flex-direction:column;justify-content:space-between;'
        f'box-shadow:0 8px 24px rgba(0,0,0,0.65);"><div><div style="font-size:0.72rem;font-weight:800;color:#F5B942;">{itype}</div>'
        f'<div style="font-size:0.78rem;color:#F0F0F0;background:rgba(0,0,0,0.4);display:inline-block;padding:0.15rem 0.5rem;border-radius:5px;margin-top:0.3rem;">{sub}</div></div>'
        f'<div style="font-size:1.18rem;font-weight:900;color:#FFFFFF;line-height:1.3;margin:1rem 0;word-wrap:break-word;">{t}</div>'
        f'<div style="border-top:1px solid rgba(212,175,55,0.35);padding-top:0.5rem;font-size:0.82rem;font-weight:700;color:#F5B942;">✍️ {auth}</div></div>',
        unsafe_allow_html=True,
    )

def render_yt_list_card(item):
    cov = str(rget(item, "cover_path", "")).strip()
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#151A23", "#262F42", "#D4AF37"))
    t, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "author", "")))
    sub_lbl = str(rget(item, "sub_category", "")) if rget(item, "item_type", "") == "Script" else ""
    cat_txt = html.escape(sub_lbl or str(rget(item, "subject", "")))
    itype_icon = "📘" if rget(item, "item_type", "") == "eBook" else "🎬"
    sub_badge = '<span class="sm-subfree-badge">👑 Sub Free</span>' if int(rget(item, "is_enrolled_sub", 0) or 0) == 1 else ""
    if cov.startswith(("data:image/", "http://", "https://")):
        thumb = f'<img src="{html.escape(cov, quote=True)}" alt="Thumb" style="width:112px;height:74px;object-fit:cover;border-radius:9px;border:1.5px solid #D4AF37;display:block;">'
    else:
        ob = load_file(cov)
        if ob:
            thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" alt="Thumb" style="width:112px;height:74px;object-fit:cover;border-radius:9px;border:1.5px solid #D4AF37;display:block;">'
        else:
            thumb = (
                f'<div style="width:112px;height:74px;border-radius:9px;background:linear-gradient(135deg,{bg1},{bg2});border:1.5px solid {accent};'
                f'padding:6px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;">'
                f'<div style="font-size:0.62rem;color:#F5B942;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(rget(item, "subject", "")))}</div>'
                f'<div style="font-size:0.72rem;color:#FFFFFF;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
            )
    st.markdown(
        f'<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div>'
        f'<div class="sm-yt-meta"><div class="sm-yt-title">{t}</div>'
        f'<div class="sm-yt-sub">{cat_txt} • ✍️ {auth}</div>'
        f'<div class="sm-yt-price">₹{int(rget(item, "price", 0) or 0)} <span class="sm-yt-unlock">• 🔓 {int(rget(item, "unlocks_count", 0) or 0)}</span> {sub_badge}</div>'
        f'</div></div>',
        unsafe_allow_html=True,
    )

def render_user_refund_notice(o):
    amt = int(rget(o, "amount", 0) or 0)
    ref_ph = str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
    rst = str(rget(o, "refund_status", "none") or "none").lower()
    if rst == "refunded":
        st.success(f"आपका ₹{amt} का रिफंड आपके नंबर {ref_ph} पर सफलतापूर्वक भेज दिया गया है।")
        st.caption("ℹ️ रिफंड पूरा होने के 24 घंटे बाद यह एंट्री अपने-आप हट जाएगी।")
    else:
        st.error(f"आपका पेमेंट रिजेक्ट कर दिया गया है। ₹{amt} का रिफंड आपके नंबर {ref_ph} पर प्रोसेस किया जा रहा है।")

def _popup_inner_body(nid: int):
    st.markdown(
        f'<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;">'
        f'<div style="font-size:2.8rem;line-height:1.1;margin-bottom:0.45rem;">✅</div>'
        f'<div style="font-size:1.12rem;font-weight:900;color:#F5B942;margin-bottom:0.5rem;">सबमिट सफल! (#{nid})</div>'
        f'<div style="font-size:0.9rem;line-height:1.45;color:#FFFFFF;">आपकी पुस्तक/स्क्रिप्ट <b>Pending</b> में भेज दी गई है। एडमिन अप्रूव करने के बाद यह लाइव हो जाएगी।</div></div>',
        unsafe_allow_html=True,
    )
    if st.button("ठीक है (OK)", key=f"popup_ok_{nid}", type="primary", use_container_width=True):
        st.session_state._create_popup_id = None
        st.rerun()

if hasattr(st, "dialog"):
    @st.dialog(" ")
    def show_upload_popup(nid: int):
        _popup_inner_body(nid)
else:
    def show_upload_popup(nid: int):
        st.markdown('<div style="max-width:300px;margin:0.8rem auto;">', unsafe_allow_html=True)
        with st.container(border=True):
            _popup_inner_body(nid)
        st.markdown("</div>", unsafe_allow_html=True)

APP_CSS = """<style>
#MainMenu, header, footer, [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"] { display: none !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #0B0E14 !important; color: #FFFFFF !important; }
.block-container { max-width: 680px !important; padding: 0.45rem 0.8rem 6.2rem 0.8rem !important; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp li { color: #FFFFFF !important; }
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, label, label p { color: #F5B942 !important; font-weight: 700 !important; }
[data-testid="stRadio"] div[role="radiogroup"] label, [data-testid="stRadio"] div[role="radiogroup"] label p, [data-testid="stCheckbox"] label, [data-testid="stCheckbox"] label p { color: #FFFFFF !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption, small { color: #D4AF37 !important; opacity: 1 !important; }
input, textarea, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="textarea"], [data-baseweb="textarea"] > div, [data-baseweb="select"] > div { background-color: #151A23 !important; color: #FFFFFF !important; border-color: #2E3748 !important; }
[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: #FFFFFF !important; fill: #FFFFFF !important; }
input::placeholder, textarea::placeholder { color: #94A3B8 !important; opacity: 1 !important; }
[data-baseweb="popover"], [data-baseweb="menu"], ul[role="listbox"] { background-color: #151A23 !important; border: 1px solid #D4AF37 !important; }
li[role="option"] { background-color: #151A23 !important; color: #FFFFFF !important; }
li[role="option"]:hover, li[role="option"][aria-selected="true"] { background-color: #E11D48 !important; color: #FFFFFF !important; }
button[data-baseweb="tab"], button[data-baseweb="tab"] p { color: #FFFFFF !important; font-weight: 700 !important; }
button[data-baseweb="tab"][aria-selected="true"], button[data-baseweb="tab"][aria-selected="true"] p { color: #F5B942 !important; }
[data-testid="stExpander"] { background-color: #151A23 !important; border: 1px solid #D4AF37 !important; border-radius: 12px !important; }
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary p, [data-testid="stExpander"] svg { color: #F5B942 !important; fill: #F5B942 !important; }
[data-testid="stAlert"] { background-color: #151A23 !important; border: 1.5px solid #D4AF37 !important; border-radius: 12px !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] span { color: #FFFFFF !important; }
[data-testid="stAlert"] strong, [data-testid="stAlert"] b { color: #F5B942 !important; }
[data-testid="stAlert"] svg { fill: #F5B942 !important; color: #F5B942 !important; }
[data-testid="stDialog"] div[role="dialog"] { background-color: #151A23 !important; border: 2px solid #D4AF37 !important; border-radius: 22px !important; width: 300px !important; max-width: 92vw !important; color: #FFFFFF !important; }
[data-testid="stFileUploaderDropzone"] { background-color: #151A23 !important; border: 1.5px dashed #D4AF37 !important; border-radius: 12px !important; color: #F5B942 !important; }
[data-testid="stFileUploaderDropzone"] *, [data-testid="stFileUploaderDropzoneInstructions"] span { color: #F5B942 !important; }
[data-testid="stFileUploaderDropzone"] button { background-color: #E11D48 !important; color: #FFFFFF !important; border: none !important; font-weight: 700 !important; }

/* AMAZON STYLE TOP HEADER */
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) {
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important;
  align-items: center !important; gap: 0.35rem !important;
  background: linear-gradient(135deg, #151A23, #0B0E14) !important;
  border: 1.5px solid #D4AF37 !important; border-radius: 14px !important;
  padding: 0.35rem 0.45rem !important; margin-bottom: 0.45rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) > [data-testid="stColumn"]:nth-child(1) { flex: 0 0 50px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) > [data-testid="stColumn"]:nth-child(2) { flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) > [data-testid="stColumn"]:nth-child(3) { flex: 0 0 auto !important; max-width: 155px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_menu_btn"]) button {
  padding: 0.3rem 0.55rem !important; min-height: 2.2rem !important; font-size: 0.8rem !important;
  background: #151A23 !important; border: 1px solid #D4AF37 !important; color: #F5B942 !important;
}

/* HAMBURGER MENU DRAWER */
.sm-drawer { background: #151A23; border: 1.5px solid #D4AF37; border-radius: 14px; padding: 0.75rem; margin-bottom: 0.65rem; box-shadow: 0 10px 28px rgba(0,0,0,0.75); }
.sm-logo-banner { display:flex; align-items:center; gap:12px; background:linear-gradient(135deg,#151A23,#1C2331); border:1.5px solid #D4AF37; border-radius:14px; padding:0.75rem 1rem; margin-bottom:0.75rem; }

/* CARDS */
.sm-yt-card { display: flex; flex-direction: row; align-items: center; gap: 11px; background: #151A23; border: 1.5px solid #2A3242; border-left: 4px solid #D4AF37; border-radius: 12px; padding: 8px 10px; margin-bottom: 5px; }
.sm-yt-thumb { flex: 0 0 112px; width: 112px; height: 74px; }
.sm-yt-meta { flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center; }
.sm-yt-title { font-size: 0.94rem; font-weight: 800; color: #FFFFFF; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sm-yt-sub { font-size: 0.74rem; color: #F5B942; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sm-yt-price { font-size: 0.88rem; font-weight: 900; color: #E11D48; margin-top: 3px; }
.sm-yt-unlock { color: #CBD5E1; font-weight: 500; font-size: 0.72rem; }
.sm-subfree-badge { display: inline-block; background: #0D5C3E; color: #FFFFFF; border: 1px solid #10B981; border-radius: 5px; padding: 0.08rem 0.42rem; font-size: 0.66rem; font-weight: 800; margin-left: 0.35rem; }

[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 0.35rem !important; margin-bottom: 0.55rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"]:has([class*="st-key-cardact_dot_"]) { flex: 0 0 44px !important; width: 44px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) button { padding: 0.24rem 0.45rem !important; min-height: 2rem !important; font-size: 0.78rem !important; }

/* INSTAGRAM FIXED BOTTOM NAVIGATION BAR */
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) {
  position: fixed !important; bottom: 0 !important; left: 50% !important; transform: translateX(-50%) !important;
  width: 100% !important; max-width: 680px !important; z-index: 9999 !important;
  background: rgba(11, 14, 20, 0.97) !important; backdrop-filter: blur(8px) !important;
  border-top: 2px solid #D4AF37 !important; padding: 0.42rem 0.75rem 0.55rem 0.75rem !important;
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important;
  align-items: center !important; justify-content: space-around !important; gap: 0.6rem !important;
  box-shadow: 0 -6px 24px rgba(0, 0, 0, 0.85) !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 33% !important; display: flex; justify-content: center; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) button { min-height: 2.35rem !important; font-size: 0.84rem !important; border-radius: 12px !important; }
[class*="st-key-bnav_create"] button {
  background: linear-gradient(135deg, #E11D48, #BE123C) !important;
  color: #FFFFFF !important; border: 2.5px solid #F5B942 !important;
  border-radius: 50% !important; width: 54px !important; height: 54px !important;
  min-height: 54px !important; padding: 0 !important; font-size: 1.55rem !important; font-weight: 900 !important;
  margin-top: -18px !important; box-shadow: 0 6px 18px rgba(225, 29, 72, 0.65) !important;
}

.sm-wallet-box, .sm-author-box { background: linear-gradient(135deg, #151A23, #0B0E14); border: 1.5px solid #D4AF37; border-radius: 14px; padding: 0.95rem 1.05rem; margin-bottom: 0.85rem; }
.sm-reader-box { background: #151A23; border: 1.5px solid #D4AF37; border-radius: 12px; padding: 1rem 1.05rem; line-height: 1.75; font-size: 1rem; color: #F8FAFC; white-space: pre-wrap; margin: 0.5rem 0; }
.sm-kpi-grid { display: flex; gap: 0.6rem; flex-wrap: wrap; margin: 0.6rem 0 1rem 0; }
.sm-kpi-card { flex: 1 1 150px; background: linear-gradient(145deg, #151A23, #0B0E14); border: 1.5px solid #D4AF37; border-radius: 12px; padding: 0.85rem 0.9rem; text-align: center; }
.sm-kpi-lbl { font-size: 0.78rem; color: #F5B942; font-weight: 700; margin-bottom: 0.25rem; }
.sm-kpi-val { font-size: 1.5rem; color: #FFFFFF; font-weight: 900; }
.sm-table-wrap { overflow-x: auto; border: 1px solid #D4AF37; border-radius: 10px; margin-top: 0.5rem; }
.sm-table { width: 100%; border-collapse: collapse; background: #151A23; font-size: 0.82rem; }
.sm-table th { background: #1E2433; color: #F5B942; padding: 0.55rem 0.45rem; text-align: left; border-bottom: 1.5px solid #D4AF37; white-space: nowrap; }
.sm-table td { color: #FFFFFF; padding: 0.5rem 0.45rem; border-bottom: 1px solid #262E3D; }
.sm-badge { display: inline-block; padding: 0.16rem 0.55rem; border-radius: 6px; font-size: 0.75rem; font-weight: 700; background: #E11D48; color: #FFFFFF; margin-right: 0.35rem; }
.sm-badge-dark { background: #1E2433; color: #F5B942; border: 1px solid #D4AF37; }
.sm-badge-live { background: #0D5C3E; color: #FFFFFF; border: 1px solid #10B981; }
.sm-badge-pend { background: #5C4304; color: #F5B942; border: 1px solid #F5B942; }
div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button { background-color: #E11D48 !important; color: #FFFFFF !important; border: 1px solid #F5B942 !important; border-radius: 10px !important; font-weight: 800 !important; }
div.stButton > button[kind="secondary"], [data-testid="stDownloadButton"] > button { background-color: #151A23 !important; color: #FFFFFF !important; border: 1px solid #D4AF37 !important; border-radius: 10px !important; font-weight: 700 !important; }
div.stButton > button:disabled { opacity: 0.45 !important; cursor: not-allowed !important; }
</style>"""