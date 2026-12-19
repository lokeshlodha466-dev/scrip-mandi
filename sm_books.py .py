import base64, difflib, html, io, json, os, re
import streamlit as st
import streamlit.components.v1 as components

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import docx
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False

try:
    from pypdf import PdfReader
    HAS_PDF = True
except ImportError:
    HAS_PDF = False

from sm_auth import has_active_sub, make_page_read_token, verify_page_read_token
from sm_config import (
    CHARS_PER_PAGE, COVER_THEMES, MAX_COVER_BYTES, MAX_DAILY_SUB_PAGES_PER_USER,
    MAX_DP_BYTES, MAX_SCREENSHOT_BYTES, MIN_DP_BYTES, MIN_SUB_READ_SEC,
    cur_month_str, now_str, rget, safe_int, spinner_html, today_iso,
)
from sm_db import UPLOAD_DIR, db_session, decompress_content

BANNED_WORDS_RE = re.compile(
    r"\b(porn|xxx|xvideos|xnxx|sexvideo|nude|hentai|rape|incest|escort|fuck|bitch|bastard|chutiya|madarchod|behenchod|bhosdike|randi|gand|lund|chut)\b",
    flags=re.I,
)
JUNK_WORDS = {"asdf", "asdfgh", "qwerty", "zxcvb", "test", "demo", "sample", "abcd", "xyz", "lorem", "ipsum", "aaaa", "xxxx"}

def _prepare_rgb(raw_bytes: bytes):
    chk = Image.open(io.BytesIO(raw_bytes))
    chk.verify()
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    return img.convert("RGB")

def compress_image_b64(raw_bytes: bytes, max_bytes: int, max_dim: tuple[int, int] = (540, 760)) -> str:
    img = _prepare_rgb(raw_bytes)
    img.thumbnail(max_dim)
    best, fmt = None, ("WEBP" if max_bytes <= 40 * 1024 else "JPEG")
    for _ in range(5):
        for q in (78, 66, 54, 42, 32, 22):
            buf = io.BytesIO()
            img.save(buf, format=fmt, quality=q, optimize=True)
            data = buf.getvalue()
            best = data
            if len(data) <= max_bytes:
                return f"data:{'image/webp' if fmt=='WEBP' else 'image/jpeg'};base64," + base64.b64encode(data).decode("ascii")
        img = img.resize((max(90, int(img.width * 0.74)), max(120, int(img.height * 0.74))))
    return f"data:{'image/webp' if fmt=='WEBP' else 'image/jpeg'};base64," + base64.b64encode(best).decode("ascii")

compress_cover_b64 = lambda rb, mb=MAX_COVER_BYTES: compress_image_b64(rb, mb, (540, 760))
compress_screenshot_b64 = lambda rb, mb=MAX_SCREENSHOT_BYTES: compress_image_b64(rb, mb, (850, 1100))

def compress_dp_1_to_3kb(raw_bytes: bytes) -> str:
    base_img, best_under_3k = _prepare_rgb(raw_bytes), None
    for side in (96, 84, 72, 64, 56, 48, 40, 120):
        sq = ImageOps.fit(base_img, (side, side))
        for q in (82, 70, 58, 46, 36, 26, 18, 12):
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

def extract_pdf_text(raw_bytes: bytes) -> tuple[bool, str]:
    if not HAS_PDF:
        return False, "⚠️ सर्वर पर PDF रीडर (pypdf) उपलब्ध नहीं है।"
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages]
        txt = "\n\n".join(p for p in pages if p)
        if len(txt.strip()) < 30:
            return False, "⚠️ यह PDF स्कैन की हुई इमेज लग रही है (टेक्स्ट नहीं निकला)। कृपया टेक्स्ट-आधारित PDF, .docx अपलोड करें या टेक्स्ट पेस्ट करें।"
        return True, txt
    except Exception:
        return False, "⚠️ यह PDF फ़ाइल करप्ट या पासवर्ड-लॉक्ड है, कृपया दूसरी फ़ाइल चुनें।"

def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    return set(words) if len(words) < n else {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_cross_match(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, int, int, int, list[str]]:
    all_txt = f"{title}\n{preview}\n{full_text}".lower()
    words = re.findall(r"\w+", full_text.lower())
    uniq_words, warnings = set(words), []
    if len(words) < 12 or len(uniq_words) < 8:
        return True, 0, 0, 0, ["❌ जानकारी बहुत कम है (≥12 सही शब्द लिखें)।"]
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18:
        return True, 0, 0, 0, ["❌ Spam / एक ही शब्द की अत्यधिक पुनरावृत्ति पकड़ी गई।"]
    for pat, msg in [
        (r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह"),
        (r"pocket\s*fm|kukufm|pratilipi|pratlipi|wattpad|scribd|amazon|kindle", "दूसरे प्लेटफ़ॉर्म का नाम"),
        (r"https?://|www\.|t\.me/|wa\.me/", "बाहरी लिंक वर्जित है"),
    ]:
        if re.search(pat, all_txt, flags=re.I):
            warnings.append(msg)
    max_sim, match_sid, match_uid = 0, 0, 0
    if existing_rows:
        s_new = _shingles(full_text, 4)
        for er in existing_rows:
            s_old = _shingles(decompress_content(er["full_content"]), 4)
            if s_new and s_old:
                sim = int(round(100 * len(s_new & s_old) / max(1, min(len(s_new), len(s_old)))))
                if sim > max_sim:
                    max_sim, match_sid, match_uid = sim, int(er["id"]), int(er["seller_id"])
    if max_sim >= 35:
        warnings.append(f"पुरानी पुस्तक #{match_sid} से {max_sim}% समानता (30% स्प्लिट लागू)")
    return False, max_sim, match_sid, match_uid, warnings

def _looks_gibberish(txt: str) -> bool:
    s = str(txt or "").strip()
    if re.search(r"(.)\1{6,}", s):
        return True
    words = re.findall(r"[A-Za-z\u0900-\u097F]{2,}", s)
    if not words:
        return True
    if any(w.lower() in JUNK_WORDS for w in words[:4]) and len(words) <= 6:
        return True
    long_cons = sum(1 for w in words if re.match(r"^[bcdfghjklmnpqrstvwxyz]{6,}$", w.lower()))
    return (long_cons / max(1, len(words))) > 0.25

def validate_book_submission(
    title: str, desc: str, lang: str, preview: str, full_text: str,
    price: int, bundle_price: int, pb_price: int, pod_link: str, hardcopy_on: bool,
    existing_rows=None, skip_sid: int = 0,
) -> tuple[bool, list[str], int, int, int, list[str]]:
    errs = []
    t_s, d_s, p_s, f_s = title.strip(), desc.strip(), preview.strip(), full_text.strip()
    if len(t_s) < 5 or len(t_s.split()) < 2 or _looks_gibberish(t_s):
        errs.append("❌ शीर्षक कम से कम 5 अक्षर और 2 सार्थक शब्दों का होना चाहिए (Test/Demo/अंड-शंड अमान्य)।")
    if len(d_s) < 25 or len(d_s.split()) < 5 or d_s.lower() == t_s.lower() or _looks_gibberish(d_s):
        errs.append("❌ पूरा विवरण (Description) कम से कम 25 अक्षर व 5 अर्थपूर्ण शब्दों का लिखें।")
    if len(p_s) < 80 or len(p_s.split()) < 15 or _looks_gibberish(p_s):
        errs.append("❌ मुफ़्त सैंपल कम से कम 80 अक्षर (15+ शब्द) का होना अनिवार्य है।")
    f_words = f_s.split()
    if len(f_words) < 150 or _looks_gibberish(f_s[:600]):
        errs.append("❌ पूरी किताब में कम से कम 150 सार्थक शब्द होने चाहिए (अधूरा या अंड-शंड टेक्स्ट अमान्य)।")
    if len(p_s) > len(f_s):
        errs.append("❌ मुफ़्त सैंपल पूरी किताब से बड़ा नहीं हो सकता।")

    lines = [ln.strip().lower() for ln in f_s.splitlines() if len(ln.strip()) > 10]
    if len(lines) >= 8 and (len(set(lines)) / len(lines)) < 0.55:
        errs.append("❌ एक ही लाइन बार-बार कॉपी-पेस्ट करके पेज बढ़ाना वर्जित है।")

    combined = f"{t_s}\n{d_s}\n{p_s}\n{f_s}"
    if BANNED_WORDS_RE.search(combined):
        errs.append("🚫 अश्लील, गाली-गलौज या प्रतिबंधित शब्द पाए गए (0% टॉलरेंस नियम)।")
    if re.search(r"<\s*(script|iframe|object|embed)|https?://|t\.me/|wa\.me/|amazon|kindle|pocket\s*fm|kukufm", combined, flags=re.I):
        errs.append("🚫 कंटेंट में बाहरी लिंक, HTML कोड या दूसरे प्लेटफ़ॉर्म का नाम वर्जित है।")

    if "Hindi" in lang or "Marathi" in lang:
        dev_chars = len(re.findall(r"[\u0900-\u097F]", f_s))
        if dev_chars < 30:
            errs.append(f"❌ आपने भाषा '{lang}' चुनी है, पर किताब में देवनागरी शब्द नहीं मिले—कृपया सही भाषा चुनें या सही टेक्स्ट डालें।")

    if int(bundle_price) < max(500, int(price)):
        errs.append("❌ Exclusive / Bundle कीमत ≥ ₹500 और ई-बुक कीमत से अधिक या बराबर होनी चाहिए।")
    if hardcopy_on:
        if int(pb_price) <= int(price):
            errs.append("❌ Paperback (Hard Copy) कीमत ई-बुक कीमत से अधिक होनी चाहिए।")
        if not str(pod_link or "").strip().startswith(("http://", "https://")):
            errs.append("❌ Hard Copy के लिए वैध Print-on-Demand URL (`https://...`) डालें।")

    rows_chk = [r for r in (existing_rows or []) if int(r["id"]) != int(skip_sid)]
    hard_blk, sim_pct, m_sid, m_uid, warns = check_copyright_cross_match(t_s, p_s, f_s, rows_chk)
    if hard_blk:
        errs.extend(warns)
    return (len(errs) == 0), errs, sim_pct, m_sid, m_uid, warns

def split_content_pages(text: str, max_chars: int = CHARS_PER_PAGE) -> list[str]:
    clean = decompress_content(text).strip()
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

def save_reading_progress(uid: int, sid: int, page_no: int, total_pages: int):
    if not uid:
        return
    with db_session() as c:
        c.execute(
            "INSERT INTO reading_progress (user_id,script_id,current_page,total_pages,last_read_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id,script_id) DO UPDATE SET current_page=excluded.current_page, total_pages=excluded.total_pages, last_read_at=excluded.last_read_at",
            (int(uid), int(sid), int(page_no), int(total_pages), now_str()),
        )

def get_reading_progress(uid: int, sid: int) -> int:
    if not uid:
        return 1
    with db_session() as c:
        r = c.execute("SELECT current_page FROM reading_progress WHERE user_id=? AND script_id=?", (int(uid), int(sid))).fetchone()
        return max(1, int(r["current_page"])) if r else 1

def toggle_bookmark(uid: int, sid: int, page_no: int, note: str = "") -> bool:
    if not uid:
        return False
    with db_session() as c:
        ex = c.execute("SELECT id FROM bookmarks WHERE user_id=? AND script_id=? AND page_no=?", (int(uid), int(sid), int(page_no))).fetchone()
        if ex:
            c.execute("DELETE FROM bookmarks WHERE id=?", (int(ex["id"]),))
            return False
        c.execute("INSERT INTO bookmarks (user_id,script_id,page_no,note,created_at) VALUES (?,?,?,?,?)", (int(uid), int(sid), int(page_no), note[:100], now_str()))
        return True

def get_user_bookmarks(uid: int, sid: int = 0) -> list[dict]:
    if not uid:
        return []
    with db_session() as c:
        if sid:
            return [dict(r) for r in c.execute("SELECT * FROM bookmarks WHERE user_id=? AND script_id=? ORDER BY page_no ASC", (int(uid), int(sid))).fetchall()]
        return [dict(r) for r in c.execute("SELECT b.*, s.title, s.book_code FROM bookmarks b LEFT JOIN scripts s ON b.script_id=s.id WHERE b.user_id=? ORDER BY b.id DESC LIMIT 40", (int(uid),)).fetchall()]

def record_verified_page_read(user, script_id: int, seller_id: int, page_no: int, total_pages: int, timer_token: str) -> tuple[bool, str]:
    if not user:
        return False, "🔒 पेज वेरिफिकेशन के लिए लॉगिन आवश्यक है।"
    reader_id = int(user["id"])
    if reader_id == int(seller_id):
        return False, "ℹ️ लेखक के स्वयं के पढ़ने पर पेज व्यू नहीं गिना जाता।"
    sub_ok, sub_pl, _ = has_active_sub(user)
    if not sub_ok:
        return False, "ℹ️ केवल सक्रिय सब्सक्रिप्शन पाठकों के पेज व्यू Author Revenue Fund में जुड़ते हैं।"
    if int(page_no) < 1 or int(page_no) > max(1, int(total_pages)):
        return False, "⚠️ अमान्य पेज संख्या।"
    tok_ok, elapsed_sec = verify_page_read_token(timer_token, reader_id, script_id, page_no)
    if not tok_ok:
        return False, "⚠️ अमान्य रीडिंग सेशन टोकन।"
    if elapsed_sec < MIN_SUB_READ_SEC:
        return False, f"⏳ कृपया पेज ध्यान से पढ़ें ({elapsed_sec}/{MIN_SUB_READ_SEC} सेकंड हुए हैं)।"

    max_day = safe_int(sub_pl.get("max_pages_day"), MAX_DAILY_SUB_PAGES_PER_USER)
    rdate, rm = today_iso(), cur_month_str()
    with db_session() as c:
        day_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM page_reads WHERE reader_id=? AND read_date=?", (reader_id, rdate)).fetchone()["cnt"])
        if day_cnt >= max_day:
            return False, f"🚫 आपके प्लान की दैनिक वेरिफाइड पेज सीमा ({max_day} पेज/दिन) पूरी हो गई है।"
        if c.execute("SELECT id FROM page_reads WHERE reader_id=? AND script_id=? AND page_no=? AND read_date=?", (reader_id, int(script_id), int(page_no), rdate)).fetchone():
            return False, "✅ आज इस पेज का व्यू पहले ही दर्ज हो चुका है।"
        c.execute(
            "INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,read_date,read_month,settled,created_at) VALUES (?,?,?,?,?,?,?,0,?)",
            (reader_id, int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rdate, rm, now_str()),
        )
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
    get_approved_books_cached.clear()
    return True, f"✅ पेज {page_no} वेरिफाइड! ({elapsed_sec}s पठन Author Revenue Fund में जुड़ा)"

@st.cache_data(ttl=90, show_spinner=False)
def get_user_unlocked_ids_cached(uid: int) -> set[int]:
    if not uid:
        return set()
    with db_session() as c:
        return {int(r["script_id"]) for r in c.execute("SELECT script_id FROM orders WHERE buyer_id=? AND payment_status='approved'", (int(uid),)).fetchall()}

def user_has_book_access(user, item: dict) -> tuple[bool, bool]:
    if not item:
        return False, False
    sid = int(item["id"])
    if user and safe_int(rget(item, "exclusive_buyer_id", 0), 0) == int(user["id"]):
        return True, True
    if sid in st.session_state.get("unlocked", {}):
        return True, False
    if not user:
        return False, False
    uid = int(user["id"])
    sname = str(rget(item, "series_name", "") or "").strip()
    seller_id = int(item["seller_id"])
    with db_session() as c:
        o = c.execute("SELECT license_type FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved' ORDER BY id DESC LIMIT 1", (sid, uid)).fetchone()
        if o:
            return True, (str(o["license_type"]) == "exclusive")
        if sname:
            so = c.execute(
                "SELECT o.id FROM orders o INNER JOIN scripts s ON o.script_id=s.id WHERE s.series_name=? AND s.seller_id=? AND o.buyer_id=? AND o.payment_status='approved' AND o.license_type='exclusive' LIMIT 1",
                (sname, seller_id, uid),
            ).fetchone()
            if so:
                return True, True
        for b_row in c.execute("SELECT s.bundle_books FROM orders o INNER JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? AND o.payment_status='approved' AND COALESCE(s.bundle_books,'')!=''", (uid,)).fetchall():
            b_ids = {safe_int(x, 0) for x in str(b_row["bundle_books"]).split(",") if x.strip()}
            if sid in b_ids:
                return True, False
    return False, False

@st.cache_data(ttl=180, show_spinner=False)
def get_approved_books_cached() -> list[dict]:
    with db_session() as c:
        return [
            dict(r)
            for r in c.execute(
                "SELECT s.id,s.book_code,s.seller_id,s.item_type,s.series_name,s.volume_no,s.bundle_books,s.subject,s.language,s.description,s.title,s.author,s.price,s.bundle_price,s.paperback_price,s.pod_link,s.preview,s.status,s.unlocks_count,s.sub_page_reads,s.cover_path,s.edit_month,s.monthly_edits,s.is_sold_out,s.word_count,s.page_count,s.avg_rating,s.rating_count,s.low_comm_perk,s.created_at,COALESCE(u.is_verified_creator,0) AS is_verified_creator "
                "FROM scripts s LEFT JOIN sm_users u ON s.seller_id=u.id WHERE s.status='approved' AND COALESCE(s.is_sold_out,0)=0 ORDER BY s.id DESC"
            ).fetchall()
        ]

@st.cache_data(ttl=120, show_spinner=False)
def get_book_by_id_cached(sid: int):
    with db_session() as c:
        r = c.execute(
            "SELECT s.*, COALESCE(u.is_verified_creator,0) AS is_verified_creator FROM scripts s LEFT JOIN sm_users u ON s.seller_id=u.id WHERE s.id=? AND s.status IN ('approved','hidden')",
            (int(sid),),
        ).fetchone()
        if not r:
            return None
        d = dict(r)
        d["full_content"] = decompress_content(d.get("full_content", ""))
        return d

@st.cache_data(ttl=120, show_spinner=False)
def get_series_volumes_cached(series_name: str, seller_id: int) -> list[dict]:
    if not str(series_name or "").strip():
        return []
    with db_session() as c:
        return [
            dict(r)
            for r in c.execute(
                "SELECT id,book_code,title,volume_no,price,bundle_price,page_count,is_sold_out FROM scripts WHERE status='approved' AND COALESCE(is_sold_out,0)=0 AND series_name=? AND seller_id=? ORDER BY volume_no ASC, id ASC",
                (series_name.strip(), int(seller_id)),
            ).fetchall()
        ]

@st.cache_data(ttl=120, show_spinner=False)
def get_author_info_cached(aid: int) -> tuple[dict, list[dict]]:
    with db_session() as c:
        au = c.execute("SELECT id,name,dp_b64,pen_name,bio,genres,languages,experience,social_links,is_verified_creator FROM sm_users WHERE id=?", (int(aid),)).fetchone()
        f_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM follows WHERE creator_id=?", (int(aid),)).fetchone()["cnt"])
        items = [dict(r) for r in c.execute("SELECT id,book_code,seller_id,item_type,series_name,volume_no,subject,language,description,title,author,price,bundle_price,paperback_price,unlocks_count,sub_page_reads,cover_path,avg_rating,rating_count,page_count,preview FROM scripts WHERE seller_id=? AND status='approved' AND COALESCE(is_sold_out,0)=0 ORDER BY id DESC", (int(aid),)).fetchall()]
        prof = dict(au) if au else {"id": aid, "name": (items[0]["author"] if items else "अज्ञात लेखक")}
        prof["follower_count"] = f_cnt
        return prof, items

def normalize_cat_match(row: dict, sel: str) -> bool:
    if not sel or sel == "All eBooks":
        return True
    s = sel.lower()
    if s == "history":
        return "historical" in str(row.get("subject", "")).lower()
    if s == "storytelling":
        return "story" in str(row.get("subject", "")).lower()
    if s == "editing guides":
        return "guide" in str(row.get("subject", "")).lower()
    if s == "bundles":
        return row.get("item_type") == "Value Bundle"
    if s == "ebook series":
        return row.get("item_type") == "Book Series"
    return sel == str(row.get("item_type") or "") or sel == str(row.get("subject") or "")

def smart_search_books(rows: list[dict], query: str) -> tuple[list[dict], bool]:
    q = str(query or "").strip().lower()
    if not q:
        return rows, False
    tokens = [t for t in re.split(r"\s+", q) if t]
    exact_hits = []
    for r in rows:
        hay = " ".join(
            str(r.get(k) or "") for k in ("id", "book_code", "title", "author", "series_name", "subject", "language", "description", "preview", "item_type")
        ).lower()
        if all(tok in hay for tok in tokens):
            exact_hits.append(r)
    if exact_hits:
        return exact_hits, False

    scored = []
    for r in rows:
        hay = " ".join(str(r.get(k) or "") for k in ("book_code", "title", "author", "series_name", "subject", "language")).lower()
        words = set(re.findall(r"\w+", hay))
        hits = sum(1 for t in tokens if (t in hay or difflib.get_close_matches(t, words, n=1, cutoff=0.68)))
        if hits > 0:
            scored.append((hits, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored], True

@st.cache_data(ttl=300, show_spinner=False)
def load_file(rel: str):
    if rel and not str(rel).startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f:
            return f.read()
    return None

def cover_html_tag(item: dict, css_class: str = "sm-store-cov") -> str:
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        return f'<img src="{html.escape(cov, quote=True)}" class="{css_class}" alt="cover"/>'
    ob = load_file(cov)
    if ob:
        return f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" class="{css_class}" alt="cover"/>'
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t = html.escape(str(rget(item, "title", ""))[:46])
    auth = html.escape(str(rget(item, "author", ""))[:22])
    code = html.escape(str(rget(item, "book_code", "")))
    return (
        f'<div class="{css_class}" style="background:linear-gradient(155deg,{bg1},{bg2});border:1.5px solid {accent};padding:8px;display:flex;flex-direction:column;justify-content:space-between;">'
        f'<div style="font-size:0.62rem;font-weight:800;color:{accent};">📘 {code}</div>'
        f'<div style="font-size:0.8rem;font-weight:800;color:#111827;line-height:1.25;">{t}</div>'
        f'<div style="font-size:0.65rem;font-weight:700;color:#4B5563;">✍️ {auth}</div></div>'
    )

def render_store_card_html(item: dict, unlocked_badge: str = "") -> str:
    rat = float(rget(item, "avg_rating", 0) or 0)
    rcnt = safe_int(rget(item, "rating_count", 0), 0)
    stars = f"{rat:.1f} ★ ({rcnt})" if rat > 0 else "4.5 ★ (New)"
    badge = unlocked_badge or '<span class="sm-unlim-badge">Script Mandi Unlimited</span>'
    return (
        f'<div class="sm-store-card">'
        f'{cover_html_tag(item, "sm-store-cov")}'
        f'<div class="sm-store-tit">{html.escape(str(rget(item, "title", "")))}</div>'
        f'<div class="sm-store-auth">{html.escape(str(rget(item, "author", "")))}</div>'
        f'<div class="sm-store-rat">{stars}</div>'
        f'<div>{badge}</div>'
        f'<div class="sm-pdf-tag">PDF eBook • {safe_int(rget(item, "page_count", 1), 1)}p • {html.escape(str(rget(item, "book_code", "")))}</div>'
        f'<div class="sm-store-price">₹{safe_int(rget(item, "price", 0), 0):,}</div>'
        f'</div>'
    )

def render_paginated_reader(item: dict, user, key_prefix: str = "rdr"):
    """Ultra-fast client-side touch-swipeable paginated reader (0 ms page turn, zero screen flicker!)."""
    sid, seller_id = int(item["id"]), int(item["seller_id"])
    pages = split_content_pages(str(item.get("full_content") or ""), CHARS_PER_PAGE)
    total_pages = max(1, len(pages))
    uid = int(user["id"]) if user else 0
    pg_key = f"{key_prefix}_pg_{sid}"
    if pg_key not in st.session_state:
        st.session_state[pg_key] = min(total_pages, get_reading_progress(uid, sid)) if uid else 1
    start_p = max(1, min(total_pages, int(st.session_state[pg_key])))

    if uid:
        tkey = f"{key_prefix}_tkey_{sid}"
        if st.session_state.get(tkey) != (sid, start_p):
            st.session_state[tkey] = (sid, start_p)
            st.session_state[f"{key_prefix}_ttok_{sid}"] = make_page_read_token(uid, sid, start_p)

    u_lbl = f"{user['name']} ({user['email']})" if user else "Reader"
    wm = html.escape(f"SCRIPT MANDI • {u_lbl} • IN-APP PROTECTED")
    pages_json = json.dumps([html.escape(p).replace("\n", "<br>") for p in pages], ensure_ascii=False).replace("</", "<\\/")

    components.html(
        f"""<div id="sm_blk" style="display:none;position:fixed;inset:0;background:#131921;color:#FF9900;z-index:99999;font-family:sans-serif;font-weight:900;font-size:18px;align-items:center;justify-content:center;text-align:center;padding:20px;">🚫 स्क्रीनशॉट / रिकॉर्डिंग / टैब स्विच वर्जित है!</div>
        <div style="font-family:sans-serif;display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;padding:0 2px;">
          <span id="sm_pg_lbl" style="font-weight:800;font-size:14px;color:#111827;">📖 पेज {start_p} / {total_pages}</span>
          <span style="font-size:12px;color:#B45309;font-weight:700;">👈 बाएँ/दाएँ स्वाइप करें • ⏱️ <span id="sm_tmr">0</span>s</span>
        </div>
        <div id="sm_rdr" style="position:relative;overflow-y:auto;height:375px;background:#FFFFFF;border:1.5px solid #D97706;border-radius:14px;padding:18px;font-family:Georgia,serif;font-size:16.5px;line-height:1.85;color:#111827;user-select:none;-webkit-user-select:none;box-shadow:0 2px 10px rgba(0,0,0,0.04);" oncontextmenu="return false;" oncopy="return false;">
          <div style="position:sticky;top:0;pointer-events:none;opacity:0.08;font-size:11px;font-weight:800;color:#B45309;transform:rotate(-12deg);text-align:center;margin-bottom:6px;">{wm}</div>
          <div id="sm_pg_body"></div>
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;align-items:center;">
          <button id="sm_prev" style="flex:1;padding:10px;border-radius:20px;border:1px solid #D1D5DB;background:#F3F4F6;color:#111827;font-weight:700;font-size:14px;cursor:pointer;">⬅️ पिछला</button>
          <input id="sm_jmp" type="number" min="1" max="{total_pages}" value="{start_p}" style="width:68px;text-align:center;padding:8px;border-radius:12px;border:1px solid #D1D5DB;font-weight:700;font-size:14px;" />
          <button id="sm_next" style="flex:1;padding:10px;border-radius:20px;border:1px solid #D97706;background:#FF9900;color:#111827;font-weight:800;font-size:14px;cursor:pointer;">अगला ➡️</button>
        </div>
        <script>
        (function(){{
          var pages = {pages_json};
          var idx = {start_p - 1};
          var body = document.getElementById('sm_pg_body');
          var lbl = document.getElementById('sm_pg_lbl');
          var jmp = document.getElementById('sm_jmp');
          var rdr = document.getElementById('sm_rdr');
          var tmrEl = document.getElementById('sm_tmr');
          var sec = 0;
          setInterval(function(){{ sec++; if(tmrEl) tmrEl.textContent = sec; }}, 1000);
          function show(i){{
            idx = Math.max(0, Math.min(pages.length - 1, i));
            body.innerHTML = pages[idx] || '';
            lbl.textContent = '📖 पेज ' + (idx + 1) + ' / ' + pages.length;
            jmp.value = idx + 1;
            rdr.scrollTop = 0;
          }}
          show(idx);
          document.getElementById('sm_prev').onclick = function(){{ show(idx - 1); }};
          document.getElementById('sm_next').onclick = function(){{ show(idx + 1); }};
          jmp.onchange = function(){{ var v = parseInt(jmp.value || '1', 10); show(v - 1); }};
          var sx = 0, sy = 0;
          rdr.addEventListener('touchstart', function(e){{ sx = e.changedTouches[0].screenX; sy = e.changedTouches[0].screenY; }}, {{passive:true}});
          rdr.addEventListener('touchend', function(e){{
            var dx = e.changedTouches[0].screenX - sx;
            var dy = Math.abs(e.changedTouches[0].screenY - sy);
            if(Math.abs(dx) > 48 && dy < 70){{ if(dx < 0) show(idx + 1); else show(idx - 1); }}
          }}, {{passive:true}});
          try{{if(navigator.mediaDevices&&navigator.mediaDevices.getDisplayMedia){{navigator.mediaDevices.getDisplayMedia=function(){{blackout();return Promise.reject(new Error('Blocked'));}};}}}}catch(e){{}}
          function blackout(){{var b=document.getElementById('sm_blk');if(b)b.style.display='flex';if(rdr)rdr.style.filter='blur(18px)';setTimeout(function(){{if(b)b.style.display='none';if(rdr)rdr.style.filter='none';}},2200);}}
          document.addEventListener('visibilitychange',function(){{if(document.hidden)blackout();}});
          window.addEventListener('blur',blackout);
          document.addEventListener('keydown',function(e){{if(e.key==='PrintScreen'||e.key==='F12'||((e.ctrlKey||e.metaKey)&&['c','p','s','u','i'].includes(e.key.toLowerCase()))){{e.preventDefault();blackout();}}}});
        }})();
        </script>""",
        height=490, scrolling=False,
    )

    if uid:
        user_bms = get_user_bookmarks(uid, sid)
        c1, c2, c3 = st.columns([1.2, 1.1, 1.3])
        save_p = c1.number_input("सेव/बुकमार्क पेज", 1, total_pages, start_p, 1, label_visibility="collapsed", key=f"{key_prefix}_svp_{sid}")
        if c2.button("🔖 Bookmark / Progress सेव", key=f"{key_prefix}_bm_{sid}", use_container_width=True):
            save_reading_progress(uid, sid, int(save_p), total_pages)
            added = toggle_bookmark(uid, sid, int(save_p), f"Page {int(save_p)}")
            st.session_state[pg_key] = int(save_p)
            st.toast("🔖 प्रोग्रेस व बुकमार्क सेव!" if added else "💾 प्रोग्रेस सेव व बुकमार्क अपडेट!")
        sub_ok, _, _ = has_active_sub(user)
        if sub_ok and uid != seller_id:
            if c3.button(f"✅ पेज {int(save_p)} वेरिफाई (≥{MIN_SUB_READ_SEC}s)", key=f"{key_prefix}_vfy_{sid}", type="secondary", use_container_width=True):
                ok_v, msg_v = record_verified_page_read(user, sid, seller_id, int(save_p), total_pages, st.session_state.get(f"{key_prefix}_ttok_{sid}", ""))
                st.success(msg_v) if ok_v else st.warning(msg_v)
        if user_bms:
            st.caption("🔖 **बुकमार्क्स:** " + " • ".join(f"पेज {b['page_no']}" for b in user_bms))