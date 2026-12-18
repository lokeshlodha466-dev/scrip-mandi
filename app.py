import hashlib, html, os, re, secrets, time, urllib.parse
from datetime import timedelta, timezone
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="SCRIPT MANDI - Script & eBook Marketplace", page_icon="👑", layout="centered", initial_sidebar_state="auto")

from sm_backend import (
    APP_CSS, CHARS_PER_PAGE, COMM_RATE, CookieController, HAS_COOKIE, HAS_DOCX, HAS_PIL,
    HIDE_STREAMLIT_CHROME_CSS, MAX_CONTENT_WORDS, MAX_COVER_BYTES, MAX_DAILY_POSTS,
    MAX_DOCX_BYTES, MAX_MONTHLY_EDITS, MAX_SCREENSHOT_BYTES, MENU_CATEGORIES, PAGE_READ_SECONDS,
    SCRIPT_SUBCATS, SUBJECTS, activate_user_subscription, apply_referral_code_to_user,
    approve_order_db, calculate_discounted_price, check_copyright_and_quality, clean_phone,
    cleanup_old_refunded_orders, clear_script_caches, compress_cover_b64,
    compress_screenshot_b64, credit_page_read_earning, cur_month_str, db_insert, db_session,
    delete_user_script, extract_docx_text, fmt_wallet, generate_monthly_payouts,
    get_approved_scripts_cached, get_author_info_cached, get_or_create_google_user,
    get_per_page_rate, get_script_by_id_cached, get_set, get_sub_price, get_user_notifications,
    has_active_sub, init_db, invalidate_user_cache, is_item_owner, is_utr_used_anywhere,
    is_valid_utr, make_qr_cached, normalize_cat_match, now_str, render_cover,
    render_direct_upi_button, render_header_logo_html, render_login_with_consent,
    render_policies_footer, render_user_refund_notice, render_yt_list_card, rget, rzp_check,
    rzp_link, save_order_proof_row, show_upload_popup, split_content_pages, svg_img_tag,
    today_str, verify_auth_token,
)
from sm_pages import render_extra_pages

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
            time.sleep(0.3)
        except Exception:
            pass

def remove_cookie_val(name: str):
    if cookie_ctrl:
        try:
            cookie_ctrl.remove(name)
            time.sleep(0.3)
        except Exception:
            pass

for k, v in {
    "current_page": "home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None, "wal_confirm_id": None,
    "sub_wal_confirm": False, "menu_cat": "सभी आइटम", "home_sort": "नई पोस्ट",
    "rejecting_sid": None, "home_edit_sid": None, "lib_edit_sid": None, "adm_edit_sid": None,
    "sub_page_idx": 0, "read_timer_key": "", "read_timer_start": 0.0, "read_feedback": "",
    "guest_order_phones": {}, "pending_ref_code": "", "_mpay_checked": False, "show_share_box": False,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin":
    st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin":
        st.session_state.is_admin = True

if not (show_admin_tab or st.session_state.is_admin):
    st.markdown(HIDE_STREAMLIT_CHROME_CSS, unsafe_allow_html=True)

cleanup_old_refunded_orders()
if not st.session_state._mpay_checked:
    generate_monthly_payouts(force_run=False)
    st.session_state._mpay_checked = True

url_ref = str(st.query_params.get("ref", "")).strip().upper()
if url_ref and not st.session_state.pending_ref_code:
    st.session_state.pending_ref_code = url_ref

def go_page_cb(page_name: str):
    st.session_state.current_page = page_name
    st.session_state.show_share_box = False
    for rk in ("open_id", "author_id", "wal_confirm_id", "home_edit_sid", "lib_edit_sid", "adm_edit_sid"):
        st.session_state[rk] = None
    st.session_state.sub_wal_confirm = False

def go_cat_cb(cat_val: str):
    st.session_state.menu_cat = cat_val
    go_page_cb("home")

def go_book_cb(sid: int):
    st.session_state.current_page = "book_view"
    st.session_state.open_id = int(sid)
    st.session_state.show_share_box = False
    st.session_state.wal_confirm_id = None
    st.session_state.sub_page_idx = 0
    st.session_state.read_timer_key = ""
    st.session_state.read_feedback = ""

def go_author_cb(aid: int):
    st.session_state.current_page = "author_profile"
    st.session_state.author_id = int(aid)
    st.session_state.show_share_box = False
    st.session_state.open_id = None
    st.session_state.wal_confirm_id = None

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
HAS_RZP = bool(RZP_ID and RZP_SEC)
SUB_PRICE, PER_PAGE_RATE, cur_pg = get_sub_price(), get_per_page_rate(), st.session_state.current_page

def _share_inner():
    host_hdr = ""
    try:
        host_hdr = str(st.context.headers.get("Host", "") or "").strip()
    except Exception:
        host_hdr = ""
    base_url = f"https://{host_hdr}" if host_hdr else ""
    ref_code = str(rget(user, "referral_code", "") or "").strip() if user else ""
    share_url = f"{base_url}/?ref={ref_code}" if (base_url and ref_code) else (base_url or (f"?ref={ref_code}" if ref_code else "https://streamlit.app"))
    msg = f"🎬 Script Mandi पर हिंदी स्क्रिप्ट्स और ई-बुक्स पढ़ें व कमाएं! {('मेरा रेफ़रल कोड: ' + ref_code + ' (पहली 2 डील पर 20% छूट) ') if ref_code else ''}यहाँ देखें: {share_url}"
    wa_link = f"https://wa.me/?text={urllib.parse.quote(msg)}"
    tg_link = f"https://t.me/share/url?url={urllib.parse.quote(share_url)}&text={urllib.parse.quote(msg)}"
    if ref_code:
        st.success(f"🎁 आपका रेफ़रल कोड: **{ref_code}**")
    st.code(share_url, language=None)
    sc1, sc2 = st.columns(2)
    sc1.link_button("📲 WhatsApp शेयर", wa_link, type="primary", use_container_width=True)
    sc2.link_button("✈️ Telegram शेयर", tg_link, type="secondary", use_container_width=True)
    if st.button("✖️ बंद करें", key="cls_share_btn", use_container_width=True):
        st.session_state.show_share_box = False
        st.rerun()

def render_live_edit_form(item_row: dict, key_pfx: str, state_key: str, is_admin_mode: bool = False):
    sid = int(item_row["id"])
    cur_m = cur_month_str()
    m_used = int(item_row.get("monthly_edits") or 0) if item_row.get("edit_month") == cur_m else 0
    with st.container(border=True):
        st.markdown(f"#### ✏️ पोस्ट एडिट करें (#{sid})")
        if not is_admin_mode:
            st.caption(f"इस महीने उपयोग एडिट: **{m_used}/{MAX_MONTHLY_EDITS}** | ⚠️ टाइटल, कैटेगरी या टेक्स्ट बदलने पर पोस्ट दोबारा Pending में जाएगी।")
        if not is_admin_mode and m_used >= MAX_MONTHLY_EDITS:
            st.error(f"🚫 आप इस पोस्ट को इस महीने अधिकतम {MAX_MONTHLY_EDITS} बार एडिट कर चुके हैं।")
            if st.button("✖️ बंद करें", key=f"{key_pfx}_edcls_{sid}", type="secondary"):
                st.session_state[state_key] = None
                st.rerun()
            return
        with st.form(f"{key_pfx}_edform_{sid}"):
            it_idx = 0 if item_row.get("item_type") == "eBook" else 1
            new_it = st.radio("प्रकार*", ["eBook", "Script"], index=it_idx, horizontal=True)
            old_sc = str(item_row.get("sub_category") or "")
            new_sc = st.selectbox("स्क्रिप्ट उप-श्रेणी*", SCRIPT_SUBCATS, index=(SCRIPT_SUBCATS.index(old_sc) if old_sc in SCRIPT_SUBCATS else 0)) if new_it == "Script" else ""
            old_sub = str(item_row.get("subject") or SUBJECTS[0])
            c1, c2 = st.columns(2)
            new_sub = c1.selectbox("विषय / Subject*", SUBJECTS, index=(SUBJECTS.index(old_sub) if old_sub in SUBJECTS else 0))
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
            if not (new_title.strip() and new_prev.strip() and len(new_full.strip()) >= 30):
                st.error("⚠️ सही टाइटल, विवरण और कम से कम 30 अक्षरों का कंटेंट भरें।")
            elif len(new_full.split()) > MAX_CONTENT_WORDS:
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
                with db_session() as c:
                    c.execute("UPDATE scripts SET item_type=?,sub_category=?,subject=?,category=?,title=?,price=?,preview=?,full_content=?,content_hash=?,is_enrolled_sub=?,status=?,edit_month=?,monthly_edits=? WHERE id=?",
                              (new_it, str(new_sc or ""), new_sub, new_sub, new_title.strip(), int(new_pr), new_prev.strip(), new_full.strip(), new_hash, 1 if new_enr else 0, new_status, cur_m, (m_used if is_admin_mode else m_used + 1), sid))
                clear_script_caches()
                st.session_state[state_key] = None
                st.toast("⏳ मुख्य बदलाव हुए — पोस्ट दोबारा Pending में भेजी गई!" if new_status == "pending" else "✅ पोस्ट अपडेट हो गई!")
                st.rerun()

# GOOGLE AI STUDIO LEFT SLIDE-OUT SIDEBAR
with st.sidebar:
    st.markdown(render_header_logo_html("Marketplace"), unsafe_allow_html=True)
    st.markdown('<div class="sb-sec-lbl">EXPLORE</div>', unsafe_allow_html=True)
    for icon_cat, cat_name in [
        ("🏠", "सभी आइटम"), ("📘", "सभी ई-बुक्स"), ("🎬", "सभी स्क्रिप्ट्स"),
        ("🎥", "वीडियो स्क्रिप्ट"), ("🎙️", "ऑडियो स्क्रिप्ट"), ("🎭", "माइक्रो-ड्रामा"),
        ("▶️", "यूट्यूब वीडियो"), ("📱", "रील्स व शॉर्ट्स"),
    ]:
        is_act = (cur_pg == "home" and st.session_state.menu_cat == cat_name)
        st.button(f"{icon_cat}  {cat_name}", key=f"sb_c_{cat_name}", on_click=go_cat_cb, args=(cat_name,), type=("primary" if is_act else "secondary"), use_container_width=True)

    st.markdown('<div class="sb-sec-lbl">BUILD</div>', unsafe_allow_html=True)
    st.button("＋  नई पोस्ट (Create)", key="sb_b_crt", on_click=go_page_cb, args=("create",), type=("primary" if cur_pg == "create" else "secondary"), use_container_width=True)
    st.button("📚  मेरी Library", key="sb_b_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg == "library" else "secondary"), use_container_width=True)
    st.button("📊  Reports", key="sb_b_rep", on_click=go_page_cb, args=("reports",), type=("primary" if cur_pg == "reports" else "secondary"), use_container_width=True)

    st.markdown('<div class="sb-sec-lbl">MANAGE</div>', unsafe_allow_html=True)
    st.button("👛  Wallet व 1 तारीख पेआउट", key="sb_m_wal", on_click=go_page_cb, args=("wallet",), type=("primary" if cur_pg == "wallet" else "secondary"), use_container_width=True)
    st.button("🎁  Refer & Earn", key="sb_m_ref", on_click=go_page_cb, args=("refer",), type=("primary" if cur_pg == "refer" else "secondary"), use_container_width=True)
    st.button("👤  My Profile (DP)", key="sb_m_pro", on_click=go_page_cb, args=("profile",), type=("primary" if cur_pg == "profile" else "secondary"), use_container_width=True)
    st.button("📣  Follow Us", key="sb_m_fol", on_click=go_page_cb, args=("follow",), type=("primary" if cur_pg == "follow" else "secondary"), use_container_width=True)
    if show_admin_tab:
        st.button("🛡️  Admin Panel", key="sb_m_adm", on_click=go_page_cb, args=("admin",), type=("primary" if cur_pg == "admin" else "secondary"), use_container_width=True)

    st.markdown(f'<div class="sb-promo-card"><div style="font-size:0.86rem;font-weight:800;color:#1F1F1F;">👑 Unlock Royal Plan</div><div style="font-size:0.75rem;color:#5F6368;margin-top:2px;">₹{SUB_PRICE}/माह में सभी Subscription Free रचनाएँ पढ़ें</div></div>', unsafe_allow_html=True)
    st.button(f"👑 Subscription Plan (₹{SUB_PRICE})", key="sb_sub_btn", on_click=go_page_cb, args=("subscription",), type=("primary" if cur_pg == "subscription" else "secondary"), use_container_width=True)

    st.divider()
    ic1, ic2, ic3, ic4 = st.columns(4)
    ic1.button("🔔", key="sb_ico_bell", on_click=go_page_cb, args=("notifications",), help="Notifications", use_container_width=True)
    ic2.button("⚙️", key="sb_ico_set", on_click=go_page_cb, args=("profile",), help="Profile Settings", use_container_width=True)
    ic3.button("🔍", key="sb_ico_srch", on_click=go_page_cb, args=("home",), help="Search Home", use_container_width=True)
    ic4.button("🔑", key="sb_ico_key", on_click=go_page_cb, args=("refer",), help="Refer & Earn", use_container_width=True)

    if user:
        dp_s = str(rget(user, "dp_b64", "") or "")
        dp_tag = f'<img src="{html.escape(dp_s, quote=True)}" style="width:32px;height:32px;border-radius:50%;object-fit:cover;border:1.5px solid #D97706;">' if dp_s.startswith("data:image/") else svg_img_tag("profile", 30)
        sub_on, _ = has_active_sub(user)
        st.markdown(f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;">{dp_tag}<span style="flex:1;font-size:0.82rem;font-weight:700;color:#1F1F1F;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{html.escape(str(rget(user, "pen_name", "") or user["name"]))}</span><span style="background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;border-radius:12px;padding:2px 8px;font-size:0.72rem;font-weight:700;">{"👑 PRO" if sub_on else fmt_wallet(user)}</span></div>', unsafe_allow_html=True)
        if st.button("🚪 Logout", key="sb_logout", type="secondary", use_container_width=True):
            st.logout()
    else:
        render_login_with_consent("sb_auth", "🔵 Login / Register")

# BOOK_VIEW
if cur_pg == "book_view" and st.session_state.open_id:
    sid = int(st.session_state.open_id)
    item = get_script_by_id_cached(sid)
    b1, b2 = st.columns(2)
    b1.button("⬅️ वापस Home पर जाएं", key=f"bv_back_home_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
    if item:
        b2.button("👤 लेखक प्रोफाइल", key=f"bv_back_auth_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)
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
            st.success(f"🎁 {disc_info['note']} (**₹{disc_info['discount_amt']}** की बचत)")
        else:
            st.markdown(f"## {item['title']} — ₹{orig_price}")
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
                st.session_state.read_timer_key, st.session_state.read_timer_start = tkey, time.time()
            rem_sec = max(0, PAGE_READ_SECONDS - max(0, int(time.time() - float(st.session_state.read_timer_start))))
            st.success(f"👑 **Subscription Active** ({sub_exp_lbl}) — **पेज {pidx + 1} / {total_p}**")
            components.html(f"""<div style="background:#FFFBEB;border:1.5px solid #F59E0B;border-radius:10px;padding:8px 12px;color:#92400E;font-family:sans-serif;font-weight:700;font-size:14px;display:flex;justify-content:space-between;align-items:center;"><span>⏱️ 3-मिनट रीडिंग (₹{PER_PAGE_RATE:.2f}/पेज)</span><span id="sm_cd" style="color:#FFFFFF;background:#1A73E8;padding:3px 9px;border-radius:8px;"></span></div><script>(function(){{var r={rem_sec},el=document.getElementById("sm_cd");function u(){{if(r<=0){{el.innerHTML="✅ 3 मिनट पूरे!";el.style.background="#047857";return;}}var m=Math.floor(r/60),s=r%60;el.innerHTML=(m<10?"0":"")+m+":"+(s<10?"0":"")+s;r--;setTimeout(u,1000);}}u();}})();</script>""", height=52)
            if st.session_state.read_feedback:
                st.info(st.session_state.read_feedback)
                st.session_state.read_feedback = ""
            st.markdown(f"<div class='sm-reader-box'>{html.escape(pages[pidx])}</div>", unsafe_allow_html=True)
            rc1, rc2, rc3 = st.columns([1, 1.4, 1])
            if rc1.button("⬅️ पिछला", key=f"sr_prev_{sid}_{pidx}", disabled=(pidx == 0), use_container_width=True):
                st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx - 1, ""
                st.rerun()
            if rc2.button("✅ 3 मिनट वेरिफाई करें", key=f"sr_claim_{sid}_{pidx}", type="primary", use_container_width=True):
                ok_r, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, int(time.time() - float(st.session_state.read_timer_start)), PER_PAGE_RATE)
                st.session_state.read_feedback = msg_r
                if ok_r and pidx + 1 < total_p:
                    st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx + 1, ""
                st.rerun()
            if rc3.button("अगला ➡️", key=f"sr_next_{sid}_{pidx}", disabled=(pidx >= total_p - 1), use_container_width=True):
                now_el = int(time.time() - float(st.session_state.read_timer_start))
                if now_el >= PAGE_READ_SECONDS:
                    _, st.session_state.read_feedback = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, now_el, PER_PAGE_RATE)
                else:
                    st.session_state.read_feedback = f"⏭️ 3 मिनट से पहले पेज बदला गया ({now_el}s)।"
                st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx + 1, ""
                st.rerun()
        else:
            if is_enrolled:
                st.button(f"👑 ₹{SUB_PRICE} Subscription प्लान से मुफ्त पढ़ें", key=f"bv_gosub_{sid}", on_click=go_page_cb, args=("subscription",), type="primary", use_container_width=True)
            pay_tab_lbl = "💳 Razorpay पेमेंट" if HAS_RZP else "🏦 डायरेक्ट UPI / PhonePe पेमेंट"
            pt1, pt2 = st.tabs(["👛 Pay from Wallet", pay_tab_lbl])
            with pt1:
                if not user:
                    render_login_with_consent(f"pay_{sid}")
                else:
                    w_bal = int(user["wallet_balance"] or 0)
                    st.write(f"वॉलेट बैलेंस: **{fmt_wallet(user)}** | देय राशि: **₹{pay_price}**")
                    if w_bal < pay_price:
                        st.error("Insufficient Balance!")
                    elif st.session_state.wal_confirm_id != sid:
                        if st.button(f"👛 ₹{pay_price} वॉलेट से खरीदें", key=f"wal_ask_{sid}", type="primary", use_container_width=True):
                            st.session_state.wal_confirm_id = sid
                            st.rerun()
                    else:
                        wc1, wc2 = st.columns(2)
                        if wc1.button("Confirm Purchase", key=f"wal_yes_{sid}", type="primary", use_container_width=True):
                            admin_cut = int(round(pay_price * SAVED_COMM_RATE / 100.0))
                            earn = int(pay_price - admin_cut)
                            with db_session() as c:
                                if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (pay_price, user["id"], pay_price)).rowcount == 1:
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -pay_price, f"Bought #{sid}", now_str()))
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,?,?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", pay_price, orig_price, disc_info["discount_amt"], SAVED_COMM_RATE, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], now_str()))
                                    approve_order_db(oid)
                                    st.session_state.unlocked[sid] = user["name"]
                            st.session_state.wal_confirm_id = None
                            st.rerun()
                        if wc2.button("❌ रद्द करें", key=f"wal_no_{sid}", type="secondary", use_container_width=True):
                            st.session_state.wal_confirm_id = None
                            st.rerun()
            with pt2:
                def_ph = user["whatsapp"] if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                if HAS_RZP:
                    st.markdown("#### 💳 सुरक्षित Razorpay पेमेंट (तुरंत अनलॉक)")
                    with st.form(f"rzp_b_f_{sid}"):
                        rn = st.text_input("नाम*", value=(user["name"] if user else ""), key=f"rzp_n_{sid}")
                        rw = st.text_input("10 अंकों का WhatsApp*", value=def_ph, key=f"rzp_w_{sid}")
                        if st.form_submit_button(f"💳 Razorpay से ₹{pay_price} पेमेंट करें", type="primary", use_container_width=True):
                            cw = clean_phone(rw)
                            if not (rn.strip() and len(cw) == 10):
                                st.error("⚠️ सही नाम और 10 अंकों का WhatsApp नंबर डालें।")
                            else:
                                admin_cut = int(round(pay_price * SAVED_COMM_RATE / 100.0))
                                earn = int(pay_price - admin_cut)
                                with db_session() as c:
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,?,?,?,?,?,'pending',?)",
                                                    (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", pay_price, orig_price, disc_info["discount_amt"], SAVED_COMM_RATE, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], now_str()))
                                ok, ld = rzp_link(pay_price, item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                if ok and ld.get("short_url"):
                                    with db_session() as c:
                                        c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (ld["id"], oid))
                                    st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                else:
                                    st.error(f"Razorpay त्रुटि: {ld}")
                    if st.session_state.get("rzp_wait"):
                        roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary", use_container_width=True)
                        if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                            okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                            if okc and fd.get("status") == "paid":
                                approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                st.session_state.unlocked[sid] = rbn
                                st.session_state.pop("rzp_wait", None)
                                st.rerun()
                            else:
                                st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
                else:
                    check_ph = clean_phone(def_ph) or clean_phone(st.session_state.get("guest_order_phones", {}).get(sid, ""))
                    with db_session() as c:
                        existing_ord = c.execute("SELECT id, payment_status FROM orders WHERE script_id=? AND (buyer_id=? OR buyer_whatsapp=?) AND payment_status IN ('pending','approved') ORDER BY id DESC LIMIT 1", (sid, int(user["id"]) if user else -1, check_ph or "NONE")).fetchone()
                    if existing_ord:
                        st.info(f"आपका ऑर्डर पहले से सबमिट है (Status: {str(existing_ord['payment_status']).upper()})।")
                    else:
                        qrb, _ = make_qr_cached(ADM_UPI, pay_price, f"SM_{sid}")
                        c1, c2 = st.columns([1, 1.6])
                        if qrb:
                            c1.image(qrb, width=170)
                        c1.markdown(f"**UPI:** `{ADM_UPI}`")
                        with c1:
                            render_direct_upi_button(ADM_UPI, pay_price, f"SM_{sid}", f"book_{sid}")
                        with c2.form(f"upi_buy_f_{sid}", clear_on_submit=True):
                            bn, bw = st.text_input("नाम*", value=(user["name"] if user else "")), st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                            b_ref_ph, bu = st.text_input("रिफंड PhonePe / UPI*", value=def_ph), st.text_input("12 अंकों का UTR*", placeholder="असली 12 अंकों का UTR लिखें")
                            up_ss = st.file_uploader("पेमेंट स्क्रीनशॉट (Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"ord_ss_{sid}")
                            if st.form_submit_button("✅ पेमेंट प्रूफ सबमिट करें", type="primary"):
                                cw, ref_raw = clean_phone(bw), b_ref_ph.strip()
                                ref_save = ref_raw if "@" in ref_raw else (clean_phone(ref_raw) or "")
                                ok_u, res_u = is_valid_utr(bu)
                                if not (bn.strip() and len(cw) == 10 and ref_save):
                                    st.error("⚠️ सही नाम, 10 अंकों का WhatsApp और रिफंड नंबर/UPI डालें।")
                                elif not ok_u:
                                    st.error(res_u)
                                else:
                                    ss_b64 = compress_screenshot_b64(up_ss.getvalue(), MAX_SCREENSHOT_BYTES) if (up_ss is not None and HAS_PIL) else ""
                                    admin_cut = int(round(pay_price * SAVED_COMM_RATE / 100.0))
                                    earn = int(pay_price - admin_cut)
                                    try:
                                        with db_session() as c:
                                            if is_utr_used_anywhere(c, res_u):
                                                st.error("❌ यह UTR नंबर पूरे डेटाबेस में पहले ही इस्तेमाल हो चुका है।")
                                            else:
                                                oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,refund_phone,refund_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,?,?,?,?,'pending',?,'none',?,?)",
                                                                (sid, item["title"], item["item_type"], int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, res_u, pay_price, orig_price, disc_info["discount_amt"], SAVED_COMM_RATE, admin_cut, admin_cut, earn, disc_info["referrer_id"], disc_info["ref_comm_amt"], ref_save, ss_b64, now_str()))
                                                save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="UPI order submitted")
                                                st.session_state.guest_order_phones[sid] = cw
                                                invalidate_user_cache()
                                                st.rerun()
                                    except Exception as e:
                                        st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।" if ("unique" in str(e).lower() or "duplicate" in str(e).lower()) else f"❌ त्रुटि: {e}")

                uc_ph, uc_cd = st.text_input("10 अंकों का मोबाइल (अनलॉक / स्टेटस):", value=def_ph, key=f"uc_ph_{sid}"), st.text_input("अनलॉक कोड:", placeholder="SM-XXXXXX", key=f"uc_cd_{sid}")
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
                        st.info("⏳ ऑर्डर Pending है।")
                    else:
                        st.error("❌ मोबाइल या कोड गलत है।")
                if ub2.button("📋 पेमेंट / रिफंड स्टेटस", key=f"st_chk_btn_{sid}", type="secondary", use_container_width=True):
                    cph = clean_phone(uc_ph)
                    with db_session() as c:
                        ord_rows = c.execute("SELECT * FROM orders WHERE script_id=? AND buyer_whatsapp=? ORDER BY id DESC LIMIT 3", (sid, cph)).fetchall()
                    for oo in ord_rows:
                        st.markdown(f"**ऑर्डर #{oo['id']}** (₹{oo['amount']} | UTR: `{oo['utr_number']}`)")
                        if oo["payment_status"] == "approved":
                            st.success(f"✅ अप्रूव्ड! कोड: `{oo['unlock_code']}`")
                        elif oo["payment_status"] == "rejected":
                            render_user_refund_notice(oo)
                        else:
                            st.info("⏳ Pending")
    render_policies_footer()
    st.stop()

# GOOGLE AI STUDIO TOP BAR (BRAND | ＋ | 📤 SHARE | 🔔 BELL | WALLET)
page_titles = {"home": "Explore", "create": "Create New", "library": "Library", "reports": "Reports", "wallet": "Wallet & Login", "refer": "Refer & Earn", "profile": "Profile", "follow": "Follow Us", "subscription": "Royal Plan", "notifications": "Notifications", "admin": "Admin"}
th1, th2, th3, th4, th5 = st.columns([1.65, 0.42, 0.45, 0.5, 1.1])
th1.markdown(render_header_logo_html(page_titles.get(cur_pg, "Marketplace")), unsafe_allow_html=True)
if th2.button("＋", key="top_crt_btn", help="नई पोस्ट डालें", use_container_width=True):
    go_page_cb("create")
    st.rerun()
if th3.button("📤", key="top_share_btn", help="ऐप शेयर करें", use_container_width=True):
    st.session_state.show_share_box = not st.session_state.show_share_box
    st.rerun()
notif_cnt = get_user_notifications(user)[1] if user else 0
if th4.button(f"🔔{notif_cnt if notif_cnt > 0 else ''}", key="top_bell_btn", help="नोटिफ़िकेशन देखें", use_container_width=True):
    go_page_cb("notifications")
    st.rerun()
if user:
    disp_name = str(rget(user, "pen_name", "") or user["name"]).split()[0][:8]
    if th5.button(f"{fmt_wallet(user)} • {disp_name}", key="top_wal_btn", use_container_width=True):
        go_page_cb("wallet")
        st.rerun()
else:
    if th5.button("🔵 Login", key="top_wal_btn", use_container_width=True):
        go_page_cb("wallet")
        st.rerun()

if st.session_state.show_share_box:
    with st.container(border=True):
        st.markdown("#### 📤 Script Mandi को दोस्तों के साथ शेयर करें")
        _share_inner()

# MAIN PAGES
if cur_pg == "home":
    sc1, sc2 = st.columns([2.3, 1])
    qf = sc1.text_input("🔍 खोजें...", placeholder="टाइटल, लेखक, वीडियो स्क्रिप्ट या विषय लिखें...", label_visibility="collapsed", key="home_search_q")
    sort_opts = ["नई पोस्ट", "कम कीमत", "ज़्यादा कीमत"]
    sel_sort = sc2.selectbox("क्रम", sort_opts, index=(sort_opts.index(st.session_state.home_sort) if st.session_state.home_sort in sort_opts else 0), label_visibility="collapsed", key="home_sort_sel")
    if sel_sort != st.session_state.home_sort:
        st.session_state.home_sort = sel_sort
        st.rerun()
    if st.session_state.menu_cat != "सभी आइटम":
        fc1, fc2 = st.columns([2.4, 1])
        fc1.caption(f"फ़िल्टर: **{st.session_state.menu_cat}** (बाएँ » से बदलें)")
        if fc2.button("✖️ सभी दिखाएं", key="reset_home_flt", type="secondary", use_container_width=True):
            st.session_state.menu_cat = "सभी आइटम"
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
                if st.button("🗑️ यह पोस्ट डिलीट करें", key=f"hdel_{rid}", type="secondary", use_container_width=True):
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
    dp_html = f'<img src="{html.escape(dp_src, quote=True)}" style="width:68px;height:68px;border-radius:50%;object-fit:cover;border:2px solid #D97706;">' if dp_src.startswith("data:image/") else svg_img_tag("profile", 64)
    st.markdown(f'<div class="sm-author-box"><div style="display:flex;align-items:center;gap:14px;">{dp_html}<div><div style="font-size:0.78rem;color:#B45309;font-weight:700;">✍️ पब्लिक लेखक प्रोफाइल</div><div style="font-size:1.45rem;font-weight:800;color:#1F1F1F;">{html.escape(disp_auth)}</div><div style="font-size:0.84rem;color:#5F6368;">📚 प्रकाशित: <b>{len(a_items)}</b> • 🔥 बिक्री: <b>{sum(int(x["unlocks_count"] or 0) for x in a_items)}</b></div></div></div>' + (f'<div style="margin-top:0.7rem;font-size:0.88rem;color:#1F1F1F;">{html.escape(str(prof.get("bio") or ""))}</div>' if prof.get("bio") else "") + (f'<div style="margin-top:0.45rem;font-size:0.8rem;color:#B45309;">🎭 {html.escape(str(prof.get("genres") or "-"))} | 🗣️ {html.escape(str(prof.get("languages") or "-"))} | ⏳ {html.escape(str(prof.get("experience") or "-"))}</div>' if any(prof.get(x) for x in ("genres", "languages", "experience")) else "") + "</div>", unsafe_allow_html=True)
    for r in a_items:
        rid = int(r["id"])
        render_yt_list_card(r)
        st.button("पढ़ें / खरीदें ➡️", key=f"cardact_abuy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)

elif cur_pg == "subscription":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("crown", 54)}<div><div style="font-size:1.3rem;font-weight:800;color:#1F1F1F;">👑 Royal Subscription Plan</div><div style="font-size:0.85rem;color:#5F6368;">केवल <b>₹{SUB_PRICE}/माह</b> में सभी Subscription Free रचनाएँ पढ़ें</div></div></div>', unsafe_allow_html=True)
    if not user:
        render_login_with_consent("sub")
    else:
        sub_on, exp_lbl = has_active_sub(user)
        if sub_on:
            st.success(f"✅ सक्रिय! वैधता: **{exp_lbl}** तक।")
        sub_tab_lbl = "💳 Razorpay पेमेंट" if HAS_RZP else f"🏦 UPI / PhonePe (₹{SUB_PRICE})"
        st1, st2 = st.tabs([f"👛 Wallet से ₹{SUB_PRICE}", sub_tab_lbl])
        with st1:
            if int(user["wallet_balance"] or 0) < SUB_PRICE:
                st.error("वॉलेट में पर्याप्त बैलेंस नहीं है।")
            elif st.button(f"👑 ₹{SUB_PRICE} वॉलेट से सब्सक्रिप्शन लें", key="sub_w_ask", type="primary", use_container_width=True):
                with db_session() as c:
                    if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (SUB_PRICE, int(user["id"]), SUB_PRICE)).rowcount == 1:
                        activate_user_subscription(c, int(user["id"]), 30)
                        c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at,approved_at) VALUES (?,?,?,?,'wallet',?,'approved',30,?,?)", (int(user["id"]), user["name"], user["whatsapp"], SUB_PRICE, f"SUBWAL-{secrets.token_hex(5).upper()}", now_str(), now_str()))
                        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -SUB_PRICE, "30-Day Subscription Plan", now_str()))
                st.rerun()
        with st2:
            def_ph = user["whatsapp"] if not str(user["whatsapp"]).startswith("g_") else ""
            if HAS_RZP:
                with st.form("rzp_sub_f"):
                    s_ph = st.text_input("10 अंकों का WhatsApp*", value=def_ph)
                    if st.form_submit_button(f"💳 Razorpay से ₹{SUB_PRICE} सब्सक्रिप्शन लें", type="primary", use_container_width=True):
                        cw = clean_phone(s_ph)
                        if len(cw) != 10:
                            st.error("⚠️ सही 10 अंकों का मोबाइल नंबर डालें।")
                        else:
                            with db_session() as c:
                                so_id = db_insert(c, "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at) VALUES (?,?,?,?,'razorpay',?,'pending',30,?)", (int(user["id"]), user["name"], cw, SUB_PRICE, f"RZPSUB-{secrets.token_hex(4).upper()}", now_str()))
                            ok, ld = rzp_link(SUB_PRICE, "Royal Subscription 30 Days", user["name"], cw, f"SMSUB_{so_id}", RZP_ID, RZP_SEC)
                            if ok and ld.get("short_url"):
                                st.session_state["rzp_sub_wait"] = (so_id, ld["id"], ld["short_url"])
                            else:
                                st.error(f"Razorpay त्रुटि: {ld}")
                if st.session_state.get("rzp_sub_wait"):
                    soid_r, pl_r, url_r = st.session_state["rzp_sub_wait"]
                    st.link_button("🔗 Pay Now on Razorpay", url_r, type="primary", use_container_width=True)
                    if st.button("🔄 सब्सक्रिप्शन वेरिफाई करें", key="rzp_sub_chk"):
                        okc, fd = rzp_check(pl_r, RZP_ID, RZP_SEC)
                        if okc and fd.get("status") == "paid":
                            with db_session() as c:
                                if c.execute("UPDATE subscription_orders SET status='approved', approved_at=?, utr_number=? WHERE id=? AND status='pending'", (now_str(), str((fd.get("payments") or [{}])[0].get("payment_id") or pl_r), soid_r)).rowcount == 1:
                                    activate_user_subscription(c, int(user["id"]), 30)
                            st.session_state.pop("rzp_sub_wait", None)
                            st.success("🎉 रॉयल सब्सक्रिप्शन सक्रिय!")
                            st.rerun()
                        else:
                            st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
            else:
                qrb, _ = make_qr_cached(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}")
                c1, c2 = st.columns([1, 1.6])
                if qrb:
                    c1.image(qrb, width=170)
                with c1:
                    render_direct_upi_button(ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}", f"sub_{user['id']}")
                with c2.form("sub_upi_f", clear_on_submit=True):
                    s_ph, s_utr = st.text_input("10 अंकों का WhatsApp*", value=def_ph), st.text_input("12 अंकों का UTR*")
                    s_ss = st.file_uploader("पेमेंट स्क्रीनशॉट (Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key="sub_ss_up")
                    if st.form_submit_button("✅ सबमिट करें", type="primary", use_container_width=True):
                        cw = clean_phone(s_ph)
                        ok_u, res_u = is_valid_utr(s_utr)
                        if len(cw) != 10:
                            st.error("⚠️ सही 10 अंकों का नंबर डालें।")
                        elif not ok_u:
                            st.error(res_u)
                        else:
                            ss_b64 = compress_screenshot_b64(s_ss.getvalue(), MAX_SCREENSHOT_BYTES) if (s_ss is not None and HAS_PIL) else ""
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u):
                                    st.error("❌ यह UTR नंबर पूरे डेटाबेस में पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,screenshot_b64,status,days,created_at) VALUES (?,?,?,?,'upi',?,?,'pending',30,?)", (int(user["id"]), user["name"], cw, SUB_PRICE, res_u, ss_b64, now_str()))
                                    st.success("🎉 सब्सक्रिप्शन अनुरोध (Pending) सबमिट!")

elif cur_pg == "create":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("script", 46)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">➕ नई Script या eBook अपलोड करें</div><div style="font-size:0.8rem;color:#5F6368;">कवर ≤50 KB • अधिकतम 50,000 शब्द • प्रतिदिन 3 पोस्ट सीमा</div></div></div>', unsafe_allow_html=True)
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid:
        show_upload_popup(int(pop_nid))
    if not user:
        render_login_with_consent("crt")
    else:
        today_pfx = today_str() + "%"
        with db_session() as c:
            today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_pfx)).fetchone()["cnt"])
        fv = int(st.session_state.docx_up_ver)
        auth_disp = str(rget(user, "pen_name", "") or user["name"])
        st.info(f"✍️ लेखक: **{auth_disp}** | आज अपलोड: **{today_cnt}/{MAX_DAILY_POSTS}**")
        if today_cnt >= MAX_DAILY_POSTS:
            st.error(f"🚫 प्रति दिन अधिकतम {MAX_DAILY_POSTS} नई पोस्ट ही अपलोड हो सकती हैं।")
        else:
            itype_lbl = st.radio("मुख्य प्रकार*", ["ई-बुक (eBook)", "स्क्रिप्ट (Script)"], horizontal=True, key=f"create_type_{fv}")
            is_script = itype_lbl == "स्क्रिप्ट (Script)"
            itype = "Script" if is_script else "eBook"
            u_docx = st.file_uploader("📄 Word (.docx) से टेक्स्ट निकालें (≤1 MB)", type=["docx"], key=f"docx_up_{fv}")
            if u_docx is not None and HAS_DOCX and len(u_docx.getvalue()) <= MAX_DOCX_BYTES:
                sig = f"{fv}:{u_docx.name}:{len(u_docx.getvalue())}"
                if st.session_state.get("_last_docx_sig") != sig:
                    ext = extract_docx_text(u_docx.getvalue())
                    if ext.strip():
                        st.session_state[f"create_content_{fv}"] = " ".join(ext.split()[:MAX_CONTENT_WORDS])
                        st.session_state["_last_docx_sig"] = sig
                        st.success("✅ .docx से टेक्स्ट भर दिया गया!")
            with st.form(f"create_item_f_{fv}", clear_on_submit=False):
                sub_cat = st.selectbox("स्क्रिप्ट की उप-श्रेणी*", SCRIPT_SUBCATS, key=f"create_subcat_{fv}") if is_script else ""
                c1, c2 = st.columns(2)
                isub, iprice = c1.selectbox("विषय / Subject*", SUBJECTS, key=f"create_sub_{fv}"), c2.number_input("कीमत (₹)*", 10, 50000, 99, 10, key=f"create_price_{fv}")
                ititle = st.text_input("शीर्षक / Title*", key=f"create_title_{fv}")
                iprev = st.text_area("मुफ्त सैंपल (Preview)*", height=90, key=f"create_prev_{fv}")
                icontent = st.text_area("पूरी Script या eBook का टेक्स्ट (अधिकतम 50,000 शब्द)*", height=200, key=f"create_content_{fv}")
                u_cov = st.file_uploader("🖼️ कवर फोटो (Auto ≤50 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
                enroll_sub = st.checkbox(f"👑 Enroll in Subscription (₹{PER_PAGE_RATE:.2f}/पेज)", value=True, key=f"create_enr_{fv}")
                upi_in = st.text_input("आपकी UPI ID*", value=user["upi_id"] or "", key=f"create_upi_{fv}")
                if st.form_submit_button("🚀 अभी सबमिट करें", type="primary", use_container_width=True):
                    if not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30 and upi_in.strip()):
                        st.error("⚠️ कृपया सभी अनिवार्य फ़ील्ड भरें।")
                    elif len(icontent.split()) > MAX_CONTENT_WORDS:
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
                            invalidate_user_cache()
                            for fk in list(st.session_state.keys()):
                                if fk.startswith(("create_", "_last_docx_sig")):
                                    st.session_state.pop(fk, None)
                            st.session_state.docx_up_ver = fv + 1
                            st.session_state._create_popup_id = nid
                            st.rerun()

elif cur_pg == "library":
    cleanup_old_refunded_orders(force=True)
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">📚 मेरी Library और प्रोफ़ाइल</div><div style="font-size:0.8rem;color:#5F6368;">खरीदी हुई रचनाएँ, अपनी अपलोड्स व एडिट</div></div></div>', unsafe_allow_html=True)
    if user:
        if st.button("👤 मेरी पूरी प्रोफ़ाइल & 1–3 KB DP सेटिंग खोलें ➡️", key="lib_open_prof", type="secondary", use_container_width=True):
            go_page_cb("profile")
            st.rerun()
        lt1, lt2 = st.tabs(["🛒 खरीदी हुई (Purchased)", "✍️ मेरी अपलोड्स (My Uploads)"])
        with lt1:
            with db_session() as c:
                my_o = c.execute("SELECT o.*, s.full_content FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (user["id"], user["whatsapp"])).fetchall()
            for o in my_o:
                with st.container(border=True):
                    st.markdown(f"**#{o['id']} — {o['script_title']}** (₹{o['amount']}) | **{o['payment_status'].upper()}**")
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
                render_yt_list_card(up)
                la1, la2 = st.columns([2.1, 0.5])
                la1.markdown(f"<span style='font-size:0.78rem;color:#B45309;'>स्टेटस: <b>{str(up['status']).upper()}</b> • #{upid}</span>", unsafe_allow_html=True)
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
        render_login_with_consent("lib")
        tr_w = st.text_input("या WhatsApp नंबर से ऑर्डर खोजें:")
        if st.button("🔍 खोजें", key="lib_search_btn", type="primary") and clean_phone(tr_w):
            with db_session() as c:
                found = c.execute("SELECT * FROM orders WHERE buyer_whatsapp=? ORDER BY id DESC", (clean_phone(tr_w),)).fetchall()
            for o in found:
                with st.container(border=True):
                    st.write(f"• **#{o['id']} {o['script_title']}** (₹{o['amount']}) — `{o['payment_status'].upper()}` | कोड: `{o['unlock_code'] or '-'}`")
                    if o["payment_status"] == "rejected":
                        render_user_refund_notice(o)

elif cur_pg == "reports":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">📊 लेखक रिपोर्ट और कमाई</div><div style="font-size:0.8rem;color:#5F6368;">बिक्री, KDP रीड्स और शुद्ध कमाई</div></div></div>', unsafe_allow_html=True)
    if not user:
        render_login_with_consent("rep")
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
                rows_html = [f"<tr><td>{html.escape(str(o['approved_at'] or o['created_at'] or '-'))}</td><td>{html.escape(str(o['script_title'] or ''))}</td><td>₹{int(o['amount'] or 0)}</td><td>₹{int(o['admin_cut'] or o['commission_amount'] or 0)}</td><td style='color:#047857;font-weight:800;'>₹{int(o['seller_earning'] or 0)}</td></tr>" for o in my_sales]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>तारीख</th><th>पुस्तक</th><th>बिक्री</th><th>शुल्क</th><th>शुद्ध कमाई</th></tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>", unsafe_allow_html=True)

else:
    render_extra_pages(
        cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC,
        SUB_PRICE, PER_PAGE_RATE, APP_IST_TZ, go_page_cb, render_live_edit_form,
        set_cookie_val, remove_cookie_val,
    )

# FOOTER POLICIES & CONTACT US (RAZORPAY COMPLIANCE)
render_policies_footer()

# BOTTOM NAVIGATION BAR
bn1, bn2, bn3 = st.columns([1, 0.72, 1.08])
bn1.button("🏠 Home", key="bnav_home", on_click=go_page_cb, args=("home",), type=("primary" if cur_pg == "home" else "secondary"), use_container_width=True)
bn2.button("＋", key="bnav_create", on_click=go_page_cb, args=("create",), type="primary", use_container_width=True)
bn3.button("📚 Library", key="bnav_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg in ("library", "profile") else "secondary"), use_container_width=True)