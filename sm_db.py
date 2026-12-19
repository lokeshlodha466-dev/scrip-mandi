import base64, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, time
from contextlib import contextmanager
from datetime import datetime
import pytz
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
    from psycopg2 import pool as pg_pool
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

IST_TZ = pytz.timezone("Asia/Kolkata")
MAX_USERS_LIMIT, MAX_DOCX_BYTES, MAX_CONTENT_WORDS = 25000, 2 * 1024 * 1024, 50000
MAX_COVER_BYTES, MAX_SCREENSHOT_BYTES, MAX_EVIDENCE_BYTES = 40 * 1024, 80 * 1024, 60 * 1024
MIN_DP_BYTES, MAX_DP_BYTES = 1024, 3 * 1024
MAX_DAILY_UPLOADS, NORMAL_DAILY_UPLOADS, MAX_MONTHLY_EDITS = 5, 3, 2
COMM_RATE, DEFAULT_GSTC_RATE, DEFAULT_GW_FEE_RATE = 20, 3.0, 2.36
CHARS_PER_PAGE, HOME_PAGE_SIZE, RESERVE_LOCK_SECONDS, FAIL_LOCK_SECONDS = 1200, 12, 600, 900

CATALOG_TYPES = ["Single E-book", "Book Series", "Bundle Pack"]
SUBJECTS = [
    "Story Collections (कहानी संग्रह)",
    "Historical Tales (ऐतिहासिक कथाएँ)",
    "Creator Guides (गाइड व हैंडबुक)",
    "Self-Help & Motivation (प्रेरणा व विकास)",
    "Business & Finance (बिज़नेस गाइड)",
    "Mystery & Thriller (रहस्य व रोमांच)",
    "Education & Study (शिक्षा व अध्ययन)",
]
MENU_CATEGORIES = ["सभी पुस्तकें", "Single E-book", "Book Series", "Bundle Pack"] + SUBJECTS
REJECT_REASONS = ["कॉपीराइट कंटेंट", "अधूरी जानकारी", "कवर फोटो सही नहीं है", "अश्लील / प्रतिबंधित सामग्री", "अन्य"]
COVER_THEMES = {
    "Story Collections (कहानी संग्रह)": ("#DBEAFE", "#BFDBFE", "#1D4ED8"),
    "Historical Tales (ऐतिहासिक कथाएँ)": ("#FEF3C7", "#FDE68A", "#B45309"),
    "Creator Guides (गाइड व हैंडबुक)": ("#E0F2FE", "#BAE6FD", "#0369A1"),
    "Self-Help & Motivation (प्रेरणा व विकास)": ("#FEF9C3", "#FEF08A", "#A16207"),
    "Business & Finance (बिज़नेस गाइड)": ("#D1FAE5", "#A7F3D0", "#047857"),
    "Mystery & Thriller (रहस्य व रोमांच)": ("#F1F5F9", "#E2E8F0", "#334155"),
    "Education & Study (शिक्षा व अध्ययन)": ("#EDE9FE", "#DDD6FE", "#6D28D9"),
}

now_ist = lambda: datetime.now(IST_TZ)
now_str = lambda: now_ist().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: now_ist().strftime("%d-%m-%Y")
today_iso = lambda: now_ist().strftime("%Y-%m-%d")
cur_month_str = lambda: now_ist().strftime("%Y-%m")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
is_pg = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))

SVG_ICONS = {
    "brand": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="6" y="10" width="52" height="44" rx="12" fill="#FFFFFF" stroke="#1F1F1F" stroke-width="3.2"/><path d="M18 22h20l6 6v16H18z" fill="#FEF3C7" stroke="#B45309" stroke-width="2.5"/><path d="M24 30h14M24 36h10" stroke="#1A73E8" stroke-width="3" stroke-linecap="round"/></svg>',
    "ebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M12 12h18c4 0 6 2 6 6v34c-2-2-5-3-8-3H12z" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M52 12H34c-4 0-6 2-6 6v34c2-2 5-3 8-3h16z" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/></svg>',
    "series": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="14" width="32" height="40" rx="5" fill="#EFF6FF" stroke="#1A73E8" stroke-width="2.8"/><rect x="20" y="10" width="32" height="40" rx="5" fill="#FEF3C7" stroke="#B45309" stroke-width="2.8"/><path d="M28 22h16M28 30h12" stroke="#1F1F1F" stroke-width="2.5" stroke-linecap="round"/></svg>',
    "bundle": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="22" width="44" height="30" rx="6" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/><path d="M10 22l8-10h28l8 10z" fill="#DBEAFE" stroke="#1A73E8" stroke-width="2.8"/><path d="M32 12v40" stroke="#B45309" stroke-width="3"/></svg>',
    "bell": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M32 10c-10 0-16 7-16 17v11l-5 7h42l-5-7V27c0-10-6-17-16-17z" fill="#FEF3C7" stroke="#1F1F1F" stroke-width="3.2" stroke-linejoin="round"/><path d="M25 48a7 7 0 0014 0" fill="none" stroke="#B45309" stroke-width="3.5" stroke-linecap="round"/></svg>',
    "reports": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="10" width="48" height="44" rx="8" fill="#F8FAFC" stroke="#1F1F1F" stroke-width="3"/><rect x="17" y="34" width="7" height="12" rx="2" fill="#93C5FD"/><rect x="28" y="24" width="7" height="22" rx="2" fill="#1A73E8"/><rect x="39" y="17" width="7" height="29" rx="2" fill="#D97706"/></svg>',
    "profile": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="26" fill="#F1F5F9" stroke="#1F1F1F" stroke-width="3"/><circle cx="32" cy="24" r="9" fill="#D97706"/><path d="M16 50c3-9 9-13 16-13s13 4 16 13" fill="#1A73E8"/></svg>',
    "follow": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="25" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M32 46s-14-9-14-19a8 8 0 0114-5 8 8 0 0114 5c0 10-14 19-14 19z" fill="#F59E0B" stroke="#92400E" stroke-width="2"/></svg>',
    "telegram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#0284C7" stroke="#BAE6FD" stroke-width="3"/><path d="M47 19L15 31.5l10 3.6 3.8 11.9 5.9-6.1 9.5 7.1z" fill="#FFFFFF"/></svg>',
    "instagram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="ig2" x1="0" y1="1" x2="1" y2="0"><stop offset="0%" stop-color="#F59E0B"/><stop offset="50%" stop-color="#EC4899"/><stop offset="100%" stop-color="#6366F1"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#ig2)" stroke="#FDE68A" stroke-width="3"/><rect x="17" y="17" width="30" height="30" rx="8" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="32" cy="32" r="7" fill="none" stroke="#FFFFFF" stroke-width="3.2"/></svg>',
    "facebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#1D4ED8" stroke="#BFDBFE" stroke-width="3"/><path d="M36 52V35h6l1-7h-7v-4c0-2 1-4 4-4h3v-6h-5c-6 0-9 4-9 10v4h-5v7h5v17z" fill="#FFFFFF"/></svg>',
}

@st.cache_data(show_spinner=False)
def _svg_b64(name: str) -> str:
    return base64.b64encode(SVG_ICONS.get(name, SVG_ICONS["brand"]).encode("utf-8")).decode("ascii")

svg_img_tag = lambda name, size=28: f'<img src="data:image/svg+xml;base64,{_svg_b64(name)}" width="{size}" height="{size}" style="vertical-align:middle;display:inline-block;"/>'
render_header_logo_html = lambda page_label="E-book & Bundle Store": f'<div style="display:flex;align-items:center;gap:7px;padding:2px 0;">{svg_img_tag("brand", 26)}<div style="line-height:1.1;"><div style="font-size:1rem;font-weight:800;color:#1F1F1F;">Script <span style="color:#B45309;">Mandi</span></div><div style="font-size:0.66rem;color:#5F6368;font-weight:600;">{html.escape(page_label)}</div></div></div>'

def render_glossy_social_html(tg_url: str, ig_url: str, fb_url: str) -> str:
    cards = []
    for key, label, url in (("telegram", "Telegram", tg_url), ("instagram", "Instagram", ig_url), ("facebook", "Facebook", fb_url)):
        cu = str(url or "").strip()
        if cu and not cu.startswith(("http://", "https://")): cu = "https://" + cu
        cards.append(f'<a href="{html.escape(cu, quote=True) if cu else "#"}" {"target=_blank rel=noopener" if cu else ""} style="flex:1 1 110px;text-decoration:none;background:#FFFFFF;border:1px solid #DADCE0;border-radius:16px;padding:0.9rem 0.5rem;text-align:center;"><div style="margin-bottom:0.4rem;">{svg_img_tag(key, 54)}</div><div style="font-size:0.9rem;font-weight:800;color:#1F1F1F;">{label}</div><div style="font-size:0.74rem;font-weight:700;color:#B45309;margin-top:2px;">{"जुड़ें ➡️" if cu else "जल्द आ रहा है"}</div></a>')
    return f'<div style="display:flex;gap:0.7rem;flex-wrap:wrap;margin:0.6rem 0 1rem 0;">{"".join(cards)}</div>'

def rget(row, key: str, default=""):
    if row is None: return default
    try: val = row[key]; return default if val is None else val
    except (KeyError, IndexError, TypeError): return default

fmt_paise = lambda paise: f"₹{int(paise or 0) / 100.0:.2f}"
hash_pwd = lambda pwd: (lambda s: f"pbkdf2${s.hex()}${hashlib.pbkdf2_hmac('sha256', str(pwd).encode(), s, 150_000).hex()}")(os.urandom(16))

def verify_pwd(pwd: str, stored: str) -> bool:
    if not stored: return False
    if stored.startswith("pbkdf2$"):
        try: _, s, e = stored.split("$"); return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), bytes.fromhex(s), 150_000), bytes.fromhex(e))
        except Exception: return False
    return hmac.compare_digest(hashlib.sha256(str(pwd).strip().encode()).hexdigest(), stored)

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

@st.cache_resource(show_spinner=False)
def _get_pg_pool():
    return pg_pool.ThreadedConnectionPool(1, 8, dsn=PG_URL, connect_timeout=10)

@contextmanager
def db_session():
    if is_pg():
        p = _get_pg_pool(); raw = p.getconn()
        try:
            if raw.closed: p.putconn(raw, close=True); raw = p.getconn()
            with raw.cursor() as chk: chk.execute("SELECT 1")
        except Exception:
            try: p.putconn(raw, close=True)
            except Exception: pass
            raw = psycopg2.connect(PG_URL, connect_timeout=10)
        dc = DualConn(raw, True)
        try: yield dc; raw.commit()
        except Exception:
            try: raw.rollback()
            except Exception: pass
            raise
        finally:
            try: p.putconn(raw)
            except Exception:
                try: raw.close()
                except Exception: pass
    else:
        raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=30)
        raw.row_factory = sqlite3.Row
        try:
            raw.execute("PRAGMA journal_mode=WAL;")
            raw.execute("PRAGMA busy_timeout=30000;")
        except Exception: pass
        dc = DualConn(raw, False)
        try: yield dc; raw.commit()
        except Exception: raw.rollback(); raise
        finally: raw.close()

def db_insert(c: DualConn, sql: str, params=()) -> int:
    if c._pg: return int(c.execute(sql.rstrip(";") + " RETURNING id", params).fetchone()["id"])
    return int(c.execute(sql, params).lastrowid)

def add_cols(c: DualConn, tbl: str, cols: list[tuple[str, str]]):
    ex = {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()} if c._pg else {r["name"] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in cols:
        if n not in ex: c.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")

@st.cache_resource(show_spinner=False)
def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS platform_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', password_hash TEXT NOT NULL, pending_payout_paise INTEGER DEFAULT 0, hold_balance INTEGER DEFAULT 0, payout_hold_month TEXT DEFAULT '', hold_reason TEXT DEFAULT '', kyc_locked INTEGER DEFAULT 0, kyc_edit_unlocked INTEGER DEFAULT 0, wa_verified INTEGER DEFAULT 0, wa_verify_code TEXT DEFAULT '', is_verified_creator INTEGER DEFAULT 0, is_banned INTEGER DEFAULT 0, login_fail_count INTEGER DEFAULT 0, lock_until_ts INTEGER DEFAULT 0, active_device_token TEXT DEFAULT '', violation_strikes INTEGER DEFAULT 0, penalty_90_10 INTEGER DEFAULT 0, dp_b64 TEXT DEFAULT '', pen_name TEXT DEFAULT '', bio TEXT DEFAULT '', genres TEXT DEFAULT '', languages TEXT DEFAULT '', experience TEXT DEFAULT '', social_links TEXT DEFAULT '', full_name TEXT DEFAULT '', address_village TEXT DEFAULT '', address_city TEXT DEFAULT '', address_district TEXT DEFAULT '', address_state TEXT DEFAULT '', pincode TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Single E-book', series_name TEXT DEFAULT '', volume_no INTEGER DEFAULT 1, bundle_books TEXT DEFAULT '', subject TEXT DEFAULT 'Story Collections (कहानी संग्रह)', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, bundle_price INTEGER DEFAULT 0, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_b64 TEXT DEFAULT '', edit_month TEXT DEFAULT '', monthly_edits INTEGER DEFAULT 0, is_sold_out INTEGER DEFAULT 0, exclusive_buyer_id INTEGER, exclusive_reserve_by INTEGER, exclusive_reserve_until INTEGER DEFAULT 0, is_ai_generated INTEGER DEFAULT 0, word_count INTEGER DEFAULT 0, page_count INTEGER DEFAULT 1, copy_match_pct INTEGER DEFAULT 0, copy_orig_script_id INTEGER, copy_orig_author_id INTEGER, copy_claim_approved INTEGER DEFAULT 0, daily_upload_tier INTEGER DEFAULT 1, low_comm_perk INTEGER DEFAULT 0, avg_rating REAL DEFAULT 0.0, rating_count INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Single E-book', license_type TEXT DEFAULT 'standard', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'razorpay', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, orig_amount INTEGER DEFAULT 0, coupon_code TEXT DEFAULT '', coupon_discount INTEGER DEFAULT 0, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, gstc_amount INTEGER DEFAULT 0, gateway_fee_paise INTEGER DEFAULT 0, seller_earning INTEGER NOT NULL, seller_paise INTEGER DEFAULT 0, orig_author_id INTEGER, orig_author_earning INTEGER DEFAULT 0, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', invoice_no TEXT DEFAULT '', refund_phone TEXT DEFAULT '', refund_status TEXT DEFAULT 'none', refunded_at TEXT DEFAULT '', screenshot_b64 TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Monthly 1st Auto-Payout)', req_date TEXT DEFAULT '', payout_month TEXT DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS payout_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS order_proof_archive (id INTEGER PRIMARY KEY AUTOINCREMENT, orig_order_id INTEGER NOT NULL UNIQUE, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, refund_phone TEXT DEFAULT '', utr_number TEXT NOT NULL, payment_method TEXT DEFAULT 'razorpay', amount INTEGER NOT NULL, payment_status TEXT NOT NULL, refund_status TEXT DEFAULT 'none', unlock_code TEXT DEFAULT '', order_created_at TEXT DEFAULT '', refunded_at TEXT DEFAULT '', archived_at TEXT NOT NULL, note TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS gstc_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, script_title TEXT NOT NULL, sale_amount INTEGER NOT NULL, gstc_rate REAL NOT NULL, gstc_paise INTEGER NOT NULL, gateway_fee_paise INTEGER NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS cart_items (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, script_id INTEGER NOT NULL, license_type TEXT NOT NULL DEFAULT 'standard', created_at TEXT NOT NULL, UNIQUE(user_id, script_id, license_type))")
        c.execute("CREATE TABLE IF NOT EXISTS follows (id INTEGER PRIMARY KEY AUTOINCREMENT, follower_id INTEGER NOT NULL, creator_id INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(follower_id, creator_id))")
        c.execute("CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, buyer_id INTEGER NOT NULL, buyer_name TEXT NOT NULL, rating INTEGER NOT NULL, comment TEXT DEFAULT '', created_at TEXT NOT NULL, UNIQUE(script_id, buyer_id))")
        c.execute("CREATE TABLE IF NOT EXISTS coupons (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, discount_pct INTEGER NOT NULL, max_uses INTEGER DEFAULT 100, used_count INTEGER DEFAULT 0, active INTEGER DEFAULT 1, expires_at TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS copyright_claims (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, claimant_name TEXT NOT NULL, claimant_email TEXT NOT NULL, claimant_phone TEXT DEFAULT '', claimant_user_id INTEGER, claim_type TEXT NOT NULL, evidence_text TEXT NOT NULL, evidence_b64 TEXT DEFAULT '', status TEXT DEFAULT 'pending', admin_note TEXT DEFAULT '', created_at TEXT NOT NULL, resolved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS help_tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, user_name TEXT NOT NULL, user_email TEXT NOT NULL, subject TEXT NOT NULL, message TEXT NOT NULL, status TEXT DEFAULT 'open', admin_reply TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS admin_audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, target_info TEXT DEFAULT '', details TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS broadcast_notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, target_user_id INTEGER DEFAULT 0, title TEXT NOT NULL, message TEXT NOT NULL, expires_at_ts INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS global_alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, title TEXT NOT NULL, author_name TEXT NOT NULL, expires_at_ts INTEGER NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS change_fee_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount INTEGER NOT NULL DEFAULT 100, payment_method TEXT DEFAULT 'razorpay', utr_number TEXT NOT NULL UNIQUE, screenshot_b64 TEXT DEFAULT '', status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS security_evidence_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, user_name TEXT DEFAULT '', user_phone TEXT DEFAULT '', device_token TEXT DEFAULT '', event_type TEXT NOT NULL, target_info TEXT DEFAULT '', forfeited_paise INTEGER DEFAULT 0, action_taken TEXT NOT NULL, created_at TEXT NOT NULL)")

        add_cols(c, "sm_users", [("pending_payout_paise", "INTEGER DEFAULT 0"), ("hold_balance", "INTEGER DEFAULT 0"), ("payout_hold_month", "TEXT DEFAULT ''"), ("hold_reason", "TEXT DEFAULT ''"), ("kyc_locked", "INTEGER DEFAULT 0"), ("kyc_edit_unlocked", "INTEGER DEFAULT 0"), ("wa_verified", "INTEGER DEFAULT 0"), ("wa_verify_code", "TEXT DEFAULT ''"), ("is_verified_creator", "INTEGER DEFAULT 0"), ("is_banned", "INTEGER DEFAULT 0"), ("login_fail_count", "INTEGER DEFAULT 0"), ("lock_until_ts", "INTEGER DEFAULT 0"), ("active_device_token", "TEXT DEFAULT ''"), ("violation_strikes", "INTEGER DEFAULT 0"), ("penalty_90_10", "INTEGER DEFAULT 0"), ("dp_b64", "TEXT DEFAULT ''"), ("pen_name", "TEXT DEFAULT ''"), ("bio", "TEXT DEFAULT ''"), ("genres", "TEXT DEFAULT ''"), ("languages", "TEXT DEFAULT ''"), ("experience", "TEXT DEFAULT ''"), ("social_links", "TEXT DEFAULT ''"), ("full_name", "TEXT DEFAULT ''"), ("address_village", "TEXT DEFAULT ''"), ("address_city", "TEXT DEFAULT ''"), ("address_district", "TEXT DEFAULT ''"), ("address_state", "TEXT DEFAULT ''"), ("pincode", "TEXT DEFAULT ''")])
        add_cols(c, "scripts", [("item_type", "TEXT DEFAULT 'Single E-book'"), ("series_name", "TEXT DEFAULT ''"), ("volume_no", "INTEGER DEFAULT 1"), ("bundle_books", "TEXT DEFAULT ''"), ("subject", "TEXT DEFAULT 'Story Collections (कहानी संग्रह)'"), ("bundle_price", "INTEGER DEFAULT 0"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_b64", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''"), ("edit_month", "TEXT DEFAULT ''"), ("monthly_edits", "INTEGER DEFAULT 0"), ("is_sold_out", "INTEGER DEFAULT 0"), ("exclusive_buyer_id", "INTEGER"), ("exclusive_reserve_by", "INTEGER"), ("exclusive_reserve_until", "INTEGER DEFAULT 0"), ("is_ai_generated", "INTEGER DEFAULT 0"), ("word_count", "INTEGER DEFAULT 0"), ("page_count", "INTEGER DEFAULT 1"), ("copy_match_pct", "INTEGER DEFAULT 0"), ("copy_orig_script_id", "INTEGER"), ("copy_orig_author_id", "INTEGER"), ("copy_claim_approved", "INTEGER DEFAULT 0"), ("daily_upload_tier", "INTEGER DEFAULT 1"), ("low_comm_perk", "INTEGER DEFAULT 0"), ("avg_rating", "REAL DEFAULT 0.0"), ("rating_count", "INTEGER DEFAULT 0")])
        add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Single E-book'"), ("license_type", "TEXT DEFAULT 'standard'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'razorpay'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("orig_amount", "INTEGER DEFAULT 0"), ("coupon_code", "TEXT DEFAULT ''"), ("coupon_discount", "INTEGER DEFAULT 0"), ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0"), ("gstc_amount", "INTEGER DEFAULT 0"), ("gateway_fee_paise", "INTEGER DEFAULT 0"), ("seller_paise", "INTEGER DEFAULT 0"), ("orig_author_id", "INTEGER"), ("orig_author_earning", "INTEGER DEFAULT 0"), ("invoice_no", "TEXT DEFAULT ''"), ("refund_phone", "TEXT DEFAULT ''"), ("refund_status", "TEXT DEFAULT 'none'"), ("refunded_at", "TEXT DEFAULT ''"), ("screenshot_b64", "TEXT DEFAULT ''")])
        add_cols(c, "broadcast_notifications", [("expires_at_ts", "INTEGER DEFAULT 0")])

        # Migrate old non-compliant item types cleanly to Single E-book
        c.execute("UPDATE scripts SET item_type='Single E-book' WHERE item_type IN ('Script', 'eBook', '') OR item_type IS NULL")

        for idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_scripts_status_sold ON scripts(status, is_sold_out)",
            "CREATE INDEX IF NOT EXISTS idx_scripts_series ON scripts(series_name, volume_no)",
            "CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders(buyer_id)",
            "CREATE INDEX IF NOT EXISTS idx_orders_utr ON orders(utr_number)",
            "CREATE INDEX IF NOT EXISTS idx_follows_creator ON follows(creator_id)",
            "CREATE INDEX IF NOT EXISTS idx_bcast_user ON broadcast_notifications(target_user_id)",
            "CREATE INDEX IF NOT EXISTS idx_sec_ev_uid ON security_evidence_logs(user_id)",
        ):
            try: c.execute(idx_sql)
            except Exception: pass

        for k, v in [("init_ebook_v1", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"), ("commission_rate", "20"), ("gstc_rate", "3.0"), ("gateway_fee_rate", "2.36"), ("gstc_wallet_paise", "0"), ("admin_comm_paise", "0"), ("forfeited_paise", "0"), ("max_price_per_page", "100"), ("words_per_page", "250"), ("wa_verify_enabled", "1"), ("payout_change_fee", "100"), ("admin_pass_hash", ""), ("razorpay_key_id", ""), ("razorpay_key_secret", ""), ("social_telegram", ""), ("social_instagram", ""), ("social_facebook", "")]:
            c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
    return True

@st.cache_data(ttl=90, show_spinner=False)
def get_all_settings() -> dict:
    with db_session() as c:
        out = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings").fetchall()}
        for r in c.execute("SELECT key, value FROM platform_settings").fetchall(): out[r["key"]] = r["value"]
        return out

get_set = lambda k, d="": get_all_settings().get(k, d)

def set_set(k: str, v: str, tbl: str = "app_settings"):
    with db_session() as c:
        c.execute(f"INSERT INTO {tbl} (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    get_all_settings.clear()

def log_admin_audit(c: DualConn, action: str, target_info: str = "", details: str = ""):
    c.execute("INSERT INTO admin_audit_logs (action,target_info,details,created_at) VALUES (?,?,?,?)", (action[:80], target_info[:120], details[:300], now_str()))

def log_security_evidence(c: DualConn, uid, uname: str, uphone: str, dev_tok: str, ev_type: str, target_info: str, forfeited_paise: int, action_taken: str):
    c.execute("INSERT INTO security_evidence_logs (user_id,user_name,user_phone,device_token,event_type,target_info,forfeited_paise,action_taken,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
              (int(uid) if uid else None, str(uname or "")[:80], str(uphone or "")[:20], str(dev_tok or "")[:40], ev_type[:50], target_info[:150], int(forfeited_paise or 0), action_taken[:200], now_str()))
    c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (0,?,?,?)",
              (f"🚨 Security Alert: {ev_type}", f"User #{uid or '-'} ({uname}): {target_info} → {action_taken}", now_str()))

HIDE_STREAMLIT_CHROME_CSS = """<style>
#MainMenu, footer, [data-testid="stToolbarActions"], [data-testid="stHeaderActionElements"],
[data-testid="stMainMenu"], [data-testid="stAppDeployButton"], [data-testid="stDecoration"],
[data-testid="manage-app-button"], [data-testid="stStatusWidget"], [class*="viewerBadge"],
a[href*="github.com"], button[aria-label*="Fork"], a[title*="Fork"], a[href*="streamlit.io"], button[title*="Manage"] {
  display: none !important; visibility: hidden !important; pointer-events: none !important;
}
</style>"""

APP_CSS = """<style>
[data-testid="stHeader"] { background: rgba(255,255,255,0.96) !important; height: 2.95rem !important; border-bottom: 1px solid #F1F3F4 !important; }
[data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"], [data-testid="stExpandSidebarButton"], [data-testid="stHeader"] button[kind="header"], [data-testid="stHeader"] button[aria-label*="sidebar" i] {
  display: flex !important; visibility: visible !important; opacity: 1 !important; color: #1F1F1F !important; background-color: #F1F3F4 !important; border: 1px solid #DADCE0 !important; border-radius: 10px !important;
}
[data-testid="stSidebarCollapsedControl"] svg, [data-testid="stExpandSidebarButton"] svg { fill: #1F1F1F !important; color: #1F1F1F !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #FFFFFF !important; color: #1F1F1F !important; }
.block-container { max-width: 720px !important; padding: 3.35rem 0.85rem 95px 0.85rem !important; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp li { color: #1F1F1F !important; }
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, label, label p { color: #1F1F1F !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption, small { color: #5F6368 !important; opacity: 1 !important; }
[data-testid="stSidebar"], [data-testid="stSidebarContent"] { background-color: #FFFFFF !important; border-right: 1px solid #E0E2E7 !important; color: #1F1F1F !important; }
.sb-sec-lbl { font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; color: #5F6368; margin: 0.55rem 0 0.25rem 0.25rem; text-transform: uppercase; }
[data-testid="stSidebar"] div.stButton > button { justify-content: flex-start !important; text-align: left !important; border-radius: 22px !important; padding: 0.36rem 0.75rem !important; font-size: 0.85rem !important; }
[data-testid="stSidebar"] div.stButton > button > div { width: 100%; text-align: left !important; }
[data-testid="stSidebar"] div.stButton > button[kind="secondary"] { background: transparent !important; border: none !important; color: #1F1F1F !important; }
[data-testid="stSidebar"] div.stButton > button[kind="primary"] { background: #FEF3C7 !important; color: #92400E !important; border: 1px solid #F59E0B !important; font-weight: 700 !important; }
[data-testid="stSidebar"] div.stButton > button[kind="primary"] * { color: #92400E !important; }
input, textarea, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="textarea"], [data-baseweb="textarea"] > div, [data-baseweb="select"] > div { background-color: #F8FAFC !important; color: #1F1F1F !important; border-color: #DADCE0 !important; border-radius: 12px !important; }
[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: #1F1F1F !important; fill: #1F1F1F !important; }
[data-baseweb="popover"], [data-baseweb="menu"], ul[role="listbox"] { background-color: #FFFFFF !important; border: 1px solid #DADCE0 !important; }
li[role="option"] { background-color: #FFFFFF !important; color: #1F1F1F !important; }
button[data-baseweb="tab"][aria-selected="true"], button[data-baseweb="tab"][aria-selected="true"] p { color: #B45309 !important; font-weight: 800 !important; }
[data-testid="stExpander"] { background-color: #F8FAFC !important; border: 1px solid #E0E2E7 !important; border-radius: 12px !important; }
[data-testid="stAlert"], [data-testid="stAlertContainer"], div[role="alert"], div[role="alert"] > div { background-color: #FFFBEB !important; border-color: #F59E0B !important; color: #1F1F1F !important; border-radius: 12px !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] span, div[role="alert"] p, div[role="alert"] span { color: #1F1F1F !important; }
[data-testid="stFileUploaderDropzone"] { background-color: #F8FAFC !important; border: 1.5px dashed #B45309 !important; border-radius: 12px !important; }
[data-testid="stFileUploaderDropzone"] * { color: #1F1F1F !important; }
[data-testid="stFileUploaderDropzone"] button { background-color: #1A73E8 !important; color: #FFFFFF !important; border: none !important; border-radius: 18px !important; }
[data-testid="stFileUploaderDropzone"] button * { color: #FFFFFF !important; }
[data-testid="stFileUploaderDropzoneInstructions"] small { display: none !important; }
[data-testid="stFileUploaderDropzoneInstructions"] > div::after { content: "अधिकतम 2 MB (ऑटो 1-3 KB / हल्के रूप में कंप्रेस होगा)"; display: block !important; color: #B45309 !important; font-size: 0.78rem !important; font-weight: 700 !important; margin-top: 4px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important; gap: 0.22rem !important; background: #FFFFFF !important; border-bottom: 1px solid #E5E7EB !important; padding: 0.22rem 0 0.42rem 0 !important; margin-bottom: 0.5rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(1) { flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(2), [data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(3), [data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(4) { flex: 0 0 40px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) > [data-testid="stColumn"]:nth-child(5) { flex: 0 0 auto !important; max-width: 115px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-top_bell_btn"]) button { padding: 0.22rem 0.34rem !important; min-height: 2rem !important; font-size: 0.74rem !important; background: #F1F3F4 !important; border: 1px solid #DADCE0 !important; color: #1F1F1F !important; border-radius: 18px !important; white-space: nowrap !important; }
.sm-ticker { background: linear-gradient(90deg,#FFFBEB,#EFF6FF); border: 1.5px solid #F59E0B; border-radius: 12px; padding: 7px 10px; margin-bottom: 6px; font-size: 0.82rem; color: #1F1F1F; font-weight: 700; }
.sm-logo-banner { display:flex; align-items:center; gap:12px; background:#F8FAFC; border:1px solid #E0E2E7; border-left:4px solid #D97706; border-radius:14px; padding:0.75rem 1rem; margin-bottom:0.75rem; }
.sm-yt-card { display: flex; flex-direction: row; align-items: center; gap: 11px; background: #FFFFFF; border: 1px solid #E0E2E7; border-left: 4px solid #D97706; border-radius: 14px; padding: 9px 11px; margin-bottom: 5px; }
.sm-yt-thumb { flex: 0 0 108px; width: 108px; height: 72px; }
.sm-yt-meta { flex: 1; min-width: 0; }
.sm-yt-title { font-size: 0.94rem; font-weight: 700; color: #1F1F1F; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sm-yt-sub { font-size: 0.72rem; color: #B45309; font-weight: 600; margin-top: 3px; }
.sm-yt-price { font-size: 0.88rem; font-weight: 800; color: #1A73E8; margin-top: 3px; }
.sm-yt-unlock { color: #5F6368; font-weight: 500; font-size: 0.72rem; }
.sm-ver-badge { display: inline-block; background: #DBEAFE; color: #1D4ED8; border-radius: 6px; padding: 0.04rem 0.35rem; font-size: 0.65rem; font-weight: 700; }
.sm-best-badge { display: inline-block; background: #FEE2E2; color: #B91C1C; border-radius: 6px; padding: 0.04rem 0.35rem; font-size: 0.65rem; font-weight: 700; }
.sm-bundle-badge { display: inline-block; background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; border-radius: 6px; padding: 0.04rem 0.35rem; font-size: 0.65rem; font-weight: 700; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) { display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; gap: 0.25rem !important; margin-bottom: 0.6rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) > [data-testid="stColumn"]:has([class*="st-key-cardact_dot_"]) { flex: 0 0 38px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-cardact_"]) button { padding: 0.2rem 0.3rem !important; min-height: 1.95rem !important; font-size: 0.71rem !important; white-space: nowrap !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) { position: fixed !important; bottom: 0 !important; left: 50% !important; transform: translateX(-50%) !important; width: 100% !important; max-width: 720px !important; z-index: 9998 !important; background: rgba(255,255,255,0.97) !important; border-top: 1px solid #E0E2E7 !important; padding: 0.4rem 136px 0.48rem 0.45rem !important; display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important; justify-content: flex-start !important; gap: 0.32rem !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; display: flex; justify-content: center; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"]:nth-child(2) { flex: 0 0 50px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) button { min-height: 2.15rem !important; padding: 0.2rem 0.32rem !important; font-size: 0.74rem !important; border-radius: 18px !important; white-space: nowrap !important; }
[class*="st-key-bnav_create"] button { background: #1A73E8 !important; color: #FFFFFF !important; border: 2px solid #F59E0B !important; border-radius: 50% !important; width: 46px !important; height: 46px !important; min-height: 46px !important; padding: 0 !important; font-size: 1.5rem !important; font-weight: 800 !important; margin-top: -12px !important; }
.sm-wallet-box, .sm-author-box { background: #F8FAFC; border: 1px solid #DADCE0; border-left: 4px solid #D97706; border-radius: 14px; padding: 0.95rem 1.05rem; margin-bottom: 0.85rem; }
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
div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button { background-color: #1A73E8 !important; color: #FFFFFF !important; border: none !important; border-radius: 20px !important; font-weight: 700 !important; }
div.stButton > button[kind="primary"] *, div[data-testid="stFormSubmitButton"] > button * { color: #FFFFFF !important; }
div.stButton > button[kind="secondary"], [data-testid="stDownloadButton"] > button { background-color: #F1F3F4 !important; color: #1F1F1F !important; border: 1px solid #DADCE0 !important; border-radius: 20px !important; font-weight: 600 !important; }
div.stButton > button:disabled { opacity: 0.45 !important; cursor: not-allowed !important; }
</style>"""