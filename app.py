import csv, hashlib, html, io, os, re, secrets, time, urllib.parse
from datetime import datetime, timedelta, timezone
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="SCRIPT MANDI - Royal Script & eBook Marketplace", page_icon="👑", layout="centered", initial_sidebar_state="collapsed")

from sm_backend import (
    APP_CSS, CHARS_PER_PAGE, COMM_RATE, CookieController, HAS_COOKIE, HAS_DOCX, HAS_PIL,
    MAX_CONTENT_WORDS, MAX_COVER_BYTES, MAX_DAILY_POSTS, MAX_DOCX_BYTES, MAX_DP_BYTES,
    MAX_MONTHLY_EDITS, MAX_SCREENSHOT_BYTES, MENU_CATEGORIES, MIN_DP_BYTES, MIN_WITHDRAW_AMT,
    PAGE_READ_SECONDS, REJECT_REASONS, SCRIPT_SUBCATS, SUBJECTS,
    activate_user_subscription, apply_referral_code_to_user, approve_order_db,
    calculate_discounted_price, check_copyright_and_quality, clean_phone, cleanup_old_refunded_orders,
    clear_script_caches, compress_cover_b64, compress_dp_1_to_3kb, compress_screenshot_b64,
    credit_page_read_earning, cur_month_str, db_insert, db_session, delete_local_cover,
    delete_user_script, extract_docx_text, fmt_wallet, get_approved_scripts_cached,
    get_author_info_cached, get_or_create_google_user, get_per_page_rate, get_ref_settings,
    get_script_by_id_cached, get_set, get_sub_price, has_active_sub, hash_pwd, init_db,
    is_item_owner, is_profile_complete_for_withdrawal, load_file, make_auth_token,
    make_qr_cached, normalize_cat_match, now_str, render_cover, render_direct_upi_button,
    render_glossy_social_html, render_header_logo_html, render_user_refund_notice,
    render_yt_list_card, rget, rzp_check, rzp_link, save_order_proof_row, set_set,
    show_upload_popup, split_content_pages, svg_img_tag, sync_orders_to_proof_archive,
    today_iso, today_str, trigger_google_login, verify_auth_token, verify_pwd,
)

init_db()
APP_IST_TZ = timezone(timedelta(hours=5, minutes=30))
st.markdown(APP_CSS, unsafe_allow_html=True)
cookie_ctrl = CookieController() if HAS_COOKIE else None

def get_cookie_val(name: str) -> str:
    try:
        if hasattr(st, "context") and name in st.context.cookies:
            return str(st.context.cookies[name])
    except Exception:
        pass
    if cookie_ctrl:
        try:
            return str(cookie_ctrl.get(name) or "")
        except Exception:
            pass
    return ""

def set_cookie_val(name: str, val: str, days: int):
    if cookie_ctrl:
        try:
            cookie_ctrl.set(name, val, max_age=days * 86400)
            time.sleep(0.35)
        except Exception:
            pass

def remove_cookie_val(name: str):
    if cookie_ctrl:
        try:
            cookie_ctrl.remove(name)
            time.sleep(0.35)
        except Exception:
            pass

for k, v in {
    "current_page": "home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None, "wal_confirm_id": None,
    "sub_wal_confirm": False, "menu_open": False, "menu_cat": "सभी आइटम", "home_sort": "नई पोस्ट",
    "rejecting_sid": None, "del_confirm_sid": None, "home_edit_sid": None, "lib_edit_sid": None,
    "adm_edit_sid": None, "sub_page_idx": 0, "read_timer_key": "", "read_timer_start": 0.0,
    "read_feedback": "", "guest_order_phones": {}, "pending_ref_code": "",
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

cleanup_old_refunded_orders()

url_ref = str(st.query_params.get("ref", "")).strip().upper()
if url_ref and not st.session_state.pending_ref_code:
    st.session_state.pending_ref_code = url_ref

def go_page_cb(page_name: str):
    st.session_state.current_page = page_name
    st.session_state.menu_open = False
    for rk in ("open_id", "author_id", "wal_confirm_id", "del_confirm_sid", "home_edit_sid", "lib_edit_sid", "adm_edit_sid"):
        st.session_state[rk] = None
    st.session_state.sub_wal_confirm = False

def go_book_cb(sid: int):
    st.session_state.current_page = "book_view"
    st.session_state.open_id = int(sid)
    st.session_state.menu_open = False
    st.session_state.wal_confirm_id = None
    st.session_state.sub_page_idx = 0
    st.session_state.read_timer_key = ""
    st.session_state.read_feedback = ""

def go_author_cb(aid: int):
    st.session_state.current_page = "author_profile"
    st.session_state.author_id = int(aid)
    st.session_state.menu_open = False
    st.session_state.open_id = None
    st.session_state.wal_confirm_id = None

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin":
    st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin":
        st.session_state.is_admin = True

user, g_err = get_or_create_google_user()
if g_err:
    st.error(g_err)

if user and st.session_state.pending_ref_code and not rget(user, "referred_by", None):
    ok_r, msg_r = apply_referral_code_to_user(int(user["id"]), st.session_state.pending_ref_code)
    st.session_state.pending_ref_code = ""
    if ok_r:
        st.toast(msg_r, icon="🎁")
        user, _ = get_or_create_google_user()

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
SAVED_COMM_RATE = int(float(get_set("commission_rate", str(COMM_RATE)) or COMM_RATE))
RZP_ID = os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")
RZP_SEC = os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")
SUB_PRICE, PER_PAGE_RATE, cur_pg = get_sub_price(), get_per_page_rate(), st.session_state.current_page

def render_live_edit_form(item_row: dict, key_pfx: str, state_key: str, is_admin_mode: bool = False):
    sid = int(item_row["id"])
    cur_m = cur_month_str()
    m_used = int(item_row.get("monthly_edits") or 0) if item_row.get("edit_month") == cur_m else 0
    with st.container(border=True):
        st.markdown(f"#### ✏️ पोस्ट एडिट करें (#{sid})")
        if not is_admin_mode:
            st.caption(f"इस महीने उपयोग एडिट: **{m_used}/{MAX_MONTHLY_EDITS}** | ⚠️ टाइटल, कैटेगरी या टेक्स्ट बदलने पर पोस्ट दोबारा Pending में जाएगी।")
        if not is_admin_mode and m_used >= MAX_MONTHLY_EDITS:
            st.error(f"🚫 आप इस लाइव पोस्ट को इस महीने अधिकतम {MAX_MONTHLY_EDITS} बार एडिट कर चुके हैं।")
            if st.button("✖️ बंद करें", key=f"{key_pfx}_edcls_{sid}", type="secondary"):
                st.session_state[state_key] = None
                st.rerun()
            return

        with st.form(f"{key_pfx}_edform_{sid}"):
            it_idx = 0 if item_row.get("item_type") == "eBook" else 1
            new_it = st.radio("प्रकार*", ["eBook", "Script"], index=it_idx, horizontal=True)
            old_sc = str(item_row.get("sub_category") or "")
            sc_idx = SCRIPT_SUBCATS.index(old_sc) if old_sc in SCRIPT_SUBCATS else 0
            new_sc = st.selectbox("स्क्रिप्ट उप-श्रेणी*", SCRIPT_SUBCATS, index=sc_idx) if new_it == "Script" else ""
            old_sub = str(item_row.get("subject") or SUBJECTS[0])
            sub_idx = SUBJECTS.index(old_sub) if old_sub in SUBJECTS else 0
            c1, c2 = st.columns(2)
            new_sub = c1.selectbox("विषय / Subject*", SUBJECTS, index=sub_idx)
            new_pr = c2.number_input("कीमत (₹)*", 10, 50000, int(item_row.get("price") or 99), 10)
            new_title = st.text_input("शीर्षक / Title*", value=str(item_row.get("title") or ""))
            new_prev = st.text_area("विवरण / Preview*", value=str(item_row.get("preview") or ""), height=90)
            with db_session() as c:
                full_row = c.execute("SELECT full_content FROM scripts WHERE id=?", (sid,)).fetchone()
            orig_full = str(full_row["full_content"] if full_row else "")
            new_full = st.text_area("पूरा कंटेंट*", value=orig_full, height=180)
            new_enr = st.checkbox("👑 Subscription में शामिल करें", value=(int(item_row.get("is_enrolled_sub") or 0) == 1))
            ec1, ec2 = st.columns(2)
            save_clicked = ec1.form_submit_button("💾 सेव करें", type="primary", use_container_width=True)
            cancel_clicked = ec2.form_submit_button("✖️ रद्द करें", use_container_width=True)

        if cancel_clicked:
            st.session_state[state_key] = None
            st.rerun()
        if save_clicked:
            words_cnt = len(new_full.split())
            if not (new_title.strip() and new_prev.strip() and len(new_full.strip()) >= 30):
                st.error("⚠️ कृपया सही टाइटल, विवरण और कम से कम 30 अक्षरों का कंटेंट भरें।")
            elif words_cnt > MAX_CONTENT_WORDS:
                st.error(f"🚫 अधिकतम सीमा {MAX_CONTENT_WORDS:,} शब्द है।")
            else:
                core_changed = (
                    new_title.strip() != str(item_row.get("title") or "").strip()
                    or new_it != str(item_row.get("item_type") or "")
                    or str(new_sc or "") != str(item_row.get("sub_category") or "")
                    or new_sub != str(item_row.get("subject") or "")
                    or new_prev.strip() != str(item_row.get("preview") or "").strip()
                    or new_full.strip() != orig_full.strip()
                )
                new_status = "approved" if (is_admin_mode or not core_changed) else "pending"
                new_hash = hashlib.sha256(new_full.strip().lower().encode()).hexdigest()
                next_edits = m_used if is_admin_mode else (m_used + 1)
                with db_session() as c:
                    c.execute(
                        "UPDATE scripts SET item_type=?,sub_category=?,subject=?,category=?,title=?,price=?,preview=?,full_content=?,content_hash=?,is_enrolled_sub=?,status=?,edit_month=?,monthly_edits=? WHERE id=?",
                        (new_it, str(new_sc or ""), new_sub, new_sub, new_title.strip(), int(new_pr), new_prev.strip(), new_full.strip(), new_hash, 1 if new_enr else 0, new_status, cur_m, next_edits, sid),
                    )
                clear_script_caches()
                st.session_state[state_key] = None
                st.toast("⏳ मुख्य बदलाव हुए — पोस्ट दोबारा Pending में भेजी गई!" if new_status == "pending" else "✅ पोस्ट अपडेट हो गई!")
                st.rerun()

# =========================================================
# BOOK_VIEW
# =========================================================
if cur_pg == "book_view" and st.session_state.open_id:
    sid = int(st.session_state.open_id)
    item = get_script_by_id_cached(sid)
    b_col1, b_col2 = st.columns(2)
    b_col1.button("⬅️ वापस Home पर जाएं", key=f"bv_back_home_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
    if item:
        b_col2.button("👤 लेखक प्रोफाइल", key=f"bv_back_auth_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)

    if not item:
        st.error("आइटम नहीं मिला।")
    else:
        is_purchased = sid in st.session_state.unlocked
        if not is_purchased and user:
            with db_session() as c:
                if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone():
                    is_purchased = True
        is_enrolled = int(rget(item, "is_enrolled_sub", 0) or 0) == 1
        user_sub_ok, sub_exp_lbl = has_active_sub(user) if user else (False, "")
        is_sub_reader = bool(not is_purchased and is_enrolled and user_sub_ok)

        orig_price = int(item["price"] or 0)
        disc_info = calculate_discounted_price(user, orig_price)
        pay_price = int(disc_info["final_price"])

        sub_txt = f" • {rget(item, 'sub_category', '')}" if rget(item, "sub_category", "") else ""
        sub_free_html = "<span class='sm-badge sm-badge-live'>👑 Subscription Free</span>" if is_enrolled else ""
        st.markdown(f"<span class='sm-badge'>{rget(item, 'item_type', 'Script')}{html.escape(sub_txt)}</span><span class='sm-badge sm-badge-dark'>{html.escape(str(rget(item, 'subject', '')))}</span>{sub_free_html}", unsafe_allow_html=True)
        if disc_info["eligible"]:
            st.markdown(f"## {item['title']} — ~~₹{orig_price}~~ **₹{pay_price}**")
            st.success(f"🎁 {disc_info['note']} (**₹{disc_info['discount_amt']}** की बचत — कोई अन्य प्रोमो कोड लागू नहीं होगा)")
        else:
            st.markdown(f"## {item['title']} — ₹{orig_price}")
            if disc_info["note"]:
                st.caption(f"ℹ️ {disc_info['note']}")
        st.caption(f"✍️ लेखक: {item['author']} | 🔓 {item['unlocks_count']} खरीदा गया | 📖 {int(rget(item, 'sub_page_reads', 0) or 0)} पेज व्यू")
        render_cover(item)
        st.info(f"**मुफ्त सैंपल (Preview):**\n\n{item['preview']}")

        if is_purchased:
            st.success("🎉 यह आइटम अनलॉक है!")
            st.text_area("पूरी स्क्रिप्ट / ई-बुक:", item["full_content"], height=280, key=f"bv_full_{sid}")
            st.download_button("⬇️ टेक्स्ट डाउनलोड (.txt)", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_{sid}.txt", key=f"bv_dltxt_{sid}")

        elif is_sub_reader:
            pages = split_content_pages(item["full_content"], CHARS_PER_PAGE)
            total_p = len(pages)
            pidx = max(0, min(int(st.session_state.sub_page_idx), total_p - 1))
            st.session_state.sub_page_idx = pidx
            tkey = f"{sid}:{pidx}"
            if st.session_state.read_timer_key != tkey:
                st.session_state.read_timer_key = tkey
                st.session_state.read_timer_start = time.time()
            rem_sec = max(0, PAGE_READ_SECONDS - max(0, int(time.time() - float(st.session_state.read_timer_start))))
            st.success(f"👑 **Subscription Active** ({sub_exp_lbl}) — **पेज {pidx + 1} / {total_p}**")
            components.html(f"""<div style="background:#151A23;border:1.5px solid #D4AF37;border-radius:10px;padding:8px 12px;color:#F5B942;font-family:sans-serif;font-weight:800;font-size:14px;display:flex;justify-content:space-between;align-items:center;"><span>⏱️ 3-मिनट रीडिंग नियम (₹{PER_PAGE_RATE:.2f}/पेज)</span><span id="sm_cd" style="color:#FFFFFF;background:#E11D48;padding:3px 9px;border-radius:6px;"></span></div><script>(function(){{var r={rem_sec},el=document.getElementById("sm_cd");function u(){{if(r<=0){{el.innerHTML="✅ 3 मिनट पूरे!";el.style.background="#10B981";return;}}var m=Math.floor(r/60),s=r%60;el.innerHTML=(m<10?"0":"")+m+":"+(s<10?"0":"")+s;r--;setTimeout(u,1000);}}u();}})();</script>""", height=52)
            if st.session_state.read_feedback:
                st.info(st.session_state.read_feedback)
                st.session_state.read_feedback = ""
            st.markdown(f"<div class='sm-reader-box'>{html.escape(pages[pidx])}</div>", unsafe_allow_html=True)
            rc1, rc2, rc3 = st.columns([1, 1.4, 1])
            if rc1.button("⬅️ पिछला", key=f"sr_prev_{sid}_{pidx}", disabled=(pidx == 0), use_container_width=True):
                st.session_state.sub_page_idx = pidx - 1
                st.session_state.read_timer_key = ""
                st.rerun()
            if rc2.button("✅ 3 मिनट वेरिफाई करें", key=f"sr_claim_{sid}_{pidx}", type="primary", use_container_width=True):
                now_el = int(time.time() - float(st.session_state.read_timer_start))
                ok_r, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, now_el, PER_PAGE_RATE)
                st.session_state.read_feedback = msg_r
                if ok_r and pidx + 1 < total_p:
                    st.session_state.sub_page_idx = pidx + 1
                    st.session_state.read_timer_key = ""
                st.rerun()
            if rc3.button("अगला ➡️", key=f"sr_next_{sid}_{pidx}", disabled=(pidx >= total_p - 1), use_container_width=True):
                now_el = int(time.time() - float(st.session_state.read_timer_start))
                if now_el >= PAGE_READ_SECONDS:
                    _, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, now_el, PER_PAGE_RATE)
                    st.session_state.read_feedback = msg_r
                else:
                    st.session_state.read_feedback = f"⏭️ 3 मिनट से पहले पेज बदला गया ({now_el}s) — कमाई नहीं जुड़ी।"
                st.session_state.sub_page_idx = pidx + 1
                st.session_state.read_timer_key = ""
                st.rerun()
        else:
            if is_enrolled:
                st.success(f"👑 यह पुस्तक **₹{SUB_PRICE}/माह Subscription** में मुफ्त उपलब्ध है!")
                st.button(f"👑 ₹{SUB_PRICE} Subscription प्लान से मुफ्त पढ़ें", key=f"bv_gosub_{sid}", on_click=go_page_cb, args=("subscription",), type="primary", use_container_width=True)

            pt1, pt2 = st.tabs(["👛 Pay from Wallet", "🏦 डायरेक्ट UPI / PhonePe पेमेंट"])
            with pt1:
                if not user:
                    st.warning("वॉलेट से भुगतान करने के लिए पहले Google से लॉगिन करें।")
                    if st.button("🔵 Continue with Google", key=f"pay_g_log_{sid}", type="primary"):
                        trigger_google_login()
                else:
                    w_bal = int(user["wallet_balance"] or 0)
                    st.write(f"वॉलेट बैलेंस: **{fmt_wallet(user)}** | देय राशि: **₹{pay_price}**")
                    if w_bal < pay_price:
                        st.error("Insufficient Balance!")
                        st.button("Confirm Wallet Purchase", key=f"wal_dis_{sid}", type="primary", disabled=True, use_container_width=True)
                    elif st.session_state.wal_confirm_id != sid:
                        if st.button(f"👛 ₹{pay_price} वॉलेट से खरीदें", key=f"wal_ask_{sid}", type="primary", use_container_width=True):
                            st.session_state.wal_confirm_id = sid
                            st.rerun()
                    else:
                        st.warning(f"क्या आप अपने वॉलेट से **₹{pay_price}** कटवाना चाहते हैं?")
                        wc1, wc2 = st.columns(2)
                        if wc1.button("Confirm Wallet Purchase", key=f"wal_yes_{sid}", type="primary", use_container_width=True):
                            comm_rate = SAVED_COMM_RATE
                            admin_cut = int(round(pay_price * comm_rate / 100.0))
                            earn = int(pay_price - admin_cut)
                            paid_ok, oid = False, None
                            with db_session() as c:
                                if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (pay_price, user["id"], pay_price)).rowcount == 1:
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -pay_price, f"Bought #{sid}", now_str()))
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,?,?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", pay_price, orig_price, disc_info["discount_amt"], comm_rate, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], now_str()))
                                    paid_ok = True
                            if paid_ok and oid:
                                approve_order_db(oid)
                                st.session_state.wal_confirm_id = None
                                st.session_state.unlocked[sid] = user["name"]
                                st.rerun()
                            else:
                                st.session_state.wal_confirm_id = None
                                st.error("Insufficient Balance!")
                        if wc2.button("❌ रद्द करें", key=f"wal_no_{sid}", type="secondary", use_container_width=True):
                            st.session_state.wal_confirm_id = None
                            st.rerun()

            with pt2:
                def_ph = user["whatsapp"] if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                check_ph = clean_phone(def_ph) or clean_phone(st.session_state.get("guest_order_phones", {}).get(sid, ""))
                existing_ord = None
                with db_session() as c:
                    if user and check_ph:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND (buyer_id=? OR buyer_whatsapp=?) AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]), check_ph)).fetchone()
                    elif user:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_id=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]))).fetchone()
                    elif check_ph:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_whatsapp=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, check_ph)).fetchone()

                if existing_ord:
                    st.info(f"आपका ऑर्डर पहले से सबमिट है (Status: {str(existing_ord['payment_status']).upper()})।")
                else:
                    qrb, _ = make_qr_cached(ADM_UPI, pay_price, f"SM_{sid}")
                    c1, c2 = st.columns([1, 1.6])
                    if qrb:
                        c1.image(qrb, caption=f"₹{pay_price} स्कैन करें", width=170)
                    c1.markdown(f"**UPI:** `{ADM_UPI}`")
                    with c1:
                        render_direct_upi_button(ADM_UPI, pay_price, f"SM_{sid}", f"book_{sid}")
                    with c2.form(f"upi_buy_f_{sid}", clear_on_submit=True):
                        bn = st.text_input("नाम*", value=(user["name"] if user else ""))
                        bw = st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                        b_ref_ph = st.text_input("रिफंड PhonePe नंबर / UPI ID*", value=def_ph, placeholder="9876543210 या name@ybl")
                        bu = st.text_input("12 अंकों का UTR नंबर*", placeholder="412589632145")
                        up_ss = st.file_uploader("पेमेंट स्क्रीनशॉट (वैकल्पिक — Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"ord_ss_{sid}")
                        if st.form_submit_button("✅ पेमेंट प्रूफ सबमिट करें", type="primary"):
                            cw, utr_c, ref_raw = clean_phone(bw), re.sub(r"\s+", "", bu), b_ref_ph.strip()
                            ref_save = ref_raw if "@" in ref_raw else (clean_phone(ref_raw) or "")
                            if not (bn.strip() and len(cw) == 10 and ref_save and re.match(r"^\d{12}$", utr_c)):
                                st.error("⚠️ सही नाम, 10 अंकों का WhatsApp, रिफंड नंबर/UPI और 12 अंकों का UTR डालें।")
                            else:
                                ss_b64 = ""
                                if up_ss is not None and HAS_PIL:
                                    try:
                                        ss_b64 = compress_screenshot_b64(up_ss.getvalue(), MAX_SCREENSHOT_BYTES)
                                    except Exception:
                                        ss_b64 = ""
                                comm_rate = SAVED_COMM_RATE
                                admin_cut = int(round(pay_price * comm_rate / 100.0))
                                earn = int(pay_price - admin_cut)
                                dup_ord, inserted_ok = None, False
                                try:
                                    with db_session() as c:
                                        if user:
                                            dup_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND (buyer_id=? OR buyer_whatsapp=?) AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]), cw)).fetchone()
                                        else:
                                            dup_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND buyer_whatsapp=? AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, cw)).fetchone()
                                        if not dup_ord:
                                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,refund_phone,refund_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,?,?,?,?,'pending',?,'none',?,?)",
                                                            (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, utr_c, pay_price, orig_price, disc_info["discount_amt"], comm_rate, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], ref_save, ss_b64, now_str()))
                                            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="UPI order submitted")
                                            inserted_ok = True
                                except Exception as e:
                                    st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")
                                if dup_ord:
                                    st.error(f"❌ ऑर्डर #{dup_ord['id']} पहले से मौजूद है।")
                                elif inserted_ok:
                                    st.session_state.guest_order_phones[sid] = cw
                                    st.rerun()

                if RZP_ID and RZP_SEC:
                    st.write("---")
                    with st.form(f"rzp_b_f_{sid}"):
                        rn = st.text_input("नाम*", value=(user["name"] if user else ""), key=f"rzp_n_{sid}")
                        rw = st.text_input("10 अंकों का WhatsApp*", value=def_ph, key=f"rzp_w_{sid}")
                        if st.form_submit_button("💳 Razorpay पेमेंट लिंक बनाएं", type="primary"):
                            cw = clean_phone(rw)
                            if rn.strip() and len(cw) == 10:
                                comm_rate = SAVED_COMM_RATE
                                admin_cut = int(round(pay_price * comm_rate / 100.0))
                                earn = int(pay_price - admin_cut)
                                with db_session() as c:
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", pay_price, orig_price, disc_info["discount_amt"], comm_rate, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], now_str()))
                                ok, ld = rzp_link(pay_price, item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                if ok and ld.get("short_url"):
                                    with db_session() as c:
                                        c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (ld["id"], oid))
                                    st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                else:
                                    st.error(f"त्रुटि: {ld}")
                    if st.session_state.get("rzp_wait"):
                        roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary")
                        if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                            okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                            if okc and fd.get("status") == "paid":
                                approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                st.session_state.unlocked[sid] = rbn
                                st.session_state.pop("rzp_wait", None)
                                st.rerun()
                            else:
                                st.warning(f"स्टेटस: {fd.get('status', 'pending')}")

                st.write("---")
                uc_ph = st.text_input("10 अंकों का मोबाइल (अनलॉक कोड / स्टेटस हेतु):", value=def_ph, key=f"uc_ph_{sid}")
                uc_cd = st.text_input("अनलॉक कोड:", placeholder="SM-XXXXXX", key=f"uc_cd_{sid}")
                ub1, ub2 = st.columns(2)
                if ub1.button("🔑 कोड से अनलॉक करें", key=f"uc_btn_{sid}", type="primary", use_container_width=True):
                    cph = clean_phone(uc_ph)
                    with db_session() as c:
                        vo = c.execute("SELECT buyer_name FROM orders WHERE script_id=? AND buyer_whatsapp=? AND unlock_code=? AND payment_status='approved'", (sid, cph, uc_cd.strip().upper())).fetchone()
                        rej_o = None if vo else c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? ORDER BY id DESC LIMIT 1", (sid, cph)).fetchone()
                    if vo:
                        st.session_state.unlocked[sid] = vo["buyer_name"]
                        st.rerun()
                    elif rej_o and rej_o["payment_status"] == "rejected":
                        render_user_refund_notice(rej_o)
                    elif rej_o and rej_o["payment_status"] == "pending":
                        st.info("⏳ आपका ऑर्डर अभी वेरिफाई हो रहा है (Pending)।")
                    else:
                        st.error("❌ मोबाइल या कोड गलत है।")
                if ub2.button("📋 पेमेंट / रिफंड स्टेटस", key=f"st_chk_btn_{sid}", type="secondary", use_container_width=True):
                    cph = clean_phone(uc_ph)
                    if len(cph) != 10:
                        st.error("⚠️ सही 10 अंकों का मोबाइल नंबर डालें।")
                    else:
                        with db_session() as c:
                            ord_rows = c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? ORDER BY id DESC LIMIT 3", (sid, cph)).fetchall()
                        if not ord_rows:
                            st.warning("कोई ऑर्डर नहीं मिला।")
                        for oo in ord_rows:
                            st.markdown(f"**ऑर्डर #{oo['id']}** (₹{oo['amount']} | UTR: `{oo['utr_number']}`)")
                            if oo["payment_status"] == "approved":
                                st.success(f"✅ अप्रूव्ड! कोड: `{oo['unlock_code']}`")
                            elif oo["payment_status"] == "rejected":
                                render_user_refund_notice(oo)
                            else:
                                st.info("⏳ स्टेटस: Pending")
    st.stop()

# =========================================================
# AMAZON STYLE TOP HEADER (☰ | SCRIPT MANDI | DP + WALLET ₹)
# =========================================================
th1, th2, th3 = st.columns([0.55, 1.85, 1.25])
if th1.button("☰", key="top_menu_btn", use_container_width=True):
    st.session_state.menu_open = not st.session_state.menu_open
    st.rerun()
th2.markdown(render_header_logo_html(), unsafe_allow_html=True)
if user:
    sub_on, _ = has_active_sub(user)
    disp_name = str(rget(user, "pen_name", "") or user["name"]).split()[0][:9]
    if th3.button(f"{'👑 ' if sub_on else ''}{fmt_wallet(user)} • {disp_name}", key="top_prof_btn", use_container_width=True):
        go_page_cb("wallet")
        st.rerun()
else:
    if th3.button("🔵 Login", key="top_prof_btn", use_container_width=True):
        trigger_google_login()

if st.session_state.menu_open:
    st.markdown('<div class="sm-drawer">', unsafe_allow_html=True)
    if user and str(rget(user, "dp_b64", "")).startswith("data:image/"):
        st.markdown(f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:0.5rem;"><img src="{html.escape(user["dp_b64"], quote=True)}" style="width:42px;height:42px;border-radius:50%;object-fit:cover;border:2px solid #F5B942;"><div><b style="color:#FFFFFF;">{html.escape(rget(user, "pen_name", "") or user["name"])}</b><br><small style="color:#D4AF37;">{fmt_wallet(user)}</small></div></div>', unsafe_allow_html=True)
    st.markdown(f"<div style='font-size:0.9rem;font-weight:800;color:#F5B942;margin-bottom:0.3rem;'>{svg_img_tag('ebook', 22)} {svg_img_tag('script', 22)} कैटेगरी और सॉर्टिंग</div>", unsafe_allow_html=True)
    mc1, mc2 = st.columns(2)
    sel_cat = mc1.selectbox("कैटेगरी चुनें", MENU_CATEGORIES, index=(MENU_CATEGORIES.index(st.session_state.menu_cat) if st.session_state.menu_cat in MENU_CATEGORIES else 0), key="drawer_cat_sel")
    sel_sort = mc2.selectbox("क्रम (Sort By)", ["नई पोस्ट", "कम कीमत", "ज़्यादा कीमत"], index=(["नई पोस्ट", "कम कीमत", "ज़्यादा कीमत"].index(st.session_state.home_sort) if st.session_state.home_sort in ["नई पोस्ट", "कम कीमत", "ज़्यादा कीमत"] else 0), key="drawer_sort_sel")
    if sel_cat != st.session_state.menu_cat or sel_sort != st.session_state.home_sort:
        st.session_state.menu_cat = sel_cat
        st.session_state.home_sort = sel_sort
        st.session_state.current_page = "home"
        st.rerun()
    st.markdown("<div style='font-size:0.85rem;font-weight:800;color:#F5B942;margin:0.45rem 0 0.25rem 0;'>✨ रॉयल मेनू</div>", unsafe_allow_html=True)
    menu_links = [("crown", "👑 Subscription Plan", "subscription"), ("reports", "📊 Reports", "reports"), ("wallet", "👛 Wallet", "wallet"), ("refer", "🎁 Refer & Earn", "refer"), ("profile", "👤 My Profile (DP)", "profile"), ("follow", "📣 Follow Us", "follow")]
    if show_admin_tab:
        menu_links.append(("brand", "🛡️ Admin Panel", "admin"))
    for idx in range(0, len(menu_links), 2):
        cols = st.columns(2)
        for j in range(2):
            if idx + j < len(menu_links):
                ico, lbl, pg = menu_links[idx + j]
                cols[j].markdown(f"<div style='text-align:center;margin-bottom:2px;'>{svg_img_tag(ico, 28)}</div>", unsafe_allow_html=True)
                cols[j].button(lbl, key=f"mnav_{pg}", on_click=go_page_cb, args=(pg,), type=("primary" if cur_pg == pg else "secondary"), use_container_width=True)
    if user and st.button("🚪 Logout", key="drawer_logout_btn", type="secondary", use_container_width=True):
        st.logout()
    st.markdown("</div>", unsafe_allow_html=True)

# =========================================================
# 1. HOME (ONLY SEARCH BAR + CLEAN COVERS)
# =========================================================
if cur_pg == "home":
    qf = st.text_input("🔍 खोजें...", placeholder="टाइटल, लेखक, वीडियो स्क्रिप्ट, YouTube या विषय लिखें...", label_visibility="collapsed", key="home_search_q")
    if st.session_state.menu_cat != "सभी आइटम" or st.session_state.home_sort != "नई पोस्ट":
        fc1, fc2 = st.columns([2.2, 1])
        fc1.caption(f"फ़िल्टर: **{st.session_state.menu_cat}** • क्रम: **{st.session_state.home_sort}**")
        if fc2.button("✖️ रीसेट", key="reset_home_flt", type="secondary", use_container_width=True):
            st.session_state.menu_cat = "सभी आइटम"
            st.session_state.home_sort = "नई पोस्ट"
            st.rerun()

    q_low = qf.strip().lower()
    rows = [r for r in get_approved_scripts_cached() if normalize_cat_match(r, st.session_state.menu_cat) and (not q_low or any(q_low in str(r.get(fld, "")).lower() for fld in ("title", "author", "subject", "sub_category", "preview")))]
    if st.session_state.home_sort == "कम कीमत":
        rows = sorted(rows, key=lambda x: int(x.get("price") or 0))
    elif st.session_state.home_sort == "ज़्यादा कीमत":
        rows = sorted(rows, key=lambda x: int(x.get("price") or 0), reverse=True)

    if not rows:
        st.info("इस कैटेगरी में अभी कोई आइटम नहीं है। नीचे **＋** बटन से अपनी पहली रचना डालें!")
    for r in rows:
        rid = int(r["id"])
        render_yt_list_card(r)
        if is_item_owner(r, user):
            ca1, ca2, ca3 = st.columns([1.25, 1.15, 0.38])
            ca1.button(f"👤 {str(r['author'])[:14]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            ca2.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
            if ca3.button("⋮", key=f"cardact_dot_{rid}", type="secondary", use_container_width=True):
                st.session_state.home_edit_sid = None if st.session_state.home_edit_sid == rid else rid
                st.rerun()
            if st.session_state.home_edit_sid == rid:
                render_live_edit_form(r, "hed", "home_edit_sid", is_admin_mode=False)
                if st.button("🗑️ यह पोस्ट हमेशा के लिए डिलीट करें", key=f"hdel_{rid}", type="secondary", use_container_width=True):
                    delete_user_script(rid, int(user["id"]), user["whatsapp"], str(rget(r, "cover_path", "")))
                    st.session_state.home_edit_sid = None
                    st.rerun()
        else:
            ca1, ca2 = st.columns([1.3, 1])
            ca1.button(f"👤 {str(r['author'])[:18]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            ca2.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)

elif cur_pg == "author_profile" and st.session_state.author_id:
    aid = int(st.session_state.author_id)
    st.button("⬅️ वापस Home पर जाएं", key="back_home_from_author", on_click=go_page_cb, args=("home",), type="secondary")
    prof, a_items = get_author_info_cached(aid)
    disp_auth = str(prof.get("pen_name") or prof.get("name") or "लेखक")
    dp_src = str(prof.get("dp_b64") or "")
    dp_html = f'<img src="{html.escape(dp_src, quote=True)}" style="width:68px;height:68px;border-radius:50%;object-fit:cover;border:2.5px solid #F5B942;">' if dp_src.startswith("data:image/") else svg_img_tag("profile", 64)
    st.markdown(
        f'<div class="sm-author-box"><div style="display:flex;align-items:center;gap:14px;">{dp_html}<div><div style="font-size:0.78rem;color:#F5B942;font-weight:700;">✍️ पब्लिक लेखक प्रोफाइल</div><div style="font-size:1.5rem;font-weight:900;color:#FFFFFF;">{html.escape(disp_auth)}</div><div style="font-size:0.84rem;color:#D4AF37;">📚 प्रकाशित: <b>{len(a_items)}</b> • 🔥 कुल बिक्री: <b>{sum(int(x["unlocks_count"] or 0) for x in a_items)}</b></div></div></div>'
        + (f'<div style="margin-top:0.7rem;font-size:0.88rem;color:#E2E8F0;">{html.escape(str(prof.get("bio") or ""))}</div>' if prof.get("bio") else "")
        + (f'<div style="margin-top:0.45rem;font-size:0.8rem;color:#F5B942;">🎭 विशेषज्ञता: {html.escape(str(prof.get("genres") or "-"))} | 🗣️ भाषा: {html.escape(str(prof.get("languages") or "-"))} | ⏳ अनुभव: {html.escape(str(prof.get("experience") or "-"))}</div>' if any(prof.get(x) for x in ("genres", "languages", "experience")) else "")
        + (f'<div style="margin-top:0.35rem;font-size:0.78rem;color:#38BDF8;">🔗 सोशल: {html.escape(str(prof.get("social_links") or ""))}</div>' if prof.get("social_links") else "")
        + "</div>",
        unsafe_allow_html=True,
    )
    for r in a_items:
        rid = int(r["id"])
        render_yt_list_card(r)
        ac1, ac2 = st.columns(2)
        ac1.markdown("<span style='font-size:0.75rem;color:#F5B942;'>👁️ डेमो अंदर देखें</span>", unsafe_allow_html=True)
        ac2.button("पढ़ें / खरीदें ➡️", key=f"cardact_abuy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)

elif cur_pg == "subscription":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("crown", 58)}<div><div style="font-size:1.35rem;font-weight:900;color:#F5B942;">ROYAL SUBSCRIPTION PLAN</div><div style="font-size:0.88rem;color:#FFFFFF;">केवल <b>₹{SUB_PRICE}/माह</b> में सभी Subscription Free रचनाएँ पढ़ें</div></div></div>', unsafe_allow_html=True)
    st.info(f"👑 **फायदा:** ₹{SUB_PRICE}/30 दिन में अनलिमिटेड रीडिंग!\n\n✍️ **लेखकों के लिए:** हर **3 मिनट** के सत्यापित पेज-रीड पर **₹{PER_PAGE_RATE:.2f}** सीधे लेखक के वॉलेट में जुड़ते हैं।")
    if not user:
        if st.button("🔵 Continue with Google", key="sub_g_login", type="primary", use_container_width=True):
            trigger_google_login()
    else:
        sub_on, exp_lbl = has_active_sub(user)
        if sub_on:
            st.success(f"✅ आपका रॉयल सब्सक्रिप्शन सक्रिय है! वैधता: **{exp_lbl}** तक।")
        st1, st2 = st.tabs([f"👛 Wallet से ₹{SUB_PRICE}", f"🏦 Direct UPI / PhonePe (₹{SUB_PRICE})"])
        with st1:
            w_bal = int(user["wallet_balance"] or 0)
            st.write(f"वॉलेट बैलेंस: **{fmt_wallet(user)}** | प्लान कीमत: **₹{SUB_PRICE}**")
            if w_bal < SUB_PRICE:
                st.error("वॉलेट में पर्याप्त बैलेंस नहीं है।")
                st.button("Confirm Subscription", key="sub_w_dis", type="primary", disabled=True, use_container_width=True)
            elif not st.session_state.sub_wal_confirm:
                if st.button(f"👑 ₹{SUB_PRICE} वॉलेट से सब्सक्रिप्शन लें", key="sub_w_ask", type="primary", use_container_width=True):
                    st.session_state.sub_wal_confirm = True
                    st.rerun()
            else:
                sc1, sc2 = st.columns(2)
                if sc1.button("✅ हाँ, सक्रिय करें", key="sub_w_yes", type="primary", use_container_width=True):
                    ok_s = False
                    with db_session() as c:
                        if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (SUB_PRICE, int(user["id"]), SUB_PRICE)).rowcount == 1:
                            activate_user_subscription(c, int(user["id"]), 30)
                            c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at,approved_at) VALUES (?,?,?,?,'wallet',?,'approved',30,?,?)", (int(user["id"]), user["name"], user["whatsapp"], SUB_PRICE, f"SUBWAL-{secrets.token_hex(5).upper()}", now_str(), now_str()))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -SUB_PRICE, "30-Day Subscription Plan", now_str()))
                            ok_s = True
                    st.session_state.sub_wal_confirm = False
                    if ok_s:
                        st.rerun()
                if sc2.button("❌ रद्द करें", key="sub_w_no", type="secondary", use_container_width=True):
                    st.session_state.sub_wal_confirm = False
                    st.rerun()
        with st2:
            qrb, _ = make_qr_cached(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}")
            c1, c2 = st.columns([1, 1.6])
            if qrb:
                c1.image(qrb, width=170)
            c1.markdown(f"**UPI:** `{ADM_UPI}`")
            with c1:
                render_direct_upi_button(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}", f"sub_{user['id']}")
            def_ph = user["whatsapp"] if not str(user["whatsapp"]).startswith("g_") else ""
            with c2.form("sub_upi_f", clear_on_submit=True):
                s_ph = st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                s_utr = st.text_input("12 अंकों का UTR नंबर*", placeholder="412589632145")
                s_ss = st.file_uploader("पेमेंट स्क्रीनशॉट (वैकल्पिक — Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key="sub_ss_up")
                if st.form_submit_button("✅ सब्सक्रिप्शन पेमेंट सबमिट करें", type="primary", use_container_width=True):
                    cw, utr_c = clean_phone(s_ph), re.sub(r"\s+", "", s_utr)
                    if not (len(cw) == 10 and re.match(r"^\d{12}$", utr_c)):
                        st.error("⚠️ सही नंबर और 12 अंकों का UTR डालें।")
                    else:
                        ss_b64 = ""
                        if s_ss is not None and HAS_PIL:
                            try:
                                ss_b64 = compress_screenshot_b64(s_ss.getvalue(), MAX_SCREENSHOT_BYTES)
                            except Exception:
                                ss_b64 = ""
                        try:
                            with db_session() as c:
                                sid_o = db_insert(c, "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,screenshot_b64,status,days,created_at) VALUES (?,?,?,?,'upi',?,?,'pending',30,?)", (int(user["id"]), user["name"], cw, SUB_PRICE, utr_c, ss_b64, now_str()))
                            st.success(f"🎉 ऑर्डर `#{sid_o}` सबमिट!")
                        except Exception as e:
                            st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")

elif cur_pg == "create":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("script", 48)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">➕ नई Script या eBook अपलोड करें</div><div style="font-size:0.8rem;color:#E2E8F0;">कवर ≤50 KB • अधिकतम 50,000 शब्द • प्रतिदिन 3 पोस्ट सीमा</div></div></div>', unsafe_allow_html=True)
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid:
        show_upload_popup(int(pop_nid))
    if not user:
        if st.button("🔵 Continue with Google", key="crt_g_login", type="primary"):
            trigger_google_login()
    else:
        today_pfx = today_str() + "%"
        with db_session() as c:
            today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
        fv = int(st.session_state.docx_up_ver)
        auth_disp = str(rget(user, "pen_name", "") or user["name"])
        st.info(f"✍️ लेखक: **{auth_disp}** | आज अपलोड: **{today_cnt}/{MAX_DAILY_POSTS}**")
        if today_cnt >= MAX_DAILY_POSTS:
            st.error(f"🚫 स्पैम सुरक्षा: प्रति दिन अधिकतम {MAX_DAILY_POSTS} नई पोस्ट ही अपलोड हो सकती हैं।")
        else:
            itype_lbl = st.radio("मुख्य प्रकार*", ["ई-बुक (eBook)", "स्क्रिप्ट (Script)"], horizontal=True, key=f"create_type_{fv}")
            is_script = itype_lbl == "स्क्रिप्ट (Script)"
            itype = "Script" if is_script else "eBook"
            u_docx = st.file_uploader("📄 Word (.docx) से टेक्स्ट निकालें (वैकल्पिक, ≤1 MB)", type=["docx"], key=f"docx_up_{fv}")
            if u_docx is not None:
                raw_docx = u_docx.getvalue()
                if len(raw_docx) > MAX_DOCX_BYTES:
                    st.error("❌ फाइल 1 MB से ज़्यादा है!")
                elif HAS_DOCX:
                    file_sig = f"{fv}:{u_docx.name}:{len(raw_docx)}"
                    if st.session_state.get("_last_docx_sig") != file_sig:
                        try:
                            extracted = extract_docx_text(raw_docx)
                            if extracted.strip():
                                w_list = extracted.split()
                                if len(w_list) > MAX_CONTENT_WORDS:
                                    extracted = " ".join(w_list[:MAX_CONTENT_WORDS])
                                st.session_state[f"create_content_{fv}"] = extracted
                                st.session_state["_last_docx_sig"] = file_sig
                                st.success(f"✅ .docx से {len(extracted.split()):,} शब्द भरे गए!")
                        except Exception as e:
                            st.error(f"❌ .docx त्रुटि: {e}")

            with st.form(f"create_item_f_{fv}", clear_on_submit=False):
                sub_cat = st.selectbox("स्क्रिप्ट की उप-श्रेणी*", SCRIPT_SUBCATS, key=f"create_subcat_{fv}") if is_script else ""
                c1, c2 = st.columns(2)
                isub = c1.selectbox("विषय / Subject*", SUBJECTS, key=f"create_sub_{fv}")
                iprice = c2.number_input("कीमत (₹)*", 10, 50000, 99, 10, key=f"create_price_{fv}")
                ititle = st.text_input("शीर्षक / Title*", key=f"create_title_{fv}")
                iprev = st.text_area("मुफ्त सैंपल (Preview)*", height=90, key=f"create_prev_{fv}")
                icontent = st.text_area("पूरी Script या eBook का टेक्स्ट (अधिकतम 50,000 शब्द)*", height=200, key=f"create_content_{fv}")
                u_cov = st.file_uploader("🖼️ कवर फोटो (वैकल्पिक — Auto ≤50 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
                enroll_sub = st.checkbox(f"👑 Enroll in Subscription (₹{PER_PAGE_RATE:.2f}/पेज)", value=True, key=f"create_enr_{fv}")
                upi_in = st.text_input("आपकी UPI ID*", value=user["upi_id"] or "", key=f"create_upi_{fv}")
                if st.form_submit_button("🚀 अभी सबमिट करें", type="primary", use_container_width=True):
                    w_cnt = len(icontent.split())
                    if not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30 and upi_in.strip()):
                        st.error("⚠️ कृपया सभी अनिवार्य फ़ील्ड भरें।")
                    elif w_cnt > MAX_CONTENT_WORDS:
                        st.error(f"🚫 अधिकतम सीमा {MAX_CONTENT_WORDS:,} शब्द है।")
                    else:
                        cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES) if (u_cov is not None and HAS_PIL) else ""
                        ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest()
                        err_blk, nid = "", None
                        with db_session() as c:
                            cnt_day = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
                            dup_row = c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone()
                            other_rows = c.execute("SELECT id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                            blk_cpy, cpy_warns, _ = check_copyright_and_quality(ititle, iprev, icontent, other_rows)
                            if cnt_day >= MAX_DAILY_POSTS:
                                err_blk = f"🚫 प्रति दिन अधिकतम {MAX_DAILY_POSTS} पोस्ट।"
                            elif dup_row:
                                err_blk = f"⚠️ यह कंटेंट पहले से अपलोड है (#{dup_row['id']})!"
                            elif blk_cpy:
                                err_blk = cpy_warns[0]
                            else:
                                c.execute("UPDATE sm_users SET upi_id=? WHERE id=?", (upi_in.strip(), int(user["id"])))
                                nid = db_insert(c, "INSERT INTO scripts (seller_id,item_type,sub_category,subject,title,author,category,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,pdf_path,is_enrolled_sub,sub_page_reads,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,0,?)",
                                                (int(user["id"]), itype, str(sub_cat or ""), isub, ititle.strip(), auth_disp, isub, int(iprice), iprev.strip(), icontent.strip(), ch, str(user["whatsapp"]), upi_in.strip(), cov_b64, "", 1 if enroll_sub else 0, now_str()))
                        if err_blk:
                            st.error(err_blk)
                        else:
                            clear_script_caches()
                            for fk in list(st.session_state.keys()):
                                if fk.startswith(("create_", "_last_docx_sig")):
                                    st.session_state.pop(fk, None)
                            st.session_state.docx_up_ver = fv + 1
                            st.session_state._create_popup_id = nid
                            st.rerun()

elif cur_pg == "library":
    cleanup_old_refunded_orders(force=True)
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">📚 मेरी Library और प्रोफ़ाइल</div><div style="font-size:0.8rem;color:#E2E8F0;">खरीदी हुई रचनाएँ, अपनी अपलोड्स और प्रोफ़ाइल</div></div></div>', unsafe_allow_html=True)
    if user:
        if st.button("👤 मेरी पूरी प्रोफ़ाइल & 1–3 KB DP सेटिंग खोलें ➡️", key="lib_open_prof", type="secondary", use_container_width=True):
            go_page_cb("profile")
            st.rerun()
        lt1, lt2 = st.tabs(["🛒 खरीदी हुई (Purchased)", "✍️ मेरी अपलोड्स (My Uploads)"])
        with lt1:
            with db_session() as c:
                my_o = c.execute("SELECT o.*, s.full_content FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (user["id"], user["whatsapp"])).fetchall()
            if not my_o:
                st.info("आपने अभी तक कुछ नहीं खरीदा है।")
            for o in my_o:
                with st.container(border=True):
                    st.markdown(f"**#{o['id']} — {o['script_title']}** (`{o['item_type']}` | ₹{o['amount']}) | **{o['payment_status'].upper()}**")
                    if o["payment_status"] == "approved":
                        st.success(f"✅ कोड: `{o['unlock_code']}`")
                        if o["full_content"]:
                            with st.expander("📖 पढ़ें / डाउनलोड करें"):
                                st.text_area("कंटेंट:", o["full_content"], height=200, key=f"lib_{o['id']}")
                                st.download_button("⬇️ .txt डाउनलोड", o["full_content"], f"ScriptMandi_{o['script_id']}.txt", key=f"ldt_{o['id']}")
                    elif o["payment_status"] == "rejected":
                        render_user_refund_notice(o)
        with lt2:
            with db_session() as c:
                my_up = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            for up in my_up:
                upid = int(up["id"])
                stt = str(up["status"] or "pending").lower()
                render_yt_list_card(up)
                la1, la2 = st.columns([2.1, 0.5])
                la1.markdown(f"<span style='font-size:0.78rem;color:#F5B942;'>स्टेटस: <b>{stt.upper()}</b> • #{upid}</span>", unsafe_allow_html=True)
                if la2.button("✏️", key=f"cardact_dot_lib_{upid}", type="secondary", use_container_width=True):
                    st.session_state.lib_edit_sid = None if st.session_state.lib_edit_sid == upid else upid
                    st.rerun()
                if st.session_state.lib_edit_sid == upid:
                    render_live_edit_form(up, "led", "lib_edit_sid", is_admin_mode=False)
                    if st.button("🗑️ फाइल डिलीट करें", key=f"ldel_{upid}", type="secondary", use_container_width=True):
                        delete_user_script(upid, int(user["id"]), user["whatsapp"], str(rget(up, "cover_path", "")))
                        st.session_state.lib_edit_sid = None
                        st.rerun()
    else:
        if st.button("🔵 Continue with Google", key="lib_g_login", type="primary", use_container_width=True):
            trigger_google_login()
        tr_w = st.text_input("WhatsApp नंबर:")
        if st.button("🔍 खोजें", key="lib_search_btn", type="primary") and clean_phone(tr_w):
            with db_session() as c:
                found = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC", (clean_phone(tr_w),)).fetchall()
            for o in found:
                with st.container(border=True):
                    st.write(f"• **#{o['id']} {o['script_title']}** (₹{o['amount']}) — `{o['payment_status'].upper()}` | कोड: `{o['unlock_code'] or '-'}`")
                    if o["payment_status"] == "rejected":
                        render_user_refund_notice(o)

elif cur_pg == "reports":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 52)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">📊 लेखक रिपोर्ट और कमाई डैशबोर्ड</div><div style="font-size:0.8rem;color:#E2E8F0;">बिक्री, KDP रीड्स और शुद्ध कमाई</div></div></div>', unsafe_allow_html=True)
    if not user:
        if st.button("🔵 Continue with Google", key="rep_g_login", type="primary"):
            trigger_google_login()
    else:
        with db_session() as c:
            my_scripts = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            my_sales = [dict(x) for x in c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            kdp_reads = c.execute("SELECT COALESCE(SUM(rate_paise),0) AS tot_p, COUNT(*) AS cnt FROM page_reads WHERE seller_id=?", (int(user["id"]),)).fetchone()
        kdp_earn_rs = int(kdp_reads["tot_p"] or 0) / 100.0 if kdp_reads else 0.0
        kdp_cnt = int(kdp_reads["cnt"] or 0) if kdp_reads else 0
        st.markdown(f'<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">🛒 कुल बिक्री</div><div class="sm-kpi-val">{len(my_sales)}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">📖 KDP ({kdp_cnt})</div><div class="sm-kpi-val">₹{kdp_earn_rs:.2f}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">👛 वॉलेट</div><div class="sm-kpi-val">{fmt_wallet(user)}</div></div></div>', unsafe_allow_html=True)
        rt1, rt2 = st.tabs(["📚 मेरी पुस्तकें", "💰 कमाई रिपोर्ट"])
        with rt1:
            for ms in my_scripts:
                ms_id = int(ms["id"])
                with st.container(border=True):
                    st.markdown(f"**#{ms_id} {ms['title']}** (`{ms['status']}` | ₹{ms['price']}) | बिक्री: {int(ms['unlocks_count'] or 0)}")
                    if ms["status"] == "rejected":
                        st.error(f"कारण: {ms.get('reject_reason') or '-'}")
                    if st.button("🗑️ डिलीट करें", key=f"rep_del_{ms_id}", type="secondary"):
                        delete_user_script(ms_id, int(user["id"]), user["whatsapp"], str(ms.get("cover_path") or ""))
                        st.rerun()
        with rt2:
            if my_sales:
                rows_html = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#10B981;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in my_sales]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक</th><th>बिक्री</th><th>शुल्क</th><th>शुद्ध कमाई</th></tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>", unsafe_allow_html=True)

elif cur_pg == "profile":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("profile", 52)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">👤 संपूर्ण प्रोफ़ाइल व लेखक परिचय</div><div style="font-size:0.8rem;color:#E2E8F0;">Auto 1–3 KB DP • पब्लिक बायो • प्राइवेट KYC</div></div></div>', unsafe_allow_html=True)
    if not user:
        if st.button("🔵 Continue with Google", key="prof_g_login", type="primary", use_container_width=True):
            trigger_google_login()
    else:
        dp_src = str(rget(user, "dp_b64", "") or "")
        c_dp1, c_dp2 = st.columns([1, 2.2])
        if dp_src.startswith("data:image/"):
            raw_kb = len(base64.b64decode(dp_src.split(",", 1)[1])) / 1024.0
            c_dp1.markdown(f'<img src="{html.escape(dp_src, quote=True)}" style="width:92px;height:92px;border-radius:50%;object-fit:cover;border:3px solid #F5B942;">', unsafe_allow_html=True)
            c_dp1.caption(f"DP: {raw_kb:.2f} KB")
        else:
            c_dp1.markdown(svg_img_tag("profile", 86), unsafe_allow_html=True)
        with c_dp2:
            up_dp = st.file_uploader("📸 नई प्रोफ़ाइल फ़ोटो (Auto 1–3 KB)", type=["png", "jpg", "jpeg", "webp"], key="dp_auto_up")
            if up_dp is not None and HAS_PIL:
                dp_b64 = compress_dp_1_to_3kb(up_dp.getvalue())
                raw_len = len(base64.b64decode(dp_b64.split(",", 1)[1]))
                if raw_len <= MAX_DP_BYTES and st.button(f"💾 DP सेव करें ({raw_len/1024:.2f} KB)", key="save_dp_btn", type="primary"):
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET dp_b64=? WHERE id=?", (dp_b64, int(user["id"])))
                    clear_script_caches()
                    st.rerun()

        prof_ok, missing_flds = is_profile_complete_for_withdrawal(user)
        if prof_ok:
            st.success("✅ प्रोफ़ाइल पूर्ण है — निकासी (Withdraw) सक्रिय है।")
        else:
            st.warning(f"⚠️ निकासी के लिए बाकी: **{', '.join(missing_flds)}**")

        pt_pub, pt_priv = st.tabs(["✍️ पब्लिक लेखक परिचय", "🔒 प्राइवेट पता व KYC (केवल आप और एडमिन)"])
        with pt_pub:
            with st.form("pub_prof_f"):
                pen_name = st.text_input("पेन नेम / उपनाम*", value=str(rget(user, "pen_name", "") or user["name"]))
                bio = st.text_area("शॉर्ट बायो*", value=str(rget(user, "bio", "")), height=80)
                genres = st.text_input("विशेषज्ञता (Genre)", value=str(rget(user, "genres", "")))
                langs = st.text_input("मुख्य भाषाएँ", value=str(rget(user, "languages", "")))
                exp = st.text_input("लिखने का अनुभव", value=str(rget(user, "experience", "")))
                slinks = st.text_input("सोशल मीडिया लिंक", value=str(rget(user, "social_links", "")))
                if st.form_submit_button("💾 पब्लिक प्रोफ़ाइल सेव करें", type="primary", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET pen_name=?,bio=?,genres=?,languages=?,experience=?,social_links=? WHERE id=?", (pen_name.strip(), bio.strip(), genres.strip(), langs.strip(), exp.strip(), slinks.strip(), int(user["id"])))
                    clear_script_caches()
                    st.rerun()
        with pt_priv:
            cur_ph = clean_phone(rget(user, "whatsapp", ""))
            with st.form("priv_kyc_f"):
                fname = st.text_input("असली पूरा नाम*", value=str(rget(user, "full_name", "") or user["name"]))
                c1, c2 = st.columns(2)
                mob = c1.text_input("10-अंकों का मोबाइल*", value=cur_ph)
                dob = c2.text_input("जन्म तिथि / आयु*", value=str(rget(user, "dob_age", "")))
                vil = st.text_input("गाँव / मोहल्ला*", value=str(rget(user, "address_village", "")))
                c3, c4 = st.columns(2)
                cty, dist = c3.text_input("शहर / तहसील*", value=str(rget(user, "address_city", ""))), c4.text_input("ज़िला*", value=str(rget(user, "address_district", "")))
                c5, c6 = st.columns(2)
                stt, pin = c5.text_input("राज्य*", value=str(rget(user, "address_state", ""))), c6.text_input("पिन कोड (6 अंक)*", value=str(rget(user, "pincode", "")))
                upi_k = st.text_input("UPI ID*", value=str(rget(user, "upi_id", "")))
                wd_pw = st.text_input("Withdrawal Password (≥4 अक्षर)*", type="password")
                if st.form_submit_button("💾 प्राइवेट KYC सेव करें", type="primary", use_container_width=True):
                    cmob, cpin = clean_phone(mob), re.sub(r"\D", "", pin)
                    has_old_pw = bool(str(rget(user, "withdrawal_password", "")).strip())
                    if not (fname.strip() and len(cmob) == 10 and vil.strip() and cty.strip() and dist.strip() and stt.strip() and len(cpin) == 6 and "@" in upi_k):
                        st.error("⚠️ कृपया सभी KYC और पते के फ़ील्ड सही भरें।")
                    elif not has_old_pw and len(wd_pw.strip()) < 4:
                        st.error("⚠️ कम से कम 4 अक्षर का Withdrawal Password सेट करें।")
                    else:
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE whatsapp=? AND id!=?", (cmob, int(user["id"]))).fetchone():
                                st.error("❌ यह मोबाइल नंबर पहले से किसी दूसरे खाते में है।")
                            else:
                                new_pw_hash = hash_pwd(wd_pw.strip()) if len(wd_pw.strip()) >= 4 else str(user["withdrawal_password"])
                                c.execute("UPDATE sm_users SET full_name=?,whatsapp=?,dob_age=?,address_village=?,address_city=?,address_district=?,address_state=?,pincode=?,upi_id=?,withdrawal_password=? WHERE id=?", (fname.strip(), cmob, dob.strip(), vil.strip(), cty.strip(), dist.strip(), stt.strip(), cpin, upi_k.strip(), new_pw_hash, int(user["id"])))
                                c.execute("UPDATE scripts SET seller_whatsapp=? WHERE seller_id=?", (cmob, int(user["id"])))
                                clear_script_caches()
                                st.success("✅ प्राइवेट KYC सेव!")
                                st.rerun()

elif cur_pg == "wallet":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("wallet", 52)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">👛 रॉयल वॉलेट व निकासी</div><div style="font-size:0.8rem;color:#E2E8F0;">प्रति दिन 1 विड्रॉल • पूर्ण KYC अनिवार्य</div></div></div>', unsafe_allow_html=True)
    if not user:
        if st.button("🔵 Continue with Google", key="wal_g_login", type="primary", use_container_width=True):
            trigger_google_login()
    else:
        with db_session() as c:
            pend_row = c.execute("SELECT COALESCE(SUM(amount), 0) AS pamt FROM sm_withdrawals WHERE user_id=? AND status LIKE 'Pending%'", (int(user["id"]),)).fetchone()
            pend_wd_amt = int(pend_row["pamt"] or 0) if pend_row else 0
            today_wd_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM sm_withdrawals WHERE user_id=? AND (req_date=? OR created_at LIKE ?)", (int(user["id"]), today_iso(), today_str() + "%")).fetchone()["cnt"])
        st.markdown(f'<div class="sm-wallet-box"><div style="font-size:0.85rem;color:#F5B942;">नमस्ते, <b style="color:#FFF;">{html.escape(user["name"])}</b></div><div style="font-size:2.1rem;font-weight:900;color:#FFFFFF;">{fmt_wallet(user)}</div><div style="font-size:0.82rem;color:#D4AF37;">Pending: ₹{pend_wd_amt} • आज विड्रॉल: {today_wd_cnt}/1</div></div>', unsafe_allow_html=True)
        wt1, wt2, wt3, wt4 = st.tabs(["➕ Add Money", "💸 Withdraw (UPI)", "📜 Passbook", "🔗 Link Old Account"])
        with wt1:
            amt_add = st.number_input("Wallet में ₹ जोड़ें", 10, 50000, 100, 50)
            qrb, _ = make_qr_cached(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}")
            if qrb:
                st.image(qrb, width=160)
            render_direct_upi_button(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}", f"topup_{user['id']}")
            with st.form("add_m_f", clear_on_submit=True):
                utr_t = st.text_input("12-अंकों का UTR*")
                ss_top = st.file_uploader("पेमेंट स्क्रीनशॉट (वैकल्पिक — Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key="top_ss_up")
                if st.form_submit_button("✅ Top-up सबमिट करें", type="primary"):
                    if not re.match(r"^\d{12}$", utr_t.strip()):
                        st.error("⚠️ सही 12-अंकों का UTR डालें।")
                    else:
                        ss_b64 = compress_screenshot_b64(ss_top.getvalue(), MAX_SCREENSHOT_BYTES) if (ss_top is not None and HAS_PIL) else ""
                        with db_session() as c:
                            c.execute("INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,screenshot_b64,created_at) VALUES (?,?,?,'topup',?,?,?,?)", (user["id"], user["name"], user["whatsapp"], int(amt_add), utr_t.strip(), ss_b64, now_str()))
                        st.success("✅ Top-up अनुरोध भेजा गया!")
        with wt2:
            prof_ok, missing_flds = is_profile_complete_for_withdrawal(user)
            bal_now = int(user["wallet_balance"] or 0)
            if not prof_ok:
                st.error(f"🚫 **निकासी लॉक है!** पहले प्रोफ़ाइल पूरी करें: **{', '.join(missing_flds)}**")
                if st.button("👤 प्रोफ़ाइल पूरी करें ➡️", key="wal_go_prof", type="primary", use_container_width=True):
                    go_page_cb("profile")
                    st.rerun()
            elif today_wd_cnt >= 1:
                st.warning("⏳ आप आज की 1 विड्रॉल रिक्वेस्ट लगा चुके हैं।")
            elif bal_now < MIN_WITHDRAW_AMT:
                st.error(f"⚠️ न्यूनतम विड्रॉल ₹{MIN_WITHDRAW_AMT} है।")
            else:
                with st.form("wd_f", clear_on_submit=True):
                    w_amt = st.number_input("राशि (₹)*", MIN_WITHDRAW_AMT, bal_now, MIN_WITHDRAW_AMT, 10)
                    w_pwd_check = st.text_input("Withdrawal Password*", type="password")
                    if st.form_submit_button("💸 Withdraw रिक्वेस्ट सबमिट करें", type="primary", use_container_width=True):
                        if not verify_pwd(w_pwd_check.strip(), user["withdrawal_password"]):
                            st.error("❌ गलत विड्रॉल पासवर्ड")
                        else:
                            with db_session() as c:
                                day_chk = int(c.execute("SELECT COUNT(*) AS cnt FROM sm_withdrawals WHERE user_id=? AND (req_date=? OR created_at LIKE ?)", (int(user["id"]), today_iso(), today_str() + "%")).fetchone()["cnt"])
                                if day_chk == 0 and c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (int(w_amt), int(user["id"]), int(w_amt))).rowcount == 1:
                                    c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,created_at) VALUES (?,?,?,?,?,?,'Pending (Up to 24 hours)',?,?)", (int(user["id"]), rget(user, "full_name", "") or user["name"], user["email"], user["whatsapp"], user["upi_id"], int(w_amt), today_iso(), now_str()))
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -int(w_amt), f"Withdrawal Pending ({user['upi_id']})", now_str()))
                                    st.success("✅ विड्रॉल रिक्वेस्ट दर्ज!")
                                    st.rerun()
        with wt3:
            with db_session() as c:
                ldg = c.execute("SELECT * FROM wallet_ledger WHERE user_id=? ORDER BY id DESC LIMIT 20", (user["id"],)).fetchall()
            for x in ldg:
                st.write(f"• `{x['tx_type'].upper()}` **₹{x['amount']}** — {x['note']} ({x['created_at']})")
        with wt4:
            with st.form("merge_old_f", clear_on_submit=True):
                old_ph, old_pw = st.text_input("पुराना 10-अंकों का WhatsApp*"), st.text_input("पुराना पासवर्ड*", type="password")
                if st.form_submit_button("🔗 पुराना अकाउंट लिंक करें", type="primary"):
                    cw = clean_phone(old_ph)
                    with db_session() as c:
                        old_u = c.execute("SELECT * FROM sm_users WHERE whatsapp=? AND id!=?", (cw, int(user["id"]))).fetchone()
                        if not old_u or not verify_pwd(old_pw, old_u["password_hash"]):
                            st.error("❌ गलत विवरण।")
                        else:
                            old_bal = int(old_u["wallet_balance"] or 0)
                            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (old_bal, int(user["id"])))
                            c.execute("UPDATE sm_users SET wallet_balance=0 WHERE id=?", (int(old_u["id"]),))
                            c.execute("UPDATE scripts SET seller_id=?, seller_whatsapp=? WHERE seller_id=?", (int(user["id"]), user["whatsapp"], int(old_u["id"])))
                            c.execute("UPDATE orders SET seller_id=? WHERE seller_id=?", (int(user["id"]), int(old_u["id"])))
                            c.execute("UPDATE orders SET buyer_id=? WHERE buyer_id=?", (int(user["id"]), int(old_u["id"])))
                            clear_script_caches()
                            st.success(f"✅ मर्ज सफल! ₹{old_bal} जुड़े।")
                            st.rerun()