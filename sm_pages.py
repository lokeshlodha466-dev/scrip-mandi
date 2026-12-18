import base64, html, re, secrets, time, urllib.parse
import streamlit as st

from sm_admin import render_admin_panel
from sm_backend import (
    HAS_PIL, MAX_DP_BYTES, MAX_EVIDENCE_BYTES, MAX_SCREENSHOT_BYTES, MIN_WITHDRAW_AMT,
    RESERVE_LOCK_SECONDS, apply_referral_code_to_user, approve_order_db,
    calculate_discounted_price, check_session_lock, clean_phone, clear_script_caches,
    compress_dp_1_to_3kb, compress_image_b64, compress_screenshot_b64, cur_month_str,
    db_insert, db_session, fmt_wallet, get_creator_rank_badge, get_ref_settings, get_set,
    get_user_notifications, invalidate_user_cache, is_creator_eligible_for_10pct_perk,
    is_profile_complete_for_payout, is_utr_used_anywhere, is_valid_utr, make_qr_cached,
    make_upi_uri, now_str, record_failed_attempt, render_glossy_social_html,
    render_login_with_consent, reset_failed_attempts, rget, rzp_check, rzp_link,
    save_order_proof_row, svg_img_tag, validate_indian_phone, verify_pwd,
)

def _manual_pay_gate(gate_key: str, upi: str, amt: int, note: str, key_prefix: str):
    """Pay Now क्लिक + पेमेंट स्क्रीनशॉट अपलोड करने के बाद ही 12-अंकों का UTR बॉक्स खोलता है।"""
    qrb, _ = make_qr_cached(upi, int(amt), note)
    if qrb: st.image(qrb, width=155)
    st.markdown(f"**UPI:** `{upi}` | **राशि:** ₹{int(amt)}")
    uri = make_upi_uri(upi, int(amt), note)
    c1, c2 = st.columns(2)
    c1.markdown(f'<a href="{html.escape(uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.86rem;padding:0.55rem;border-radius:18px;text-decoration:none;">📲 Pay Now (UPI ऐप)</a>', unsafe_allow_html=True)
    if c2.button("✅ मैंने Pay Now किया", key=f"{key_prefix}_pclk", type="secondary", use_container_width=True):
        st.session_state[gate_key] = True
    if not st.session_state.get(gate_key):
        st.info("🔒 पेमेंट करने के लिए ऊपर **Pay Now** दबाएं, फिर पेमेंट स्क्रीनशॉट अपलोड करें — उसके बाद ही UTR बॉक्स खुलेगा।")
        return False, "", ""
    up_ss = st.file_uploader("📸 पेमेंट स्क्रीनशॉट अपलोड करें (अनिवार्य — Auto ≤80 KB)*", type=["png", "jpg", "jpeg", "webp"], key=f"{key_prefix}_ss")
    if up_ss is None:
        st.warning("🔒 UTR नंबर भरने से पहले कृपया वैध पेमेंट स्क्रीनशॉट अपलोड करें।")
        return False, "", ""
    ss_b64 = compress_screenshot_b64(up_ss.getvalue(), MAX_SCREENSHOT_BYTES) if HAS_PIL else ""
    utr_in = st.text_input("12-अंकों का UTR नंबर*", placeholder="असली 12-अंकों का UTR लिखें", key=f"{key_prefix}_utr")
    return True, ss_b64, utr_in

def render_extra_pages(
    cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC,
    SUB_PRICE, PER_PAGE_RATE, APP_IST_TZ, go_page_cb, render_live_edit_form,
    set_cookie_val, remove_cookie_val,
):
    has_rzp = bool(RZP_ID and RZP_SEC)

    # 1. NOTIFICATIONS + ADMIN BROADCAST BAR
    if cur_pg == "notifications":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("bell", 44)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">🔔 नोटिफ़िकेशन व ताज़ा अपडेट</div><div style="font-size:0.8rem;color:#5F6368;">ऑर्डर, पोस्ट अप्रूवल, पेआउट और ब्रॉडकास्ट संदेश</div></div></div>', unsafe_allow_html=True)
        if show_admin_tab and st.session_state.is_admin:
            with st.expander("📣 Admin Broadcast Bar (सभी या चुनिंदा यूज़र्स को संदेश भेजें)", expanded=True):
                with st.form("adm_bcast_f", clear_on_submit=True):
                    b_tgt = st.number_input("User ID (0 = सभी यूज़र्स)", min_value=0, value=0, step=1)
                    b_tit = st.text_input("शीर्षक*")
                    b_msg = st.text_area("संदेश*", height=70)
                    if st.form_submit_button("📣 नोटिफिकेशन भेजें", type="primary"):
                        if b_tit.strip() and b_msg.strip():
                            with db_session() as c:
                                c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(b_tgt), b_tit.strip(), b_msg.strip(), now_str()))
                            clear_script_caches(); st.success("✅ नोटिफिकेशन भेज दिया गया!"); st.rerun()
        if not user:
            render_login_with_consent("notif", set_cookie_val); return
        alerts, _ = get_user_notifications(user)
        if not alerts: st.info("अभी कोई नया नोटिफ़िकेशन नहीं है।")
        for al in alerts:
            with st.container(border=True):
                st.markdown(f"**{al['icon']} {html.escape(str(al['title']))}**")
                st.caption(f"{al['msg']} • {al['time']}")

    # 2. PROFILE (AUTO 1-3 KB DP + 6 RANK BADGES + PUBLIC BIO + SECRET 1,000 PERK — NO KYC TAB!)
    elif cur_pg == "profile":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("profile", 46)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">👤 लेखक प्रोफ़ाइल व रैंक</div><div style="font-size:0.8rem;color:#5F6368;">Auto 1–3 KB DP • क्रिएटर रैंक बैज • पब्लिक परिचय</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("prof", set_cookie_val); return

        with db_session() as c:
            f_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM followers WHERE creator_id=?", (int(user["id"]),)).fetchone()["cnt"])
            my_live = [dict(x) for x in c.execute("SELECT id,title,low_comm_perk FROM scripts WHERE seller_id=? AND status='approved' AND COALESCE(is_sold_out,0)=0 ORDER BY id DESC", (int(user["id"]),)).fetchall()]
        rk_lbl, rk_bg, rk_fg = get_creator_rank_badge(f_cnt)
        st.markdown(f'<span style="display:inline-block;background:{rk_bg};color:{rk_fg};padding:4px 12px;border-radius:14px;font-weight:800;font-size:0.82rem;margin-bottom:8px;">{rk_lbl} • 👥 {f_cnt} फ़ॉलोअर्स</span>', unsafe_allow_html=True)

        dp_src = str(rget(user, "dp_b64", "") or "")
        c_dp1, c_dp2 = st.columns([1, 2.2])
        if dp_src.startswith("data:image/"):
            raw_kb = len(base64.b64decode(dp_src.split(",", 1)[1])) / 1024.0
            c_dp1.markdown(f'<img src="{html.escape(dp_src, quote=True)}" style="width:88px;height:88px;border-radius:50%;object-fit:cover;border:2.5px solid #D97706;">', unsafe_allow_html=True)
            c_dp1.caption(f"DP: {raw_kb:.2f} KB")
        else:
            c_dp1.markdown(svg_img_tag("profile", 84), unsafe_allow_html=True)
        with c_dp2:
            up_dp = st.file_uploader("📸 नई प्रोफ़ाइल फ़ोटो (Auto 1–3 KB)", type=["png", "jpg", "jpeg", "webp"], key="dp_auto_up")
            if up_dp is not None and HAS_PIL:
                dp_b64 = compress_dp_1_to_3kb(up_dp.getvalue())
                raw_len = len(base64.b64decode(dp_b64.split(",", 1)[1]))
                if raw_len <= MAX_DP_BYTES and st.button(f"💾 DP सेव करें ({raw_len/1024:.2f} KB)", key="save_dp_btn", type="primary"):
                    with db_session() as c: c.execute("UPDATE sm_users SET dp_b64=? WHERE id=?", (dp_b64, int(user["id"])))
                    clear_script_caches(); invalidate_user_cache(); st.rerun()

        with st.form("pub_prof_f"):
            pen_name = st.text_input("पेन नेम / उपनाम*", value=str(rget(user, "pen_name", "") or user["name"]))
            bio = st.text_area("शॉर्ट बायो*", value=str(rget(user, "bio", "")), height=80)
            genres, langs = st.text_input("विशेषज्ञता (Genre)", value=str(rget(user, "genres", ""))), st.text_input("मुख्य भाषाएँ", value=str(rget(user, "languages", "")))
            exp, slinks = st.text_input("लिखने का अनुभव", value=str(rget(user, "experience", ""))), st.text_input("सोशल मीडिया लिंक", value=str(rget(user, "social_links", "")))
            if st.form_submit_button("💾 पब्लिक प्रोफ़ाइल सेव करें", type="primary", use_container_width=True):
                with db_session() as c: c.execute("UPDATE sm_users SET pen_name=?,bio=?,genres=?,languages=?,experience=?,social_links=? WHERE id=?", (pen_name.strip(), bio.strip(), genres.strip(), langs.strip(), exp.strip(), slinks.strip(), int(user["id"])))
                clear_script_caches(); invalidate_user_cache(); st.success("✅ पब्लिक प्रोफ़ाइल सेव!"); st.rerun()

        # Secret 1,000-follower 10% commission perk (up to 5 scripts)
        if is_creator_eligible_for_10pct_perk(int(user["id"])) and my_live:
            st.write("---"); st.success("🏆 **VIP क्रिएटर लाभ खुला!** आप अपनी चुनिंदा **5 रचनाओं** पर मात्र **10% कमीशन** चुन सकते हैं:")
            cur_sel = [s["id"] for s in my_live if int(s.get("low_comm_perk") or 0) == 1]
            opts = {f"#{s['id']} {s['title'][:35]}": int(s["id"]) for s in my_live}
            picked = st.multiselect("अधिकतम 5 रचनाएं चुनें:", list(opts.keys()), default=[k for k, v in opts.items() if v in cur_sel], max_selections=5)
            if st.button("💾 10% कमीशन लाभ सेव करें", key="save_perk_btn", type="primary"):
                ids = {opts[p] for p in picked}
                with db_session() as c:
                    c.execute("UPDATE scripts SET low_comm_perk=0 WHERE seller_id=?", (int(user["id"]),))
                    for sid_p in ids: c.execute("UPDATE scripts SET low_comm_perk=1 WHERE id=? AND seller_id=?", (int(sid_p), int(user["id"])))
                clear_script_caches(); st.success("✅ VIP 10% कमीशन लाभ लागू हो गया!"); st.rerun()

    # 3. WALLET, KYC (DOUBLE ENTRY + ₹100 FEE + +91 WHATSAPP 6-DIGIT VERIFY + HOLD/AVAILABLE)
    elif cur_pg == "wallet":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("wallet", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">👛 वॉलेट, KYC व 1 तारीख ऑटो-पेआउट</div><div style="font-size:0.8rem;color:#5F6368;">उपलब्ध व होल्ड बैलेंस • +91 WhatsApp सत्यापन • 1 तारीख पेआउट</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("wal", set_cookie_val); return

        hold_m = str(rget(user, "payout_hold_month", "") or "")
        hold_rs = int(rget(user, "hold_balance", 0) or 0)
        is_held_now = (hold_m == cur_month_str())
        st.markdown(
            f'<div class="sm-kpi-grid">'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">💰 उपलब्ध बैलेंस (Available)</div><div class="sm-kpi-val" style="color:#047857;">{fmt_wallet(user)}</div></div>'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">⏸️ होल्ड / ज़ब्त बैलेंस (On Hold)</div><div class="sm-kpi-val" style="color:#B91C1C;">₹{hold_rs}</div></div>'
            f'</div>', unsafe_allow_html=True,
        )
        if is_held_now:
            st.error(f"⛔ **अकाउंट इस माह Hold पर है:** {rget(user, 'hold_reason', 'गलत विवरण')} — अगले महीने की 1 तारीख को सही विवरण पर स्वतः अनलॉक होगा।")

        wt1, wt2, wt3 = st.tabs(["📅 ऑटो मासिक पेआउट (KYC)", "➕ Add Money", "📜 Passbook"])
        with wt1:
            prof_ok, missing_flds = is_profile_complete_for_payout(user)
            wa_req = (get_set("wa_verify_enabled", "1") == "1")
            wa_ok = (int(rget(user, "wa_verified", 0) or 0) == 1)
            kyc_locked = (int(rget(user, "kyc_locked", 0) or 0) == 1)
            kyc_edit_ok = (int(rget(user, "kyc_edit_unlocked", 0) or 0) == 1)
            first_free = (not kyc_locked) or str(user["whatsapp"]).startswith("g_") or (not str(rget(user, "upi_id", "")).strip())

            if prof_ok and (not wa_req or wa_ok):
                st.success(f"✅ **KYC वेरिफाइड!** हर महीने की 1 तारीख को आपका उपलब्ध बैलेंस (≥₹{MIN_WITHDRAW_AMT}) सीधे `{user['upi_id']}` पर भेजा जाएगा।")
            elif not prof_ok:
                st.info(f"📋 1 तारीख पेआउट के लिए ये विवरण भरें (पहली बार ₹0 मुफ़्त): **{', '.join(missing_flds)}**")

            # WhatsApp +91 6-Digit Verification
            if wa_req and not wa_ok and validate_indian_phone(rget(user, "whatsapp", ""))[0]:
                st.warning("📲 **₹0 खर्च WhatsApp नंबर सत्यापन बाकी है**")
                adm_wa = clean_phone(get_set("admin_whatsapp", "9876543210"))
                cur_code = str(rget(user, "wa_verify_code", "") or "")
                if not cur_code:
                    cur_code = f"SM-{secrets.token_hex(3).upper()}"
                    with db_session() as c: c.execute("UPDATE sm_users SET wa_verify_code=? WHERE id=?", (cur_code, int(user["id"])))
                    invalidate_user_cache()
                wa_msg = f"Namaste Admin, Script Mandi WhatsApp Verification Code: {cur_code} (User ID #{user['id']}, +91{user['whatsapp']})"
                wa_url = f"https://wa.me/91{adm_wa}?text={urllib.parse.quote(wa_msg)}"
                wc1, wc2 = st.columns(2)
                wc1.link_button("📲 Verify on WhatsApp", wa_url, type="primary", use_container_width=True)
                in_vc = wc2.text_input("कोड यहाँ दोबारा लिखें (Exact Match):", placeholder="SM-XXXXXX", key="wa_vc_in")
                if st.button("✅ WhatsApp कोड वेरिफाई करें", key="wa_vc_btn"):
                    is_lk, rem = check_session_lock("wa_vc")
                    if is_lk: st.error(f"🔒 {rem//60 + 1} मिनट के लिए लॉक है।")
                    elif in_vc.strip().upper() == cur_code.upper():
                        with db_session() as c: c.execute("UPDATE sm_users SET wa_verified=1 WHERE id=?", (int(user["id"]),))
                        reset_failed_attempts("wa_vc", int(user["id"])); invalidate_user_cache(); st.success("✅ नंबर वेरिफाइड!"); st.rerun()
                    else: st.error(record_failed_attempt("wa_vc", int(user["id"])))

            # KYC Form OR ₹100 Change Fee Gate
            if first_free or kyc_edit_ok:
                st.markdown("#### 🔒 पेआउट विवरण (दोहरा मिलान / Double-Entry Match)")
                cur_ph = clean_phone(rget(user, "whatsapp", "")) if not str(user["whatsapp"]).startswith("g_") else ""
                fname = st.text_input("असली पूरा नाम*", value=str(rget(user, "full_name", "") or user["name"]), key="kyc_fn")
                c1, c2 = st.columns([0.7, 2.3])
                c1.text_input("देश", value="🇮🇳 +91", disabled=True, key="kyc_cc")
                m1 = c2.text_input("मोबाइल नंबर (पहली बार)*", value=cur_ph, max_chars=10, key="kyc_m1")
                m2 = st.text_input("मोबाइल नंबर दोबारा टाइप करें (100% मिलान)*", value=cur_ph, max_chars=10, key="kyc_m2")
                u1 = st.text_input("UPI ID (पहली बार)*", value=str(rget(user, "upi_id", "")), placeholder="name@ybl", key="kyc_u1")
                u2 = st.text_input("UPI ID दोबारा टाइप करें (100% मिलान)*", value=str(rget(user, "upi_id", "")), placeholder="name@ybl", key="kyc_u2")
                vil = st.text_input("गाँव / मोहल्ला*", value=str(rget(user, "address_village", "")), key="kyc_vil")
                c3, c4 = st.columns(2)
                cty, dist = c3.text_input("शहर / तहसील*", value=str(rget(user, "address_city", "")), key="kyc_cty"), c4.text_input("ज़िला*", value=str(rget(user, "address_district", "")), key="kyc_dist")
                c5, c6 = st.columns(2)
                stt, pin = c5.text_input("राज्य*", value=str(rget(user, "address_state", "")), key="kyc_stt"), c6.text_input("पिन कोड (6 अंक)*", value=str(rget(user, "pincode", "")), max_chars=6, key="kyc_pin")
                cf_cb = st.checkbox("मैं पुष्टि करता हूँ कि मेरा +91 मोबाइल व UPI ID 100% सही है; गलत होने पर उस माह का पेआउट Hold/ज़ब्त होने से मैं सहमत हूँ।", key="kyc_cf_cb")
                if st.button("🔒 सत्यापित करके लॉक (Save & Lock) करें", key="kyc_save_btn", type="primary", use_container_width=True):
                    ok_p, clean_p = validate_indian_phone(m1)
                    cpin = re.sub(r"\D", "", pin)
                    if not cf_cb: st.error("⚠️ कृपया कन्फ़र्मेशन चेकबॉक्स पर टिक करें।")
                    elif not ok_p: st.error(clean_p)
                    elif m1.strip() != m2.strip(): st.error("❌ दोनों मोबाइल नंबर आपस में मेल नहीं खा रहे!")
                    elif "@" not in u1.strip() or u1.strip().lower() != u2.strip().lower(): st.error("❌ दोनों UPI ID सही और एक समान होनी चाहिए!")
                    elif not (fname.strip() and vil.strip() and cty.strip() and dist.strip() and stt.strip() and len(cpin) == 6): st.error("⚠️ कृपया पूरा पता व 6-अंकों का पिन कोड भरें।")
                    else:
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE whatsapp=? AND id!=?", (clean_p, int(user["id"]))).fetchone():
                                st.error("❌ यह मोबाइल नंबर दूसरे खाते में जुड़ा है।")
                            else:
                                c.execute("UPDATE sm_users SET full_name=?,whatsapp=?,upi_id=?,address_village=?,address_city=?,address_district=?,address_state=?,pincode=?,kyc_locked=1,kyc_edit_unlocked=0,wa_verified=0,wa_verify_code='' WHERE id=?",
                                          (fname.strip(), clean_p, u1.strip(), vil.strip(), cty.strip(), dist.strip(), stt.strip(), cpin, int(user["id"])))
                                c.execute("UPDATE scripts SET seller_whatsapp=?, seller_upi=? WHERE seller_id=?", (clean_p, u1.strip(), int(user["id"])))
                        clear_script_caches(); invalidate_user_cache(); st.success("✅ पेआउट जानकारी सेव व लॉक हो गई!"); st.rerun()
            else:
                chg_fee = int(float(get_set("payout_change_fee", "100") or 100))
                st.info(f"🔒 **आपका मोबाइल (+91{user['whatsapp']}) व UPI (`{user['upi_id']}`) लॉक है।** बदलाव के लिए **₹{chg_fee} शुल्क** अनिवार्य है।")
                with db_session() as c:
                    pend_cf = c.execute("SELECT id FROM change_fee_orders WHERE user_id=? AND status='pending' LIMIT 1", (int(user["id"]),)).fetchone()
                if pend_cf:
                    st.warning(f"⏳ आपकी ₹{chg_fee} बदलाव रिक्वेस्ट (#{pend_cf['id']}) पेंडिंग है। एडमिन अप्रूव होते ही एडिट खुल जाएगा।")
                else:
                    ok_g, ss_b64, utr_cf = _manual_pay_gate("cf_pay_gate", ADM_UPI, chg_fee, f"SMFEE_{user['id']}", "cfee")
                    if ok_g and st.button(f"✅ ₹{chg_fee} बदलाव शुल्क सबमिट करें", key="cf_sub_btn", type="primary"):
                        ok_u, res_u = is_valid_utr(utr_cf)
                        if not ok_u: st.error(res_u)
                        else:
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u): st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO change_fee_orders (user_id,amount,payment_method,utr_number,screenshot_b64,status,created_at) VALUES (?,?,'upi',?,?,'pending',?)", (int(user["id"]), chg_fee, res_u, ss_b64, now_str()))
                                    st.session_state["cf_pay_gate"] = False; st.success("✅ ₹100 शुल्क सबमिट! एडमिन वेरिफाई होते ही एडिट खुलेगा।"); st.rerun()

            with db_session() as c: my_wds = c.execute("SELECT * FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
            if my_wds:
                st.markdown("#### 📋 मासिक पेआउट इतिहास")
                for wd in my_wds: st.write(f"• **#{wd['id']} ₹{wd['amount']}** (`{wd['upi_id']}`) — **{wd['status']}** ({wd['created_at']})")

        with wt2:
            with db_session() as c:
                pend_top = c.execute("SELECT id FROM wallet_requests WHERE user_id=? AND req_type='topup' AND status='pending' LIMIT 1", (int(user["id"]),)).fetchone()
            if pend_top:
                st.warning(f"🔒 सिंगल-सबमिट लॉक: आपका Top-up अनुरोध **#{pend_top['id']}** पहले से Pending है।")
            else:
                amt_add = st.number_input("Wallet में ₹ जोड़ें", 10, 50000, 100, 50)
                if has_rzp:
                    if st.button(f"💳 Razorpay से ₹{int(amt_add)} जोड़ें", key="rzp_top_btn", type="primary", use_container_width=True):
                        ph = clean_phone(user["whatsapp"]) or "9999999999"
                        with db_session() as c: wr_id = db_insert(c, "INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,status,created_at) VALUES (?,?,?,'topup',?,?,'pending',?)", (int(user["id"]), user["name"], ph, int(amt_add), f"RZPTOP-{secrets.token_hex(4).upper()}", now_str()))
                        ok, ld = rzp_link(int(amt_add), "Wallet Top-up", user["name"], ph, f"SMTOP_{wr_id}", RZP_ID, RZP_SEC)
                        if ok and ld.get("short_url"): st.session_state["rzp_top_wait"] = (wr_id, ld["id"], ld["short_url"], int(amt_add))
                    if st.session_state.get("rzp_top_wait"):
                        wid_r, pl_r, url_r, amt_r = st.session_state["rzp_top_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", url_r, type="primary")
                        if st.button("🔄 वेरिफाई करें", key="rzp_top_chk"):
                            okc, fd = rzp_check(pl_r, RZP_ID, RZP_SEC)
                            if okc and fd.get("status") == "paid":
                                with db_session() as c:
                                    if c.execute("UPDATE wallet_requests SET status='approved', upi_or_utr=? WHERE id=? AND status='pending'", (str((fd.get("payments") or [{}])[0].get("payment_id") or pl_r), wid_r)).rowcount == 1:
                                        c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(amt_r), int(user["id"])))
                                        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(user["id"]), int(amt_r), f"Razorpay Top-up #{wid_r}", now_str()))
                                invalidate_user_cache(); st.session_state.pop("rzp_top_wait", None); st.rerun()
                else:
                    ok_g, ss_b64, utr_t = _manual_pay_gate("top_pay_gate", ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}", "wtop")
                    if ok_g and st.button("✅ Top-up सबमिट करें", key="top_sub_btn", type="primary"):
                        ok_u, res_u = is_valid_utr(utr_t)
                        if not ok_u: st.error(res_u)
                        else:
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u): st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,screenshot_b64,status,created_at) VALUES (?,?,?,'topup',?,?,?,'pending',?)", (user["id"], user["name"], user["whatsapp"], int(amt_add), res_u, ss_b64, now_str()))
                                    st.session_state["top_pay_gate"] = False; st.success("✅ Top-up अनुरोध (Pending) सबमिट!"); st.rerun()
        with wt3:
            with db_session() as c: ldg = c.execute("SELECT * FROM wallet_ledger WHERE user_id=? ORDER BY id DESC LIMIT 25", (user["id"],)).fetchall()
            for x in ldg: st.write(f"• `{x['tx_type'].upper()}` **₹{x['amount']}** — {x['note']} ({x['created_at']})")

    # 4. CART SYSTEM (REAL-TIME SOLD OUT CHECK + COMBINED CHECKOUT)
    elif cur_pg == "cart":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("ebook", 46)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">🛒 आपका कार्ट (Shopping Cart)</div><div style="font-size:0.8rem;color:#5F6368;">चुनी गई रचनाओं का एक साथ सुरक्षित चेकआउट</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("crt_pg", set_cookie_val); return
        with db_session() as c:
            c_rows = [dict(x) for x in c.execute("SELECT ci.id AS cid, ci.license_type, s.* FROM cart_items ci INNER JOIN scripts s ON ci.script_id=s.id WHERE ci.user_id=? ORDER BY ci.id DESC", (int(user["id"]),)).fetchall()]
        if not c_rows:
            st.info("आपका कार्ट खाली है।"); return
        sel_items, now_ts = [], int(time.time())
        for cr in c_rows:
            is_sold = int(cr.get("is_sold_out") or 0) == 1
            res_busy = (cr["license_type"] == "exclusive" and int(cr.get("exclusive_reserve_until") or 0) > now_ts and int(cr.get("exclusive_reserve_by") or 0) != int(user["id"]))
            item_p = (int(cr["exclusive_price"] or 0) or int(cr["price"]) * 2) if cr["license_type"] == "exclusive" else int(cr["price"])
            c1, c2 = st.columns([3, 1])
            chk = c1.checkbox(f"{'💎 Exclusive' if cr['license_type']=='exclusive' else '📘 Normal'} — {cr['title']} (₹{item_p})", value=(not is_sold and not res_busy), disabled=(is_sold or res_busy), key=f"cart_chk_{cr['cid']}")
            if is_sold: c1.caption("❌ बीच में Sold Out हो चुका है")
            elif res_busy: c1.caption("⏳ किसी अन्य यूज़र द्वारा 10 मिनट के लिए रिज़र्व है")
            if c2.button("🗑️ हटाएं", key=f"cart_rm_{cr['cid']}"):
                with db_session() as c: c.execute("DELETE FROM cart_items WHERE id=?", (int(cr["cid"]),))
                st.rerun()
            if chk and not is_sold and not res_busy:
                cr["_unit_price"] = item_p; sel_items.append(cr)

        if sel_items:
            tot_p = sum(x["_unit_price"] for x in sel_items)
            st.markdown(f"### कुल देय राशि ({len(sel_items)} आइटम): **₹{tot_p}**")
            if int(user["wallet_balance"] or 0) >= tot_p and st.button(f"👛 वॉलेट से ₹{tot_p} एक साथ खरीदें", key="cart_wal_pay", type="primary", use_container_width=True):
                with db_session() as c:
                    # Real-time re-check before debit
                    for it in sel_items:
                        fresh = c.execute("SELECT is_sold_out, exclusive_reserve_until, exclusive_reserve_by FROM scripts WHERE id=?", (int(it["id"]),)).fetchone()
                        if not fresh or int(fresh["is_sold_out"] or 0) == 1 or (it["license_type"] == "exclusive" and int(fresh["exclusive_reserve_until"] or 0) > int(time.time()) and int(fresh["exclusive_reserve_by"] or 0) != int(user["id"])):
                            st.error(f"❌ '{it['title']}' अभी Sold Out/Reserve हो गई है!"); st.stop()
                    if c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (tot_p, int(user["id"]), tot_p)).rowcount == 1:
                        c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(user["id"]), -tot_p, f"Cart Purchase ({len(sel_items)} items)", now_str()))
                        for it in sel_items:
                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'wallet',?,?,20,0,0,?,'pending',?)",
                                            (int(it["id"]), it["title"], it["item_type"], it["license_type"], int(it["seller_id"]), it["author"], it["seller_whatsapp"], it["seller_upi"], int(user["id"]), user["name"], user["whatsapp"], f"WALCART-{secrets.token_hex(4).upper()}", it["_unit_price"], it["_unit_price"], it["_unit_price"], now_str()))
                            approve_order_db(oid)
                        c.execute("DELETE FROM cart_items WHERE user_id=?", (int(user["id"]),))
                invalidate_user_cache(); st.success("🎉 कार्ट के सभी आइटम अनलॉक हो गए!"); st.rerun()

            if not has_rzp:
                ok_g, ss_b64, utr_c = _manual_pay_gate("cart_pay_gate", ADM_UPI, tot_p, f"SMCART_{user['id']}", "cartp")
                if ok_g and st.button(f"✅ ₹{tot_p} कार्ट पेमेंट सबमिट करें", key="cart_upi_sub", type="primary"):
                    ok_u, res_u = is_valid_utr(utr_c)
                    if not ok_u: st.error(res_u)
                    else:
                        with db_session() as c:
                            if is_utr_used_anywhere(c, res_u): st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                            else:
                                for idx, it in enumerate(sel_items):
                                    u_val = res_u if idx == 0 else f"{res_u}-{idx}"
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,20,0,0,?,'pending',?,?)",
                                                    (int(it["id"]), it["title"], it["item_type"], it["license_type"], int(it["seller_id"]), it["author"], it["seller_whatsapp"], it["seller_upi"], int(user["id"]), user["name"], user["whatsapp"], u_val, it["_unit_price"], it["_unit_price"], it["_unit_price"], ss_b64, now_str()))
                                    save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="Cart UPI submitted")
                                c.execute("DELETE FROM cart_items WHERE user_id=?", (int(user["id"]),))
                                st.session_state["cart_pay_gate"] = False; st.success("✅ कार्ट ऑर्डर Pending में सबमिट!"); st.rerun()

    # 5. PUBLIC COPYRIGHT CLAIM & POLICY PORTAL (NO LOGIN REQUIRED)
    elif cur_pg == "copyright_portal":
        st.markdown("## ⚖️ Copyright Claim & Policy Portal")
        st.info("यदि Script Mandi पर आपकी कोई मूल रचना बिना अनुमति अपलोड हुई है, तो आप 50% रॉयल्टी स्प्लिट या Takedown का दावा कर सकते हैं।")
        with st.form("cpy_claim_f", clear_on_submit=True):
            csid = st.number_input("जिस रचना पर क्लेम करना है उसकी Script ID*", min_value=1, step=1)
            cn, ce, cp = st.text_input("आपका पूरा नाम*"), st.text_input("ईमेल ID*"), st.text_input("मोबाइल नंबर (+91)*")
            ctype = st.radio("क्लेम प्रकार*", ["Royalty Split (50% हिस्सा)", "Permanent Takedown (हटाएं)"], horizontal=True)
            cev = st.text_area("सबूत व विवरण लिखें (मूल लिंक/तारीख आदि)*", height=100)
            cimg = st.file_uploader("सबूत स्क्रीनशॉट (वैकल्पिक ≤60 KB)", type=["png", "jpg", "jpeg", "webp"])
            c_agree = st.checkbox("मैं Script Mandi की Copyright & IT Act नीति स्वीकार करता हूँ व मेरा दावा 100% सत्य है।")
            if st.form_submit_button("⚖️ क्लेम सबमिट करें", type="primary"):
                if not c_agree: st.error("⚠️ कृपया नीति सहमति चेकबॉक्स पर टिक करें।")
                elif not (cn.strip() and "@" in ce and len(cev.strip()) >= 15): st.error("⚠️ सही नाम, ईमेल और सबूत लिखें।")
                else:
                    eb64 = compress_image_b64(cimg.getvalue(), MAX_EVIDENCE_BYTES) if (cimg is not None and HAS_PIL) else ""
                    with db_session() as c:
                        c.execute("INSERT INTO copyright_claims (script_id,claimant_name,claimant_email,claimant_phone,claimant_user_id,claim_type,evidence_text,evidence_b64,status,created_at) VALUES (?,?,?,?,?,?,?,?,'pending',?)",
                                  (int(csid), cn.strip(), ce.strip(), cp.strip(), int(user["id"]) if user else None, ctype, cev.strip(), eb64, now_str()))
                    st.success("✅ आपका कॉपीराइट क्लेम दर्ज हो गया है! एडमिन जांच के बाद निर्णय लेंगे।")

    # 6. HELP DESK
    elif cur_pg == "help_desk":
        st.markdown("## 🎧 Help Desk (सहायता टिकट)")
        with st.form("help_tk_f", clear_on_submit=True):
            hn = st.text_input("नाम*", value=(user["name"] if user else ""))
            he = st.text_input("ईमेल*", value=(user["email"] if user else ""))
            hs = st.text_input("समस्या का विषय*")
            hm = st.text_area("पूरी समस्या लिखें*", height=90)
            if st.form_submit_button("📩 सहायता टिकट भेजें", type="primary"):
                if hn.strip() and "@" in he and hs.strip() and hm.strip():
                    with db_session() as c:
                        tid = db_insert(c, "INSERT INTO help_tickets (user_id,user_name,user_email,subject,message,status,created_at) VALUES (?,?,?,?,?,'open',?)", (int(user["id"]) if user else None, hn.strip(), he.strip(), hs.strip(), hm.strip(), now_str()))
                    st.success(f"✅ टिकट #{tid} दर्ज हो गया! जवाब आपको नोटिफ़िकेशन में मिलेगा।")
                else: st.error("⚠️ सभी फ़ील्ड सही भरें।")
        if user:
            with db_session() as c: my_t = c.execute("SELECT * FROM help_tickets WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
            for tk in my_t:
                with st.container(border=True):
                    st.write(f"**Ticket #{tk['id']} — {tk['subject']}** (`{tk['status']}`)")
                    if tk["admin_reply"]: st.success(f"💬 एडमिन जवाब: {tk['admin_reply']}")

    elif cur_pg == "refer":
        rs = get_ref_settings()
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("refer", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">🎁 Refer & Earn</div><div style="font-size:0.8rem;color:#5F6368;">शुरुआती {rs["max_deals"]} डील्स पर {rs["discount_pct"]}% छूट • {rs["comm_pct"]}% एजेंट बोनस</div></div></div>', unsafe_allow_html=True)
        if not rs["enabled"]: st.warning("रेफ़रल प्रोग्राम अभी बंद है।")
        elif not user: render_login_with_consent("ref", set_cookie_val)
        else:
            my_code = str(rget(user, "referral_code", "") or "")
            st.code(f"?ref={my_code}", language=None)
            if not rget(user, "referred_by", None):
                with st.form("apply_ref_f"):
                    in_rc = st.text_input("दोस्त का रेफ़रल कोड:")
                    if st.form_submit_button("✅ लागू करें", type="primary"):
                        ok_a, msg_a = apply_referral_code_to_user(int(user["id"]), in_rc)
                        st.success(msg_a) if ok_a else st.error(msg_a)
                        if ok_a: st.rerun()
            else: st.success(f"✅ रेफ़रल सक्रिय! उपयोग डील्स: {int(rget(user,'referral_deals_used',0) or 0)}/{rs['max_deals']}")

    elif cur_pg == "follow":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("follow", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">📣 Follow Us</div></div></div>', unsafe_allow_html=True)
        st.markdown(render_glossy_social_html(get_set("social_telegram", ""), get_set("social_instagram", ""), get_set("social_facebook", "")), unsafe_allow_html=True)

    elif cur_pg == "admin" and show_admin_tab:
        render_admin_panel(ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, SUB_PRICE, PER_PAGE_RATE, render_live_edit_form, set_cookie_val, remove_cookie_val)