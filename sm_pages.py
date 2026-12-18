import base64, csv, html, io, re, secrets, urllib.parse
from datetime import datetime
import streamlit as st

from sm_backend import (
    HAS_PIL, MAX_DP_BYTES, MAX_SCREENSHOT_BYTES, MIN_WITHDRAW_AMT, REJECT_REASONS,
    activate_user_subscription, apply_referral_code_to_user, approve_order_db,
    check_copyright_and_quality, clean_phone, clear_script_caches, compress_dp_1_to_3kb,
    compress_screenshot_b64, db_insert, db_session, delete_user_script, fmt_wallet,
    generate_monthly_payouts, get_monthly_payout_preview, get_ref_settings, get_set,
    get_user_notifications, hash_pwd, invalidate_user_cache, is_profile_complete_for_payout,
    is_utr_used_anywhere, is_valid_utr, make_auth_token, make_qr_cached, now_str,
    render_cover, render_direct_upi_button, render_glossy_social_html,
    render_login_with_consent, rget, rzp_check, rzp_link, save_order_proof_row, set_set,
    svg_img_tag, sync_orders_to_proof_archive, trigger_google_login, verify_pwd,
)

def render_extra_pages(
    cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC,
    SUB_PRICE, PER_PAGE_RATE, APP_IST_TZ, go_page_cb, render_live_edit_form,
    set_cookie_val, remove_cookie_val,
):
    has_rzp = bool(RZP_ID and RZP_SEC)

    if cur_pg == "notifications":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("bell", 44)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">🔔 नोटिफ़िकेशन व ताज़ा अपडेट</div><div style="font-size:0.8rem;color:#5F6368;">आपके ऑर्डर, पोस्ट अप्रूवल, रिफंड और 1 तारीख पेआउट की जानकारी</div></div></div>', unsafe_allow_html=True)
        if not user:
            st.info("अपने निजी नोटिफ़िकेशन देखने के लिए लॉगिन करें।")
            render_login_with_consent("notif")
            return
        alerts, _ = get_user_notifications(user)
        if not alerts:
            st.info("अभी कोई नया नोटिफ़िकेशन नहीं है।")
        for al in alerts:
            with st.container(border=True):
                st.markdown(f"**{al['icon']} {html.escape(str(al['title']))}**")
                st.caption(f"{al['msg']} • {al['time']}")

    elif cur_pg == "profile":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("profile", 46)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">👤 संपूर्ण प्रोफ़ाइल व लेखक परिचय</div><div style="font-size:0.8rem;color:#5F6368;">Auto 1–3 KB DP • पब्लिक बायो • मासिक पेआउट हेतु प्राइवेट KYC</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("prof")
            return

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
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET dp_b64=? WHERE id=?", (dp_b64, int(user["id"])))
                    clear_script_caches()
                    invalidate_user_cache()
                    st.rerun()

        prof_ok, missing_flds = is_profile_complete_for_payout(user)
        if prof_ok:
            st.success("✅ प्रोफ़ाइल पूर्ण है — हर महीने की 1 तारीख को आपका ऑटो-पेआउट सीधे UPI पर भेजा जाएगा।")
        else:
            st.warning(f"⚠️ 1 तारीख ऑटो-पेआउट के लिए ये विवरण बाकी हैं: **{', '.join(missing_flds)}**")

        pt_pub, pt_priv = st.tabs(["✍️ पब्लिक लेखक परिचय", "🔒 प्राइवेट पता व KYC (केवल आप और एडमिन)"])
        with pt_pub:
            with st.form("pub_prof_f"):
                pen_name = st.text_input("पेन नेम / उपनाम*", value=str(rget(user, "pen_name", "") or user["name"]))
                bio = st.text_area("शॉर्ट बायो*", value=str(rget(user, "bio", "")), height=80)
                genres, langs = st.text_input("विशेषज्ञता (Genre)", value=str(rget(user, "genres", ""))), st.text_input("मुख्य भाषाएँ", value=str(rget(user, "languages", "")))
                exp, slinks = st.text_input("लिखने का अनुभव", value=str(rget(user, "experience", ""))), st.text_input("सोशल मीडिया लिंक", value=str(rget(user, "social_links", "")))
                if st.form_submit_button("💾 पब्लिक प्रोफ़ाइल सेव करें", type="primary", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET pen_name=?,bio=?,genres=?,languages=?,experience=?,social_links=? WHERE id=?", (pen_name.strip(), bio.strip(), genres.strip(), langs.strip(), exp.strip(), slinks.strip(), int(user["id"])))
                    clear_script_caches()
                    invalidate_user_cache()
                    st.success("✅ पब्लिक प्रोफ़ाइल सेव!")
                    st.rerun()
        with pt_priv:
            cur_ph = clean_phone(rget(user, "whatsapp", ""))
            with st.form("priv_kyc_f"):
                fname = st.text_input("असली पूरा नाम*", value=str(rget(user, "full_name", "") or user["name"]))
                c1, c2 = st.columns(2)
                mob, dob = c1.text_input("10-अंकों का मोबाइल*", value=cur_ph), c2.text_input("जन्म तिथि / आयु*", value=str(rget(user, "dob_age", "")))
                vil = st.text_input("गाँव / मोहल्ला*", value=str(rget(user, "address_village", "")))
                c3, c4 = st.columns(2)
                cty, dist = c3.text_input("शहर / तहसील*", value=str(rget(user, "address_city", ""))), c4.text_input("ज़िला*", value=str(rget(user, "address_district", "")))
                c5, c6 = st.columns(2)
                stt, pin = c5.text_input("राज्य*", value=str(rget(user, "address_state", ""))), c6.text_input("पिन कोड (6 अंक)*", value=str(rget(user, "pincode", "")))
                upi_k = st.text_input("UPI ID (1 तारीख पेआउट हेतु)*", value=str(rget(user, "upi_id", "")))
                if st.form_submit_button("💾 प्राइवेट KYC सेव करें", type="primary", use_container_width=True):
                    cmob, cpin = clean_phone(mob), re.sub(r"\D", "", pin)
                    if not (fname.strip() and len(cmob) == 10 and vil.strip() and cty.strip() and dist.strip() and stt.strip() and len(cpin) == 6 and "@" in upi_k):
                        st.error("⚠️ कृपया पूरा नाम, 10-अंकों का मोबाइल, पूरा पता, 6-अंकों का पिन कोड और सही UPI ID भरें।")
                    else:
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE whatsapp=? AND id!=?", (cmob, int(user["id"]))).fetchone():
                                st.error("❌ यह मोबाइल नंबर पहले से किसी दूसरे खाते में है।")
                            else:
                                c.execute("UPDATE sm_users SET full_name=?,whatsapp=?,dob_age=?,address_village=?,address_city=?,address_district=?,address_state=?,pincode=?,upi_id=? WHERE id=?", (fname.strip(), cmob, dob.strip(), vil.strip(), cty.strip(), dist.strip(), stt.strip(), cpin, upi_k.strip(), int(user["id"])))
                                c.execute("UPDATE scripts SET seller_whatsapp=? WHERE seller_id=?", (cmob, int(user["id"])))
                                clear_script_caches()
                                invalidate_user_cache()
                                st.success("✅ प्राइवेट KYC सेव!")
                                st.rerun()

    elif cur_pg == "wallet":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("wallet", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">👛 वॉलेट, लॉगिन व मासिक ऑटो-पेआउट</div><div style="font-size:0.8rem;color:#5F6368;">हर महीने की 1 तारीख को बिना किसी रिक्वेस्ट के सीधा पेआउट</div></div></div>', unsafe_allow_html=True)
        if not user:
            st.markdown("#### 🔐 लॉगिन या नया अकाउंट शुरू करें")
            render_login_with_consent("wal")
            return
        with db_session() as c:
            pend_row = c.execute("SELECT COALESCE(SUM(amount), 0) AS pamt FROM sm_withdrawals WHERE user_id=? AND status LIKE 'Pending%'", (int(user["id"]),)).fetchone()
            pend_wd_amt = int(pend_row["pamt"] or 0) if pend_row else 0
        st.markdown(f'<div class="sm-wallet-box"><div style="font-size:0.85rem;color:#B45309;font-weight:700;">नमस्ते, {html.escape(user["name"])}</div><div style="font-size:2rem;font-weight:800;color:#1F1F1F;">{fmt_wallet(user)}</div><div style="font-size:0.82rem;color:#5F6368;">प्रोसेसिंग पेआउट: ₹{pend_wd_amt} • अगली पेआउट तारीख: <b>हर महीने की 1 तारीख</b></div></div>', unsafe_allow_html=True)

        wt1, wt2, wt3, wt4 = st.tabs(["📅 ऑटो मासिक पेआउट", "➕ Add Money", "📜 Passbook", "🔗 Link Account"])
        with wt1:
            prof_ok, missing_flds = is_profile_complete_for_payout(user)
            bal_now = int(user["wallet_balance"] or 0)
            st.info(f"📅 **ऑटोमैटिक मासिक पेआउट नियम:** महीने के अंत में हिसाब क्लोज़ होकर **हर महीने की 1 तारीख** को आपका बैलेंस (न्यूनतम **₹{MIN_WITHDRAW_AMT}**) सीधे आपकी UPI ID पर भेजा जाएगा।")
            if not prof_ok:
                st.warning(f"⚠️ 1 तारीख को पेआउट पाने के लिए कृपया प्रोफ़ाइल पूरी करें: **{', '.join(missing_flds)}**")
                if st.button("👤 प्रोफ़ाइल व KYC पूरी करें ➡️", key="wal_go_prof", type="primary", use_container_width=True):
                    go_page_cb("profile")
                    st.rerun()
            elif bal_now >= MIN_WITHDRAW_AMT:
                st.success(f"✅ आप आगामी 1 तारीख के ऑटो-पेआउट के लिए तैयार हैं! (UPI: `{user['upi_id']}` | ₹{bal_now})")
            else:
                st.info(f"ℹ️ ऑटो-पेआउट के लिए न्यूनतम **₹{MIN_WITHDRAW_AMT}** बैलेंस आवश्यक है (अभी: ₹{bal_now})।")
            with db_session() as c:
                my_wds = c.execute("SELECT * FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 12", (int(user["id"]),)).fetchall()
            for wd in my_wds:
                st.write(f"• **#{wd['id']} ₹{wd['amount']}** (`{wd['upi_id']}`) — **{wd['status']}** ({wd['created_at']})")
        with wt2:
            amt_add = st.number_input("Wallet में ₹ जोड़ें", 10, 50000, 100, 50)
            if has_rzp:
                def_ph = clean_phone(user["whatsapp"])
                with st.form("rzp_top_f"):
                    t_ph = st.text_input("10-अंकों का मोबाइल नंबर*", value=def_ph)
                    if st.form_submit_button(f"💳 Razorpay से ₹{int(amt_add)} जोड़ें", type="primary", use_container_width=True):
                        cw = clean_phone(t_ph)
                        if len(cw) != 10:
                            st.error("⚠️ सही 10 अंकों का मोबाइल नंबर डालें।")
                        else:
                            with db_session() as c:
                                wr_id = db_insert(c, "INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,status,created_at) VALUES (?,?,?,'topup',?,?,'pending',?)", (int(user["id"]), user["name"], cw, int(amt_add), f"RZPTOP-{secrets.token_hex(4).upper()}", now_str()))
                            ok, ld = rzp_link(int(amt_add), "Wallet Top-up", user["name"], cw, f"SMTOP_{wr_id}", RZP_ID, RZP_SEC)
                            if ok and ld.get("short_url"):
                                st.session_state["rzp_top_wait"] = (wr_id, ld["id"], ld["short_url"], int(amt_add))
                            else:
                                st.error(f"Razorpay त्रुटि: {ld}")
                if st.session_state.get("rzp_top_wait"):
                    wid_r, pl_r, url_r, amt_r = st.session_state["rzp_top_wait"]
                    st.link_button("🔗 Pay Now on Razorpay", url_r, type="primary", use_container_width=True)
                    if st.button("🔄 पेमेंट वेरिफाई करें", key="rzp_top_chk"):
                        okc, fd = rzp_check(pl_r, RZP_ID, RZP_SEC)
                        if okc and fd.get("status") == "paid":
                            with db_session() as c:
                                if c.execute("UPDATE wallet_requests SET status='approved', upi_or_utr=? WHERE id=? AND status='pending'", (str((fd.get("payments") or [{}])[0].get("payment_id") or pl_r), wid_r)).rowcount == 1:
                                    c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(amt_r), int(user["id"])))
                                    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(user["id"]), int(amt_r), f"Razorpay Top-up #{wid_r}", now_str()))
                            invalidate_user_cache()
                            st.session_state.pop("rzp_top_wait", None)
                            st.success(f"✅ ₹{amt_r} वॉलेट में जुड़ गए!")
                            st.rerun()
                        else:
                            st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
            else:
                qrb, _ = make_qr_cached(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}")
                if qrb:
                    st.image(qrb, width=160)
                render_direct_upi_button(ADM_UPI, int(amt_add), f"SM_TOPUP_{user['id']}", f"topup_{user['id']}")
                with st.form("add_m_f", clear_on_submit=True):
                    utr_t = st.text_input("12-अंकों का UTR*")
                    ss_top = st.file_uploader("पेमेंट स्क्रीनशॉट (Auto ≤80 KB)", type=["png", "jpg", "jpeg", "webp"], key="top_ss_up")
                    if st.form_submit_button("✅ Top-up सबमिट करें", type="primary"):
                        ok_u, res_u = is_valid_utr(utr_t)
                        if not ok_u:
                            st.error(res_u)
                        else:
                            ss_b64 = compress_screenshot_b64(ss_top.getvalue(), MAX_SCREENSHOT_BYTES) if (ss_top is not None and HAS_PIL) else ""
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u):
                                    st.error("❌ यह UTR नंबर पूरे सिस्टम में पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO wallet_requests (user_id,user_name,user_whatsapp,req_type,amount,upi_or_utr,screenshot_b64,status,created_at) VALUES (?,?,?,'topup',?,?,?,'pending',?)", (user["id"], user["name"], user["whatsapp"], int(amt_add), res_u, ss_b64, now_str()))
                                    st.success("✅ Top-up अनुरोध (Pending) सबमिट हो गया!")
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
                            invalidate_user_cache()
                            st.success(f"✅ मर्ज सफल! ₹{old_bal} जुड़े।")
                            st.rerun()

    elif cur_pg == "refer":
        rs = get_ref_settings()
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("refer", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">🎁 Refer & Earn (एजेंट प्रोग्राम)</div><div style="font-size:0.8rem;color:#5F6368;">दोस्त को शुरुआती {rs["max_deals"]} डील्स पर {rs["discount_pct"]}% छूट • आपको {rs["comm_pct"]}% बोनस</div></div></div>', unsafe_allow_html=True)
        if not rs["enabled"]:
            st.warning("रेफ़रल प्रोग्राम अभी एडमिन द्वारा बंद है।")
        elif not user:
            render_login_with_consent("ref")
        else:
            my_code = str(rget(user, "referral_code", "") or "")
            with db_session() as c:
                tot_refs = int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users WHERE referred_by=?", (int(user["id"]),)).fetchone()["cnt"])
                tot_comm = int(c.execute("SELECT COALESCE(SUM(referral_commission),0) AS s FROM orders WHERE referrer_id=? AND referral_rewarded=1", (int(user["id"]),)).fetchone()["s"])
            st.markdown(f'<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">🎟️ आपका कोड</div><div class="sm-kpi-val" style="color:#B45309;">{html.escape(my_code)}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">👥 जुड़े दोस्त</div><div class="sm-kpi-val">{tot_refs}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">💰 एजेंट कमाई</div><div class="sm-kpi-val" style="color:#047857;">₹{tot_comm}</div></div></div>', unsafe_allow_html=True)
            st.code(f"?ref={my_code}", language=None)
            st.info(f"**एंटी-फ़्रॉड नियम:** शुरुआती {rs['max_deals']} डील्स पर {rs['discount_pct']}% छूट (न्यूनतम ₹{rs['min_order']}, कोई दूसरा प्रोमो कोड नहीं)। ऑर्डर Approve होने पर {rs['comm_pct']}% कमीशन। समान मोबाइल/ईमेल/UPI से सेल्फ़-रेफ़रल वर्जित।")
            if not rget(user, "referred_by", None):
                with st.form("apply_ref_f"):
                    in_rc = st.text_input("दोस्त का रेफ़रल कोड डालें (पहली डील से पहले):", placeholder="SM12A3B")
                    if st.form_submit_button("✅ रेफ़रल कोड लागू करें", type="primary"):
                        ok_a, msg_a = apply_referral_code_to_user(int(user["id"]), in_rc)
                        st.success(msg_a) if ok_a else st.error(msg_a)
                        if ok_a:
                            st.rerun()
            else:
                st.success(f"✅ आप रेफ़रल से जुड़े हैं! उपयोग की गई डील्स: **{int(rget(user, 'referral_deals_used', 0) or 0)} / {rs['max_deals']}**")

    elif cur_pg == "follow":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("follow", 48)}<div><div style="font-size:1.2rem;font-weight:800;color:#1F1F1F;">📣 Follow Us / हमसे जुड़ें</div><div style="font-size:0.8rem;color:#5F6368;">Telegram, Instagram और Facebook से जुड़ें</div></div></div>', unsafe_allow_html=True)
        tg_u, ig_u, fb_u = get_set("social_telegram", ""), get_set("social_instagram", ""), get_set("social_facebook", "")
        st.markdown(render_glossy_social_html(tg_u, ig_u, fb_u), unsafe_allow_html=True)

    elif cur_pg == "admin" and show_admin_tab:
        st.markdown("## 🛡️ Admin Control Panel")
        if not st.session_state.is_admin:
            sh = get_set("admin_pass_hash", "")
            with st.form("adm_l"):
                ap = st.text_input("Admin Password" + (" (पहली बार नया सेट करें)" if not sh else ""), type="password")
                if st.form_submit_button("🔐 Admin Login", type="primary"):
                    if (not sh and len(ap.strip()) >= 6) or (sh and verify_pwd(ap, sh)):
                        if not sh:
                            set_set("admin_pass_hash", hash_pwd(ap))
                        st.session_state.is_admin = True
                        st.session_state._adm_logged_out = False
                        set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7)
                        st.rerun()
                    else:
                        st.error("❌ गलत पासवर्ड (≥6 अक्षर)।")
            return

        if st.button("🚪 Admin Logout", key="adm_logout_btn"):
            st.session_state.is_admin = False
            st.session_state._adm_logged_out = True
            remove_cookie_val("sm_adm")
            st.rerun()
        sync_orders_to_proof_archive()
        at1, at2, at3, at4, at5, at6, at7 = st.tabs(["🔔 Orders & Sub", "📝 Pending", "📚 Live Books", "📅 Monthly Payouts", "📊 कमीशन", "🗂️ सबूत", "⚙️ Settings"])
        with db_session() as c:
            po = c.execute("SELECT * FROM orders WHERE payment_status='pending' ORDER BY id DESC").fetchall()
            rej_orders = c.execute("SELECT * FROM orders WHERE payment_status='rejected' ORDER BY id DESC").fetchall()
            psub = c.execute("SELECT * FROM subscription_orders WHERE status='pending' ORDER BY id DESC").fetchall()
            ps = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='pending' ORDER BY id DESC").fetchall()]
            live_s = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='approved' ORDER BY id DESC").fetchall()]
            other_live = c.execute("SELECT id, full_content FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 120").fetchall()
            pwd_reqs = c.execute("SELECT w.*, u.full_name, u.address_village, u.address_city, u.address_district, u.address_state, u.pincode FROM sm_withdrawals w LEFT JOIN sm_users u ON w.user_id=u.id WHERE w.status LIKE 'Pending%' ORDER BY w.id DESC").fetchall()
            ptop = c.execute("SELECT * FROM wallet_requests WHERE status='pending' AND req_type='topup' ORDER BY id DESC").fetchall()
            ao_all = c.execute("SELECT * FROM orders WHERE payment_status='approved' ORDER BY id DESC").fetchall()
            proof_rows = [dict(x) for x in c.execute("SELECT * FROM order_proof_archive ORDER BY orig_order_id DESC").fetchall()]

        with at1:
            st.markdown("### 👑 Pending Subscriptions")
            if not psub:
                st.info("कोई पेंडिंग सब्सक्रिप्शन नहीं।")
            for so in psub:
                with st.container(border=True):
                    st.write(f"**Sub #{so['id']}** (₹{so['amount']}) | {so['user_name']} (`{so['user_whatsapp']}`) | UTR: `{so['utr_number']}`")
                    if str(rget(so, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ स्क्रीनशॉट"):
                            st.image(so["screenshot_b64"], width=220)
                    sc1, sc2, sc3 = st.columns(3)
                    if sc1.button("✅ Activate", key=f"asub_{so['id']}", type="primary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE subscription_orders SET status='approved', approved_at=? WHERE id=? AND status='pending'", (now_str(), int(so["id"]))).rowcount == 1:
                                activate_user_subscription(c, int(so["user_id"]), int(so["days"] or 30))
                        st.rerun()
                    if sc2.button("❌ Reject", key=f"rsub_{so['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE subscription_orders SET status='rejected' WHERE id=?", (int(so["id"]),))
                        st.rerun()
                    if sc3.button("🗑️ Delete", key=f"dsub_{so['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("DELETE FROM subscription_orders WHERE id=?", (int(so["id"]),))
                        st.rerun()

            st.write("---")
            st.markdown("### 🛒 Pending Orders")
            if not po:
                st.info("कोई पेंडिंग ऑर्डर नहीं।")
            for o in po:
                with st.container(border=True):
                    st.write(f"**#{o['id']} {o['script_title']}** (₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | UTR: `{o['utr_number']}`")
                    if str(rget(o, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ पेमेंट स्क्रीनशॉट"):
                            st.image(o["screenshot_b64"], width=240)
                    oc1, oc2, oc3 = st.columns(3)
                    if oc1.button("✅ Approve", key=f"ao_{o['id']}", type="primary", use_container_width=True):
                        approve_order_db(int(o["id"]))
                        st.rerun()
                    if oc2.button("❌ Reject", key=f"ro_{o['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=?", (int(o["id"]),))
                            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(o["id"]),)).fetchone(), note="Rejected")
                        st.rerun()
                    if oc3.button("🗑️ Delete", key=f"do_{o['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("DELETE FROM orders WHERE id=?", (int(o["id"]),))
                            c.execute("DELETE FROM order_proof_archive WHERE orig_order_id=?", (int(o["id"]),))
                        st.rerun()

            for ro in rej_orders:
                roid, amt_r = int(ro["id"]), int(rget(ro, "amount", 0) or 0)
                ref_raw = str(rget(ro, "refund_phone", "") or rget(ro, "buyer_whatsapp", "") or "").strip()
                rst = str(rget(ro, "refund_status", "pending_refund") or "pending_refund").lower()
                pa_val = ref_raw if "@" in ref_raw else f"{clean_phone(ref_raw) or ref_raw}@ybl"
                upi_refund_url = f"upi://pay?pa={urllib.parse.quote(pa_val)}&pn={urllib.parse.quote(str(ro['buyer_name']))}&am={amt_r}&cu=INR"
                with st.container(border=True):
                    st.write(f"**#{roid} — {ro['script_title']}** | ₹{amt_r} | Ref: `{ref_raw}`")
                    rc1, rc2, rc3 = st.columns(3)
                    rc1.markdown(f'<a href="{html.escape(upi_refund_url, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.82rem;padding:0.46rem;border-radius:16px;text-decoration:none;">📲 ₹{amt_r} रिफंड भेजें</a>', unsafe_allow_html=True)
                    if rst == "refunded":
                        rc2.success("✅ Refunded")
                    elif rc2.button("✅ Mark Refunded", key=f"mark_ref_{roid}", type="primary", use_container_width=True):
                        ref_ts = datetime.now(APP_IST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                        with db_session() as c:
                            c.execute("UPDATE orders SET refund_status='refunded', refunded_at=? WHERE id=?", (ref_ts, roid))
                            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (roid,)).fetchone(), note=f"Refunded to {ref_raw}")
                        st.rerun()
                    if rc3.button("🗑️ Delete", key=f"dro_{roid}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("DELETE FROM orders WHERE id=?", (roid,))
                        st.rerun()

        with at2:
            for s in ps:
                sid_p = int(s["id"])
                with st.container(border=True):
                    st.write(f"**#{sid_p} {s['title']}** (`{s['item_type']}` | ₹{s['price']}) — {s['author']}")
                    _, det_warns, det_badge = check_copyright_and_quality(s["title"], s["preview"], s["full_content"], [r for r in other_live if int(r["id"]) != sid_p])
                    st.warning(f"🔍 {det_badge}") if det_warns else st.success(f"🔍 {det_badge}")
                    render_cover(s)
                    st.text_area("कंटेंट:", s["full_content"][:600], height=90, key=f"apv_{sid_p}")
                    b1, b2 = st.columns(2)
                    if b1.button("✅ Live करें", key=f"as_{sid_p}", type="primary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid_p,))
                        clear_script_caches()
                        st.rerun()
                    if b2.button("❌ Reject", key=f"rs_{sid_p}", use_container_width=True):
                        st.session_state.rejecting_sid = sid_p
                        st.rerun()
                    if st.session_state.rejecting_sid == sid_p:
                        with st.form(f"rej_form_{sid_p}"):
                            r_drop, r_msg = st.selectbox("कारण*", REJECT_REASONS, key=f"rdrop_{sid_p}"), st.text_input("मैसेज", key=f"rmsg_{sid_p}")
                            if st.form_submit_button("🚫 रिजेक्ट कन्फर्म करें", type="primary"):
                                with db_session() as c:
                                    c.execute("UPDATE scripts SET status='rejected', reject_reason=? WHERE id=?", (r_drop + (f" — {r_msg.strip()}" if r_msg.strip() else ""), sid_p))
                                clear_script_caches()
                                st.session_state.rejecting_sid = None
                                st.rerun()

        with at3:
            for ls in live_s:
                lsid = int(ls["id"])
                with st.container(border=True):
                    lc1, lc2, lc3 = st.columns([2.6, 0.7, 0.7])
                    lc1.write(f"**#{lsid} {ls['title']}** (`{ls['item_type']}` | ₹{ls['price']}) — {ls['author']}")
                    if lc2.button("✏️ Edit", key=f"adm_led_{lsid}", type="secondary", use_container_width=True):
                        st.session_state.adm_edit_sid = None if st.session_state.adm_edit_sid == lsid else lsid
                        st.rerun()
                    if lc3.button("🗑️ Del", key=f"adm_ldel_{lsid}", type="secondary", use_container_width=True):
                        delete_user_script(lsid, 0, "", str(ls.get("cover_path") or ""), is_admin_override=True)
                        st.rerun()
                    if st.session_state.adm_edit_sid == lsid:
                        render_live_edit_form(ls, "aed", "adm_edit_sid", is_admin_mode=True)

        with at4:
            ready_u, inc_u = get_monthly_payout_preview()
            tot_pend_rs = sum(int(w["amount"] or 0) for w in pwd_reqs)
            if pwd_reqs:
                st.warning(f"🔔 **मासिक ऑटो-पेआउट मैसेज:** **{len(pwd_reqs)} यूज़र्स** का कुल **₹{tot_pend_rs}** पेआउट भेजने के लिए तैयार है!")
            if ready_u:
                st.info(f"📅 **आगामी 1 तारीख पेआउट कतार:** {len(ready_u)} पूर्ण KYC वाले यूज़र्स (₹{sum(int(u['wallet_balance'] or 0) for u in ready_u)}) तैयार हैं।")
            mc1, mc2 = st.columns(2)
            if mc1.button("📅 1 तारीख पेआउट लिस्ट तैयार करें", key="adm_gen_mpay", type="primary", use_container_width=True):
                cnt_g, amt_g = generate_monthly_payouts(force_run=True)
                st.toast(f"✅ {cnt_g} पेआउट (₹{amt_g}) कतार में जोड़े गए!" if cnt_g else "ℹ️ कोई नया योग्य यूज़र नहीं।")
                st.rerun()
            if pwd_reqs and mc2.button(f"✅ सभी {len(pwd_reqs)} पेआउट Approve करें", key="adm_app_all_mpay", type="secondary", use_container_width=True):
                with db_session() as c:
                    c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE status LIKE 'Pending%'", (now_str(),))
                st.success("✅ सभी मासिक पेआउट Paid मार्क हो गए!")
                st.rerun()

            for w in pwd_reqs:
                wid, amt_w = int(w["id"]), int(w["amount"] or 0)
                pay_uri = f"upi://pay?pa={urllib.parse.quote(str(w['upi_id']))}&pn={urllib.parse.quote(str(rget(w, 'full_name', '') or w['user_name']))}&am={amt_w}&cu=INR"
                with st.container(border=True):
                    st.write(f"**#{wid} ₹{amt_w}** — **{rget(w, 'full_name', '') or w['user_name']}** (`{w['user_whatsapp']}`) | UPI: `{w['upi_id']}`")
                    st.caption(f"📍 पता: {rget(w, 'address_village', '-')}, {rget(w, 'address_city', '-')}, {rget(w, 'address_district', '-')}, {rget(w, 'address_state', '-')} - {rget(w, 'pincode', '-')}")
                    wb1, wb2, wb3 = st.columns(3)
                    wb1.markdown(f'<a href="{html.escape(pay_uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;font-weight:700;font-size:0.8rem;padding:0.42rem;border-radius:16px;text-decoration:none;">📲 UPI भेजें</a>', unsafe_allow_html=True)
                    if wb2.button("✅ Paid", key=f"wd_ok_{wid}", type="primary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                        st.rerun()
                    if wb3.button("❌ Reject", key=f"wd_rej_{wid}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid)).rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (amt_w, int(w["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(w["user_id"]), amt_w, f"Payout Refund (#{wid})", now_str()))
                        invalidate_user_cache()
                        st.rerun()

            if inc_u:
                with st.expander(f"⚠️ अधूरी KYC वाले यूज़र्स ({len(inc_u)}) — ₹{MIN_WITHDRAW_AMT}+ बैलेंस"):
                    for iu in inc_u:
                        st.write(f"• {iu['name']} (₹{iu['wallet_balance']}) — बाकी: {', '.join(iu['_missing'])}")
            for tp in ptop:
                with st.container(border=True):
                    st.write(f"**#{tp['id']} TOPUP** ₹{tp['amount']} | {tp['user_name']} | UTR: `{tp['upi_or_utr']}`")
                    if str(rget(tp, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ स्क्रीनशॉट"):
                            st.image(tp["screenshot_b64"], width=220)
                    tc1, tc2 = st.columns(2)
                    if tc1.button("✅ Approve", key=f"aw_{tp['id']}", type="primary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE wallet_requests SET status='approved' WHERE id=? AND status='pending'", (int(tp["id"]),)).rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(tp["amount"]), int(tp["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(tp["user_id"]), int(tp["amount"]), f"Top-up #{tp['id']}", now_str()))
                        invalidate_user_cache()
                        st.rerun()
                    if tc2.button("🗑️ Delete", key=f"dw_{tp['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("DELETE FROM wallet_requests WHERE id=?", (int(tp["id"]),))
                        st.rerun()

        with at5:
            tot_sales = sum(int(o["amount"] or 0) for o in ao_all)
            tot_adm = sum(int(o["admin_cut"] or o["commission_amount"] or 0) for o in ao_all)
            tot_sel = sum(int(o["seller_earning"] or 0) for o in ao_all)
            st.markdown(f'<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">📦 कुल बिक्री</div><div class="sm-kpi-val">₹{tot_sales}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ एडमिन</div><div class="sm-kpi-val" style="color:#B45309;">₹{tot_adm}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">✍️ लेखक</div><div class="sm-kpi-val" style="color:#047857;">₹{tot_sel}</div></div></div>', unsafe_allow_html=True)

        with at6:
            if proof_rows:
                csv_buf = io.StringIO()
                wcsv = csv.writer(csv_buf)
                wcsv.writerow(["OrderID", "ScriptTitle", "BuyerName", "BuyerWhatsApp", "RefundPhone", "UTR", "Amount", "PaymentStatus", "RefundStatus", "UnlockCode", "OrderCreatedAt", "RefundedAt", "Note"])
                for pr in proof_rows:
                    wcsv.writerow([pr.get("orig_order_id"), pr.get("script_title"), pr.get("buyer_name"), pr.get("buyer_whatsapp"), pr.get("refund_phone"), pr.get("utr_number"), pr.get("amount"), pr.get("payment_status"), pr.get("refund_status"), pr.get("unlock_code"), pr.get("order_created_at"), pr.get("refunded_at"), pr.get("note")])
                st.download_button("⬇️ Proof Archive CSV डाउनलोड करें", csv_buf.getvalue(), "ScriptMandi_Proof_Archive.csv", mime="text/csv", use_container_width=True)
                pr_html = [f"<tr><td>#{int(pr.get('orig_order_id') or 0)}</td><td>{html.escape(str(pr.get('script_title') or '')[:22])}</td><td><code>{html.escape(str(pr.get('utr_number') or ''))}</code></td><td>₹{int(pr.get('amount') or 0)}</td><td>{html.escape(str(pr.get('payment_status') or '').upper())}</td><td>{html.escape(str(pr.get('refund_status') or ''))}</td></tr>" for pr in proof_rows[:80]]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>ID</th><th>पुस्तक</th><th>UTR</th><th>रकम</th><th>पेमेंट</th><th>रिफंड</th></tr></thead><tbody>" + "".join(pr_html) + "</tbody></table></div>", unsafe_allow_html=True)

        with at7:
            rs_cur = get_ref_settings()
            with st.form("adm_s_f"):
                nu = st.text_input("Admin UPI*", ADM_UPI)
                sc1, sc2 = st.columns(2)
                nsub_p, npage_r = sc1.number_input("Subscription Price (₹)*", 10, 10000, int(SUB_PRICE), 10), sc2.number_input("Per-Page Rate (₹)*", 0.05, 50.0, float(PER_PAGE_RATE), 0.05, format="%.2f")
                nc = st.number_input("Commission %", 0, 50, SAVED_COMM_RATE)
                rk, rs_sec = st.text_input("Razorpay Key ID (Live भरते ही मैन्युअल UTR अपने-आप बंद हो जाएगा)", RZP_ID), st.text_input("Razorpay Key Secret", "", type="password")
                st.write("---")
                ref_on = st.checkbox("रेफ़रल प्रोग्राम चालू रखें", value=rs_cur["enabled"])
                rc1, rc2 = st.columns(2)
                n_ref_disc, n_ref_deals = rc1.number_input("डिस्काउंट %", 0, 80, int(rs_cur["discount_pct"]), 5), rc2.number_input("डील्स संख्या", 0, 20, int(rs_cur["max_deals"]), 1)
                rc3, rc4 = st.columns(2)
                n_ref_min, n_ref_comm = rc3.number_input("न्यूनतम ऑर्डर (₹)", 1, 10000, int(rs_cur["min_order"]), 10), rc4.number_input("एजेंट कमीशन %", 0, 50, int(rs_cur["comm_pct"]), 1)
                st.write("---")
                n_tg = st.text_input("Telegram लिंक", value=get_set("social_telegram", ""))
                n_ig = st.text_input("Instagram लिंक", value=get_set("social_instagram", ""))
                n_fb = st.text_input("Facebook लिंक", value=get_set("social_facebook", ""))
                if st.form_submit_button("💾 सभी सेटिंग्स सेव करें", type="primary", use_container_width=True):
                    set_set("admin_upi", nu.strip())
                    set_set("commission_rate", str(int(nc)))
                    set_set("razorpay_key_id", rk.strip())
                    set_set("subscription_price", str(int(nsub_p)), in_kdp_settings=True)
                    set_set("per_page_rate", f"{float(npage_r):.2f}", in_kdp_settings=True)
                    set_set("ref_enabled", "1" if ref_on else "0")
                    set_set("ref_discount_pct", str(int(n_ref_disc)))
                    set_set("ref_max_deals", str(int(n_ref_deals)))
                    set_set("ref_min_order", str(int(n_ref_min)))
                    set_set("ref_comm_pct", str(int(n_ref_comm)))
                    set_set("social_telegram", n_tg.strip())
                    set_set("social_instagram", n_ig.strip())
                    set_set("social_facebook", n_fb.strip())
                    if rs_sec.strip():
                        set_set("razorpay_key_secret", rs_sec.strip())
                    st.success("✅ सभी सेटिंग्स सेव हो गईं!")
                    st.rerun()