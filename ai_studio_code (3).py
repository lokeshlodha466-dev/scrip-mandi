import base64, csv, difflib, hashlib, hmac, inspect, io, json, os, re, secrets, smtplib, sqlite3, urllib.parse, urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import pandas as pd
import streamlit as st

try:
    import qrcode
    HAS_LOCAL_QR = True
except ImportError:
    HAS_LOCAL_QR = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

DB_FILE = os.getenv("SCRIPT_MANDI_DB_PATH", "script_mandi_final.db")
BACKUP_DIR = os.getenv("SCRIPT_MANDI_BACKUP_DIR", "backups")
UPLOAD_DIR = os.getenv("SCRIPT_MANDI_UPLOAD_DIR", "uploads")
PBKDF2_ITER = 200_000

CATEGORIES = [
    "माइक्रो-ड्रामा स्क्रिप्ट", "रील्स और शॉर्ट्स स्क्रिप्ट", "यूट्यूब वीडियो स्क्रिप्ट",
    "एडिटिंग टेंप्लेट / लिंक", "पॉडकास्ट / स्टोरीटेलिंग", "शॉर्ट फिल्म / वेब सीरीज़",
]
SUBCATS = {
    "माइक्रो-ड्रामा स्क्रिप्ट": ["सामान्य", "इमोशनल / फैमिली", "सस्पेंस / थ्रिलर", "रोमांस", "मोटिवेशनल"],
    "रील्स और शॉर्ट्स स्क्रिप्ट": ["सामान्य", "वायरल हुक्स", "कॉमेडी / स्किट", "फैक्ट्स / एजुकेशन", "फाइनेंस / टेक"],
    "यूट्यूब वीडियो स्क्रिप्ट": ["सामान्य", "डॉक्यूमेंट्री", "टेक / रिव्यू", "एक्सप्लेनर", "केस स्टडी"],
    "एडिटिंग टेंप्लेट / लिंक": ["सामान्य", "CapCut / VN", "Premiere / AE", "DaVinci / LUTs", "SFX / ओवरले"],
    "पॉडकास्ट / स्टोरीटेलिंग": ["सामान्य", "हॉरर / मिस्ट्री", "ऑडियो ड्रामा", "मोनोलॉग", "इंटरव्यू"],
    "शॉर्ट फिल्म / वेब सीरीज़": ["सामान्य", "ड्रामा", "थ्रिलर / क्राइम", "कॉमेडी", "कॉलेज / यूथ"],
}
NAV_ITEMS = ["🛒 स्क्रिप्ट बाज़ार", "🔎 ऑर्डर व अनलॉक", "🛍️ खरीदार डैशबोर्ड", "✍️ स्क्रिप्ट बेचें", "💼 सेलर डैशबोर्ड", "🛡️ एडमिन पैनल", "📘 Help & नियम"]

now_str = lambda: datetime.now().strftime("%d-%m-%Y %I:%M %p")
utc_now = lambda: datetime.now(timezone.utc)

def parse_dt(s: str):
    if not s: return None
    for f in ("%d-%m-%Y %I:%M %p", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try: return datetime.strptime(str(s).strip(), f)
        except ValueError: pass
    try:
        dt = datetime.fromisoformat(str(s).strip())
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError: return None

def clean_phone(p: str) -> str:
    d = re.sub(r"\D", "", str(p or ""))
    return d[2:] if len(d) == 12 and d.startswith("91") else d

mask_phone = lambda p: f"{clean_phone(p)[:2]}******{clean_phone(p)[-2:]}" if len(clean_phone(p)) >= 10 else "******"
validate_email = lambda e: bool(e and re.match(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$", e.strip()))
normalize_content = lambda t: re.sub(r"\s+", " ", str(t or "").strip().lower())
legacy_sha256 = lambda t: hashlib.sha256(str(t).strip().encode("utf-8")).hexdigest()
gen_unlock_code = lambda: f"SM-{''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(4))}-{''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(4))}"

def validate_utr(u: str) -> tuple[bool, str]:
    c = re.sub(r"\s+", "", str(u or "")).upper()
    return (True, c) if re.match(r"^\d{12}$", c) else (False, "⚠️ कृपया सही 12 अंकों का Numeric UPI UTR डालें।")

def validate_pwd(pwd: str, min_len: int = 8) -> tuple[bool, str]:
    p = str(pwd or "")
    if len(p) < min_len: return False, f"कम से कम {min_len} अक्षर होने चाहिए।"
    if not re.search(r"[A-Za-z]", p) or not re.search(r"\d", p): return False, "कम से कम 1 अक्षर (A-Z) और 1 नंबर (0-9) ज़रूरी है।"
    if not re.search(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>/?`~]", p): return False, "कम से कम 1 स्पेशल कैरेक्टर (@, #, $, !) शामिल करें।"
    return True, ""

def validate_img(data: bytes, max_mb: int = 3) -> tuple[bool, str, str]:
    if not data or len(data) > max_mb * 1024 * 1024: return False, f"इमेज {max_mb} MB से कम होनी चाहिए।", ""
    if HAS_PIL:
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
                fmt = (im.format or "").upper()
                if fmt not in {"PNG", "JPEG", "JPG", "WEBP"}: return False, "केवल PNG/JPG/WEBP अपलोड करें।", ""
                return True, "", ("jpg" if fmt == "JPEG" else fmt.lower())
        except Exception: return False, "अमान्य इमेज फाइल।", ""
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return True, "", "png"
    if data.startswith(b"\xff\xd8\xff"): return True, "", "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP": return True, "", "webp"
    return False, "केवल वैध PNG/JPG/WEBP अपलोड करें।", ""

def save_img(folder: str, data: bytes, ext: str) -> str:
    os.makedirs(os.path.join(UPLOAD_DIR, folder), exist_ok=True)
    rel = os.path.join(folder, f"{secrets.token_hex(12)}.{ext}")
    with open(os.path.join(UPLOAD_DIR, rel), "wb") as f: f.write(data)
    return rel

def load_img(rel_path: str | None, blob: bytes | None = None):
    if rel_path and os.path.isfile(os.path.join(UPLOAD_DIR, rel_path)):
        with open(os.path.join(UPLOAD_DIR, rel_path), "rb") as f: return f.read()
    return blob

def hash_pwd(pwd: str) -> str:
    salt = os.urandom(16)
    return f"pbkdf2_sha256${salt.hex()}${hashlib.pbkdf2_hmac('sha256', str(pwd).encode(), salt, PBKDF2_ITER).hex()}"

def verify_pwd(pwd: str, stored: str) -> tuple[bool, bool]:
    if not stored: return False, False
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 3: return False, False
        try: salt, exp = bytes.fromhex(parts[1]), bytes.fromhex(parts[2])
        except ValueError: return False, False
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), salt, PBKDF2_ITER), exp), False
    ok = hmac.compare_digest(legacy_sha256(pwd), stored)
    return ok, ok

def wa_link(phone: str, msg: str):
    d = clean_phone(phone)
    num = f"91{d}" if len(d) == 10 else (d if len(d) >= 11 else None)
    return f"https://wa.me/{num}?text={urllib.parse.quote(msg)}" if num else None

def upi_qr(upi: str, amt: int, note: str):
    uri = f"upi://pay?pa={upi}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"
    if HAS_LOCAL_QR:
        qr = qrcode.QRCode(box_size=7, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def watermark_text(content: str, title: str, author: str, bname: str, bphone: str, oid) -> str:
    stmp = f"Licensed to: {bname} ({mask_phone(bphone)}) | Order #{oid} | Script Mandi"
    return f"=====================================\n{title} | लेखक: {author}\n{stmp}\n⚠️ कॉपीराइट: अनधिकृत शेयरिंग प्रतिबंधित है।\n=====================================\n\n{content}\n\n--- [{stmp}] ---"

def to_csv(rows, skip=None) -> bytes:
    if not rows: return b""
    skip = set(skip or [])
    hdr = [h for h in rows[0].keys() if h not in skip]
    out = io.StringIO(); w = csv.writer(out); w.writerow(hdr)
    for r in rows: w.writerow([r[h] for h in hdr])
    return ("\ufeff" + out.getvalue()).encode("utf-8")

def get_conn():
    if os.path.dirname(DB_FILE): os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    c = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL;"); c.execute("PRAGMA foreign_keys=ON;")
    return c

@contextmanager
def db_session():
    c = get_conn()
    try: yield c; c.commit()
    except Exception: c.rollback(); raise
    finally: c.close()

def _add_cols(cur, tbl, specs):
    ex = {r["name"] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in specs:
        if n not in ex: cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")

def get_set(k: str, d: str = "") -> str:
    with db_session() as c:
        r = c.execute("SELECT value FROM app_settings WHERE key=?", (k,)).fetchone()
        return r["value"] if r else d

def set_set(k: str, v: str):
    with db_session() as c:
        c.execute("INSERT INTO app_settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))

def log_adm(act: str, tt: str = "", tid: str = "", det: str = ""):
    with db_session() as c:
        c.execute("INSERT INTO admin_activity_logs (admin_label,action,target_type,target_id,details,created_at) VALUES ('Admin',?,?,?,?,?)", (act, str(tt), str(tid), det, now_str()))

def make_backup(prefix: str = "manual") -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bp = os.path.join(BACKUP_DIR, f"script_mandi_{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    s, d = get_conn(), sqlite3.connect(bp)
    try:
        with d: s.backup(d)
    finally: d.close(); s.close()
    for f in sorted([os.path.join(BACKUP_DIR, x) for x in os.listdir(BACKUP_DIR) if x.endswith(".db")], key=os.path.getmtime, reverse=True)[15:]:
        try: os.remove(f)
        except OSError: pass
    return bp

def list_backups() -> list[dict]:
    if not os.path.isdir(BACKUP_DIR): return []
    return [
        {"name": f, "path": os.path.join(BACKUP_DIR, f), "size_kb": round(os.path.getsize(os.path.join(BACKUP_DIR, f)) / 1024.0, 1),
         "modified": datetime.fromtimestamp(os.path.getmtime(os.path.join(BACKUP_DIR, f))).strftime("%d-%m-%Y %I:%M %p")}
        for f in sorted(os.listdir(BACKUP_DIR), reverse=True) if f.endswith(".db")
    ]

def restore_db(data: bytes) -> tuple[bool, str]:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    tmp = os.path.join(BACKUP_DIR, f"_tmp_{secrets.token_hex(4)}.db")
    try:
        with open(tmp, "wb") as f: f.write(data)
        tc = sqlite3.connect(tmp)
        try:
            chk = tc.execute("PRAGMA integrity_check;").fetchone()
            if not chk or chk[0] != "ok": return False, "डेटाबेस खराब है।"
            tbls = {r[0] for r in tc.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if not {"app_settings", "sellers", "scripts", "orders"}.issubset(tbls): return False, "अमान्य बैकअप फाइल।"
        finally: tc.close()
        if os.path.exists(DB_FILE): make_backup("pre_restore")
        s, d = sqlite3.connect(tmp), get_conn()
        try:
            with d: s.backup(d)
        finally: s.close(); d.close()
        init_db(); log_adm("DB_RESTORE", "db", "main", "Restored")
        return True, "✅ डेटाबेस रिस्टोर हो गया!"
    except Exception as e: return False, f"त्रुटि: {e}"
    finally:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except OSError: pass

def seed_demo(conn):
    t = now_str()
    conn.executemany("INSERT OR IGNORE INTO sellers (name,whatsapp,upi_id,pin_hash,is_blocked,email,bio,created_at) VALUES (?,?,?,?,0,?,?,?)", [
        ("राहुल शर्मा (Demo)", "9876500001", "rahul@upi", hash_pwd("Demo@1234"), "rahul.demo@scriptmandi.in", "माइक्रो-ड्रामा लेखक", t),
        ("प्रिया वर्मा (Demo)", "9876500002", "priya@upi", hash_pwd("Demo@1234"), "priya.demo@scriptmandi.in", "रील्स हुक्स लेखक", t),
    ])
    s1 = conn.execute("SELECT id FROM sellers WHERE whatsapp='9876500001'").fetchone()["id"]
    s2 = conn.execute("SELECT id FROM sellers WHERE whatsapp='9876500002'").fetchone()["id"]
    c1 = "सीन 1: बारिश की रात है। बूढ़ा किसान रामलाल फोन देखता है...\nआर्यन: 'बापू, अब सब ठीक होगा।' (डेमो स्क्रिप्ट)"
    c2 = "हुक 1: यह 30 सेकंड आपकी जिंदगी बदल सकते हैं।\nहुक 2: 99% लोग यह गलती करते हैं... (डेमो हुक्स)"
    conn.executemany("INSERT INTO scripts (seller_id,title,author,category,subcategory,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,is_featured,unlocks_count,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'approved',1,1,?)", [
        (s1, "इमोशनल माइक्रो-ड्रामा: किसान और बेटा", "राहुल शर्मा (Demo)", "माइक्रो-ड्रामा स्क्रिप्ट", "इमोशनल / फैमिली", 149, "बारिश की रात एक बूढ़ा किसान...", c1, legacy_sha256(normalize_content(c1)), "9876500001", "rahul@upi", t),
        (s2, "वायरल रील्स हुक्स पैक (20 लाइनें)", "प्रिया वर्मा (Demo)", "रील्स और शॉर्ट्स स्क्रिप्ट", "वायरल हुक्स", 99, "हुक 1: यह 30 सेकंड...", c2, legacy_sha256(normalize_content(c2)), "9876500002", "priya@upi", t),
    ])

def init_db(init_adm_pwd: str = ""):
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS sellers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, upi_id TEXT NOT NULL, pin_hash TEXT NOT NULL, is_blocked INTEGER DEFAULT 0, email TEXT DEFAULT '', bio TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS buyers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', password_hash TEXT NOT NULL, is_blocked INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL, category TEXT NOT NULL, subcategory TEXT DEFAULT 'सामान्य', price INTEGER NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', is_featured INTEGER DEFAULT 0, rejection_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, thumbnail_bytes BLOB, thumbnail_name TEXT, thumbnail_path TEXT DEFAULT '', sample_image_bytes BLOB, sample_image_name TEXT, sample_image_path TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, buyer_email TEXT DEFAULT '', utr_number TEXT NOT NULL UNIQUE, payment_method TEXT DEFAULT 'upi_manual', gateway_order_id TEXT, gateway_payment_id TEXT, screenshot_bytes BLOB, screenshot_name TEXT, screenshot_path TEXT DEFAULT '', screenshot_hash TEXT, amount INTEGER NOT NULL, commission_rate INTEGER NOT NULL, commission_amount INTEGER NOT NULL, seller_earning INTEGER NOT NULL, payment_status TEXT DEFAULT 'pending', failure_reason TEXT DEFAULT '', unlock_code TEXT, unlock_uses INTEGER DEFAULT 0, max_unlocks INTEGER DEFAULT 3, payout_status TEXT DEFAULT 'unpaid', payout_id INTEGER, created_at TEXT NOT NULL, approved_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS payouts (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, orders_count INTEGER NOT NULL, total_paid INTEGER NOT NULL, payout_utr TEXT NOT NULL, note TEXT, paid_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS payout_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, requested_amount INTEGER NOT NULL, status TEXT DEFAULT 'pending', admin_note TEXT DEFAULT '', payout_id INTEGER, created_at TEXT NOT NULL, processed_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS refund_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, refund_upi TEXT NOT NULL, reason TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT DEFAULT 'pending', admin_note TEXT DEFAULT '', refund_utr TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT DEFAULT '', rating INTEGER NOT NULL, comment TEXT, is_reported INTEGER DEFAULT 0, status TEXT DEFAULT 'visible', seller_reply TEXT DEFAULT '', seller_replied_at TEXT, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS disputes (id INTEGER PRIMARY KEY AUTOINCREMENT, user_role TEXT NOT NULL, user_id INTEGER, user_name TEXT NOT NULL, user_contact TEXT NOT NULL, order_id INTEGER, script_id INTEGER, category TEXT NOT NULL, subject TEXT NOT NULL, message TEXT NOT NULL, status TEXT DEFAULT 'open', admin_reply TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS login_attempts (key TEXT PRIMARY KEY, fail_count INTEGER DEFAULT 0, locked_until TEXT, updated_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS otp_tokens (id INTEGER PRIMARY KEY AUTOINCREMENT, purpose TEXT NOT NULL, target TEXT NOT NULL, otp_hash TEXT NOT NULL, attempts INTEGER DEFAULT 0, expires_at TEXT NOT NULL, used INTEGER DEFAULT 0, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS admin_activity_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, admin_label TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT DEFAULT '', target_id TEXT DEFAULT '', details TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS user_sessions (token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, user_id INTEGER NOT NULL, expires_at TEXT NOT NULL, created_at TEXT NOT NULL)")

        _add_cols(c, "sellers", [("email", "TEXT DEFAULT ''"), ("bio", "TEXT DEFAULT ''")])
        _add_cols(c, "scripts", [("subcategory", "TEXT DEFAULT 'सामान्य'"), ("is_featured", "INTEGER DEFAULT 0"), ("rejection_reason", "TEXT DEFAULT ''"), ("thumbnail_bytes", "BLOB"), ("thumbnail_name", "TEXT"), ("thumbnail_path", "TEXT DEFAULT ''"), ("sample_image_bytes", "BLOB"), ("sample_image_name", "TEXT"), ("sample_image_path", "TEXT DEFAULT ''"), ("updated_at", "TEXT")])
        _add_cols(c, "orders", [("buyer_id", "INTEGER"), ("buyer_email", "TEXT DEFAULT ''"), ("payment_method", "TEXT DEFAULT 'upi_manual'"), ("gateway_order_id", "TEXT"), ("gateway_payment_id", "TEXT"), ("screenshot_path", "TEXT DEFAULT ''"), ("screenshot_hash", "TEXT"), ("failure_reason", "TEXT DEFAULT ''")])
        _add_cols(c, "reviews", [("buyer_id", "INTEGER"), ("buyer_whatsapp", "TEXT DEFAULT ''"), ("status", "TEXT DEFAULT 'visible'"), ("seller_reply", "TEXT DEFAULT ''"), ("seller_replied_at", "TEXT")])

        for idx_sql in ("idx_orders_bwa ON orders(buyer_whatsapp)", "idx_orders_sid ON orders(seller_id)", "idx_sc_st ON scripts(status)", "idx_sc_h ON scripts(content_hash)"):
            c.execute(f"CREATE INDEX IF NOT EXISTS {idx_sql}")

        if c.execute("SELECT value FROM app_settings WHERE key='initialized'").fetchone() is None:
            defs = [
                ("initialized", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"),
                ("support_email", "support@scriptmandi.in"), ("commission_rate", "15"),
                ("admin_pass_hash", hash_pwd(init_adm_pwd) if init_adm_pwd else ""),
                ("tg_bot_token", ""), ("tg_chat_id", ""), ("payment_mode", "upi_manual"),
                ("razorpay_key_id", ""), ("razorpay_key_secret", ""), ("app_base_url", os.getenv("SCRIPT_MANDI_BASE_URL", "")),
                ("smtp_host", ""), ("smtp_port", "465"), ("smtp_user", ""), ("smtp_pass", ""),
                ("maintenance_mode", "0"), ("maintenance_msg", "सिस्टम अपडेट चल रहा है। कृपया बाद में प्रयास करें।"),
                ("demo_otp_preview", "0"), ("min_payout_amount", "100"),
            ]
            c.executemany("INSERT OR IGNORE INTO app_settings (key,value) VALUES (?,?)", defs)
            if os.getenv("SCRIPT_MANDI_SEED_DEMO", "0") == "1": seed_demo(c)
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        tp = f"script_mandi_auto_{datetime.now().strftime('%Y%m%d')}"
        if os.path.exists(DB_FILE) and not any(f.startswith(tp) and f.endswith(".db") for f in os.listdir(BACKUP_DIR)): make_backup("auto")
    except Exception: pass

def create_session(role: str, uid: int, hrs: int = 24) -> str:
    tok = secrets.token_urlsafe(32)
    with db_session() as c:
        c.execute("DELETE FROM user_sessions WHERE expires_at < ?", (utc_now().isoformat(),))
        c.execute("INSERT INTO user_sessions VALUES (?,?,?,?,?)", (legacy_sha256(tok), role, int(uid), (utc_now() + timedelta(hours=hrs)).isoformat(), utc_now().isoformat()))
    return tok

def resolve_session(tok: str):
    if not tok: return None, None
    with db_session() as c:
        r = c.execute("SELECT role, user_id, expires_at FROM user_sessions WHERE token_hash=?", (legacy_sha256(tok),)).fetchone()
        if not r: return None, None
        exp = datetime.fromisoformat(r["expires_at"])
        if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
        if utc_now() > exp:
            c.execute("DELETE FROM user_sessions WHERE token_hash=?", (legacy_sha256(tok),))
            return None, None
        return r["role"], r["user_id"]

def check_rl(key: str) -> tuple[bool, int]:
    with db_session() as c:
        r = c.execute("SELECT locked_until FROM login_attempts WHERE key=?", (key,)).fetchone()
        if not r or not r["locked_until"]: return True, 0
        ld = datetime.fromisoformat(r["locked_until"])
        if ld.tzinfo is None: ld = ld.replace(tzinfo=timezone.utc)
        if utc_now() < ld: return False, int((ld - utc_now()).total_seconds())
        c.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        return True, 0

def fail_rl(key: str, mx: int = 5, mins: int = 15) -> tuple[int, bool]:
    now = utc_now()
    with db_session() as c:
        r = c.execute("SELECT fail_count FROM login_attempts WHERE key=?", (key,)).fetchone()
        cnt = (r["fail_count"] if r else 0) + 1
        lu = (now + timedelta(minutes=mins)).isoformat() if cnt >= mx else None
        c.execute("INSERT INTO login_attempts VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET fail_count=excluded.fail_count,locked_until=excluded.locked_until,updated_at=excluded.updated_at", (key, cnt, lu, now.isoformat()))
        return max(0, mx - cnt), cnt >= mx

def clear_rate_limit(key: str):
    with db_session() as c: c.execute("DELETE FROM login_attempts WHERE key=?", (key,))

def create_otp(purpose: str, target: str) -> str:
    otp = f"{secrets.randbelow(900000) + 100000}"
    with db_session() as c:
        c.execute("UPDATE otp_tokens SET used=1 WHERE purpose=? AND target=? AND used=0", (purpose, target))
        c.execute("INSERT INTO otp_tokens (purpose,target,otp_hash,attempts,expires_at,used,created_at) VALUES (?,?,?,0,?,0,?)",
                  (purpose, target, hash_pwd(otp), (utc_now() + timedelta(minutes=10)).isoformat(), utc_now().isoformat()))
    return otp

def verify_otp(purpose: str, target: str, otp_in: str) -> tuple[bool, str]:
    with db_session() as c:
        r = c.execute("SELECT * FROM otp_tokens WHERE purpose=? AND target=? AND used=0 ORDER BY id DESC LIMIT 1", (purpose, target)).fetchone()
        if not r: return False, "सक्रिय OTP नहीं मिला। नया OTP मांगें।"
        exp = datetime.fromisoformat(r["expires_at"])
        if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
        if utc_now() > exp or r["attempts"] >= 3:
            c.execute("UPDATE otp_tokens SET used=1 WHERE id=?", (r["id"],))
            return False, "OTP समाप्त/अवरुद्ध है। नया OTP लें।"
        if verify_pwd(str(otp_in).strip(), r["otp_hash"])[0]:
            c.execute("UPDATE otp_tokens SET used=1 WHERE id=?", (r["id"],))
            return True, "OK"
        c.execute("UPDATE otp_tokens SET attempts=attempts+1 WHERE id=?", (r["id"],))
        return False, f"गलत OTP (शेष प्रयास: {2 - r['attempts']})"

def tg_alert(msg: str) -> bool:
    t, cid = get_set("tg_bot_token").strip(), get_set("tg_chat_id").strip()
    if not (t and cid): return False
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{t}/sendMessage", data=urllib.parse.urlencode({"chat_id": cid, "text": msg}).encode(), method="POST"), timeout=4) as r:
            return r.status == 200
    except Exception: return False

def send_mail(to: str, sub: str, body: str, ov: dict = None) -> bool:
    if not validate_email(to): return False
    ov = ov or {}
    h, p, u, pw = (ov.get("host") or get_set("smtp_host")).strip(), int(ov.get("port") or get_set("smtp_port", "465") or 465), (ov.get("user") or get_set("smtp_user")).strip(), (ov.get("pass") or get_set("smtp_pass")).strip()
    if not (h and u and pw): return False
    try:
        m = EmailMessage(); m["Subject"], m["From"], m["To"] = sub, u, to.strip(); m.set_content(body)
        if p == 465:
            with smtplib.SMTP_SSL(h, p, timeout=8) as s: s.login(u, pw); s.send_message(m)
        else:
            with smtplib.SMTP(h, p, timeout=8) as s: s.starttls(); s.login(u, pw); s.send_message(m)
        return True
    except Exception: return False

def rzp_creds(ov: dict = None):
    ov = ov or {}
    return (ov.get("RAZORPAY_KEY_ID") or os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")).strip(), (ov.get("RAZORPAY_KEY_SECRET") or os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")).strip()

def rzp_create_link(amt: int, desc: str, name: str, phone: str, email: str, ref_id: str, cb_url: str = "", ov: dict = None):
    kid, ksec = rzp_creds(ov)
    if not (kid and ksec): return False, {"error": "Razorpay Keys सेट नहीं हैं।"}
    pl = {"amount": int(amt) * 100, "currency": "INR", "description": desc[:200], "reference_id": ref_id[:40], "customer": {"name": name[:80], "contact": f"+91{clean_phone(phone)}"}, "notify": {"sms": False, "email": False}}
    if validate_email(email): pl["customer"]["email"] = email.strip()
    if cb_url: pl["callback_url"], pl["callback_method"] = cb_url.strip(), "get"
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.razorpay.com/v1/payment_links", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST"), timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}

def rzp_fetch_link(plink: str, ov: dict = None):
    kid, ksec = rzp_creds(ov)
    if not (kid and ksec): return False, {"error": "Razorpay Keys सेट नहीं हैं।"}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.razorpay.com/v1/payment_links/{urllib.parse.quote(plink)}", headers={"Authorization": f"Basic {auth}"}, method="GET"), timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}

def rzp_verify_sig(plink: str, ref: str, stt: str, pid: str, sig: str, ov: dict = None) -> bool:
    _, ksec = rzp_creds(ov)
    return bool(ksec and sig and hmac.compare_digest(hmac.new(ksec.encode(), f"{plink}|{ref}|{stt}|{pid}".encode(), hashlib.sha256).hexdigest(), sig))

def check_dup_script(txt: str, ignore_id=None) -> tuple[bool, str]:
    nn = normalize_content(txt); nh = legacy_sha256(nn); nl = max(1, len(nn)); nw = set(nn.split())
    with db_session() as c:
        ex = c.execute("SELECT id, title FROM scripts WHERE content_hash=? AND status NOT IN ('rejected','archived') AND id!=?", (nh, ignore_id or -1)).fetchone()
        if ex: return True, f"यह स्क्रिप्ट #{ex['id']} ('{ex['title']}') की हूबहू कॉपी है।"
        cands = c.execute("SELECT id, full_content FROM scripts WHERE status NOT IN ('rejected','archived') AND id!=? AND LENGTH(full_content) BETWEEN ? AND ?", (ignore_id or -1, int(nl * 0.5), int(nl * 2.0) + 100)).fetchall()
    for r in cands:
        no = normalize_content(r["full_content"]); ow = set(no.split())
        if nw and ow and (len(nw & ow) / len(nw | ow)) < 0.25: continue
        ratio = difflib.SequenceMatcher(None, nn, no).ratio()
        if ratio >= 0.80: return True, f"यह स्क्रिप्ट #{r['id']} से {int(ratio*100)}% मिलती-जुलती है।"
    return False, ""

def is_verified_buyer(sid: int, bid=None, bwa: str = "") -> bool:
    cw = clean_phone(bwa)
    with db_session() as c:
        if bid and cw: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND (buyer_id=? OR buyer_whatsapp=?) LIMIT 1", (sid, bid, cw)).fetchone()
        elif bid: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND buyer_id=? LIMIT 1", (sid, bid)).fetchone()
        elif cw: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND buyer_whatsapp=? LIMIT 1", (sid, cw)).fetchone()
        else: return False
    return r is not None

def approve_order(oid: int, gpid: str = None, utr: str = None) -> str:
    code = gen_unlock_code()
    with db_session() as c:
        if gpid and utr: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=?,gateway_payment_id=?,utr_number=? WHERE id=?", (code, now_str(), gpid, utr, oid))
        else: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=? WHERE id=?", (code, now_str(), oid))
    return code

def build_analytics(orders: list) -> dict:
    d, w, m = {}, {}, {}
    for o in orders:
        if o["payment_status"] != "approved": continue
        dt = parse_dt(o["approved_at"] or o["created_at"])
        if not dt: continue
        y, wk, _ = dt.isocalendar()
        for bk, k in ((d, dt.strftime("%Y-%m-%d")), (w, f"{y}-W{wk:02d}"), (m, dt.strftime("%Y-%m"))):
            bk.setdefault(k, {"period": k, "orders": 0, "gross": 0, "commission": 0, "seller_net": 0})
            bk[k]["orders"] += 1; bk[k]["gross"] += int(o["amount"]); bk[k]["commission"] += int(o["commission_amount"]); bk[k]["seller_net"] += int(o["seller_earning"])
    return {"daily": [d[k] for k in sorted(d)][-30:], "weekly": [w[k] for k in sorted(w)][-12:], "monthly": [m[k] for k in sorted(m)][-12:]}

def main():
    st.set_page_config(page_title="Script Mandi", page_icon="🎬", layout="wide", initial_sidebar_state="collapsed")
    SKW = {"width": "stretch"} if "width" in inspect.signature(st.button).parameters else {"use_container_width": True}
    rsec = {}
    try:
        for k in ("ADMIN_PASSWORD", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS"):
            if k in st.secrets: rsec[k] = str(st.secrets[k])
    except Exception: pass

    init_db(rsec.get("ADMIN_PASSWORD") or os.getenv("SCRIPT_MANDI_ADMIN_PASS", ""))
    with db_session() as c:
        cut = datetime.now() - timedelta(minutes=30)
        for r in c.execute("SELECT id,created_at FROM orders WHERE payment_method='razorpay' AND payment_status='pending'").fetchall():
            dt = parse_dt(r["created_at"])
            if dt and dt < cut: c.execute("UPDATE orders SET payment_status='expired',failure_reason='Timeout' WHERE id=?", (r["id"],))

    try: cfp = legacy_sha256(f"{st.context.headers.get('X-Forwarded-For', st.context.headers.get('Remote-Addr', 'local'))}|{st.context.headers.get('User-Agent', 'ua')}")[:12]
    except Exception: cfp = legacy_sha256("local")[:12]

    st.markdown("<style>.sm-hero{padding:1rem 1.3rem;border-radius:12px;background:linear-gradient(135deg,rgba(22,163,74,0.14),rgba(37,99,235,0.12));border:1px solid rgba(128,128,128,0.22);margin-bottom:0.8rem;}.sm-badge{display:inline-block;padding:0.15rem 0.5rem;border-radius:999px;font-size:0.78rem;font-weight:600;background:rgba(22,163,74,0.16);border:1px solid rgba(22,163,74,0.35);margin-right:0.3rem;}</style>", unsafe_allow_html=True)

    for k, v in {"unlocked": {}, "seller_id": None, "buyer_id": None, "is_admin": False, "must_chg_adm": False, "v_phone": "", "nav": NAV_ITEMS[0], "stok": ""}.items():
        if k not in st.session_state: st.session_state[k] = v

    qp = st.query_params
    if "sid" in qp and not (st.session_state.buyer_id or st.session_state.seller_id or st.session_state.is_admin):
        rl, uid = resolve_session(str(qp["sid"]))
        if rl == "buyer": st.session_state.buyer_id, st.session_state.stok = uid, str(qp["sid"])
        elif rl == "seller": st.session_state.seller_id, st.session_state.stok = uid, str(qp["sid"])
        elif rl == "admin": st.session_state.is_admin, st.session_state.stok = True, str(qp["sid"])

    ADM_UPI, ADM_WA, SUP_MAIL = get_set("admin_upi", "scriptmandi@upi"), get_set("admin_whatsapp", "9876543210"), get_set("support_email", "support@scriptmandi.in")
    COMM_RATE, MIN_PO = int(get_set("commission_rate", "15") or 15), int(get_set("min_payout_amount", "100") or 100)
    PAY_MODE, BASE_URL = get_set("payment_mode", "upi_manual"), get_set("app_base_url", "").strip()
    MAINT, MAINT_MSG = get_set("maintenance_mode", "0") == "1", get_set("maintenance_msg", "सिस्टम अपडेट चल रहा है।")
    smtp_ov = {k.replace("SMTP_", "").lower(): rsec.get(k, "") for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS")}

    def send_otp(purp: str, tgt: str, mail: str, lbl: str):
        otp = create_otp(purp, tgt); via = []
        if validate_email(mail) and send_mail(mail, "Script Mandi OTP", f"नमस्ते {lbl}, आपका OTP: {otp} (10 मिनट वैध)", smtp_ov): via.append(f"ईमेल ({mail})")
        if tg_alert(f"🔐 OTP ({purp}|{tgt}): {otp}"): via.append("Admin Telegram")
        return via, (otp if (get_set("demo_otp_preview", "0") == "1" or os.getenv("SCRIPT_MANDI_DEMO_OTP", "0") == "1") else None)

    if "razorpay_payment_link_id" in qp and "razorpay_payment_link_status" in qp:
        pl, pst, pref, ppid, psig = str(qp.get("razorpay_payment_link_id", "")), str(qp.get("razorpay_payment_link_status", "")), str(qp.get("razorpay_payment_link_reference_id", "")), str(qp.get("razorpay_payment_id", "")), str(qp.get("razorpay_signature", ""))
        with db_session() as c: orow = c.execute("SELECT * FROM orders WHERE gateway_order_id=?", (pl,)).fetchone()
        if orow and orow["payment_status"] == "pending":
            ok_a, ldata = rzp_fetch_link(pl, rsec)
            if (rzp_verify_sig(pl, pref, pst, ppid, psig, rsec) and pst == "paid") or (ok_a and ldata.get("status") == "paid"):
                pf = ppid or (ldata.get("payments", [{}])[0].get("payment_id") if ldata.get("payments") else pl)
                cd = approve_order(orow["id"], pf, pf)
                st.session_state.unlocked[orow["script_id"]] = orow["buyer_name"]; st.session_state.v_phone = orow["buyer_whatsapp"]
                tg_alert(f"💳 Razorpay सफल #{orow['id']} ₹{orow['amount']} Code:{cd}")
                st.success(f"🎉 पेमेंट सफल! अनलॉक कोड: `{cd}`")
            elif pst in ("cancelled", "expired", "failed"):
                with db_session() as c: c.execute("UPDATE orders SET payment_status='failed',failure_reason=? WHERE id=?", (pst, orow["id"]))
                st.error("❌ Razorpay पेमेंट रद्द/असफल रहा।")
        for rk in ("razorpay_payment_link_id", "razorpay_payment_link_status", "razorpay_payment_link_reference_id", "razorpay_payment_id", "razorpay_signature"):
            if rk in st.query_params: del st.query_params[rk]

    def adm_login_ui(px: str):
        sh = get_set("admin_pass_hash", "")
        if not sh:
            st.warning("🔐 पहली बार एडमिन पासवर्ड सेट करें:")
            with st.form(f"{px}_fs"):
                p1, p2 = st.text_input("नया पासवर्ड (8+ अक्षर, लेटर+नंबर+स्पेशल)*", type="password"), st.text_input("दोबारा लिखें*", type="password")
                if st.form_submit_button("सेट करें", type="primary"):
                    ok, msg = validate_pwd(p1)
                    if p1 != p2: st.error("पासवर्ड मेल नहीं खाते।")
                    elif not ok: st.error(msg)
                    else: set_set("admin_pass_hash", hash_pwd(p1)); log_adm("ADMIN_INIT_PWD"); st.session_state.is_admin = True; st.rerun()
            return
        rk = f"admin:{cfp}"; ok_rl, ws = check_rl(rk)
        if not ok_rl: st.error(f"🚫 लॉक! {(ws+59)//60} मिनट बाद प्रयास करें।"); return
        with st.form(f"{px}_lf"):
            ap, kp = st.text_input("एडमिन पासवर्ड:", type="password"), st.checkbox("लॉगिन याद रखें")
            if st.form_submit_button("🔐 लॉगिन", type="primary"):
                ok, reh = verify_pwd(ap, sh)
                if ok:
                    clear_rate_limit(rk)
                    if reh: set_set("admin_pass_hash", hash_pwd(ap))
                    if ap.strip() == "ADMIN123": st.session_state.must_chg_adm = True
                    st.session_state.is_admin = True
                    if kp: tok = create_session("admin", 1); st.session_state.stok = tok; st.query_params["sid"] = tok
                    log_adm("ADMIN_LOGIN", det=cfp); st.rerun()
                else:
                    rem, lkd = fail_rl(rk); tg_alert(f"⚠️ Admin विफल लॉगिन FP={cfp}")
                    st.error("🚫 15 मिनट लॉक!" if lkd else f"❌ गलत पासवर्ड (शेष: {rem})")

    if MAINT and not st.session_state.is_admin:
        st.markdown("<div class='sm-hero'><h1>🛠️ मेंटेनेंस मोड</h1></div>", unsafe_allow_html=True); st.warning(MAINT_MSG)
        if wa_link(ADM_WA, "सहायता चाहिए"): st.link_button("💬 WhatsApp", wa_link(ADM_WA, "सहायता चाहिए"))
        with st.expander("🛡️ एडमिन लॉगिन"): adm_login_ui("m_adm")
        st.stop()

    st.markdown("<div class='sm-hero'><h1>🎬 Script Mandi (स्क्रिप्ट मंडी)</h1><p>सुरक्षित डिजिटल स्क्रिप्ट मार्केटप्लेस</p></div>", unsafe_allow_html=True)
    page = st.radio("Nav", NAV_ITEMS, horizontal=True, key="nav", label_visibility="collapsed")
    st.divider()

    def fetch_user(tbl: str, uid):
        if not uid: return None
        with db_session() as c: return c.execute(f"SELECT * FROM {tbl} WHERE id=?", (uid,)).fetchone()

    def logout_u(role: str):
        if st.session_state.stok:
            with db_session() as c: c.execute("DELETE FROM user_sessions WHERE token_hash=?", (legacy_sha256(st.session_state.stok),))
            st.session_state.stok = ""
        if "sid" in st.query_params: del st.query_params["sid"]
        if role == "buyer": st.session_state.buyer_id = None
        elif role == "seller": st.session_state.seller_id = None
        else: st.session_state.is_admin = False
        st.rerun()

    def auth_ui(role: str, px: str):
        tbl, pcol, lbl = ("buyers", "password_hash", "खरीदार") if role == "buyer" else ("sellers", "pin_hash", "सेलर")
        t1, t2, t3 = st.tabs(["🔑 लॉगिन", "🆕 रजिस्ट्रेशन", "🔄 पासवर्ड/PIN रीसेट (OTP)"])
        with t1:
            with st.form(f"{px}_l"):
                wa, pw, kp = st.text_input("10 अंकों का WhatsApp*"), st.text_input("पासवर्ड/PIN*", type="password"), st.checkbox("लॉगिन याद रखें (24h)")
                if st.form_submit_button("लॉगिन", type="primary"):
                    cw = clean_phone(wa); rk = f"{role}:{cw}:{cfp}"; ok_rl, ws = check_rl(rk)
                    if not ok_rl: st.error(f"🚫 {(ws+59)//60} मिनट प्रतीक्षा करें।")
                    else:
                        with db_session() as c: row = c.execute(f"SELECT * FROM {tbl} WHERE whatsapp=?", (cw,)).fetchone()
                        ok, reh = verify_pwd(pw, row[pcol]) if row else (False, False)
                        if row and ok:
                            if row["is_blocked"] == 1: st.error("🚫 अकाउंट सस्पेंड है।")
                            else:
                                clear_rate_limit(rk)
                                if reh:
                                    with db_session() as c: c.execute(f"UPDATE {tbl} SET {pcol}=? WHERE id=?", (hash_pwd(pw), row["id"]))
                                if role == "buyer":
                                    with db_session() as c: c.execute("UPDATE orders SET buyer_id=? WHERE buyer_whatsapp=? AND (buyer_id IS NULL OR buyer_id=0)", (row["id"], cw))
                                    st.session_state.buyer_id = row["id"]
                                else: st.session_state.seller_id = row["id"]
                                if kp: tok = create_session(role, row["id"]); st.session_state.stok = tok; st.query_params["sid"] = tok
                                st.rerun()
                        else:
                            rem, lkd = fail_rl(rk); st.error("🚫 15 मिनट लॉक!" if lkd else f"❌ गलत जानकारी! (शेष: {rem})")
        with t2:
            with st.form(f"{px}_r", clear_on_submit=True):
                nm, wa, em = st.text_input("पूरा नाम*"), st.text_input("10 अंकों का WhatsApp*"), st.text_input("ईमेल*")
                upi = st.text_input("UPI ID*") if role == "seller" else ""
                p1, p2 = st.text_input("मजबूत पासवर्ड/PIN (8+ अक्षर, लेटर+नंबर+स्पेशल)*", type="password"), st.text_input("दोबारा लिखें*", type="password")
                if st.form_submit_button(f"{lbl} रजिस्टर करें", type="primary"):
                    cw = clean_phone(wa); okp, msgp = validate_pwd(p1)
                    if not (nm.strip() and len(cw) == 10 and validate_email(em)) or (role == "seller" and not upi.strip()): st.error("⚠️ सभी ज़रूरी जानकारी सही भरें।")
                    elif p1 != p2: st.error("⚠️ दोनों पासवर्ड मेल नहीं खाते।")
                    elif not okp: st.error(f"⚠️ {msgp}")
                    else:
                        try:
                            with db_session() as c:
                                if role == "buyer":
                                    nid = c.execute("INSERT INTO buyers (name,whatsapp,email,password_hash,is_blocked,created_at) VALUES (?,?,?,?,0,?)", (nm.strip(), cw, em.strip(), hash_pwd(p1), now_str())).lastrowid
                                    c.execute("UPDATE orders SET buyer_id=? WHERE buyer_whatsapp=? AND (buyer_id IS NULL OR buyer_id=0)", (nid, cw))
                                    st.session_state.buyer_id = nid
                                else:
                                    nid = c.execute("INSERT INTO sellers (name,whatsapp,upi_id,pin_hash,is_blocked,email,created_at) VALUES (?,?,?,?,0,?,?)", (nm.strip(), cw, upi.strip(), hash_pwd(p1), em.strip(), now_str())).lastrowid
                                    st.session_state.seller_id = nid
                            st.rerun()
                        except sqlite3.IntegrityError: st.error("❌ यह WhatsApp नंबर पहले से रजिस्टर्ड है।")
        with t3:
            rwa = st.text_input("रजिस्टर्ड WhatsApp:", key=f"{px}_rw")
            if st.button("📩 OTP भेजें", key=f"{px}_so"):
                cw = clean_phone(rwa)
                with db_session() as c: row = c.execute(f"SELECT name,email FROM {tbl} WHERE whatsapp=?", (cw,)).fetchone()
                if not row: st.error("❌ अकाउंट नहीं मिला।")
                else:
                    via, dotp = send_otp(f"{role}_reset", cw, row["email"] or "", row["name"])
                    st.success(f"✅ OTP भेजा ({', '.join(via)})") if via else st.info("ℹ️ एडमिन से OTP लें।")
                    if dotp: st.warning(f"🧪 टेस्ट OTP: `{dotp}`")
            with st.form(f"{px}_vr"):
                vo, np = st.text_input("6 अंकों का OTP*"), st.text_input("नया पासवर्ड/PIN (8+ अक्षर, लेटर+नंबर+स्पेशल)*", type="password")
                if st.form_submit_button("अपडेट करें", type="primary"):
                    cw = clean_phone(rwa); okp, msgp = validate_pwd(np)
                    if not okp: st.error(msgp)
                    else:
                        oko, msgo = verify_otp(f"{role}_reset", cw, vo)
                        if oko:
                            with db_session() as c: c.execute(f"UPDATE {tbl} SET {pcol}=? WHERE whatsapp=?", (hash_pwd(np), cw))
                            clear_rate_limit(f"{role}:{cw}:{cfp}"); st.success("✅ अपडेट हो गया!")
                        else: st.error(msgo)

    # ---------------- PAGE 1: बाज़ार ----------------
    if page == NAV_ITEMS[0]:
        lb = fetch_user("buyers", st.session_state.buyer_id)
        did = int(qp["script"]) if ("script" in qp and str(qp["script"]).isdigit()) else None
        if did:
            d1, d2 = st.columns([4, 1]); d1.info(f"🔗 स्क्रिप्ट `#{did}`")
            if d2.button("सभी स्क्रिप्ट्स देखें", **SKW): del st.query_params["script"]; st.rerun()

        with db_session() as c:
            feats = c.execute("SELECT id,title,author,price,unlocks_count,is_featured FROM scripts WHERE status='approved' AND (is_featured=1 OR unlocks_count>0) ORDER BY is_featured DESC, unlocks_count DESC LIMIT 3").fetchall()
        if feats and not did:
            st.markdown("### 🔥 Featured & Trending")
            fc = st.columns(len(feats))
            for i, fr in enumerate(feats):
                with fc[i], st.container(border=True):
                    st.markdown(f"<span class='sm-badge'>{'🌟 Featured' if fr['is_featured'] else '🔥 Trending'}</span><span class='sm-badge'>₹{fr['price']}</span>", unsafe_allow_html=True)
                    st.markdown(f"**{fr['title'][:50]}**"); st.caption(f"✍️ {fr['author']} | 🔓 {fr['unlocks_count']}")
                    if st.button("देखें ➡️", key=f"ftg_{fr['id']}", **SKW): st.query_params["script"] = str(fr["id"]); st.rerun()

        c1, c2, c3, c4 = st.columns([2, 1.3, 1.3, 1.2])
        sq, cf = c1.text_input("🔍 खोजें"), c2.selectbox("📂 कैटेगरी", ["सभी"] + CATEGORIES)
        sf = c3.selectbox("🏷️ सब-कैटेगरी", ["सभी"] + (SUBCATS.get(cf, []) if cf != "सभी" else []))
        sb = c4.selectbox("🔃 क्रम", ["नया", "लोकप्रिय", "रेटिंग", "कीमत: कम-ज़्यादा", "कीमत: ज़्यादा-कम"])
        f1, f2, f3 = st.columns([1, 1, 1.5])
        mp, xp, mr = f1.number_input("न्यूनतम ₹", 0, 50000, 0, 50), f2.number_input("अधिकतम ₹", 0, 50000, 50000, 50), f3.selectbox("⭐ रेटिंग", [0, 4, 3, 2], format_func=lambda x: "सभी" if x == 0 else f"{x}★+")

        with db_session() as c:
            q = "SELECT s.*, COALESCE((SELECT AVG(r.rating) FROM reviews r WHERE r.script_id=s.id AND r.status='visible'),0) AS ar, (SELECT COUNT(*) FROM reviews r WHERE r.script_id=s.id AND r.status='visible') AS rc FROM scripts s WHERE s.status='approved'"
            pr = []
            if did: q += " AND s.id=?"; pr.append(did)
            else:
                if cf != "सभी": q += " AND s.category=?"; pr.append(cf)
                if sf != "सभी": q += " AND s.subcategory=?"; pr.append(sf)
                if sq.strip(): lk = f"%{sq.strip()}%"; q += " AND (s.title LIKE ? OR s.preview LIKE ? OR s.author LIKE ?)"; pr.extend([lk, lk, lk])
                q += " AND s.price BETWEEN ? AND ?"; pr.extend([int(mp), int(xp)])
                if mr > 0: q += " AND COALESCE((SELECT AVG(r.rating) FROM reviews r WHERE r.script_id=s.id AND r.status='visible'),0)>=?"; pr.append(float(mr))
            q += {"कीमत: कम-ज़्यादा": " ORDER BY s.price ASC", "कीमत: ज़्यादा-कम": " ORDER BY s.price DESC", "लोकप्रिय": " ORDER BY s.unlocks_count DESC", "रेटिंग": " ORDER BY ar DESC, rc DESC"}.get(sb, " ORDER BY s.is_featured DESC, s.id DESC")
            slist = c.execute(q, pr).fetchall()

        st.divider()
        if not slist: st.info("कोई स्क्रिप्ट नहीं मिली।")
        for r in slist:
            sid = r["id"]
            is_un = (sid in st.session_state.unlocked) or bool(lb and is_verified_buyer(sid, lb["id"], lb["whatsapp"]))
            with st.container(border=True):
                th = load_img(r["thumbnail_path"], r["thumbnail_bytes"])
                if th: hc = st.columns([1.2, 3.8, 1]); hc[0].image(th, **SKW); ci, cp = hc[1], hc[2]
                else: ci, cp = st.columns([4, 1])
                ci.markdown(f"<span class='sm-badge'>{r['category']}</span><span class='sm-badge'>{r['subcategory'] or 'सामान्य'}</span>", unsafe_allow_html=True)
                ci.markdown(f"### {r['title']}"); ci.caption(f"✍️ {r['author']} | 🆔 #{sid} | {'⭐ '+str(round(r['ar'],1))+' ('+str(r['rc'])+')' if r['rc'] else '⭐ नई'} | 🔓 {r['unlocks_count']}")
                cp.markdown(f"<h3 style='text-align:right;color:#16a34a;'>₹{r['price']}</h3>", unsafe_allow_html=True)
                st.info(f"**Preview:** {r['preview']}")
                si = load_img(r["sample_image_path"], r["sample_image_bytes"])
                if si:
                    with st.expander("🖼️ सैंपल इमेज"): st.image(si, width=340)
                with db_session() as c: revs = c.execute("SELECT * FROM reviews WHERE script_id=? AND status='visible' ORDER BY id DESC LIMIT 8", (sid,)).fetchall()
                if revs:
                    with st.expander(f"💬 रिव्यू ({len(revs)})"):
                        for rv in revs:
                            st.write(f"**{rv['buyer_name']}** ({'⭐'*int(rv['rating'])}): {rv['comment'] or '-'}")
                            if rv["seller_reply"]: st.caption(f"↪️ लेखक: {rv['seller_reply']}")
                with st.expander("✅ अनलॉक है — पढ़ें / डाउनलोड करें" if is_un else "🔓 खरीदें या अनलॉक कोड डालें", expanded=(is_un or did == sid)):
                    if is_un:
                        bnm, bph = (lb["name"], lb["whatsapp"]) if lb else (st.session_state.unlocked.get(sid, "Buyer"), st.session_state.v_phone)
                        wmt = watermark_text(r["full_content"], r["title"], r["author"], bnm, bph, f"S{sid}")
                        st.text_area("पूरी स्क्रिप्ट:", value=wmt, height=220, key=f"ft_{sid}")
                        st.download_button("⬇️ डाउनलोड (.txt)", data=wmt, file_name=f"ScriptMandi_{sid}.txt", key=f"bdl_{sid}")
                        bw_r, bi_r = (lb["whatsapp"], lb["id"]) if lb else (st.session_state.v_phone, None)
                        if is_verified_buyer(sid, bi_r, bw_r):
                            with st.form(f"rvf_{sid}"):
                                rc1, rc2 = st.columns([1, 2])
                                st_r, rep_r, cm_r = rc1.selectbox("रेटिंग", [5, 4, 3, 2, 1], key=f"s_{sid}"), rc1.checkbox("🚩 रिपोर्ट", key=f"rp_{sid}"), rc2.text_input("रिव्यू", key=f"c_{sid}")
                                if st.form_submit_button("रिव्यू सेव करें"):
                                    with db_session() as c:
                                        ex = c.execute("SELECT id FROM reviews WHERE script_id=? AND ((buyer_id IS NOT NULL AND buyer_id=?) OR buyer_whatsapp=?)", (sid, bi_r or -1, clean_phone(bw_r))).fetchone()
                                        if ex: c.execute("UPDATE reviews SET rating=?,comment=?,is_reported=?,created_at=? WHERE id=?", (st_r, cm_r.strip(), 1 if rep_r else 0, now_str(), ex["id"]))
                                        else: c.execute("INSERT INTO reviews (script_id,buyer_id,buyer_name,buyer_whatsapp,rating,comment,is_reported,status,created_at) VALUES (?,?,?,?,?,?,?,'visible',?)", (sid, bi_r, bnm, clean_phone(bw_r), st_r, cm_r.strip(), 1 if rep_r else 0, now_str()))
                                    st.rerun()
                    else:
                        sp, su, sr = st.tabs(["💳 पेमेंट करें", "🔑 अनलॉक कोड डालें", "✨ मिलती-जुलती"])
                        with sp:
                            rkid, rksec = rzp_creds(rsec)
                            s_rzp, s_upi = bool(rkid and rksec and PAY_MODE in ("razorpay", "both")), (PAY_MODE in ("upi_manual", "both") or not (rkid and rksec))
                            pch = st.radio("तरीका:", ["Razorpay (तुरंत अनलॉक)", "UPI (QR + 12-Digit UTR)"], horizontal=True, key=f"pm_{sid}") if (s_rzp and s_upi) else ("Razorpay" if s_rzp else "UPI")
                            dn, dw, dm = (lb["name"], lb["whatsapp"], lb["email"]) if lb else ("", "", "")
                            if pch.startswith("Razorpay"):
                                with st.form(f"rzp_{sid}"):
                                    rn, rw, rm, ag = st.text_input("नाम*", dn), st.text_input("10 अंकों का WhatsApp*", dw), st.text_input("ईमेल", dm), st.checkbox("मैं No-Refund शर्तों से सहमत हूँ।*")
                                    if st.form_submit_button("🔗 Razorpay लिंक बनाएं", type="primary"):
                                        cw = clean_phone(rw)
                                        if not ag or not (rn.strip() and len(cw) == 10): st.error("⚠️ सही नाम, 10 अंकों का नंबर व टिक ज़रूरी है।")
                                        else:
                                            with db_session() as c: exr = c.execute("SELECT id,gateway_order_id FROM orders WHERE script_id=? AND buyer_whatsapp=? AND payment_method='razorpay' AND payment_status='pending' AND gateway_order_id IS NOT NULL ORDER BY id DESC LIMIT 1", (sid, cw)).fetchone()
                                            if exr:
                                                okf, fd = rzp_fetch_link(exr["gateway_order_id"], rsec)
                                                if okf and fd.get("short_url") and fd.get("status") == "created": st.session_state[f"rzpl_{sid}"] = (exr["id"], exr["gateway_order_id"], fd["short_url"], rn.strip(), cw)
                                                else: exr = None
                                            if not exr:
                                                amt = int(r["price"]); cm = int(round(amt * COMM_RATE / 100.0))
                                                with db_session() as c: oid = c.execute("INSERT INTO orders (script_id,script_title,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,buyer_email,utr_number,payment_method,amount,commission_rate,commission_amount,seller_earning,payment_status,payout_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,'pending','unpaid',?)", (sid, r["title"], r["seller_id"], r["author"], r["seller_whatsapp"], r["seller_upi"], lb["id"] if lb else None, rn.strip(), cw, rm.strip(), f"RZP-{secrets.token_hex(5).upper()}", amt, COMM_RATE, cm, int(amt - cm), now_str())).lastrowid
                                                okl, ld = rzp_create_link(amt, f"SM #{sid}", rn.strip(), cw, rm.strip(), f"SM_{oid}", BASE_URL, rsec)
                                                if okl and ld.get("short_url"):
                                                    with db_session() as c: c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (ld["id"], oid))
                                                    st.session_state[f"rzpl_{sid}"] = (oid, ld["id"], ld["short_url"], rn.strip(), cw)
                                                else:
                                                    with db_session() as c: c.execute("UPDATE orders SET payment_status='failed',failure_reason=? WHERE id=?", (str(ld.get("error", "Err")), oid))
                                                    st.error(f"त्रुटि: {ld.get('error')}")
                                if f"rzpl_{sid}" in st.session_state:
                                    roid, rpl, rurl, rbn, rbw = st.session_state[f"rzpl_{sid}"]
                                    st.link_button("💳 Razorpay से पे करें", rurl, type="primary", **SKW)
                                    if st.button("🔄 वेरिफाई करें", key=f"rzpc_{sid}", **SKW):
                                        okf, fd = rzp_fetch_link(rpl, rsec)
                                        if okf and fd.get("status") == "paid":
                                            pid = (fd.get("payments") or [{}])[0].get("payment_id") or rpl
                                            approve_order(roid, pid, pid); st.session_state.unlocked[sid] = rbn; st.session_state.v_phone = rbw; st.rerun()
                                        else: st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
                            else:
                                p1, p2 = st.columns([1.2, 2])
                                qrb, uri = upi_qr(ADM_UPI, r["price"], f"SM_{sid}")
                                p1.image(qrb, width=190) if qrb else p1.link_button(f"📱 UPI ₹{r['price']}", uri, **SKW)
                                p1.markdown(f"**UPI:** `{ADM_UPI}`")
                                if wa_link(ADM_WA, f"स्क्रिप्ट #{sid} पेमेंट"): p1.link_button("💬 WhatsApp", wa_link(ADM_WA, f"स्क्रिप्ट #{sid} पेमेंट"), **SKW)
                                with p2.form(f"of_{sid}", clear_on_submit=True):
                                    bn, bw, bm, bu = st.text_input("नाम*", dn), st.text_input("10 अंकों का WhatsApp*", dw), st.text_input("ईमेल", dm), st.text_input("12 अंकों का UTR*", placeholder="412589632145")
                                    bsh, ag = st.file_uploader("स्क्रीनशॉट", type=["png", "jpg", "jpeg", "webp"], key=f"sh_{sid}"), st.checkbox("मैं No-Refund शर्तों से सहमत हूँ।*")
                                    if st.form_submit_button("✅ सबमिट करें", type="primary"):
                                        cw = clean_phone(bw); oku, ures = validate_utr(bu)
                                        if not ag or not (bn.strip() and len(cw) == 10): st.error("⚠️ सही नाम, नंबर व टिक करें।")
                                        elif not oku: st.error(ures)
                                        else:
                                            shp, shn, shh, ie = "", None, None, ""
                                            if bsh is not None:
                                                rb = bsh.getvalue(); oki, ie, ext = validate_img(rb, 3)
                                                if oki: shp, shn, shh = save_img("screenshots", rb, ext), bsh.name, hashlib.sha256(rb).hexdigest()
                                            if ie: st.error(ie)
                                            else:
                                                amt = int(r["price"]); cm = int(round(amt * COMM_RATE / 100.0))
                                                try:
                                                    with db_session() as c: oid = c.execute("INSERT INTO orders (script_id,script_title,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,buyer_email,utr_number,payment_method,screenshot_name,screenshot_path,screenshot_hash,amount,commission_rate,commission_amount,seller_earning,payment_status,payout_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'upi_manual',?,?,?,?,?,?,?,'pending','unpaid',?)", (sid, r["title"], r["seller_id"], r["author"], r["seller_whatsapp"], r["seller_upi"], lb["id"] if lb else None, bn.strip(), cw, bm.strip(), ures, shn, shp, shh, amt, COMM_RATE, cm, int(amt - cm), now_str())).lastrowid
                                                    tg_alert(f"💰 नया पेमेंट #{oid} ₹{amt} UTR:{ures}"); st.success(f"🎉 ऑर्डर `#{oid}` सबमिट हो गया!")
                                                except sqlite3.IntegrityError: st.error("❌ यह UTR पहले से इस्तेमाल हो चुका है।")
                        with su:
                            uph, ucd = st.text_input("मोबाइल:", dw, key=f"up_{sid}"), st.text_input("कोड:", key=f"uc_{sid}", placeholder="SM-XXXX-XXXX")
                            if st.button("🔓 अनलॉक", key=f"ub_{sid}", type="primary"):
                                cp = clean_phone(uph); ulk = f"ul:{sid}:{cp}:{cfp}"; okrl, ws = check_rl(ulk)
                                if not okrl: st.error(f"🚫 {(ws+59)//60} मिनट रुकें।")
                                else:
                                    uok = False
                                    with db_session() as c:
                                        vo = c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? AND unlock_code=? AND payment_status='approved'", (sid, cp, ucd.strip().upper())).fetchone()
                                        if not vo: rem, lkd = fail_rl(ulk); st.error("🚫 15 मिनट लॉक!" if lkd else f"❌ गलत कोड! (शेष: {rem})")
                                        elif vo["unlock_uses"] >= vo["max_unlocks"]: st.error("🚫 अनलॉक सीमा पूरी।")
                                        else:
                                            clear_rate_limit(ulk); c.execute("UPDATE orders SET unlock_uses=unlock_uses+1 WHERE id=?", (vo["id"],)); c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (sid,))
                                            st.session_state.unlocked[sid] = vo["buyer_name"]; st.session_state.v_phone = cp; uok = True
                                    if uok: st.rerun()
                        with sr:
                            with db_session() as c: rels = c.execute("SELECT id,title,author,price FROM scripts WHERE status='approved' AND id!=? ORDER BY (category=?) DESC, unlocks_count DESC LIMIT 3", (sid, r["category"])).fetchall()
                            for rl in rels:
                                ra, rb = st.columns([3, 1]); ra.write(f"**#{rl['id']} {rl['title']}** (₹{rl['price']})")
                                if rb.button("खोलें", key=f"rl_{sid}_{rl['id']}", **SKW): st.query_params["script"] = str(rl["id"]); st.rerun()

    # ---------------- PAGE 2: ऑर्डर ट्रैकर ----------------
    elif page == NAV_ITEMS[1]:
        st.subheader("🔎 ऑर्डर स्टेटस व अनलॉक कोड")
        lb = fetch_user("buyers", st.session_state.buyer_id); fo = []
        if lb:
            with db_session() as c: fo = c.execute("SELECT * FROM orders WHERE buyer_id=? OR buyer_whatsapp=? ORDER BY id DESC", (lb["id"], lb["whatsapp"])).fetchall()
        else:
            t1, t2 = st.tabs(["🔑 मोबाइल + UTR/Order ID", "📲 OTP रिकवरी"])
            with t1:
                with st.form("trf"):
                    tw, tr = st.text_input("10 अंकों का WhatsApp*"), st.text_input("UTR या Order ID*")
                    if st.form_submit_button("देखें", type="primary"):
                        cw, rf = clean_phone(tw), tr.strip().upper().lstrip("#")
                        with db_session() as c: fo = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? AND id=? ORDER BY id DESC", (cw, int(rf))).fetchall() if (rf.isdigit() and len(rf) < 12) else c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? AND utr_number=? ORDER BY id DESC", (cw, rf)).fetchall()
            with t2:
                owa = st.text_input("WhatsApp:", key="twa")
                if st.button("📩 OTP भेजें", key="tr_so"):
                    cw = clean_phone(owa)
                    with db_session() as c: ao = c.execute("SELECT buyer_name,buyer_email FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC LIMIT 1", (cw,)).fetchone()
                    if ao:
                        via, do = send_otp("order_lookup", cw, ao["buyer_email"] or "", ao["buyer_name"])
                        st.success(f"OTP भेजा ({', '.join(via)})") if via else st.info("एडमिन से OTP लें।")
                        if do: st.warning(f"🧪 OTP: `{do}`")
                    else: st.error("ऑर्डर नहीं मिला।")
                oci = st.text_input("OTP:", key="tci")
                if st.button("✅ देखें", key="tvo", type="primary"):
                    cw = clean_phone(owa); oko, mo = verify_otp("order_lookup", cw, oci)
                    if oko:
                        with db_session() as c: fo = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC", (cw,)).fetchall()
                    else: st.error(mo)
        for o in fo:
            with st.container(border=True):
                st.markdown(f"**#{o['id']} — {o['script_title']} (₹{o['amount']})** | {mask_phone(o['buyer_whatsapp'])} | `{o['utr_number']}`")
                if o["payment_status"] == "approved": st.success(f"✅ कोड: **`{o['unlock_code']}`** (शेष: {max(0, o['max_unlocks'] - o['unlock_uses'])}/{o['max_unlocks']})")
                elif o["payment_status"] == "pending": st.warning("⏳ पेंडिंग")
                else: st.error(f"❌ {o['payment_status']}: {o['failure_reason']}")

    # ---------------- PAGE 3: खरीदार डैशबोर्ड ----------------
    elif page == NAV_ITEMS[2]:
        st.subheader("🛍️ खरीदार डैशबोर्ड")
        by = fetch_user("buyers", st.session_state.buyer_id)
        if not by or by["is_blocked"] == 1:
            if by and by["is_blocked"] == 1: st.session_state.buyer_id = None
            auth_ui("buyer", "bt")
        else:
            b1, b2 = st.columns([4, 1]); b1.success(f"**{by['name']}** (`{by['whatsapp']}`)")
            if b2.button("🚪 लॉगआउट", key="bo"): logout_u("buyer")
            with db_session() as c:
                mo = c.execute("SELECT o.*, s.full_content, s.author FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (by["id"], by["whatsapp"])).fetchall()
                mr = c.execute("SELECT * FROM refund_requests WHERE buyer_id=? OR buyer_whatsapp=? ORDER BY id DESC", (by["id"], by["whatsapp"])).fetchall()
                mt = c.execute("SELECT * FROM disputes WHERE user_role='buyer' AND (user_id=? OR user_contact=?) ORDER BY id DESC", (by["id"], by["whatsapp"])).fetchall()
            t1, t2, t3, t4 = st.tabs(["📚 मेरी स्क्रिप्ट्स", "🧾 ऑर्डर हिस्ट्री", "💸 रिफंड", "🆘 सपोर्ट"])
            with t1:
                for ao in [x for x in mo if x["payment_status"] == "approved"]:
                    with st.expander(f"#{ao['id']} {ao['script_title']} | `{ao['unlock_code']}`"):
                        if ao["full_content"]:
                            wm = watermark_text(ao["full_content"], ao["script_title"], ao["author"] or "-", by["name"], by["whatsapp"], ao["id"])
                            st.text_area("स्क्रिप्ट:", wm, 180, key=f"bpt_{ao['id']}")
                            st.download_button("⬇️ डाउनलोड", wm, f"ScriptMandi_{ao['id']}.txt", key=f"bpd_{ao['id']}")
            with t2:
                if mo: st.dataframe([{"ID": f"#{o['id']}", "स्क्रिप्ट": o["script_title"], "₹": o["amount"], "UTR": o["utr_number"], "स्टेटस": o["payment_status"], "कोड": o["unlock_code"] or "-"} for o in mo], hide_index=True, **SKW)
            with t3:
                el = [x for x in mo if x["payment_status"] in ("approved", "pending")]
                if el:
                    with st.form("brf", clear_on_submit=True):
                        so = st.selectbox("ऑर्डर*", [x["id"] for x in el], format_func=lambda i: next(f"#{x['id']} {x['script_title']}" for x in el if x["id"] == i))
                        ru, rr = st.text_input("रिफंड UPI*"), st.text_area("कारण*")
                        if st.form_submit_button("📩 भेजें", type="primary") and ru.strip() and rr.strip():
                            tg = next(x for x in el if x["id"] == so); sv = False
                            with db_session() as c:
                                if not c.execute("SELECT id FROM refund_requests WHERE order_id=? AND status IN ('pending','approved','processed')", (so,)).fetchone():
                                    c.execute("INSERT INTO refund_requests (order_id,buyer_id,buyer_name,buyer_whatsapp,refund_upi,reason,amount,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,'pending',?,?)", (so, by["id"], by["name"], by["whatsapp"], ru.strip(), rr.strip(), tg["amount"], now_str(), now_str())); sv = True
                            if sv: tg_alert(f"💸 रिफंड #{so}"); st.rerun()
                if mr: st.dataframe([{"ID": f"#{r['id']}", "ऑर्डर": f"#{r['order_id']}", "₹": r["amount"], "स्टेटस": r["status"], "UTR": r["refund_utr"] or "-"} for r in mr], hide_index=True, **SKW)
            with t4:
                with st.form("bdp", clear_on_submit=True):
                    dc, ds, dm = st.selectbox("श्रेणी", ["पेमेंट समस्या", "कॉपीराइट", "अन्य"]), st.text_input("विषय*"), st.text_area("विवरण*")
                    if st.form_submit_button("📨 टिकट भेजें", type="primary") and ds.strip() and dm.strip():
                        with db_session() as c: c.execute("INSERT INTO disputes (user_role,user_id,user_name,user_contact,category,subject,message,status,created_at,updated_at) VALUES ('buyer',?,?,?,?,?,?,'open',?,?)", (by["id"], by["name"], by["whatsapp"], dc, ds.strip(), dm.strip(), now_str(), now_str()))
                        st.rerun()
                for tk in mt:
                    with st.container(border=True):
                        st.write(f"**#{tk['id']} {tk['subject']}** (`{tk['status']}`): {tk['message']}")
                        if tk["admin_reply"]: st.info(f"🛡️ {tk['admin_reply']}")

    # ---------------- PAGE 4: स्क्रिप्ट बेचें ----------------
    elif page == NAV_ITEMS[3]:
        st.subheader("✍️ स्क्रिप्ट अपलोड करें")
        sl = fetch_user("sellers", st.session_state.seller_id)
        if not sl or sl["is_blocked"] == 1:
            if sl and sl["is_blocked"] == 1: st.session_state.seller_id = None
            auth_ui("seller", "st")
        else:
            st.info(f"👤 **{sl['name']}** | 💳 `{sl['upi_id']}` | शुल्क: **{COMM_RATE}%**")
            sc_cat = st.selectbox("कैटेगरी*", CATEGORIES, key="ucat")
            with st.form("upscf", clear_on_submit=True):
                c1, c2 = st.columns(2)
                ttl, sub, prc = c1.text_input("शीर्षक*"), c1.selectbox("सब-कैटेगरी*", SUBCATS.get(sc_cat, ["सामान्य"])), c2.number_input("कीमत ₹*", 10, 50000, 99, 10)
                i1, i2 = st.columns(2); uth, usm = i1.file_uploader("थंबनेल", type=["png", "jpg", "jpeg", "webp"]), i2.file_uploader("सैंपल इमेज", type=["png", "jpg", "jpeg", "webp"])
                prv, cnt, ag = st.text_area("मुफ्त सैंपल*", height=90), st.text_area("पूरी स्क्रिप्ट*", height=170), st.checkbox("100% ओरिजिनल घोषणा*")
                if st.form_submit_button("🚀 सबमिट करें", type="primary", **SKW):
                    if not ag or not (ttl.strip() and prv.strip() and len(cnt.strip()) >= 50): st.error("⚠️ सभी बॉक्स भरें (स्क्रिप्ट >= 50 अक्षर) व टिक करें।")
                    else:
                        tp, tn, sp, sn, ie = "", None, "", None, ""
                        if uth:
                            ok, ie, ex = validate_img(uth.getvalue(), 3)
                            if ok: tp, tn = save_img("thumbnails", uth.getvalue(), ex), uth.name
                        if not ie and usm:
                            ok, ie, ex = validate_img(usm.getvalue(), 3)
                            if ok: sp, sn = save_img("samples", usm.getvalue(), ex), usm.name
                        if ie: st.error(ie)
                        else:
                            isd, dmsg = check_dup_script(cnt)
                            if isd: st.error(f"🚫 {dmsg}")
                            else:
                                with db_session() as c: nid = c.execute("INSERT INTO scripts (seller_id,title,author,category,subcategory,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,thumbnail_name,thumbnail_path,sample_image_name,sample_image_path,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?)", (sl["id"], ttl.strip(), sl["name"], sc_cat, sub, int(prc), prv.strip(), cnt.strip(), legacy_sha256(normalize_content(cnt)), sl["whatsapp"], sl["upi_id"], tn, tp, sn, sp, now_str(), now_str())).lastrowid
                                tg_alert(f"📝 नई स्क्रिप्ट #{nid}: {ttl.strip()}"); st.success(f"🎉 स्क्रिप्ट `#{nid}` सबमिट हो गई!")

    # ---------------- PAGE 5: सेलर डैशबोर्ड ----------------
    elif page == NAV_ITEMS[4]:
        st.subheader("💼 सेलर डैशबोर्ड")
        sl = fetch_user("sellers", st.session_state.seller_id)
        if not sl or sl["is_blocked"] == 1:
            if sl and sl["is_blocked"] == 1: st.session_state.seller_id = None
            auth_ui("seller", "sd")
        else:
            s1, s2 = st.columns([4, 1]); s1.success(f"**{sl['name']}** | `{sl['whatsapp']}` | 💳 `{sl['upi_id']}`")
            if s2.button("🚪 लॉगआउट", key="sl_out"): logout_u("seller")
            with db_session() as c:
                msc = c.execute("SELECT * FROM scripts WHERE seller_id=? AND status!='archived' ORDER BY id DESC", (sl["id"],)).fetchall()
                mor = c.execute("SELECT * FROM orders WHERE seller_id=? AND payment_status='approved' ORDER BY id DESC", (sl["id"],)).fetchall()
                mpo = c.execute("SELECT * FROM payouts WHERE seller_id=? ORDER BY id DESC", (sl["id"],)).fetchall()
                mpr = c.execute("SELECT * FROM payout_requests WHERE seller_id=? ORDER BY id DESC", (sl["id"],)).fetchall()
                mrv = c.execute("SELECT r.*,s.title as st FROM reviews r JOIN scripts s ON r.script_id=s.id WHERE s.seller_id=? AND r.status='visible' ORDER BY r.id DESC", (sl["id"],)).fetchall()
            tp, tw = sum(o["seller_earning"] for o in mor if o["payout_status"] == "paid"), sum(o["seller_earning"] for o in mor if o["payout_status"] == "unpaid")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("कुल बिक्री", f"₹{sum(o['amount'] for o in mor)}", f"{len(mor)} ऑर्डर्स"); c2.metric("नेट कमाई", f"₹{tp+tw}"); c3.metric("मिला", f"₹{tp}"); c4.metric("बकाया", f"₹{tw}")
            t1, t2, t3, t4 = st.tabs(["📜 बिक्री व पेआउट", "📚 स्क्रिप्ट्स", "💬 रिव्यू", "⚙️ प्रोफाइल"])
            with t1:
                if tw >= MIN_PO and not any(x["status"] == "pending" for x in mpr):
                    if st.button(f"💸 ₹{tw} पेआउट मांगें", type="primary"):
                        with db_session() as c: c.execute("INSERT INTO payout_requests (seller_id,seller_name,seller_whatsapp,seller_upi,requested_amount,status,created_at) VALUES (?,?,?,?,?,'pending',?)", (sl["id"], sl["name"], sl["whatsapp"], sl["upi_id"], int(tw), now_str()))
                        tg_alert(f"💸 पेआउट रिक्वेस्ट {sl['name']} ₹{tw}"); st.rerun()
                if mpr: st.dataframe([{"ID": f"#{x['id']}", "₹": x["requested_amount"], "स्टेटस": x["status"], "तारीख": x["created_at"]} for x in mpr], hide_index=True, **SKW)
                if mor: st.dataframe([{"ऑर्डर": f"#{o['id']}", "स्क्रिप्ट": o["script_title"], "₹": o["amount"], "हिस्सा": o["seller_earning"], "पेआउट": o["payout_status"]} for o in mor], hide_index=True, **SKW)
                if mpo: st.dataframe([{"ID": f"#{p['id']}", "₹": p["total_paid"], "UTR": p["payout_utr"], "तारीख": p["paid_at"]} for p in mpo], hide_index=True, **SKW)
            with t2:
                for ms in msc:
                    with st.expander(f"#{ms['id']} {ms['title']} (₹{ms['price']}) | {ms['status']}"):
                        if ms["status"] == "rejected" and ms["rejection_reason"]: st.error(ms["rejection_reason"])
                        with st.form(f"em_{ms['id']}"):
                            et, ep, epr, eco = st.text_input("शीर्षक", ms["title"]), st.number_input("₹", 10, 50000, int(ms["price"]), 10), st.text_area("सैंपल", ms["preview"], 80), st.text_area("कंटेंट", ms["full_content"], 140)
                            if st.form_submit_button("अपडेट", type="primary"):
                                isd, dm = check_dup_script(eco, ms["id"])
                                if isd: st.error(dm)
                                else:
                                    ns = "pending" if (eco.strip() != ms["full_content"].strip() or ms["status"] == "rejected") else ms["status"]
                                    with db_session() as c: c.execute("UPDATE scripts SET title=?,price=?,preview=?,full_content=?,content_hash=?,status=?,updated_at=? WHERE id=? AND seller_id=?", (et.strip(), int(ep), epr.strip(), eco.strip(), legacy_sha256(normalize_content(eco)), ns, now_str(), ms["id"], sl["id"]))
                                    st.rerun()
                        if st.button("🗑️ हटाएं", key=f"dm_{ms['id']}"):
                            with db_session() as c:
                                if c.execute("SELECT COUNT(*) as c FROM orders WHERE script_id=?", (ms["id"],)).fetchone()["c"] > 0: c.execute("UPDATE scripts SET status='archived' WHERE id=? AND seller_id=?", (ms["id"], sl["id"]))
                                else: c.execute("DELETE FROM scripts WHERE id=? AND seller_id=?", (ms["id"], sl["id"]))
                            st.rerun()
            with t3:
                for rv in mrv:
                    with st.container(border=True):
                        st.write(f"**{rv['st']}** — {rv['buyer_name']} ({'⭐'*int(rv['rating'])}): {rv['comment'] or '-'}")
                        with st.form(f"rr_{rv['id']}"):
                            ri = st.text_input("जवाब:", rv["seller_reply"] or "")
                            if st.form_submit_button("सेव"):
                                with db_session() as c: c.execute("UPDATE reviews SET seller_reply=?,seller_replied_at=? WHERE id=?", (ri.strip(), now_str(), rv["id"]))
                                st.rerun()
            with t4:
                with st.form("sp"):
                    un, um, ub, uu, up = st.text_input("नाम", sl["name"]), st.text_input("ईमेल", sl["email"] or ""), st.text_area("Bio", sl["bio"] or "", 70), st.text_input("UPI", sl["upi_id"]), st.text_input("नया PIN (8+ अक्षर)", type="password")
                    if st.form_submit_button("अपडेट", type="primary"):
                        nph, pe = sl["pin_hash"], ""
                        if up.strip():
                            ok, pe = validate_pwd(up)
                            if ok: nph = hash_pwd(up)
                        if pe: st.error(pe)
                        else:
                            with db_session() as c:
                                c.execute("UPDATE sellers SET name=?,email=?,bio=?,upi_id=?,pin_hash=? WHERE id=?", (un.strip(), um.strip(), ub.strip(), uu.strip(), nph, sl["id"]))
                                c.execute("UPDATE scripts SET author=?,seller_upi=? WHERE seller_id=?", (un.strip(), uu.strip(), sl["id"]))
                                c.execute("UPDATE orders SET seller_upi=? WHERE seller_id=? AND payout_status='unpaid'", (uu.strip(), sl["id"]))
                            st.rerun()

    # ---------------- PAGE 6: एडमिन पैनल ----------------
    elif page == NAV_ITEMS[5]:
        st.subheader("🛡️ एडमिन कंट्रोल पैनल")
        if not st.session_state.is_admin: adm_login_ui("adm")
        else:
            if st.session_state.must_chg_adm:
                st.error("🚨 कमजोर पासवर्ड तुरंत बदलें!")
                with st.form("fca"):
                    np1, np2 = st.text_input("नया पासवर्ड (8+ अक्षर)*", type="password"), st.text_input("दोबारा*", type="password")
                    if st.form_submit_button("सेव करें", type="primary"):
                        ok, msg = validate_pwd(np1)
                        if np1 == np2 and ok: set_set("admin_pass_hash", hash_pwd(np1)); st.session_state.must_chg_adm = False; st.rerun()
                        else: st.error(msg if np1 == np2 else "पासवर्ड मेल नहीं खाते।")
            a1, a2 = st.columns([4, 1]); a1.success("✅ एडमिन एक्टिव")
            if a2.button("🚪 लॉगआउट", key="ao"): logout_u("admin")

            with db_session() as c:
                ao = c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
                apo = c.execute("SELECT * FROM payouts ORDER BY id DESC").fetchall()
                apr = c.execute("SELECT * FROM payout_requests ORDER BY id DESC").fetchall()
                asc = c.execute("SELECT * FROM scripts WHERE status!='archived' ORDER BY id DESC").fetchall()
                asl = c.execute("SELECT * FROM sellers ORDER BY id DESC").fetchall()
                aby = c.execute("SELECT * FROM buyers ORDER BY id DESC").fetchall()
                arf = c.execute("SELECT * FROM refund_requests ORDER BY id DESC").fetchall()
                adp = c.execute("SELECT * FROM disputes ORDER BY id DESC").fetchall()
                arv = c.execute("SELECT r.*,s.title as st FROM reviews r LEFT JOIN scripts s ON r.script_id=s.id ORDER BY r.id DESC").fetchall()
                alg = c.execute("SELECT * FROM admin_activity_logs ORDER BY id DESC LIMIT 80").fetchall()
                dsh = {r["screenshot_hash"] for r in c.execute("SELECT screenshot_hash FROM orders WHERE screenshot_hash IS NOT NULL GROUP BY screenshot_hash HAVING COUNT(*)>1").fetchall()}
                ldg = c.execute("SELECT o.seller_id,o.seller_name,o.seller_whatsapp,MAX(s.upi_id) AS upi,SUM(o.amount) AS gross,SUM(o.commission_amount) AS comm,SUM(CASE WHEN o.payout_status='paid' THEN o.seller_earning ELSE 0 END) AS paid,SUM(CASE WHEN o.payout_status='unpaid' THEN o.seller_earning ELSE 0 END) AS pend FROM orders o LEFT JOIN sellers s ON o.seller_id=s.id WHERE o.payment_status='approved' GROUP BY o.seller_id,o.seller_name,o.seller_whatsapp ORDER BY pend DESC").fetchall()

            appo, pndo, pnds = [x for x in ao if x["payment_status"] == "approved"], [x for x in ao if x["payment_status"] == "pending"], [x for x in asc if x["status"] == "pending"]
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("कुल बिक्री", f"₹{sum(x['amount'] for x in appo)}", f"{len(appo)} ऑर्डर्स"); k2.metric("कमीशन", f"₹{sum(x['commission_amount'] for x in appo)}"); k3.metric("बकाया", f"₹{sum(x['seller_earning'] for x in appo if x['payout_status']=='unpaid')}"); k4.metric("मुद्दे", f"{sum(1 for x in arf if x['status']=='pending')+sum(1 for x in adp if x['status']=='open')}")

            t_an, t_py, t_po, t_rf, t_sc, t_us, t_hi, t_bk, t_st = st.tabs(["📊 Analytics", f"🔔 पेमेंट्स ({len(pndo)})", "💸 पेआउट", "⚖️ रिफंड/विवाद", f"📝 स्क्रिप्ट्स ({len(pnds)})", "👥 यूज़र्स", "📜 ऑर्डर्स", "💾 बैकअप", "⚙️ सेटिंग्स"])
            with t_an:
                an = build_analytics(ao); gr = st.radio("अवधि:", ["Daily", "Weekly", "Monthly"], horizontal=True)
                if an[gr.lower()]: df = pd.DataFrame(an[gr.lower()]).set_index("period"); st.bar_chart(df[["gross", "commission", "seller_net"]]); st.dataframe(df.reset_index(), hide_index=True, **SKW)
                else: st.info("डेटा नहीं है।")
            with t_py:
                for o in pndo:
                    with st.container(border=True):
                        c1, c2, c3 = st.columns([2.5, 1.5, 1.2])
                        c1.write(f"**#{o['id']} ₹{o['amount']}** | {o['script_title']} | UTR: `{o['utr_number']}` | {o['buyer_name']} ({o['buyer_whatsapp']})")
                        if o["screenshot_hash"] and o["screenshot_hash"] in dsh: c1.error("🚨 डुप्लीकेट स्क्रीनशॉट!")
                        sh = load_img(o["screenshot_path"], o["screenshot_bytes"])
                        if sh:
                            with c2.expander("🖼️ स्क्रीनशॉट"): st.image(sh, **SKW)
                        if c3.button("✅ अप्रूव", key=f"ao_{o['id']}", type="primary", **SKW): cd = approve_order(o["id"]); log_adm("APPROVE_ORDER", "order", o["id"], cd); st.rerun()
                        if c3.button("❌ रिजेक्ट", key=f"ro_{o['id']}", **SKW):
                            with db_session() as c: c.execute("UPDATE orders SET payment_status='rejected',failure_reason='UTR अमान्य' WHERE id=?", (o["id"],))
                            log_adm("REJECT_ORDER", "order", o["id"]); st.rerun()
            with t_po:
                if apr: st.dataframe([{"ID": f"#{r['id']}", "सेलर": r["seller_name"], "₹": r["requested_amount"], "स्टेटस": r["status"]} for r in apr], hide_index=True, **SKW)
                if ldg: st.dataframe([{"सेलर": s["seller_name"], "UPI": s["upi"], "बिक्री": s["gross"], "कमीशन": s["comm"], "मिला": s["paid"], "बाकी": s["pend"]} for s in ldg], hide_index=True, **SKW)
                for s in [x for x in ldg if x["pend"] > 0]:
                    up = s["upi"] or "NA"
                    with st.container(border=True):
                        p1, p2 = st.columns(2); p1.write(f"**{s['seller_name']} — ₹{s['pend']}** (`{up}`)"); qrb, uri = upi_qr(up, int(s["pend"]), f"PO_{s['seller_name']}")
                        p1.image(qrb, width=130) if qrb else p1.link_button("UPI पे", uri)
                        with p2.form(f"pf_{s['seller_id']}"):
                            pu, pn = st.text_input("UTR*"), st.text_input("नोट")
                            if st.form_submit_button("Paid मार्क करें", type="primary") and pu.strip():
                                pt = 0
                                with db_session() as c:
                                    calc = c.execute("SELECT COUNT(*) as c,SUM(seller_earning) as t FROM orders WHERE seller_id=? AND payment_status='approved' AND payout_status='unpaid'", (s["seller_id"],)).fetchone()
                                    if calc and calc["c"] > 0:
                                        pt = int(calc["t"])
                                        pid = c.execute("INSERT INTO payouts (seller_id,seller_name,seller_whatsapp,seller_upi,orders_count,total_paid,payout_utr,note,paid_at) VALUES (?,?,?,?,?,?,?,?,?)", (s["seller_id"], s["seller_name"], s["seller_whatsapp"], up, calc["c"], pt, pu.strip(), pn.strip(), now_str())).lastrowid
                                        c.execute("UPDATE orders SET payout_status='paid',payout_id=? WHERE seller_id=? AND payment_status='approved' AND payout_status='unpaid'", (pid, s["seller_id"]))
                                        c.execute("UPDATE payout_requests SET status='paid',payout_id=?,processed_at=? WHERE seller_id=? AND status='pending'", (pid, now_str(), s["seller_id"]))
                                if pt: log_adm("PAYOUT", "seller", s["seller_id"], f"₹{pt}"); st.rerun()
                if apo: st.download_button("⬇️ पेआउट CSV", to_csv(apo), "payouts.csv")
            with t_rf:
                for rf in arf:
                    with st.container(border=True):
                        st.write(f"**रिफंड #{rf['id']}** (Order #{rf['order_id']}, ₹{rf['amount']}) `{rf['status']}` | UPI: `{rf['refund_upi']}` | {rf['reason']}")
                        if rf["status"] == "pending":
                            with st.form(f"arf_{rf['id']}"):
                                act, rut, rnt = st.selectbox("निर्णय", ["processed", "rejected"]), st.text_input("रिफंड UTR"), st.text_input("नोट")
                                if st.form_submit_button("सेव"):
                                    with db_session() as c:
                                        c.execute("UPDATE refund_requests SET status=?,refund_utr=?,admin_note=?,updated_at=? WHERE id=?", (act, rut.strip(), rnt.strip(), now_str(), rf["id"]))
                                        if act == "processed": c.execute("UPDATE orders SET payment_status='refunded' WHERE id=?", (rf["order_id"],))
                                    st.rerun()
                for dp in adp:
                    with st.container(border=True):
                        st.write(f"**टिकट #{dp['id']} {dp['subject']}** (`{dp['status']}`) — {dp['user_name']}: {dp['message']}")
                        with st.form(f"adp_{dp['id']}"):
                            rp, ds = st.text_input("जवाब", dp["admin_reply"] or ""), st.selectbox("स्टेटस", ["open", "resolved", "closed"], index=["open", "resolved", "closed"].index(dp["status"]) if dp["status"] in ("open", "resolved", "closed") else 0)
                            if st.form_submit_button("अपडेट"):
                                with db_session() as c: c.execute("UPDATE disputes SET admin_reply=?,status=?,updated_at=? WHERE id=?", (rp.strip(), ds, now_str(), dp["id"]))
                                st.rerun()
            with t_sc:
                for ps in pnds:
                    with st.container(border=True):
                        st.write(f"**#{ps['id']} {ps['title']}** (₹{ps['price']}) — {ps['author']}"); st.text_area("कंटेंट:", ps["full_content"], 120, key=f"cks_{ps['id']}")
                        rr = st.text_input("रिजेक्शन कारण:", key=f"rjr_{ps['id']}")
                        b1, b2 = st.columns(2)
                        if b1.button("✅ अप्रूव", key=f"aps_{ps['id']}", type="primary", **SKW):
                            with db_session() as c: c.execute("UPDATE scripts SET status='approved',rejection_reason='' WHERE id=?", (ps["id"],))
                            log_adm("APPROVE_SCRIPT", "script", ps["id"]); st.rerun()
                        if b2.button("❌ रिजेक्ट", key=f"rjs_{ps['id']}", **SKW):
                            with db_session() as c: c.execute("UPDATE scripts SET status='rejected',rejection_reason=? WHERE id=?", (rr.strip() or "अस्वीकृत", ps["id"]))
                            log_adm("REJECT_SCRIPT", "script", ps["id"]); st.rerun()
                for sc in asc:
                    c1, c2, c3, c4 = st.columns([3, 1, 1, 0.8])
                    c1.write(f"`#{sc['id']}` **{sc['title']}** (₹{sc['price']}) `{sc['status']}` {'🌟' if sc['is_featured'] else ''}")
                    if c2.button("अन-फीचर" if sc["is_featured"] else "🌟 फीचर", key=f"adm_ft_{sc['id']}", **SKW):
                        with db_session() as c: c.execute("UPDATE scripts SET is_featured=? WHERE id=?", (0 if sc["is_featured"] else 1, sc["id"]))
                        st.rerun()
                    if c3.button("⛔ बंद" if sc["status"] == "approved" else "🟢 लाइव", key=f"tg_{sc['id']}", **SKW):
                        with db_session() as c: c.execute("UPDATE scripts SET status=? WHERE id=?", ("rejected" if sc["status"] == "approved" else "approved", sc["id"]))
                        st.rerun()
                    if c4.button("🗑️", key=f"ads_{sc['id']}", **SKW):
                        with db_session() as c:
                            if c.execute("SELECT COUNT(*) as c FROM orders WHERE script_id=?", (sc["id"],)).fetchone()["c"] > 0: c.execute("UPDATE scripts SET status='archived' WHERE id=?", (sc["id"],))
                            else: c.execute("DELETE FROM scripts WHERE id=?", (sc["id"],))
                        st.rerun()
                for rv in arv[:20]:
                    r1, r2, r3 = st.columns([3.5, 1, 0.8])
                    r1.write(f"{'🚩|' if rv['is_reported'] else ''}#{rv['id']} {rv['st']} - {rv['buyer_name']} ({rv['rating']}★): {rv['comment'] or '-'}")
                    if r2.button("छुपाएं" if rv["status"] == "visible" else "दिखाएं", key=f"rvm_{rv['id']}", **SKW):
                        with db_session() as c: c.execute("UPDATE reviews SET status=? WHERE id=?", ("hidden" if rv["status"] == "visible" else "visible", rv["id"]))
                        st.rerun()
                    if r3.button("🗑️", key=f"rvd_{rv['id']}", **SKW):
                        with db_session() as c: c.execute("DELETE FROM reviews WHERE id=?", (rv["id"],))
                        st.rerun()
            with t_us:
                for sel in asl:
                    with st.container(border=True):
                        c1, c2, c3 = st.columns([2.5, 2, 1.2])
                        c1.write(f"**#{sel['id']} {sel['name']}** (`{sel['whatsapp']}`) {'🔴' if sel['is_blocked'] else '🟢'}")
                        np = c2.text_input("नया PIN (8+)", key=f"rpi_{sel['id']}", type="password")
                        if c2.button("PIN रीसेट", key=f"rpb_{sel['id']}"):
                            ok, msg = validate_pwd(np)
                            if ok:
                                with db_session() as c: c.execute("UPDATE sellers SET pin_hash=? WHERE id=?", (hash_pwd(np), sel["id"]))
                                st.success("अपडेट!")
                            else: st.error(msg)
                        if c3.button("Activate" if sel["is_blocked"] else "Suspend", key=f"bs_{sel['id']}", **SKW):
                            with db_session() as c: c.execute("UPDATE sellers SET is_blocked=? WHERE id=?", (0 if sel["is_blocked"] else 1, sel["id"]))
                            st.rerun()
                for by in aby:
                    c1, c2 = st.columns([4, 1.2]); c1.write(f"खरीदार `#{by['id']}` **{by['name']}** (`{by['whatsapp']}`) {'🔴' if by['is_blocked'] else '🟢'}")
                    if c2.button("Activate" if by["is_blocked"] else "Suspend", key=f"bb_{by['id']}", **SKW):
                        with db_session() as c: c.execute("UPDATE buyers SET is_blocked=? WHERE id=?", (0 if by["is_blocked"] else 1, by["id"]))
                        st.rerun()
            with t_hi:
                if ao:
                    st.dataframe([{"ID": f"#{o['id']}", "खरीदार": o["buyer_name"], "मोबाइल": o["buyer_whatsapp"], "स्क्रिप्ट": o["script_title"], "₹": o["amount"], "UTR": o["utr_number"], "स्टेटस": o["payment_status"], "कोड": o["unlock_code"] or "-", "अनलॉक": f"{o['unlock_uses']}/{o['max_unlocks']}"} for o in ao], hide_index=True, **SKW)
                    st.download_button("⬇️ ऑर्डर्स CSV", to_csv(ao, {"screenshot_bytes"}), "orders.csv")
                    for o in appo[:10]:
                        w1, w2, w3 = st.columns([3, 1.2, 1.2]); w1.write(f"#{o['id']} {o['buyer_name']} | `{o['unlock_code']}` ({o['unlock_uses']}/{o['max_unlocks']})")
                        if wa_link(o["buyer_whatsapp"], f"Script Mandi कोड: {o['unlock_code']}"): w2.link_button("📲 WhatsApp", wa_link(o["buyer_whatsapp"], f"Script Mandi कोड: {o['unlock_code']}"), **SKW)
                        if w3.button("🔄 रीसेट", key=f"rul_{o['id']}", **SKW):
                            with db_session() as c: c.execute("UPDATE orders SET unlock_uses=0 WHERE id=?", (o["id"],))
                            st.rerun()
            with t_bk:
                b1, b2 = st.columns(2)
                if b1.button("📦 बैकअप बनाएं", type="primary"): make_backup("manual"); st.rerun()
                bks = list_backups()
                if bks:
                    b1.dataframe([{"फाइल": x["name"], "KB": x["size_kb"], "समय": x["modified"]} for x in bks], hide_index=True, **SKW)
                    with open(bks[0]["path"], "rb") as bf: b1.download_button("⬇️ .db डाउनलोड", bf.read(), bks[0]["name"])
                ubk = b2.file_uploader("रिस्टोर (.db)", type=["db"])
                if ubk and b2.button("⚠️ रिस्टोर करें"): okr, msgr = restore_db(ubk.getvalue()); b2.success(msgr) if okr else b2.error(msgr)
                if b2.button("🧹 पुराने OTP साफ करें"):
                    with db_session() as c: c.execute("DELETE FROM otp_tokens WHERE expires_at<? OR used=1", ((utc_now() - timedelta(days=30)).isoformat(),))
                    b2.success("साफ!")
                if not asc and b2.button("🧪 डेमो स्क्रिप्ट्स जोड़ें"):
                    with db_session() as c: seed_demo(c)
                    st.rerun()
                if alg: st.dataframe([{"ID": l["id"], "समय": l["created_at"], "एक्शन": l["action"], "विवरण": l["details"]} for l in alg], hide_index=True, **SKW)
            with t_st:
                with st.form("ast"):
                    nu, nw, nm = st.text_input("Admin UPI*", ADM_UPI), st.text_input("Admin WhatsApp*", ADM_WA), st.text_input("Support Email", SUP_MAIL)
                    nc, nmp, nbu = st.number_input("कमीशन %", 0, 50, COMM_RATE, 1), st.number_input("न्यूनतम पेआउट ₹", 10, 10000, MIN_PO, 10), st.text_input("App Base URL", BASE_URL)
                    npm = st.selectbox("पेमेंट मोड", ["upi_manual", "razorpay", "both"], index=["upi_manual", "razorpay", "both"].index(PAY_MODE) if PAY_MODE in ("upi_manual", "razorpay", "both") else 0)
                    nrk, nrs = st.text_input("Razorpay Key ID", get_set("razorpay_key_id")), st.text_input("Razorpay Key Secret", get_set("razorpay_key_secret"), type="password")
                    ntt, ntc = st.text_input("Telegram Token", get_set("tg_bot_token"), type="password"), st.text_input("Telegram Chat ID", get_set("tg_chat_id"))
                    nsh, nsp, nsu, nsx = st.text_input("SMTP Host", get_set("smtp_host")), st.text_input("SMTP Port", get_set("smtp_port", "465")), st.text_input("SMTP User", get_set("smtp_user")), st.text_input("SMTP Pass", get_set("smtp_pass"), type="password")
                    nmt, nmm, ndo, nap = st.checkbox("Maintenance Mode", MAINT), st.text_input("Maintenance संदेश", MAINT_MSG), st.checkbox("Demo OTP Preview", get_set("demo_otp_preview", "0") == "1"), st.text_input("नया एडमिन पासवर्ड", type="password")
                    if st.form_submit_button("💾 सेव करें", type="primary"):
                        for k, v in [("admin_upi", nu.strip()), ("admin_whatsapp", clean_phone(nw)), ("support_email", nm.strip()), ("commission_rate", str(int(nc))), ("min_payout_amount", str(int(nmp))), ("app_base_url", nbu.strip()), ("payment_mode", npm), ("razorpay_key_id", nrk.strip()), ("razorpay_key_secret", nrs.strip()), ("tg_bot_token", ntt.strip()), ("tg_chat_id", ntc.strip()), ("smtp_host", nsh.strip()), ("smtp_port", nsp.strip() or "465"), ("smtp_user", nsu.strip()), ("smtp_pass", nsx.strip()), ("maintenance_mode", "1" if nmt else "0"), ("maintenance_msg", nmm.strip()), ("demo_otp_preview", "1" if ndo else "0")]: set_set(k, v)
                        if nap.strip():
                            oka, ma = validate_pwd(nap)
                            if oka: set_set("admin_pass_hash", hash_pwd(nap))
                            else: st.warning(ma)
                        log_adm("UPDATE_SETTINGS"); st.rerun()

    # ---------------- PAGE 7: Help & नियम ----------------
    else:
        st.subheader("📘 Script Mandi — सहायता, प्राइवेसी और नियम")
        i1, i2, i3, i4, i5 = st.tabs(["🏢 हमारे बारे में", "🆘 संपर्क करें", "🔒 Privacy", "📜 Terms & Refund", "©️ Copyright"])
        i1.markdown(f"**Script Mandi** क्रिएटर्स व लेखकों का सुरक्षित मार्केटप्लेस है। WhatsApp: `{ADM_WA}` | Email: `{SUP_MAIL}` | शुल्क: **{COMM_RATE}%**")
        with i2:
            with st.form("pct", clear_on_submit=True):
                cn, cc, cs, cm = st.text_input("नाम*"), st.text_input("WhatsApp/ईमेल*"), st.text_input("विषय*"), st.text_area("संदेश*")
                if st.form_submit_button("📩 भेजें", type="primary") and cn.strip() and cc.strip() and cs.strip() and cm.strip():
                    with db_session() as c: c.execute("INSERT INTO disputes (user_role,user_name,user_contact,category,subject,message,status,created_at,updated_at) VALUES ('guest',?,?,'Contact Us',?,?,'open',?,?)", (cn.strip(), cc.strip(), cs.strip(), cm.strip(), now_str(), now_str()))
                    tg_alert(f"📩 Contact: {cn.strip()} - {cs.strip()}"); st.success("✅ संदेश भेज दिया गया!")
            if wa_link(ADM_WA, "सहायता चाहिए"): st.link_button("💬 WhatsApp सपोर्ट", wa_link(ADM_WA, "सहायता चाहिए"), type="primary")
        i3.markdown(f"1. सभी पासवर्ड **Salted PBKDF2** से सुरक्षित हैं।\n2. नंबर व UPI गोपनीय रहते हैं।\n3. संपर्क: `{SUP_MAIL}`")
        i4.markdown("1. खरीदी स्क्रिप्ट केवल आपके वीडियो हेतु है (Resell वर्जित)।\n2. अनलॉक के बाद No-Refund (डबल पेमेंट/तकनीकी त्रुटि अपवाद)।")
        i5.markdown(f"केवल ओरिजिनल स्क्रिप्ट अपलोड करें। कॉपीराइट शिकायत `{SUP_MAIL}` पर भेजें।")

if __name__ == "__main__":
    main()
# END OF app.py