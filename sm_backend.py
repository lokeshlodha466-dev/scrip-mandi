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
MAX_COVER_BYTES = 50 * 1024
MAX_SCREENSHOT_BYTES = 80 * 1024
MIN_DP_BYTES = 1024
MAX_DP_BYTES = 3 * 1024
MAX_DAILY_POSTS = 3
MAX_MONTHLY_EDITS = 2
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
    "माइक्रो-ड्रामा": ("#FEF3C7", "#FDE68A", "#B45309"),
    "रील्स व शॉर्ट्स": ("#EDE9FE", "#DDD6FE", "#6D28D9"),
    "यूट्यूब वीडियो": ("#E0F2FE", "#BAE6FD", "#0369A1"),
    "कहानी / नॉवेल": ("#DBEAFE", "#BFDBFE", "#1D4ED8"),
    "एजुकेशन / गाइड": ("#D1FAE5", "#A7F3D0", "#047857"),
    "मोटिवेशन / बिजनेस": ("#FEF9C3", "#FEF08A", "#A16207"),
    "सस्पेंस / थ्रिलर": ("#F1F5F9", "#E2E8F0", "#334155"),
}

now_ist = lambda: datetime.now(IST_TZ)
now_str = lambda: now_ist().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: now_ist().strftime("%d-%m-%Y")
today_iso = lambda: now_ist().strftime("%Y-%m-%d")
cur_month_str = lambda: now_ist().strftime("%Y-%m")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

# =========================================================
# CLEAN GOOGLE AI STUDIO STYLE SVG ICONS (LIGHT + GOLD/BLUE)
# =========================================================
SVG_ICONS = {
    "brand": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="6" y="10" width="52" height="44" rx="12" fill="#FFFFFF" stroke="#1F1F1F" stroke-width="3.2"/><path d="M18 22h20l6 6v16H18z" fill="#FEF3C7" stroke="#B45309" stroke-width="2.5"/><path d="M24 30h14M24 36h10" stroke="#1A73E8" stroke-width="3" stroke-linecap="round"/></svg>',
    "crown": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M8 46L12 18L24 30L32 12L40 30L52 18L56 46Z" fill="#F59E0B" stroke="#92400E" stroke-width="2.5" stroke-linejoin="round"/><rect x="10" y="48" width="44" height="7" rx="3" fill="#D97706" stroke="#92400E" stroke-width="2"/><circle cx="32" cy="11" r="4" fill="#1A73E8" stroke="#FFFFFF" stroke-width="1.5"/></svg>',
    "bell": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M32 10c-10 0-16 7-16 17v11l-5 7h42l-5-7V27c0-10-6-17-16-17z" fill="#FEF3C7" stroke="#1F1F1F" stroke-width="3.2" stroke-linejoin="round"/><path d="M25 48a7 7 0 0014 0" fill="none" stroke="#B45309" stroke-width="3.5" stroke-linecap="round"/><circle cx="32" cy="8" r="3" fill="#1F1F1F"/></svg>',
    "ebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M12 12h18c4 0 6 2 6 6v34c-2-2-5-3-8-3H12z" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M52 12H34c-4 0-6 2-6 6v34c2-2 5-3 8-3h16z" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/><path d="M18 23h9M18 31h9M38 23h8M38 31h8" stroke="#1F1F1F" stroke-width="2.5" stroke-linecap="round"/></svg>',
    "script": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="20" width="44" height="32" rx="6" fill="#F8FAFC" stroke="#1F1F1F" stroke-width="3"/><path d="M10 20l4-10h36l4 10z" fill="#DBEAFE" stroke="#1A73E8" stroke-width="2.5"/><polygon points="27,29 27,43 40,36" fill="#D97706"/></svg>',
    "wallet": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="16" width="48" height="34" rx="8" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/><rect x="38" y="27" width="18" height="12" rx="4" fill="#1A73E8"/><circle cx="44" cy="33" r="2.5" fill="#FFFFFF"/></svg>',
    "reports": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="10" width="48" height="44" rx="8" fill="#F8FAFC" stroke="#1F1F1F" stroke-width="3"/><rect x="17" y="34" width="7" height="12" rx="2" fill="#93C5FD"/><rect x="28" y="24" width="7" height="22" rx="2" fill="#1A73E8"/><rect x="39" y="17" width="7" height="29" rx="2" fill="#D97706"/></svg>',
    "refer": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="24" cy="24" r="9" fill="#1A73E8"/><path d="M10 48c0-8 6-13 14-13s14 5 14 13" fill="#DBEAFE" stroke="#1A73E8" stroke-width="3"/><circle cx="45" cy="22" r="7" fill="#F59E0B" stroke="#92400E" stroke-width="2"/><path d="M36 46c1-6 5-10 11-10s10 4 10 10" fill="none" stroke="#B45309" stroke-width="3" stroke-linecap="round"/></svg>',
    "profile": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="26" fill="#F1F5F9" stroke="#1F1F1F" stroke-width="3"/><circle cx="32" cy="24" r="9" fill="#D97706"/><path d="M16 50c3-9 9-13 16-13s13 4 16 13" fill="#1A73E8"/></svg>',
    "follow": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="25" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M32 46s-14-9-14-19a8 8 0 0114-5 8 8 0 0114 5c0 10-14 19-14 19z" fill="#F59E0B" stroke="#92400E" stroke-width="2"/></svg>',
    "telegram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#0284C7" stroke="#BAE6FD" stroke-width="3"/><path d="M47 19L15 31.5l10 3.6 3.8 11.9 5.9-6.1 9.5 7.1z" fill="#FFFFFF"/></svg>',
    "instagram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="ig2" x1="0" y1="1" x2="1" y2="0"><stop offset="0%" stop-color="#F59E0B"/><stop offset="50%" stop-color="#EC4899"/><stop offset="100%" stop-color="#6366F1"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#ig2)" stroke="#FDE68A" stroke-width="3"/><rect x="17" y="17" width="30" height="30" rx="8" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="32" cy="32" r="7" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="41" cy="23" r="2.2" fill="#FFFFFF"/></svg>',
    "facebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#1D4ED8" stroke="#BFDBFE" stroke-width="3"/><path d="M36 52V35h6l1-7h-7v-4c0-2 1-4 4-4h3v-6h-5c-6 0-9 4-9 10v4h-5v7h5v17z" fill="#FFFFFF"/></svg>',
}

@st.cache_data(show_spinner=False)
def _svg_b64(name: str) -> str:
    raw = SVG_ICONS.get(name, SVG_ICONS["brand"])
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")

def svg_img_tag(name: str, size: int = 28) -> str:
    return f'<img src="data:image/svg+xml;base64,{_svg_b64(name)}" width="{size}" height="{size}" style="vertical-align:middle;display:inline-block;"/>'

def render_header_logo_html(page_label: str = "Script Mandi") -> str:
    return (
        f'<div style="display:flex;align-items:center;gap:8px;padding:2px 0;">'
        f'{svg_img_tag("brand", 28)}'
        f'<div style="line-height:1.1;"><div style="font-size:1.05rem;font-weight:800;color:#1F1F1F;">'
        f'Script <span style="color:#B45309;">Mandi</span></div>'
        f'<div style="font-size:0.68rem;color:#5F6368;font-weight:600;">{html.escape(page_label)}</div></div></div>'
    )

def render_glossy_social_html(tg_url: str, ig_url: str, fb_url: str) -> str:
    cards = []
    for key, label, url in (("telegram", "Telegram", tg_url), ("instagram", "Instagram", ig_url), ("facebook", "Facebook", fb_url)):
        clean_u = str(url or "").strip()
        if clean_u and not clean_u.startswith(("http://", "https://")):
            clean_u = "https://" + clean_u
        href = html.escape(clean_u, quote=True) if clean_u else "#"
        target = 'target="_blank" rel="noopener"' if clean_u else ""
        status = "जुड़ें ➡️" if clean_u else "जल्द आ रहा है"
        cards.append(
            f'<a href="{href}" {target} style="flex:1 1 110px;text-decoration:none;background:#FFFFFF;'
            f'border:1px solid #DADCE0;border-radius:16px;padding:0.9rem 0.5rem;text-align:center;'
            f'box-shadow:0 4px 12px rgba(15,23,42,0.06);">'
            f'<div style="margin-bottom:0.45rem;">{svg_img_tag(key, 56)}</div>'
            f'<div style="font-size:0.92rem;font-weight:800;color:#1F1F1F;">{label}</div>'
            f'<div style="font-size:0.74rem;font-weight:700;color:#B45309;margin-top:2px;">{status}</div></a>'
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

@st.cache_data(ttl=180, show_spinner=False)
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
        au = c.execute("SELECT id,name,dp_b64,pen_name,bio,genres,languages,experience,social_links FROM sm_users WHERE id=?", (int(aid),)).fetchone()
        rows = c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,price,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC", (int(aid),)).fetchall()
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

def invalidate_user_cache():
    st.session_state.pop("_cached_user_row", None)
    st.session_state.pop("_cached_user_ts", None)

@st.cache_resource(show_spinner=False)
def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', withdrawal_password TEXT DEFAULT '', password_hash TEXT NOT NULL, wallet_balance INTEGER DEFAULT 0, wallet_paise INTEGER DEFAULT 0, sub_expires_at TEXT DEFAULT '', dp_b64 TEXT DEFAULT '', pen_name TEXT DEFAULT '', bio TEXT DEFAULT '', genres TEXT DEFAULT '', languages TEXT DEFAULT '', experience TEXT DEFAULT '', social_links TEXT DEFAULT '', full_name TEXT DEFAULT '', dob_age TEXT DEFAULT '', address_village TEXT DEFAULT '', address_city TEXT DEFAULT '', address_district TEXT DEFAULT '', address_state TEXT DEFAULT '', pincode TEXT DEFAULT '', referral_code TEXT DEFAULT '', referred_by INTEGER, referral_deals_used INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Script', sub_category TEXT DEFAULT '', subject TEXT DEFAULT 'माइक्रो-ड्रामा', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', is_enrolled_sub INTEGER DEFAULT 0, sub_page_reads INTEGER DEFAULT 0, edit_month TEXT DEFAULT '', monthly_edits INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Script', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, orig_amount INTEGER DEFAULT 0, discount_amount INTEGER DEFAULT 0, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, seller_earning INTEGER NOT NULL, referrer_id INTEGER, referral_commission INTEGER DEFAULT 0, referral_rewarded INTEGER DEFAULT 0, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', refund_phone TEXT DEFAULT '', refund_status TEXT DEFAULT 'none', refunded_at TEXT DEFAULT '', screenshot_b64 TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS subscription_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, amount INTEGER NOT NULL, payment_method TEXT NOT NULL DEFAULT 'upi', utr_number TEXT NOT NULL UNIQUE, screenshot_b64 TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', days INTEGER NOT NULL DEFAULT 30, created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS page_reads (id INTEGER PRIMARY KEY AUTOINCREMENT, reader_id INTEGER NOT NULL, script_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, page_no INTEGER NOT NULL, duration_sec INTEGER NOT NULL, rate_paise INTEGER NOT NULL, read_date TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, req_type TEXT NOT NULL, amount INTEGER NOT NULL, upi_or_utr TEXT NOT NULL, screenshot_b64 TEXT DEFAULT '', status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Monthly 1st Auto-Payout)', req_date TEXT DEFAULT '', payout_month TEXT DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS order_proof_archive (id INTEGER PRIMARY KEY AUTOINCREMENT, orig_order_id INTEGER NOT NULL UNIQUE, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, refund_phone TEXT DEFAULT '', utr_number TEXT NOT NULL, payment_method TEXT DEFAULT 'upi', amount INTEGER NOT NULL, payment_status TEXT NOT NULL, refund_status TEXT DEFAULT 'none', unlock_code TEXT DEFAULT '', order_created_at TEXT DEFAULT '', refunded_at TEXT DEFAULT '', archived_at TEXT NOT NULL, note TEXT DEFAULT '')")

        _add_cols(c, "sm_users", [("withdrawal_password", "TEXT DEFAULT ''"), ("wallet_paise", "INTEGER DEFAULT 0"), ("sub_expires_at", "TEXT DEFAULT ''"), ("dp_b64", "TEXT DEFAULT ''"), ("pen_name", "TEXT DEFAULT ''"), ("bio", "TEXT DEFAULT ''"), ("genres", "TEXT DEFAULT ''"), ("languages", "TEXT DEFAULT ''"), ("experience", "TEXT DEFAULT ''"), ("social_links", "TEXT DEFAULT ''"), ("full_name", "TEXT DEFAULT ''"), ("dob_age", "TEXT DEFAULT ''"), ("address_village", "TEXT DEFAULT ''"), ("address_city", "TEXT DEFAULT ''"), ("address_district", "TEXT DEFAULT ''"), ("address_state", "TEXT DEFAULT ''"), ("pincode", "TEXT DEFAULT ''"), ("referral_code", "TEXT DEFAULT ''"), ("referred_by", "INTEGER"), ("referral_deals_used", "INTEGER DEFAULT 0")])
        _add_cols(c, "scripts", [("item_type", "TEXT DEFAULT 'Script'"), ("sub_category", "TEXT DEFAULT ''"), ("subject", "TEXT DEFAULT 'माइक्रो-ड्रामा'"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_path", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''"), ("is_enrolled_sub", "INTEGER DEFAULT 0"), ("sub_page_reads", "INTEGER DEFAULT 0"), ("edit_month", "TEXT DEFAULT ''"), ("monthly_edits", "INTEGER DEFAULT 0")])
        _add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Script'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'upi'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("orig_amount", "INTEGER DEFAULT 0"), ("discount_amount", "INTEGER DEFAULT 0"), ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0"), ("referrer_id", "INTEGER"), ("referral_commission", "INTEGER DEFAULT 0"), ("referral_rewarded", "INTEGER DEFAULT 0"), ("refund_phone", "TEXT DEFAULT ''"), ("refund_status", "TEXT DEFAULT 'none'"), ("refunded_at", "TEXT DEFAULT ''"), ("screenshot_b64", "TEXT DEFAULT ''")])
        _add_cols(c, "subscription_orders", [("screenshot_b64", "TEXT DEFAULT ''")])
        _add_cols(c, "wallet_requests", [("screenshot_b64", "TEXT DEFAULT ''")])
        _add_cols(c, "sm_withdrawals", [("req_date", "TEXT DEFAULT ''"), ("payout_month", "TEXT DEFAULT ''")])

        for k, v in [("init_v2", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"), ("commission_rate", "20"), ("admin_pass_hash", ""), ("razorpay_key_id", ""), ("razorpay_key_secret", ""), ("ref_enabled", "1"), ("ref_discount_pct", "20"), ("ref_max_deals", "2"), ("ref_min_order", "50"), ("ref_comm_pct", "10"), ("social_telegram", ""), ("social_instagram", ""), ("social_facebook", "")]:
            c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        for k, v in [("subscription_price", "199"), ("per_page_rate", "0.30")]:
            c.execute("INSERT OR IGNORE INTO settings (key,value) VALUES (?,?)", (k, v))
    return True

def normalize_cat_match(row: dict, selected_cat: str) -> bool:
    if not selected_cat or selected_cat == "सभी आइटम":
        return True
    it = str(row.get("item_type") or "").strip()
    if selected_cat == "सभी ई-बुक्स":
        return it == "eBook"
    if selected_cat == "सभी स्क्रिप्ट्स":
        return it == "Script"
    sub_cat = str(row.get("sub_category") or "").strip().lower()
    subj = str(row.get("subject") or "").strip().lower()
    sel = selected_cat.strip().lower()
    if sel == sub_cat or sel == subj:
        return True
    if selected_cat == "वीडियो स्क्रिप्ट" and ("वीडियो स्क्रिप्ट" in sub_cat or "video script" in sub_cat):
        return True
    if selected_cat == "ऑडियो स्क्रिप्ट" and ("ऑडियो स्क्रिप्ट" in sub_cat or "audio script" in sub_cat):
        return True
    if selected_cat == "माइक्रो-ड्रामा" and ("माइक्रो" in sub_cat or "micro" in sub_cat or "माइक्रो" in subj):
        return True
    if selected_cat == "यूट्यूब वीडियो" and ("यूट्यूब" in sub_cat or "youtube" in sub_cat or "यूट्यूब" in subj):
        return True
    if selected_cat == "रील्स व शॉर्ट्स" and ("रील्स" in sub_cat or "reels" in sub_cat or "रील्स" in subj):
        return True
    return False

def is_profile_complete_for_payout(u) -> tuple[bool, list[str]]:
    if not u:
        return False, ["लॉगिन आवश्यक"]
    missing = []
    if not str(rget(u, "full_name", "")).strip():
        missing.append("असली पूरा नाम")
    if len(clean_phone(rget(u, "whatsapp", ""))) != 10:
        missing.append("10-अंकों का मोबाइल")
    for fld, lbl in (("address_village", "गाँव/मोहल्ला"), ("address_city", "शहर/तहसील"), ("address_district", "ज़िला"), ("address_state", "राज्य")):
        if not str(rget(u, fld, "")).strip():
            missing.append(lbl)
    if not re.match(r"^\d{6}$", str(rget(u, "pincode", "")).strip()):
        missing.append("6-अंकों का पिन कोड")
    if "@" not in str(rget(u, "upi_id", "")).strip():
        missing.append("सही UPI ID")
    return (len(missing) == 0), missing

# =========================================================
# MONTHLY 1ST AUTO-PAYOUT SYSTEM (NO MANUAL WITHDRAWAL NEEDED)
# =========================================================
def generate_monthly_payouts(force_run: bool = False) -> tuple[int, int]:
    """हर महीने की 1 तारीख (या एडमिन बटन) पर योग्य यूज़र्स का मासिक पेआउट अपने-आप तैयार करता है।"""
    ist_now = now_ist()
    if not force_run and ist_now.day != 1:
        return 0, 0
    pm = cur_month_str()
    created_cnt, created_amt = 0, 0
    with db_session() as c:
        elig_users = c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ?", (MIN_WITHDRAW_AMT,)).fetchall()
        for u in elig_users:
            ok_p, _ = is_profile_complete_for_payout(u)
            if not ok_p:
                continue
            uid = int(u["id"])
            if c.execute("SELECT id FROM sm_withdrawals WHERE user_id=? AND payout_month=?", (uid, pm)).fetchone():
                continue
            amt = int(u["wallet_balance"] or 0)
            if amt < MIN_WITHDRAW_AMT:
                continue
            if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (amt, uid, amt)).rowcount == 1:
                c.execute(
                    "INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,payout_month,created_at) VALUES (?,?,?,?,?,?,'Pending (1st Monthly Auto-Payout)',?,?,?)",
                    (uid, rget(u, "full_name", "") or u["name"], u["email"], u["whatsapp"], u["upi_id"], amt, today_iso(), pm, now_str()),
                )
                c.execute(
                    "INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)",
                    (uid, -amt, f"Monthly Auto-Payout ({pm}) -> {u['upi_id']}", now_str()),
                )
                created_cnt += 1
                created_amt += amt
    if created_cnt > 0:
        invalidate_user_cache()
    return created_cnt, created_amt

def get_monthly_payout_preview() -> tuple[list[dict], list[dict]]:
    ready, incomplete = [], []
    with db_session() as c:
        rows = c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ? ORDER BY wallet_balance DESC", (MIN_WITHDRAW_AMT,)).fetchall()
        for r in rows:
            d = dict(r)
            ok_p, miss = is_profile_complete_for_payout(d)
            if ok_p:
                ready.append(d)
            else:
                d["_missing"] = miss
                incomplete.append(d)
    return ready, incomplete

# =========================================================
# WORKING NOTIFICATION BELL DATA
# =========================================================
def get_user_notifications(user) -> tuple[list[dict], int]:
    if not user:
        return [], 0
    uid = int(user["id"])
    alerts = []
    with db_session() as c:
        for o in c.execute("SELECT id,script_title,amount,payment_status,refund_status,unlock_code,created_at,approved_at FROM orders WHERE buyer_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall():
            st_o = str(o["payment_status"] or "").lower()
            if st_o == "approved":
                alerts.append({"icon": "✅", "title": f"ऑर्डर #{o['id']} अप्रूव्ड: {o['script_title'][:28]}", "msg": f"अनलॉक कोड: {o['unlock_code']} (₹{o['amount']})", "time": o["approved_at"] or o["created_at"]})
            elif st_o == "rejected":
                rst = "रिफंड पूरा हुआ" if o["refund_status"] == "refunded" else "रिफंड प्रोसेस में"
                alerts.append({"icon": "🔄", "title": f"ऑर्डर #{o['id']} रिजेक्ट ({rst})", "msg": f"₹{o['amount']} रिफंड अपडेट देखें।", "time": o["created_at"]})
            else:
                alerts.append({"icon": "⏳", "title": f"ऑर्डर #{o['id']} Pending", "msg": f"{o['script_title'][:28]} — एडमिन जांच जारी।", "time": o["created_at"]})

        for s in c.execute("SELECT id,title,status,reject_reason,created_at FROM scripts WHERE seller_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall():
            ss = str(s["status"] or "").lower()
            if ss == "approved":
                alerts.append({"icon": "📢", "title": f"पोस्ट लाइव हुई: {s['title'][:28]}", "msg": "आपकी रचना अब बाज़ार में उपलब्ध है।", "time": s["created_at"]})
            elif ss == "rejected":
                alerts.append({"icon": "⚠️", "title": f"पोस्ट अस्वीकृत: {s['title'][:25]}", "msg": f"कारण: {s['reject_reason'] or 'नियमों के विरुद्ध'}", "time": s["created_at"]})

        for w in c.execute("SELECT id,amount,upi_id,status,payout_month,created_at,processed_at FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 4", (uid,)).fetchall():
            alerts.append({"icon": "💸", "title": f"मासिक पेआउट ₹{w['amount']} ({w['status']})", "msg": f"UPI: {w['upi_id']}", "time": w["processed_at"] or w["created_at"]})

        for l in c.execute("SELECT amount,note,created_at FROM wallet_ledger WHERE user_id=? AND note LIKE 'Referral Bonus%' ORDER BY id DESC LIMIT 3", (uid,)).fetchall():
            alerts.append({"icon": "🎁", "title": f"रेफ़रल बोनस +₹{l['amount']} मिला!", "msg": l["note"], "time": l["created_at"]})

    return alerts[:12], len(alerts)

# =========================================================
# REFERRAL, SUBSCRIPTION, MEDIA & ORDER HELPERS
# =========================================================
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
    cand = f"SM{int(uid)}{secrets.token_hex(2).upper()}"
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
    return bool(up1 and up2 and up1 == up2)

def apply_referral_code_to_user(uid: int, code: str) -> tuple[bool, str]:
    clean_c = re.sub(r"[^A-Z0-9]", "", str(code or "").strip().upper())
    if not clean_c:
        return False, "सही रेफ़रल कोड डालें।"
    with db_session() as c:
        me = c.execute("SELECT * FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not me or rget(me, "referred_by", None):
            return False, "रेफ़रल कोड पहले से लिंक है या यूज़र नहीं मिला।"
        if c.execute("SELECT id FROM orders WHERE buyer_id=? AND payment_status IN ('approved','pending') LIMIT 1", (int(uid),)).fetchone():
            return False, "रेफ़रल केवल नए यूज़र की पहली डील से पहले लागू होता है।"
        ref_u = c.execute("SELECT * FROM sm_users WHERE UPPER(referral_code)=?", (clean_c,)).fetchone()
        if not ref_u:
            return False, "❌ यह रेफ़रल कोड अमान्य है।"
        if _same_identity(me, ref_u):
            return False, "🚫 एंटी-फ़्रॉड: समान मोबाइल/ईमेल/UPI या खुद का रेफ़रल वर्जित है!"
        c.execute("UPDATE sm_users SET referred_by=? WHERE id=?", (int(ref_u["id"]), int(uid)))
    invalidate_user_cache()
    return True, f"🎉 रेफ़रल कोड {clean_c} लागू! शुरुआती डील्स पर ऑटोमैटिक छूट मिलेगी।"

def calculate_discounted_price(user, orig_price: int, promo_code: str = "") -> dict:
    rs = get_ref_settings()
    orig = max(1, int(orig_price or 0))
    res = {"orig_price": orig, "final_price": orig, "discount_amt": 0, "discount_pct": 0, "referrer_id": None, "ref_comm_amt": 0, "eligible": False, "note": ""}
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
        res["note"] = f"रेफ़रल छूट केवल ₹{rs['min_order']} या अधिक के ऑर्डर पर लागू है।"
        return res
    with db_session() as c:
        ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_by),)).fetchone()
        if not ref_u or _same_identity(user, ref_u):
            return res
    disc = int(round(orig * rs["discount_pct"] / 100.0))
    final_p = max(1, orig - disc)
    comm_amt = int(round(final_p * rs["comm_pct"] / 100.0)) if rs["comm_pct"] > 0 else 0
    res.update({"final_price": final_p, "discount_amt": orig - final_p, "discount_pct": rs["discount_pct"], "referrer_id": int(ref_by), "ref_comm_amt": comm_amt, "eligible": True, "note": f"🎁 रेफ़रल डील #{deals_used + 1}/{rs['max_deals']}: {rs['discount_pct']}% छूट लागू!"})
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
    invalidate_user_cache()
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
        return False, f"⏳ अभी {elapsed_sec} सेकंड हुए हैं। कृपया कम से कम 3 मिनट पढ़ें।"
    if int(reader_id) == int(seller_id):
        return False, "ℹ️ लेखक के स्वयं के पढ़ने पर कमाई नहीं जुड़ती।"
    rate_paise = max(1, int(round(float(rate_rs) * 100)))
    rdate = today_iso()
    with db_session() as c:
        if c.execute("SELECT id FROM page_reads WHERE reader_id=? AND script_id=? AND page_no=? AND read_date=?", (int(reader_id), int(script_id), int(page_no), rdate)).fetchone():
            return False, "✅ आज इस पेज का व्यू पहले ही गिना जा चुका है।"
        c.execute("INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,rate_paise,read_date,created_at) VALUES (?,?,?,?,?,?,?,?)", (int(reader_id), int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rate_paise, rdate, now_str()))
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
        sel = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(seller_id),)).fetchone()
        if sel:
            tot_paise = int(rget(sel, "wallet_paise", 0) or 0) + rate_paise
            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+?, wallet_paise=? WHERE id=?", (tot_paise // 100, tot_paise % 100, int(seller_id)))
            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(seller_id), tot_paise // 100, f"KDP Read (+₹{rate_paise/100:.2f}): {script_title[:20]} P.{page_no}", now_str()))
    clear_script_caches()
    invalidate_user_cache()
    return True, f"🎉 3 मिनट पूरे! लेखक को ₹{rate_paise/100:.2f} जुड़े।"

def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    return set(words) if len(words) < n else {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_and_quality(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, list[str], str]:
    all_txt, words = f"{title}\n{preview}\n{full_text}".lower(), re.findall(r"\w+", full_text.lower())
    uniq_words, warnings = set(words), []
    if len(words) < 12 or len(uniq_words) < 8:
        return True, ["❌ जानकारी बहुत कम लग रही है (कम से कम 12 सही शब्द लिखें)।"], "Spam / Low Info"
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18:
        return True, ["❌ एक ही शब्द बार-बार दोहराया गया है (Spam Detected)।"], "Repetitive Spam"
    for pat, msg in [(r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह मिला"), (r"pocket\s*fm|kukufm|pratlipi|wattpad|scribd", "दूसरे प्लेटफॉर्म का नाम मिला"), (r"https?://|www\.|t\.me/", "बाहरी लिंक मिला")]:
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
        return True, [f"🚫 कॉपीराइट ब्लॉक: पोस्ट #{match_id} से {max_sim}% समानता मिली!"], f"Blocked ({max_sim}% match)"
    if max_sim >= 35:
        warnings.append(f"पोस्ट #{match_id} से {max_sim}% समानता")
    return (False, warnings, "⚠️ " + " | ".join(warnings)) if warnings else (False, [], "✅ Safe / Original")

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
    # Fast session cache (20s TTL) to eliminate lag on UI clicks
    cached = st.session_state.get("_cached_user_row")
    cts = float(st.session_state.get("_cached_user_ts", 0.0) or 0.0)
    if cached and str(cached.get("email", "")).lower() == g_email and (time.time() - cts) < 20:
        return cached, ""

    g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
    with db_session() as c:
        row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
        if row:
            if not str(rget(row, "referral_code", "")).strip():
                generate_unique_ref_code(c, int(row["id"]))
                row = c.execute("SELECT * FROM sm_users WHERE id=?", (int(row["id"]),)).fetchone()
            out = dict(row)
        else:
            if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT:
                return None, "नए रजिस्ट्रेशन अस्थायी रूप से बंद हैं।"
            ph_key = f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}"
            nid = db_insert(c, "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,'','',?,0,0,'',?)", (g_name, ph_key, g_email, hash_pwd(secrets.token_hex(16)), now_str()))
            generate_unique_ref_code(c, nid)
            out = dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone())
    st.session_state["_cached_user_row"] = out
    st.session_state["_cached_user_ts"] = time.time()
    return out, ""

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
    st.markdown(f'<a id="upi_btn_{html.escape(key_id, quote=True)}" href="{html.escape(uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.95rem;padding:0.68rem 0.9rem;border-radius:20px;text-decoration:none;border:1px solid #D97706;margin:0.45rem 0 0.6rem 0;">📲 PhonePe / UPI ऐप से सीधे ₹{int(amt)} पेमेंट करें ➡️</a>', unsafe_allow_html=True)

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

def save_order_proof_row(c: DualConn, o, note: str = ""):
    if not o:
        return
    c.execute(
        """INSERT INTO order_proof_archive
        (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(orig_order_id) DO UPDATE SET
            refund_phone=excluded.refund_phone,payment_status=excluded.payment_status,refund_status=excluded.refund_status,
            unlock_code=excluded.unlock_code,refunded_at=excluded.refunded_at,archived_at=excluded.archived_at,
            note=CASE WHEN excluded.note!='' THEN excluded.note ELSE order_proof_archive.note END""",
        (int(o["id"]), int(rget(o, "script_id", 0) or 0), str(rget(o, "script_title", "") or ""), str(rget(o, "buyer_name", "") or ""), str(rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "utr_number", "") or ""), str(rget(o, "payment_method", "upi") or "upi"), int(rget(o, "amount", 0) or 0), str(rget(o, "payment_status", "pending") or "pending"), str(rget(o, "refund_status", "none") or "none"), str(rget(o, "unlock_code", "") or ""), str(rget(o, "created_at", "") or ""), str(rget(o, "refunded_at", "") or ""), now_str(), str(note or "")),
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
    if not force and (now_ts - float(st.session_state.get("_last_refund_cleanup_ts", 0.0) or 0.0)) < 300:
        return
    st.session_state["_last_refund_cleanup_ts"] = now_ts
    cutoff = now_ist() - timedelta(hours=24)
    try:
        with db_session() as c:
            for r in c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall():
                ts_str, dt = str(rget(r, "refunded_at", "") or "").strip(), None
                if ts_str:
                    try:
                        dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
                    except Exception:
                        dt = None
                if dt is not None and dt <= cutoff:
                    save_order_proof_row(c, r, note="Auto-archived after 24h")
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
        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:28]} (#{oid})", now_str()))
        ref_id, ref_comm, buyer_id = rget(o, "referrer_id", None), int(rget(o, "referral_commission", 0) or 0), rget(o, "buyer_id", None)
        if buyer_id and int(rget(o, "discount_amount", 0) or 0) > 0:
            c.execute("UPDATE sm_users SET referral_deals_used=COALESCE(referral_deals_used,0)+1 WHERE id=?", (int(buyer_id),))
        if ref_id and ref_comm > 0 and int(rget(o, "referral_rewarded", 0) or 0) == 0:
            ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_id),)).fetchone()
            buy_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(buyer_id),)).fetchone() if buyer_id else None
            if ref_u and (not buy_u or not _same_identity(ref_u, buy_u)):
                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (ref_comm, int(ref_id)))
                c.execute("UPDATE orders SET referral_rewarded=1 WHERE id=?", (int(oid),))
                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(ref_id), ref_comm, f"Referral Bonus (#{oid})", now_str()))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note="Approved")
    clear_script_caches()
    invalidate_user_cache()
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
    return int(rget(item, "seller_id", 0)) == int(u["id"]) or (str(rget(item, "seller_whatsapp", "")) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_"))

def _prepare_rgb(raw_bytes: bytes) -> Image.Image:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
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
    base_img = _prepare_rgb(raw_bytes)
    best_under_3k = None
    for side in (96, 84, 72, 64, 56, 48, 40, 120, 144):
        sq = ImageOps.fit(base_img, (side, side))
        for q in (82, 70, 58, 46, 36, 26, 18, 12, 92):
            buf = io.BytesIO()
            sq.save(buf, format="JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            if MIN_DP_BYTES <= len(data) <= MAX_DP_BYTES:
                return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
            if len(data) <= MAX_DP_BYTES and (best_under_3k is None or len(data) > len(best_under_3k)):
                best_under_3k = data
    if best_under_3k is None:
        buf = io.BytesIO()
        ImageOps.fit(base_img, (32, 32)).save(buf, format="JPEG", quality=10, optimize=True)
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

def render_cover(item):
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" alt="Cover" style="width:190px;height:250px;object-fit:cover;border-radius:12px;border:1.5px solid #D97706;box-shadow:0 4px 12px rgba(0,0,0,0.08);"></div>', unsafe_allow_html=True)
        return
    old_bytes = load_file(cov)
    if old_bytes:
        st.image(old_bytes, width=200)
        return
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t, sub, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "subject", ""))), html.escape(str(rget(item, "author", "")))
    itype = "📘 eBook" if rget(item, "item_type", "") == "eBook" else "🎬 Script"
    st.markdown(f'<div style="width:205px;min-height:265px;background:linear-gradient(155deg,{bg1},{bg2});border:1.5px solid {accent};border-left:8px solid {accent};border-radius:12px;padding:1rem;margin:0.45rem 0 0.8rem 0;display:flex;flex-direction:column;justify-content:space-between;"><div><div style="font-size:0.72rem;font-weight:800;color:#B45309;">{itype}</div><div style="font-size:0.76rem;color:#1F1F1F;background:#FFFFFF;display:inline-block;padding:0.15rem 0.45rem;border-radius:6px;margin-top:0.25rem;">{sub}</div></div><div style="font-size:1.12rem;font-weight:800;color:#1F1F1F;line-height:1.3;margin:0.8rem 0;">{t}</div><div style="border-top:1px solid rgba(0,0,0,0.12);padding-top:0.45rem;font-size:0.8rem;font-weight:700;color:#B45309;">✍️ {auth}</div></div>', unsafe_allow_html=True)

def render_yt_list_card(item):
    cov = str(rget(item, "cover_path", "")).strip()
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "author", "")))
    sub_lbl = str(rget(item, "sub_category", "")) if rget(item, "item_type", "") == "Script" else ""
    cat_txt, itype_icon = html.escape(sub_lbl or str(rget(item, "subject", ""))), ("📘" if rget(item, "item_type", "") == "eBook" else "🎬")
    sub_badge = '<span class="sm-subfree-badge">👑 Sub Free</span>' if int(rget(item, "is_enrolled_sub", 0) or 0) == 1 else ""
    if cov.startswith(("data:image/", "http://", "https://")):
        thumb = f'<img src="{html.escape(cov, quote=True)}" alt="Thumb" style="width:108px;height:72px;object-fit:cover;border-radius:10px;border:1px solid #DADCE0;display:block;">'
    else:
        ob = load_file(cov)
        if ob:
            thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" alt="Thumb" style="width:108px;height:72px;object-fit:cover;border-radius:10px;border:1px solid #DADCE0;display:block;">'
        else:
            thumb = f'<div style="width:108px;height:72px;border-radius:10px;background:linear-gradient(135deg,{bg1},{bg2});border:1px solid {accent};padding:6px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;"><div style="font-size:0.62rem;color:#B45309;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(rget(item, "subject", "")))}</div><div style="font-size:0.72rem;color:#1F1F1F;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
    st.markdown(f'<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div><div class="sm-yt-meta"><div class="sm-yt-title">{t}</div><div class="sm-yt-sub">{cat_txt} • ✍️ {auth}</div><div class="sm-yt-price">₹{int(rget(item, "price", 0) or 0)} <span class="sm-yt-unlock">• 🔓 {int(rget(item, "unlocks_count", 0) or 0)}</span> {sub_badge}</div></div></div>', unsafe_allow_html=True)

def render_user_refund_notice(o):
    amt = int(rget(o, "amount", 0) or 0)
    ref_ph = str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
    if str(rget(o, "refund_status", "none") or "none").lower() == "refunded":
        st.success(f"आपका ₹{amt} का रिफंड आपके नंबर {ref_ph} पर सफलतापूर्वक भेज दिया गया है।")
    else:
        st.warning(f"पेमेंट रिजेक्ट: ₹{amt} का रिफंड आपके नंबर {ref_ph} पर प्रोसेस किया जा रहा है।")

def _popup_inner_body(nid: int):
    st.markdown(f'<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;"><div style="font-size:2.6rem;">✅</div><div style="font-size:1.1rem;font-weight:800;color:#B45309;margin:0.35rem 0;">सबमिट सफल! (#{nid})</div><div style="font-size:0.9rem;color:#1F1F1F;">आपकी रचना <b>Pending</b> में भेज दी गई है। एडमिन अप्रूव करने के बाद यह लाइव हो जाएगी।</div></div>', unsafe_allow_html=True)
    if st.button("ठीक है (OK)", key=f"popup_ok_{nid}", type="primary", use_container_width=True):
        st.session_state._create_popup_id = None
        st.rerun()

if hasattr(st, "dialog"):
    @st.dialog(" ")
    def show_upload_popup(nid: int):
        _popup_inner_body(nid)
else:
    def show_upload_popup(nid: int):
        with st.container(border=True):
            _popup_inner_body(nid)

# =========================================================
# GOOGLE AI STUDIO PURE WHITE + BLACK + DEEP GOLD THEME CSS
# =========================================================
APP_CSS = """<style>
#MainMenu, footer, [data-testid="stToolbar"] { display: none !important; }
[data-testid="stHeader"] { background: #FFFFFF !important; border-bottom: 1px solid #F1F3F4 !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #FFFFFF !important; color: #1F1F1F !important; }
.block-container { max-width: 720px !important; padding: 0.4rem 0.85rem 6rem 0.85rem !important; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp li { color: #1F1F1F !important; }
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, label, label p { color: #1F1F1F !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption, small { color: #5F6368 !important; opacity: 1 !important; }

/* LEFT SIDEBAR (GOOGLE AI STUDIO STYLE DRAWER) */
[data-testid="stSidebar"], [data-testid="stSidebarContent"] {
  background-color: #FFFFFF !important; border-right: 1px solid #E0E2E7 !important; color: #1F1F1F !important;
}
[data-testid="stSidebar"] hr { border-color: #E5E7EB !important; margin: 0.45rem 0 !important; }
.sb-sec-lbl { font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; color: #5F6368; margin: 0.55rem 0 0.25rem 0.25rem; text-transform: uppercase; }
.sb-promo-card {
  background: linear-gradient(135deg, #FFFFFF, #F8FAFC); border: 1.5px solid #A8C7FA;
  border-radius: 16px; padding: 0.75rem 0.85rem; margin: 0.5rem 0;
  box-shadow: 0 2px 10px rgba(26, 115, 232, 0.08);
}
[data-testid="stSidebar"] div.stButton > button {
  justify-content: flex-start !important; text-align: left !important;
  border-radius: 22px !important; padding: 0.38rem 0.8rem !important; font-size: 0.86rem !important;
}
[data-testid="stSidebar"] div.stButton > button[kind="secondary"] {
  background: transparent !important; border: none !important; color: #1F1F1F !important;
}
[data-testid="stSidebar"] div.stButton > button[kind="secondary"]:hover { background: #F1F3F4 !important; }
[data-testid="stSidebar"] div.stButton > button[kind="primary"] {
  background: #FEF3C7 !important; color: #92400E !important; border: 1px solid #F59E0B !important; font-weight: 700 !important;
}

/* INPUTS & SELECTBOXES (CLEAN LIGHT GRAY) */
input, textarea, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="textarea"], [data-baseweb="textarea"] > div, [data-baseweb="select"] > div {
  background-color: #F8FAFC !important; color: #1F1F1F !important; border-color: #DADCE0 !important; border-radius: 12px !important;
}
[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: #1F1F1F !important; fill: #1F1F1F !important; }
input::placeholder, textarea::placeholder { color: #5F6368 !important; opacity: 1 !important; }
[data-baseweb="popover"], [data-baseweb="menu"], ul[role="listbox"] { background-color: #FFFFFF !important; border: 1px solid #DADCE0 !important; }
li[role="option"] { background-color: #FFFFFF !important; color: #1F1F1F !important; }
li[role="option"]:hover, li[role="option"][aria-selected="true"] { background-color: #EFF6FF !important; color: #1A73E8 !important; }
button[data-baseweb="tab"], button[data-baseweb="tab"] p { color: #5F6368 !important; font-weight: 600 !important; }
button[data-baseweb="tab"][aria-selected="true"], button[data-baseweb="tab"][aria-selected="true"] p { color: #B45309 !important; font-weight: 800 !important; }
[data-testid="stExpander"] { background-color: #F8FAFC !important; border: 1px solid #E0E2E7 !important; border-radius: 12px !important; }

/* ALERT BOXES FIXED (ZERO WHITE-ON-WHITE!) */
[data-testid="stAlert"], [data-testid="stAlertContainer"], div[role="alert"], div[role="alert"] > div {
  background-color: #FFFBEB !important; border-color: #F59E0B !important; color: #1F1F1F !important; border-radius: 12px !important;
}
[data-testid="stAlert"] p, [data-testid="stAlert"] span, div[role="alert"] p, div[role="alert"] span { color: #1F1F1F !important; }
[data-testid="stAlert"] strong, [data-testid="stAlert"] b, div[role="alert"] strong { color: #B45309 !important; }
[data-testid="stAlert"] svg, div[role="alert"] svg { fill: #B45309 !important; color: #B45309 !important; }

/* FILE UPLOADER (NO 200MB TEXT) */
[data-testid="stFileUploaderDropzone"] { background-color: #F8FAFC !important; border: 1.5px dashed #B45309 !important; border-radius: 12px !important; }
[data-testid="stFileUploaderDropzone"] * { color: #1F1F1F !important; }
[data-testid="stFileUploaderDropzone"] button { background-color: #1A73E8 !important; color: #FFFFFF !important; border: none !important; border-radius: 18px !important; font-weight: 600 !important; }
[data-testid="stFileUploaderDropzoneInstructions"] small { display: none !important; }

/* TOP HEADER ROW */
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) {
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important;
  gap: 0.35rem !important; background: #FFFFFF !important; border-bottom: 1px solid #E5E7EB !important;
  padding: 0.25rem 0 0.45rem 0 !important; margin-bottom: 0.5rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(1) { flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(2) { flex: 0 0 46px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(3) { flex: 0 0 48px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(4) { flex: 0 0 auto !important; max-width: 140px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) button {
  padding: 0.26rem 0.55rem !important; min-height: 2.1rem !important; font-size: 0.84rem !important;
  background: #F1F3F4 !important; border: 1px solid #DADCE0 !important; color: #1F1F1F !important; border-radius: 18px !important;
}

.sm-logo-banner { display:flex; align-items:center; gap:12px; background:#F8FAFC; border:1px solid #E0E2E7; border-left:4px solid #D97706; border-radius:14px; padding:0.75rem 1rem; margin-bottom:0.75rem; }
.sm-yt-card { display: flex; flex-direction: row; align-items: center; gap: 11px; background: #FFFFFF; border: 1px solid #E0E2E7; border-left: 4px solid #D97706; border-radius: 14px; padding: 9px 11px; margin-bottom: 5px; box-shadow: 0 2px 8px rgba(15,23,42,0.04); }
.sm-yt-thumb { flex: 0 0 108px; width: 108px; height: 72px; }
.sm-yt-meta { flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: center; }
.sm-yt-title { font-size: 0.94rem; font-weight: 700; color: #1F1F1F; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sm-yt-sub { font-size: 0.74rem; color: #B45309; font-weight: 600; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sm-yt-price { font-size: 0.88rem; font-weight: 800; color: #1A73E8; margin-top: 3px; }
.sm-yt-unlock { color: #5F6368; font-weight: 500; font-size: 0.72rem; }
.sm-subfree-badge { display: inline-block; background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; border-radius: 6px; padding: 0.06rem 0.4rem; font-size: 0.66rem; font-weight: 700; margin-left: 0.35rem; }

[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 0.35rem !important; margin-bottom: 0.65rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"]:has([class*="st-key-cardact_dot_"]) { flex: 0 0 42px !important; width: 42px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) button { padding: 0.24rem 0.45rem !important; min-height: 2rem !important; font-size: 0.78rem !important; }

/* CLEAN WHITE BOTTOM NAVIGATION (WITH RIGHT CLEARANCE FOR "MANAGE APP") */
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) {
  position: fixed !important; bottom: 0 !important; left: 50% !important; transform: translateX(-50%) !important;
  width: 100% !important; max-width: 720px !important; z-index: 9998 !important;
  background: rgba(255, 255, 255, 0.97) !important; backdrop-filter: blur(8px) !important;
  border-top: 1px solid #E0E2E7 !important; padding: 0.42rem 122px 0.5rem 0.65rem !important;
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important;
  align-items: center !important; justify-content: flex-start !important; gap: 0.45rem !important;
  box-shadow: 0 -4px 16px rgba(15, 23, 42, 0.06) !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; display: flex; justify-content: center; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"]:nth-child(2) { flex: 0 0 60px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) button { min-height: 2.25rem !important; font-size: 0.8rem !important; border-radius: 18px !important; }
[class*="st-key-bnav_create"] button {
  background: #1A73E8 !important; color: #FFFFFF !important; border: 2px solid #F59E0B !important;
  border-radius: 50% !important; width: 50px !important; height: 50px !important; min-height: 50px !important;
  padding: 0 !important; font-size: 1.55rem !important; font-weight: 800 !important;
  margin-top: -14px !important; box-shadow: 0 4px 14px rgba(26, 115, 232, 0.35) !important;
}

.sm-wallet-box, .sm-author-box { background: #F8FAFC; border: 1px solid #DADCE0; border-left: 4px solid #D97706; border-radius: 14px; padding: 0.95rem 1.05rem; margin-bottom: 0.85rem; }
.sm-reader-box { background: #FFFFFF; border: 1px solid #DADCE0; border-radius: 12px; padding: 1rem 1.05rem; line-height: 1.75; font-size: 1rem; color: #1F1F1F; white-space: pre-wrap; margin: 0.5rem 0; }
.sm-kpi-grid { display: flex; gap: 0.6rem; flex-wrap: wrap; margin: 0.6rem 0 1rem 0; }
.sm-kpi-card { flex: 1 1 140px; background: #F8FAFC; border: 1px solid #DADCE0; border-radius: 12px; padding: 0.85rem 0.9rem; text-align: center; }
.sm-kpi-lbl { font-size: 0.78rem; color: #B45309; font-weight: 700; margin-bottom: 0.2rem; }
.sm-kpi-val { font-size: 1.45rem; color: #1F1F1F; font-weight: 800; }
.sm-table-wrap { overflow-x: auto; border: 1px solid #DADCE0; border-radius: 10px; margin-top: 0.5rem; }
.sm-table { width: 100%; border-collapse: collapse; background: #FFFFFF; font-size: 0.82rem; }
.sm-table th { background: #F8FAFC; color: #B45309; padding: 0.55rem 0.45rem; text-align: left; border-bottom: 1.5px solid #DADCE0; white-space: nowrap; }
.sm-table td { color: #1F1F1F; padding: 0.5rem 0.45rem; border-bottom: 1px solid #F1F3F4; }
.sm-badge { display: inline-block; padding: 0.16rem 0.55rem; border-radius: 6px; font-size: 0.75rem; font-weight: 700; background: #EFF6FF; color: #1A73E8; border: 1px solid #BFDBFE; margin-right: 0.35rem; }
.sm-badge-dark { background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; }
.sm-badge-live { background: #D1FAE5; color: #065F46; border: 1px solid #10B981; }
div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button { background-color: #1A73E8 !important; color: #FFFFFF !important; border: none !important; border-radius: 20px !important; font-weight: 700 !important; }
div.stButton > button[kind="secondary"], [data-testid="stDownloadButton"] > button { background-color: #F1F3F4 !important; color: #1F1F1F !important; border: 1px solid #DADCE0 !important; border-radius: 20px !important; font-weight: 600 !important; }
div.stButton > button:disabled { opacity: 0.45 !important; cursor: not-allowed !important; }
</style>"""