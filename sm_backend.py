import base64, hashlib, hmac, html, io, json, os, re, secrets, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
import streamlit as st

from sm_core import *
from sm_core import _add_cols

POLICY_TEXTS = {
    "contact": (
        "**संचालक का नाम:** Lokesh Kumar (Script Mandi)\n\n"
        "**ईमेल:** lokeshlodha466@gmail.com\n\n"
        "**पता:** राजस्थान, भारत"
    ),
    "terms": (
        "1. Script Mandi पर उपलब्ध सभी स्क्रिप्ट्स और ई-बुक्स डिजिटल उत्पाद हैं।\n"
        "2. खरीदी गई स्क्रिप्ट या ई-बुक केवल व्यक्तिगत पढ़ने/प्रोडक्शन उपयोग के लिए है।\n"
        "3. किसी भी कंटेंट को लेखक या Script Mandi की लिखित अनुमति के बिना कॉपी करना, "
        "दोबारा बेचना (Resell) या किसी अन्य प्लेटफॉर्म पर अपलोड करना सख्त वर्जित और गैर-कानूनी है।"
    ),
    "privacy": (
        "1. यूज़र का नाम, ईमेल, मोबाइल नंबर, पता और UPI ID केवल अकाउंट पहचान, ऑर्डर डिलीवरी और "
        "सुरक्षित मासिक पेआउट सत्यापन के लिए ही उपयोग किए जाते हैं।\n"
        "2. हम आपका व्यक्तिगत डेटा किसी थर्ड-पार्टी को नहीं बेचते।\n"
        "3. सभी ऑनलाइन भुगतान **Razorpay** के सुरक्षित व एन्क्रिप्टेड पेमेंट गेटवे द्वारा प्रोसेस किए जाते हैं।"
    ),
    "refund": (
        "1. डिजिटल कंटेंट (Script / eBook) एक बार अनलॉक या डिलीवर होने के बाद कोई रिफंड या रद्दीकरण (Cancellation) नहीं होगा।\n"
        "2. यदि किसी तकनीकी कारण से आपके खाते से पेमेंट कट जाता है और कंटेंट अनलॉक नहीं होता, "
        "तो सत्यापन के बाद **5–7 कार्यदिवसों (Working Days)** में राशि मूल पेमेंट माध्यम पर वापस कर दी जाएगी।"
    ),
}

def render_all_policies_block():
    st.markdown("**📞 Contact Us**\n\n" + POLICY_TEXTS["contact"])
    st.markdown("---\n**📜 Terms & Conditions**\n\n" + POLICY_TEXTS["terms"])
    st.markdown("---\n**🔒 Privacy Policy**\n\n" + POLICY_TEXTS["privacy"])
    st.markdown("---\n**💸 Refund & Cancellation Policy**\n\n" + POLICY_TEXTS["refund"])

def render_policies_footer():
    st.write("---")
    st.markdown("#### 🛡️ संपर्क व नीतियाँ (Policies & Contact Us)")
    with st.expander("📞 Contact Us"):
        st.markdown(POLICY_TEXTS["contact"])
    with st.expander("📜 Terms & Conditions"):
        st.markdown(POLICY_TEXTS["terms"])
    with st.expander("🔒 Privacy Policy"):
        st.markdown(POLICY_TEXTS["privacy"])
    with st.expander("💸 Refund & Cancellation Policy"):
        st.markdown(POLICY_TEXTS["refund"])

def render_login_with_consent(key_pfx: str, btn_label: str = "🔵 Continue with Google (Login / Register)"):
    cb1 = st.checkbox("मैं सभी नियम और शर्तें (Terms & Conditions) स्वीकार करता हूँ।", key=f"{key_pfx}_tnc_cb")
    cb2 = st.checkbox("मैं गोपनीयता नीति (Privacy Policy) और नो-रिफंड नीति से सहमत हूँ।", key=f"{key_pfx}_priv_cb")
    with st.expander("नियम, शर्तें और गोपनीयता नीति पढ़ें"):
        render_all_policies_block()
    if st.button(btn_label, key=f"{key_pfx}_glog_btn", type="primary", use_container_width=True):
        if not (cb1 and cb2):
            st.markdown(
                '<div style="background:#FEF2F2;border:1.5px solid #DC2626;color:#B91C1C;font-weight:700;'
                'border-radius:10px;padding:0.55rem 0.85rem;margin:0.35rem 0;">'
                '⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।</div>',
                unsafe_allow_html=True,
            )
        else:
            trigger_google_login()

def is_valid_utr(utr: str) -> tuple[bool, str]:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not re.match(r"^\d{12}$", u):
        return False, "⚠️ कृपया सही 12 अंकों का UTR नंबर दर्ज करें।"
    if len(set(u)) == 1:
        return False, "🚫 फर्जी UTR अमान्य: एक जैसे अंकों वाला UTR स्वीकार नहीं किया जाएगा।"
    if (
        u in "01234567890123456789012"
        or u in "98765432109876543210987"
        or u in ("112233445566", "665544332211", "000000000001")
        or u == u[:2] * 6
        or u == u[:3] * 4
        or u == u[:4] * 3
    ):
        return False, "🚫 फर्जी UTR अमान्य: क्रमबद्ध (जैसे 123456789012) या नकली UTR ब्लॉक है।"
    return True, u

def is_utr_used_anywhere(c: DualConn, utr: str) -> bool:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not u:
        return True
    if c.execute("SELECT id FROM orders WHERE utr_number=? LIMIT 1", (u,)).fetchone():
        return True
    if c.execute("SELECT id FROM subscription_orders WHERE utr_number=? LIMIT 1", (u,)).fetchone():
        return True
    if c.execute("SELECT id FROM wallet_requests WHERE upi_or_utr=? LIMIT 1", (u,)).fetchone():
        return True
    if c.execute("SELECT id FROM order_proof_archive WHERE utr_number=? LIMIT 1", (u,)).fetchone():
        return True
    return False

@st.cache_data(ttl=180, show_spinner=False)
def get_all_settings() -> dict:
    with db_session() as c:
        out = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings").fetchall()}
        for r in c.execute("SELECT key, value FROM settings").fetchall():
            out[r["key"]] = r["value"]
        return out

get_set = lambda k, d="": get_all_settings().get(k, d)

def set_set(k: str, v: str, in_kdp_settings: bool = False):
    tbl = "settings" if in_kdp_settings else "app_settings"
    with db_session() as c:
        c.execute(f"INSERT INTO {tbl} (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    get_all_settings.clear()

@st.cache_data(ttl=120, show_spinner=False)
def get_approved_scripts_cached() -> list[dict]:
    with db_session() as c:
        return [dict(r) for r in c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,category,price,preview,seller_whatsapp,status,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads,edit_month,monthly_edits,created_at FROM scripts WHERE status='approved' ORDER BY id DESC").fetchall()]

@st.cache_data(ttl=120, show_spinner=False)
def get_script_by_id_cached(sid: int):
    with db_session() as c:
        r = c.execute("SELECT * FROM scripts WHERE id=? AND status='approved'", (int(sid),)).fetchone()
        return dict(r) if r else None

@st.cache_data(ttl=120, show_spinner=False)
def get_author_info_cached(aid: int) -> tuple[dict, list[dict]]:
    with db_session() as c:
        au = c.execute("SELECT id,name,dp_b64,pen_name,bio,genres,languages,experience,social_links FROM sm_users WHERE id=?", (int(aid),)).fetchone()
        items = [dict(r) for r in c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,price,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC", (int(aid),)).fetchall()]
        return (dict(au) if au else {"id": aid, "name": (items[0]["author"] if items else "अज्ञात लेखक")}), items

@st.cache_data(ttl=300, show_spinner=False)
def load_file(rel: str):
    if rel and not str(rel).startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f:
            return f.read()
    return None

@st.cache_data(ttl=60, show_spinner=False)
def get_user_notifications_cached(uid: int) -> tuple[list[dict], int]:
    alerts = []
    with db_session() as c:
        for o in c.execute("SELECT id,script_title,amount,payment_status,refund_status,unlock_code,created_at,approved_at FROM orders WHERE buyer_id=? ORDER BY id DESC LIMIT 5", (int(uid),)).fetchall():
            st_o = str(o["payment_status"] or "").lower()
            if st_o == "approved": alerts.append({"icon": "✅", "title": f"ऑर्डर #{o['id']} अप्रूव्ड: {o['script_title'][:28]}", "msg": f"अनलॉक कोड: {o['unlock_code']} (₹{o['amount']})", "time": o["approved_at"] or o["created_at"]})
            elif st_o == "rejected": alerts.append({"icon": "🔄", "title": f"ऑर्डर #{o['id']} रिजेक्ट ({'रिफंड पूरा' if o['refund_status']=='refunded' else 'रिफंड प्रोसेस में'})", "msg": f"₹{o['amount']} रिफंड अपडेट।", "time": o["created_at"]})
            else: alerts.append({"icon": "⏳", "title": f"ऑर्डर #{o['id']} Pending", "msg": f"{o['script_title'][:28]}", "time": o["created_at"]})
        for s in c.execute("SELECT id,title,status,reject_reason,created_at FROM scripts WHERE seller_id=? ORDER BY id DESC LIMIT 5", (int(uid),)).fetchall():
            if s["status"] == "approved": alerts.append({"icon": "📢", "title": f"पोस्ट लाइव हुई: {s['title'][:28]}", "msg": "आपकी रचना अब बाज़ार में उपलब्ध है।", "time": s["created_at"]})
            elif s["status"] == "rejected": alerts.append({"icon": "⚠️", "title": f"पोस्ट अस्वीकृत: {s['title'][:25]}", "msg": f"कारण: {s['reject_reason'] or '-'}", "time": s["created_at"]})
        for w in c.execute("SELECT id,amount,upi_id,status,created_at,processed_at FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 4", (int(uid),)).fetchall():
            alerts.append({"icon": "💸", "title": f"मासिक पेआउट ₹{w['amount']} ({w['status']})", "msg": f"UPI: {w['upi_id']}", "time": w["processed_at"] or w["created_at"]})
        for l in c.execute("SELECT amount,note,created_at FROM wallet_ledger WHERE user_id=? AND note LIKE 'Referral Bonus%' ORDER BY id DESC LIMIT 3", (int(uid),)).fetchall():
            alerts.append({"icon": "🎁", "title": f"रेफ़रल बोनस +₹{l['amount']} मिला!", "msg": l["note"], "time": l["created_at"]})
    return alerts[:12], len(alerts)

def get_user_notifications(user) -> tuple[list[dict], int]:
    return get_user_notifications_cached(int(user["id"])) if user else ([], 0)

def clear_script_caches():
    get_approved_scripts_cached.clear(); get_script_by_id_cached.clear(); get_author_info_cached.clear(); get_user_notifications_cached.clear()

def invalidate_user_cache():
    st.session_state.pop("_cached_user_row", None); st.session_state.pop("_cached_user_ts", None); get_user_notifications_cached.clear()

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
    if not selected_cat or selected_cat == "सभी आइटम": return True
    it = str(row.get("item_type") or "").strip()
    if selected_cat == "सभी ई-बुक्स": return it == "eBook"
    if selected_cat == "सभी स्क्रिप्ट्स": return it == "Script"
    sc, sj, sel = str(row.get("sub_category") or "").lower(), str(row.get("subject") or "").lower(), selected_cat.strip().lower()
    if sel == sc or sel == sj: return True
    if selected_cat == "वीडियो स्क्रिप्ट" and ("वीडियो स्क्रिप्ट" in sc or "video script" in sc): return True
    if selected_cat == "ऑडियो स्क्रिप्ट" and ("ऑडियो स्क्रिप्ट" in sc or "audio script" in sc): return True
    if selected_cat == "माइक्रो-ड्रामा" and ("माइक्रो" in sc or "micro" in sc or "माइक्रो" in sj): return True
    if selected_cat == "यूट्यूब वीडियो" and ("यूट्यूब" in sc or "youtube" in sc or "यूट्यूब" in sj): return True
    if selected_cat == "रील्स व शॉर्ट्स" and ("रील्स" in sc or "reels" in sc or "रील्स" in sj): return True
    return False

def is_profile_complete_for_payout(u) -> tuple[bool, list[str]]:
    if not u: return False, ["लॉगिन आवश्यक"]
    missing = []
    if not str(rget(u, "full_name", "")).strip(): missing.append("असली पूरा नाम")
    if len(clean_phone(rget(u, "whatsapp", ""))) != 10: missing.append("10-अंकों का मोबाइल")
    for fld, lbl in (("address_village", "गाँव/मोहल्ला"), ("address_city", "शहर/तहसील"), ("address_district", "ज़िला"), ("address_state", "राज्य")):
        if not str(rget(u, fld, "")).strip(): missing.append(lbl)
    if not re.match(r"^\d{6}$", str(rget(u, "pincode", "")).strip()): missing.append("6-अंकों का पिन कोड")
    if "@" not in str(rget(u, "upi_id", "")).strip(): missing.append("सही UPI ID")
    return (len(missing) == 0), missing

def generate_monthly_payouts(force_run: bool = False) -> tuple[int, int]:
    if not force_run and now_ist().day != 1: return 0, 0
    pm, cnt, tot = cur_month_str(), 0, 0
    with db_session() as c:
        for u in c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ?", (MIN_WITHDRAW_AMT,)).fetchall():
            if not is_profile_complete_for_payout(u)[0]: continue
            uid = int(u["id"])
            if c.execute("SELECT id FROM sm_withdrawals WHERE user_id=? AND payout_month=?", (uid, pm)).fetchone(): continue
            amt = int(u["wallet_balance"] or 0)
            if amt >= MIN_WITHDRAW_AMT and c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (amt, uid, amt)).rowcount == 1:
                c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,payout_month,created_at) VALUES (?,?,?,?,?,?,'Pending (1st Monthly Auto-Payout)',?,?,?)", (uid, rget(u, "full_name", "") or u["name"], u["email"], u["whatsapp"], u["upi_id"], amt, today_iso(), pm, now_str()))
                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (uid, -amt, f"Monthly Auto-Payout ({pm})", now_str()))
                cnt += 1; tot += amt
    if cnt > 0: invalidate_user_cache()
    return cnt, tot

def get_monthly_payout_preview() -> tuple[list[dict], list[dict]]:
    ready, incomplete = [], []
    with db_session() as c:
        for r in c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ? ORDER BY wallet_balance DESC", (MIN_WITHDRAW_AMT,)).fetchall():
            d = dict(r); ok_p, miss = is_profile_complete_for_payout(d)
            if ok_p: ready.append(d)
            else: d["_missing"] = miss; incomplete.append(d)
    return ready, incomplete

def get_ref_settings() -> dict:
    return {"enabled": get_set("ref_enabled", "1") == "1", "discount_pct": max(0, min(80, int(float(get_set("ref_discount_pct", "20") or 20)))), "max_deals": max(0, min(20, int(float(get_set("ref_max_deals", "2") or 2)))), "min_order": max(1, int(float(get_set("ref_min_order", "50") or 50))), "comm_pct": max(0, min(50, int(float(get_set("ref_comm_pct", "10") or 10))))}

def generate_unique_ref_code(c: DualConn, uid: int) -> str:
    row = c.execute("SELECT referral_code FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    if row and str(row["referral_code"] or "").strip(): return str(row["referral_code"]).strip().upper()
    cand = f"SM{int(uid)}{secrets.token_hex(2).upper()}"
    c.execute("UPDATE sm_users SET referral_code=? WHERE id=?", (cand, int(uid)))
    return cand

def _same_identity(u1, u2) -> bool:
    if int(u1["id"]) == int(u2["id"]): return True
    e1, e2 = str(rget(u1, "email", "")).strip().lower(), str(rget(u2, "email", "")).strip().lower()
    w1, w2 = clean_phone(rget(u1, "whatsapp", "")), clean_phone(rget(u2, "whatsapp", ""))
    up1, up2 = str(rget(u1, "upi_id", "")).strip().lower(), str(rget(u2, "upi_id", "")).strip().lower()
    return bool((e1 and e2 and e1 == e2) or (w1 and w2 and w1 == w2) or (up1 and up2 and up1 == up2))

def apply_referral_code_to_user(uid: int, code: str) -> tuple[bool, str]:
    clean_c = re.sub(r"[^A-Z0-9]", "", str(code or "").strip().upper())
    if not clean_c: return False, "सही रेफ़रल कोड डालें।"
    with db_session() as c:
        me = c.execute("SELECT * FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not me or rget(me, "referred_by", None): return False, "रेफ़रल कोड पहले से लिंक है।"
        if c.execute("SELECT id FROM orders WHERE buyer_id=? AND payment_status IN ('approved','pending') LIMIT 1", (int(uid),)).fetchone(): return False, "रेफ़रल केवल पहली डील से पहले लागू होता है।"
        ref_u = c.execute("SELECT * FROM sm_users WHERE UPPER(referral_code)=?", (clean_c,)).fetchone()
        if not ref_u: return False, "❌ यह रेफ़रल कोड अमान्य है।"
        if _same_identity(me, ref_u): return False, "🚫 एंटी-फ़्रॉड: समान मोबाइल/ईमेल/UPI से सेल्फ़-रेफ़रल वर्जित है!"
        c.execute("UPDATE sm_users SET referred_by=? WHERE id=?", (int(ref_u["id"]), int(uid)))
    invalidate_user_cache()
    return True, f"🎉 रेफ़रल कोड {clean_c} लागू!"

def calculate_discounted_price(user, orig_price: int, promo_code: str = "") -> dict:
    rs, orig = get_ref_settings(), max(1, int(orig_price or 0))
    res = {"orig_price": orig, "final_price": orig, "discount_amt": 0, "discount_pct": 0, "referrer_id": None, "ref_comm_amt": 0, "eligible": False, "note": ""}
    if not user or not rs["enabled"]: return res
    ref_by, used = rget(user, "referred_by", None), int(rget(user, "referral_deals_used", 0) or 0)
    if not ref_by or used >= rs["max_deals"]: return res
    if str(promo_code or "").strip(): res["note"] = "दूसरा प्रोमो कोड साथ लागू नहीं होगा।"; return res
    if orig < rs["min_order"]: res["note"] = f"न्यूनतम ₹{rs['min_order']} के ऑर्डर पर ही लागू।"; return res
    with db_session() as c:
        ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_by),)).fetchone()
        if not ref_u or _same_identity(user, ref_u): return res
    final_p = max(1, orig - int(round(orig * rs["discount_pct"] / 100.0)))
    comm_amt = int(round(final_p * rs["comm_pct"] / 100.0)) if rs["comm_pct"] > 0 else 0
    res.update({"final_price": final_p, "discount_amt": orig - final_p, "discount_pct": rs["discount_pct"], "referrer_id": int(ref_by), "ref_comm_amt": comm_amt, "eligible": True, "note": f"🎁 रेफ़रल डील #{used + 1}/{rs['max_deals']}: {rs['discount_pct']}% छूट लागू!"})
    return res

def get_sub_price() -> int:
    try: return max(10, int(float(get_set("subscription_price", "199"))))
    except Exception: return 199

def get_per_page_rate() -> float:
    try: return max(0.01, float(get_set("per_page_rate", "0.30")))
    except Exception: return 0.30

def has_active_sub(u) -> tuple[bool, str]:
    exp_s = str(rget(u, "sub_expires_at", "")).strip()
    if exp_s:
        try:
            exp_dt = datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
            if exp_dt > now_ist(): return True, exp_dt.strftime("%d-%m-%Y %I:%M %p")
        except Exception: pass
    return False, ""

def activate_user_subscription(c: DualConn, uid: int, days: int = 30) -> str:
    row, base = c.execute("SELECT sub_expires_at FROM sm_users WHERE id=?", (int(uid),)).fetchone(), now_ist()
    if row and str(row["sub_expires_at"] or "").strip():
        try:
            old_dt = datetime.strptime(row["sub_expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
            if old_dt > base: base = old_dt
        except Exception: pass
    new_exp = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE sm_users SET sub_expires_at=? WHERE id=?", (new_exp, int(uid)))
    invalidate_user_cache()
    return new_exp

def split_content_pages(text: str, max_chars: int = CHARS_PER_PAGE) -> list[str]:
    clean = str(text or "").strip()
    if not clean: return [""]
    pages, cur = [], ""
    for p in clean.split("\n"):
        if len(cur) + len(p) + 1 <= max_chars: cur = f"{cur}\n{p}".strip() if cur else p
        else:
            if cur: pages.append(cur); cur = ""
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars); cut = cut if cut > max_chars // 2 else max_chars
                pages.append(p[:cut].strip()); p = p[cut:].strip()
            cur = p
    if cur: pages.append(cur)
    return pages or [clean]

def credit_page_read_earning(reader_id: int, script_id: int, seller_id: int, script_title: str, page_no: int, elapsed_sec: int, rate_rs: float) -> tuple[bool, str]:
    if elapsed_sec < PAGE_READ_SECONDS: return False, f"⏳ अभी {elapsed_sec} सेकंड हुए हैं। कृपया 3 मिनट पढ़ें।"
    if int(reader_id) == int(seller_id): return False, "ℹ️ लेखक के स्वयं के पढ़ने पर कमाई नहीं जुड़ती।"
    rate_paise, rdate = max(1, int(round(float(rate_rs) * 100))), today_iso()
    with db_session() as c:
        if c.execute("SELECT id FROM page_reads WHERE reader_id=? AND script_id=? AND page_no=? AND read_date=?", (int(reader_id), int(script_id), int(page_no), rdate)).fetchone():
            return False, "✅ आज इस पेज का व्यू पहले ही गिना जा चुका है।"
        c.execute("INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,rate_paise,read_date,created_at) VALUES (?,?,?,?,?,?,?,?)", (int(reader_id), int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rate_paise, rdate, now_str()))
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
        sel = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(seller_id),)).fetchone()
        if sel:
            tot_p = int(rget(sel, "wallet_paise", 0) or 0) + rate_paise
            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+?, wallet_paise=? WHERE id=?", (tot_p // 100, tot_p % 100, int(seller_id)))
            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(seller_id), tot_p // 100, f"KDP Read (+₹{rate_paise/100:.2f}): {script_title[:20]} P.{page_no}", now_str()))
    clear_script_caches(); invalidate_user_cache()
    return True, f"🎉 3 मिनट पूरे! लेखक को ₹{rate_paise/100:.2f} जुड़े।"

def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    return set(words) if len(words) < n else {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_and_quality(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, list[str], str]:
    all_txt, words = f"{title}\n{preview}\n{full_text}".lower(), re.findall(r"\w+", full_text.lower())
    uniq_words, warnings = set(words), []
    if len(words) < 12 or len(uniq_words) < 8: return True, ["❌ जानकारी बहुत कम है (≥12 सही शब्द लिखें)।"], "Spam"
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18: return True, ["❌ Spam Detected."], "Spam"
    for pat, msg in [(r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह"), (r"pocket\s*fm|kukufm|pratlipi|wattpad|scribd", "दूसरे प्लेटफॉर्म का नाम"), (r"https?://|www\.|t\.me/", "बाहरी लिंक")]:
        if re.search(pat, all_txt, flags=re.I): warnings.append(msg)
    max_sim, match_id = 0, None
    if existing_rows:
        s_new = _shingles(full_text, 4)
        for er in existing_rows:
            s_old = _shingles(er["full_content"], 4)
            if s_new and s_old:
                sim = int(round(100 * len(s_new & s_old) / max(1, min(len(s_new), len(s_old)))))
                if sim > max_sim: max_sim, match_id = sim, int(er["id"])
    if max_sim >= 70: return True, [f"🚫 कॉपीराइट ब्लॉक: पोस्ट #{match_id} से {max_sim}% समानता!"], f"Blocked ({max_sim}%)"
    if max_sim >= 35: warnings.append(f"पोस्ट #{match_id} से {max_sim}% समानता")
    return (False, warnings, "⚠️ " + " | ".join(warnings)) if warnings else (False, [], "✅ Safe / Original")

def _sign_secret() -> str:
    sec = get_set("cookie_secret", "")
    if not sec: sec = secrets.token_hex(32); set_set("cookie_secret", sec)
    return sec

def make_auth_token(sub: str, days: int = 7) -> str:
    msg = f"{sub}:{int(time.time()) + days * 86400}"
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
    cached, cts = st.session_state.get("_cached_user_row"), float(st.session_state.get("_cached_user_ts", 0.0) or 0.0)
    if cached and str(cached.get("email", "")).lower() == g_email and (time.time() - cts) < 30: return cached, ""
    g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
    with db_session() as c:
        row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
        if row:
            if not str(rget(row, "referral_code", "")).strip():
                generate_unique_ref_code(c, int(row["id"]))
                row = c.execute("SELECT * FROM sm_users WHERE id=?", (int(row["id"]),)).fetchone()
            out = dict(row)
        else:
            if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT: return None, "रजिस्ट्रेशन बंद हैं।"
            nid = db_insert(c, "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,'','',?,0,0,'',?)", (g_name, f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}", g_email, hash_pwd(secrets.token_hex(16)), now_str()))
            generate_unique_ref_code(c, nid)
            out = dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone())
    st.session_state["_cached_user_row"], st.session_state["_cached_user_ts"] = out, time.time()
    return out, ""

make_upi_uri = lambda upi, amt, note: f"upi://pay?pa={urllib.parse.quote(str(upi).strip())}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"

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
    st.markdown(f'<a id="upi_btn_{html.escape(key_id, quote=True)}" href="{html.escape(uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.95rem;padding:0.68rem 0.9rem;border-radius:20px;text-decoration:none;border:1px solid #D97706;margin:0.45rem 0 0.6rem 0;">📲 PhonePe / UPI ऐप से सीधे ₹{int(amt)} पेमेंट करें ➡️</a>', unsafe_allow_html=True)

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

def save_order_proof_row(c: DualConn, o, note: str = ""):
    if not o: return
    c.execute("INSERT INTO order_proof_archive (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(orig_order_id) DO UPDATE SET refund_phone=excluded.refund_phone,payment_status=excluded.payment_status,refund_status=excluded.refund_status,unlock_code=excluded.unlock_code,refunded_at=excluded.refunded_at,archived_at=excluded.archived_at,note=CASE WHEN excluded.note!='' THEN excluded.note ELSE order_proof_archive.note END",
              (int(o["id"]), int(rget(o, "script_id", 0) or 0), str(rget(o, "script_title", "") or ""), str(rget(o, "buyer_name", "") or ""), str(rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "utr_number", "") or ""), str(rget(o, "payment_method", "upi") or "upi"), int(rget(o, "amount", 0) or 0), str(rget(o, "payment_status", "pending") or "pending"), str(rget(o, "refund_status", "none") or "none"), str(rget(o, "unlock_code", "") or ""), str(rget(o, "created_at", "") or ""), str(rget(o, "refunded_at", "") or ""), now_str(), str(note or "")))

def sync_orders_to_proof_archive():
    try:
        with db_session() as c:
            for o in c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall(): save_order_proof_row(c, o)
    except Exception: pass

def cleanup_old_refunded_orders(force: bool = False):
    now_ts = time.time()
    if not force and (now_ts - float(st.session_state.get("_last_refund_cleanup_ts", 0.0) or 0.0)) < 300: return
    st.session_state["_last_refund_cleanup_ts"] = now_ts
    cutoff = now_ist() - timedelta(hours=24)
    try:
        with db_session() as c:
            for r in c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall():
                ts_str, dt = str(rget(r, "refunded_at", "") or "").strip(), None
                if ts_str:
                    try: dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST_TZ)
                    except Exception: dt = None
                if dt is not None and dt <= cutoff:
                    save_order_proof_row(c, r, note="Auto-archived after 24h")
                    c.execute("DELETE FROM orders WHERE id=? AND payment_status='rejected' AND refund_status='refunded'", (int(r["id"]),))
    except Exception: pass

def approve_order_db(oid: int, new_utr: str = "") -> str:
    code = f"SM-{secrets.token_hex(3).upper()}"
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or o["payment_status"] == "approved": return o["unlock_code"] if o else code
        if new_utr: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=?,utr_number=? WHERE id=?", (code, now_str(), new_utr, oid))
        else: c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,approved_at=? WHERE id=?", (code, now_str(), oid))
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (int(o["script_id"]),))
        c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(o["seller_earning"]), int(o["seller_id"])))
        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(o["seller_id"]), int(o["seller_earning"]), f"Sale: {o['script_title'][:28]} (#{oid})", now_str()))
        ref_id, ref_comm, buyer_id = rget(o, "referrer_id", None), int(rget(o, "referral_commission", 0) or 0), rget(o, "buyer_id", None)
        if buyer_id and int(rget(o, "discount_amount", 0) or 0) > 0: c.execute("UPDATE sm_users SET referral_deals_used=COALESCE(referral_deals_used,0)+1 WHERE id=?", (int(buyer_id),))
        if ref_id and ref_comm > 0 and int(rget(o, "referral_rewarded", 0) or 0) == 0:
            ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_id),)).fetchone()
            buy_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(buyer_id),)).fetchone() if buyer_id else None
            if ref_u and (not buy_u or not _same_identity(ref_u, buy_u)):
                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (ref_comm, int(ref_id)))
                c.execute("UPDATE orders SET referral_rewarded=1 WHERE id=?", (int(oid),))
                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(ref_id), ref_comm, f"Referral Bonus (#{oid})", now_str()))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note="Approved")
    clear_script_caches(); invalidate_user_cache()
    return code

def delete_local_cover(rel: str):
    if rel and not rel.startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        try: os.remove(os.path.join(UPLOAD_DIR, rel))
        except Exception: pass

def delete_user_script(sid: int, uid: int, u_wh: str, cov_path: str = "", is_admin_override: bool = False):
    with db_session() as c:
        if is_admin_override: c.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
        else: c.execute("DELETE FROM scripts WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(sid), int(uid), str(u_wh)))
    delete_local_cover(str(cov_path or "")); clear_script_caches()

def is_item_owner(item, u) -> bool:
    return bool(u and (int(rget(item, "seller_id", 0)) == int(u["id"]) or (str(rget(item, "seller_whatsapp", "")) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_"))))

def render_cover(item):
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" alt="Cover" style="width:190px;height:250px;object-fit:cover;border-radius:12px;border:1.5px solid #D97706;"></div>', unsafe_allow_html=True); return
    ob = load_file(cov)
    if ob: st.image(ob, width=200); return
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t, sub, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "subject", ""))), html.escape(str(rget(item, "author", "")))
    st.markdown(f'<div style="width:205px;min-height:265px;background:linear-gradient(155deg,{bg1},{bg2});border:1.5px solid {accent};border-left:8px solid {accent};border-radius:12px;padding:1rem;margin:0.45rem 0 0.8rem 0;display:flex;flex-direction:column;justify-content:space-between;"><div><div style="font-size:0.72rem;font-weight:800;color:#B45309;">{"📘 eBook" if rget(item, "item_type", "") == "eBook" else "🎬 Script"}</div><div style="font-size:0.76rem;color:#1F1F1F;background:#FFFFFF;display:inline-block;padding:0.15rem 0.45rem;border-radius:6px;margin-top:0.25rem;">{sub}</div></div><div style="font-size:1.12rem;font-weight:800;color:#1F1F1F;line-height:1.3;margin:0.8rem 0;">{t}</div><div style="border-top:1px solid rgba(0,0,0,0.12);padding-top:0.45rem;font-size:0.8rem;font-weight:700;color:#B45309;">✍️ {auth}</div></div>', unsafe_allow_html=True)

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
        thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" alt="Thumb" style="width:108px;height:72px;object-fit:cover;border-radius:10px;border:1px solid #DADCE0;display:block;">' if ob else f'<div style="width:108px;height:72px;border-radius:10px;background:linear-gradient(135deg,{bg1},{bg2});border:1px solid {accent};padding:6px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;"><div style="font-size:0.62rem;color:#B45309;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(rget(item, "subject", "")))}</div><div style="font-size:0.72rem;color:#1F1F1F;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
    st.markdown(f'<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div><div class="sm-yt-meta"><div class="sm-yt-title">{t}</div><div class="sm-yt-sub">{cat_txt} • ✍️ {auth}</div><div class="sm-yt-price">₹{int(rget(item, "price", 0) or 0)} <span class="sm-yt-unlock">• 🔓 {int(rget(item, "unlocks_count", 0) or 0)}</span> {sub_badge}</div></div></div>', unsafe_allow_html=True)

def render_user_refund_notice(o):
    amt, ref_ph = int(rget(o, "amount", 0) or 0), str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
    st.success(f"आपका ₹{amt} का रिफंड आपके नंबर {ref_ph} पर भेज दिया गया है।") if str(rget(o, "refund_status", "none") or "none").lower() == "refunded" else st.warning(f"पेमेंट रिजेक्ट: ₹{amt} का रिफंड {ref_ph} पर प्रोसेस में है।")

def _popup_inner_body(nid: int):
    st.markdown(f'<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;"><div style="font-size:2.6rem;">✅</div><div style="font-size:1.1rem;font-weight:800;color:#B45309;margin:0.35rem 0;">सबमिट सफल! (#{nid})</div><div style="font-size:0.9rem;color:#1F1F1F;">आपकी रचना <b>Pending</b> में भेज दी गई है। एडमिन अप्रूव करने के बाद लाइव होगी।</div></div>', unsafe_allow_html=True)
    if st.button("ठीक है (OK)", key=f"popup_ok_{nid}", type="primary", use_container_width=True):
        st.session_state._create_popup_id = None; st.rerun()

if hasattr(st, "dialog"):
    @st.dialog(" ")
    def show_upload_popup(nid: int): _popup_inner_body(nid)
else:
    def show_upload_popup(nid: int):
        with st.container(border=True): _popup_inner_body(nid)