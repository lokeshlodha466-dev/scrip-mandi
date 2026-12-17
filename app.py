import csv, hashlib, html, io, os, re, secrets, time, urllib.parse
from datetime import datetime, timedelta, timezone
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="SCRIPT MANDI - स्क्रिप्ट और ई-बुक बाज़ार", page_icon="🎬", layout="centered", initial_sidebar_state="collapsed")

from sm_backend import (
    APP_CSS, CHARS_PER_PAGE, COMM_RATE, CookieController, HAS_COOKIE, HAS_DOCX, HAS_PIL,
    MAX_CONTENT_CHARS, MAX_COVER_BYTES, MAX_DAILY_POSTS, MAX_DOCX_BYTES, MIN_WITHDRAW_AMT,
    PAGE_READ_SECONDS, REJECT_REASONS, SCRIPT_SUBCATS, SUBJECTS,
    activate_user_subscription, approve_order_db, check_copyright_and_quality, clean_phone,
    clear_script_caches, compress_cover_b64, credit_page_read_earning, db_insert, db_session,
    delete_local_cover, delete_user_script, extract_docx_text, fmt_wallet,
    get_approved_scripts_cached, get_author_info_cached, get_or_create_google_user,
    get_per_page_rate, get_script_by_id_cached, get_set, get_sub_price, has_active_sub,
    hash_pwd, init_db, is_item_owner, load_file, make_auth_token, make_qr_cached, now_str,
    render_cover, render_direct_upi_button, render_three_dot_menu, render_yt_list_card,
    rget, rzp_check, rzp_link, set_set, show_upload_popup, split_content_pages,
    today_str, trigger_google_login, verify_auth_token, verify_pwd,
)

init_db()
APP_IST_TZ = timezone(timedelta(hours=5, minutes=30))

@st.cache_resource(show_spinner=False)
def ensure_refund_and_proof_tables():
    for col_sql in (
        "ALTER TABLE orders ADD COLUMN refund_phone TEXT DEFAULT ''",
        "ALTER TABLE orders ADD COLUMN refund_status TEXT DEFAULT 'none'",
        "ALTER TABLE orders ADD COLUMN refunded_at TEXT DEFAULT ''",
    ):
        try:
            with db_session() as c: c.execute(col_sql)
        except Exception: pass
    try:
        with db_session() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS order_proof_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                orig_order_id INTEGER NOT NULL UNIQUE,
                script_id INTEGER NOT NULL,
                script_title TEXT NOT NULL,
                buyer_name TEXT NOT NULL,
                buyer_whatsapp TEXT NOT NULL,
                refund_phone TEXT DEFAULT '',
                utr_number TEXT NOT NULL,
                payment_method TEXT DEFAULT 'upi',
                amount INTEGER NOT NULL,
                payment_status TEXT NOT NULL,
                refund_status TEXT DEFAULT 'none',
                unlock_code TEXT DEFAULT '',
                order_created_at TEXT DEFAULT '',
                refunded_at TEXT DEFAULT '',
                archived_at TEXT NOT NULL,
                note TEXT DEFAULT ''
            )""")
    except Exception: pass
    return True

ensure_refund_and_proof_tables()

def save_order_proof_row(c, o, note: str = ""):
    if not o: return
    c.execute(
        """INSERT INTO order_proof_archive
        (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(orig_order_id) DO UPDATE SET
            refund_phone=excluded.refund_phone,
            payment_status=excluded.payment_status,
            refund_status=excluded.refund_status,
            unlock_code=excluded.unlock_code,
            refunded_at=excluded.refunded_at,
            archived_at=excluded.archived_at,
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
    except Exception: pass

def cleanup_old_refunded_orders(force: bool = False):
    now_ts = time.time()
    last_chk = float(st.session_state.get("_last_refund_cleanup_ts", 0.0) or 0.0)
    if not force and (now_ts - last_chk) < 300: return
    st.session_state["_last_refund_cleanup_ts"] = now_ts
    cutoff = datetime.now(APP_IST_TZ) - timedelta(hours=24)
    try:
        with db_session() as c:
            rows = c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall()
            for r in rows:
                ts_str, dt = str(rget(r, "refunded_at", "") or "").strip(), None
                if ts_str:
                    try: dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=APP_IST_TZ)
                    except Exception: dt = None
                if dt is None:
                    cr_str = str(rget(r, "created_at", "") or "").strip()
                    if cr_str:
                        try: dt = datetime.strptime(cr_str, "%d-%m-%Y %I:%M %p").replace(tzinfo=APP_IST_TZ)
                        except Exception: dt = None
                if dt is not None and dt <= cutoff:
                    save_order_proof_row(c, r, note="Auto-archived after 24h refund completion")
                    c.execute("DELETE FROM orders WHERE id=? AND payment_status='rejected' AND refund_status='refunded'", (int(r["id"]),))
    except Exception: pass

def render_user_refund_notice(o):
    amt = int(rget(o, "amount", 0) or 0)
    ref_ph = str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
    rst = str(rget(o, "refund_status", "none") or "none").lower()
    if rst == "refunded":
        st.success(f"आपका ₹{amt} का रिफंड आपके नंबर {ref_ph} पर सफलतापूर्वक भेज दिया गया है।")
        st.caption("ℹ️ रिफंड पूरा होने के 24 घंटे बाद यह एंट्री अपने-आप हट जाएगी।")
    else:
        st.error(f"आपका पेमेंट रिजेक्ट कर दिया गया है। ₹{amt} का रिफंड आपके नंबर {ref_ph} पर प्रोसेस किया जा रहा है।")

st.markdown(APP_CSS, unsafe_allow_html=True)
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

for k, v in {
    "current_page": "home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None, "wal_confirm_id": None,
    "sub_wal_confirm": False, "home_main_cat": "eBook", "script_sub_cat": "सभी स्क्रिप्ट",
    "rejecting_sid": None, "del_confirm_sid": None, "home_menu_sid": None, "lib_menu_sid": None,
    "sub_page_idx": 0, "read_timer_key": "", "read_timer_start": 0.0, "read_feedback": "",
    "guest_order_phones": {},
}.items():
    if k not in st.session_state: st.session_state[k] = v

cleanup_old_refunded_orders()

def go_page_cb(page_name: str):
    st.session_state.current_page = page_name
    for rk in ("open_id", "author_id", "wal_confirm_id", "del_confirm_sid", "home_menu_sid", "lib_menu_sid"):
        st.session_state[rk] = None
    st.session_state.sub_wal_confirm = False

def go_book_cb(sid: int):
    st.session_state.current_page = "book_view"; st.session_state.open_id = int(sid)
    st.session_state.wal_confirm_id = None; st.session_state.sub_page_idx = 0
    st.session_state.read_timer_key = ""; st.session_state.read_feedback = ""

def go_author_cb(aid: int):
    st.session_state.current_page = "author_profile"; st.session_state.author_id = int(aid)
    st.session_state.open_id = None; st.session_state.wal_confirm_id = None

def set_home_cat_cb(cat_val: str): st.session_state.home_main_cat = cat_val
def set_script_subcat_cb(sub_val: str): st.session_state.script_sub_cat = sub_val

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin": st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin": st.session_state.is_admin = True

user, g_err = get_or_create_google_user()
if g_err: st.error(g_err)

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
SAVED_COMM_RATE = int(float(get_set("commission_rate", str(COMM_RATE)) or COMM_RATE))
RZP_ID = os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")
RZP_SEC = os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")
SUB_PRICE, PER_PAGE_RATE, cur_pg = get_sub_price(), get_per_page_rate(), st.session_state.current_page

# =========================================================
# FAST DIRECT BOOK_VIEW (No Menu / Tabs / Sidebar Clutter)
# =========================================================
if cur_pg == "book_view" and st.session_state.open_id:
    sid = int(st.session_state.open_id)
    item = get_script_by_id_cached(sid)
    b_col1, b_col2 = st.columns(2)
    b_col1.button("⬅️ वापस Home पर जाएं", key=f"bv_back_home_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
    if item: b_col2.button("👤 लेखक प्रोफाइल", key=f"bv_back_auth_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)

    if not item: st.error("आइटम नहीं मिला।")
    else:
        is_purchased = sid in st.session_state.unlocked
        if not is_purchased and user:
            with db_session() as c:
                if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone():
                    is_purchased = True
        is_enrolled = int(rget(item, "is_enrolled_sub", 0) or 0) == 1
        user_sub_ok, sub_exp_lbl = has_active_sub(user) if user else (False, "")
        is_sub_reader = bool(not is_purchased and is_enrolled and user_sub_ok)

        sub_txt = f" • {rget(item, 'sub_category', '')}" if rget(item, "sub_category", "") else ""
        sub_free_html = "<span class='sm-badge sm-badge-live'>🎟️ Subscription Free</span>" if is_enrolled else ""
        st.markdown(f"<span class='sm-badge'>{rget(item, 'item_type', 'Script')}{html.escape(sub_txt)}</span><span class='sm-badge sm-badge-dark'>{html.escape(str(rget(item, 'subject', '')))}</span>{sub_free_html}", unsafe_allow_html=True)
        st.markdown(f"## {item['title']} — ₹{item['price']}")
        st.caption(f"✍️ लेखक: {item['author']} | 🔓 {item['unlocks_count']} खरीदा गया | 📖 {int(rget(item, 'sub_page_reads', 0) or 0)} सब्सक्रिप्शन पेज व्यू")
        render_cover(item)
        st.info(f"**मुफ्त सैंपल (Preview):**\n\n{item['preview']}")

        if is_purchased:
            st.success("🎉 यह आइटम अनलॉक है!")
            st.text_area("पूरी स्क्रिप्ट / ई-बुक:", item["full_content"], height=280, key=f"bv_full_{sid}")
            st.download_button("⬇️ टेक्स्ट डाउनलोड (.txt)", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_{sid}.txt", key=f"bv_dltxt_{sid}")
            pdf_b = load_file(rget(item, "pdf_path", ""))
            if pdf_b: st.download_button("📕 eBook PDF डाउनलोड करें", pdf_b, f"ScriptMandi_Book_{sid}.pdf", mime="application/pdf", key=f"bv_dlpdf_{sid}")

        elif is_sub_reader:
            pages = split_content_pages(item["full_content"], CHARS_PER_PAGE); total_p = len(pages)
            pidx = max(0, min(int(st.session_state.sub_page_idx), total_p - 1)); st.session_state.sub_page_idx = pidx
            tkey = f"{sid}:{pidx}"
            if st.session_state.read_timer_key != tkey:
                st.session_state.read_timer_key = tkey; st.session_state.read_timer_start = time.time()
            rem_sec = max(0, PAGE_READ_SECONDS - max(0, int(time.time() - float(st.session_state.read_timer_start))))
            st.success(f"🎟️ **Subscription Free Active** (वैध: {sub_exp_lbl}) — **पेज {pidx + 1} / {total_p}**")
            components.html(f"""<div style="background:#151515;border:1.5px solid #FFD700;border-radius:10px;padding:8px 12px;color:#FFD700;font-family:sans-serif;font-weight:800;font-size:14px;display:flex;justify-content:space-between;align-items:center;">
              <span>⏱️ 3-मिनट रीडिंग नियम (₹{PER_PAGE_RATE:.2f}/पेज)</span><span id="sm_cd" style="color:#FFFFFF;background:#E50914;padding:3px 9px;border-radius:6px;"></span></div>
            <script>(function(){{var r={rem_sec},el=document.getElementById("sm_cd");function u(){{if(r<=0){{el.innerHTML="✅ 3 मिनट पूरे!";el.style.background="#10B981";return;}}var m=Math.floor(r/60),s=r%60;el.innerHTML=(m<10?"0":"")+m+":"+(s<10?"0":"")+s;r--;setTimeout(u,1000);}}u();}})();</script>""", height=52)
            if st.session_state.read_feedback: st.info(st.session_state.read_feedback); st.session_state.read_feedback = ""
            st.markdown(f"<div class='sm-reader-box'>{html.escape(pages[pidx])}</div>", unsafe_allow_html=True)
            rc1, rc2, rc3 = st.columns([1, 1.4, 1])
            if rc1.button("⬅️ पिछला पेज", key=f"sr_prev_{sid}_{pidx}", disabled=(pidx == 0), use_container_width=True):
                st.session_state.sub_page_idx = pidx - 1; st.session_state.read_timer_key = ""; st.session_state.read_feedback = "⬅️ पिछला पेज (पेज बदलने से पुराना टाइमर रीसेट हो गया)।"; st.rerun()
            if rc2.button("✅ 3 मिनट वेरिफाई करें", key=f"sr_claim_{sid}_{pidx}", type="primary", use_container_width=True):
                now_el = int(time.time() - float(st.session_state.read_timer_start))
                ok_r, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, now_el, PER_PAGE_RATE)
                st.session_state.read_feedback = msg_r
                if ok_r and pidx + 1 < total_p: st.session_state.sub_page_idx = pidx + 1; st.session_state.read_timer_key = ""
                st.rerun()
            if rc3.button("अगला पेज ➡️", key=f"sr_next_{sid}_{pidx}", disabled=(pidx >= total_p - 1), use_container_width=True):
                now_el = int(time.time() - float(st.session_state.read_timer_start))
                if now_el >= PAGE_READ_SECONDS:
                    _, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, now_el, PER_PAGE_RATE)
                    st.session_state.read_feedback = msg_r
                else:
                    st.session_state.read_feedback = f"⏭️ 3 मिनट ({PAGE_READ_SECONDS}s) से पहले पेज बदला गया ({now_el}s हुए थे) — इस पेज की कोई कमाई नहीं जुड़ी।"
                st.session_state.sub_page_idx = pidx + 1; st.session_state.read_timer_key = ""; st.rerun()

        else:
            if is_enrolled:
                st.success(f"🎟️ यह पुस्तक **₹{SUB_PRICE}/माह Subscription** में बिल्कुल मुफ्त उपलब्ध है!")
                st.button(f"🎟️ ₹{SUB_PRICE} Subscription प्लान से मुफ्त पढ़ें", key=f"bv_gosub_{sid}", on_click=go_page_cb, args=("subscription",), type="primary", use_container_width=True)

            pt1, pt2 = st.tabs(["👛 Pay from Wallet", "🏦 डायरेक्ट UPI / PhonePe पेमेंट"])
            with pt1:
                if not user:
                    st.warning("वॉलेट से भुगतान करने के लिए पहले Google से लॉगिन करें।")
                    if st.button("🔵 Continue with Google", key=f"pay_g_log_{sid}", type="primary"): trigger_google_login()
                else:
                    w_bal, item_price = int(user["wallet_balance"] or 0), int(item["price"] or 0)
                    st.write(f"आपका वॉलेट बैलेंस: **{fmt_wallet(user)}** | कीमत: **₹{item_price}**")
                    if w_bal < item_price:
                        st.error("Insufficient Balance (वॉलेट में पर्याप्त बैलेंस नहीं है!)")
                        st.button("Confirm Wallet Purchase", key=f"wal_dis_{sid}", type="primary", disabled=True, use_container_width=True)
                    elif st.session_state.wal_confirm_id != sid:
                        if st.button(f"👛 ₹{item_price} वॉलेट से खरीदें", key=f"wal_ask_{sid}", type="primary", use_container_width=True):
                            st.session_state.wal_confirm_id = sid; st.rerun()
                    else:
                        st.warning(f"क्या आप वाकई अपने वॉलेट से **₹{item_price}** कटवाकर यह पुस्तक खरीदना चाहते हैं?")
                        wc1, wc2 = st.columns(2)
                        if wc1.button("Confirm Wallet Purchase", key=f"wal_yes_{sid}", type="primary", use_container_width=True):
                            comm_rate = SAVED_COMM_RATE; admin_cut = int(round(item_price * comm_rate / 100.0)); earn = int(item_price - admin_cut); paid_ok = False
                            with db_session() as c:
                                if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (item_price, user["id"], item_price)).rowcount == 1:
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -item_price, f"Bought #{sid}", now_str()))
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", item_price, comm_rate, admin_cut, admin_cut, earn, now_str()))
                                    paid_ok = True
                            if paid_ok:
                                approve_order_db(oid)
                                with db_session() as c:
                                    ao = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                                    save_order_proof_row(c, ao, note="Wallet purchase approved")
                                st.session_state.wal_confirm_id = None; st.session_state.unlocked[sid] = user["name"]; st.success("🎉 पेमेंट सफल!"); st.rerun()
                            else: st.session_state.wal_confirm_id = None; st.error("Insufficient Balance!")
                        if wc2.button("❌ रद्द करें", key=f"wal_no_{sid}", type="secondary", use_container_width=True):
                            st.session_state.wal_confirm_id = None; st.rerun()

            with pt2:
                def_ph = user["whatsapp"] if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                guest_ph = st.session_state.get("guest_order_phones", {}).get(sid, "")
                check_ph = clean_phone(def_ph) or clean_phone(guest_ph)
                existing_ord = None
                with db_session() as c:
                    if user and check_ph:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND (buyer_id=? OR buyer_whatsapp=?) AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]), check_ph)).fetchone()
                    elif user:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_id=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]))).fetchone()
                    elif check_ph:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_whatsapp=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, check_ph)).fetchone()

                if existing_ord:
                    st_lbl = str(existing_ord["payment_status"] or "pending").upper()
                    with st.container(border=True):
                        st.info(f"आपका इस स्क्रिप्ट का ऑर्डर पहले से सबमिट हो चुका है (Status: {st_lbl})। कृपया एडमिन अप्रूवल का इंतजार करें या Library में जाकर देखें।")
                else:
                    st.markdown("#### 📱 PhonePe / UPI QR स्कैन या डायरेक्ट पेमेंट")
                    qrb, _ = make_qr_cached(ADM_UPI, int(item["price"]), f"SM_{sid}")
                    c1, c2 = st.columns([1, 1.6])
                    if qrb: c1.image(qrb, caption=f"₹{item['price']} स्कैन करें", width=170)
                    c1.markdown(f"**UPI:** `{ADM_UPI}`")
                    with c1: render_direct_upi_button(ADM_UPI, int(item["price"]), f"SM_{sid}", f"book_{sid}")
                    with c2.form(f"upi_buy_f_{sid}", clear_on_submit=True):
                        bn = st.text_input("नाम*", value=(user["name"] if user else ""))
                        bw = st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                        b_ref_ph = st.text_input("रिफंड के लिए PhonePe नंबर या UPI ID*", value=def_ph, placeholder="9876543210 या name@ybl")
                        bu = st.text_input("12 अंकों का UTR नंबर*", placeholder="412589632145")
                        if st.form_submit_button("✅ पेमेंट प्रूफ सबमिट करें", type="primary"):
                            cw = clean_phone(bw); utr_c = re.sub(r"\s+", "", bu); ref_raw = b_ref_ph.strip()
                            ref_save = ref_raw if "@" in ref_raw else (clean_phone(ref_raw) or "")
                            if not (bn.strip() and len(cw) == 10 and ref_save and re.match(r"^\d{12}$", utr_c)):
                                st.error("⚠️ सही नाम, 10 अंकों का WhatsApp, रिफंड PhonePe/UPI ID और 12 अंकों का UTR डालें।")
                            else:
                                comm_rate = SAVED_COMM_RATE; admin_cut = int(round(item["price"] * comm_rate / 100.0)); earn = int(item["price"] - admin_cut)
                                dup_ord, inserted_ok = None, False
                                try:
                                    with db_session() as c:
                                        if user:
                                            dup_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND (buyer_id=? OR buyer_whatsapp=?) AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]), cw)).fetchone()
                                        else:
                                            dup_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_whatsapp=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, cw)).fetchone()
                                        if not dup_ord:
                                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,'pending',?)",
                                                            (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, utr_c, int(item["price"]), comm_rate, admin_cut, admin_cut, earn, now_str()))
                                            c.execute("UPDATE orders SET refund_phone=?, refund_status='none', refunded_at='' WHERE id=?", (ref_save, oid))
                                            new_o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                                            save_order_proof_row(c, new_o, note="UPI order submitted")
                                            inserted_ok = True
                                except Exception as e:
                                    st.error("❌ यह UTR नंबर पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")
                                if dup_ord:
                                    st.error(f"❌ आपका इस स्क्रिप्ट का ऑर्डर #{dup_ord['id']} पहले से मौजूद है (Status: {str(dup_ord['payment_status']).upper()})। दोबारा ऑर्डर सबमिट नहीं किया जा सकता।")
                                elif inserted_ok:
                                    st.session_state.guest_order_phones[sid] = cw; st.rerun()

                if RZP_ID and RZP_SEC:
                    st.write("---"); st.markdown("#### 💳 Razorpay द्वारा भुगतान")
                    with st.form(f"rzp_b_f_{sid}"):
                        rn, rw = st.text_input("नाम*", value=(user["name"] if user else ""), key=f"rzp_n_{sid}"), st.text_input("10 अंकों का WhatsApp*", value=def_ph, key=f"rzp_w_{sid}")
                        if st.form_submit_button("💳 Razorpay पेमेंट लिंक बनाएं", type="primary"):
                            cw = clean_phone(rw)
                            if rn.strip() and len(cw) == 10:
                                comm_rate = SAVED_COMM_RATE; admin_cut = int(round(item["price"] * comm_rate / 100.0)); earn = int(item["price"] - admin_cut)
                                with db_session() as c:
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", int(item["price"]), comm_rate, admin_cut, admin_cut, earn, now_str()))
                                ok, ld = rzp_link(item["price"], item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                if ok and ld.get("short_url"):
                                    with db_session() as c: c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (ld["id"], oid))
                                    st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                else: st.error(f"त्रुटि: {ld}")
                    if st.session_state.get("rzp_wait"):
                        roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary")
                        if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                            okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                            if okc and fd.get("status") == "paid":
                                approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                st.session_state.unlocked[sid] = rbn; st.session_state.pop("rzp_wait", None); st.rerun()
                            else: st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
                st.write("---")
                uc_ph, uc_cd = st.text_input("10 अंकों का मोबाइल (अनलॉक कोड / स्टेटस हेतु):", value=def_ph, key=f"uc_ph_{sid}"), st.text_input("अनलॉक कोड:", placeholder="SM-XXXXXX", key=f"uc_cd_{sid}")
                ub1, ub2 = st.columns(2)
                if ub1.button("🔑 कोड से अनलॉक करें", key=f"uc_btn_{sid}", type="primary", use_container_width=True):
                    cph = clean_phone(uc_ph)
                    with db_session() as c:
                        vo = c.execute("SELECT buyer_name FROM orders WHERE script_id=? AND buyer_whatsapp=? AND unlock_code=? AND payment_status='approved'", (sid, cph, uc_cd.strip().upper())).fetchone()
                        rej_o = None if vo else c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? ORDER BY id DESC LIMIT 1", (sid, cph)).fetchone()
                    if vo: st.session_state.unlocked[sid] = vo["buyer_name"]; st.rerun()
                    elif rej_o and rej_o["payment_status"] == "rejected": render_user_refund_notice(rej_o)
                    elif rej_o and rej_o["payment_status"] == "pending": st.info("⏳ आपका ऑर्डर अभी एडमिन द्वारा वेरिफाई किया जा रहा है (Pending)।")
                    else: st.error("❌ मोबाइल या कोड गलत है।")
                if ub2.button("📋 पेमेंट / रिफंड स्टेटस देखें", key=f"st_chk_btn_{sid}", type="secondary", use_container_width=True):
                    cph = clean_phone(uc_ph)
                    if len(cph) != 10: st.error("⚠️ कृपया सही 10 अंकों का मोबाइल नंबर डालें।")
                    else:
                        with db_session() as c: ord_rows = c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? ORDER BY id DESC LIMIT 3", (sid, cph)).fetchall()
                        if not ord_rows: st.warning("इस नंबर से इस आइटम का कोई ऑर्डर नहीं मिला।")
                        for oo in ord_rows:
                            st.markdown(f"**ऑर्डर #{oo['id']}** (₹{oo['amount']} | UTR: `{oo['utr_number']}`)")
                            if oo["payment_status"] == "approved": st.success(f"✅ अप्रूव्ड! आपका अनलॉक कोड: `{oo['unlock_code']}`")
                            elif oo["payment_status"] == "rejected": render_user_refund_notice(oo)
                            else: st.info("⏳ स्टेटस: Pending (एडमिन जांच कर रहे हैं)")
    st.stop()

# =========================================================
# HEADER + TOP NAVIGATION
# =========================================================
st.markdown("""<div class="sm-banner"><div class="sm-title">🎬 SCRIPT <span>MANDI</span></div>
<div style="font-size:0.82rem;color:#FFD700;">स्क्रिप्ट और ई-बुक का सबसे आसान व सुरक्षित बाज़ार</div></div>""", unsafe_allow_html=True)

if user:
    c_top1, c_top2 = st.columns([2.8, 1])
    sub_on, _ = has_active_sub(user)
    c_top1.button(f"💰 {fmt_wallet(user)} • {user['name']}{' • 🎟️' if sub_on else ''}", key="top_wal_btn", on_click=go_page_cb, args=("wallet",), type="secondary", use_container_width=True)
    if c_top2.button("🚪 Logout", key="top_g_logout", type="secondary", use_container_width=True): st.logout()
else:
    if st.button("🔵 Continue with Google", key="top_g_login", type="secondary", use_container_width=True): trigger_google_login()

nav_items = [("🏠 Home", "home"), ("🎟️ Plan", "subscription"), ("➕ Create", "create"), ("📚 Library", "library"), ("📊 Reports", "reports"), ("👛 Wallet", "wallet")]
if show_admin_tab: nav_items.append(("🛡️ Admin", "admin"))
nav_cols = st.columns(len(nav_items))
for idx, (lbl, val) in enumerate(nav_items):
    nav_cols[idx].button(lbl, key=f"nav_{val}", on_click=go_page_cb, args=(val,), type=("primary" if cur_pg == val else "secondary"), use_container_width=True)
st.divider()

# =========================================================
# 1. HOME
# =========================================================
if cur_pg == "home":
    qf = st.text_input("🔍 किताब, स्क्रिप्ट, लेखक या कैटेगरी खोजें...", placeholder="टाइटल, लेखक या विषय लिखें...", key="home_search_q")
    hc1, hc2 = st.columns(2)
    hc1.button("📘 ई-बुक (E-Books)", key="hcat_0", on_click=set_home_cat_cb, args=("eBook",), type=("primary" if st.session_state.home_main_cat == "eBook" else "secondary"), use_container_width=True)
    hc2.button("🎬 स्क्रिप्ट (Scripts)", key="hcat_1", on_click=set_home_cat_cb, args=("Script",), type=("primary" if st.session_state.home_main_cat == "Script" else "secondary"), use_container_width=True)
    if st.session_state.home_main_cat == "Script":
        sub_opts = ["सभी स्क्रिप्ट"] + SCRIPT_SUBCATS; sc_cols = st.columns(len(sub_opts))
        for i, sc_val in enumerate(sub_opts):
            sc_cols[i].button(sc_val, key=f"subc_{i}", on_click=set_script_subcat_cb, args=(sc_val,), type=("primary" if st.session_state.script_sub_cat == sc_val else "secondary"), use_container_width=True)
    sf = st.selectbox("विषय / कैटेगरी फ़िल्टर", ["सभी"] + SUBJECTS, key="home_subj_filter")
    q_low = qf.strip().lower()
    rows = [
        r for r in get_approved_scripts_cached()
        if r.get("item_type") == st.session_state.home_main_cat
        and not (st.session_state.home_main_cat == "Script" and st.session_state.script_sub_cat != "सभी स्क्रिप्ट" and r.get("sub_category") != st.session_state.script_sub_cat)
        and (sf == "सभी" or r.get("subject") == sf)
        and (not q_low or any(q_low in str(r.get(fld, "")).lower() for fld in ("title", "author", "subject", "sub_category", "preview")))
    ]
    if not rows: st.info("इस सेक्शन में अभी कोई आइटम नहीं है। **➕ Create** से अपनी पहली रचना डालें!")
    for r in rows:
        rid = int(r["id"]); render_yt_list_card(r)
        if is_item_owner(r, user):
            ca1, ca2, ca3 = st.columns([1.25, 1.15, 0.35])
            ca1.button(f"👤 {str(r['author'])[:14]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            ca2.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
            if ca3.button("⋮", key=f"cardact_dot_{rid}", type="secondary", use_container_width=True):
                st.session_state.home_menu_sid = None if st.session_state.home_menu_sid == rid else rid; st.rerun()
            if st.session_state.home_menu_sid == rid: render_three_dot_menu(r, user, "hmenu", "home_menu_sid")
        else:
            ca1, ca2 = st.columns([1.3, 1])
            ca1.button(f"👤 {str(r['author'])[:18]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            ca2.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)

# =========================================================
# AUTHOR PROFILE
# =========================================================
elif cur_pg == "author_profile" and st.session_state.author_id:
    aid = int(st.session_state.author_id)
    st.button("⬅️ वापस Home पर जाएं", key="back_home_from_author", on_click=go_page_cb, args=("home",), type="secondary")
    author_name, a_items = get_author_info_cached(aid)
    st.markdown(f"""<div class="sm-author-box"><div style="font-size:0.8rem;color:#FFD700;font-weight:700;">✍️ पब्लिक लेखक प्रोफाइल</div>
    <div style="font-size:1.65rem;font-weight:900;color:#FFFFFF;margin:0.2rem 0 0.5rem 0;">{html.escape(author_name)}</div>
    <div style="display:flex;gap:1.2rem;flex-wrap:wrap;font-size:0.9rem;color:#FFFFFF;"><span>📚 प्रकाशित: <b style="color:#FFD700;">{len(a_items)}</b></span>
    <span>🔥 कुल बिक्री: <b style="color:#FFD700;">{sum(int(x['unlocks_count'] or 0) for x in a_items)}</b></span></div></div>""", unsafe_allow_html=True)
    if not a_items: st.info("इस लेखक की अभी कोई प्रकाशित Script या eBook उपलब्ध नहीं है।")
    for r in a_items:
        rid = int(r["id"]); render_yt_list_card(r)
        ac1, ac2 = st.columns(2)
        ac1.markdown("<span style='font-size:0.75rem;color:#FFD700;'>👁️ डेमो अंदर देखें</span>", unsafe_allow_html=True)
        ac2.button("पढ़ें / खरीदें ➡️", key=f"cardact_abuy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)

# =========================================================
# SUBSCRIPTION PLAN
# =========================================================
elif cur_pg == "subscription":
    st.markdown(f"## 🎟️ Script Mandi मासिक सब्सक्रिप्शन (₹{SUB_PRICE}/माह)")
    st.info(f"📘 **फायदा:** केवल **₹{SUB_PRICE}/30 दिन** में सभी **'Subscription Free'** एनरोल पुस्तकें और स्क्रिप्ट्स मुफ्त पढ़ें!\n\n✍️ **लेखकों के लिए:** हर **3 मिनट** के सत्यापित पेज-रीड पर **₹{PER_PAGE_RATE:.2f}** सीधे लेखक के वॉलेट में जुड़ते हैं।")
    if not user:
        st.warning("सब्सक्रिप्शन लेने के लिए पहले Google से लॉगिन करें।")
        if st.button("🔵 Continue with Google", key="sub_g_login", type="primary", use_container_width=True): trigger_google_login()
    else:
        sub_on, exp_lbl = has_active_sub(user)
        if sub_on: st.success(f"✅ आपका सब्सक्रिप्शन सक्रिय (Active) है! वैधता: **{exp_lbl}** तक।")
        st1, st2 = st.tabs([f"👛 Wallet से ₹{SUB_PRICE} में तुरंत लें", f"🏦 Direct UPI / PhonePe (₹{SUB_PRICE})"])
        with st1:
            w_bal = int(user["wallet_balance"] or 0)
            st.write(f"आपका वॉलेट बैलेंस: **{fmt_wallet(user)}** | प्लान कीमत: **₹{SUB_PRICE}**")
            if w_bal < SUB_PRICE:
                st.error("वॉलेट में पर्याप्त बैलेंस नहीं है।"); st.button("Confirm Subscription", key="sub_w_dis", type="primary", disabled=True, use_container_width=True)
            elif not st.session_state.sub_wal_confirm:
                if st.button(f"🎟️ ₹{SUB_PRICE} वॉलेट से सब्सक्रिप्शन लें", key="sub_w_ask", type="primary", use_container_width=True):
                    st.session_state.sub_wal_confirm = True; st.rerun()
            else:
                st.warning(f"क्या आप अपने वॉलेट से **₹{SUB_PRICE}** कटवाकर 30 दिनों का सब्सक्रिप्शन लेना चाहते हैं?")
                sc1, sc2 = st.columns(2)
                if sc1.button("✅ हाँ, सक्रिय करें", key="sub_w_yes", type="primary", use_container_width=True):
                    ok_s = False
                    with db_session() as c:
                        if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (SUB_PRICE, int(user["id"]), SUB_PRICE)).rowcount == 1:
                            activate_user_subscription(c, int(user["id"]), 30)
                            c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at,approved_at) VALUES (?,?,?,?,'wallet',?,'approved',30,?,?)",
                                      (int(user["id"]), user["name"], user["whatsapp"], SUB_PRICE, f"SUBWAL-{secrets.token_hex(5).upper()}", now_str(), now_str()))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -SUB_PRICE, "30-Day Subscription Plan", now_str()))
                            ok_s = True
                    st.session_state.sub_wal_confirm = False
                    if ok_s: st.success("🎉 सब्सक्रिप्शन तुरंत सक्रिय हो गया!"); st.rerun()
                    else: st.error("❌ अपर्याप्त बैलेंस।")
                if sc2.button("❌ रद्द करें", key="sub_w_no", type="secondary", use_container_width=True):
                    st.session_state.sub_wal_confirm = False; st.rerun()
        with st2:
            qrb, _ = make_qr_cached(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}")
            c1, c2 = st.columns([1, 1.6])
            if qrb: c1.image(qrb, caption=f"₹{SUB_PRICE} स्कैन करें", width=170)
            c1.markdown(f"**UPI:** `{ADM_UPI}`")
            with c1: render_direct_upi_button(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}", f"sub_{user['id']}")
            def_ph = user["whatsapp"] if not str(user["whatsapp"]).startswith("g_") else ""
            with c2.form("sub_upi_f", clear_on_submit=True):
                s_ph, s_utr = st.text_input("10 अंकों का WhatsApp*", value=def_ph), st.text_input("12 अंकों का UTR नंबर*", placeholder="412589632145")
                if st.form_submit_button("✅ सब्सक्रिप्शन पेमेंट सबमिट करें", type="primary", use_container_width=True):
                    cw, utr_c = clean_phone(s_ph), re.sub(r"\s+", "", s_utr)
                    if not (len(cw) == 10 and re.match(r"^\d{12}$", utr_c)): st.error("⚠️ सही 10 अंकों का नंबर और 12 अंकों का UTR डालें।")
                    else:
                        try:
                            with db_session() as c:
                                sid_o = db_insert(c, "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at) VALUES (?,?,?,?,'upi',?,'pending',30,?)",
                                                  (int(user["id"]), user["name"], cw, SUB_PRICE, utr_c, now_str()))
                            st.success(f"🎉 सब्सक्रिप्शन ऑर्डर `#{sid_o}` सबमिट! एडमिन अप्रूव करते ही प्लान चालू हो जाएगा।")
                        except Exception as e:
                            st.error("❌ यह UTR नंबर पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")

# =========================================================
# 2. CREATE
# =========================================================
elif cur_pg == "create":
    st.markdown("## ➕ नई Script या eBook अपलोड करें")
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid: show_upload_popup(int(pop_nid))
    if not user:
        st.warning("अपलोड करने के लिए पहले Google से लॉगिन करें।")
        if st.button("🔵 Continue with Google", key="crt_g_login", type="primary"): trigger_google_login()
    else:
        today_pfx = today_str() + "%"
        with db_session() as c:
            today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
        fv = int(st.session_state.docx_up_ver)
        st.info(f"✍️ लेखक: **{user['name']}** | बिक्री कमाई: **{100 - SAVED_COMM_RATE}%** | KDP पेज रीड: **₹{PER_PAGE_RATE:.2f}/पेज (3 मिनट)** | आज: **{today_cnt}/{MAX_DAILY_POSTS}**")
        if today_cnt >= MAX_DAILY_POSTS:
            st.error(f"🚫 आप एक दिन में अधिकतम {MAX_DAILY_POSTS} पोस्ट ही अपलोड कर सकते हैं।")
        else:
            itype_lbl = st.radio("मुख्य प्रकार चुनें*", ["ई-बुक (eBook)", "स्क्रिप्ट (Script)"], horizontal=True, key=f"create_type_{fv}")
            is_script = itype_lbl == "स्क्रिप्ट (Script)"; itype = "Script" if is_script else "eBook"
            u_docx = st.file_uploader("📄 Word फाइल (.docx) से टेक्स्ट निकालें (वैकल्पिक, ≤1 MB)", type=["docx"], key=f"docx_up_{fv}")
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
                                st.session_state[f"create_content_{fv}"] = extracted[:MAX_CONTENT_CHARS]; st.session_state["_last_docx_sig"] = file_sig
                                st.success(f"✅ .docx से {len(st.session_state[f'create_content_{fv}']):,} अक्षर भर दिए गए!")
                        except Exception as e: st.error(f"❌ .docx त्रुटि: {e}")

            with st.form(f"create_item_f_{fv}", clear_on_submit=False):
                sub_cat = st.selectbox("स्क्रिप्ट की उप-श्रेणी*", SCRIPT_SUBCATS, key=f"create_subcat_{fv}") if is_script else ""
                c1, c2 = st.columns(2)
                isub, iprice = c1.selectbox("विषय / Subject*", SUBJECTS, key=f"create_sub_{fv}"), c2.number_input("कीमत (₹)*", 10, 50000, 99, 10, key=f"create_price_{fv}")
                ititle = st.text_input("शीर्षक / Title*", placeholder="जैसे: गरीब किसान का सच / सफलता के 10 नियम", key=f"create_title_{fv}")
                iprev = st.text_area("मुफ्त सैंपल (Preview - जो सबको दिखेगा)*", height=90, key=f"create_prev_{fv}")
                icontent = st.text_area("पूरी Script या eBook का टेक्स्ट*", height=200, max_chars=MAX_CONTENT_CHARS, key=f"create_content_{fv}")
                u_cov = st.file_uploader("🖼️ कवर फोटो अपलोड करें (वैकल्पिक — ≤35 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
                enroll_sub = st.checkbox(f"🎟️ Enroll in Subscription (₹{SUB_PRICE} प्लान में मुफ्त पढ़ें — प्रति 3-मिनट पेज पर ₹{PER_PAGE_RATE:.2f} कमाएं)", value=True, key=f"create_enr_{fv}")
                upi_in = st.text_input("आपकी UPI ID (कमाई निकालने हेतु)*", value=user["upi_id"] or "", key=f"create_upi_{fv}")
                if st.form_submit_button("🚀 अभी सबमिट करें", type="primary", use_container_width=True):
                    if not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30 and upi_in.strip()):
                        st.error("⚠️ कृपया Title, Preview, UPI ID और कम से कम 30 अक्षरों का Content भरें।")
                    elif len(icontent) > MAX_CONTENT_CHARS: st.error(f"⚠️ कंटेंट {MAX_CONTENT_CHARS:,} अक्षरों से ज़्यादा नहीं हो सकता।")
                    elif u_cov is not None and not HAS_PIL: st.error("❌ Pillow (PIL) लाइब्रेरी उपलब्ध नहीं है।")
                    else:
                        cov_b64, cov_err = "", ""
                        if u_cov is not None:
                            try: cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES)
                            except Exception as e: cov_err = f"कवर फोटो त्रुटि: {e}"
                        if cov_err: st.error(f"❌ {cov_err}")
                        else:
                            ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest(); err_blk, nid = "", None
                            with db_session() as c:
                                cnt_day = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
                                dup_row = c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone()
                                other_rows = c.execute("SELECT id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                                blk_cpy, cpy_warns, _ = check_copyright_and_quality(ititle, iprev, icontent, other_rows)
                                if cnt_day >= MAX_DAILY_POSTS: err_blk = f"🚫 आप एक दिन में अधिकतम {MAX_DAILY_POSTS} पोस्ट ही अपलोड कर सकते हैं।"
                                elif dup_row: err_blk = f"⚠️ यह स्क्रिप्ट/ई-बुक पहले से ही अपलोड है (ID: #{dup_row['id']})!"
                                elif blk_cpy: err_blk = cpy_warns[0]
                                else:
                                    c.execute("UPDATE sm_users SET upi_id=? WHERE id=?", (upi_in.strip(), int(user["id"])))
                                    nid = db_insert(c, "INSERT INTO scripts (seller_id,item_type,sub_category,subject,title,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,pdf_path,is_enrolled_sub,sub_page_reads,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,0,?)",
                                                    (int(user["id"]), itype, str(sub_cat or ""), isub, ititle.strip(), str(user["name"] or "Author"), isub, int(iprice), iprev.strip(), icontent.strip(), ch, str(user["whatsapp"]), upi_in.strip(), cov_b64, "", 1 if enroll_sub else 0, now_str()))
                            if err_blk: st.error(err_blk)
                            else:
                                clear_script_caches()
                                for fk in list(st.session_state.keys()):
                                    if fk.startswith(("create_", "_last_docx_sig")): st.session_state.pop(fk, None)
                                st.session_state.docx_up_ver = fv + 1; st.session_state._create_popup_id = nid; st.rerun()

# =========================================================
# 3. LIBRARY
# =========================================================
elif cur_pg == "library":
    cleanup_old_refunded_orders(force=True)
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
                                pdf_b = load_file(rget(o, "pdf_path", ""))
                                if pdf_b: st.download_button("📕 PDF डाउनलोड", pdf_b, f"Book_{o['script_id']}.pdf", key=f"ldp_{o['id']}")
                    elif o["payment_status"] == "rejected":
                        render_user_refund_notice(o)
        with lt2:
            with db_session() as c:
                my_up = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            if not my_up: st.info("आपने अभी तक कोई पुस्तक या स्क्रिप्ट अपलोड नहीं की है।")
            for up in my_up:
                upid = int(up["id"]); stt = str(up["status"] or "pending").lower()
                stt_badge = "✅ Live" if stt == "approved" else ("❌ Rejected" if stt == "rejected" else "⏳ Pending")
                render_yt_list_card(up)
                la1, la2 = st.columns([2.2, 0.4])
                la1.markdown(f"<span style='font-size:0.78rem;color:#FFD700;'>स्टेटस: <b>{stt_badge}</b> • #{upid}</span>", unsafe_allow_html=True)
                if la2.button("⋮", key=f"cardact_dot_lib_{upid}", type="secondary", use_container_width=True):
                    st.session_state.lib_menu_sid = None if st.session_state.lib_menu_sid == upid else upid; st.rerun()
                if st.session_state.lib_menu_sid == upid: render_three_dot_menu(up, user, "lmenu", "lib_menu_sid")
    else:
        st.info("Google से लॉगिन करें या 10-अंकों के WhatsApp नंबर से अपना ऑर्डर खोजें:")
        if st.button("🔵 Continue with Google", key="lib_g_login", type="secondary"): trigger_google_login()
        tr_w = st.text_input("WhatsApp नंबर:")
        if st.button("🔍 खोजें", key="lib_search_btn", type="primary") and clean_phone(tr_w):
            with db_session() as c: found = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC", (clean_phone(tr_w),)).fetchall()
            if not found: st.warning("कोई ऑर्डर नहीं मिला।")
            for o in found:
                with st.container(border=True):
                    st.write(f"• **#{o['id']} {o['script_title']}** (₹{o['amount']}) — `{o['payment_status'].upper()}` | कोड: `{o['unlock_code'] or '-'}`")
                    if o["payment_status"] == "rejected": render_user_refund_notice(o)

# =========================================================
# 4. REPORTS
# =========================================================
elif cur_pg == "reports":
    st.markdown("## 📊 लेखक रिपोर्ट और कमाई डैशबोर्ड")
    if not user:
        st.warning("अपनी बिक्री और कमाई रिपोर्ट देखने के लिए कृपया Google से Login करें।")
        if st.button("🔵 Continue with Google", key="rep_g_login", type="primary"): trigger_google_login()
    else:
        st.caption(f"✍️ लेखक: {user['name']} ({user['email'] or user['whatsapp']}) — केवल आपका निजी विवरण")
        with db_session() as c:
            my_scripts = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            my_sales = [dict(x) for x in c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            kdp_reads = c.execute("SELECT COALESCE(SUM(rate_paise),0) AS tot_p, COUNT(*) AS cnt FROM page_reads WHERE seller_id=?", (int(user["id"]),)).fetchone()
        kdp_earn_rs = int(kdp_reads["tot_p"] or 0) / 100.0 if kdp_reads else 0.0
        kdp_cnt = int(kdp_reads["cnt"] or 0) if kdp_reads else 0
        st.markdown(f"""<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">🛒 कुल बिक्री</div><div class="sm-kpi-val">{len(my_sales)}</div></div>
        <div class="sm-kpi-card"><div class="sm-kpi-lbl">📖 KDP पेज रीड्स ({kdp_cnt})</div><div class="sm-kpi-val">₹{kdp_earn_rs:.2f}</div></div>
        <div class="sm-kpi-card"><div class="sm-kpi-lbl">👛 वर्तमान वॉलेट</div><div class="sm-kpi-val">{fmt_wallet(user)}</div></div></div>""", unsafe_allow_html=True)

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
                    c1.caption(f"विषय: {ms['subject']} | कीमत: ₹{ms['price']} | पेज व्यू: {int(ms.get('sub_page_reads') or 0)}")
                    c2.markdown(f"<div style='text-align:right;margin-top:0.5rem;'><div style='font-size:0.75rem;color:#FFD700;'>कुल बिक्री</div><div style='font-size:1.5rem;font-weight:900;color:#FFFFFF;'>{int(ms['unlocks_count'] or 0)}</div></div>", unsafe_allow_html=True)
                    if stt == "rejected":
                        st.error(f"🚫 एडमिन द्वारा अस्वीकृत — कारण: **{ms.get('reject_reason') or 'नियमों के विरुद्ध'}**")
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
                    for rid, rcov in seen_rejected: c.execute("DELETE FROM scripts WHERE id=? AND status='rejected'", (rid,)); delete_local_cover(rcov)
                clear_script_caches()
        with rt2:
            if not my_sales: st.info("अभी तक आपकी कोई सफल बिक्री नहीं हुई है।")
            else:
                rows_html = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#10B981;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in my_sales]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक का नाम</th><th>बिक्री कीमत</th><th>20% शुल्क</th><th>शुद्ध कमाई (80%)</th></tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>", unsafe_allow_html=True)

# =========================================================
# 5. WALLET
# =========================================================
elif cur_pg == "wallet":
    if not user:
        st.markdown("## 🔵 Google से लॉगिन करें")
        st.info("अपना वॉलेट बैलेंस, खरीदारी, UPI सेटिंग और कमाई देखने के लिए Google से जुड़ें।")
        if st.button("🔵 Continue with Google", key="wal_g_login", type="primary", use_container_width=True): trigger_google_login()
    else:
        with db_session() as c:
            pend_row = c.execute("SELECT COALESCE(SUM(amount), 0) AS pamt FROM sm_withdrawals WHERE user_id=? AND status LIKE 'Pending%'", (int(user["id"]),)).fetchone()
            pend_wd_amt = int(pend_row["pamt"] or 0) if pend_row else 0
        st.markdown(f"""<div class="sm-wallet-box"><div style="font-size:0.85rem;color:#FFD700;">नमस्ते, <b style="color:#FFF;">{html.escape(user['name'])}</b> ({html.escape(user['email'] or '')})</div>
        <div style="font-size:2.1rem;font-weight:900;color:#FFFFFF;margin:0.2rem 0;">{fmt_wallet(user)}</div>
        <div style="font-size:0.82rem;color:#FFD700;font-weight:700;">उपलब्ध Wallet Balance • Pending Withdrawal: ₹{pend_wd_amt}</div></div>""", unsafe_allow_html=True)
        if st.button("🚪 Logout", key="wal_g_logout"): st.logout()

        wt1, wt2, wt3, wt4 = st.tabs(["➕ Add Money", "💸 Withdraw (UPI)", "📜 Passbook", "🔗 Link Old Account"])
        with wt1:
            amt_add = st.number_input("Wallet में कितना ₹ जोड़ना है?", 10, 50000, 100, 50)
            qrb, _ = make_qr_cached(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}")
            if qrb: st.image(qrb, width=160)
            st.markdown(f"**Admin UPI:** `{ADM_UPI}`")
            render_direct_upi_button(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}", f"topup_{user['id']}")
            with st.form("add_m_f", clear_on_submit=True):
                utr_t = st.text_input("पेमेंट के बाद 12-अंकों का UTR डालें*")
                if st.form_submit_button("✅ Top-up सबमिट करें", type="primary"):
                    if not re.match(r"^\d{12}$", utr_t.strip()): st.error("⚠️ सही 12-अंकों का UTR डालें।")
                    else:
                        with db_session() as c: c.execute("INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,created_at) VALUES (?,?,?,'topup',?,?,?)", (user["id"], user["name"], user["whatsapp"], int(amt_add), utr_t.strip(), now_str()))
                        st.success("✅ Top-up अनुरोध भेज दिया गया!")
        with wt2:
            st.markdown("### 1️⃣ UPI ID और Withdrawal Password सेट करें")
            has_wd_pwd = bool(str(rget(user, "withdrawal_password", "")).strip())
            st.caption(f"सेव की गई UPI ID: `{user['upi_id'] or 'सेट नहीं'}` | सुरक्षा पासवर्ड: `{'✅ सेट है' if has_wd_pwd else '⚠️ सेट नहीं'}`")
            with st.form("set_upi_pwd_f", clear_on_submit=True):
                u_upi_in, u_wd_pwd = st.text_input("आपकी UPI ID*", value=user["upi_id"] or "", placeholder="example@upi"), st.text_input("Set Withdrawal Password*", type="password", placeholder="कम से कम 4 अक्षर/अंक")
                if st.form_submit_button("💾 UPI और विड्रॉल पासवर्ड सेव करें", type="secondary", use_container_width=True):
                    if not u_upi_in.strip() or len(u_wd_pwd.strip()) < 4: st.error("⚠️ सही UPI ID और कम से कम 4 अक्षर/अंकों का पासवर्ड डालें।")
                    else:
                        with db_session() as c: c.execute("UPDATE sm_users SET upi_id=?, withdrawal_password=? WHERE id=?", (u_upi_in.strip(), hash_pwd(u_wd_pwd.strip()), int(user["id"])))
                        st.success("✅ आपकी UPI ID और Withdrawal Password सेव हो गए!"); st.rerun()
            st.write("---"); st.markdown("### 2️⃣ पैसे निकालें (Withdraw)")
            st.info("⏱️ **भुगतान समय: Up to 24 hours (24 घंटे के भीतर)** | न्यूनतम विड्रॉल राशि: **₹200**")
            bal_now = int(user["wallet_balance"] or 0)
            if not (user["upi_id"] and has_wd_pwd): st.warning("⚠️ पहले ऊपर अपनी **UPI ID** और **Set Withdrawal Password** सेव करें।")
            elif bal_now < MIN_WITHDRAW_AMT:
                st.error(f"⚠️ न्यूनतम विड्रॉल राशि ₹{MIN_WITHDRAW_AMT} है। (आपका बैलेंस: ₹{bal_now})")
                st.button("💸 Withdraw करें", disabled=True, use_container_width=True, key="wd_dis_btn")
            else:
                with st.form("wd_f", clear_on_submit=True):
                    w_amt, w_pwd_check = st.number_input("निकालने की राशि (₹)*", min_value=MIN_WITHDRAW_AMT, max_value=bal_now, value=MIN_WITHDRAW_AMT, step=10), st.text_input("Withdrawal Password दर्ज करें*", type="password")
                    if st.form_submit_button("💸 Withdraw रिक्वेस्ट सबमिट करें", type="primary", use_container_width=True):
                        if not verify_pwd(w_pwd_check.strip(), user["withdrawal_password"]): st.error("❌ गलत विड्रॉल पासवर्ड")
                        else:
                            debited = False
                            with db_session() as c:
                                if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (int(w_amt), int(user["id"]), int(w_amt))).rowcount == 1:
                                    c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,created_at) VALUES (?,?,?,?,?,?,'Pending (Up to 24 hours)',?)", (int(user["id"]), user["name"], user["email"], user["whatsapp"], user["upi_id"], int(w_amt), now_str()))
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -int(w_amt), f"Withdrawal Pending ({user['upi_id']})", now_str()))
                                    debited = True
                            if debited: st.success("✅ विड्रॉल रिक्वेस्ट दर्ज!"); st.rerun()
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
            with st.form("merge_old_f", clear_on_submit=True):
                old_ph, old_pw = st.text_input("पुराना 10-अंकों का WhatsApp नंबर*"), st.text_input("पुराना पासवर्ड*", type="password")
                if st.form_submit_button("🔗 पुराना अकाउंट लिंक करें", type="primary"):
                    cw = clean_phone(old_ph)
                    if len(cw) != 10 or not old_pw.strip(): st.error("⚠️ सही 10 अंकों का नंबर और पासवर्ड डालें।")
                    else:
                        with db_session() as c:
                            old_u = c.execute("SELECT * FROM sm_users WHERE whatsapp=? AND id!=?", (cw, int(user["id"]))).fetchone()
                            if not old_u or not verify_pwd(old_pw, old_u["password_hash"]): st.error("❌ पुराना नंबर या पासवर्ड गलत है।")
                            else:
                                old_bal = int(old_u["wallet_balance"] or 0)
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (old_bal, int(user["id"])))
                                c.execute("UPDATE sm_users SET wallet_balance=0 WHERE id=?", (int(old_u["id"]),))
                                c.execute("UPDATE scripts SET seller_id=?, seller_whatsapp=? WHERE seller_id=?", (int(user["id"]), user["whatsapp"], int(old_u["id"])))
                                c.execute("UPDATE orders SET seller_id=? WHERE seller_id=?", (int(user["id"]), int(old_u["id"])))
                                c.execute("UPDATE orders SET buyer_id=? WHERE buyer_id=?", (int(user["id"]), int(old_u["id"])))
                                if old_bal > 0: c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(user["id"]), old_bal, f"Merged old account ({cw})", now_str()))
                                clear_script_caches(); st.success(f"✅ पुराना अकाउंट जुड़ गया! ₹{old_bal} वॉलेट में ट्रांसफर हो गए।"); st.rerun()

# =========================================================
# 6. ADMIN PANEL (?admin=true)
# =========================================================
elif cur_pg == "admin" and show_admin_tab:
    cleanup_old_refunded_orders(force=True)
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
        if st.button("🚪 Admin Logout", key="adm_logout_btn"):
            st.session_state.is_admin = False; st.session_state._adm_logged_out = True; remove_cookie_val("sm_adm"); st.rerun()
        sync_orders_to_proof_archive()
        at1, at2, at3, at4, at5, at6, at7 = st.tabs(["🔔 Orders & Sub", "📝 Pending", "📚 Live Books", "💸 Withdrawals", "📊 कमीशन रिपोर्ट", "🗂️ सबूत / रिकॉर्ड", "⚙️ Settings"])
        with db_session() as c:
            po = c.execute("SELECT * FROM orders WHERE payment_status='pending' ORDER BY id DESC").fetchall()
            rej_orders = c.execute("SELECT * FROM orders WHERE payment_status='rejected' ORDER BY id DESC").fetchall()
            psub = c.execute("SELECT * FROM subscription_orders WHERE status='pending' ORDER BY id DESC").fetchall()
            ps = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='pending' ORDER BY id DESC").fetchall()]
            live_s = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='approved' ORDER BY id DESC").fetchall()]
            other_live = c.execute("SELECT id, full_content FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 120").fetchall()
            pwd_reqs = c.execute("SELECT * FROM sm_withdrawals WHERE status LIKE 'Pending%' ORDER BY id DESC").fetchall()
            ptop = c.execute("SELECT * FROM wallet_requests WHERE status='pending' AND req_type='topup' ORDER BY id DESC").fetchall()
            ao_all = c.execute("SELECT * FROM orders WHERE payment_status='approved' ORDER BY id DESC").fetchall()
            proof_rows = [dict(x) for x in c.execute("SELECT * FROM order_proof_archive ORDER BY orig_order_id DESC").fetchall()]

        with at1:
            st.markdown("### 🎟️ Pending Subscription Requests")
            if not psub: st.info("कोई पेंडिंग सब्सक्रिप्शन ऑर्डर नहीं।")
            for so in psub:
                c1, c2 = st.columns([3, 1.2])
                c1.write(f"**Sub #{so['id']}** (₹{so['amount']}) | {so['user_name']} (`{so['user_whatsapp']}`) | UTR: `{so['utr_number']}`")
                if c2.button("✅ Activate", key=f"asub_{so['id']}", type="primary"):
                    with db_session() as c:
                        if c.execute("UPDATE subscription_orders SET status='approved', approved_at=? WHERE id=? AND status='pending'", (now_str(), int(so["id"]))).rowcount == 1:
                            activate_user_subscription(c, int(so["user_id"]), int(so["days"] or 30))
                    st.rerun()
                if c2.button("❌ Reject", key=f"rsub_{so['id']}"):
                    with db_session() as c: c.execute("UPDATE subscription_orders SET status='rejected' WHERE id=?", (int(so["id"]),))
                    st.rerun()

            st.write("---"); st.markdown("### 🛒 Pending Book/Script Orders")
            if not po: st.info("कोई पेंडिंग ऑर्डर नहीं।")
            for o in po:
                with st.container(border=True):
                    c1, c2, c3 = st.columns([2.6, 1, 1])
                    ref_disp = str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
                    c1.write(f"**#{o['id']} {o['script_title']}** (₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | UTR: `{o['utr_number']}` | Refund Ph: `{ref_disp}`")
                    if c2.button("✅ Approve", key=f"ao_{o['id']}", type="primary", use_container_width=True):
                        approve_order_db(int(o["id"]))
                        with db_session() as c:
                            ao = c.execute("SELECT * FROM orders WHERE id=?", (int(o["id"]),)).fetchone()
                            save_order_proof_row(c, ao, note="Approved by admin")
                        st.rerun()
                    if c3.button("❌ Reject", key=f"ro_{o['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=?", (int(o["id"]),))
                            ro_up = c.execute("SELECT * FROM orders WHERE id=?", (int(o["id"]),)).fetchone()
                            save_order_proof_row(c, ro_up, note="Rejected by admin (refund pending)")
                        st.rerun()

            st.write("---"); st.markdown("### 🔄 रिजेक्टेड ऑर्डर्स और पेंडिंग रिफंड")
            st.caption("ℹ️ रिफंड पूरा होने के 24 घंटे बाद ये ऑर्डर्स यहाँ से हट जाएंगे, लेकिन इनका पूरा सबूत **'🗂️ सबूत / रिकॉर्ड'** टैब में हमेशा सुरक्षित रहेगा।")
            if not rej_orders: st.info("कोई रिजेक्टेड ऑर्डर नहीं है।")
            for ro in rej_orders:
                roid = int(ro["id"]); amt_r = int(rget(ro, "amount", 0) or 0)
                bname_r = str(rget(ro, "buyer_name", "") or "Buyer")
                ref_raw = str(rget(ro, "refund_phone", "") or rget(ro, "buyer_whatsapp", "") or "").strip()
                rst = str(rget(ro, "refund_status", "pending_refund") or "pending_refund").lower()
                pa_val = ref_raw if "@" in ref_raw else f"{clean_phone(ref_raw) or ref_raw}@ybl"
                upi_refund_url = f"upi://pay?pa={urllib.parse.quote(pa_val)}&pn={urllib.parse.quote(bname_r)}&am={amt_r}&cu=INR"
                with st.container(border=True):
                    st.markdown(f"**#{roid} — {ro['script_title']}** | यूजर: **{html.escape(bname_r)}** | रकम: **₹{amt_r}** | UTR: `{ro['utr_number']}`")
                    st.markdown(f"📱 **रिफंड नंबर / UPI ID:** (`{rst}`)")
                    st.code(ref_raw or "-", language=None)
                    rc1, rc2 = st.columns(2)
                    rc1.markdown(f"""<a href="{html.escape(upi_refund_url, quote=True)}" style="display:block;width:100%;text-align:center;background:linear-gradient(135deg,#5f259f,#7c3aed);color:#FFFFFF;font-weight:800;font-size:0.86rem;padding:0.52rem 0.6rem;border-radius:8px;text-decoration:none;border:1.5px solid #FFD700;">📲 PhonePe से ₹{amt_r} रिफंड भेजें</a>""", unsafe_allow_html=True)
                    if rst == "refunded":
                        rc2.success(f"✅ Refunded ({rget(ro, 'refunded_at', '') or 'Done'})")
                    else:
                        if rc2.button("✅ Mark as Refunded", key=f"mark_ref_{roid}", type="primary", use_container_width=True):
                            ref_ts = datetime.now(APP_IST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                            with db_session() as c:
                                c.execute("UPDATE orders SET refund_status='refunded', refunded_at=? WHERE id=?", (ref_ts, roid))
                                ro_done = c.execute("SELECT * FROM orders WHERE id=?", (roid,)).fetchone()
                                save_order_proof_row(c, ro_done, note=f"Refunded to {ref_raw} at {ref_ts}")
                            st.rerun()

        with at2:
            if not ps: st.info("कोई पेंडिंग Script/eBook नहीं।")
            for s in ps:
                sid_p = int(s["id"])
                with st.container(border=True):
                    sub_s = f" • {s['sub_category']}" if s.get("sub_category") else ""
                    enr_lbl = " | 🎟️ KDP Subscription Enrolled" if int(s.get("is_enrolled_sub") or 0) == 1 else ""
                    st.write(f"**#{sid_p} {s['title']}** (`{s['item_type']}{sub_s}` | ₹{s['price']}{enr_lbl}) — {s['author']}")
                    _, det_warns, det_badge = check_copyright_and_quality(s["title"], s["preview"], s["full_content"], [r for r in other_live if int(r["id"]) != sid_p])
                    if det_warns: st.warning(f"🔍 **Copyright / Quality Detector:** {det_badge}")
                    else: st.success(f"🔍 **Copyright / Quality Detector:** {det_badge}")
                    render_cover(s)
                    st.text_area("कंटेंट जांचें:", s["full_content"][:600], height=90, key=f"apv_{sid_p}")
                    b1, b2 = st.columns(2)
                    if b1.button("✅ Live करें", key=f"as_{sid_p}", type="primary", use_container_width=True):
                        with db_session() as c: c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid_p,))
                        clear_script_caches(); st.session_state.rejecting_sid = None; st.rerun()
                    if b2.button("❌ Reject", key=f"rs_{sid_p}", use_container_width=True):
                        st.session_state.rejecting_sid = sid_p; st.rerun()
                    if st.session_state.rejecting_sid == sid_p:
                        with st.form(f"rej_form_{sid_p}"):
                            r_drop, r_msg = st.selectbox("रिजेक्शन का कारण चुनें*", REJECT_REASONS, key=f"rdrop_{sid_p}"), st.text_input("कस्टम मैसेज (वैकल्पिक)", key=f"rmsg_{sid_p}")
                            rf1, rf2 = st.columns(2)
                            if rf1.form_submit_button("🚫 रिजेक्शन कन्फर्म करें", type="primary", use_container_width=True):
                                full_reason = r_drop + (f" — {r_msg.strip()}" if r_msg.strip() else "")
                                with db_session() as c: c.execute("UPDATE scripts SET status='rejected', reject_reason=? WHERE id=?", (full_reason, sid_p))
                                clear_script_caches(); st.session_state.rejecting_sid = None; st.rerun()
                            if rf2.form_submit_button("रद्द करें", use_container_width=True): st.session_state.rejecting_sid = None; st.rerun()

        with at3:
            st.markdown("### 📚 सभी लाइव (Live) पुस्तकें / स्क्रिप्ट्स")
            if not live_s: st.info("कोई लाइव आइटम नहीं है।")
            for ls in live_s:
                lsid = int(ls["id"])
                with st.container(border=True):
                    lc1, lc2 = st.columns([3, 1])
                    lc1.write(f"**#{lsid} {ls['title']}** (`{ls['item_type']}` | ₹{ls['price']}) — {ls['author']} | 🔓 {ls['unlocks_count']} | 📖 {int(ls.get('sub_page_reads') or 0)}")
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
                            if c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid)).rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(w["amount"]), int(w["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(w["user_id"]), int(w["amount"]), f"Withdrawal Rejected Refund (#{wid})", now_str()))
                        st.rerun()
            if ptop:
                st.write("---"); st.markdown("### ➕ Pending Wallet Top-ups")
                for tp in ptop:
                    c1, c2 = st.columns([3, 1.2])
                    c1.write(f"**#{tp['id']} TOPUP** ₹{tp['amount']} | {tp['user_name']} | UTR: `{tp['upi_or_utr']}`")
                    if c2.button("✅ Approve", key=f"aw_{tp['id']}", type="primary"):
                        with db_session() as c:
                            if c.execute("UPDATE wallet_requests SET status='approved' WHERE id=? AND status='pending'", (int(tp["id"]),)).rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(tp["amount"]), int(tp["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(tp["user_id"]), int(tp["amount"]), f"Wallet Top-up #{tp['id']}", now_str()))
                        st.rerun()

        with at5:
            st.markdown("### 📊 एडमिन कमीशन और 20%-80% बंटवारा डैशबोर्ड")
            tot_sales = sum(int(o["amount"] or 0) for o in ao_all)
            tot_adm = sum(int(o["admin_cut"] or o["commission_amount"] or 0) for o in ao_all)
            tot_sel = sum(int(o["seller_earning"] or 0) for o in ao_all)
            st.markdown(f"""<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">📦 कुल प्लेटफॉर्म बिक्री</div><div class="sm-kpi-val">₹{tot_sales}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ एडमिन (20%)</div><div class="sm-kpi-val" style="color:#FFD700;">₹{tot_adm}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">✍️ लेखक (80%)</div><div class="sm-kpi-val" style="color:#10B981;">₹{tot_sel}</div></div></div>""", unsafe_allow_html=True)
            if not ao_all: st.info("अभी तक कोई सफल ऑर्डर नहीं हुआ है।")
            else:
                adm_rows = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>{html.escape(str(o['buyer_name'] or ''))}</td><td>{html.escape(str(o['seller_name'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td style='color:#FFD700;font-weight:800;'>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#10B981;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in ao_all]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक</th><th>खरीदार</th><th>लेखक</th><th>राशि</th><th>एडमिन 20%</th><th>लेखक 80%</th></tr></thead><tbody>" + "".join(adm_rows) + "</tbody></table></div>", unsafe_allow_html=True)

        with at6:
            st.markdown("### 🗂️ स्थायी पेमेंट व रिफंड सबूत (Proof & Legal Archive)")
            st.info("🛡️ यहाँ हर ऑर्डर, UTR, रिफंड नंबर और स्टेटस की स्थायी कॉपी सुरक्षित रहती है—24 घंटे बाद ऑटो-डिलीट हुए ऑर्डर्स का सबूत भी यहाँ हमेशा मौजूद रहेगा।")
            pq = st.text_input("🔍 सबूत खोजें (Order ID, नाम, WhatsApp, रिफंड नंबर या UTR)...", key="adm_proof_search")
            pf = st.selectbox("स्टेटस फ़िल्टर", ["सभी", "Approved", "Rejected / Refunded", "Pending"], key="adm_proof_flt")
            pq_l = pq.strip().lower()
            filt_proof = []
            for pr in proof_rows:
                pst = str(pr.get("payment_status") or "").lower()
                if pf == "Approved" and pst != "approved": continue
                if pf == "Rejected / Refunded" and pst != "rejected": continue
                if pf == "Pending" and pst != "pending": continue
                if pq_l and not any(pq_l in str(pr.get(fld, "")).lower() for fld in ("orig_order_id", "script_title", "buyer_name", "buyer_whatsapp", "refund_phone", "utr_number", "unlock_code")):
                    continue
                filt_proof.append(pr)

            tot_ref_amt = sum(int(x.get("amount") or 0) for x in proof_rows if str(x.get("refund_status") or "") == "refunded")
            st.markdown(f"""<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">🗂️ कुल सुरक्षित रिकॉर्ड</div><div class="sm-kpi-val">{len(proof_rows)}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">✅ कुल अप्रूव्ड रिकॉर्ड</div><div class="sm-kpi-val" style="color:#10B981;">{sum(1 for x in proof_rows if x.get('payment_status')=='approved')}</div></div>
            <div class="sm-kpi-card"><div class="sm-kpi-lbl">💸 कुल रिफंडेड सबूत</div><div class="sm-kpi-val" style="color:#FFD700;">₹{tot_ref_amt}</div></div></div>""", unsafe_allow_html=True)

            if filt_proof:
                csv_buf = io.StringIO()
                wcsv = csv.writer(csv_buf)
                wcsv.writerow(["OrderID", "ScriptTitle", "BuyerName", "BuyerWhatsApp", "RefundPhone", "UTR", "Amount", "PaymentStatus", "RefundStatus", "UnlockCode", "OrderCreatedAt", "RefundedAt", "ArchivedAt", "Note"])
                for pr in filt_proof:
                    wcsv.writerow([pr.get("orig_order_id"), pr.get("script_title"), pr.get("buyer_name"), pr.get("buyer_whatsapp"), pr.get("refund_phone"), pr.get("utr_number"), pr.get("amount"), pr.get("payment_status"), pr.get("refund_status"), pr.get("unlock_code"), pr.get("order_created_at"), pr.get("refunded_at"), pr.get("archived_at"), pr.get("note")])
                st.download_button("⬇️ पूरा सबूत रिकॉर्ड CSV डाउनलोड करें", csv_buf.getvalue(), "ScriptMandi_Proof_Archive.csv", mime="text/csv", key="dl_proof_csv", use_container_width=True)

                pr_rows_html = []
                for pr in filt_proof:
                    pst = str(pr.get("payment_status") or "").upper()
                    rst = str(pr.get("refund_status") or "none").upper()
                    st_col = "#10B981" if pst == "APPROVED" else ("#EF4444" if pst == "REJECTED" else "#FFD700")
                    pr_rows_html.append(
                        f"<tr><td><b>#{int(pr.get('orig_order_id') or 0)}</b></td>"
                        f"<td>{html.escape(str(pr.get('script_title') or '')[:28])}</td>"
                        f"<td>{html.escape(str(pr.get('buyer_name') or ''))}<br><small>{html.escape(str(pr.get('buyer_whatsapp') or ''))}</small></td>"
                        f"<td><code>{html.escape(str(pr.get('utr_number') or ''))}</code></td>"
                        f"<td>₹{int(pr.get('amount') or 0)}</td>"
                        f"<td style='color:{st_col};font-weight:800;'>{pst}</td>"
                        f"<td>{html.escape(str(pr.get('refund_phone') or '-'))}<br><small>{rst}</small></td>"
                        f"<td><small>{html.escape(str(pr.get('order_created_at') or '-'))}<br>Ref: {html.escape(str(pr.get('refunded_at') or '-'))}</small></td></tr>"
                    )
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>ID</th><th>पुस्तक</th><th>खरीदार</th><th>UTR</th><th>रकम</th><th>पेमेंट</th><th>रिफंड नंबर/स्टेटस</th><th>तारीख / रिफंड समय</th></tr></thead><tbody>" + "".join(pr_rows_html) + "</tbody></table></div>", unsafe_allow_html=True)
            else:
                st.info("कोई रिकॉर्ड नहीं मिला।")

        with at7:
            st.markdown("### ⚙️ KDP सब्सक्रिप्शन और भुगतान सेटिंग्स")
            with st.form("adm_s_f"):
                nu = st.text_input("Admin UPI*", ADM_UPI)
                sc1, sc2 = st.columns(2)
                nsub_p = sc1.number_input("Subscription Price (₹/माह)*", min_value=10, max_value=10000, value=int(SUB_PRICE), step=10)
                npage_r = sc2.number_input("Per-Page Author Rate (₹/3-min)*", min_value=0.05, max_value=50.0, value=float(PER_PAGE_RATE), step=0.05, format="%.2f")
                nc, rk, rs = st.number_input("Direct Sale Commission %", 0, 50, SAVED_COMM_RATE), st.text_input("Razorpay Key ID", RZP_ID), st.text_input("Razorpay Key Secret", "", type="password")
                if st.form_submit_button("💾 Save Settings", type="primary"):
                    set_set("admin_upi", nu.strip()); set_set("commission_rate", str(int(nc))); set_set("razorpay_key_id", rk.strip())
                    set_set("subscription_price", str(int(nsub_p)), in_kdp_settings=True); set_set("per_page_rate", f"{float(npage_r):.2f}", in_kdp_settings=True)
                    if rs.strip(): set_set("razorpay_key_secret", rs.strip())
                    st.success("✅ सभी सेटिंग्स सेव हो गईं!"); st.rerun()