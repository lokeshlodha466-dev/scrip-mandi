import hashlib, html, math, os, re, secrets, time, urllib.parse
from datetime import timedelta, timezone
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="SCRIPT MANDI - Script & eBook Marketplace", page_icon="👑", layout="centered", initial_sidebar_state="auto")

from sm_backend import (
    APP_CSS, CHARS_PER_PAGE, COMM_RATE, CookieController, HAS_COOKIE, HAS_DOCX, HAS_PIL,
    HIDE_STREAMLIT_CHROME_CSS, HOME_PAGE_SIZE, IST_TZ, MAX_CONTENT_WORDS, MAX_COVER_BYTES,
    MAX_DAILY_UPLOADS, MAX_DOCX_BYTES, MAX_MONTHLY_EDITS, MAX_SCREENSHOT_BYTES,
    MENU_CATEGORIES, NORMAL_DAILY_UPLOADS, PAGE_READ_SECONDS, RESERVE_LOCK_SECONDS,
    SCRIPT_SUBCATS, SUBJECTS, activate_user_subscription, apply_referral_code_to_user,
    approve_order_db, calculate_discounted_price, check_copyright_cross_match, clean_phone,
    cleanup_old_refunded_orders, clear_script_caches, compress_cover_b64,
    credit_page_read_earning, cur_month_str, db_insert, db_session, delete_user_script,
    extract_docx_text, fmt_paise, fmt_wallet, generate_monthly_payouts,
    get_approved_scripts_cached, get_author_info_cached, get_creator_rank_badge,
    get_current_user, get_per_page_rate, get_script_by_id_cached, get_set, get_sub_price,
    get_user_notifications, has_active_sub, init_db, invalidate_user_cache, is_item_owner,
    is_utr_used_anywhere, is_valid_utr, make_qr_cached, normalize_cat_match, now_str,
    render_cover, render_header_logo_html, render_login_with_consent, render_policies_footer,
    render_protected_script_reader, render_user_refund_notice, render_yt_list_card, rget,
    rzp_check, rzp_link, save_order_proof_row, show_upload_popup, split_content_pages,
    svg_img_tag, today_str, toggle_follow_creator, verify_auth_token,
)
from sm_pages import _manual_pay_gate, render_extra_pages

init_db()
APP_IST_TZ = IST_TZ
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
        try: cookie_ctrl.set(name, val, max_age=days * 86400); time.sleep(0.25)
        except Exception: pass

def remove_cookie_val(name: str):
    if cookie_ctrl:
        try: cookie_ctrl.remove(name); time.sleep(0.25)
        except Exception: pass

for k, v in {
    "current_page": "home", "open_id": None, "author_id": None, "unlocked": {}, "is_admin": False,
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None, "wal_confirm_id": None,
    "menu_cat": "सभी आइटम", "home_sort": "नई पोस्ट", "home_limit": HOME_PAGE_SIZE,
    "rejecting_sid": None, "home_edit_sid": None, "lib_edit_sid": None, "adm_edit_sid": None,
    "sub_page_idx": 0, "read_timer_key": "", "read_timer_start": 0.0, "read_feedback": "",
    "guest_order_phones": {}, "pending_ref_code": "", "_mpay_checked": False,
    "show_share_box": False, "recently_viewed": [],
}.items():
    if k not in st.session_state: st.session_state[k] = v

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin": st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin": st.session_state.is_admin = True
if not (show_admin_tab or st.session_state.is_admin): st.markdown(HIDE_STREAMLIT_CHROME_CSS, unsafe_allow_html=True)

cleanup_old_refunded_orders()
if not st.session_state._mpay_checked:
    generate_monthly_payouts(force_run=False); st.session_state._mpay_checked = True

url_ref = str(st.query_params.get("ref", "")).strip().upper()
if url_ref and not st.session_state.pending_ref_code: st.session_state.pending_ref_code = url_ref

def go_page_cb(page_name: str):
    st.session_state.current_page, st.session_state.show_share_box = page_name, False
    for rk in ("open_id", "author_id", "wal_confirm_id", "home_edit_sid", "lib_edit_sid", "adm_edit_sid"):
        st.session_state[rk] = None

def go_cat_cb(cat_val: str):
    st.session_state.menu_cat, st.session_state.home_limit = cat_val, HOME_PAGE_SIZE; go_page_cb("home")

def go_book_cb(sid: int):
    st.session_state.current_page, st.session_state.open_id, st.session_state.show_share_box = "book_view", int(sid), False
    st.session_state.wal_confirm_id, st.session_state.sub_page_idx, st.session_state.read_timer_key, st.session_state.read_feedback = None, 0, "", ""
    rv = [x for x in st.session_state.recently_viewed if x != int(sid)]
    st.session_state.recently_viewed = ([int(sid)] + rv)[:6]

def go_author_cb(aid: int):
    st.session_state.current_page, st.session_state.author_id, st.session_state.show_share_box = "author_profile", int(aid), False
    st.session_state.open_id = st.session_state.wal_confirm_id = None

user, g_err = get_current_user(get_cookie_val)
if g_err: st.error(g_err)

if user and st.session_state.pending_ref_code and not rget(user, "referred_by", None):
    ok_r, msg_r = apply_referral_code_to_user(int(user["id"]), st.session_state.pending_ref_code)
    st.session_state.pending_ref_code = ""
    if ok_r: st.toast(msg_r, icon="🎁"); user, _ = get_current_user(get_cookie_val)

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
SAVED_COMM_RATE = int(float(get_set("commission_rate", str(COMM_RATE)) or COMM_RATE))
RZP_ID, RZP_SEC = (os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")), (os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret"))
HAS_RZP = bool(RZP_ID and RZP_SEC)
SUB_PRICE, PER_PAGE_RATE, cur_pg = get_sub_price(), get_per_page_rate(), st.session_state.current_page

def _share_inner():
    try: host_hdr = str(st.context.headers.get("Host", "") or "").strip()
    except Exception: host_hdr = ""
    base_url = f"https://{host_hdr}" if host_hdr else ""
    ref_code = str(rget(user, "referral_code", "") or "").strip() if user else ""
    share_url = f"{base_url}/?ref={ref_code}" if (base_url and ref_code) else (base_url or (f"?ref={ref_code}" if ref_code else "https://streamlit.app"))
    msg = f"🎬 Script Mandi पर हिंदी स्क्रिप्ट्स और ई-बुक्स पढ़ें व कमाएं! {('मेरा रेफ़रल कोड: ' + ref_code + ' (पहली 2 डील पर 20% छूट) ') if ref_code else ''}यहाँ देखें: {share_url}"
    if ref_code: st.success(f"🎁 आपका रेफ़रल कोड: **{ref_code}**")
    st.code(share_url, language=None)
    sc1, sc2 = st.columns(2)
    sc1.link_button("📲 WhatsApp शेयर", f"https://wa.me/?text={urllib.parse.quote(msg)}", type="primary", use_container_width=True)
    sc2.link_button("✈️ Telegram शेयर", f"https://t.me/share/url?url={urllib.parse.quote(share_url)}&text={urllib.parse.quote(msg)}", type="secondary", use_container_width=True)
    if st.button("✖️ बंद करें", key="cls_share_btn", use_container_width=True): st.session_state.show_share_box = False; st.rerun()

def render_live_edit_form(item_row: dict, key_pfx: str, state_key: str, is_admin_mode: bool = False):
    sid, cur_m = int(item_row["id"]), cur_month_str()
    if not is_admin_mode and str(item_row.get("status", "")).lower() == "pending":
        st.warning("🔒 यह रचना अभी एडमिन रिव्यू (Pending) में है — रिव्यू के दौरान एडिट बंद है।"); return
    if not is_admin_mode and int(item_row.get("is_sold_out") or 0) == 1:
        st.error("🔒 यह रचना Exclusive अधिकार में बिक चुकी है।"); return
    m_used = int(item_row.get("monthly_edits") or 0) if item_row.get("edit_month") == cur_m else 0
    with st.container(border=True):
        st.markdown(f"#### ✏️ पोस्ट एडिट करें (#{sid})")
        if not is_admin_mode and m_used >= MAX_MONTHLY_EDITS:
            st.error(f"🚫 इस महीने अधिकतम {MAX_MONTHLY_EDITS} एडिट हो चुके हैं।")
            if st.button("✖️ बंद करें", key=f"{key_pfx}_edcls_{sid}"): st.session_state[state_key] = None; st.rerun()
            return
        with st.form(f"{key_pfx}_edform_{sid}"):
            new_it = st.radio("प्रकार*", ["eBook", "Script"], index=(0 if item_row.get("item_type") == "eBook" else 1), horizontal=True)
            old_sc = str(item_row.get("sub_category") or "")
            new_sc = st.selectbox("उप-श्रेणी*", SCRIPT_SUBCATS, index=(SCRIPT_SUBCATS.index(old_sc) if old_sc in SCRIPT_SUBCATS else 0)) if new_it == "Script" else ""
            old_sub = str(item_row.get("subject") or SUBJECTS[0])
            c1, c2 = st.columns(2)
            new_sub = c1.selectbox("विषय*", SUBJECTS, index=(SUBJECTS.index(old_sub) if old_sub in SUBJECTS else 0))
            old_pr = int(item_row.get("price") or 99)
            new_pr = c2.number_input("कीमत (₹)*", 10, 50000, old_pr, 10)
            if new_pr >= 500: st.markdown('<span style="color:#DC2626;font-weight:700;font-size:0.8rem;">🔴 चेतावनी: ₹500+ उच्च मूल्य वर्ग!</span>', unsafe_allow_html=True)
            new_title = st.text_input("शीर्षक*", value=str(item_row.get("title") or ""))
            new_prev = st.text_area("विवरण*", value=str(item_row.get("preview") or ""), height=85)
            with db_session() as c: full_row = c.execute("SELECT full_content FROM scripts WHERE id=?", (sid,)).fetchone()
            orig_full = str(full_row["full_content"] if full_row else "")
            new_full = st.text_area("पूरा कंटेंट*", value=orig_full, height=160)
            new_enr = st.checkbox("👑 Subscription में शामिल करें", value=(int(item_row.get("is_enrolled_sub") or 0) == 1))
            ec1, ec2 = st.columns(2)
            sav, can = ec1.form_submit_button("💾 सेव करें", type="primary", use_container_width=True), ec2.form_submit_button("✖️ रद्द करें", use_container_width=True)
        if can: st.session_state[state_key] = None; st.rerun()
        if sav:
            big_hike = (int(new_pr) >= int(old_pr * 1.5)) or (int(new_pr) - old_pr >= 100)
            core_chg = (new_title.strip() != str(item_row.get("title") or "").strip() or new_it != str(item_row.get("item_type") or "") or str(new_sc or "") != str(item_row.get("sub_category") or "") or new_sub != str(item_row.get("subject") or "") or new_prev.strip() != str(item_row.get("preview") or "").strip() or new_full.strip() != orig_full.strip() or big_hike)
            new_st = "approved" if (is_admin_mode or not core_chg) else "pending"
            wc = len(new_full.split()); wpp = max(50, int(float(get_set("words_per_page", "250") or 250)))
            pc = max(1, math.ceil(wc / wpp))
            with db_session() as c:
                c.execute("UPDATE scripts SET item_type=?,sub_category=?,subject=?,category=?,title=?,price=?,preview=?,full_content=?,content_hash=?,is_enrolled_sub=?,status=?,edit_month=?,monthly_edits=?,word_count=?,page_count=? WHERE id=?",
                          (new_it, str(new_sc or ""), new_sub, new_sub, new_title.strip(), int(new_pr), new_prev.strip(), new_full.strip(), hashlib.sha256(new_full.strip().lower().encode()).hexdigest(), 1 if new_enr else 0, new_st, cur_m, (m_used if is_admin_mode else m_used + 1), wc, pc, sid))
            clear_script_caches(); st.session_state[state_key] = None
            st.toast("⏳ बड़े बदलाव/कीमत वृद्धि पर रचना दोबारा Admin Review में गई!" if new_st == "pending" else "✅ अपडेट हो गई!"); st.rerun()

# SIDEBAR (WITH NAMED BUTTONS)
with st.sidebar:
    st.markdown(render_header_logo_html("Marketplace"), unsafe_allow_html=True)
    st.markdown('<div class="sb-sec-lbl">EXPLORE</div>', unsafe_allow_html=True)
    for ico, cname in [("🏠", "सभी आइटम"), ("📘", "सभी ई-बुक्स"), ("🎬", "सभी स्क्रिप्ट्स"), ("🎥", "वीडियो स्क्रिप्ट"), ("🎙️", "ऑडियो स्क्रिप्ट"), ("🎭", "माइक्रो-ड्रामा"), ("▶️", "यूट्यूब वीडियो"), ("📱", "रील्स व शॉर्ट्स")]:
        st.button(f"{ico}  {cname}", key=f"sb_c_{cname}", on_click=go_cat_cb, args=(cname,), type=("primary" if (cur_pg == "home" and st.session_state.menu_cat == cname) else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">BUILD & CART</div>', unsafe_allow_html=True)
    st.button("＋  नई पोस्ट (Create)", key="sb_b_crt", on_click=go_page_cb, args=("create",), type=("primary" if cur_pg == "create" else "secondary"), use_container_width=True)
    st.button("🛒  मेरा कार्ट (Cart)", key="sb_b_cart", on_click=go_page_cb, args=("cart",), type=("primary" if cur_pg == "cart" else "secondary"), use_container_width=True)
    st.button("📚  मेरी Library", key="sb_b_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg == "library" else "secondary"), use_container_width=True)
    st.button("📊  Reports", key="sb_b_rep", on_click=go_page_cb, args=("reports",), type=("primary" if cur_pg == "reports" else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">QUICK MENU</div>', unsafe_allow_html=True)
    st.button("🔔  Notifications", key="sb_q_not", on_click=go_page_cb, args=("notifications",), type=("primary" if cur_pg == "notifications" else "secondary"), use_container_width=True)
    st.button("⚙️  Settings (Profile)", key="sb_q_set", on_click=go_page_cb, args=("profile",), type=("primary" if cur_pg == "profile" else "secondary"), use_container_width=True)
    st.button("🔍  Search", key="sb_q_src", on_click=go_page_cb, args=("home",), type="secondary", use_container_width=True)
    if show_admin_tab:
        st.button("🛡️  Admin", key="sb_q_adm", on_click=go_page_cb, args=("admin",), type=("primary" if cur_pg == "admin" else "secondary"), use_container_width=True)
    st.button("👛  Wallet व 1 तारीख पेआउट", key="sb_m_wal", on_click=go_page_cb, args=("wallet",), type=("primary" if cur_pg == "wallet" else "secondary"), use_container_width=True)
    st.button("🎁  Refer & Earn", key="sb_m_ref", on_click=go_page_cb, args=("refer",), type=("primary" if cur_pg == "refer" else "secondary"), use_container_width=True)
    st.button("⚖️  Copyright Claim Portal", key="sb_m_cpy", on_click=go_page_cb, args=("copyright_portal",), type=("primary" if cur_pg == "copyright_portal" else "secondary"), use_container_width=True)
    st.button("📣  Follow Us", key="sb_m_fol", on_click=go_page_cb, args=("follow",), type=("primary" if cur_pg == "follow" else "secondary"), use_container_width=True)
    st.markdown(f'<div class="sb-promo-card"><div style="font-size:0.86rem;font-weight:800;color:#1F1F1F;">👑 Royal Plan (₹{SUB_PRICE}/माह)</div><div style="font-size:0.74rem;color:#5F6368;">सामान्य रचनाएं ऐप में असीमित पढ़ें</div></div>', unsafe_allow_html=True)
    st.button(f"👑 Subscription Plan", key="sb_sub_btn", on_click=go_page_cb, args=("subscription",), type=("primary" if cur_pg == "subscription" else "secondary"), use_container_width=True)
    if user:
        if st.button("🚪 Logout", key="sb_logout", type="secondary", use_container_width=True):
            st.session_state.pop("_local_auth_tok", None); remove_cookie_val("sm_usr"); invalidate_user_cache()
            try: st.logout()
            except Exception: st.rerun()

# BOOK_VIEW (DUAL LICENSE, 10-MIN RESERVE, PROTECTED SCRIPT READER, REVIEWS, COUPONS)
if cur_pg == "book_view" and st.session_state.open_id:
    sid = int(st.session_state.open_id)
    item = get_script_by_id_cached(sid)
    b1, b2 = st.columns(2)
    b1.button("⬅️ Home", key=f"bv_bh_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
    if item: b2.button("👤 लेखक प्रोफाइल", key=f"bv_ba_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)
    if not item:
        st.error("आइटम नहीं मिला।")
    else:
        is_sold_out = int(rget(item, "is_sold_out", 0) or 0) == 1
        is_excl_owner = bool(user and int(rget(item, "exclusive_buyer_id", 0) or 0) == int(user["id"]))
        is_purchased = (sid in st.session_state.unlocked) or is_excl_owner
        if not is_purchased and user:
            with db_session() as c:
                if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone(): is_purchased = True

        if is_sold_out and not is_excl_owner:
            st.error("🔒 यह स्क्रिप्ट **Exclusive Rights** में बिक चुकी है और अब केवल इसके मालिक की लाइब्रेरी में उपलब्ध है।")
        else:
            is_enrolled = int(rget(item, "is_enrolled_sub", 0) or 0) == 1
            user_sub_ok, sub_exp_lbl = has_active_sub(user) if user else (False, "")
            is_sub_reader = bool(not is_purchased and is_enrolled and user_sub_ok and not is_sold_out)
            is_self_seller = bool(user and int(user["id"]) == int(item["seller_id"]))
            st.markdown(f"<span class='sm-badge'>{rget(item,'item_type','Script')}</span><span class='sm-badge sm-badge-dark'>{html.escape(str(rget(item,'subject','')))}</span>", unsafe_allow_html=True)
            st.markdown(f"## {item['title']}")
            st.caption(f"✍️ {item['author']} | 📄 {int(rget(item,'page_count',1) or 1)} पेज | ⭐ {float(rget(item,'avg_rating',0) or 0):.1f} ({int(rget(item,'rating_count',0) or 0)}) | 🔓 {item['unlocks_count']}")
            render_cover(item)
            st.info(f"**मुफ्त सैंपल (Preview):**\n\n{item['preview']}")

            if is_purchased:
                st.success("🎉 यह रचना अनलॉक है!")
                if str(item["item_type"]) == "Script":
                    u_lbl = f"{user['name']} ({user['email']})" if user else "Guest"
                    render_protected_script_reader(item["full_content"], u_lbl)
                else:
                    st.text_area("ई-बुक:", item["full_content"], height=280, key=f"bv_eb_{sid}")
                    st.download_button("⬇️ .txt डाउनलोड", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_{sid}.txt", key=f"bv_dl_{sid}")
                # Real buyer star rating
                if user and not is_self_seller:
                    with st.form(f"rev_f_{sid}"):
                        rt = st.slider("⭐ इस रचना को रेटिंग दें (1–5)", 1, 5, 5)
                        cm = st.text_input("रिव्यू लिखें (वैकल्पिक)")
                        if st.form_submit_button("⭐ रेटिंग सेव करें"):
                            with db_session() as c:
                                c.execute("INSERT INTO reviews (script_id,buyer_id,buyer_name,rating,comment,created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(script_id,buyer_id) DO UPDATE SET rating=excluded.rating, comment=excluded.comment", (sid, int(user["id"]), user["name"], int(rt), cm.strip(), now_str()))
                                agg = c.execute("SELECT AVG(rating) AS av, COUNT(*) AS cnt FROM reviews WHERE script_id=?", (sid,)).fetchone()
                                c.execute("UPDATE scripts SET avg_rating=?, rating_count=? WHERE id=?", (round(float(agg["av"] or 0), 2), int(agg["cnt"] or 0), sid))
                            clear_script_caches(); st.success("✅ रेटिंग सेव!"); st.rerun()
            elif is_sub_reader:
                st.info("👑 **₹199 Subscription Reader** — नोट: सब्सक्रिप्शन केवल सामान्य पठन हेतु है (Exclusive Rights के लिए अलग डबल फ़ीस लागू होगी)।")
                pages = split_content_pages(item["full_content"], CHARS_PER_PAGE); total_p = len(pages)
                pidx = max(0, min(int(st.session_state.sub_page_idx), total_p - 1)); st.session_state.sub_page_idx = pidx
                tkey = f"{sid}:{pidx}"
                if st.session_state.read_timer_key != tkey: st.session_state.read_timer_key, st.session_state.read_timer_start = tkey, time.time()
                rem_sec = max(0, PAGE_READ_SECONDS - max(0, int(time.time() - float(st.session_state.read_timer_start))))
                components.html(f"""<div style="background:#FFFBEB;border:1.5px solid #F59E0B;border-radius:10px;padding:8px 12px;color:#92400E;font-family:sans-serif;font-weight:700;font-size:13px;display:flex;justify-content:space-between;"><span>⏱️ पेज {pidx+1}/{total_p} (₹{PER_PAGE_RATE:.2f})</span><span id="sm_cd" style="color:#FFF;background:#1A73E8;padding:2px 8px;border-radius:8px;"></span></div><script>(function(){{var r={rem_sec},el=document.getElementById("sm_cd");function u(){{if(r<=0){{el.innerHTML="✅ 3m!";el.style.background="#047857";return;}}var m=Math.floor(r/60),s=r%60;el.innerHTML=(m<10?"0":"")+m+":"+(s<10?"0":"")+s;r--;setTimeout(u,1000);}}u();}})();</script>""", height=48)
                if st.session_state.read_feedback: st.info(st.session_state.read_feedback); st.session_state.read_feedback = ""
                if str(item["item_type"]) == "Script": render_protected_script_reader(pages[pidx], f"{user['name']} ({user['email']})")
                else: st.markdown(f"<div class='sm-reader-box'>{html.escape(pages[pidx])}</div>", unsafe_allow_html=True)
                rc1, rc2, rc3 = st.columns([1, 1.4, 1])
                if rc1.button("⬅️", key=f"sp_{sid}_{pidx}", disabled=(pidx == 0), use_container_width=True): st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx - 1, ""; st.rerun()
                if rc2.button("✅ 3m वेरिफाई", key=f"sc_{sid}_{pidx}", type="primary", use_container_width=True):
                    ok_r, msg_r = credit_page_read_earning(user["id"], sid, int(item["seller_id"]), item["title"], pidx + 1, int(time.time() - float(st.session_state.read_timer_start)), PER_PAGE_RATE)
                    st.session_state.read_feedback = msg_r
                    if ok_r and pidx + 1 < total_p: st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx + 1, ""
                    st.rerun()
                if rc3.button("➡️", key=f"sn_{sid}_{pidx}", disabled=(pidx >= total_p - 1), use_container_width=True):
                    st.session_state.sub_page_idx, st.session_state.read_timer_key = pidx + 1, ""; st.rerun()
            else:
                if is_self_seller:
                    st.error("🚫 खरीद सुरक्षा: लेखक अपनी ही रचना नहीं खरीद सकते।")
                else:
                    norm_p = int(item["price"] or 0)
                    excl_p = int(rget(item, "exclusive_price", 0) or 0) or (norm_p * 2)
                    allow_excl = (str(item["item_type"]) == "Script" and int(rget(item, "copy_match_pct", 0) or 0) < 35)
                    lic_opts = [f"📘 सामान्य लाइसेंस (₹{norm_p} — ऐप में पढ़ें)"]
                    if allow_excl: lic_opts.append(f"💎 Exclusive Rights (₹{excl_p} — हमेशा के लिए आपका, Sold Out)")
                    lic_sel = st.radio("लाइसेंस चुनें:", lic_opts, key=f"lic_r_{sid}")
                    lic_type = "exclusive" if "Exclusive" in lic_sel else "normal"
                    base_p = excl_p if lic_type == "exclusive" else norm_p
                    res_busy = (lic_type == "exclusive" and int(rget(item, "exclusive_reserve_until", 0) or 0) > int(time.time()) and int(rget(item, "exclusive_reserve_by", 0) or 0) != (int(user["id"]) if user else -1))
                    if res_busy:
                        st.warning("⏳ यह Exclusive स्क्रिप्ट अभी दूसरे खरीदार के लिए 10 मिनट के लिए रिज़र्व है।")
                    else:
                        cp_in = st.text_input("🎟️ कूपन कोड (वैकल्पिक):", key=f"cp_in_{sid}")
                        disc = calculate_discounted_price(user, base_p, cp_in)
                        pay_price = int(disc["final_price"])
                        if disc["note"]: st.info(disc["note"])
                        if user and st.button("🛒 Add to Cart", key=f"atc_{sid}", use_container_width=True):
                            with db_session() as c:
                                c.execute("INSERT OR IGNORE INTO cart_items (user_id,script_id,license_type,created_at) VALUES (?,?,?,?)", (int(user["id"]), sid, lic_type, now_str()))
                            st.toast("✅ कार्ट में जुड़ गया!", icon="🛒")

                        pt1, pt2 = st.tabs(["👛 Pay from Wallet", "💳 Razorpay पेमेंट" if HAS_RZP else "🏦 UPI पेमेंट"])
                        with pt1:
                            if not user: render_login_with_consent(f"pay_{sid}", set_cookie_val)
                            else:
                                st.write(f"उपलब्ध बैलेंस: **{fmt_wallet(user)}** | देय: **₹{pay_price}**")
                                if int(user["wallet_balance"] or 0) < pay_price: st.error("Insufficient Balance!")
                                elif st.button(f"👛 ₹{pay_price} वॉलेट से तुरंत खरीदें", key=f"wal_buy_{sid}", type="primary", use_container_width=True):
                                    with db_session() as c:
                                        if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (pay_price, user["id"], pay_price)).rowcount == 1:
                                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (user["id"], -pay_price, f"Bought #{sid} ({lic_type})", now_str()))
                                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,?,?,?,20,0,0,?,?,?,'pending',?)",
                                                            (sid, item["title"], item["item_type"], lic_type, item["seller_id"], item["author"], item["seller_whatsapp"], item["seller_upi"], user["id"], user["name"], user["whatsapp"], f"WAL-{secrets.token_hex(5).upper()}", pay_price, base_p, disc["discount_amt"], disc["coupon_code"], disc["coupon_disc"], pay_price, disc["referrer_id"], disc["ref_comm_amt"], now_str()))
                                            approve_order_db(oid); st.session_state.unlocked[sid] = user["name"]
                                    st.rerun()
                        with pt2:
                            def_ph = clean_phone(user["whatsapp"]) if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                            if HAS_RZP:
                                with st.form(f"rzp_b_{sid}"):
                                    rn, rw = st.text_input("नाम*", value=(user["name"] if user else "")), st.text_input("10-अंकों का WhatsApp*", value=def_ph)
                                    if st.form_submit_button(f"💳 Razorpay से ₹{pay_price} पेमेंट करें", type="primary", use_container_width=True):
                                        cw = clean_phone(rw)
                                        if rn.strip() and len(cw) == 10:
                                            with db_session() as c:
                                                if lic_type == "exclusive": c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]) if user else 0, int(time.time()) + RESERVE_LOCK_SECONDS, sid))
                                                oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,?,?,20,0,0,?,?,?,'pending',?)",
                                                                (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", pay_price, base_p, disc["discount_amt"], disc["coupon_code"], disc["coupon_disc"], pay_price, disc["referrer_id"], disc["ref_comm_amt"], now_str()))
                                            ok, ld = rzp_link(pay_price, item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                            if ok and ld.get("short_url"): st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                if st.session_state.get("rzp_wait"):
                                    roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                                    st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary", use_container_width=True)
                                    if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                                        okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                                        if okc and fd.get("status") == "paid":
                                            approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                            st.session_state.unlocked[sid] = rbn; st.session_state.pop("rzp_wait", None); st.rerun()
                            else:
                                ok_g, ss_b64, bu = _manual_pay_gate(f"bk_gate_{sid}", ADM_UPI, pay_price, f"SM_{sid}", f"bk_{sid}")
                                if ok_g:
                                    bn, bw = st.text_input("नाम*", value=(user["name"] if user else ""), key=f"bn_{sid}"), st.text_input("10-अंकों का WhatsApp*", value=def_ph, key=f"bw_{sid}")
                                    b_ref = st.text_input("रिफंड PhonePe / UPI*", value=def_ph, key=f"bref_{sid}")
                                    if st.button("✅ पेमेंट प्रूफ सबमिट करें", key=f"bsub_{sid}", type="primary"):
                                        cw, ok_u, res_u = clean_phone(bw), *is_valid_utr(bu)
                                        if not (bn.strip() and len(cw) == 10 and b_ref.strip()): st.error("⚠️ नाम, WhatsApp व रिफंड विवरण भरें।")
                                        elif not ok_u: st.error(res_u)
                                        else:
                                            with db_session() as c:
                                                if is_utr_used_anywhere(c, res_u): st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                                else:
                                                    if lic_type == "exclusive": c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]) if user else 0, int(time.time()) + RESERVE_LOCK_SECONDS, sid))
                                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,discount_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,referrer_id,referral_commission,payment_status,refund_phone,refund_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,20,0,0,?,?,?,'pending',?,'none',?,?)",
                                                                    (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, res_u, pay_price, base_p, disc["discount_amt"], disc["coupon_code"], disc["coupon_disc"], pay_price, disc["referrer_id"], disc["ref_comm_amt"], b_ref.strip(), ss_b64, now_str()))
                                                    save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="Manual UPI submitted")
                                                    st.session_state[f"bk_gate_{sid}"] = False; invalidate_user_cache(); st.success("✅ ऑर्डर Pending में सबमिट!"); st.rerun()
    render_policies_footer(user, go_page_cb); st.stop()

# TOP BAR
page_titles = {"home": "Explore", "create": "Create New", "library": "Library", "reports": "Reports", "wallet": "Wallet & KYC", "cart": "Cart", "refer": "Refer & Earn", "profile": "Profile", "follow": "Follow Us", "subscription": "Royal Plan", "notifications": "Notifications", "copyright_portal": "Copyright", "help_desk": "Help Desk", "admin": "Admin"}
th1, th2, th3, th4, th5 = st.columns([1.65, 0.42, 0.45, 0.5, 1.1])
th1.markdown(render_header_logo_html(page_titles.get(cur_pg, "Marketplace")), unsafe_allow_html=True)
if th2.button("＋", key="top_crt_btn", help="नई पोस्ट", use_container_width=True): go_page_cb("create"); st.rerun()
if th3.button("📤", key="top_share_btn", help="शेयर करें", use_container_width=True): st.session_state.show_share_box = not st.session_state.show_share_box; st.rerun()
notif_cnt = get_user_notifications(user)[1] if user else 0
if th4.button(f"🔔{notif_cnt if notif_cnt > 0 else ''}", key="top_bell_btn", help="नोटिफ़िकेशन", use_container_width=True): go_page_cb("notifications"); st.rerun()
if th5.button(f"{fmt_wallet(user)} • {str(rget(user,'pen_name','') or user['name']).split()[0][:7]}" if user else "🔵 Login", key="top_wal_btn", use_container_width=True):
    go_page_cb("wallet"); st.rerun()

if st.session_state.show_share_box:
    with st.container(border=True): st.markdown("#### 📤 Script Mandi शेयर करें"); _share_inner()

# HOME (12-ITEM PAGINATION, CART REMINDER, RECENTLY VIEWED)
if cur_pg == "home":
    if user:
        with db_session() as c: c_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM cart_items WHERE user_id=?", (int(user["id"]),)).fetchone()["cnt"])
        if c_cnt > 0:
            rc1, rc2 = st.columns([2.2, 1])
            rc1.info(f"🛒 आपके कार्ट में **{c_cnt} रचनाएँ** अधूरी हैं!")
            if rc2.button("कार्ट खोलें ➡️", key="home_go_cart", type="primary", use_container_width=True): go_page_cb("cart"); st.rerun()

    sc1, sc2 = st.columns([2.3, 1])
    qf = sc1.text_input("🔍 खोजें...", placeholder="टाइटल, लेखक, वीडियो स्क्रिप्ट या विषय लिखें...", label_visibility="collapsed", key="home_search_q")
    sort_opts = ["नई पोस्ट", "कम कीमत", "ज़्यादा कीमत"]
    sel_sort = sc2.selectbox("क्रम", sort_opts, index=sort_opts.index(st.session_state.home_sort), label_visibility="collapsed", key="home_sort_sel")
    if sel_sort != st.session_state.home_sort: st.session_state.home_sort = sel_sort; st.rerun()

    if st.session_state.recently_viewed:
        all_map = {int(x["id"]): x for x in get_approved_scripts_cached()}
        rv_items = [all_map[i] for i in st.session_state.recently_viewed if i in all_map][:4]
        if rv_items:
            st.caption("🕒 **हाल ही में देखी गई:**")
            rcols = st.columns(len(rv_items))
            for idx, rvi in enumerate(rv_items):
                rcols[idx].button(f"📖 {rvi['title'][:13]}", key=f"rv_{rvi['id']}", on_click=go_book_cb, args=(int(rvi["id"]),), use_container_width=True)

    q_low = qf.strip().lower()
    rows = [r for r in get_approved_scripts_cached() if normalize_cat_match(r, st.session_state.menu_cat) and (not q_low or any(q_low in str(r.get(fld, "")).lower() for fld in ("title", "author", "subject", "sub_category", "preview")))]
    if st.session_state.home_sort == "कम कीमत": rows = sorted(rows, key=lambda x: int(x.get("price") or 0))
    elif st.session_state.home_sort == "ज़्यादा कीमत": rows = sorted(rows, key=lambda x: int(x.get("price") or 0), reverse=True)

    shown = rows[:int(st.session_state.home_limit)]
    if not shown: st.info("इस कैटेगरी में अभी कोई आइटम नहीं है।")
    for r in shown:
        rid = int(r["id"]); render_yt_list_card(r)
        if is_item_owner(r, user):
            ca1, ca2, ca3 = st.columns([1.25, 1.15, 0.38])
            ca1.button(f"👤 {str(r['author'])[:14]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            ca2.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
            if ca3.button("⋮", key=f"cardact_dot_{rid}", type="secondary", use_container_width=True): st.session_state.home_edit_sid = None if st.session_state.home_edit_sid == rid else rid; st.rerun()
            if st.session_state.home_edit_sid == rid: render_live_edit_form(r, "hed", "home_edit_sid", is_admin_mode=False)
        else:
            ca1, ca2, ca3 = st.columns([1.15, 0.85, 1])
            ca1.button(f"👤 {str(r['author'])[:13]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(int(r["seller_id"]),), type="secondary", use_container_width=True)
            if ca2.button("🛒 Cart", key=f"cardact_crt_{rid}", type="secondary", use_container_width=True):
                if not user: go_page_cb("wallet"); st.rerun()
                with db_session() as c: c.execute("INSERT OR IGNORE INTO cart_items (user_id,script_id,license_type,created_at) VALUES (?,?,'normal',?)", (int(user["id"]), rid, now_str()))
                st.toast("✅ कार्ट में जुड़ा!", icon="🛒")
            ca3.button("पढ़ें / खरीदें ➡️", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
    if len(rows) > len(shown) and st.button(f"👇 और देखें ({len(rows)-len(shown)} बाकी)", key="home_load_more", use_container_width=True):
        st.session_state.home_limit += HOME_PAGE_SIZE; st.rerun()

elif cur_pg == "author_profile" and st.session_state.author_id:
    aid = int(st.session_state.author_id)
    st.button("⬅️ Home", key="back_home_auth", on_click=go_page_cb, args=("home",))
    prof, a_items = get_author_info_cached(aid)
    rk_lbl, rk_bg, rk_fg = get_creator_rank_badge(prof.get("follower_count", 0))
    ver_html = ' <span class="sm-ver-badge">✓ Verified</span>' if int(prof.get("is_verified_creator") or 0) == 1 else ""
    st.markdown(f'<div class="sm-author-box"><h3>{html.escape(str(prof.get("pen_name") or prof.get("name") or "लेखक"))}{ver_html}</h3><span style="background:{rk_bg};color:{rk_fg};padding:3px 10px;border-radius:12px;font-weight:800;font-size:0.78rem;">{rk_lbl} • 👥 {prof.get("follower_count",0)} फ़ॉलोअर्स</span><p style="margin-top:6px;">{html.escape(str(prof.get("bio") or ""))}</p></div>', unsafe_allow_html=True)
    if user and int(user["id"]) != aid:
        with db_session() as c: is_f = bool(c.execute("SELECT id FROM followers WHERE follower_id=? AND creator_id=?", (int(user["id"]), aid)).fetchone())
        if st.button(("✔️ Following (Unfollow)" if is_f else "➕ Follow करें"), key=f"flw_{aid}", type=("secondary" if is_f else "primary")):
            toggle_follow_creator(int(user["id"]), aid); st.rerun()
    for r in a_items:
        render_yt_list_card(r); st.button("पढ़ें / खरीदें ➡️", key=f"ab_{r['id']}", on_click=go_book_cb, args=(int(r["id"]),), type="primary", use_container_width=True)

elif cur_pg == "subscription":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("crown", 52)}<div><div style="font-size:1.25rem;font-weight:800;">👑 Royal Plan (₹{SUB_PRICE}/माह)</div><div style="font-size:0.82rem;color:#5F6368;">केवल सामान्य रचनाएं ऐप में पढ़ने हेतु (Exclusive Rights शामिल नहीं)</div></div></div>', unsafe_allow_html=True)
    if not user: render_login_with_consent("sub", set_cookie_val)
    else:
        sub_on, exp_lbl = has_active_sub(user)
        if sub_on: st.success(f"✅ सक्रिय! वैधता: **{exp_lbl}** तक।")
        with db_session() as c: pend_s = c.execute("SELECT id FROM subscription_orders WHERE user_id=? AND status='pending' LIMIT 1", (int(user["id"]),)).fetchone()
        if pend_s: st.warning(f"🔒 सिंगल-सबमिट लॉक: आपका सब्सक्रिप्शन ऑर्डर #{pend_s['id']} पेंडिंग है।")
        else:
            st1, st2 = st.tabs([f"👛 Wallet से ₹{SUB_PRICE}", "💳 Razorpay" if HAS_RZP else f"🏦 UPI (₹{SUB_PRICE})"])
            with st1:
                if int(user["wallet_balance"] or 0) >= SUB_PRICE and st.button(f"👑 ₹{SUB_PRICE} वॉलेट से लें", key="sub_w_btn", type="primary", use_container_width=True):
                    with db_session() as c:
                        if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (SUB_PRICE, int(user["id"]), SUB_PRICE)).rowcount == 1:
                            activate_user_subscription(c, int(user["id"]), 30)
                            c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at,approved_at) VALUES (?,?,?,?,'wallet',?,'approved',30,?,?)", (int(user["id"]), user["name"], user["whatsapp"], SUB_PRICE, f"SUBWAL-{secrets.token_hex(5).upper()}", now_str(), now_str()))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -SUB_PRICE, "30-Day Subscription", now_str()))
                    st.rerun()
            with st2:
                def_ph = clean_phone(user["whatsapp"]) or "9999999999"
                if HAS_RZP:
                    if st.button(f"💳 Razorpay से ₹{SUB_PRICE} सब्सक्रिप्शन लें", key="rzp_sub_b", type="primary", use_container_width=True):
                        with db_session() as c: so_id = db_insert(c, "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,status,days,created_at) VALUES (?,?,?,?,'razorpay',?,'pending',30,?)", (int(user["id"]), user["name"], def_ph, SUB_PRICE, f"RZPSUB-{secrets.token_hex(4).upper()}", now_str()))
                        ok, ld = rzp_link(SUB_PRICE, "Royal Subscription", user["name"], def_ph, f"SMSUB_{so_id}", RZP_ID, RZP_SEC)
                        if ok and ld.get("short_url"): st.session_state["rzp_sub_wait"] = (so_id, ld["id"], ld["short_url"])
                    if st.session_state.get("rzp_sub_wait"):
                        soid_r, pl_r, url_r = st.session_state["rzp_sub_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", url_r, type="primary")
                        if st.button("🔄 वेरिफाई करें", key="rzp_sub_chk"):
                            okc, fd = rzp_check(pl_r, RZP_ID, RZP_SEC)
                            if okc and fd.get("status") == "paid":
                                with db_session() as c:
                                    if c.execute("UPDATE subscription_orders SET status='approved', approved_at=?, utr_number=? WHERE id=? AND status='pending'", (now_str(), str((fd.get("payments") or [{}])[0].get("payment_id") or pl_r), soid_r)).rowcount == 1:
                                        activate_user_subscription(c, int(user["id"]), 30)
                                st.session_state.pop("rzp_sub_wait", None); st.rerun()
                else:
                    ok_g, ss_b64, s_utr = _manual_pay_gate("sub_gate", ADM_UPI, SUB_PRICE, f"SMSUB_{user['id']}", "subp")
                    if ok_g and st.button("✅ सब्सक्रिप्शन सबमिट करें", key="sub_u_btn", type="primary"):
                        ok_u, res_u = is_valid_utr(s_utr)
                        if not ok_u: st.error(res_u)
                        else:
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u): st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,amount,payment_method,utr_number,screenshot_b64,status,days,created_at) VALUES (?,?,?,?,'upi',?,?,'pending',30,?)", (int(user["id"]), user["name"], def_ph, SUB_PRICE, res_u, ss_b64, now_str()))
                                    st.session_state["sub_gate"] = False; st.success("🎉 सबमिट! एडमिन अप्रूव के बाद सक्रिय होगा।"); st.rerun()

elif cur_pg == "create":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("script", 46)}<div><div style="font-size:1.2rem;font-weight:800;">➕ नई Script या eBook अपलोड करें</div><div style="font-size:0.8rem;color:#5F6368;">दैनिक सीमा: 5 पोस्ट • कवर ≤40 KB WebP • 50,000 शब्द</div></div></div>', unsafe_allow_html=True)
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid: show_upload_popup(int(pop_nid))
    if not user: render_login_with_consent("crt", set_cookie_val)
    else:
        with db_session() as c: today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_str() + "%")).fetchone()["cnt"])
        fv, auth_disp = int(st.session_state.docx_up_ver), str(rget(user, "pen_name", "") or user["name"])
        st.info(f"✍️ लेखक: **{auth_disp}** | आज अपलोड: **{today_cnt}/{MAX_DAILY_UPLOADS}** (1–3 सामान्य, 4–5 पर 90/10 स्प्लिट)")
        if today_cnt >= MAX_DAILY_UPLOADS:
            st.error(f"🚫 आज की दैनिक सीमा ({MAX_DAILY_UPLOADS}/{MAX_DAILY_UPLOADS}) पूरी हो गई है। अब कल अपलोड करें।")
        else:
            if today_cnt >= NORMAL_DAILY_UPLOADS:
                st.warning("⚠️ **दैनिक सीमा नियम:** यह आज की 4थी/5वीं पोस्ट है — इसकी बिक्री का 90% ऐप/GSTC व 10% लेखक को मिलेगा।")
            itype_lbl = st.radio("प्रकार*", ["ई-बुक (eBook)", "स्क्रिप्ट (Script)"], horizontal=True, key=f"create_type_{fv}")
            itype = "Script" if itype_lbl == "स्क्रिप्ट (Script)" else "eBook"
            u_docx = st.file_uploader("📄 Word (.docx) से टेक्स्ट निकालें (≤1 MB)", type=["docx"], key=f"docx_up_{fv}")
            if u_docx is not None and HAS_DOCX and len(u_docx.getvalue()) <= MAX_DOCX_BYTES:
                sig = f"{fv}:{u_docx.name}:{len(u_docx.getvalue())}"
                if st.session_state.get("_last_docx_sig") != sig:
                    ext = extract_docx_text(u_docx.getvalue())
                    if ext.strip(): st.session_state[f"create_content_{fv}"] = " ".join(ext.split()[:MAX_CONTENT_WORDS]); st.session_state["_last_docx_sig"] = sig; st.success("✅ .docx से टेक्स्ट भरा गया!")
            sub_cat = st.selectbox("स्क्रिप्ट उप-श्रेणी*", SCRIPT_SUBCATS, key=f"create_subcat_{fv}") if itype == "Script" else ""
            c1, c2 = st.columns(2)
            isub, iprice = c1.selectbox("विषय*", SUBJECTS, key=f"create_sub_{fv}"), c2.number_input("कीमत (₹)*", 10, 50000, 99, 10, key=f"create_price_{fv}")
            if iprice >= 500:
                c2.markdown('<span style="color:#DC2626;font-weight:800;font-size:0.8rem;">🔴 चेतावनी: ₹500+ उच्च कीमत!</span>', unsafe_allow_html=True)
            ititle = st.text_input("शीर्षक / Title*", key=f"create_title_{fv}")
            iprev = st.text_area("मुफ्त सैंपल (Preview)*", height=85, key=f"create_prev_{fv}")
            icontent = st.text_area("पूरी Script या eBook का टेक्स्ट (अधिकतम 50,000 शब्द)*", height=180, key=f"create_content_{fv}")
            wpp, max_pp = max(50, int(float(get_set("words_per_page", "250") or 250))), max(10, int(float(get_set("max_price_per_page", "100") or 100)))
            wc_live = len(icontent.split())
            pc_live = max(1, math.ceil(wc_live / wpp)) if wc_live else 1
            st.caption(f"📊 शब्द: **{wc_live:,}** | अनुमानित पेज: **{pc_live}** | अधिकतम अनुमत कीमत: **₹{pc_live * max_pp}**")
            u_cov = st.file_uploader("🖼️ कवर फोटो (Auto WebP ≤40 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
            is_ai = st.checkbox("🤖 यह रचना AI से बनाई गई है (AI Content Declaration)", key=f"create_ai_{fv}")
            enroll_sub = st.checkbox(f"👑 Enroll in Subscription (₹{PER_PAGE_RATE:.2f}/पेज)", value=True, key=f"create_enr_{fv}")
            zt_ok = st.checkbox("⚖️ मैं Zero-Tolerance नीति व IT Act Section 79 / Indemnity शर्तें स्वीकार करता हूँ।", key=f"create_zt_{fv}")
            if st.button("🚀 अभी सबमिट करें", key=f"create_subm_{fv}", type="primary", use_container_width=True):
                if not zt_ok: st.error("⚠️ कृपया Zero-Tolerance व कानूनी सहमति चेकबॉक्स पर टिक करें।")
                elif not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30): st.error("⚠️ टाइटल, सैंपल व ≥30 अक्षरों का कंटेंट भरें।")
                elif wc_live > MAX_CONTENT_WORDS: st.error(f"🚫 अधिकतम {MAX_CONTENT_WORDS:,} शब्द सीमा।")
                elif int(iprice) > pc_live * max_pp: st.error(f"🚫 प्रति-पेज सीमा उल्लंघन! {pc_live} पेज के लिए अधिकतम कीमत ₹{pc_live * max_pp} है।")
                else:
                    cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES) if (u_cov is not None and HAS_PIL) else ""
                    ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest()
                    with db_session() as c:
                        other_rows = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                        hard_blk, sim_pct, m_sid, m_uid, warns = check_copyright_cross_match(ititle, iprev, icontent, other_rows)
                        if hard_blk: st.error(warns[0])
                        elif c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone(): st.error("⚠️ यह रचना पहले से अपलोड है!")
                        else:
                            tier_val = 4 if today_cnt >= NORMAL_DAILY_UPLOADS else 1
                            nid = db_insert(c, "INSERT INTO scripts (seller_id,item_type,sub_category,subject,title,author,category,price,exclusive_price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,is_enrolled_sub,is_ai_generated,word_count,page_count,copy_match_pct,copy_orig_script_id,copy_orig_author_id,daily_upload_tier,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?,?,?)",
                                            (int(user["id"]), itype, str(sub_cat or ""), isub, ititle.strip(), auth_disp, isub, int(iprice), (int(iprice) * 2 if sim_pct < 35 else 0), iprev.strip(), icontent.strip(), ch, str(user["whatsapp"]), str(user["upi_id"] or ""), cov_b64, 1 if enroll_sub else 0, 1 if is_ai else 0, wc_live, pc_live, sim_pct, m_sid or None, m_uid or None, tier_val, now_str()))
                            clear_script_caches(); invalidate_user_cache(); st.session_state.docx_up_ver = fv + 1; st.session_state._create_popup_id = nid; st.rerun()

elif cur_pg == "library":
    cleanup_old_refunded_orders(force=True)
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;">📚 मेरी Library</div><div style="font-size:0.8rem;color:#5F6368;">खरीदी हुई रचनाएँ, रसीद (Invoice) व अपनी अपलोड्स</div></div></div>', unsafe_allow_html=True)
    if not user: render_login_with_consent("lib", set_cookie_val)
    else:
        lt1, lt2 = st.tabs(["🛒 खरीदी हुई", "✍️ मेरी अपलोड्स"])
        with lt1:
            with db_session() as c: my_o = c.execute("SELECT o.*, s.full_content FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (user["id"], user["whatsapp"])).fetchall()
            for o in my_o:
                with st.container(border=True):
                    st.markdown(f"**#{o['id']} — {o['script_title']}** (`{rget(o,'license_type','normal').upper()}` | ₹{o['amount']}) | **{o['payment_status'].upper()}**")
                    if o["payment_status"] == "approved":
                        st.success(f"✅ कोड: `{o['unlock_code']}` | Invoice: `{rget(o,'invoice_no','-')}`")
                        st.caption(f"ब्रेकअप — ऐप: ₹{o['admin_cut']} | GSTC: ₹{rget(o,'gstc_amount',0)} | GW शुल्क: {fmt_paise(rget(o,'gateway_fee_paise',0))}")
                        if o["full_content"]:
                            with st.expander("📖 पढ़ें"):
                                if o["item_type"] == "Script": render_protected_script_reader(o["full_content"], f"{user['name']} ({user['email']})")
                                else:
                                    st.text_area("ई-बुक:", o["full_content"], height=180, key=f"lib_{o['id']}")
                                    st.download_button("⬇️ .txt डाउनलोड", o["full_content"], f"ScriptMandi_{o['script_id']}.txt", key=f"ldt_{o['id']}")
                    elif o["payment_status"] == "rejected": render_user_refund_notice(o)
        with lt2:
            with db_session() as c: my_up = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            for up in my_up:
                upid = int(up["id"])
                if int(up.get("is_sold_out") or 0) == 1:
                    st.info(f"💎 **#{upid} {up['title']}** — Exclusive अधिकार में बिक चुकी है (अब केवल खरीदार की लाइब्रेरी में)।"); continue
                render_yt_list_card(up)
                la1, la2 = st.columns([2.1, 0.5])
                la1.markdown(f"<span style='font-size:0.78rem;color:#B45309;'>स्टेटस: <b>{str(up['status']).upper()}</b> • #{upid}</span>", unsafe_allow_html=True)
                if up["status"] != "pending" and la2.button("✏️", key=f"cardact_dot_lib_{upid}", type="secondary", use_container_width=True):
                    st.session_state.lib_edit_sid = None if st.session_state.lib_edit_sid == upid else upid; st.rerun()
                if st.session_state.lib_edit_sid == upid: render_live_edit_form(up, "led", "lib_edit_sid", is_admin_mode=False)

elif cur_pg == "reports":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 48)}<div><div style="font-size:1.2rem;font-weight:800;">📊 लेखक रिपोर्ट व कमाई</div></div></div>', unsafe_allow_html=True)
    if not user: render_login_with_consent("rep", set_cookie_val)
    else:
        with db_session() as c: my_sales = [dict(x) for x in c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
        if not my_sales: st.info("अभी कोई सफल बिक्री नहीं हुई है।")
        else:
            r_html = [f"<tr><td>{o['invoice_no'] or ('#'+str(o['id']))}</td><td>{html.escape(str(o['script_title'])[:20])}</td><td>₹{o['amount']}</td><td>₹{o['admin_cut']}</td><td>₹{rget(o,'gstc_amount',0)}</td><td>{fmt_paise(rget(o,'gateway_fee_paise',0))}</td><td style='color:#047857;font-weight:800;'>{fmt_paise(rget(o,'seller_paise',0) or int(o['seller_earning'])*100)}</td></tr>" for o in my_sales]
            st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Invoice</th><th>पुस्तक</th><th>बिक्री</th><th>ऐप</th><th>GSTC</th><th>GW शुल्क</th><th>शुद्ध कमाई</th></tr></thead><tbody>" + "".join(r_html) + "</tbody></table></div>", unsafe_allow_html=True)

else:
    render_extra_pages(cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, SUB_PRICE, PER_PAGE_RATE, APP_IST_TZ, go_page_cb, render_live_edit_form, set_cookie_val, remove_cookie_val)

render_policies_footer(user, go_page_cb)

bn1, bn2, bn3 = st.columns([1, 0.72, 1.08])
bn1.button("🏠 Home", key="bnav_home", on_click=go_page_cb, args=("home",), type=("primary" if cur_pg == "home" else "secondary"), use_container_width=True)
bn2.button("＋", key="bnav_create", on_click=go_page_cb, args=("create",), type="primary", use_container_width=True)
bn3.button("📚 Library", key="bnav_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg in ("library", "profile") else "secondary"), use_container_width=True)