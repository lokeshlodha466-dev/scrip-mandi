import base64, hashlib, hmac, json, os, re, secrets, sqlite3, zlib
from contextlib import contextmanager
import streamlit as st

try:
    import psycopg2, psycopg2.extras
    from psycopg2 import pool as pg_pool
    HAS_PG = True
except ImportError:
    HAS_PG = False

from sm_config import (
    COMM_RATE, DEFAULT_APP_SUB_PCT, DEFAULT_AUTH_SUB_PCT, DEFAULT_GSTC_RATE,
    DEFAULT_GW_FEE_RATE, DEFAULT_MAX_PAGE_PAISE, DEFAULT_PLANS, SCHEMA_VERSION,
    now_str, safe_int,
)

DB_FILE = os.getenv("SCRIPT_MANDI_DB_PATH", "script_mandi_final.db")
UPLOAD_DIR = os.getenv("SCRIPT_MANDI_UPLOAD_DIR", "uploads")
PG_URL = os.getenv("DATABASE_URL", "").strip()
try:
    if "DATABASE_URL" in st.secrets and not PG_URL:
        PG_URL = str(st.secrets["DATABASE_URL"]).strip()
except Exception:
    pass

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
            return hmac.compare_digest(
                hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), bytes.fromhex(s), 150_000),
                bytes.fromhex(e),
            )
        except Exception:
            return False
    return hmac.compare_digest(hashlib.sha256(str(pwd).strip().encode()).hexdigest(), stored)

def compress_content_zlib(text: str) -> str:
    raw = str(text or "").strip()
    if len(raw) <= 2500:
        return raw
    try:
        comp = zlib.compress(raw.encode("utf-8"), level=6)
        b64 = "ZLIB:" + base64.b64encode(comp).decode("ascii")
        return b64 if len(b64) < len(raw) else raw
    except Exception:
        return raw

def decompress_content(stored: str) -> str:
    s = str(stored or "")
    if s.startswith("ZLIB:"):
        try:
            return zlib.decompress(base64.b64decode(s[5:])).decode("utf-8", errors="replace")
        except Exception:
            return s
    return s

class DualCur:
    def __init__(self, cur, pg: bool):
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
    def __init__(self, raw, pg: bool):
        self._r, self._pg = raw, pg

    def execute(self, sql: str, params=()):
        cur = self._r.cursor(cursor_factory=psycopg2.extras.RealDictCursor) if self._pg else self._r.cursor()
        return DualCur(cur, self._pg).execute(sql, params)

@st.cache_resource(show_spinner=False)
def _get_pg_pool():
    return pg_pool.ThreadedConnectionPool(1, 12, dsn=PG_URL, connect_timeout=10)

@contextmanager
def db_session():
    if is_pg():
        p = _get_pg_pool()
        raw = p.getconn()
        try:
            if raw.closed:
                p.putconn(raw, close=True)
                raw = p.getconn()
            with raw.cursor() as chk:
                chk.execute("SELECT 1")
        except Exception:
            try:
                p.putconn(raw, close=True)
            except Exception:
                pass
            raw = psycopg2.connect(PG_URL, connect_timeout=10)
        dc = DualConn(raw, True)
        try:
            yield dc
            raw.commit()
        except Exception:
            try:
                raw.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                p.putconn(raw)
            except Exception:
                try:
                    raw.close()
                except Exception:
                    pass
    else:
        raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=30)
        raw.row_factory = sqlite3.Row
        try:
            raw.execute("PRAGMA journal_mode=WAL;")
            raw.execute("PRAGMA busy_timeout=30000;")
        except Exception:
            pass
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

def add_cols(c: DualConn, tbl: str, cols: list[tuple[str, str]]):
    if c._pg:
        ex = {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()}
    else:
        ex = {r["name"] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in cols:
        if n not in ex:
            c.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")

def add_app_setting_paise(c: DualConn, key: str, delta_paise: int) -> int:
    row = c.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    cur_val = safe_int(float(row["value"]) if row else 0, 0)
    new_val = max(0, cur_val + int(delta_paise))
    c.execute("INSERT INTO app_settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(new_val)))
    return new_val

def log_admin_audit(c: DualConn, action: str, target_info: str = "", details: str = ""):
    c.execute("INSERT INTO admin_audit_logs (action,target_info,details,created_at) VALUES (?,?,?,?)", (str(action)[:80], str(target_info)[:120], str(details)[:300], now_str()))

def log_security_evidence(c: DualConn, uid, uname: str, uphone: str, dev_tok: str, ev_type: str, target_info: str, forfeited_paise: int, action_taken: str):
    """Stores security alerts ONLY in Admin security_evidence_logs — never broadcasts to normal users."""
    c.execute(
        "INSERT INTO security_evidence_logs (user_id,user_name,user_phone,device_token,event_type,target_info,forfeited_paise,action_taken,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (int(uid) if uid else None, str(uname or "")[:80], str(uphone or "")[:20], str(dev_tok or "")[:40], ev_type[:50], target_info[:150], int(forfeited_paise or 0), action_taken[:200], now_str()),
    )

def _seed_dummy_books_once(c: DualConn):
    if int(c.execute("SELECT COUNT(*) AS cnt FROM scripts").fetchone()["cnt"]) > 0:
        return
    ed = c.execute("SELECT id FROM sm_users WHERE whatsapp='9000000001'").fetchone()
    if ed:
        ed_id = int(ed["id"])
    else:
        ed_id = db_insert(
            c,
            "INSERT INTO sm_users (name,full_name,pen_name,whatsapp,email,upi_id,password_hash,is_verified_creator,bio,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("Script Mandi Editorial", "Script Mandi Editorial", "Script Mandi Originals", "9000000001", "editorial@scriptmandi.local", "", hash_pwd(secrets.token_hex(16)), 1, "आधिकारिक संपादकीय व टेस्ट ई-बुक संग्रह।", now_str()),
        )
    samples = [
        ("Single E-book", "", 1, "Historical Tales (ऐतिहासिक कथाएँ)", "Hindi (हिन्दी)", "भारत के स्वर्णिम इतिहास और वीर गाथाओं की प्रमाणिक झलक", "भारत की स्वर्णिम गाथाएँ: ऐतिहासिक संग्रह", 49, 599, 299, "अध्याय 1: प्राचीन भारत की गौरवशाली परंपराएँ और वे अनकहे किस्से जो हर पाठक को प्रेरित करते हैं।", "भारत का इतिहास अनगिनत साहस, संस्कृति और ज्ञान की कहानियों से भरा हुआ है। " * 22),
        ("Single E-book", "", 1, "Story Collections (कहानी संग्रह)", "Hindi (हिन्दी)", "जीवन, रिश्ते और प्रेरणा से जुड़ी 10 रोचक लघु कहानियाँ", "रात के मुसाफ़िर: 10 संवेदनशील कहानियाँ", 69, 699, 349, "सैंपल कथा: स्टेशन की आख़िरी बेंच पर बैठा मुसाफ़िर अपनी पुरानी डायरी खोलता है और अतीत के पन्ने जीवित हो उठते हैं।", "स्टेशन के प्लेटफॉर्म नंबर तीन पर हल्की धुंध छाई थी और जीवन की नई कहानी शुरू होने जा रही थी। " * 22),
        ("Book Series", "AI & Digital Mastery", 1, "Creator Guides (गाइड व हैंडबुक)", "Hinglish", "शुरुआत से डिजिटल रचनाकार और ई-बुक लेखक बनने की स्टेप-बाय-स्टेप गाइड", "Creator Blueprint: डिजिटल लेखन से कमाई तक (Vol. 1)", 129, 999, 499, "Free Sample: एक सफल डिजिटल गाइड लिखने के लिए पाठक की असली समस्या और समाधान की रूपरेखा कैसे तैयार करें।", "डिजिटल युग में लेखन केवल शौक नहीं बल्कि एक मजबूत करियर और नियमित आय का माध्यम बन चुका है। " * 22),
        ("Value Bundle", "Business & Self-Help Pack", 1, "Business & Finance (बिज़नेस गाइड)", "English", "3 चुनिंदा बिज़नेस, समय प्रबंधन और वित्तीय अनुशासन गाइड्स का एक वैल्यू बंडल", "Smart Wealth & Focus: 3-in-1 Value Bundle", 249, 1499, 699, "Sample Chapter: Consistent daily habits compound faster than sudden bursts of motivation in personal finance.", "Building long-term financial discipline requires clear goals, monthly tracking, and simple systems that work every single day. " * 22),
    ]
    for itype, sname, vno, subj, lang, desc, title, price, bp, pb_p, prev, full_t in samples:
        ch = hashlib.sha256(full_t.strip().lower().encode()).hexdigest()
        nid = db_insert(
            c,
            "INSERT INTO scripts (seller_id,item_type,series_name,volume_no,subject,category,language,description,title,author,price,bundle_price,paperback_price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,word_count,page_count,avg_rating,rating_count,unlocks_count,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'approved',?,?,?,?,?,?)",
            (ed_id, itype, sname, vno, subj, subj, lang, desc, title, "Script Mandi Originals", price, bp, pb_p, prev, compress_content_zlib(full_t), ch, "9000000001", "", len(full_t.split()), max(1, len(full_t.split()) // 250), 4.7, 18, 6, now_str()),
        )
        c.execute("UPDATE scripts SET book_code=? WHERE id=?", (f"SM-{nid:04d}", nid))

@st.cache_resource(show_spinner=False)
def init_db(schema_v: int = SCHEMA_VERSION):
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS platform_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sm_users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', upi_id TEXT DEFAULT '', password_hash TEXT NOT NULL, pending_payout_paise INTEGER DEFAULT 0, total_earned_paise INTEGER DEFAULT 0, hold_balance INTEGER DEFAULT 0, payout_hold_month TEXT DEFAULT '', hold_reason TEXT DEFAULT '', kyc_locked INTEGER DEFAULT 0, kyc_edit_unlocked INTEGER DEFAULT 0, wa_verified INTEGER DEFAULT 0, wa_verify_code TEXT DEFAULT '', is_verified_creator INTEGER DEFAULT 0, is_banned INTEGER DEFAULT 0, login_fail_count INTEGER DEFAULT 0, lock_until_ts INTEGER DEFAULT 0, active_device_token TEXT DEFAULT '', violation_strikes INTEGER DEFAULT 0, penalty_90_10 INTEGER DEFAULT 0, plan_tier INTEGER DEFAULT 0, sub_started_at TEXT DEFAULT '', sub_expires_at TEXT DEFAULT '', dp_b64 TEXT DEFAULT '', pen_name TEXT DEFAULT '', bio TEXT DEFAULT '', genres TEXT DEFAULT '', languages TEXT DEFAULT '', experience TEXT DEFAULT '', social_links TEXT DEFAULT '', full_name TEXT DEFAULT '', address_village TEXT DEFAULT '', address_city TEXT DEFAULT '', address_district TEXT DEFAULT '', address_state TEXT DEFAULT '', pincode TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, book_code TEXT DEFAULT '', seller_id INTEGER NOT NULL, item_type TEXT DEFAULT 'Single E-book', series_name TEXT DEFAULT '', volume_no INTEGER DEFAULT 1, bundle_books TEXT DEFAULT '', subject TEXT DEFAULT 'Story Collections (कहानी संग्रह)', language TEXT DEFAULT 'Hindi (हिन्दी)', description TEXT DEFAULT '', title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, price INTEGER NOT NULL, bundle_price INTEGER DEFAULT 0, paperback_price INTEGER DEFAULT 0, pod_link TEXT DEFAULT '', preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', reject_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, sub_page_reads INTEGER DEFAULT 0, cover_path TEXT DEFAULT '', pdf_b64 TEXT DEFAULT '', edit_month TEXT DEFAULT '', monthly_edits INTEGER DEFAULT 0, is_sold_out INTEGER DEFAULT 0, exclusive_buyer_id INTEGER, exclusive_reserve_by INTEGER, exclusive_reserve_until INTEGER DEFAULT 0, is_ai_generated INTEGER DEFAULT 0, word_count INTEGER DEFAULT 0, page_count INTEGER DEFAULT 1, copy_match_pct INTEGER DEFAULT 0, copy_orig_script_id INTEGER, copy_orig_author_id INTEGER, copy_claim_approved INTEGER DEFAULT 0, daily_upload_tier INTEGER DEFAULT 1, low_comm_perk INTEGER DEFAULT 0, avg_rating REAL DEFAULT 0.0, rating_count INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, item_type TEXT DEFAULT 'Single E-book', license_type TEXT DEFAULT 'standard', seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'razorpay', gateway_order_id TEXT DEFAULT '', amount INTEGER NOT NULL, orig_amount INTEGER DEFAULT 0, coupon_code TEXT DEFAULT '', coupon_discount INTEGER DEFAULT 0, commission_rate INTEGER NOT NULL DEFAULT 20, commission_amount INTEGER NOT NULL, admin_cut INTEGER NOT NULL DEFAULT 0, gstc_amount INTEGER DEFAULT 0, gateway_fee_paise INTEGER DEFAULT 0, seller_earning INTEGER NOT NULL, seller_paise INTEGER DEFAULT 0, orig_author_id INTEGER, orig_author_earning INTEGER DEFAULT 0, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', invoice_no TEXT DEFAULT '', refund_phone TEXT DEFAULT '', refund_status TEXT DEFAULT 'none', refunded_at TEXT DEFAULT '', screenshot_b64 TEXT DEFAULT '', created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS subscription_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, plan_tier INTEGER DEFAULT 2, plan_name TEXT DEFAULT 'Monthly Premium', amount INTEGER NOT NULL, payment_method TEXT NOT NULL DEFAULT 'razorpay', gateway_order_id TEXT DEFAULT '', utr_number TEXT NOT NULL UNIQUE, invoice_no TEXT DEFAULT '', refund_status TEXT DEFAULT 'none', screenshot_b64 TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', hours INTEGER NOT NULL DEFAULT 720, created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS page_reads (id INTEGER PRIMARY KEY AUTOINCREMENT, reader_id INTEGER NOT NULL, script_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, page_no INTEGER NOT NULL, duration_sec INTEGER NOT NULL, read_date TEXT NOT NULL, read_month TEXT DEFAULT '', settled INTEGER DEFAULT 0, settled_paise INTEGER DEFAULT 0, created_at TEXT NOT NULL, UNIQUE(reader_id, script_id, page_no, read_date))")
        c.execute("CREATE TABLE IF NOT EXISTS reading_progress (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, script_id INTEGER NOT NULL, current_page INTEGER DEFAULT 1, total_pages INTEGER DEFAULT 1, last_read_at TEXT NOT NULL, UNIQUE(user_id, script_id))")
        c.execute("CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, script_id INTEGER NOT NULL, page_no INTEGER NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL, UNIQUE(user_id, script_id, page_no))")
        c.execute("CREATE TABLE IF NOT EXISTS sm_withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_email TEXT DEFAULT '', user_whatsapp TEXT DEFAULT '', upi_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'Pending (Monthly 1st Auto-Payout)', req_date TEXT DEFAULT '', payout_month TEXT DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS payout_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount INTEGER NOT NULL, amount_paise INTEGER DEFAULT 0, note TEXT NOT NULL, created_at TEXT NOT NULL)")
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

        # Full Schema Migrations on ALL tables (prevents crashes on existing Supabase DBs)
        add_cols(c, "sm_users", [("pending_payout_paise", "INTEGER DEFAULT 0"), ("total_earned_paise", "INTEGER DEFAULT 0"), ("hold_balance", "INTEGER DEFAULT 0"), ("payout_hold_month", "TEXT DEFAULT ''"), ("hold_reason", "TEXT DEFAULT ''"), ("kyc_locked", "INTEGER DEFAULT 0"), ("kyc_edit_unlocked", "INTEGER DEFAULT 0"), ("wa_verified", "INTEGER DEFAULT 0"), ("wa_verify_code", "TEXT DEFAULT ''"), ("is_verified_creator", "INTEGER DEFAULT 0"), ("is_banned", "INTEGER DEFAULT 0"), ("login_fail_count", "INTEGER DEFAULT 0"), ("lock_until_ts", "INTEGER DEFAULT 0"), ("active_device_token", "TEXT DEFAULT ''"), ("violation_strikes", "INTEGER DEFAULT 0"), ("penalty_90_10", "INTEGER DEFAULT 0"), ("plan_tier", "INTEGER DEFAULT 0"), ("sub_started_at", "TEXT DEFAULT ''"), ("sub_expires_at", "TEXT DEFAULT ''"), ("dp_b64", "TEXT DEFAULT ''"), ("pen_name", "TEXT DEFAULT ''"), ("bio", "TEXT DEFAULT ''"), ("genres", "TEXT DEFAULT ''"), ("languages", "TEXT DEFAULT ''"), ("experience", "TEXT DEFAULT ''"), ("social_links", "TEXT DEFAULT ''"), ("full_name", "TEXT DEFAULT ''"), ("address_village", "TEXT DEFAULT ''"), ("address_city", "TEXT DEFAULT ''"), ("address_district", "TEXT DEFAULT ''"), ("address_state", "TEXT DEFAULT ''"), ("pincode", "TEXT DEFAULT '')"])
        add_cols(c, "scripts", [("book_code", "TEXT DEFAULT ''"), ("item_type", "TEXT DEFAULT 'Single E-book'"), ("series_name", "TEXT DEFAULT ''"), ("volume_no", "INTEGER DEFAULT 1"), ("bundle_books", "TEXT DEFAULT ''"), ("subject", "TEXT DEFAULT 'Story Collections (कहानी संग्रह)'"), ("language", "TEXT DEFAULT 'Hindi (हिन्दी)'"), ("description", "TEXT DEFAULT ''"), ("bundle_price", "INTEGER DEFAULT 0"), ("paperback_price", "INTEGER DEFAULT 0"), ("pod_link", "TEXT DEFAULT ''"), ("sub_page_reads", "INTEGER DEFAULT 0"), ("cover_path", "TEXT DEFAULT ''"), ("pdf_b64", "TEXT DEFAULT ''"), ("reject_reason", "TEXT DEFAULT ''"), ("edit_month", "TEXT DEFAULT ''"), ("monthly_edits", "INTEGER DEFAULT 0"), ("is_sold_out", "INTEGER DEFAULT 0"), ("exclusive_buyer_id", "INTEGER"), ("exclusive_reserve_by", "INTEGER"), ("exclusive_reserve_until", "INTEGER DEFAULT 0"), ("is_ai_generated", "INTEGER DEFAULT 0"), ("word_count", "INTEGER DEFAULT 0"), ("page_count", "INTEGER DEFAULT 1"), ("copy_match_pct", "INTEGER DEFAULT 0"), ("copy_orig_script_id", "INTEGER"), ("copy_orig_author_id", "INTEGER"), ("copy_claim_approved", "INTEGER DEFAULT 0"), ("daily_upload_tier", "INTEGER DEFAULT 1"), ("low_comm_perk", "INTEGER DEFAULT 0"), ("avg_rating", "REAL DEFAULT 0.0"), ("rating_count", "INTEGER DEFAULT 0")])
        add_cols(c, "orders", [("item_type", "TEXT DEFAULT 'Single E-book'"), ("license_type", "TEXT DEFAULT 'standard'"), ("buyer_id", "INTEGER"), ("payment_method", "TEXT DEFAULT 'razorpay'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("orig_amount", "INTEGER DEFAULT 0"), ("coupon_code", "TEXT DEFAULT ''"), ("coupon_discount", "INTEGER DEFAULT 0"), ("commission_rate", "INTEGER DEFAULT 20"), ("admin_cut", "INTEGER DEFAULT 0"), ("gstc_amount", "INTEGER DEFAULT 0"), ("gateway_fee_paise", "INTEGER DEFAULT 0"), ("seller_paise", "INTEGER DEFAULT 0"), ("orig_author_id", "INTEGER"), ("orig_author_earning", "INTEGER DEFAULT 0"), ("invoice_no", "TEXT DEFAULT ''"), ("refund_phone", "TEXT DEFAULT ''"), ("refund_status", "TEXT DEFAULT 'none'"), ("refunded_at", "TEXT DEFAULT ''"), ("screenshot_b64", "TEXT DEFAULT ''")])
        add_cols(c, "subscription_orders", [("plan_tier", "INTEGER DEFAULT 2"), ("plan_name", "TEXT DEFAULT 'Monthly Premium'"), ("gateway_order_id", "TEXT DEFAULT ''"), ("invoice_no", "TEXT DEFAULT ''"), ("refund_status", "TEXT DEFAULT 'none'"), ("hours", "INTEGER NOT NULL DEFAULT 720"), ("screenshot_b64", "TEXT DEFAULT ''")])
        add_cols(c, "payout_ledger", [("amount_paise", "INTEGER DEFAULT 0")])
        add_cols(c, "page_reads", [("read_month", "TEXT DEFAULT ''"), ("settled", "INTEGER DEFAULT 0"), ("settled_paise", "INTEGER DEFAULT 0")])
        add_cols(c, "broadcast_notifications", [("expires_at_ts", "INTEGER DEFAULT 0")])
        add_cols(c, "sm_withdrawals", [("user_email", "TEXT DEFAULT ''"), ("user_whatsapp", "TEXT DEFAULT ''"), ("req_date", "TEXT DEFAULT ''"), ("payout_month", "TEXT DEFAULT ''")])
        add_cols(c, "coupons", [("expires_at", "TEXT DEFAULT ''")])

        # Remove any leaked Security Alerts from public user notifications
        c.execute("DELETE FROM broadcast_notifications WHERE title LIKE '🚨 Security Alert:%'")
        c.execute("UPDATE scripts SET item_type='Value Bundle' WHERE item_type='Bundle Pack'")
        c.execute("UPDATE scripts SET item_type='Single E-book' WHERE item_type IN ('Script','eBook','') OR item_type IS NULL")
        for r in c.execute("SELECT id FROM scripts WHERE COALESCE(book_code,'')=''").fetchall():
            c.execute("UPDATE scripts SET book_code=? WHERE id=?", (f"SM-{int(r['id']):04d}", int(r["id"])))

        for idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_scripts_status_sold ON scripts(status, is_sold_out)",
            "CREATE INDEX IF NOT EXISTS idx_scripts_code ON scripts(book_code)",
            "CREATE INDEX IF NOT EXISTS idx_scripts_series ON scripts(series_name, volume_no)",
            "CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders(buyer_id)",
            "CREATE INDEX IF NOT EXISTS idx_orders_utr ON orders(utr_number)",
            "CREATE INDEX IF NOT EXISTS idx_follows_creator ON follows(creator_id)",
            "CREATE INDEX IF NOT EXISTS idx_preads_month ON page_reads(read_month, settled)",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_preads_uniq ON page_reads(reader_id, script_id, page_no, read_date)",
            "CREATE INDEX IF NOT EXISTS idx_bcast_user ON broadcast_notifications(target_user_id)",
            "CREATE INDEX IF NOT EXISTS idx_sec_ev_uid ON security_evidence_logs(user_id)",
        ):
            try:
                c.execute(idx_sql)
            except Exception:
                pass

        for pl in DEFAULT_PLANS:
            c.execute("INSERT OR IGNORE INTO platform_settings (key,value) VALUES (?,?)", (f"sub_plan_{pl['tier']}", json.dumps(pl, ensure_ascii=False)))

        defaults = [
            ("init_ebook_v5", "1"), ("cookie_secret", secrets.token_hex(32)),
            ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"),
            ("site_url", ""), ("enable_hardcopy", "0"), ("withdrawal_mode", "monthly"),
            ("commission_rate", str(COMM_RATE)), ("gstc_rate", str(DEFAULT_GSTC_RATE)),
            ("gateway_fee_rate", str(DEFAULT_GW_FEE_RATE)), ("app_sub_pct", str(DEFAULT_APP_SUB_PCT)),
            ("author_sub_pct", str(DEFAULT_AUTH_SUB_PCT)), ("max_page_rate_paise", str(DEFAULT_MAX_PAGE_PAISE)),
            ("author_page_rate_paise", "0"), ("sub_app_paise", "0"), ("author_fund_paise", "0"),
            ("gstc_wallet_paise", "0"), ("admin_comm_paise", "0"), ("forfeited_paise", "0"),
            ("max_price_per_page", "100"), ("words_per_page", "250"), ("wa_verify_enabled", "1"),
            ("payout_change_fee", "100"), ("admin_pass_hash", ""), ("razorpay_key_id", ""),
            ("razorpay_key_secret", ""), ("social_telegram", ""), ("social_instagram", ""), ("social_facebook", ""),
        ]
        for k, v in defaults:
            c.execute("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", (k, v))
        _seed_dummy_books_once(c)
    return True

@st.cache_data(ttl=120, show_spinner=False)
def get_all_settings() -> dict:
    with db_session() as c:
        out = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings").fetchall()}
        for r in c.execute("SELECT key, value FROM platform_settings").fetchall():
            out[r["key"]] = r["value"]
        return out

get_set = lambda k, d="": get_all_settings().get(k, d)

def set_set(k: str, v: str, tbl: str = "app_settings"):
    with db_session() as c:
        c.execute(f"INSERT INTO {tbl} (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    get_all_settings.clear()

def get_sub_plan(tier: int) -> dict:
    raw = get_set(f"sub_plan_{int(tier)}", "")
    if raw:
        try:
            d = json.loads(raw)
            for p in DEFAULT_PLANS:
                if p["tier"] == int(tier):
                    merged = dict(p)
                    merged.update(d)
                    return merged
            return d
        except Exception:
            pass
    for p in DEFAULT_PLANS:
        if p["tier"] == int(tier):
            return dict(p)
    return {}

get_all_sub_plans = lambda: [get_sub_plan(i) for i in (1, 2, 3)]

def get_db_storage_info() -> dict:
    limit_mb, used_mb = 1024.0, 0.0
    engine = "PostgreSQL" if is_pg() else "SQLite"
    try:
        if is_pg():
            with db_session() as c:
                row = c.execute("SELECT pg_database_size(current_database()) AS sz").fetchone()
                used_mb = float(row["sz"] or 0) / (1024.0 * 1024.0)
        elif os.path.isfile(DB_FILE):
            used_mb = float(os.path.getsize(DB_FILE)) / (1024.0 * 1024.0)
    except Exception:
        pass
    pct = min(100.0, round((used_mb / limit_mb) * 100.0, 2))
    return {"engine": engine, "used_mb": round(used_mb, 2), "limit_mb": int(limit_mb), "pct": pct}