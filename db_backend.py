import base64, csv, difflib, hashlib, hmac, io, json, os, re, secrets, smtplib, sqlite3, urllib.parse, urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

try:
    import qrcode
    HAS_QR = True
except ImportError:
    HAS_QR = False

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import psycopg2
    import psycopg2.extras
    HAS_PG = True
except ImportError:
    HAS_PG = False

try:
    from gtts import gTTS
    HAS_GTTS = True
except ImportError:
    HAS_GTTS = False

DB_FILE = os.getenv("SCRIPT_MANDI_DB_PATH", "script_mandi_final.db")
BACKUP_DIR = os.getenv("SCRIPT_MANDI_BACKUP_DIR", "backups")
UPLOAD_DIR = os.getenv("SCRIPT_MANDI_UPLOAD_DIR", "uploads")
PG_URL = os.getenv("DATABASE_URL", "").strip()
PBKDF2_ITER = 200_000

CATEGORIES = [
    "माइक्रो-ड्रामा स्क्रिप्ट", "रील्स और शॉर्ट्स स्क्रिप्ट", "यूट्यूब वीडियो स्क्रिप्ट",
    "E-Book / Novel / Book", "एडिटिंग टेंप्लेट / लिंक", "पॉडकास्ट / स्टोरीटेलिंग",
]
MOOD_TAGS = ["इमोशनल", "सस्पेंस / थ्रिलर", "रोमांटिक", "रॉयल राजपूती", "मोटिवेशनल", "कॉमेडी", "हॉरर"]
AI_DISCLOSURES = ["100% Human Written", "AI Assisted", "AI Generated"]
AGE_RATINGS = ["All Ages (सभी के लिए)", "13+ Teen", "18+ Mature"]

BAD_WORDS_RE = re.compile(
    r"\b(?:madarchod|behenchod|bhosdike|chutiya|gandu|harami|lauda|randi|kamina|kutte|saale|"
    r"fuck|fucker|shit|bitch|asshole|bastard|slut|whore|dick|porn|xxx)\b"
    r"|मादरचोद|बहनचोद|भोसड़ी|चूतिया|गांडू|हरामी|रंडी|कमीना",
    re.IGNORECASE,
)
UPI_RE = re.compile(r"[a-zA-Z0-9._\-]{2,}@(?:okaxis|okicici|oksbi|okhdfcbank|ybl|ibl|axl|paytm|upi|apl|fbl|icici|sbi|hdfcbank|kotak)", re.IGNORECASE)
URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|wa\.me/|bit\.ly/|youtu\.be/|instagram\.com/)", re.IGNORECASE)
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")

now_str = lambda: datetime.now().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: datetime.now().strftime("%Y-%m-%d")
utc_now = lambda: datetime.now(timezone.utc)
is_postgres = lambda: bool(HAS_PG and PG_URL.startswith(("postgres://", "postgresql://")))


def clean_phone(p: str) -> str:
    d = re.sub(r"\D", "", str(p or ""))
    return d[2:] if len(d) == 12 and d.startswith("91") else d


mask_phone = lambda p: f"{clean_phone(p)[:2]}******{clean_phone(p)[-2:]}" if len(clean_phone(p)) >= 10 else "******"
validate_email = lambda e: bool(e and re.match(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$", e.strip()))
validate_pan = lambda p: bool(PAN_RE.match(str(p or "").strip().upper()))
normalize_content = lambda t: re.sub(r"\s+", " ", str(t or "").strip().lower())
legacy_sha256 = lambda t: hashlib.sha256(str(t).strip().encode("utf-8")).hexdigest()
gen_unlock_code = lambda: f"SM-{''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(4))}-{''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(4))}"
gen_aff_code = lambda px="SM": f"{px}{secrets.token_hex(3).upper()}"


def is_unique_err(exc: Exception) -> bool:
    if isinstance(exc, sqlite3.IntegrityError): return True
    if HAS_PG and isinstance(exc, psycopg2.IntegrityError): return True
    return "unique" in str(exc).lower() or "duplicate" in str(exc).lower()


def sanitize_and_validate_text(text: str, field_name: str = "टेक्स्ट", allow_links: bool = False) -> tuple[bool, str, str]:
    raw = str(text or "").strip()
    if not raw: return True, "", ""
    if BAD_WORDS_RE.search(raw):
        return False, f"🚫 {field_name} में गाली-गलौज या आपत्तिजनक भाषा प्रतिबंधित है।", raw
    if re.search(r"(?<!\d)(?:91)?[6-9]\d{9}(?!\d)", re.sub(r"[\s.\-()]+", "", raw)):
        return False, f"🚫 सुरक्षा नियम: {field_name} में मोबाइल नंबर साझा करना प्रतिबंधित है।", raw
    if UPI_RE.search(raw):
        return False, f"🚫 सुरक्षा नियम: {field_name} में UPI ID लिखना प्रतिबंधित है।", raw
    if not allow_links and URL_RE.search(raw):
        return False, f"🚫 सुरक्षा नियम: {field_name} में बाहरी लिंक (URL) प्रतिबंधित है।", raw
    return True, "", raw


def validate_utr(u: str) -> tuple[bool, str]:
    c = re.sub(r"\s+", "", str(u or "")).upper()
    return (True, c) if re.match(r"^\d{12}$", c) else (False, "⚠️ सही 12 अंकों का Numeric UPI UTR डालें।")


def validate_pwd(pwd: str, min_len: int = 8) -> tuple[bool, str]:
    p = str(pwd or "")
    if len(p) < min_len or not re.search(r"[A-Za-z]", p) or not re.search(r"\d", p) or not re.search(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>/?`~]", p):
        return False, f"पासवर्ड कम से कम {min_len} अक्षर का हो (A-Z, 0-9 व @#$! शामिल करें)।"
    return True, ""


def validate_media_bytes(data: bytes, kind: str = "image", max_mb: int = 5) -> tuple[bool, str, str]:
    if not data or len(data) > max_mb * 1024 * 1024: return False, f"फाइल {max_mb} MB से कम हो।", ""
    if kind == "image":
        if HAS_PIL:
            try:
                with Image.open(io.BytesIO(data)) as im:
                    im.verify(); fmt = (im.format or "").upper()
                    if fmt in {"PNG", "JPEG", "JPG", "WEBP"}: return True, "", ("jpg" if fmt == "JPEG" else fmt.lower())
            except Exception: pass
            return False, "केवल PNG/JPG/WEBP इमेज डालें।", ""
        if data.startswith(b"\x89PNG\r\n\x1a\n"): return True, "", "png"
        if data.startswith(b"\xff\xd8\xff"): return True, "", "jpg"
        return False, "अमान्य इमेज।", ""
    if kind == "pdf": return (True, "", "pdf") if data.startswith(b"%PDF") else (False, "केवल वैध PDF डालें।", "")
    if kind == "audio":
        if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3") or data[:4] == b"RIFF" or data.startswith(b"OggS"): return True, "", "mp3"
        return False, "केवल MP3/WAV/OGG ऑडियो डालें।", ""
    return False, "अमान्य फाइल।", ""


def save_media_file(folder: str, data: bytes, ext: str) -> str:
    os.makedirs(os.path.join(UPLOAD_DIR, folder), exist_ok=True)
    rel = os.path.join(folder, f"{secrets.token_hex(10)}.{ext}")
    with open(os.path.join(UPLOAD_DIR, rel), "wb") as f: f.write(data)
    return rel


def load_media_file(rel_path: str | None, blob: bytes | None = None):
    if rel_path and os.path.isfile(os.path.join(UPLOAD_DIR, rel_path)):
        with open(os.path.join(UPLOAD_DIR, rel_path), "rb") as f: return f.read()
    return blob


def generate_auto_thumbnail(title: str, author: str, mood: str = "Drama") -> bytes | None:
    if not HAS_PIL: return None
    img = Image.new("RGB", (480, 270), (15, 15, 24)); dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, 480, 6], fill=(245, 158, 11)); dr.rectangle([16, 22, 464, 248], outline=(245, 158, 11), width=2)
    dr.text((30, 45), "SCRIPT MANDI OFFICIAL", fill=(245, 158, 11)); dr.text((30, 95), str(title)[:38], fill=(255, 255, 255))
    dr.text((30, 145), f"By: {str(author)[:28]}", fill=(209, 213, 219)); dr.text((30, 195), f"Mood: {str(mood)[:22]}", fill=(236, 72, 153))
    buf = io.BytesIO(); img.save(buf, format="PNG"); return buf.getvalue()


def generate_tts_audio(text: str, lang: str = "hi") -> bytes | None:
    if not HAS_GTTS or not str(text).strip(): return None
    try:
        buf = io.BytesIO(); gTTS(text=str(text).strip()[:450], lang=lang, slow=False).write_to_fp(buf); return buf.getvalue()
    except Exception: return None


def hash_pwd(pwd: str) -> str:
    salt = os.urandom(16)
    return f"pbkdf2_sha256${salt.hex()}${hashlib.pbkdf2_hmac('sha256', str(pwd).encode(), salt, PBKDF2_ITER).hex()}"


def verify_pwd(pwd: str, stored: str) -> tuple[bool, bool]:
    if not stored: return False, False
    if stored.startswith("pbkdf2_sha256$"):
        p = stored.split("$")
        if len(p) != 3: return False, False
        try: s, e = bytes.fromhex(p[1]), bytes.fromhex(p[2])
        except ValueError: return False, False
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", str(pwd).encode(), s, PBKDF2_ITER), e), False
    ok = hmac.compare_digest(legacy_sha256(pwd), stored)
    return ok, ok


def upi_qr(upi: str, amt: float, note: str):
    uri = f"upi://pay?pa={upi}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG"); return buf.getvalue(), uri
    return None, uri


def wa_link(phone: str, msg: str):
    d = clean_phone(phone)
    num = f"91{d}" if len(d) == 10 else (d if len(d) >= 11 else None)
    return f"https://wa.me/{num}?text={urllib.parse.quote(msg)}" if num else None


def watermark_text(content: str, title: str, author: str, bname: str, bphone: str, oid) -> str:
    stmp = f"Licensed: {bname} ({mask_phone(bphone)}) | Order #{oid} | Script Mandi (स्क्रिप्ट मंडी)"
    return f"=== {title} | {author} ===\n{stmp}\n⚠️ कॉपीराइट सुरक्षित। शेयर करना वर्जित है।\n\n{content}\n\n[{stmp}]"


def to_csv(rows, skip=None) -> bytes:
    if not rows: return b""
    skip = set(skip or [])
    hdr = [h for h in rows[0].keys() if h not in skip]
    out = io.StringIO(); w = csv.writer(out); w.writerow(hdr)
    for r in rows: w.writerow([r[h] for h in hdr])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


# ---------------------------------------------------------
# Dual SQLite + Supabase (PostgreSQL via psycopg2) Adapter
# ---------------------------------------------------------
class DualCursor:
    def __init__(self, cur, pg: bool):
        self._cur, self._pg, self.lastrowid, self.rowcount = cur, pg, None, 0

    def _adapt_ddl(self, sql: str) -> str:
        if self._pg:
            return sql
        return (
            sql.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
            .replace("BYTEA", "BLOB")
            .replace("TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP", "TEXT DEFAULT ''")
            .replace("TIMESTAMPTZ", "TEXT")
            .replace("DOUBLE PRECISION", "REAL")
        )

    def _adapt_params_sql(self, sql: str, has_params: bool) -> str:
        s = self._adapt_ddl(sql)
        if self._pg and s.lstrip().upper().startswith("INSERT OR IGNORE INTO "):
            s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", s, flags=re.I) + " ON CONFLICT DO NOTHING"
        if not self._pg:
            return s
        # यदि params मौजूद हैं तभी literal % को %% करें और ? को %s में बदलें
        out, sq = [], False
        for ch in s:
            if ch == "'":
                sq = not sq
                out.append(ch)
            elif ch == "%" and has_params:
                out.append("%%")
            elif ch == "?" and not sq:
                out.append("%s")
            else:
                out.append(ch)
        return "".join(out)

    def execute(self, sql: str, params=()):
        has_p = bool(params)
        s = self._adapt_params_sql(sql, has_p)
        if has_p:
            self._cur.execute(s, params)
        else:
            self._cur.execute(s)
        self.rowcount = self._cur.rowcount
        if not self._pg:
            self.lastrowid = self._cur.lastrowid
        return self

    def executemany(self, sql: str, seq):
        seq_list = list(seq)
        if not seq_list:
            return self
        s = self._adapt_params_sql(sql, True)
        self._cur.executemany(s, seq_list)
        return self

    def fetchone(self): return self._cur.fetchone()
    def fetchall(self): return self._cur.fetchall()


class DualConn:
    def __init__(self, raw, pg: bool): self._raw, self._pg = raw, pg
    def cursor(self): return DualCursor(self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor), True) if self._pg else DualCursor(self._raw.cursor(), False)
    def execute(self, sql: str, params=()): return self.cursor().execute(sql, params)
    def executemany(self, sql: str, seq): return self.cursor().executemany(sql, seq)


def get_conn() -> DualConn:
    if is_postgres():
        return DualConn(psycopg2.connect(PG_URL), True)
    if os.path.dirname(DB_FILE): os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    raw = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA journal_mode=WAL;")
    raw.execute("PRAGMA foreign_keys=ON;")
    return DualConn(raw, False)


@contextmanager
def db_session():
    dc = get_conn()
    try:
        yield dc
        dc._raw.commit()
    except Exception:
        dc._raw.rollback()
        raise
    finally:
        dc._raw.close()


def db_insert_id(dc: DualConn, sql: str, params=()) -> int:
    if dc._pg:
        r = dc.execute(sql.rstrip(";") + " RETURNING id", params).fetchone()
        return int(r["id"]) if r else 0
    return int(dc.execute(sql, params).lastrowid)


def _add_cols(dc: DualConn, tbl: str, specs: list[tuple[str, str]]):
    ex = {r["column_name"] for r in dc.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (tbl,)).fetchall()} if dc._pg else {r["name"] for r in dc.execute(f"PRAGMA table_info({tbl})").fetchall()}
    for n, d in specs:
        if n not in ex:
            dc.execute(f"ALTER TABLE {tbl} ADD COLUMN {n} {d}")


def get_set(k: str, d: str = "") -> str:
    with db_session() as c:
        r = c.execute("SELECT value FROM admin_config WHERE key=?", (k,)).fetchone()
        return r["value"] if r else d


def set_set(k: str, v: str):
    with db_session() as c:
        c.execute("INSERT INTO admin_config (key,value,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (k, str(v), now_str()))


def log_adm(act: str, tt: str = "", tid: str = "", det: str = ""):
    with db_session() as c:
        c.execute("INSERT INTO admin_activity_logs (admin_label,action,target_type,target_id,details,created_at) VALUES ('Admin',?,?,?,?,?)", (act, str(tt), str(tid), det, now_str()))


def push_notif(uid: int, title: str, msg: str):
    with db_session() as c:
        c.execute("INSERT INTO notifications (user_id,title,message,is_read,created_at) VALUES (?,?,?,FALSE,?)", (int(uid), title, msg, now_str()))


def make_backup(prefix: str = "manual") -> str:
    if is_postgres(): return ""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bp = os.path.join(BACKUP_DIR, f"script_mandi_{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    s, d = sqlite3.connect(DB_FILE), sqlite3.connect(bp)
    try:
        with d: s.backup(d)
    finally: d.close(); s.close()
    return bp


def init_db(init_adm_pwd: str = "", pg_url_override: str = ""):
    global PG_URL
    if pg_url_override: PG_URL = pg_url_override.strip()
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db_session() as c:
        c.execute("CREATE TABLE IF NOT EXISTS admin_config (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS admin_sessions (token_hash TEXT PRIMARY KEY, admin_label TEXT NOT NULL, device_fp TEXT DEFAULT '', expires_at TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, name TEXT NOT NULL, whatsapp TEXT NOT NULL UNIQUE, email TEXT DEFAULT '', role TEXT NOT NULL DEFAULT 'buyer', password_hash TEXT NOT NULL, upi_id TEXT DEFAULT '', bio TEXT DEFAULT '', is_blocked BOOLEAN DEFAULT FALSE, is_verified_writer BOOLEAN DEFAULT FALSE, affiliate_code TEXT DEFAULT '', referred_by_code TEXT DEFAULT '', vip_until TEXT DEFAULT '', rank_xp INTEGER DEFAULT 0, streak_days INTEGER DEFAULT 0, last_login_date TEXT DEFAULT '', last_spin_date TEXT DEFAULT '', last_pred_date TEXT DEFAULT '', strike_count INTEGER DEFAULT 0, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS wallets (user_id INTEGER PRIMARY KEY, cash_balance DOUBLE PRECISION DEFAULT 0, super_coins INTEGER DEFAULT 0, bnpl_limit DOUBLE PRECISION DEFAULT 500, bnpl_used DOUBLE PRECISION DEFAULT 0, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_transactions (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, tx_type TEXT NOT NULL, amount DOUBLE PRECISION DEFAULT 0, coins INTEGER DEFAULT 0, description TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS spin_history (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, spin_number INTEGER NOT NULL, coins_won INTEGER NOT NULL, spin_date TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, spin_date))")
        c.execute("CREATE TABLE IF NOT EXISTS kyc_requests (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, pan_number TEXT NOT NULL, upi_id TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS payout_requests (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, user_name TEXT NOT NULL, user_whatsapp TEXT NOT NULL, payout_upi TEXT NOT NULL, requested_amount DOUBLE PRECISION NOT NULL, status TEXT DEFAULT 'pending', admin_note TEXT DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS scripts (id SERIAL PRIMARY KEY, seller_id INTEGER NOT NULL, title TEXT NOT NULL, subtitle TEXT DEFAULT '', author TEXT NOT NULL, category TEXT NOT NULL, category2 TEXT DEFAULT '', price DOUBLE PRECISION NOT NULL, preview TEXT NOT NULL, full_content TEXT NOT NULL, content_hash TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, status TEXT DEFAULT 'pending', is_featured BOOLEAN DEFAULT FALSE, rejection_reason TEXT DEFAULT '', unlocks_count INTEGER DEFAULT 0, likes_count INTEGER DEFAULT 0, thumbnail_path TEXT DEFAULT '', pdf_path TEXT DEFAULT '', audio_path TEXT DEFAULT '', free_episodes_content TEXT DEFAULT '', paid_episodes_content TEXT DEFAULT '', ai_disclosure TEXT DEFAULT '100% Human Written', series_name TEXT DEFAULT '', contributors TEXT DEFAULT '', keywords_7 TEXT DEFAULT '', age_rating TEXT DEFAULT 'All Ages (सभी के लिए)', is_adult_18 BOOLEAN DEFAULT FALSE, isbn_code TEXT DEFAULT '', preorder_date TEXT DEFAULT '', author_bio TEXT DEFAULT '', cowriter_whatsapp TEXT DEFAULT '', cowriter_split_pct INTEGER DEFAULT 0, is_draft BOOLEAN DEFAULT FALSE, mood_tag TEXT DEFAULT 'इमोशनल', is_budget_99 BOOLEAN DEFAULT FALSE, is_auction BOOLEAN DEFAULT FALSE, auction_min_bid DOUBLE PRECISION DEFAULT 0, auction_status TEXT DEFAULT 'none', auction_winner_id INTEGER, is_exclusive_sold BOOLEAN DEFAULT FALSE, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS orders (id SERIAL PRIMARY KEY, script_id INTEGER NOT NULL, script_title TEXT NOT NULL, seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, seller_whatsapp TEXT NOT NULL, seller_upi TEXT NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, buyer_email TEXT DEFAULT '', utr_number TEXT NOT NULL UNIQUE, cart_batch_id TEXT DEFAULT '', payment_method TEXT DEFAULT 'upi_manual', gateway_order_id TEXT DEFAULT '', gateway_payment_id TEXT DEFAULT '', amount DOUBLE PRECISION NOT NULL, commission_rate DOUBLE PRECISION NOT NULL, commission_amount DOUBLE PRECISION NOT NULL, seller_earning DOUBLE PRECISION NOT NULL, payment_status TEXT DEFAULT 'pending', unlock_code TEXT DEFAULT '', unlock_uses INTEGER DEFAULT 0, max_unlocks INTEGER DEFAULT 3, reseller_id INTEGER, resell_margin DOUBLE PRECISION DEFAULT 0, affiliate_code TEXT DEFAULT '', coupon_code TEXT DEFAULT '', has_hook_addon BOOLEAN DEFAULT FALSE, created_at TEXT NOT NULL, approved_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS refund_requests (id SERIAL PRIMARY KEY, order_id INTEGER NOT NULL, buyer_id INTEGER, buyer_name TEXT NOT NULL, buyer_whatsapp TEXT NOT NULL, refund_upi TEXT NOT NULL, reason TEXT NOT NULL, amount DOUBLE PRECISION NOT NULL, status TEXT DEFAULT 'pending', refund_utr TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT DEFAULT '')")
        c.execute("CREATE TABLE IF NOT EXISTS direct_messages (id SERIAL PRIMARY KEY, sender_key TEXT NOT NULL, receiver_key TEXT NOT NULL, sender_name TEXT NOT NULL, message TEXT NOT NULL, is_read BOOLEAN DEFAULT FALSE, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS notifications (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL, is_read BOOLEAN DEFAULT FALSE, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS support_tickets (id SERIAL PRIMARY KEY, user_id INTEGER, user_name TEXT NOT NULL, user_contact TEXT NOT NULL, category TEXT NOT NULL, subject TEXT NOT NULL, message TEXT NOT NULL, status TEXT DEFAULT 'open', admin_reply TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS danmu_comments (id SERIAL PRIMARY KEY, script_id INTEGER NOT NULL, user_name TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS wishlists (id SERIAL PRIMARY KEY, user_key TEXT NOT NULL, user_id INTEGER, script_id INTEGER NOT NULL, saved_price DOUBLE PRECISION NOT NULL, created_at TEXT NOT NULL, UNIQUE(user_key, script_id))")
        c.execute("CREATE TABLE IF NOT EXISTS triple_supports (id SERIAL PRIMARY KEY, user_key TEXT NOT NULL, script_id INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(user_key, script_id))")
        c.execute("CREATE TABLE IF NOT EXISTS stories_24h (id SERIAL PRIMARY KEY, author_name TEXT NOT NULL, caption TEXT NOT NULL, script_id INTEGER, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS live_bids (id SERIAL PRIMARY KEY, script_id INTEGER NOT NULL, bidder_id INTEGER NOT NULL, bidder_name TEXT NOT NULL, bidder_phone TEXT NOT NULL, bid_amount DOUBLE PRECISION NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS demand_posts (id SERIAL PRIMARY KEY, requester_id INTEGER, requester_name TEXT NOT NULL, requester_contact TEXT NOT NULL, category TEXT NOT NULL, budget DOUBLE PRECISION NOT NULL, title TEXT NOT NULL, requirements TEXT NOT NULL, status TEXT DEFAULT 'open', accepted_proposal_id INTEGER, escrow_amount DOUBLE PRECISION DEFAULT 0, escrow_status TEXT DEFAULT 'none', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS demand_proposals (id SERIAL PRIMARY KEY, demand_id INTEGER NOT NULL, seller_id INTEGER NOT NULL, seller_name TEXT NOT NULL, proposed_price DOUBLE PRECISION NOT NULL, pitch TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS creator_coupons (id SERIAL PRIMARY KEY, seller_id INTEGER NOT NULL, code TEXT NOT NULL UNIQUE, discount_pct INTEGER NOT NULL, is_active BOOLEAN DEFAULT TRUE, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS redeem_codes (code TEXT PRIMARY KEY, reward_type TEXT NOT NULL, reward_value INTEGER NOT NULL, max_uses INTEGER DEFAULT 100, uses INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS redeem_history (id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, code TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(user_id, code))")
        c.execute("CREATE TABLE IF NOT EXISTS quiz_questions (id SERIAL PRIMARY KEY, script_id INTEGER NOT NULL, question TEXT NOT NULL, opt_a TEXT NOT NULL, opt_b TEXT NOT NULL, opt_c TEXT NOT NULL, correct_opt TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS quiz_attempts (id SERIAL PRIMARY KEY, user_key TEXT NOT NULL, quiz_id INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(user_key, quiz_id))")
        c.execute("CREATE TABLE IF NOT EXISTS pw_batches (id SERIAL PRIMARY KEY, title TEXT NOT NULL, mentor_name TEXT NOT NULL, price DOUBLE PRECISION NOT NULL, schedule TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS pw_doubts (id SERIAL PRIMARY KEY, user_name TEXT NOT NULL, question TEXT NOT NULL, mentor_reply TEXT DEFAULT '', status TEXT DEFAULT 'open', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS saarthi_bookings (id SERIAL PRIMARY KEY, user_name TEXT NOT NULL, mentor_name TEXT NOT NULL, slot TEXT NOT NULL, topic TEXT NOT NULL, status TEXT DEFAULT 'booked', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS idea_vault (id SERIAL PRIMARY KEY, user_key TEXT NOT NULL, title TEXT NOT NULL, notes TEXT NOT NULL, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS reader_notes (id SERIAL PRIMARY KEY, user_key TEXT NOT NULL, script_id INTEGER NOT NULL, highlight_text TEXT NOT NULL, margin_note TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS tg_channels (id SERIAL PRIMARY KEY, title TEXT NOT NULL, owner_name TEXT NOT NULL, description TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS guilds (id SERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, leader_name TEXT NOT NULL, points INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS login_attempts (key TEXT PRIMARY KEY, fail_count INTEGER DEFAULT 0, locked_until TEXT, updated_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS otp_tokens (id SERIAL PRIMARY KEY, purpose TEXT NOT NULL, target TEXT NOT NULL, otp_hash TEXT NOT NULL, attempts INTEGER DEFAULT 0, expires_at TEXT NOT NULL, used BOOLEAN DEFAULT FALSE, created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS admin_activity_logs (id SERIAL PRIMARY KEY, admin_label TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT DEFAULT '', target_id TEXT DEFAULT '', details TEXT DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS user_sessions (token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, user_id INTEGER NOT NULL, device_fp TEXT DEFAULT '', expires_at TEXT NOT NULL, created_at TEXT NOT NULL)")

        if c.execute("SELECT value FROM admin_config WHERE key='initialized'").fetchone() is None:
            defs = [
                ("initialized", "1"), ("admin_upi", "scriptmandi@upi"), ("admin_whatsapp", "9876543210"),
                ("support_email", "support@scriptmandi.in"), ("commission_rate", "15"),
                ("admin_pass_hash", hash_pwd(init_adm_pwd) if init_adm_pwd else ""),
                ("tg_bot_token", ""), ("tg_chat_id", ""), ("gemini_api_key", ""), ("company_gstin", ""),
                ("razorpay_key_id", ""), ("razorpay_key_secret", ""), ("app_base_url", ""),
                ("smtp_host", "smtp.gmail.com"), ("smtp_port", "465"), ("smtp_user", ""), ("smtp_pass", ""),
                ("festival_theme", "default"), ("mega_gift_banner", "🎁 Mega Gift Drop: #1 SuperCoins Winner को मिलेगा ₹1,000 + VIP Pass!"),
                ("demo_otp_preview", "0"), ("min_payout_amount", "100"),
            ]
            c.executemany("INSERT OR IGNORE INTO admin_config (key,value) VALUES (?,?)", defs)


def load_sample_data() -> str:
    with db_session() as c:
        if c.execute("SELECT COUNT(*) as cnt FROM scripts").fetchone()["cnt"] > 0:
            return "ℹ️ सैंपल डेटा पहले से मौजूद है।"
        t = now_str()
        uid = db_insert_id(c, "INSERT OR IGNORE INTO users (name,whatsapp,email,role,password_hash,upi_id,bio,is_verified_writer,affiliate_code,rank_xp) VALUES ('आरव राइटर','9876500001','aarav@scriptmandi.in','seller',?,'aarav@upi','Hindi Thriller & KDP Author',TRUE,'SMARV01',1250)", (hash_pwd("Sample@123"),))
        if not uid:
            uid = c.execute("SELECT id FROM users WHERE whatsapp='9876500001'").fetchone()["id"]
        c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,100)", (uid,))
        txt1 = "अध्याय 1: रात के 2 बजे ट्रेन रुकी...\nअध्याय 2: आर्यन की डायरी ने पूरा केस बदल दिया।"
        txt2 = "सीन 1: महल के झरोखे से रानी साहिबा ने कहा — 'ताज से बढ़कर वचन होता है!'\nसीन 2: रणवीर की मुस्कान ने युद्ध पलट दिया।"
        sc1 = db_insert_id(c, "INSERT INTO scripts (seller_id,title,subtitle,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,is_featured,ai_disclosure,mood_tag,is_budget_99,isbn_code,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'approved',TRUE,?,?,TRUE,?,?)",
                           (uid, "द लास्ट स्टेशन (KDP Book)", "एक रात का रहस्य", "आरव राइटर", "E-Book / Novel / Book", 99.0, "रात के 2 बजे ट्रेन रुकी...", txt1, legacy_sha256(normalize_content(txt1)), "9876500001", "aarav@upi", "100% Human Written", "सस्पेंस / थ्रिलर", "SM-ISBN-001", t))
        c.execute("INSERT INTO scripts (seller_id,title,subtitle,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,is_featured,ai_disclosure,mood_tag,is_auction,auction_min_bid,auction_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'approved',TRUE,?,?,TRUE,499.0,'active',?)",
                  (uid, "रॉयल राजपूती शौर्य गाथा (Exclusive)", "मेगा ड्रामा स्क्रिप्ट", "आरव राइटर", "माइक्रो-ड्रामा स्क्रिप्ट", 499.0, "महल के झरोखे से रानी साहिबा ने कहा...", txt2, legacy_sha256(normalize_content(txt2)), "9876500001", "aarav@upi", "AI Assisted", "रॉयल राजपूती", t))
        c.execute("INSERT INTO stories_24h (author_name,caption,script_id,created_at) VALUES ('आरव राइटर','🔥 KDP ई-बुक ₹99 में!',?,?)", (sc1, t))
        c.execute("INSERT INTO quiz_questions (script_id,question,opt_a,opt_b,opt_c,correct_opt) VALUES (?,'द लास्ट स्टेशन में ट्रेन कितने बजे रुकी?','रात 2 बजे','सुबह 6 बजे','दोपहर 12 बजे','A')", (sc1,))
        c.executemany("INSERT OR IGNORE INTO redeem_codes (code,reward_type,reward_value,max_uses,uses) VALUES (?,?,?,100,0)", [("SCRIPT50", "coins", 50), ("FREEFIRE99", "coins", 99), ("SPIN100", "coins", 100)])
        c.execute("INSERT INTO pw_batches (title,mentor_name,price,schedule) VALUES ('YouTube & KDP Pro Batch 2026','आरव राइटर',499.0,'रोज शाम 7 PM लाइव')")
        c.execute("INSERT INTO tg_channels (title,owner_name,description) VALUES ('Script Mandi Official','Admin','नए स्क्रिप्ट और बाउंटी अलर्ट्स')")
        c.execute("INSERT OR IGNORE INTO guilds (name,leader_name,points) VALUES ('Royal Writers Guild','आरव राइटर',500)")
    return "✅ सैंपल डेटा लोड हो गया!"


# --- Sessions (Admin + Users), Rate Limit, OTP, Razorpay ---
def create_admin_session(device_fp: str = "web", hrs: int = 24 * 30) -> str:
    tok = secrets.token_urlsafe(24)
    exp = (utc_now() + timedelta(hours=hrs)).isoformat()
    with db_session() as c:
        c.execute("DELETE FROM admin_sessions WHERE expires_at < ?", (utc_now().isoformat(),))
        c.execute("INSERT INTO admin_sessions (token_hash,admin_label,device_fp,expires_at) VALUES (?,'Admin',?,?)", (legacy_sha256(tok), device_fp, exp))
    return tok


def resolve_admin_session(tok: str) -> bool:
    if not tok: return False
    with db_session() as c:
        r = c.execute("SELECT expires_at FROM admin_sessions WHERE token_hash=?", (legacy_sha256(tok),)).fetchone()
        if not r: return False
        exp = datetime.fromisoformat(r["expires_at"])
        if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
        if utc_now() > exp:
            c.execute("DELETE FROM admin_sessions WHERE token_hash=?", (legacy_sha256(tok),))
            return False
        return True


def revoke_admin_session(tok: str):
    if tok:
        with db_session() as c: c.execute("DELETE FROM admin_sessions WHERE token_hash=?", (legacy_sha256(tok),))


def create_session(role: str, uid: int, device_fp: str = "web", hrs: int = 24 * 30) -> str:
    tok = secrets.token_urlsafe(24)
    with db_session() as c:
        c.execute("DELETE FROM user_sessions WHERE expires_at < ?", (utc_now().isoformat(),))
        active = c.execute("SELECT token_hash FROM user_sessions WHERE user_id=? ORDER BY created_at DESC", (int(uid),)).fetchall()
        for old in active[1:]: c.execute("DELETE FROM user_sessions WHERE token_hash=?", (old["token_hash"],))
        c.execute("INSERT INTO user_sessions (token_hash,role,user_id,device_fp,expires_at,created_at) VALUES (?,?,?,?,?,?)",
                  (legacy_sha256(tok), role, int(uid), device_fp, (utc_now() + timedelta(hours=hrs)).isoformat(), utc_now().isoformat()))
    return tok


def resolve_session(tok: str):
    if not tok: return None, None
    with db_session() as c:
        r = c.execute("SELECT role,user_id,expires_at FROM user_sessions WHERE token_hash=?", (legacy_sha256(tok),)).fetchone()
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
        c.execute("INSERT INTO login_attempts (key,fail_count,locked_until,updated_at) VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET fail_count=excluded.fail_count,locked_until=excluded.locked_until,updated_at=excluded.updated_at", (key, cnt, lu, now.isoformat()))
        return max(0, mx - cnt), cnt >= mx


def clear_rate_limit(key: str):
    with db_session() as c: c.execute("DELETE FROM login_attempts WHERE key=?", (key,))


def create_otp(purpose: str, target: str) -> str:
    otp = f"{secrets.randbelow(900000) + 100000}"
    with db_session() as c:
        c.execute("UPDATE otp_tokens SET used=TRUE WHERE purpose=? AND target=? AND used=FALSE", (purpose, target))
        c.execute("INSERT INTO otp_tokens (purpose,target,otp_hash,attempts,expires_at,used,created_at) VALUES (?,?,?,0,?,FALSE,?)", (purpose, target, hash_pwd(otp), (utc_now() + timedelta(minutes=10)).isoformat(), utc_now().isoformat()))
    return otp


def verify_otp(purpose: str, target: str, otp_in: str) -> tuple[bool, str]:
    with db_session() as c:
        r = c.execute("SELECT * FROM otp_tokens WHERE purpose=? AND target=? AND used=FALSE ORDER BY id DESC LIMIT 1", (purpose, target)).fetchone()
        if not r: return False, "सक्रिय OTP नहीं मिला।"
        exp = datetime.fromisoformat(r["expires_at"])
        if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
        if utc_now() > exp or r["attempts"] >= 3:
            c.execute("UPDATE otp_tokens SET used=TRUE WHERE id=?", (r["id"],))
            return False, "OTP समाप्त/ब्लॉक है।"
        if verify_pwd(str(otp_in).strip(), r["otp_hash"])[0]:
            c.execute("UPDATE otp_tokens SET used=TRUE WHERE id=?", (r["id"],))
            return True, "OK"
        c.execute("UPDATE otp_tokens SET attempts=attempts+1 WHERE id=?", (r["id"],))
        return False, f"गलत OTP (शेष: {2 - r['attempts']})"


def tg_alert(msg: str) -> bool:
    t, cid = get_set("tg_bot_token").strip(), get_set("tg_chat_id").strip()
    if not (t and cid): return False
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{t}/sendMessage", data=urllib.parse.urlencode({"chat_id": cid, "text": msg}).encode(), method="POST"), timeout=4) as r:
            return r.status == 200
    except Exception: return False


def send_mail(to: str, sub: str, body: str, smtp_ov: dict = None) -> bool:
    if not validate_email(to): return False
    ov = smtp_ov or {}
    h = (ov.get("SMTP_HOST") or os.getenv("SMTP_HOST") or get_set("smtp_host")).strip()
    p = int(ov.get("SMTP_PORT") or os.getenv("SMTP_PORT") or get_set("smtp_port", "465") or 465)
    u = (ov.get("SMTP_USER") or os.getenv("SMTP_USER") or get_set("smtp_user")).strip()
    pw = (ov.get("SMTP_PASS") or os.getenv("SMTP_PASS") or get_set("smtp_pass")).strip()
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


def rzp_create_link(amt: float, desc: str, name: str, phone: str, email: str, ref_id: str, cb_url: str = "", ov: dict = None):
    kid, ksec = rzp_creds(ov)
    if not (kid and ksec): return False, {"error": "Razorpay Keys सेट नहीं हैं।"}
    pl = {"amount": int(round(amt * 100)), "currency": "INR", "description": desc[:200], "reference_id": ref_id[:40], "customer": {"name": name[:80], "contact": f"+91{clean_phone(phone)}"}}
    if validate_email(email): pl["customer"]["email"] = email.strip()
    if cb_url: pl["callback_url"], pl["callback_method"] = cb_url.strip(), "get"
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.razorpay.com/v1/payment_links", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST"), timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}


def rzp_fetch_link(plink: str, ov: dict = None):
    kid, ksec = rzp_creds(ov)
    if not (kid and ksec): return False, {"error": "No keys"}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.razorpay.com/v1/payment_links/{urllib.parse.quote(plink)}", headers={"Authorization": f"Basic {auth}"}, method="GET"), timeout=10) as r:
            return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}


def rzp_verify_sig(plink: str, ref: str, stt: str, pid: str, sig: str, ov: dict = None) -> bool:
    _, ksec = rzp_creds(ov)
    return bool(ksec and sig and hmac.compare_digest(hmac.new(ksec.encode(), f"{plink}|{ref}|{stt}|{pid}".encode(), hashlib.sha256).hexdigest(), sig))


# --- Atomic Wallets, Spins (1..499 Coins Only), Checkout, Refunds, Escrow ---
def credit_wallet(uid: int, amt: float = 0.0, coins: int = 0, desc: str = "Tx"):
    with db_session() as c:
        c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (int(uid),))
        c.execute("UPDATE wallets SET cash_balance=cash_balance+?, super_coins=super_coins+? WHERE user_id=?", (float(amt), int(coins), int(uid)))
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,?,?,?,?,?)",
                  (int(uid), "credit" if amt >= 0 and coins >= 0 else "debit", float(amt), int(coins), desc, now_str()))


def perform_daily_coin_spin(uid: int) -> tuple[bool, str, int, int]:
    """Awards SuperCoins ONLY (never cash) with sequential spin_number 1..499"""
    td = today_str()
    prize = secrets.choice([10, 20, 30, 50, 100, 150, 250, 499])
    with db_session() as c:
        if c.execute("SELECT id FROM spin_history WHERE user_id=? AND spin_date=?", (int(uid), td)).fetchone():
            return False, "⏳ आज का आपका Daily Spin पूरा हो चुका है। कल पुनः प्रयास करें!", 0, 0
        mx = c.execute("SELECT COALESCE(MAX(spin_number), 0) as m FROM spin_history WHERE user_id=?", (int(uid),)).fetchone()["m"]
        next_num = int(mx) + 1
        if next_num > 499:
            return False, "🏆 आपने इस सीज़न के अधिकतम 499 स्पिन पूरे कर लिए हैं! नए सीज़न की प्रतीक्षा करें।", 0, 499
        c.execute("INSERT INTO spin_history (user_id,spin_number,coins_won,spin_date) VALUES (?,?,?,?)", (int(uid), next_num, int(prize), td))
        c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (int(uid),))
        c.execute("UPDATE wallets SET super_coins=super_coins+? WHERE user_id=?", (int(prize), int(uid)))
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'credit',0,?,?,?)",
                  (int(uid), int(prize), f"Daily Spin #{next_num} (+{prize} Coins)", now_str()))
    return True, f"🎉 Spin #{next_num}: आपने **{prize} SuperCoins** जीते!", prize, next_num


def redeem_promo_code(uid: int, code_str: str) -> tuple[bool, str]:
    cu = code_str.strip().upper()
    if not cu: return False, "⚠️ कृपया कोड डालें।"
    with db_session() as c:
        if c.execute("SELECT id FROM redeem_history WHERE user_id=? AND code=?", (int(uid), cu)).fetchone():
            return False, "🚫 आप यह कोड पहले ही रिडीम कर चुके हैं!"
        rw = c.execute("SELECT * FROM redeem_codes WHERE code=? AND uses < max_uses", (cu,)).fetchone()
        if not rw: return False, "❌ कोड अमान्य/समाप्त है।"
        if c.execute("UPDATE redeem_codes SET uses=uses+1 WHERE code=? AND uses < max_uses", (cu,)).rowcount != 1:
            return False, "❌ कोड सीमा पूरी हो चुकी है।"
        c.execute("INSERT INTO redeem_history (user_id,code,created_at) VALUES (?,?,?)", (int(uid), cu, now_str()))
    credit_wallet(uid, coins=int(rw["reward_value"]), desc=f"Redeem {cu}")
    return True, f"🎉 कोड रिडीम सफल! +{rw['reward_value']} SuperCoins"


def request_atomic_withdrawal(uid: int, upi_id: str) -> tuple[bool, str]:
    if not upi_id or not str(upi_id).strip():
        return False, "⚠️ कृपया सही UPI ID डालें।"
    min_po = float(get_set("min_payout_amount", "100") or 100)
    with db_session() as c:
        kyc = c.execute("SELECT status FROM kyc_requests WHERE user_id=? ORDER BY id DESC LIMIT 1", (int(uid),)).fetchone()
        if not kyc or kyc["status"] != "verified":
            return False, "⚠️ विड्रॉल से पहले आपका KYC (PAN + UPI) Admin द्वारा Verified होना ज़रूरी है।"
        u = c.execute("SELECT name,whatsapp FROM users WHERE id=?", (int(uid),)).fetchone()
        w = c.execute("SELECT cash_balance FROM wallets WHERE user_id=?", (int(uid),)).fetchone()
        bal = float(w["cash_balance"]) if w else 0.0
        if not u or bal < min_po:
            return False, f"⚠️ न्यूनतम विड्रॉल राशि ₹{int(min_po)} है।"
        cur = c.execute("UPDATE wallets SET cash_balance=0 WHERE user_id=? AND cash_balance=? AND cash_balance>=?", (int(uid), bal, min_po))
        if cur.rowcount != 1:
            return False, "❌ विड्रॉल विफल — कृपया पेज रीफ्रेश कर पुनः प्रयास करें।"
        c.execute("INSERT INTO payout_requests (user_id,user_name,user_whatsapp,payout_upi,requested_amount,status,created_at) VALUES (?,?,?,?,?,'pending',?)",
                  (int(uid), u["name"], u["whatsapp"], upi_id.strip(), bal, now_str()))
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'debit',?,0,?,?)",
                  (int(uid), -bal, f"Withdrawal Requested ({upi_id.strip()})", now_str()))
    tg_alert(f"💸 Withdrawal Request: {u['name']} ₹{int(bal)}")
    return True, f"✅ ₹{int(bal)} का विड्रॉल अनुरोध दर्ज हो गया!"


def calc_cart_totals(items: list, coupon_code: str = "", addon_ids: set = None, resell_id=None, resell_margin: float = 0.0) -> tuple[float, list[dict]]:
    addon_ids = addon_ids or set()
    cp_seller, cp_pct = None, 0
    if coupon_code:
        with db_session() as c:
            cp = c.execute("SELECT seller_id,discount_pct FROM creator_coupons WHERE code=? AND is_active=TRUE", (coupon_code.strip().upper(),)).fetchone()
            if cp: cp_seller, cp_pct = int(cp["seller_id"]), int(cp["discount_pct"])
    breakdown, grand_total = [], 0.0
    for idx, it in enumerate(items, 1):
        base_p = float(it["price"])
        if cp_seller is not None and int(it["seller_id"]) == cp_seller:
            base_p = max(1.0, round(base_p * (100 - cp_pct) / 100.0))
        addon_p = 49.0 if it["id"] in addon_ids else 0.0
        rm_p = float(resell_margin) if (idx == 1 and resell_id and resell_margin) else 0.0
        item_tot = base_p + addon_p + rm_p
        grand_total += item_tot
        breakdown.append({"item": it, "item_tot": item_tot, "base_amt": base_p + addon_p, "resell_m": rm_p, "has_addon": bool(addon_p)})
    return grand_total, breakdown


def process_cart_order_batch(items: list, bname: str, bwa: str, bmail: str, pay_method: str, base_utr: str,
                             bid=None, coupon_code: str = "", aff_code: str = "", resell_id=None,
                             resell_margin: float = 0.0, addon_ids: set = None, gateway_order_id: str = "") -> tuple[str, list[int]]:
    comm_rate = float(get_set("commission_rate", "15") or 15)
    _, breakdown = calc_cart_totals(items, coupon_code, addon_ids, resell_id, resell_margin)
    batch_id = f"BATCH-{secrets.token_hex(4).upper()}"
    oids = []
    with db_session() as c:
        for idx, bd in enumerate(breakdown, 1):
            it = bd["item"]
            comm_a = round(bd["base_amt"] * comm_rate / 100.0)
            sell_e = max(0.0, bd["base_amt"] - comm_a)
            utr_i = base_utr if len(breakdown) == 1 else f"{base_utr}-{idx}"
            oid = db_insert_id(c, """
                INSERT INTO orders (script_id,script_title,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,buyer_email,utr_number,cart_batch_id,payment_method,gateway_order_id,amount,commission_rate,commission_amount,seller_earning,payment_status,reseller_id,resell_margin,affiliate_code,coupon_code,has_hook_addon,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?)
            """, (it["id"], it["title"], it["seller_id"], it["author"], it["seller_whatsapp"], it["seller_upi"], bid, bname, bwa, bmail, utr_i, batch_id, pay_method, gateway_order_id, bd["item_tot"], comm_rate, comm_a, sell_e, resell_id if idx == 1 else None, bd["resell_m"], aff_code, coupon_code.strip().upper(), bd["has_addon"], now_str()))
            oids.append(oid)
    return batch_id, oids


def approve_order(oid: int, gpid: str = "", utr: str = "") -> str:
    code = gen_unlock_code()
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or o["payment_status"] == "approved": return o["unlock_code"] if o else code
        if gpid and utr:
            c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=?,gateway_payment_id=?,utr_number=? WHERE id=?", (code, now_str(), gpid, utr, oid))
        else:
            c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=? WHERE id=?", (code, now_str(), oid))
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (o["script_id"],))
        sc = c.execute("SELECT cowriter_whatsapp,cowriter_split_pct,is_auction FROM scripts WHERE id=?", (o["script_id"],)).fetchone()
        sell_amt = float(o["seller_earning"])
        if sc and sc["cowriter_whatsapp"] and sc["cowriter_split_pct"] > 0:
            cw_row = c.execute("SELECT id FROM users WHERE whatsapp=?", (clean_phone(sc["cowriter_whatsapp"]),)).fetchone()
            if cw_row:
                cw_amt = round(sell_amt * int(sc["cowriter_split_pct"]) / 100.0)
                sell_amt = max(0.0, sell_amt - cw_amt)
                c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (cw_row["id"],))
                c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (cw_amt, cw_row["id"]))
        c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (o["seller_id"],))
        c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (sell_amt, o["seller_id"]))
        c.execute("UPDATE users SET rank_xp=rank_xp+50 WHERE id=?", (o["seller_id"],))
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'credit',?,0,?,?)", (o["seller_id"], sell_amt, f"Order #{oid}", now_str()))
        if sc and sc["is_auction"]:
            c.execute("UPDATE scripts SET is_exclusive_sold=TRUE,auction_status='sold' WHERE id=?", (o["script_id"],))
        if c.execute("SELECT COUNT(*) as cnt FROM orders WHERE seller_id=? AND payment_status='approved'", (o["seller_id"],)).fetchone()["cnt"] >= 5:
            c.execute("UPDATE users SET is_verified_writer=TRUE WHERE id=?", (o["seller_id"],))
        if o["buyer_id"]:
            coins = max(10, int(o["amount"] // 10))
            c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (o["buyer_id"],))
            c.execute("UPDATE wallets SET super_coins=super_coins+? WHERE user_id=?", (coins, o["buyer_id"]))
            c.execute("UPDATE users SET rank_xp=rank_xp+40 WHERE id=?", (o["buyer_id"],))
        if o["reseller_id"] and o["resell_margin"] > 0:
            c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (o["reseller_id"],))
            c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (float(o["resell_margin"]), o["reseller_id"]))
        if o["affiliate_code"]:
            l1 = c.execute("SELECT id,referred_by_code FROM users WHERE affiliate_code=?", (o["affiliate_code"],)).fetchone()
            if l1:
                a1, a2 = max(5.0, round(o["amount"] * 0.10)), max(2.0, round(o["amount"] * 0.03))
                c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (l1["id"],))
                c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (a1, l1["id"]))
                if l1["referred_by_code"]:
                    l2 = c.execute("SELECT id FROM users WHERE affiliate_code=?", (l1["referred_by_code"],)).fetchone()
                    if l2:
                        c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (l2["id"],))
                        c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (a2, l2["id"]))
    return code


def pay_from_wallet(buyer_id: int, items: list, coupon_code: str = "", aff_code: str = "", resell_id=None, resell_margin: float = 0.0, addon_ids: set = None) -> tuple[bool, str]:
    disc_total, _ = calc_cart_totals(items, coupon_code, addon_ids, resell_id, resell_margin)
    with db_session() as c:
        b = c.execute("SELECT * FROM users WHERE id=?", (buyer_id,)).fetchone()
        if not b: return False, "❌ यूज़र अकाउंट नहीं मिला।"
        cur = c.execute("UPDATE wallets SET cash_balance=cash_balance-? WHERE user_id=? AND cash_balance>=?", (float(disc_total), buyer_id, float(disc_total)))
        if cur.rowcount != 1: return False, f"❌ वॉलेट में पर्याप्त बैलेंस नहीं है (आवश्यक: ₹{int(disc_total)})।"
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'debit',?,0,?,?)", (buyer_id, -float(disc_total), f"Wallet Checkout ({len(items)} items)", now_str()))
    _, oids = process_cart_order_batch(items, b["name"], b["whatsapp"], b["email"], "wallet", f"WAL-{secrets.token_hex(5).upper()}", bid=buyer_id, coupon_code=coupon_code, aff_code=aff_code, resell_id=resell_id, resell_margin=resell_margin, addon_ids=addon_ids)
    for oid in oids: approve_order(oid)
    return True, f"🎉 वॉलेट से ₹{int(disc_total)} का पेमेंट सफल! सभी {len(oids)} आइटम अनलॉक हो गए!"


def approve_refund_with_reversal(refund_id: int, refund_utr: str = "WALLET-REV"):
    with db_session() as c:
        rf = c.execute("SELECT * FROM refund_requests WHERE id=?", (refund_id,)).fetchone()
        if not rf or rf["status"] != "pending": return
        o = c.execute("SELECT * FROM orders WHERE id=?", (rf["order_id"],)).fetchone()
        c.execute("UPDATE refund_requests SET status='processed',refund_utr=?,updated_at=? WHERE id=?", (refund_utr or "WALLET-REV", now_str(), refund_id))
        if o:
            c.execute("UPDATE orders SET payment_status='refunded',unlock_uses=max_unlocks WHERE id=?", (o["id"],))
            c.execute("UPDATE wallets SET cash_balance=cash_balance-? WHERE user_id=?", (float(o["seller_earning"]), o["seller_id"]))
            c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'debit',?,0,?,?)", (o["seller_id"], -float(o["seller_earning"]), f"Refund Reversal #{o['id']}", now_str()))
            if o["buyer_id"]:
                c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (o["buyer_id"],))
                c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (float(rf["amount"]), o["buyer_id"]))
                c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'credit',?,0,?,?)", (o["buyer_id"], float(rf["amount"]), f"Refund Credited #{o['id']}", now_str()))


def accept_demand_with_escrow(demand_id: int, proposal_id: int, buyer_id: int) -> tuple[bool, str]:
    with db_session() as c:
        pr = c.execute("SELECT * FROM demand_proposals WHERE id=? AND demand_id=?", (proposal_id, demand_id)).fetchone()
        if not pr: return False, "प्रपोजल नहीं मिला।"
        if c.execute("UPDATE wallets SET cash_balance=cash_balance-? WHERE user_id=? AND cash_balance>=?", (float(pr["proposed_price"]), buyer_id, float(pr["proposed_price"]))).rowcount != 1:
            return False, "❌ एस्क्रो होल्ड के लिए वॉलेट में पर्याप्त बैलेंस नहीं है।"
        c.execute("UPDATE demand_proposals SET status='accepted' WHERE id=?", (proposal_id,))
        c.execute("UPDATE demand_posts SET status='in_progress',accepted_proposal_id=?,escrow_amount=?,escrow_status='held' WHERE id=?", (proposal_id, float(pr["proposed_price"]), demand_id))
        return True, "🔒 एस्क्रो पेमेंट सुरक्षित लॉक!"


def release_demand_escrow(demand_id: int) -> tuple[bool, str]:
    with db_session() as c:
        dm = c.execute("SELECT * FROM demand_posts WHERE id=?", (demand_id,)).fetchone()
        if not dm or dm["escrow_status"] != "held": return False, "कोई सक्रिय एस्क्रो नहीं मिला।"
        pr = c.execute("SELECT * FROM demand_proposals WHERE id=?", (dm["accepted_proposal_id"],)).fetchone()
        amt = float(dm["escrow_amount"]); net = max(0.0, amt - round(amt * float(get_set("commission_rate", "15") or 15) / 100.0))
        if pr:
            c.execute("INSERT OR IGNORE INTO wallets (user_id,cash_balance,super_coins) VALUES (?,0,0)", (pr["seller_id"],))
            c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (net, pr["seller_id"]))
            c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'credit',?,0,?,?)", (pr["seller_id"], net, f"Escrow Released #{demand_id}", now_str()))
        c.execute("UPDATE demand_posts SET status='completed',escrow_status='released' WHERE id=?", (demand_id,))
    return True, "✅ एस्क्रो पेमेंट राइटर के वॉलेट में रिलीज हो गया!"


def refund_demand_escrow(demand_id: int) -> tuple[bool, str]:
    with db_session() as c:
        dm = c.execute("SELECT * FROM demand_posts WHERE id=?", (demand_id,)).fetchone()
        if not dm or dm["escrow_status"] != "held" or not dm["requester_id"]: return False, "रिफंड योग्य एस्क्रो नहीं मिला।"
        amt = float(dm["escrow_amount"])
        c.execute("UPDATE wallets SET cash_balance=cash_balance+? WHERE user_id=?", (amt, dm["requester_id"]))
        c.execute("INSERT INTO wallet_transactions (user_id,tx_type,amount,coins,description,created_at) VALUES (?,'credit',?,0,?,?)", (dm["requester_id"], amt, f"Escrow Refunded #{demand_id}", now_str()))
        c.execute("UPDATE demand_posts SET status='cancelled',escrow_status='refunded' WHERE id=?", (demand_id,))
    return True, f"💸 ₹{int(amt)} एस्क्रो खरीदार के वॉलेट में रिफंड हो गया!"


def update_script_price_with_alerts(script_id: int, new_price: float):
    with db_session() as c:
        sc = c.execute("SELECT title,price FROM scripts WHERE id=?", (script_id,)).fetchone()
        if not sc: return
        old_p = float(sc["price"])
        c.execute("UPDATE scripts SET price=?,is_budget_99=? WHERE id=?", (float(new_price), bool(new_price <= 99), script_id))
        if float(new_price) < old_p:
            for w in c.execute("SELECT user_id FROM wishlists WHERE script_id=? AND user_id IS NOT NULL", (script_id,)).fetchall():
                c.execute("INSERT INTO notifications (user_id,title,message,is_read,created_at) VALUES (?,?,?,FALSE,?)", (w["user_id"], "🔥 Price Drop Alert!", f"'{sc['title']}' अब ₹{int(old_p)} से घटकर ₹{int(new_price)} में उपलब्ध है!", now_str()))


def is_verified_buyer(sid: int, bid=None, bwa: str = "") -> bool:
    cw = clean_phone(bwa)
    with db_session() as c:
        if bid and cw: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND (buyer_id=? OR buyer_whatsapp=?) LIMIT 1", (sid, bid, cw)).fetchone()
        elif bid: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND buyer_id=? LIMIT 1", (sid, bid)).fetchone()
        elif cw: r = c.execute("SELECT id FROM orders WHERE script_id=? AND payment_status='approved' AND buyer_whatsapp=? LIMIT 1", (sid, cw)).fetchone()
        else: return False
    return r is not None


def check_dup_script(txt: str, ignore_id=None) -> tuple[bool, str]:
    nn = normalize_content(txt); nh = legacy_sha256(nn)
    with db_session() as c:
        ex = c.execute("SELECT id FROM scripts WHERE content_hash=? AND status NOT IN ('rejected','archived') AND id!=?", (nh, ignore_id or -1)).fetchone()
        if ex: return True, f"यह स्क्रिप्ट #{ex['id']} की हूबहू कॉपी है।"
        cands = c.execute("SELECT id,full_content FROM scripts WHERE status NOT IN ('rejected','archived') AND id!=?", (ignore_id or -1,)).fetchall()
    for r in cands:
        if difflib.SequenceMatcher(None, nn, normalize_content(r["full_content"])).ratio() >= 0.80:
            return True, f"यह स्क्रिप्ट #{r['id']} से बहुत मिलती-जुलती है।"
    return False, ""
# END OF db_backend.py