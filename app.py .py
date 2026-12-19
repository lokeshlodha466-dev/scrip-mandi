import hashlib, html, math, os, re, secrets, time, urllib.parse
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="SCRIPT MANDI - E-book, Series & Digital Bundle Store", page_icon="📘", layout="centered", initial_sidebar_state="auto")

from sm_backend import (
    APP_CSS, CATALOG_TYPES, COMM_RATE, CookieController, HAS_COOKIE, HAS_DOCX, HAS_PIL,
    HIDE_STREAMLIT_CHROME_CSS, HOME_PAGE_SIZE, IST_TZ, MAX_CONTENT_WORDS, MAX_COVER_BYTES,
    MAX_DAILY_UPLOADS, MAX_DOCX_BYTES, MAX_MONTHLY_EDITS, MENU_CATEGORIES, NORMAL_DAILY_UPLOADS,
    RESERVE_LOCK_SECONDS, SUBJECTS, apply_coupon_discount, approve_order_db,
    check_copyright_cross_match, clean_phone, cleanup_expired_global_alerts,
    cleanup_old_refunded_orders, clear_script_caches, compress_cover_b64, cur_month_str,
    db_insert, db_session, delete_user_script, extract_docx_text, fmt_paise,
    generate_monthly_payouts, get_active_global_alert, get_approved_books_cached,
    get_author_info_cached, get_book_by_id_cached, get_creator_rank_badge, get_current_user,
    get_series_volumes_cached, get_set, get_user_notifications, init_db, invalidate_user_cache,
    is_item_owner, is_utr_used_anywhere, is_valid_utr, normalize_cat_match, now_str,
    register_reader_strike, render_cover, render_header_logo_html, render_login_with_consent,
    render_policies_footer, render_protected_reader, render_user_refund_notice,
    render_yt_list_card, rget, rzp_check, rzp_link, save_order_proof_row, security_guard,
    show_upload_popup, svg_img_tag, today_str, toggle_follow_creator, verify_auth_token,
)
from sm_pages import _manual_pay_gate, render_extra_pages

init_db()
st.markdown(APP_CSS, unsafe_allow_html=True)
cookie_ctrl = CookieController() if HAS_COOKIE else None

# Global Screen Recording (getDisplayMedia) Blocker
components.html("<script>try{if(window.parent&&window.parent.navigator&&window.parent.navigator.mediaDevices&&window.parent.navigator.mediaDevices.getDisplayMedia){window.parent.navigator.mediaDevices.getDisplayMedia=function(){return Promise.reject(new Error('Screen Recording Blocked'));};}}catch(e){}</script>", height=0)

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
    "_adm_logged_out": False, "docx_up_ver": 0, "_create_popup_id": None,
    "menu_cat": "सभी पुस्तकें", "home_sort": "नई पुस्तकें", "home_limit": HOME_PAGE_SIZE,
    "home_edit_sid": None, "lib_edit_sid": None, "adm_edit_sid": None,
    "guest_order_phones": {}, "_mpay_checked": False, "show_share_box": False,
    "recently_viewed": [], "show_sample_sid": None,
}.items():
    if k not in st.session_state: st.session_state[k] = v

show_admin_tab = str(st.query_params.get("admin", "")).strip().lower() == "true"
if not show_admin_tab and st.session_state.current_page == "admin": st.session_state.current_page = "home"
if show_admin_tab and not st.session_state.is_admin and not st.session_state._adm_logged_out:
    if verify_auth_token(get_cookie_val("sm_adm")) == "admin": st.session_state.is_admin = True
if not (show_admin_tab or st.session_state.is_admin): st.markdown(HIDE_STREAMLIT_CHROME_CSS, unsafe_allow_html=True)

cleanup_old_refunded_orders()
cleanup_expired_global_alerts()
if not st.session_state._mpay_checked:
    generate_monthly_payouts(force_run=False); st.session_state._mpay_checked = True

def go_page_cb(page_name: str):
    st.session_state.current_page, st.session_state.show_share_box = page_name, False
    for rk in ("open_id", "author_id", "home_edit_sid", "lib_edit_sid", "adm_edit_sid", "show_sample_sid"):
        st.session_state[rk] = None

def go_cat_cb(cat_val: str):
    st.session_state.menu_cat, st.session_state.home_limit = cat_val, HOME_PAGE_SIZE; go_page_cb("home")

def go_book_cb(sid: int):
    st.session_state.current_page, st.session_state.open_id, st.session_state.show_share_box = "book_view", int(sid), False
    rv = [x for x in st.session_state.recently_viewed if x != int(sid)]
    st.session_state.recently_viewed = ([int(sid)] + rv)[:6]

def go_author_cb(aid: int):
    st.session_state.current_page, st.session_state.author_id, st.session_state.show_share_box = "author_profile", int(aid), False
    st.session_state.open_id = None

user, g_err = get_current_user(get_cookie_val)
if g_err: st.error(g_err)

guard_ok, guard_msg = security_guard(user)
if not guard_ok:
    st.error(guard_msg)
    st.session_state.pop("_local_auth_tok", None); remove_cookie_val("sm_usr"); invalidate_user_cache()
    user = None

ADM_UPI = get_set("admin_upi", "scriptmandi@upi")
SAVED_COMM_RATE = int(float(get_set("commission_rate", str(COMM_RATE)) or COMM_RATE))
RZP_ID, RZP_SEC = (os.getenv("RAZORPAY_KEY_ID") or get_set("razorpay_key_id")), (os.getenv("RAZORPAY_KEY_SECRET") or get_set("razorpay_key_secret"))
HAS_RZP = bool(RZP_ID and RZP_SEC)
cur_pg = st.session_state.current_page

def _share_inner():
    try: host_hdr = str(st.context.headers.get("Host", "") or "").strip()
    except Exception: host_hdr = ""
    share_url = f"https://{host_hdr}" if host_hdr else "https://streamlit.app"
    msg = f"📘 Script Mandi — ई-बुक्स, बुक सीरीज़ और डिजिटल बंडल्स यहाँ पढ़ें व खरीदें: {share_url}"
    st.code(share_url, language=None)
    sc1, sc2 = st.columns(2)
    sc1.link_button("📲 WhatsApp शेयर", f"https://wa.me/?text={urllib.parse.quote(msg)}", type="primary", use_container_width=True)
    sc2.link_button("✈️ Telegram शेयर", f"https://t.me/share/url?url={urllib.parse.quote(share_url)}&text={urllib.parse.quote(msg)}", type="secondary", use_container_width=True)
    if st.button("✖️ बंद करें", key="cls_share_btn", use_container_width=True): st.session_state.show_share_box = False; st.rerun()

def render_live_edit_form(item_row: dict, key_pfx: str, state_key: str, is_admin_mode: bool = False):
    sid, cur_m = int(item_row["id"]), cur_month_str()
    if not is_admin_mode and str(item_row.get("status", "")).lower() == "pending":
        st.warning("🔒 यह पुस्तक अभी एडमिन रिव्यू में है — रिव्यू के दौरान एडिट बंद है।"); return
    if not is_admin_mode and int(item_row.get("is_sold_out") or 0) == 1:
        st.error("🔒 यह पुस्तक Exclusive अधिकार में बिक चुकी है।"); return
    m_used = int(item_row.get("monthly_edits") or 0) if item_row.get("edit_month") == cur_m else 0
    with st.container(border=True):
        st.markdown(f"#### ✏️ पुस्तक एडिट करें (#{sid})")
        if not is_admin_mode and m_used >= MAX_MONTHLY_EDITS:
            st.error(f"🚫 इस महीने अधिकतम {MAX_MONTHLY_EDITS} एडिट हो चुके हैं।")
            if st.button("✖️ बंद करें", key=f"{key_pfx}_edcls_{sid}"): st.session_state[state_key] = None; st.rerun()
            return
        with st.form(f"{key_pfx}_edform_{sid}"):
            old_it = str(item_row.get("item_type") or "Single E-book")
            new_it = st.radio("कैटलॉग प्रकार*", CATALOG_TYPES, index=(CATALOG_TYPES.index(old_it) if old_it in CATALOG_TYPES else 0), horizontal=True)
            s1, s2 = st.columns([2, 1])
            new_sname = s1.text_input("सीरीज़ / बंडल का नाम (यदि लागू हो)", value=str(item_row.get("series_name") or ""))
            new_vno = s2.number_input("भाग (Part/Vol)", 1, 100, int(item_row.get("volume_no") or 1), 1)
            old_sub = str(item_row.get("subject") or SUBJECTS[0])
            new_sub = st.selectbox("विषय / श्रेणी*", SUBJECTS, index=(SUBJECTS.index(old_sub) if old_sub in SUBJECTS else 0))
            c1, c2 = st.columns(2)
            old_pr = int(item_row.get("price") or 29)
            new_pr = c1.number_input("ई-बुक कीमत (₹)*", 10, 50000, old_pr, 10)
            new_bp = c2.number_input("Exclusive Rights / Bundle कीमत (₹, ≥500)*", min_value=500, value=max(500, int(item_row.get("bundle_price") or old_pr * 2)), step=50)
            if new_pr >= 500: st.markdown('<span style="color:#DC2626;font-weight:800;font-size:0.8rem;">🔴 चेतावनी: ₹500+ उच्च कीमत!</span>', unsafe_allow_html=True)
            new_title = st.text_input("शीर्षक / Title*", value=str(item_row.get("title") or ""))
            new_prev = st.text_area("मुफ्त सैंपल (Free Sample)*", value=str(item_row.get("preview") or ""), height=85)
            with db_session() as c: full_row = c.execute("SELECT full_content FROM scripts WHERE id=?", (sid,)).fetchone()
            orig_full = str(full_row["full_content"] if full_row else "")
            new_full = st.text_area("पूरी पुस्तक का कंटेंट*", value=orig_full, height=160)
            ec1, ec2 = st.columns(2)
            sav, can = ec1.form_submit_button("💾 सेव करें", type="primary", use_container_width=True), ec2.form_submit_button("✖️ रद्द करें", use_container_width=True)
        if can: st.session_state[state_key] = None; st.rerun()
        if sav:
            big_hike = (int(new_pr) >= int(old_pr * 1.5)) or (int(new_pr) - old_pr >= 100)
            core_chg = (new_title.strip() != str(item_row.get("title") or "").strip() or new_it != old_it or new_sub != old_sub or new_prev.strip() != str(item_row.get("preview") or "").strip() or new_full.strip() != orig_full.strip() or big_hike)
            new_st = "approved" if (is_admin_mode or not core_chg) else "pending"
            wc = len(new_full.split()); wpp = max(50, int(float(get_set("words_per_page", "250") or 250))); pc = max(1, math.ceil(wc / wpp))
            with db_session() as c:
                c.execute("UPDATE scripts SET item_type=?,series_name=?,volume_no=?,subject=?,category=?,title=?,price=?,bundle_price=?,preview=?,full_content=?,content_hash=?,status=?,edit_month=?,monthly_edits=?,word_count=?,page_count=? WHERE id=?",
                          (new_it, new_sname.strip(), int(new_vno), new_sub, new_sub, new_title.strip(), int(new_pr), int(new_bp), new_prev.strip(), new_full.strip(), hashlib.sha256(new_full.strip().lower().encode()).hexdigest(), new_st, cur_m, (m_used if is_admin_mode else m_used + 1), wc, pc, sid))
            clear_script_caches(); st.session_state[state_key] = None
            st.toast("⏳ मुख्य बदलाव पर पुस्तक दोबारा Admin Review में गई!" if new_st == "pending" else "✅ अपडेट हो गई!"); st.rerun()

# SIDEBAR
with st.sidebar:
    st.markdown(render_header_logo_html("E-book & Bundle Store"), unsafe_allow_html=True)
    st.markdown('<div class="sb-sec-lbl">EXPLORE CATALOG</div>', unsafe_allow_html=True)
    for ico, cname in [("📚", "सभी पुस्तकें"), ("📘", "Single E-book"), ("📖", "Book Series"), ("📦", "Bundle Pack")] + [("🏷️", s) for s in SUBJECTS[:4]]:
        st.button(f"{ico}  {cname}", key=f"sb_c_{cname}", on_click=go_cat_cb, args=(cname,), type=("primary" if (cur_pg == "home" and st.session_state.menu_cat == cname) else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">STORE & PUBLISH</div>', unsafe_allow_html=True)
    st.button("＋  नई पुस्तक अपलोड (Publish)", key="sb_b_crt", on_click=go_page_cb, args=("create",), type=("primary" if cur_pg == "create" else "secondary"), use_container_width=True)
    st.button("🛒  मेरा कार्ट (Cart)", key="sb_b_cart", on_click=go_page_cb, args=("cart",), type=("primary" if cur_pg == "cart" else "secondary"), use_container_width=True)
    st.button("📚  मेरी Library", key="sb_b_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg == "library" else "secondary"), use_container_width=True)
    st.button("📊  Sales Reports", key="sb_b_rep", on_click=go_page_cb, args=("reports",), type=("primary" if cur_pg == "reports" else "secondary"), use_container_width=True)
    st.markdown('<div class="sb-sec-lbl">QUICK MENU</div>', unsafe_allow_html=True)
    st.button("🔔  Notifications", key="sb_q_not", on_click=go_page_cb, args=("notifications",), type=("primary" if cur_pg == "notifications" else "secondary"), use_container_width=True)
    st.button("⚙️  Settings (Profile)", key="sb_q_set", on_click=go_page_cb, args=("profile",), type=("primary" if cur_pg == "profile" else "secondary"), use_container_width=True)
    st.button("🔍  Search", key="sb_q_src", on_click=go_page_cb, args=("home",), type="secondary", use_container_width=True)
    if show_admin_tab: st.button("🛡️  Admin", key="sb_q_adm", on_click=go_page_cb, args=("admin",), type=("primary" if cur_pg == "admin" else "secondary"), use_container_width=True)
    st.button("🏦  लेखक पेआउट व KYC", key="sb_m_pay", on_click=go_page_cb, args=("payouts",), type=("primary" if cur_pg == "payouts" else "secondary"), use_container_width=True)
    st.button("⚖️  Copyright Claim Portal", key="sb_m_cpy", on_click=go_page_cb, args=("copyright_portal",), type=("primary" if cur_pg == "copyright_portal" else "secondary"), use_container_width=True)
    st.button("📣  Follow Us", key="sb_m_fol", on_click=go_page_cb, args=("follow",), type=("primary" if cur_pg == "follow" else "secondary"), use_container_width=True)
    if user:
        if st.button("🚪 Logout", key="sb_logout", type="secondary", use_container_width=True):
            st.session_state.pop("_local_auth_tok", None); remove_cookie_val("sm_usr"); invalidate_user_cache()
            try: st.logout()
            except Exception: st.rerun()

# GLOBAL 24-HOUR LIVE ALERT TICKER (OUTSIDE ALL PAGES)
ga = get_active_global_alert()
if ga and cur_pg != "book_view":
    gc1, gc2 = st.columns([2.8, 1])
    gc1.markdown(f'<div class="sm-ticker">🆕 ताज़ा प्रकाशन: <b>{html.escape(str(ga["title"])[:36])}</b> — ✍️ {html.escape(str(ga["author_name"]))}</div>', unsafe_allow_html=True)
    gc2.button("📖 अभी पढ़ें", key=f"ga_btn_{ga['id']}", on_click=go_book_cb, args=(int(ga["script_id"]),), type="primary", use_container_width=True)

# BOOK_VIEW (PROTECTED READER + STRIKE SYSTEM + SERIES GROUP + DIRECT RAZORPAY BUY NOW)
if cur_pg == "book_view" and st.session_state.open_id:
    sid = int(st.session_state.open_id)
    item = get_book_by_id_cached(sid)
    b1, b2 = st.columns(2)
    b1.button("⬅️ वापस जाएं (Back)", key=f"bv_bh_{sid}", on_click=go_page_cb, args=("home",), use_container_width=True)
    if item: b2.button("👤 लेखक प्रोफाइल", key=f"bv_ba_{sid}", on_click=go_author_cb, args=(int(item["seller_id"]),), use_container_width=True)
    if not item:
        st.error("पुस्तक उपलब्ध नहीं है।")
    else:
        is_sold_out = int(rget(item, "is_sold_out", 0) or 0) == 1
        is_excl_owner = bool(user and int(rget(item, "exclusive_buyer_id", 0) or 0) == int(user["id"]))
        is_purchased = (sid in st.session_state.unlocked) or is_excl_owner
        if not is_purchased and user:
            with db_session() as c:
                if c.execute("SELECT id FROM orders WHERE script_id=? AND buyer_id=? AND payment_status='approved'", (sid, user["id"])).fetchone(): is_purchased = True

        if is_sold_out and not is_excl_owner:
            st.error("🔒 यह पुस्तक **Exclusive Rights** में बिक चुकी है।")
        else:
            is_self_seller = bool(user and int(user["id"]) == int(item["seller_id"]))
            st.markdown(f"<span class='sm-badge'>{html.escape(str(rget(item,'item_type','Single E-book')))}</span><span class='sm-badge sm-badge-dark'>{html.escape(str(rget(item,'subject','')))}</span>", unsafe_allow_html=True)
            st.markdown(f"## {item['title']}")
            fc_col1, fc_col2 = st.columns([2.2, 1])
            fc_col1.caption(f"✍️ {item['author']} | 📄 {int(rget(item,'page_count',1) or 1)} पेज | ⭐ {float(rget(item,'avg_rating',0) or 0):.1f} ({int(rget(item,'rating_count',0) or 0)}) | 🔓 {item['unlocks_count']}")
            if user and int(user["id"]) != int(item["seller_id"]):
                with db_session() as c: is_flw = bool(c.execute("SELECT id FROM follows WHERE follower_id=? AND creator_id=?", (int(user["id"]), int(item["seller_id"]))).fetchone())
                if fc_col2.button(("Following ✓" if is_flw else "➕ Follow"), key=f"bv_flw_{sid}", type=("secondary" if is_flw else "primary"), use_container_width=True):
                    toggle_follow_creator(int(user["id"]), int(item["seller_id"])); st.rerun()

            render_cover(item)
            with st.expander("📖 Read Free Sample (मुफ़्त सैंपल पढ़ें)", expanded=True):
                st.write(item["preview"])

            # Book Series grouping
            sname = str(rget(item, "series_name", "") or "").strip()
            if sname:
                vols = get_series_volumes_cached(sname)
                if len(vols) > 1:
                    st.markdown(f"#### 📚 सीरीज़ के अन्य भाग: *{html.escape(sname)}*")
                    for v in vols:
                        vc1, vc2 = st.columns([2.5, 1])
                        vc1.write(f"• **Vol.{int(v['volume_no'] or 1)}:** {v['title']} (**₹{v['price']}**)")
                        if int(v["id"]) != sid: vc2.button("खोलें ➡️", key=f"gv_{v['id']}", on_click=go_book_cb, args=(int(v["id"]),), use_container_width=True)

            if is_purchased:
                st.success("🎉 यह ई-बुक आपकी लाइब्रेरी में अनलॉक है!")
                u_lbl = f"{user['name']} ({user['email']})" if user else "Reader"
                render_protected_reader(item["full_content"], u_lbl)
                if is_excl_owner:
                    st.download_button("⬇️ Exclusive फाइल डाउनलोड (.txt)", f"{item['title']}\n\n{item['full_content']}", f"ScriptMandi_Exclusive_{sid}.txt", key=f"bv_dl_{sid}", type="primary")
                if user and st.button("⚠️ स्क्रीनशॉट/रिकॉर्डिंग टेस्ट स्ट्राइक (3-Strike Security)", key=f"stk_t_{sid}", type="secondary"):
                    _, smsg = register_reader_strike(user, f"Book #{sid}: {item['title'][:30]}")
                    st.error(smsg)
                if user and not is_self_seller:
                    with st.form(f"rev_f_{sid}"):
                        rt, cm = st.slider("⭐ इस पुस्तक को रेटिंग दें (1–5)", 1, 5, 5), st.text_input("रिव्यू लिखें (वैकल्पिक)")
                        if st.form_submit_button("⭐ रेटिंग सेव करें"):
                            with db_session() as c:
                                c.execute("INSERT INTO reviews (script_id,buyer_id,buyer_name,rating,comment,created_at) VALUES (?,?,?,?,?,?) ON CONFLICT(script_id,buyer_id) DO UPDATE SET rating=excluded.rating, comment=excluded.comment", (sid, int(user["id"]), user["name"], int(rt), cm.strip(), now_str()))
                                agg = c.execute("SELECT AVG(rating) AS av, COUNT(*) AS cnt FROM reviews WHERE script_id=?", (sid,)).fetchone()
                                c.execute("UPDATE scripts SET avg_rating=?, rating_count=? WHERE id=?", (round(float(agg["av"] or 0), 2), int(agg["cnt"] or 0), sid))
                            clear_script_caches(); st.success("✅ रेटिंग सेव!"); st.rerun()
            else:
                if is_self_seller:
                    st.error("🚫 लेखक अपनी ही पुस्तक नहीं खरीद सकते।")
                else:
                    norm_p = int(item["price"] or 0)
                    bp = int(rget(item, "bundle_price", 0) or 0) or max(500, norm_p * 2)
                    allow_excl = (int(rget(item, "copy_match_pct", 0) or 0) < 35)
                    lic_opts = [f"📘 Buy Now — Standard E-book (₹{norm_p})"]
                    if allow_excl:
                        lbl = f"💎 Buy Full Series / Exclusive Bundle (₹{bp})" if (sname or item["item_type"] in ("Book Series", "Bundle Pack")) else f"💎 Buy Exclusive Rights (₹{bp})"
                        lic_opts.append(lbl)
                    lic_sel = st.radio("खरीद विकल्प चुनें:", lic_opts, key=f"lic_r_{sid}")
                    lic_type = "exclusive" if "💎" in lic_sel else "standard"
                    base_p = bp if lic_type == "exclusive" else norm_p
                    res_busy = (lic_type == "exclusive" and int(rget(item, "exclusive_reserve_until", 0) or 0) > int(time.time()) and int(rget(item, "exclusive_reserve_by", 0) or 0) != (int(user["id"]) if user else -1))
                    if res_busy:
                        st.warning("⏳ यह Exclusive पैक अभी दूसरे खरीदार के लिए 10 मिनट के लिए रिज़र्व है।")
                    else:
                        cp_in = st.text_input("🎟️ डिस्काउंट कूपन कोड (वैकल्पिक):", key=f"cp_in_{sid}")
                        disc = apply_coupon_discount(base_p, cp_in)
                        pay_price = int(disc["final_price"])
                        if disc["note"]: st.info(disc["note"])
                        if user and st.button("🛒 Add to Cart", key=f"atc_{sid}", use_container_width=True):
                            with db_session() as c: c.execute("INSERT OR IGNORE INTO cart_items (user_id,script_id,license_type,created_at) VALUES (?,?,?,?)", (int(user["id"]), sid, lic_type, now_str()))
                            st.toast("✅ कार्ट में जुड़ गया!", icon="🛒")

                        def_ph = clean_phone(user["whatsapp"]) if (user and not str(user["whatsapp"]).startswith("g_")) else ""
                        if HAS_RZP:
                            st.markdown(f"### 💳 Direct Checkout — **₹{pay_price}**")
                            with st.form(f"rzp_b_{sid}"):
                                rn, rw = st.text_input("पूरा नाम*", value=(user["name"] if user else "")), st.text_input("10-अंकों का WhatsApp*", value=def_ph)
                                btn_txt = f"⚡ Buy Full Series / Bundle — ₹{pay_price}" if lic_type == "exclusive" else f"⚡ Buy Now via Razorpay — ₹{pay_price}"
                                if st.form_submit_button(btn_txt, type="primary", use_container_width=True):
                                    cw = clean_phone(rw)
                                    if rn.strip() and len(cw) == 10:
                                        with db_session() as c:
                                            if lic_type == "exclusive": c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]) if user else 0, int(time.time()) + RESERVE_LOCK_SECONDS, sid))
                                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,?,20,0,0,?,'pending',?)",
                                                            (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, rn.strip(), cw, f"RZP-{secrets.token_hex(4).upper()}", pay_price, base_p, disc["coupon_code"], disc["coupon_disc"], pay_price, now_str()))
                                        ok, ld = rzp_link(pay_price, item["title"], rn.strip(), cw, f"SM_{oid}", RZP_ID, RZP_SEC)
                                        if ok and ld.get("short_url"): st.session_state["rzp_wait"] = (oid, ld["id"], ld["short_url"], rn.strip())
                                        else: st.error(f"Razorpay त्रुटि: {ld}")
                                    else: st.error("⚠️ सही नाम और 10-अंकों का मोबाइल नंबर डालें।")
                            if st.session_state.get("rzp_wait"):
                                roid, rpl, rurl, rbn = st.session_state["rzp_wait"]
                                st.link_button("🔗 Pay Now on Razorpay", rurl, type="primary", use_container_width=True)
                                if st.button("🔄 पेमेंट वेरिफाई करें", key=f"rzp_chk_{sid}"):
                                    okc, fd = rzp_check(rpl, RZP_ID, RZP_SEC)
                                    if okc and fd.get("status") == "paid":
                                        approve_order_db(roid, (fd.get("payments") or [{}])[0].get("payment_id") or rpl)
                                        st.session_state.unlocked[sid] = rbn; st.session_state.pop("rzp_wait", None); st.rerun()
                                    else: st.warning(f"स्टेटस: {fd.get('status','pending')}")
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
                                                oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,coupon_code,coupon_discount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,refund_phone,refund_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,?,?,?,20,0,0,?,'pending',?,'none',?,?)",
                                                                (sid, item["title"], item["item_type"], lic_type, int(item["seller_id"]), item["author"], item["seller_whatsapp"], item["seller_upi"], int(user["id"]) if user else None, bn.strip(), cw, res_u, pay_price, base_p, disc["coupon_code"], disc["coupon_disc"], pay_price, b_ref.strip(), ss_b64, now_str()))
                                                save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="Manual UPI submitted")
                                                st.session_state[f"bk_gate_{sid}"] = False; invalidate_user_cache(); st.success("✅ ऑर्डर Pending में सबमिट!"); st.rerun()
    render_policies_footer(user, go_page_cb); st.stop()

# TOP BAR (NO WALLET MENTION!)
page_titles = {"home": "E-book & Bundle Store", "create": "Publish Book", "library": "My Library", "reports": "Sales Reports", "payouts": "Payouts & KYC", "cart": "Book Cart", "profile": "Profile", "follow": "Follow Us", "notifications": "Notifications", "copyright_portal": "Copyright", "help_desk": "Help Desk", "admin": "Admin"}
th1, th2, th3, th4, th5 = st.columns([1.65, 0.42, 0.45, 0.5, 1.1])
th1.markdown(render_header_logo_html(page_titles.get(cur_pg, "E-book Store")), unsafe_allow_html=True)
if th2.button("＋", key="top_crt_btn", help="नई पुस्तक अपलोड", use_container_width=True): go_page_cb("create"); st.rerun()
if th3.button("📤", key="top_share_btn", help="शेयर करें", use_container_width=True): st.session_state.show_share_box = not st.session_state.show_share_box; st.rerun()
notif_cnt = get_user_notifications(user)[1] if user else 0
if th4.button(f"🔔{notif_cnt if notif_cnt > 0 else ''}", key="top_bell_btn", help="नोटिफ़िकेशन", use_container_width=True): go_page_cb("notifications"); st.rerun()
if th5.button(f"👤 {str(rget(user,'pen_name','') or user['name']).split()[0][:8]}" if user else "🔵 Login", key="top_wal_btn", use_container_width=True):
    go_page_cb("profile" if user else "payouts"); st.rerun()

if st.session_state.show_share_box:
    with st.container(border=True): st.markdown("#### 📤 Script Mandi शेयर करें"); _share_inner()

# HOME (SINGLE E-BOOKS, BOOK SERIES, BUNDLES + FOLLOW + FREE SAMPLE + BUY NOW)
if cur_pg == "home":
    if user:
        with db_session() as c: c_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM cart_items WHERE user_id=?", (int(user["id"]),)).fetchone()["cnt"])
        if c_cnt > 0:
            rc1, rc2 = st.columns([2.2, 1])
            rc1.info(f"🛒 आपके कार्ट में **{c_cnt} ई-बुक्स** हैं!")
            if rc2.button("कार्ट खोलें ➡️", key="home_go_cart", type="primary", use_container_width=True): go_page_cb("cart"); st.rerun()

    sc1, sc2 = st.columns([2.3, 1])
    qf = sc1.text_input("🔍 खोजें...", placeholder="ई-बुक, सीरीज़, बंडल या लेखक का नाम लिखें...", label_visibility="collapsed", key="home_search_q")
    sort_opts = ["नई पुस्तकें", "कम कीमत", "ज़्यादा कीमत"]
    sel_sort = sc2.selectbox("क्रम", sort_opts, index=sort_opts.index(st.session_state.home_sort), label_visibility="collapsed", key="home_sort_sel")
    if sel_sort != st.session_state.home_sort: st.session_state.home_sort = sel_sort; st.rerun()

    if st.session_state.recently_viewed:
        all_map = {int(x["id"]): x for x in get_approved_books_cached()}
        rv_items = [all_map[i] for i in st.session_state.recently_viewed if i in all_map][:4]
        if rv_items:
            st.caption("🕒 **हाल ही में देखी गई:**")
            rcols = st.columns(len(rv_items))
            for idx, rvi in enumerate(rv_items): rcols[idx].button(f"📖 {rvi['title'][:13]}", key=f"rv_{rvi['id']}", on_click=go_book_cb, args=(int(rvi["id"]),), use_container_width=True)

    q_low = qf.strip().lower()
    rows = [r for r in get_approved_books_cached() if normalize_cat_match(r, st.session_state.menu_cat) and (not q_low or any(q_low in str(r.get(fld, "")).lower() for fld in ("title", "author", "series_name", "subject", "preview")))]
    if st.session_state.home_sort == "कम कीमत": rows = sorted(rows, key=lambda x: int(x.get("price") or 0))
    elif st.session_state.home_sort == "ज़्यादा कीमत": rows = sorted(rows, key=lambda x: int(x.get("price") or 0), reverse=True)

    my_follows = set()
    if user:
        with db_session() as c: my_follows = {int(x["creator_id"]) for x in c.execute("SELECT creator_id FROM follows WHERE follower_id=?", (int(user["id"]),)).fetchall()}

    shown = rows[:int(st.session_state.home_limit)]
    if not shown: st.info("इस कैटेगरी में अभी कोई पुस्तक नहीं है।")
    for r in shown:
        rid, aid = int(r["id"]), int(r["seller_id"])
        render_yt_list_card(r)
        if is_item_owner(r, user):
            ca1, ca2, ca3 = st.columns([1.25, 1.15, 0.38])
            ca1.button(f"👤 {str(r['author'])[:14]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(aid,), type="secondary", use_container_width=True)
            ca2.button("⚡ Buy / Preview", key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
            if ca3.button("⋮", key=f"cardact_dot_{rid}", type="secondary", use_container_width=True): st.session_state.home_edit_sid = None if st.session_state.home_edit_sid == rid else rid; st.rerun()
            if st.session_state.home_edit_sid == rid: render_live_edit_form(r, "hed", "home_edit_sid", is_admin_mode=False)
        else:
            ca1, ca2, ca3, ca4 = st.columns([1.15, 0.85, 0.7, 1.1])
            ca1.button(f"👤 {str(r['author'])[:11]}", key=f"cardact_auth_{rid}", on_click=go_author_cb, args=(aid,), type="secondary", use_container_width=True)
            is_f = aid in my_follows
            if ca2.button(("Following ✓" if is_f else "Follow"), key=f"cardact_flw_{rid}", type="secondary", use_container_width=True):
                if not user: go_page_cb("payouts"); st.rerun()
                toggle_follow_creator(int(user["id"]), aid); st.rerun()
            if ca3.button("📖 Free", key=f"cardact_smp_{rid}", type="secondary", use_container_width=True):
                st.session_state.show_sample_sid = None if st.session_state.show_sample_sid == rid else rid; st.rerun()
            buy_lbl = "⚡ Buy Bundle" if (r.get("item_type") in ("Book Series", "Bundle Pack") or int(r.get("bundle_price") or 0) > 0) else "⚡ Buy Now"
            ca4.button(buy_lbl, key=f"cardact_buy_{rid}", on_click=go_book_cb, args=(rid,), type="primary", use_container_width=True)
            if st.session_state.show_sample_sid == rid:
                st.info(f"**मुफ़्त सैंपल — {r['title']}:**\n\n{r['preview']}")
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
        with db_session() as c: is_f = bool(c.execute("SELECT id FROM follows WHERE follower_id=? AND creator_id=?", (int(user["id"]), aid)).fetchone())
        if st.button(("Following ✓" if is_f else "➕ Follow करें"), key=f"flw_{aid}", type=("secondary" if is_f else "primary")):
            toggle_follow_creator(int(user["id"]), aid); st.rerun()
    for r in a_items:
        render_yt_list_card(r); st.button("⚡ Buy / Read Sample ➡️", key=f"ab_{r['id']}", on_click=go_book_cb, args=(int(r["id"]),), type="primary", use_container_width=True)

elif cur_pg == "create":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;">➕ नई E-book, Book Series या Bundle प्रकाशित करें</div><div style="font-size:0.8rem;color:#5F6368;">दैनिक सीमा: 5 पुस्तकें • कवर ≤40 KB WebP • 50,000 शब्द</div></div></div>', unsafe_allow_html=True)
    pop_nid = st.session_state.pop("_create_popup_id", None)
    if pop_nid: show_upload_popup(int(pop_nid))
    if not user: render_login_with_consent("crt", set_cookie_val)
    else:
        with db_session() as c: today_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM scripts WHERE (seller_id=? OR seller_whatsapp=?) AND created_at LIKE ?", (int(user["id"]), user["whatsapp"], today_str() + "%")).fetchone()["cnt"])
        fv, auth_disp = int(st.session_state.docx_up_ver), str(rget(user, "pen_name", "") or user["name"])
        st.info(f"✍️ लेखक: **{auth_disp}** | आज अपलोड: **{today_cnt}/{MAX_DAILY_UPLOADS}**")
        if today_cnt >= MAX_DAILY_UPLOADS:
            st.error(f"🚫 आज की दैनिक सीमा ({MAX_DAILY_UPLOADS}/{MAX_DAILY_UPLOADS}) पूरी हो गई है।")
        else:
            if today_cnt >= NORMAL_DAILY_UPLOADS: st.warning("⚠️ यह आज की 4थी/5वीं पुस्तक है — इसकी बिक्री का 90% ऐप/GSTC व 10% लेखक को मिलेगा।")
            itype = st.radio("कैटलॉग प्रकार*", CATALOG_TYPES, horizontal=True, key=f"create_type_{fv}")
            u_docx = st.file_uploader("📄 Word (.docx) से टेक्स्ट निकालें (≤2 MB)", type=["docx"], key=f"docx_up_{fv}")
            if u_docx is not None and HAS_DOCX and len(u_docx.getvalue()) <= MAX_DOCX_BYTES:
                sig = f"{fv}:{u_docx.name}:{len(u_docx.getvalue())}"
                if st.session_state.get("_last_docx_sig") != sig:
                    ext = extract_docx_text(u_docx.getvalue())
                    if ext.strip(): st.session_state[f"create_content_{fv}"] = " ".join(ext.split()[:MAX_CONTENT_WORDS]); st.session_state["_last_docx_sig"] = sig; st.success("✅ .docx से टेक्स्ट भरा गया!")
            s1, s2 = st.columns([2, 1])
            sname = s1.text_input("Book Series / Bundle नाम (वैकल्पिक)", placeholder="जैसे: भारत की ऐतिहासिक कथाएँ", key=f"create_sn_{fv}")
            vno = s2.number_input("Volume / Part No.", 1, 100, 1, 1, key=f"create_vn_{fv}")
            isub = st.selectbox("विषय / श्रेणी*", SUBJECTS, key=f"create_sub_{fv}")
            c1, c2 = st.columns(2)
            iprice = c1.number_input("ई-बुक कीमत (₹)*", 10, 50000, 29, 10, key=f"create_price_{fv}")
            ibundle_p = c2.number_input("Exclusive Rights / Full Bundle कीमत (₹, ≥500)*", min_value=500, value=999, step=50, key=f"create_bp_{fv}")
            if iprice >= 500: c1.markdown('<span style="color:#DC2626;font-weight:800;font-size:0.8rem;">🔴 चेतावनी: ₹500+ उच्च कीमत!</span>', unsafe_allow_html=True)
            ititle = st.text_input("शीर्षक / Book Title*", key=f"create_title_{fv}")
            iprev = st.text_area("मुफ़्त सैंपल (Read Free Sample)*", height=85, key=f"create_prev_{fv}")
            icontent = st.text_area("पूरी पुस्तक का टेक्स्ट (अधिकतम 50,000 शब्द)*", height=180, key=f"create_content_{fv}")
            wpp, max_pp = max(50, int(float(get_set("words_per_page", "250") or 250))), max(10, int(float(get_set("max_price_per_page", "100") or 100)))
            wc_live = len(icontent.split()); pc_live = max(1, math.ceil(wc_live / wpp)) if wc_live else 1
            st.caption(f"📊 शब्द: **{wc_live:,}** | अनुमानित पेज: **{pc_live}** | अधिकतम अनुमत कीमत: **₹{pc_live * max_pp}**")
            u_cov = st.file_uploader("🖼️ कवर फोटो (Auto WebP ≤40 KB)", type=["png", "jpg", "jpeg", "webp"], key=f"cov_up_{fv}")
            is_ai = st.checkbox("🤖 यह पुस्तक AI से बनाई गई है (AI Declaration)", key=f"create_ai_{fv}")
            zt_ok = st.checkbox("⚖️ मैं Zero-Tolerance नीति व IT Act Section 79 / Indemnity शर्तें स्वीकार करता हूँ।", key=f"create_zt_{fv}")
            if st.button("🚀 अभी प्रकाशित करें", key=f"create_subm_{fv}", type="primary", use_container_width=True):
                if not zt_ok: st.error("⚠️ कृपया कानूनी सहमति चेकबॉक्स पर टिक करें।")
                elif not (ititle.strip() and iprev.strip() and len(icontent.strip()) >= 30): st.error("⚠️ टाइटल, सैंपल व ≥30 अक्षरों का कंटेंट भरें।")
                elif wc_live > MAX_CONTENT_WORDS: st.error(f"🚫 अधिकतम {MAX_CONTENT_WORDS:,} शब्द सीमा।")
                elif int(iprice) > pc_live * max_pp: st.error(f"🚫 प्रति-पेज सीमा: {pc_live} पेज के लिए अधिकतम कीमत ₹{pc_live * max_pp} है।")
                else:
                    cov_b64 = compress_cover_b64(u_cov.getvalue(), MAX_COVER_BYTES) if (u_cov is not None and HAS_PIL) else ""
                    ch = hashlib.sha256(icontent.strip().lower().encode()).hexdigest()
                    with db_session() as c:
                        other_rows = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status!='rejected' ORDER BY id DESC LIMIT 120").fetchall()
                        hard_blk, sim_pct, m_sid, m_uid, warns = check_copyright_cross_match(ititle, iprev, icontent, other_rows)
                        if hard_blk: st.error(warns[0])
                        elif c.execute("SELECT id FROM scripts WHERE content_hash=? AND status!='rejected'", (ch,)).fetchone(): st.error("⚠️ यह पुस्तक पहले से अपलोड है!")
                        else:
                            tier_val = 4 if today_cnt >= NORMAL_DAILY_UPLOADS else 1
                            nid = db_insert(c, "INSERT INTO scripts (seller_id,item_type,series_name,volume_no,subject,category,title,author,price,bundle_price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,cover_path,is_ai_generated,word_count,page_count,copy_match_pct,copy_orig_script_id,copy_orig_author_id,daily_upload_tier,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?,?)",
                                            (int(user["id"]), itype, sname.strip(), int(vno), isub, isub, ititle.strip(), auth_disp, int(iprice), (int(ibundle_p) if sim_pct < 35 else 0), iprev.strip(), icontent.strip(), ch, str(user["whatsapp"]), str(user["upi_id"] or ""), cov_b64, 1 if is_ai else 0, wc_live, pc_live, sim_pct, m_sid or None, m_uid or None, tier_val, now_str()))
                            clear_script_caches(); invalidate_user_cache(); st.session_state.docx_up_ver = fv + 1; st.session_state._create_popup_id = nid; st.rerun()

elif cur_pg == "library":
    cleanup_old_refunded_orders(force=True)
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;">📚 मेरी Library</div><div style="font-size:0.8rem;color:#5F6368;">खरीदी हुई ई-बुक्स, Invoice व अपनी पुस्तकें</div></div></div>', unsafe_allow_html=True)
    if not user: render_login_with_consent("lib", set_cookie_val)
    else:
        lt1, lt2 = st.tabs(["🛒 खरीदी हुई (Purchased)", "✍️ मेरी प्रकाशित पुस्तकें"])
        with lt1:
            with db_session() as c: my_o = c.execute("SELECT o.*, s.full_content, s.exclusive_buyer_id FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? OR o.buyer_whatsapp=? ORDER BY o.id DESC", (user["id"], user["whatsapp"])).fetchall()
            for o in my_o:
                with st.container(border=True):
                    orig_a, disc_a = int(rget(o, "orig_amount", 0) or o["amount"]), int(rget(o, "coupon_discount", 0) or 0)
                    pr_str = f"मूल ₹{orig_a} − छूट ₹{disc_a} = **भुगतान ₹{o['amount']}**" if disc_a > 0 else f"**₹{o['amount']}**"
                    st.markdown(f"**#{o['id']} — {o['script_title']}** ({pr_str}) | **{o['payment_status'].upper()}**")
                    if o["payment_status"] == "approved":
                        st.success(f"✅ Invoice: `{rget(o,'invoice_no','-')}` | कोड: `{o['unlock_code']}`")
                        if o["full_content"]:
                            with st.expander("📖 पढ़ें"):
                                render_protected_reader(o["full_content"], f"{user['name']} ({user['email']})")
                                if str(rget(o, "license_type", "")) == "exclusive" or int(rget(o, "exclusive_buyer_id", 0) or 0) == int(user["id"]):
                                    st.download_button("⬇️ Exclusive फाइल डाउनलोड (.txt)", o["full_content"], f"ScriptMandi_{o['script_id']}.txt", key=f"ldt_{o['id']}", type="primary")
                    elif o["payment_status"] == "rejected": render_user_refund_notice(o)
        with lt2:
            with db_session() as c: my_up = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE seller_id=? OR seller_whatsapp=? ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
            for up in my_up:
                upid = int(up["id"])
                if int(up.get("is_sold_out") or 0) == 1: st.info(f"💎 **#{upid} {up['title']}** — Exclusive में बिक चुकी है।"); continue
                render_yt_list_card(up)
                la1, la2 = st.columns([2.1, 0.5])
                la1.markdown(f"<span style='font-size:0.78rem;color:#B45309;'>स्टेटस: <b>{str(up['status']).upper()}</b> • #{upid}</span>", unsafe_allow_html=True)
                if up["status"] != "pending" and la2.button("✏️", key=f"cardact_dot_lib_{upid}", type="secondary", use_container_width=True):
                    st.session_state.lib_edit_sid = None if st.session_state.lib_edit_sid == upid else upid; st.rerun()
                if st.session_state.lib_edit_sid == upid: render_live_edit_form(up, "led", "lib_edit_sid", is_admin_mode=False)

elif cur_pg == "reports":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 48)}<div><div style="font-size:1.2rem;font-weight:800;">📊 लेखक बिक्री रिपोर्ट</div></div></div>', unsafe_allow_html=True)
    if not user: render_login_with_consent("rep", set_cookie_val)
    else:
        with db_session() as c: my_sales = [dict(x) for x in c.execute("SELECT * FROM orders WHERE (seller_id=? OR seller_whatsapp=?) AND payment_status='approved' ORDER BY id DESC", (int(user["id"]), user["whatsapp"])).fetchall()]
        if not my_sales: st.info("अभी कोई सफल बिक्री नहीं हुई है।")
        else:
            r_html = [f"<tr><td>{o['invoice_no'] or ('#'+str(o['id']))}</td><td>{html.escape(str(o['script_title'])[:20])}</td><td>₹{o['amount']}</td><td>₹{o['admin_cut']}</td><td>₹{rget(o,'gstc_amount',0)}</td><td>{fmt_paise(rget(o,'gateway_fee_paise',0))}</td><td style='color:#047857;font-weight:800;'>{fmt_paise(rget(o,'seller_paise',0) or int(o['seller_earning'])*100)}</td></tr>" for o in my_sales]
            st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Invoice</th><th>पुस्तक</th><th>बिक्री</th><th>ऐप</th><th>GSTC</th><th>GW शुल्क</th><th>शुद्ध कमाई</th></tr></thead><tbody>" + "".join(r_html) + "</tbody></table></div>", unsafe_allow_html=True)

else:
    render_extra_pages(cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, go_page_cb, render_live_edit_form, set_cookie_val, remove_cookie_val)

render_policies_footer(user, go_page_cb)

bn1, bn2, bn3 = st.columns([1, 0.72, 1.08])
bn1.button("🏠 Home", key="bnav_home", on_click=go_page_cb, args=("home",), type=("primary" if cur_pg == "home" else "secondary"), use_container_width=True)
bn2.button("＋", key="bnav_create", on_click=go_page_cb, args=("create",), type="primary", use_container_width=True)
bn3.button("📚 Library", key="bnav_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg in ("library", "profile") else "secondary"), use_container_width=True)