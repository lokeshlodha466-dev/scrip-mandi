import hashlib, html, math, os, secrets, time, urllib.parse
import streamlit as st

st.set_page_config(page_title="SCRIPT MANDI - Digital eBook, Series & Bundle Store", page_icon="📘", layout="wide", initial_sidebar_state="auto")

from sm_auth import (
    CookieController, HAS_COOKIE, get_current_user, has_active_sub, invalidate_user_cache,
    render_login_with_consent, render_policies_footer, security_guard, verify_auth_token,
)
from sm_books import (
    HAS_DOCX, HAS_PIL, compress_cover_b64, cover_html_tag, extract_docx_text,
    extract_pdf_text, get_approved_books_cached, get_author_info_cached, get_book_by_id_cached,
    get_series_volumes_cached, get_user_bookmarks, normalize_cat_match, render_paginated_reader,
    render_store_card_html, smart_search_books, user_has_book_access, validate_book_submission,
)
from sm_config import (
    APP_CSS, CATALOG_TYPES, HEADER_CATEGORIES, HIDE_STREAMLIT_CHROME_CSS, HOME_PAGE_SIZE,
    LANGUAGES, MAX_CONTENT_WORDS, MAX_COVER_BYTES, MAX_DAILY_UPLOADS, MAX_DOCX_BYTES,
    MAX_MONTHLY_EDITS, MAX_PDF_BYTES, NORMAL_DAILY_UPLOADS, RESERVE_LOCK_SECONDS,
    SCHEMA_VERSION, SUBJECTS, SUBNAV_TABS, clean_phone, cur_month_str, fmt_paise, now_str,
    render_header_logo_html, rget, safe_int, spinner_html, svg_img_tag, today_str,
)
from sm_db import (
    compress_content_zlib, db_insert, db_session, decompress_content, get_set, init_db,
)
from sm_pages import _manual_pay_gate, render_extra_pages
from sm_payments import (
    apply_coupon_discount, approve_order_db, is_utr_used_anywhere, is_valid_utr,
    rzp_link, safe_clear_caches, save_order_proof_row, verify_rzp_payment_server,
)
from sm_worker import (
    delete_user_script, get_active_global_alert, get_creator_rank_badge,
    get_guest_orders_by_phone, get_user_notifications, start_background_worker,
    toggle_follow_creator,
)

init_db(SCHEMA_VERSION)
start_background_worker()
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
            time.sleep(0.15)
        except Exception:
            pass

def remove_cookie_val(name: str):
    if cookie_ctrl:
        try:
            cookie_ctrl.remove(name)
            time.sleep(0.15)
        except Exception:
            pass

for k, v in {
    "current_page": "home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None,
    "menu_cat": "All eBooks", "subnav_tab": "All", "home_sort": "नई पुस्तकें", "home_limit": HOME_PAGE_SIZE,
    "home_search_q": "", "lib_edit_sid": None, "adm_edit_sid": None,
    "show_share_box": False, "recently_viewed": [], "show_sample_sid": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

# Deep-link ?book=ID support for shared book URLs
q_book = safe_int(st.query_params.get("book", 0), 0)
if q_book > 0 and st.session_state.get("_qbook_opened") != q_book:
    st.session_state["_qbook_opened"] = q_book
    st.session_state.current_page = "book_view"
    st.session_state.open_id = q_book

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin":
    st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin":
        st.session_state.is_admin = True
if not (show_admin_tab or st.session_state.is_admin):
    st.markdown(HIDE_STREAMLIT_CHROME_CSS, unsafe_allow_html=True)

def go_page_cb(page_name: str):
    st.session_state.current_page = page_name
    st.session_state.show_share_box = False
    for rk in ("open_id", "author_id", "lib_edit_sid", "adm_edit_sid", "show_sample_sid"):
        st.session_state[rk] = None

def go_cat_cb(cat_val: str, sub_tab: str = "All"):
    st.session_state.menu_cat = cat_val
    st.session_state.subnav_tab = sub_tab
    st.session_state.home_limit = HOME_PAGE_SIZE
    go_page_cb("home")

def go_book_cb(sid: int):
    st.session_state.current_page = "book_view"
    st.session_state.open_id = int(sid)
    st.session_state.show_share_box = False
    st.session_state.show_sample_sid = None
    rv = [x for x in st.session_state.recently_viewed if x != int(sid)]
    st.session_state.recently_viewed = ([int(sid)] + rv)[:6]

def go_author_cb(aid: int):
    st.session_state.current_page = "author_profile"
    st.session_state.author_id = int(aid)
    st.session_state.show_share_box = False
    st.session_state.open_id = None

user, g_err = get_current_user(get_cookie_val)
if g_err:
    st.error(g_err)

guard_ok, guard_msg = security_guard(user)
if not guard_ok:
    st.error(guard_msg)
    st.session_state.pop("_local_auth_tok", None)
    st.session_state.pop("_my_dev_tok", None)
    remove_cookie_val("sm_usr")
    invalidate_user_cache()
    user = None

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
SAVED_COMM_RATE = safe_int(get_set("commission_rate", "20"), 20)
RZP_ID = os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")
RZP_SEC = os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret")
HAS_RZP = bool(RZP_ID and RZP_SEC)
ENABLE_HARDCOPY = get_set("enable_hardcopy", "0") == "1"
cur_pg = st.session_state.current_page

def _get_share_url(book_id: int = 0) -> str:
    custom_url = str(get_set("site_url", "") or "").strip().rstrip("/")
    if not custom_url:
        try:
            host_hdr = str(st.context.headers.get("Host", "") or "").strip()
        except Exception:
            host_hdr = ""
        custom_url = f"https://{host_hdr}" if host_hdr else "https://scrip-mandi.streamlit.app"
    if not custom_url.startswith(("http://", "https://")):
        custom_url = "https://" + custom_url
    return f"{custom_url}/?book={int(book_id)}" if book_id else custom_url

def _render_share_panel(book_id: int = 0, book_title: str = ""):
    s_url = _get_share_url(book_id)
    msg = f"📘 '{book_title}' — Script Mandi पर पढ़ें: {s_url}" if book_title else f"📘 Script Mandi — ई-बुक्स, सीरीज़ व वैल्यू बंडल यहाँ पढ़ें: {s_url}"
    st.code(s_url, language=None)
    sc1, sc2, sc3 = st.columns([1.3, 1.3, 0.8])
    sc1.link_button("📲 WhatsApp शेयर", f"https://wa.me/?text={urllib.parse.quote(msg)}", type="primary", use_container_width=True)
    sc2.link_button("✈️ Telegram शेयर", f"https://t.me/share/url?url={urllib.parse.quote(s_url)}&text={urllib.parse.quote(msg)}", type="secondary", use_container_width=True)
    if sc3.button("✖️ बंद", key=f"cls_shr_{book_id}", use_container_width=True):
        st.session_state.show_share_box = False
        st.rerun()

def _trigger_header_search():
    st.session_state.home_search_q = st.session_state.get("_hdr_sq_in", "")
    st.session_state.current_page = "home"

def render_live_edit_form(item_row: dict, key_pfx: str, state_key: str, is_admin_mode: bool = False):
    sid, cur_m = int(item_row["id"]), cur_month_str()
    if not is_admin_mode and str(item_row.get("status", "")).lower() == "pending":
        st.warning("🔒 यह पुस्तक अभी एडमिन रिव्यू में है — रिव्यू के दौरान एडिट बंद है।")
        return
    if not is_admin_mode and safe_int(item_row.get("is_sold_out"), 0) == 1:
        st.error("🔒 यह पुस्तक Exclusive अधिकार में बिक चुकी है।")
        return
    m_used = safe_int(item_row.get("monthly_edits"), 0) if item_row.get("edit_month") == cur_m else 0
    b_code_lbl = item_row.get("book_code") or f"SM-{sid:04d}"
    with st.container(border=True):
        st.markdown(f"#### ✏️ पुस्तक एडिट करें (`{b_code_lbl}`)")
        if not is_admin_mode and m_used >= MAX_MONTHLY_EDITS:
            st.error(f"🚫 इस महीने अधिकतम {MAX_MONTHLY_EDITS} एडिट हो चुके हैं।")
            if st.button("✖️ बंद करें", key=f"{key_pfx}_edcls_{sid}"):
                st.session_state[state_key] = None
                st.rerun()
            return
        with st.form(f"{key_pfx}_edform_{sid}"):
            old_it = str(item_row.get("item_type") or "Single E-book")
            new_it = st.radio("प्रकार*", CATALOG_TYPES, index=(CATALOG_TYPES.index(old_it) if old_it in CATALOG_TYPES else 0), horizontal=True)
            s1, s2, s3 = st.columns([1.8, 0.8, 1.2])
            new_sname = s1.text_input("सीरीज़ / बंडल का नाम", value=str(item_row.get("series_name") or ""))
            new_vno = s2.number_input("भाग (Vol)", 1, 100, safe_int(item_row.get("volume_no"), 1), 1)
            old_lang = str(item_row.get("language") or LANGUAGES[0])
            new_lang = s3.selectbox("भाषा*", LANGUAGES, index=(LANGUAGES.index(old_lang) if old_lang in LANGUAGES else 0))
            old_sub = str(item_row.get("subject") or SUBJECTS[0])
            new_sub = st.selectbox("विषय / श्रेणी*", SUBJECTS, index=(SUBJECTS.index(old_sub) if old_sub in SUBJECTS else 0))
            c1, c2 = st.columns(2)
            old_pr = safe_int(item_row.get("price"), 49)
            new_pr = c1.number_input("ई-बुक कीमत (₹)*", 10, 50000, max(10, old_pr), 10)
            new_bp = c2.number_input("Exclusive / Bundle कीमत (₹, ≥500)*", min_value=500, value=max(500, safe_int(item_row.get("bundle_price"), old_pr * 2)), step=50)
            new_pb_p, new_pod = safe_int(item_row.get("paperback_price"), 0), str(item_row.get("pod_link") or "")
            if ENABLE_HARDCOPY:
                hc1, hc2 = st.columns(2)
                new_pb_p = hc1.number_input("Paperback कीमत (₹)*", min_value=0, value=max(int(new_pr) + 50, new_pb_p), step=10)
                new_pod = hc2.text_input("Print-on-Demand URL*", value=new_pod)
            new_title = st.text_input("शीर्षक / Title*", value=str(item_row.get("title") or ""))
            new_desc = st.text_area("पूरा विवरण (Description)*", value=str(item_row.get("description") or ""), height=70)
            new_prev = st.text_area("मुफ़्त सैंपल (Free Sample)*", value=str(item_row.get("preview") or ""), height=80)
            with db_session() as c:
                full_row = c.execute("SELECT full_content FROM scripts WHERE id=?", (sid,)).fetchone()
            orig_full = decompress_content(full_row["full_content"] if full_row else "")
            new_full = st.text_area("पूरी पुस्तक का कंटेंट*", value=orig_full, height=160)
            ec1, ec2 = st.columns(2)
            sav, can = ec1.form_submit_button("💾 सेव करें", type="primary", use_container_width=True), ec2.form_submit_button("✖️ रद्द करें", use_container_width=True)
        if can:
            st.session_state[state_key] = None
            st.rerun()
        if sav:
            with db_session() as c:
                other_rows = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 100").fetchall()
            ok_v, errs, sim_pct, m_sid, m_uid, _ = validate_book_submission(
                new_title, new_desc, new_lang, new_prev, new_full, int(new_pr), int(new_bp),
                int(new_pb_p), new_pod, ENABLE_HARDCOPY, existing_rows=other_rows, skip_sid=sid,
            )
            if not is_admin_mode and not ok_v:
                for er in errs:
                    st.error(er)
            else:
                big_hike = (int(new_pr) >= int(old_pr * 1.5)) or (int(new_pr) - old_pr >= 100)
                core_chg = (new_title.strip() != str(item_row.get("title") or "").strip() or new_full.strip() != orig_full.strip() or big_hike)
                new_st = "approved" if (is_admin_mode or not core_chg) else "pending"
                wc = len(new_full.split())
                wpp = max(50, safe_int(get_set("words_per_page", "250"), 250))
                pc = max(1, math.ceil(wc / wpp))
                with db_session() as c:
                    c.execute(
                        "UPDATE scripts SET item_type=?,series_name=?,volume_no=?,subject=?,category=?,language=?,description=?,title=?,price=?,bundle_price=?,paperback_price=?,pod_link=?,preview=?,full_content=?,content_hash=?,status=?,edit_month=?,monthly_edits=?,word_count=?,page_count=?,copy_match_pct=?,copy_orig_script_id=?,copy_orig_author_id=? WHERE id=?",
                        (new_it, new_sname.strip(), int(new_vno), new_sub, new_sub, new_lang, new_desc.strip(), new_title.strip(), int(new_pr), int(new_bp), int(new_pb_p), new_pod.strip(), new_prev.strip(), compress_content_zlib(new_full), hashlib.sha256(new_full.strip().lower().encode()).hexdigest(), new_st, cur_m, (m_used if is_admin_mode else m_used + 1), wc, pc, sim_pct, m_sid or None, m_uid or None, sid),
                    )
                safe_clear_caches()
                st.session_state[state_key] = None
                st.toast("⏳ मुख्य बदलाव पर पुस्तक दोबारा Admin Review में गई!" if new_st == "pending" else "✅ अपडेट हो गई!")
                st.rerun()

# Sidebar
with st.sidebar:
    st.markdown(render_header_logo_html("Digital eBook Store", dark_bg=False), unsafe_allow_html=True)
    st.markdown('<div class="sb-sec-lbl">EXPLORE CATALOG</div>', unsafe_allow_html=True)
    for ico, cname in [("📚", "All eBooks"), ("📘", "Single E-book"), ("📖", "Book Series"), ("📦", "Value Bundle")] + [("🏷️", s) for s in SUBJECTS]:
        st.button(f"{ico}  {cname}", key=f"sb_c_{cname}", on_click=go_cat_cb, args=(cname, "All"), type=("primary" if (cur_pg == "home" and st.session_state.menu_cat == cname) else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">STORE & AUTHOR</div>', unsafe_allow_html=True)
    st.button("👑  Reading Plans (₹49+)", key="sb_b_sub", on_click=go_page_cb, args=("subscriptions",), type=("primary" if cur_pg == "subscriptions" else "secondary"), use_container_width=True)
    st.button("＋  नई किताब अपलोड (Publish)", key="sb_b_crt", on_click=go_page_cb, args=("create",), type=("primary" if cur_pg == "create" else "secondary"), use_container_width=True)
    st.button("📚  My Library", key="sb_b_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg == "library" else "secondary"), use_container_width=True)
    st.button("📊  Author Bookshelf & Sales", key="sb_b_rep", on_click=go_page_cb, args=("reports",), type=("primary" if cur_pg == "reports" else "secondary"), use_container_width=True)
    st.button("🛒  Book Cart", key="sb_b_cart", on_click=go_page_cb, args=("cart",), type=("primary" if cur_pg == "cart" else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">ACCOUNT & SUPPORT</div>', unsafe_allow_html=True)
    st.button("🔔  Notifications", key="sb_q_not", on_click=go_page_cb, args=("notifications",), type=("primary" if cur_pg == "notifications" else "secondary"), use_container_width=True)
    st.button("👤  Profile & Rank", key="sb_q_set", on_click=go_page_cb, args=("profile",), type=("primary" if cur_pg == "profile" else "secondary"), use_container_width=True)
    st.button("🏦  Payouts & KYC", key="sb_m_pay", on_click=go_page_cb, args=("payouts",), type=("primary" if cur_pg == "payouts" else "secondary"), use_container_width=True)
    st.button("⚖️  Copyright Portal", key="sb_m_cpy", on_click=go_page_cb, args=("copyright_portal",), type=("primary" if cur_pg == "copyright_portal" else "secondary"), use_container_width=True)
    st.button("🎧  Help Desk (Admin को संदेश)", key="sb_m_hlp", on_click=go_page_cb, args=("help_desk",), type=("primary" if cur_pg == "help_desk" else "secondary"), use_container_width=True)
    st.button("📣  Follow Us", key="sb_m_fol", on_click=go_page_cb, args=("follow",), type=("primary" if cur_pg == "follow" else "secondary"), use_container_width=True)
    if show_admin_tab:
        st.button("🛡️  Admin Panel", key="sb_q_adm", on_click=go_page_cb, args=("admin",), type=("primary" if cur_pg == "admin" else "secondary"), use_container_width=True)
    if user:
        if st.button("🚪 Logout", key="sb_logout", type="secondary", use_container_width=True):
            st.session_state.pop("_local_auth_tok", None)
            st.session_state.pop("_my_dev_tok", None)
            st.session_state.pop("_g_session_bound", None)
            remove_cookie_val("sm_usr")
            invalidate_user_cache()
            if getattr(getattr(st, "user", None), "is_logged_in", False):
                try:
                    st.logout()
                except Exception:
                    st.rerun()
            else:
                st.rerun()

# 1. Compact Dark Navy Top Header Bar (#131921) — 2 sleek horizontal rows
notif_cnt = get_user_notifications(user)[1] if user else 0
with st.container():
    st.markdown('<div class="sm-top-hdr-mark"></div>', unsafe_allow_html=True)
    r1_1, r1_2, r1_3, r1_4, r1_5 = st.columns([1.8, 0.5, 0.5, 0.9, 0.9])
    r1_1.markdown(render_header_logo_html("Digital eBook Store", dark_bg=True), unsafe_allow_html=True)
    r1_2.button(f"🔔{notif_cnt if notif_cnt > 0 else ''}", key="hdr_bell_btn", on_click=go_page_cb, args=("notifications",), help="Notifications", use_container_width=True)
    if r1_3.button("📤", key="hdr_share_btn", help="Share Script Mandi", use_container_width=True):
        st.session_state.show_share_box = not st.session_state.show_share_box
    r1_4.button("📚 Library", key="hdr_lib_btn", on_click=go_page_cb, args=("library",), use_container_width=True)
    usr_lbl = f"👤 {str(rget(user,'pen_name','') or user['name']).split()[0][:7]}" if user else "🔐 Login"
    r1_5.button(usr_lbl, key="hdr_usr_btn", on_click=go_page_cb, args=("profile" if user else "payouts",), use_container_width=True)

    r2_1, r2_2, r2_3 = st.columns([1.1, 2.2, 0.5])
    cat_idx = HEADER_CATEGORIES.index(st.session_state.menu_cat) if st.session_state.menu_cat in HEADER_CATEGORIES else 0
    sel_cat = r2_1.selectbox("Category", HEADER_CATEGORIES, index=cat_idx, label_visibility="collapsed", key="hdr_cat_sel")
    if sel_cat != st.session_state.menu_cat:
        st.session_state.menu_cat, st.session_state.subnav_tab = sel_cat, "All"
        st.session_state.current_page = "home"
        st.rerun()
    r2_2.text_input("Search", value=st.session_state.home_search_q, placeholder="किताब, लेखक, विषय, भाषा या कोड (SM-0001)...", label_visibility="collapsed", key="_hdr_sq_in", on_change=_trigger_header_search)
    r2_3.button("🔍", key="hdr_srch_go", on_click=_trigger_header_search, use_container_width=True)

if st.session_state.show_share_box:
    with st.container(border=True):
        st.markdown("#### 📤 Script Mandi शेयर करें")
        _render_share_panel(int(st.session_state.open_id or 0) if cur_pg == "book_view" else 0)

# 2. Dark Slate Sub-Navigation Bar (#232F3E)
sub_cols = st.columns(len(SUBNAV_TABS) + 2)
for idx, stab in enumerate(SUBNAV_TABS):
    is_act = (cur_pg == "home" and st.session_state.subnav_tab == stab)
    sub_cols[idx].button(stab, key=f"subnav_{idx}", on_click=go_cat_cb, args=("All eBooks", stab), type=("primary" if is_act else "secondary"), use_container_width=True)
sub_cols[-2].button("👑 Plans", key="subnav_plans", on_click=go_page_cb, args=("subscriptions",), type=("primary" if cur_pg == "subscriptions" else "secondary"), use_container_width=True)
sub_cols[-1].button("🎧 Help", key="subnav_help", on_click=go_page_cb, args=("help_desk",), type=("primary" if cur_pg == "help_desk" else "secondary"), use_container_width=True)

# 24h Live New Release Ticker
ga = get_active_global_alert()
if ga and cur_pg != "book_view":
    gc1, gc2 = st.columns([3.2, 0.9])
    gc1.markdown(f'<div class="sm-ticker">🆕 ताज़ा प्रकाशन: <b>{html.escape(str(ga["title"])[:44])}</b> — ✍️ {html.escape(str(ga["author_name"]))}</div>', unsafe_allow_html=True)
    gc2.button("📖 अभी पढ़ें", key=f"ga_btn_{ga['id']}", on_click=go_book_cb, args=(int(ga["script_id"]),), type="primary", use_container_width=True)

def _render_book_grid(items: list[dict], grid_pfx: str, unlocked_ids: set[int], sub_active: bool, show_sample_btn: bool = False):
    for row_start in range(0, len(items), 4):
        chunk = items[row_start:row_start + 4]
        cols = st.columns(4)
        for i, item in enumerate(chunk):
            sid = int(item["id"])
            is_unlk = sub_active or (sid in unlocked_ids) or (user and int(item["seller_id"]) == int(user["id"]))
            badge = '<span class="sm-unlim-badge" style="background:#ECFDF5;color:#047857;border-color:#A7F3D0;">🔓 Unlocked</span>' if is_unlk else '<span class="sm-unlim-badge">Script Mandi Unlimited</span>'
            with cols[i]:
                st.markdown(render_store_card_html(item, badge), unsafe_allow_html=True)
                if show_sample_btn:
                    b1, b2 = st.columns(2)
                    b1.button("📖 Sample", key=f"stgrid_smp_{grid_pfx}_{sid}", on_click=lambda s=sid: st.session_state.update({"show_sample_sid": s}), use_container_width=True)
                    b2.button("खोलें ➡️", key=f"stgrid_opn_{grid_pfx}_{sid}", on_click=go_book_cb, args=(sid,), type="primary", use_container_width=True)
                else:
                    lbl = "📖 पढ़ें (Unlocked)" if is_unlk else f"📘 ₹{safe_int(item['price'],0):,} • खोलें"
                    st.button(lbl, key=f"stgrid_btn_{grid_pfx}_{sid}", on_click=go_book_cb, args=(sid,), type=("primary" if not is_unlk else "secondary"), use_container_width=True)

def _main_router():
    sub_ok, _, sub_txt = has_active_sub(user)
    user_unlocked_ids = set(st.session_state.unlocked.keys())
    if user:
        with db_session() as c:
            for r in c.execute("SELECT script_id FROM orders WHERE buyer_id=? AND payment_status='approved'", (int(user["id"]),)).fetchall():
                user_unlocked_ids.add(int(r["script_id"]))

    if cur_pg == "home":
        if sub_ok:
            st.success(f"👑 **आपका रीडिंग प्लान सक्रिय है:** {sub_txt} — सभी किताबें **My Library** में अनलॉक हैं!")
        else:
            bc1, bc2 = st.columns([2.7, 1.1])
            bc1.info("👑 **Script Mandi Unlimited:** मात्र **₹49 (1 दिन)**, **₹1,999 (30 दिन)** या **₹9,900 (365 दिन)** में सभी ई-बुक्स इन-ऐप पढ़ें!")
            bc2.button("👑 सब्सक्रिप्शन लें", key="home_sub_cta", on_click=go_page_cb, args=("subscriptions",), type="primary", use_container_width=True)

        if st.session_state.show_sample_sid:
            smp_item = get_book_by_id_cached(int(st.session_state.show_sample_sid))
            if smp_item:
                with st.container(border=True):
                    sc_a, sc_b = st.columns([3.2, 0.8])
                    sc_a.markdown(f"#### 📖 मुफ़्त सैंपल — {smp_item['title']} (`{smp_item.get('book_code','')}`)")
                    if sc_b.button("✖️ बंद करें", key="cls_smp_home"):
                        st.session_state.show_sample_sid = None
                        st.rerun()
                    st.write(smp_item["preview"])
                    st.button("📘 पूरी किताब खोलें ➡️", key="smp_go_bk", on_click=go_book_cb, args=(int(smp_item["id"]),), type="primary")

        all_rows = get_approved_books_cached()
        q_raw = st.session_state.home_search_q.strip()
        stab = st.session_state.subnav_tab
        cat_sel = st.session_state.menu_cat

        filtered = [r for r in all_rows if normalize_cat_match(r, cat_sel)]
        if stab == "eBook Series":
            filtered = [r for r in filtered if r.get("item_type") == "Book Series"]
        elif stab == "Value Bundles":
            filtered = [r for r in filtered if r.get("item_type") == "Value Bundle"]
        elif stab == "Best Sellers":
            filtered = sorted(filtered, key=lambda x: (safe_int(x.get("unlocks_count"), 0), safe_int(x.get("sub_page_reads"), 0)), reverse=True)
        elif stab == "New Releases":
            filtered = sorted(filtered, key=lambda x: int(x["id"]), reverse=True)

        if q_raw:
            matched, is_fuzzy = smart_search_books(filtered, q_raw)
            if not matched and cat_sel != "All eBooks":
                matched, is_fuzzy = smart_search_books(all_rows, q_raw)
                if matched:
                    st.info(f"ℹ️ '{cat_sel}' में नहीं मिला, इसलिए **All eBooks** से परिणाम दिखाए गए हैं:")
            if is_fuzzy and matched:
                st.caption(f"🔍 **'{html.escape(q_raw)}' से मिलते-जुलते परिणाम ({len(matched)}):**")
            else:
                st.markdown(f"### 🔍 खोज के परिणाम: **'{html.escape(q_raw)}'** ({len(matched)})")
            if not matched:
                st.warning("कोई पुस्तक नहीं मिली। कोई दूसरा शब्द या लेखक का नाम लिखकर खोजें।")
            else:
                _render_book_grid(matched[:st.session_state.home_limit], "srch", user_unlocked_ids, sub_ok, show_sample_btn=(stab == "Free Samples"))
                if len(matched) > st.session_state.home_limit and st.button("👇 और परिणाम देखें", key="srch_more", use_container_width=True):
                    st.session_state.home_limit += HOME_PAGE_SIZE
                    st.rerun()
        elif stab != "All" or cat_sel != "All eBooks":
            st.markdown(f"### 📚 {html.escape(stab if stab != 'All' else cat_sel)} ({len(filtered)})")
            _, sc2 = st.columns([2.6, 1])
            sort_opts = ["नई पुस्तकें", "कम कीमत", "ज़्यादा कीमत", "टॉप रेटेड"]
            sel_s = sc2.selectbox("क्रम", sort_opts, index=sort_opts.index(st.session_state.home_sort) if st.session_state.home_sort in sort_opts else 0, label_visibility="collapsed", key="cat_sort")
            if sel_s != st.session_state.home_sort:
                st.session_state.home_sort = sel_s
                st.rerun()
            if st.session_state.home_sort == "कम कीमत":
                filtered = sorted(filtered, key=lambda x: safe_int(x.get("price"), 0))
            elif st.session_state.home_sort == "ज़्यादा कीमत":
                filtered = sorted(filtered, key=lambda x: safe_int(x.get("price"), 0), reverse=True)
            elif st.session_state.home_sort == "टॉप रेटेड":
                filtered = sorted(filtered, key=lambda x: float(x.get("avg_rating") or 0), reverse=True)
            if not filtered:
                st.info("इस श्रेणी में अभी कोई पुस्तक उपलब्ध नहीं है।")
            else:
                _render_book_grid(filtered[:st.session_state.home_limit], "flt", user_unlocked_ids, sub_ok, show_sample_btn=(stab == "Free Samples"))
                if len(filtered) > st.session_state.home_limit and st.button("👇 और देखें", key="flt_more", use_container_width=True):
                    st.session_state.home_limit += HOME_PAGE_SIZE
                    st.rerun()
        else:
            if st.session_state.recently_viewed:
                amap = {int(x["id"]): x for x in all_rows}
                rvis = [amap[i] for i in st.session_state.recently_viewed if i in amap][:4]
                if rvis:
                    st.caption("🕒 **हाल ही में देखी गई:**")
                    rcols = st.columns(len(rvis))
                    for ix, rv in enumerate(rvis):
                        rcols[ix].button(f"📖 {rv['title'][:15]}", key=f"rv_{rv['id']}", on_click=go_book_cb, args=(int(rv["id"]),), use_container_width=True)

            b1, b2 = st.columns([3.2, 0.8])
            b1.markdown("### 🔥 Best Sellers on Script Mandi")
            b2.button("See more >", key="see_best", on_click=go_cat_cb, args=("All eBooks", "Best Sellers"), use_container_width=True)
            best_rows = sorted(all_rows, key=lambda x: (safe_int(x.get("unlocks_count"), 0), safe_int(x.get("sub_page_reads"), 0)), reverse=True)[:4]
            _render_book_grid(best_rows, "best", user_unlocked_ids, sub_ok)

            n1, n2 = st.columns([3.2, 0.8])
            n1.markdown("### 🆕 New Releases")
            n2.button("See more >", key="see_new", on_click=go_cat_cb, args=("All eBooks", "New Releases"), use_container_width=True)
            new_rows = all_rows[:4]
            _render_book_grid(new_rows, "new", user_unlocked_ids, sub_ok)

            if len(all_rows) > 4:
                st.markdown("### 📚 सभी ई-बुक्स, सीरीज़ व वैल्यू बंडल्स")
                _render_book_grid(all_rows[:st.session_state.home_limit], "all", user_unlocked_ids, sub_ok)
                if len(all_rows) > st.session_state.home_limit and st.button(f"👇 और किताबें देखें ({len(all_rows)-st.session_state.home_limit} बाकी)", key="all_more", use_container_width=True):
                    st.session_state.home_limit += HOME_PAGE_SIZE
                    st.rerun()

    elif cur_pg == "book_view" and st.session_state.open_id:
        sid = int(st.session_state.open_id)
        item = get_book_by_id_cached(sid)
        b1, b2, b3 = st.columns([1.2, 1.2, 0.8])
        b1.button("⬅️ स्टोर पर वापस", key=f"bv_bh_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
        if item:
            b2.button("👤 लेखक प्रोफाइल", key=f"bv_ba_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)
        if b3.button("📤 Share", key=f"bv_sh_{sid}", use_container_width=True):
            st.session_state[f"bv_shbox_{sid}"] = not st.session_state.get(f"bv_shbox_{sid}", False)
        if item and st.session_state.get(f"bv_shbox_{sid}"):
            with st.container(border=True):
                _render_share_panel(sid, item["title"])

        if not item:
            st.error("यह पुस्तक अभी उपलब्ध नहीं है।")
        else:
            is_sold_out = safe_int(rget(item, "is_sold_out", 0), 0) == 1
            has_purchased, is_excl_owner = user_has_book_access(user, item)
            is_self_seller = bool(user and int(user["id"]) == int(item["seller_id"]))
            if is_sold_out and not is_excl_owner:
                st.error("🔒 यह पुस्तक **Exclusive Rights** में बिक चुकी है।")
            else:
                col_l, col_m, col_r = st.columns([1.05, 1.55, 1.15])
                with col_l:
                    st.markdown(cover_html_tag(item, "sm-store-cov"), unsafe_allow_html=True)
                    if st.button("📖 Read Free Sample", key=f"bv_smp_btn_{sid}", type="secondary", use_container_width=True):
                        st.session_state.show_sample_sid = None if st.session_state.show_sample_sid == sid else sid
                        st.rerun()
                    if st.session_state.show_sample_sid == sid:
                        with st.expander("📖 मुफ़्त सैंपल (Free Sample)", expanded=True):
                            st.write(item["preview"])

                with col_m:
                    bcode = str(rget(item, "book_code", "") or f"SM-{sid:04d}")
                    itype_s = str(rget(item, "item_type", "Single E-book"))
                    subj_s = str(rget(item, "subject", ""))
                    lang_s = str(rget(item, "language", "Hindi (हिन्दी)"))
                    st.markdown(f"<span class='sm-badge'>{html.escape(bcode)}</span><span class='sm-badge'>{html.escape(itype_s)}</span><span class='sm-badge sm-badge-dark'>{html.escape(subj_s)}</span>", unsafe_allow_html=True)
                    st.markdown(f"## {item['title']}")
                    fc1, fc2 = st.columns([2.2, 1])
                    fc1.caption(f"✍️ **{item['author']}** | ⭐ {float(rget(item,'avg_rating',0) or 0):.1f} ({safe_int(rget(item,'rating_count',0),0)}) | 🔓 {item['unlocks_count']}")
                    if user and not is_self_seller:
                        with db_session() as c:
                            is_flw = bool(c.execute("SELECT id FROM follows WHERE follower_id=? AND creator_id=?", (int(user["id"]), int(item["seller_id"]))).fetchone())
                        if fc2.button(("Following ✓" if is_flw else "➕ Follow"), key=f"bv_flw_{sid}", type=("secondary" if is_flw else "primary"), use_container_width=True):
                            toggle_follow_creator(int(user["id"]), int(item["seller_id"]))
                            st.rerun()
                    st.write(str(rget(item, "description", "") or item["preview"]))
                    pg_cnt = safe_int(rget(item, "page_count", 1), 1)
                    wd_cnt = safe_int(rget(item, "word_count", 0), 0)
                    st.markdown(
                        f'<div style="background:#F8FAFC;border:1px solid #E5E7EB;border-radius:10px;padding:0.65rem 0.85rem;font-size:0.84rem;">'
                        f'📄 <b>पेज संख्या:</b> {pg_cnt} पेज ({wd_cnt:,} शब्द)<br>'
                        f'🌐 <b>भाषा:</b> {html.escape(lang_s)}<br>'
                        f'📘 <b>फॉर्मेट:</b> Protected In-App PDF eBook (No Download)'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    sname = str(rget(item, "series_name", "") or "").strip()
                    if sname:
                        vols = get_series_volumes_cached(sname, int(item["seller_id"]))
                        if len(vols) > 1:
                            st.markdown(f"#### 📚 सीरीज़ के भाग: *{html.escape(sname)}*")
                            for v in vols:
                                vc1, vc2 = st.columns([2.4, 1])
                                vc1.write(f"• **Vol.{safe_int(v['volume_no'],1)}:** {v['title']} (**₹{v['price']}**)")
                                if int(v["id"]) != sid:
                                    vc2.button("खोलें ➡️", key=f"gv_{v['id']}", on_click=go_book_cb, args=(int(v["id"]),), use_container_width=True)

                with col_r:
                    st.markdown('<div class="sm-buy-box">', unsafe_allow_html=True)
                    norm_p = safe_int(item["price"], 0)
                    bp = safe_int(rget(item, "bundle_price", 0), 0) or max(500, norm_p * 2)
                    st.markdown(f"### ₹{norm_p:,}")
                    st.caption("🔒 **Instant In-App Library Access** (डाउनलोड बंद — केवल ऐप में पढ़ें)")
                    if is_self_seller:
                        st.info("✍️ यह आपकी अपनी प्रकाशित पुस्तक है।")
                    elif has_purchased or sub_ok:
                        st.success("🔓 **यह पुस्तक आपकी Library में अनलॉक है!** नीचे रीडर में पढ़ें।")
                    else:
                        st.button("👑 ₹49 से सब्सक्रिप्शन में पढ़ें", key=f"bv_sub_cta_{sid}", on_click=go_page_cb, args=("subscriptions",), type="secondary", use_container_width=True)
                        allow_excl = safe_int(rget(item, "copy_match_pct", 0), 0) < 35
                        lic_opts = [f"📘 Buy Now (eBook) — ₹{norm_p:,}"]
                        if allow_excl:
                            lic_opts.append(f"💎 Buy Full Series / Exclusive — ₹{bp:,}")
                        lic_sel = st.radio("खरीद विकल्प:", lic_opts, key=f"lic_r_{sid}")
                        lic_type = "exclusive" if "💎" in lic_sel else "standard"
                        base_p = bp if lic_type == "exclusive" else norm_p
                        res_busy = (lic_type == "exclusive" and safe_int(rget(item, "exclusive_reserve_until", 0), 0) > int(time.time()) and safe_int(rget(item, "exclusive_reserve_by", 0), 0) != (int(user["id"]) if user else -1))
                        if res_busy:
                            st.warning("⏳ यह Exclusive पैक 10 मिनट के लिए रिज़र्व है।")
                        else:
                            cp_in = st.text_input("🎟️ कूपन कोड (वैकल्पिक):", key=f"cp_in_{sid}")
                            disc = apply_coupon_discount(base_p, cp_in)
                            pay_price = int(disc["final_price"])
                            if disc["note"]:
                                st.info(disc["note"])
                            if user and st.button("🛒 Add to Cart", key=f"atc_{sid}", use_container_width=True):
                                with db_session() as c:
                                    c.execute("INSERT OR IGNORE INTO cart_items (user_id,script_id,license_type,created_at) VALUES (?,?,?,?)", (int(user["id"]), sid, lic_type, now_str()))
                                st.toast("✅ कार्ट में जुड़ गया!", icon="🛒")

                            def_ph = clean_phone(user["whatsapp"]) if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                            if HAS_RZP:
                                with st.form(f"rzp_b_{sid}"):
                                    rn = st.text_input("पूरा नाम*", value=(user["name"] if user else ""))
                                    rw = st.text_input("10-अंकों का WhatsApp*", value=def_ph)
                                    if st.form_submit_button(f"⚡ Buy Now (eBook) — ₹{pay_price:,}", type="primary", use_container_width=True):
                                        cw = clean_phone(rw)
                                        if rn.strip() and len(cw) == 10:
                                            sp = st.empty()
                                            sp.markdown(spinner_html("Razorpay पेमेंट लिंक बन रहा है..."), unsafe_allow_html=True)
                                            with db_session() as c:
                                                if lic_type == "exclusive":
                                                    c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]) if user else 0, int(time.time()) + RESERVE_LOCK_SECONDS, sid))
                                                oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,20,0,0,?,'pending',?)",
                                                                (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", pay_price, base_p, disc["coupon_code"], disc["coupon_disc"], pay_price, now_str()))
                                            ok, ld = rzp_link(pay_price, item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                            sp.empty()
                                            if ok and ld.get("short_url"):
                                                with db_session() as c:
                                                    c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (str(ld["id"]), oid))
                                                st.session_state[f"rzp_wait_{sid}"] = (oid, ld["id"], ld["short_url"], rn.strip(), pay_price)
                                            else:
                                                st.error(f"Razorpay त्रुटि: {ld}")
                                        else:
                                            st.error("⚠️ सही नाम और 10-अंकों का मोबाइल नंबर डालें।")
                                if st.session_state.get(f"rzp_wait_{sid}"):
                                    roid, rpl, rurl, rbn, ramt = st.session_state[f"rzp_wait_{sid}"]
                                    st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary", use_container_width=True)
                                    if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                                        ok_v, pid, msg_v = verify_rzp_payment_server(rpl, int(ramt), "SM_", RZP_ID, RZP_SEC)
                                        if ok_v:
                                            approve_order_db(roid, pid)
                                            st.session_state.unlocked[sid] = rbn
                                            st.session_state.pop(f"rzp_wait_{sid}", None)
                                            st.rerun()
                                        else:
                                            st.warning(f"⏳ {msg_v}")
                            else:
                                ok_g, ss_b64, bu = _manual_pay_gate(f"bk_gate_{sid}", ADM_UPI, pay_price, f"SM_{sid}", f"bk_{sid}")
                                if ok_g:
                                    bn = st.text_input("नाम*", value=(user["name"] if user else ""), key=f"bn_{sid}")
                                    bw = st.text_input("10-अंकों का WhatsApp*", value=def_ph, key=f"bw_{sid}")
                                    b_ref = st.text_input("रिफंड PhonePe / UPI*", value=def_ph, key=f"bref_{sid}")
                                    if st.button("✅ पेमेंट प्रूफ सबमिट करें", key=f"bsub_{sid}", type="primary", use_container_width=True):
                                        cw, ok_u, res_u = clean_phone(bw), *is_valid_utr(bu)
                                        if not (bn.strip() and len(cw) == 10 and b_ref.strip()):
                                            st.error("⚠️ नाम, WhatsApp व रिफंड विवरण भरें।")
                                        elif not ok_u:
                                            st.error(res_u)
                                        else:
                                            with db_session() as c:
                                                if is_utr_used_anywhere(c, res_u):
                                                    st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                                else:
                                                    if lic_type == "exclusive":
                                                        c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]) if user else 0, int(time.time()) + RESERVE_LOCK_SECONDS, sid))
                                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,refund_phone,refund_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,20,0,0,?,'pending',?,'none',?,?)",
                                                                    (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, res_u, pay_price, base_p, disc["coupon_code"], disc["coupon_disc"], pay_price, b_ref.strip(), ss_b64, now_str()))
                                                    save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="Manual UPI")
                                                    st.session_state[f"bk_gate_{sid}"] = False
                                                    invalidate_user_cache()
                                                    st.success("✅ ऑर्डर Pending में सबमिट! अप्रूव होते ही Library में अनलॉक होगा।")
                                                    st.rerun()

                    pb_p, pod_u = safe_int(rget(item, "paperback_price", 0), 0), str(rget(item, "pod_link", "") or "").strip()
                    if ENABLE_HARDCOPY and pb_p > 0 and pod_u.startswith(("http://", "https://")):
                        st.write("---")
                        st.markdown(f"**📦 Paperback (Hard Copy):** ₹{pb_p:,}")
                        st.link_button("📦 Order Hard Copy", pod_u, type="secondary", use_container_width=True)
                    st.markdown("</div>", unsafe_allow_html=True)

                if has_purchased or sub_ok or is_self_seller:
                    st.write("---")
                    st.markdown("### 📖 सुरक्षित इन-ऐप रीडर (डाउनलोड बंद)")
                    render_paginated_reader(item, user, key_prefix="bv_rdr")
                    if user and not is_self_seller:
                        with st.form(f"rev_f_{sid}"):
                            rt, cm = st.slider("⭐ इस पुस्तक को रेटिंग दें (1–5)", 1, 5, 5), st.text_input("रिव्यू लिखें (वैकल्पिक)")
                            if st.form_submit_button("⭐ रेटिंग सेव करें"):
                                if cm.strip() and len(cm.strip()) < 3:
                                    st.error("⚠️ कृपया सही रिव्यू लिखें।")
                                else:
                                    with db_session() as c:
                                        c.execute("INSERT INTO reviews (script_id,buyer_id,buyer_name,rating,comment,created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(script_id,buyer_id) DO UPDATE SET rating=excluded.rating, comment=excluded.comment", (sid, int(user["id"]), user["name"], int(rt), cm.strip(), now_str()))
                                        agg = c.execute("SELECT AVG(rating) AS av, COUNT(*) AS cnt FROM reviews WHERE script_id=?", (sid,)).fetchone()
                                        c.execute("UPDATE scripts SET avg_rating=?, rating_count=? WHERE id=?", (round(float(agg["av"] or 0), 2), int(agg["cnt"] or 0), sid))
                                    safe_clear_caches()
                                    st.success("✅ रेटिंग सेव!")
                                    st.rerun()

    elif cur_pg == "author_profile" and st.session_state.author_id:
        aid = int(st.session_state.author_id)
        st.button("⬅️ स्टोर पर वापस जाएं", key="back_home_auth", on_click=go_page_cb, args=("home",))
        prof, a_items = get_author_info_cached(aid)
        rk_lbl, rk_bg, rk_fg = get_creator_rank_badge(prof.get("follower_count", 0))
        ver_html = ' <span class="sm-badge">✓ Verified Author</span>' if safe_int(prof.get("is_verified_creator"), 0) == 1 else ""
        a_nm = html.escape(str(prof.get("pen_name") or prof.get("name") or "लेखक"))
        a_bio = html.escape(str(prof.get("bio") or ""))
        a_flw = prof.get("follower_count", 0)
        st.markdown(f'<div style="background:#F8FAFC;border:1px solid #D1D5DB;border-left:4px solid #FF9900;border-radius:12px;padding:1rem;margin-bottom:0.8rem;"><h3>{a_nm}{ver_html}</h3><span style="background:{rk_bg};color:{rk_fg};padding:3px 10px;border-radius:12px;font-weight:800;font-size:0.78rem;">{rk_lbl} • 👥 {a_flw} फ़ॉलोअर्स</span><p style="margin-top:6px;">{a_bio}</p></div>', unsafe_allow_html=True)
        if user and int(user["id"]) != aid:
            with db_session() as c:
                is_f = bool(c.execute("SELECT id FROM follows WHERE follower_id=? AND creator_id=?", (int(user["id"]), aid)).fetchone())
            if st.button(("Following ✓" if is_f else "➕ Follow करें"), key=f"flw_{aid}", type=("secondary" if is_f else "primary")):
                toggle_follow_creator(int(user["id"]), aid)
                st.rerun()
        st.markdown("### 📚 लेखक की प्रकाशित किताबें")
        for r in a_items:
            r_code = html.escape(str(r.get("book_code") or ""))
            r_tit = html.escape(str(r["title"]))
            r_desc = html.escape(str(r.get("description") or r.get("preview", "")[:120]))
            r_pg = safe_int(r.get("page_count"), 1)
            r_rat = float(r.get("avg_rating") or 0)
            st.markdown(
                f'<div class="sm-kdp-card">{cover_html_tag(r, "sm-kdp-cov")}'
                f'<div class="sm-kdp-info"><span class="sm-badge">{r_code}</span>'
                f'<div style="font-size:1.05rem;font-weight:800;margin:4px 0;">{r_tit}</div>'
                f'<div style="font-size:0.82rem;color:#4B5563;">{r_desc}</div>'
                f'<div style="font-size:0.85rem;font-weight:800;color:#1A73E8;margin-top:6px;">₹{r["price"]} • 📄 {r_pg} पेज • ⭐ {r_rat:.1f}</div>'
                f'</div></div>',
                unsafe_allow_html=True,
            )
            st.button("📖 खोलें / खरीदें ➡️", key=f"ab_{r['id']}", on_click=go_book_cb, args=(int(r["id"]),), type="primary")

    elif cur_pg == "create":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;">➕ नई ई-बुक, सीरीज़ या वैल्यू बंडल प्रकाशित करें</div><div style="font-size:0.8rem;color:#4B5563;">दैनिक सीमा: 5 पुस्तकें • कवर ≤30 KB WebP • अंड-शंड/कॉपीराइट फ़िल्टर सक्रिय</div></div></div>', unsafe_allow_html=True)
        pop_nid = st.session_state.pop("_create_popup_id", None)
        if pop_nid:
            st.success(f"✅ सबमिट सफल! आपकी पुस्तक (`SM-{int(pop_nid):04d}`) एडमिन रिव्यू में भेज दी गई है।")
        if not user:
            render_login_with_consent("crt", set_cookie_val)
        else:
            with db_session() as c:
                today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_str() + "%")).fetchone()["cnt"])
                my_approved = [dict(x) for x in c.execute("SELECT id, book_code, title FROM scripts WHERE seller_id=? AND status='approved'", (int(user["id"]),)).fetchall()]
            fv, auth_disp = int(st.session_state.docx_up_ver), str(rget(user, "pen_name", "") or user["name"])
            st.info(f"✍️ लेखक: **{auth_disp}** | आज अपलोड: **{today_cnt}/{MAX_DAILY_UPLOADS}**")
            if today_cnt >= MAX_DAILY_UPLOADS:
                st.error(f"🚫 आज की दैनिक सीमा ({MAX_DAILY_UPLOADS}/{MAX_DAILY_UPLOADS}) पूरी हो गई है।")
            else:
                if today_cnt >= NORMAL_DAILY_UPLOADS:
                    st.warning("⚠️ यह आज की 4थी/5वीं पुस्तक है — इसकी बिक्री का 90% ऐप/GSTC व 10% लेखक को मिलेगा।")
                itype = st.radio("प्रकार*", CATALOG_TYPES, horizontal=True, key=f"create_type_{fv}")
                bundle_ids = []
                if itype == "Value Bundle" and my_approved:
                    b_opts = {f"{x.get('book_code') or x['id']} — {x['title'][:35]}": str(x["id"]) for x in my_approved}
                    b_sel = st.multiselect("इस बंडल में शामिल अपनी किताबें चुनें:", list(b_opts.keys()), key=f"crt_bndl_{fv}")
                    bundle_ids = [b_opts[k] for k in b_sel]

                u1, u2 = st.columns(2)
                u_pdf = u1.file_uploader("📕 PDF से टेक्स्ट निकालें (≤5 MB, DB में PDF सेव नहीं होगी)", type=["pdf"], key=f"pdf_up_{fv}")
                u_docx = u2.file_uploader("📄 Word (.docx) से टेक्स्ट निकालें (≤2 MB)", type=["docx"], key=f"docx_up_{fv}")
                if u_pdf is not None:
                    if len(u_pdf.getvalue()) > MAX_PDF_BYTES:
                        st.error("🚫 PDF 5 MB से बड़ी है।")
                    else:
                        psig = f"pdf:{fv}:{u_pdf.name}:{len(u_pdf.getvalue())}"
                        if st.session_state.get("_last_up_sig") != psig:
                            ok_p, res_p = extract_pdf_text(u_pdf.getvalue())
                            if ok_p:
                                st.session_state[f"create_content_{fv}"] = " ".join(res_p.split()[:MAX_CONTENT_WORDS])
                                st.session_state["_last_up_sig"] = psig
                                st.success("✅ PDF से टेक्स्ट निकाला गया (1 GB DB बचत हेतु भारी PDF फ़ाइल स्टोर नहीं की गई)!")
                            else:
                                st.error(res_p)
                if u_docx is not None and HAS_DOCX and len(u_docx.getvalue()) <= MAX_DOCX_BYTES:
                    dsig = f"docx:{fv}:{u_docx.name}:{len(u_docx.getvalue())}"
                    if st.session_state.get("_last_up_sig") != dsig:
                        try:
                            ext = extract_docx_text(u_docx.getvalue())
                            if ext.strip():
                                st.session_state[f"create_content_{fv}"] = " ".join(ext.split()[:MAX_CONTENT_WORDS])
                                st.session_state["_last_up_sig"] = dsig
                                st.success("✅ .docx से टेक्स्ट भरा गया!")
                        except Exception:
                            st.error("⚠️ .docx फ़ाइल पढ़ने में त्रुटि हुई।")

                s1, s2, s3 = st.columns([1.8, 0.8, 1.2])
                sname = s1.text_input("सीरीज़ / बंडल नाम (वैकल्पिक)", key=f"create_sn_{fv}")
                vno = s2.number_input("Vol No.", 1, 100, 1, 1, key=f"create_vn_{fv}")
                ilang = s3.selectbox("भाषा*", LANGUAGES, key=f"create_lang_{fv}")
                isub = st.selectbox("विषय / श्रेणी*", SUBJECTS, key=f"create_sub_{fv}")
                c1, c2 = st.columns(2)
                iprice = c1.number_input("ई-बुक कीमत (₹)*", 10, 50000, 49, 10, key=f"create_price_{fv}")
                ibundle_p = c2.number_input("Exclusive / Full Series कीमत (₹, ≥500)*", min_value=500, value=999, step=50, key=f"create_bp_{fv}")
                pb_price, pod_url = 0, ""
                if ENABLE_HARDCOPY:
                    hc1, hc2 = st.columns(2)
                    pb_price = hc1.number_input("Hard Copy / Paperback कीमत (₹)*", min_value=int(iprice) + 20, value=int(iprice) + 150, step=10, key=f"create_pb_{fv}")
                    pod_url = hc2.text_input("Print-on-Demand (POD) लिंक*", placeholder="https://...", key=f"create_pod_{fv}")

                ititle = st.text_input("शीर्षक / Book Title* (≥5 अक्षर, 2+ शब्द)", key=f"create_title_{fv}")
                idesc = st.text_area("पूरा विवरण (Description)* (≥25 अक्षर)", height=70, key=f"create_desc_{fv}")
                iprev = st.text_area("मुफ़्त सैंपल (Read Free Sample)* (≥80 अक्षर)", height=85, key=f"create_prev_{fv}")
                icontent = st.text_area("पूरी किताब का टेक्स्ट (≥150 से 50,000 शब्द)*", height=180, key=f"create_content_{fv}")
                wpp, max_pp = max(50, safe_int(get_set("words_per_page", "250"), 250)), max(10, safe_int(get_set("max_price_per_page", "100"), 100))
                wc_live = len(icontent.split())
                pc_live = max(1, math.ceil(wc_live / wpp)) if wc_live else 1
                st.caption(f"📊 शब्द: **{wc_live:,}** | अनुमानित पेज: **{pc_live}** | अधिकतम अनुमत कीमत: **₹{pc_live * max_pp:,}**")
                u_cov = st.file_uploader("🖼️ कवर फोटो (Auto WebP ≤30 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
                is_ai = st.checkbox("🤖 यह पुस्तक AI की मदद से बनी है", key=f"create_ai_{fv}")
                zt_ok = st.checkbox("⚖️ मैं Zero-Tolerance व IT Act Section 79 शर्तें स्वीकार करता हूँ।", key=f"create_zt_{fv}")

                if st.button("🚀 जांच कर प्रकाशित करें", key=f"create_subm_{fv}", type="primary", use_container_width=True):
                    if not zt_ok:
                        st.error("⚠️ कृपया कानूनी सहमति चेकबॉक्स पर टिक करें।")
                    elif wc_live > MAX_CONTENT_WORDS:
                        st.error(f"🚫 अधिकतम {MAX_CONTENT_WORDS:,} शब्द सीमा।")
                    elif int(iprice) > pc_live * max_pp:
                        st.error(f"🚫 प्रति-पेज सीमा: {pc_live} पेज के लिए अधिकतम कीमत ₹{pc_live * max_pp:,} है।")
                    else:
                        cov_b64 = ""
                        if u_cov is not None and HAS_PIL:
                            try:
                                cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES)
                            except Exception:
                                st.error("❌ कवर इमेज फ़ाइल करप्ट या अमान्य है।")
                                st.stop()
                        with db_session() as c:
                            other_rows = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                        ok_v, errs, sim_pct, m_sid, m_uid, _ = validate_book_submission(
                            ititle, idesc, ilang, iprev, icontent, int(iprice), int(ibundle_p),
                            int(pb_price), pod_url, ENABLE_HARDCOPY, existing_rows=other_rows,
                        )
                        if not ok_v:
                            for er in errs:
                                st.error(er)
                        else:
                            ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest()
                            with db_session() as c:
                                if c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone():
                                    st.error("⚠️ यह पुस्तक पहले से अपलोड है!")
                                else:
                                    tier_val = 4 if today_cnt >= NORMAL_DAILY_UPLOADS else 1
                                    nid = db_insert(
                                        c,
                                        "INSERT INTO scripts (seller_id,item_type,series_name,volume_no,bundle_books,subject,category,language,description,title,author,price,bundle_price,paperback_price,pod_link,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,is_ai_generated,word_count,page_count,copy_match_pct,copy_orig_script_id,copy_orig_author_id,daily_upload_tier,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?,?)",
                                        (int(user["id"]), itype, sname.strip(), int(vno), ",".join(bundle_ids), isub, isub, ilang, idesc.strip(), ititle.strip(), auth_disp, int(iprice), (int(ibundle_p) if sim_pct < 35 else 0), int(pb_price), pod_url.strip(), iprev.strip(), compress_content_zlib(icontent), ch, str(user["whatsapp"]), str(user["upi_id"] or ""), cov_b64, 1 if is_ai else 0, wc_live, pc_live, sim_pct, m_sid or None, m_uid or None, tier_val, now_str()),
                                    )
                                    c.execute("UPDATE scripts SET book_code=? WHERE id=?", (f"SM-{nid:04d}", nid))
                                    safe_clear_caches()
                                    invalidate_user_cache()
                                    st.session_state.docx_up_ver = fv + 1
                                    st.session_state._create_popup_id = nid
                                    st.rerun()

    elif cur_pg == "library":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;">📚 My Library (केवल इन-ऐप रीडिंग)</div><div style="font-size:0.8rem;color:#4B5563;">अनलॉक की गई किताबें, रीडिंग प्रोग्रेस, बुकमार्क व Locked/Unlocked स्थिति</div></div></div>', unsafe_allow_html=True)
        if sub_ok:
            st.success(f"👑 **सक्रिय सब्सक्रिप्शन:** {sub_txt}")
        else:
            st.info("🔒 कोई सक्रिय सब्सक्रिप्शन नहीं है। खरीदी हुई किताबें नीचे अनलॉक मिलेंगी (या ₹49 में सभी अनलॉक करें)।")

        if not user:
            with st.expander("🔎 Guest खरीदार? मोबाइल नंबर व Unlock Code से अपनी किताब खोलें", expanded=True):
                gph = st.text_input("खरीदारी वाला 10-अंकों का मोबाइल*", max_chars=10, key="gst_ph")
                gcd = st.text_input("Unlock Code (जैसे SM-A1B2C3)*", key="gst_cd")
                if st.button("🔓 किताब खोलें", key="gst_btn", type="primary"):
                    g_rows = get_guest_orders_by_phone(gph, gcd)
                    if not g_rows:
                        st.error("❌ इस मोबाइल व अनलॉक कोड से कोई अप्रूव्ड ऑर्डर नहीं मिला।")
                    else:
                        for gr in g_rows:
                            st.session_state.unlocked[int(gr["script_id"])] = gr["buyer_name"]
                        st.success("✅ किताब अनलॉक हो गई! नीचे पढ़ें।")
            for gid in list(st.session_state.unlocked.keys()):
                gb = get_book_by_id_cached(int(gid))
                if gb:
                    with st.expander(f"📖 {gb['title']} (`{gb.get('book_code','')}`)", expanded=True):
                        render_paginated_reader(gb, None, key_prefix="gst_r")
            st.write("---")
            render_login_with_consent("lib", set_cookie_val)
        else:
            lt1, lt2, lt3 = st.tabs(["🔓 अनलॉक व खरीदी हुई", "🔖 बुकमार्क्स व प्रोग्रेस", "🔒 सभी किताबें (Locked/Unlocked)"])
            all_live = get_approved_books_cached()
            with db_session() as c:
                my_o = c.execute("SELECT * FROM orders WHERE buyer_id=? OR buyer_whatsapp=? ORDER BY id DESC", (user["id"], user["whatsapp"])).fetchall()
                prog_rows = [dict(x) for x in c.execute("SELECT rp.*, s.title, s.book_code FROM reading_progress rp LEFT JOIN scripts s ON rp.script_id=s.id WHERE rp.user_id=? ORDER BY rp.last_read_at DESC", (int(user["id"]),)).fetchall()]
            bms = get_user_bookmarks(int(user["id"]))

            with lt1:
                if my_o:
                    st.markdown("#### 🧾 मेरे ऑर्डर्स")
                    for o in my_o:
                        with st.container(border=True):
                            oc1, oc2 = st.columns([2.8, 1])
                            oc1.write(f"**#{o['id']} — {o['script_title']}** (₹{o['amount']}) — **{o['payment_status'].upper()}** | Invoice: `{rget(o,'invoice_no','-')}`")
                            if o["payment_status"] == "approved":
                                oc2.button("📖 पढ़ें", key=f"lo_rd_{o['id']}", on_click=go_book_cb, args=(int(o["script_id"]),), type="primary", use_container_width=True)
                            elif HAS_RZP and o["payment_status"] == "pending" and str(rget(o, "gateway_order_id", "")).strip():
                                if oc2.button("🔄 Verify", key=f"lo_vf_{o['id']}", use_container_width=True):
                                    ok_v, pid, msg_v = verify_rzp_payment_server(o["gateway_order_id"], int(o["amount"]), "SM_", RZP_ID, RZP_SEC)
                                    if ok_v:
                                        approve_order_db(int(o["id"]), pid)
                                        st.rerun()
                                    else:
                                        st.warning(f"⏳ {msg_v}")
                st.markdown("#### 📖 अनलॉक की हुई किताबें (इन-ऐप रीडर)")
                unlk_books = [b for b in all_live if sub_ok or int(b["id"]) in user_unlocked_ids]
                if not unlk_books:
                    st.info("अभी कोई अनलॉक की हुई किताब नहीं है।")
                for ub in unlk_books[:20]:
                    with st.expander(f"🔓 {ub.get('book_code','')} — {ub['title']} (✍️ {ub['author']})"):
                        full_bk = get_book_by_id_cached(int(ub["id"]))
                        if full_bk:
                            render_paginated_reader(full_bk, user, key_prefix="lib_r")

            with lt2:
                st.markdown("#### 🕒 Reading History & Progress")
                if not prog_rows:
                    st.info("अभी कोई रीडिंग प्रोग्रेस नहीं है।")
                for pr in prog_rows:
                    pc1, pc2 = st.columns([3, 1])
                    pc1.write(f"• **`{pr.get('book_code') or '-'}` {pr.get('title') or '-'}** — पेज **{pr['current_page']} / {pr['total_pages']}** ({pr['last_read_at']})")
                    pc2.button("जारी रखें ➡️", key=f"pr_go_{pr['script_id']}", on_click=go_book_cb, args=(int(pr["script_id"]),), use_container_width=True)
                st.write("---")
                st.markdown("#### 🔖 मेरे बुकमार्क्स")
                if not bms:
                    st.info("अभी कोई बुकमार्क नहीं है।")
                for bm in bms:
                    bc1, bc2 = st.columns([3, 1])
                    bc1.write(f"• **`{bm.get('book_code') or '-'}` {bm.get('title') or '-'}** — **पेज {bm['page_no']}** ({bm['created_at']})")
                    bc2.button("खोलें ➡️", key=f"bm_go_{bm['id']}", on_click=go_book_cb, args=(int(bm["script_id"]),), use_container_width=True)

            with lt3:
                for b in all_live[:40]:
                    bid = int(b["id"])
                    unlk = sub_ok or (bid in user_unlocked_ids) or (int(b["seller_id"]) == int(user["id"]))
                    c1, c2 = st.columns([3, 1])
                    c1.write(f"{'🔓 **Unlocked**' if unlk else '🔒 **Locked**'} — `{b.get('book_code','')}` **{b['title']}** (₹{b['price']})")
                    c2.button(("पढ़ें ➡️" if unlk else f"₹{b['price']} खरीदें"), key=f"lstat_{bid}", on_click=go_book_cb, args=(bid,), type=("secondary" if unlk else "primary"), use_container_width=True)

    elif cur_pg == "reports":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 48)}<div><div style="font-size:1.2rem;font-weight:800;">📚 Author Bookshelf & Sales Dashboard</div><div style="font-size:0.8rem;color:#4B5563;">हर किताब की बिक्री, वेरिफाइड पेज व्यू, कमाई और 1-क्लिक एडिट/मैनेज</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("rep", set_cookie_val)
        else:
            uid = int(user["id"])
            with db_session() as c:
                my_books = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (uid, user["whatsapp"])).fetchall()]
                my_sales = [dict(x) for x in c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (uid, user["whatsapp"])).fetchall()]
                tot_vpgs = int(c.execute("SELECT COUNT(*) AS cnt FROM page_reads WHERE seller_id=?", (uid,)).fetchone()["cnt"])
                sub_roy_p = int(c.execute("SELECT COALESCE(SUM(settled_paise),0) AS sm FROM page_reads WHERE seller_id=? AND settled=1", (uid,)).fetchone()["sm"])
                sales_by_bk = {int(r["script_id"]): safe_int(r["tot_p"], 0) for r in c.execute("SELECT script_id, SUM(COALESCE(NULLIF(seller_paise,0), seller_earning*100)) AS tot_p FROM orders WHERE seller_id=? AND payment_status='approved' GROUP BY script_id", (uid,)).fetchall()}
                roy_by_bk = {int(r["script_id"]): safe_int(r["tot_p"], 0) for r in c.execute("SELECT script_id, SUM(settled_paise) AS tot_p FROM page_reads WHERE seller_id=? AND settled=1 GROUP BY script_id", (uid,)).fetchall()}
                my_wds = c.execute("SELECT * FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)).fetchall()

            avail_p = safe_int(rget(user, "pending_payout_paise", 0), 0)
            tot_e_p = safe_int(rget(user, "total_earned_paise", 0), 0)
            dir_p = sum(sales_by_bk.values())
            st.markdown(
                f'<div class="sm-kpi-grid">'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">📖 Verified Pages Read</div><div class="sm-kpi-val" style="color:#1A73E8;">{tot_vpgs:,}</div></div>'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">👑 Sub Royalty</div><div class="sm-kpi-val" style="color:#047857;">{fmt_paise(sub_roy_p)}</div></div>'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">🛒 Direct Sales</div><div class="sm-kpi-val">{fmt_paise(dir_p)}</div></div>'
                f'<div class="sm-kpi-card" style="border:2px solid #FF9900;"><div class="sm-kpi-lbl">💰 Available Balance</div><div class="sm-kpi-val" style="color:#B45309;">{fmt_paise(avail_p)}</div></div>'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">🏆 Total Earned</div><div class="sm-kpi-val">{fmt_paise(tot_e_p)}</div></div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.button("🏦 KYC व पेआउट / Withdrawal पेज खोलें", key="rep_go_pay", on_click=go_page_cb, args=("payouts",), type="primary")

            st.write("---")
            st.markdown("### 📚 मेरी Bookshelf (एक-एक किताब व ठीक सामने उसकी बिक्री)")
            k1, k2, k3 = st.columns([1.1, 1.1, 1.8])
            k_sort = k1.selectbox("Sort by", ["नई किताबें", "ज़्यादा बिक्री", "ज़्यादा पेज व्यू"], key="kdp_srt")
            k_filt = k2.selectbox("Filter by", ["All", "Live", "In review", "Hidden", "Rejected"], key="kdp_flt")
            k_q = k3.text_input("Search by title or Book Code (SM-0001)", placeholder="नाम या कोड लिखें...", key="kdp_q").strip().lower()

            if k_sort == "ज़्यादा बिक्री":
                my_books = sorted(my_books, key=lambda x: safe_int(x.get("unlocks_count"), 0), reverse=True)
            elif k_sort == "ज़्यादा पेज व्यू":
                my_books = sorted(my_books, key=lambda x: safe_int(x.get("sub_page_reads"), 0), reverse=True)

            for bk in my_books:
                bid = int(bk["id"])
                bcode = str(bk.get("book_code") or f"SM-{bid:04d}")
                st_raw = str(bk.get("status") or "pending").lower()
                if k_q and not (k_q in bcode.lower() or k_q in str(bk.get("title", "")).lower() or k_q == str(bid)):
                    continue
                if k_filt == "Live" and st_raw != "approved":
                    continue
                if k_filt == "In review" and st_raw != "pending":
                    continue
                if k_filt == "Hidden" and st_raw != "hidden":
                    continue
                if k_filt == "Rejected" and st_raw != "rejected":
                    continue

                rej_r = str(bk.get("reject_reason") or "")
                st_disp = "🟢 Live" if st_raw == "approved" else ("🟡 In Review" if st_raw == "pending" else ("🙈 Hidden" if st_raw == "hidden" else f"🔴 Rejected ({rej_r})"))
                bk_sales = safe_int(bk.get("unlocks_count"), 0)
                bk_reads = safe_int(bk.get("sub_page_reads"), 0)
                bk_earn_p = sales_by_bk.get(bid, 0) + roy_by_bk.get(bid, 0)
                sname = str(bk.get("series_name") or "").strip()
                vol_n = safe_int(bk.get("volume_no"), 1)
                series_html = f'<div style="font-size:0.76rem;color:#1A73E8;">Book in {html.escape(sname)} (Vol.{vol_n})</div>' if sname else ""
                bk_tit = html.escape(str(bk["title"]))
                bk_auth = html.escape(str(bk["author"]))
                bk_lang = html.escape(str(bk.get("language", "")))

                st.markdown(
                    f'<div class="sm-kdp-card">{cover_html_tag(bk, "sm-kdp-cov")}'
                    f'<div class="sm-kdp-info">'
                    f'<span class="sm-badge">{html.escape(bcode)}</span> <span style="font-size:0.78rem;font-weight:700;">{st_disp}</span>'
                    f'{series_html}'
                    f'<div style="font-size:1.02rem;font-weight:800;margin:3px 0;">{bk_tit}</div>'
                    f'<div style="font-size:0.8rem;color:#4B5563;">by {bk_auth} • {bk_lang} • ✅ Subscription Enrolled</div>'
                    f'</div>'
                    f'<div class="sm-kdp-stats">'
                    f'<div>💵 कीमत: <b>₹{bk["price"]}</b></div>'
                    f'<div>🛒 कुल बिक्री: <b style="color:#1A73E8;">{bk_sales}</b></div>'
                    f'<div>📖 सब्सक्रिप्शन पेज व्यू: <b style="color:#047857;">{bk_reads}</b></div>'
                    f'<div>💰 किताब की कमाई: <b style="color:#B45309;">{fmt_paise(bk_earn_p)}</b></div>'
                    f'</div></div>',
                    unsafe_allow_html=True,
                )
                act1, act2, act3 = st.columns(3)
                if st_raw != "pending" and safe_int(bk.get("is_sold_out"), 0) == 0:
                    if act1.button("✏️ Manage / Edit", key=f"kdp_ed_{bid}", type="secondary", use_container_width=True):
                        st.session_state.lib_edit_sid = None if st.session_state.lib_edit_sid == bid else bid
                        st.rerun()
                    if st_raw in ("approved", "hidden") and act2.button(("👁️ Show Live" if st_raw == "hidden" else "🙈 Hide"), key=f"kdp_hd_{bid}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE scripts SET status=? WHERE id=? AND seller_id=?", ("approved" if st_raw == "hidden" else "hidden", bid, uid))
                        safe_clear_caches()
                        st.rerun()
                    if act3.button("🗑️ Delete", key=f"kdp_dl_{bid}", type="secondary", use_container_width=True):
                        _, dmsg = delete_user_script(bid, uid, user["whatsapp"], str(bk.get("cover_path") or ""))
                        st.toast(dmsg)
                        st.rerun()
                if st.session_state.lib_edit_sid == bid:
                    render_live_edit_form(bk, "led", "lib_edit_sid", is_admin_mode=False)

            if my_sales:
                st.write("---")
                st.markdown("#### 🧾 डायरेक्ट बिक्री विवरण")
                r_html = [f"<tr><td>{o['invoice_no'] or ('#'+str(o['id']))}</td><td>{html.escape(str(o['script_title'])[:20])}</td><td>₹{o['amount']}</td><td>₹{o['admin_cut']}</td><td>₹{rget(o,'gstc_amount',0)}</td><td>{fmt_paise(rget(o,'gateway_fee_paise',0))}</td><td style='color:#047857;font-weight:800;'>{fmt_paise(rget(o,'seller_paise',0) or int(o['seller_earning'])*100)}</td></tr>" for o in my_sales]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Invoice</th><th>पुस्तक</th><th>बिक्री</th><th>ऐप</th><th>GSTC</th><th>GW शुल्क</th><th>शुद्ध कमाई</th></tr></thead><tbody>" + "".join(r_html) + "</tbody></table></div>", unsafe_allow_html=True)

            if my_wds:
                st.markdown("#### 💸 Withdrawal Requests व भुगतान इतिहास")
                for w in my_wds:
                    st.write(f"• **#{w['id']} ₹{w['amount']}** — **{w['status']}** ({w['created_at']})")
    else:
        render_extra_pages(cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, go_page_cb, render_live_edit_form, set_cookie_val, remove_cookie_val)

try:
    _main_router()
except Exception as main_err:
    if show_admin_tab or st.session_state.is_admin:
        st.error(f"⚠️ Admin/Debug Error: `{type(main_err).__name__}: {main_err}`")
    else:
        st.warning("⚠️ अस्थायी तकनीकी समस्या हुई। कृपया पेज रिफ्रेश करें या वापस Home पर जाएं।")

render_policies_footer(user, go_page_cb)

bn1, bn2, bn3 = st.columns([1, 0.72, 1.08])
bn1.button("🏠 Store", key="bnav_home", on_click=go_page_cb, args=("home",), type=("primary" if cur_pg == "home" else "secondary"), use_container_width=True)
bn2.button("＋", key="bnav_create", on_click=go_page_cb, args=("create",), type="primary", use_container_width=True)
bn3.button("📚 Library", key="bnav_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg in ("library", "profile") else "secondary"), use_container_width=True)