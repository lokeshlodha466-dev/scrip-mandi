import html, re, secrets, time, urllib.parse
import streamlit as st

from sm_admin import render_admin_panel
from sm_auth import (
    check_session_lock, has_active_sub, invalidate_user_cache, mask_phone, mask_upi,
    record_failed_attempt, render_login_with_consent, reset_failed_attempts, validate_indian_phone,
)
from sm_books import (
    HAS_PIL, compress_dp_1_to_3kb, compress_image_b64, compress_screenshot_b64,
    get_approved_books_cached,
)
from sm_config import (
    MAX_DP_BYTES, MAX_EVIDENCE_BYTES, MAX_SCREENSHOT_BYTES, MIN_WITHDRAW_AMT,
    RESERVE_LOCK_SECONDS, clean_phone, cur_month_str, fmt_paise, now_str,
    render_glossy_social_html, rget, safe_b64_kb, safe_int, spinner_html, svg_img_tag,
)
from sm_db import db_insert, db_session, get_all_sub_plans, get_set
from sm_payments import (
    approve_order_db, approve_subscription_order, is_utr_used_anywhere, is_valid_utr,
    make_qr_cached, make_upi_uri, rzp_link, safe_clear_caches, save_order_proof_row,
    verify_rzp_payment_server,
)
from sm_worker import (
    get_creator_rank_badge, get_user_notifications, is_creator_eligible_for_10pct_perk,
    is_profile_complete_for_payout, request_on_demand_withdrawal,
)

def _manual_pay_gate(gate_key: str, upi: str, amt: int, note: str, key_prefix: str):
    qrb, _ = make_qr_cached(upi, int(amt), note)
    if qrb:
        st.image(qrb, width=155)
    st.markdown(f"**UPI:** `{upi}` | **राशि:** ₹{int(amt):,}")
    uri = make_upi_uri(upi, int(amt), note)
    c1, c2 = st.columns(2)
    c1.markdown(
        f'<a href="{html.escape(uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.86rem;padding:0.55rem;border-radius:18px;text-decoration:none;">📲 Pay Now (UPI ऐप)</a>',
        unsafe_allow_html=True,
    )
    if c2.button("✅ मैंने Pay Now किया", key=f"{key_prefix}_pclk", type="secondary", use_container_width=True):
        st.session_state[gate_key] = True
    if not st.session_state.get(gate_key):
        st.info("🔒 पेमेंट करने के लिए ऊपर **Pay Now** दबाएं, फिर पेमेंट स्क्रीनशॉट अपलोड करें — उसके बाद ही UTR बॉक्स खुलेगा।")
        return False, "", ""
    up_ss = st.file_uploader("📸 पेमेंट स्क्रीनशॉट अपलोड करें (Auto ≤45 KB)*", type=["png", "jpg", "jpeg", "webp"], key=f"{key_prefix}_ss")
    if up_ss is None:
        st.warning("🔒 UTR नंबर भरने से पहले कृपया वैध पेमेंट स्क्रीनशॉट अपलोड करें।")
        return False, "", ""
    try:
        ss_b64 = compress_screenshot_b64(up_ss.getvalue(), MAX_SCREENSHOT_BYTES) if HAS_PIL else ""
    except Exception:
        st.error("❌ यह इमेज फ़ाइल सही नहीं है। कृपया वैध स्क्रीनशॉट चुनें।")
        return False, "", ""
    utr_in = st.text_input("12-अंकों का UTR नंबर*", placeholder="असली 12-अंकों का UTR लिखें", key=f"{key_prefix}_utr")
    return True, ss_b64, utr_in

def render_extra_pages(
    cur_pg, user, show_admin_tab, ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC,
    go_page_cb, render_live_edit_form, set_cookie_val, remove_cookie_val,
):
    has_rzp = bool(RZP_ID and RZP_SEC)

    if cur_pg == "subscriptions":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("crown", 46)}<div><div style="font-size:1.2rem;font-weight:800;">👑 प्रीमियम रीडिंग सब्सक्रिप्शन प्लान</div><div style="font-size:0.8rem;color:#4B5563;">सभी ई-बुक्स इन-ऐप पढ़ें • बुकमार्क व प्रोग्रेस सेव • 40% Author Revenue Fund में योगदान</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("sub_pg", set_cookie_val)
            return

        sub_ok, _, sub_txt = has_active_sub(user)
        if sub_ok:
            st.success(f"✅ **आपका सब्सक्रिप्शन सक्रिय है:** {sub_txt}")
        else:
            st.info("🔒 अभी कोई सक्रिय रीडिंग प्लान नहीं है। नीचे से प्लान चुनकर तुरंत अनलॉक करें (इन-ऐप रीडिंग ओनली)।")

        plans = [p for p in get_all_sub_plans() if safe_int(p.get("enabled", 1), 1) == 1]
        if not plans:
            st.warning("फिलहाल सभी सब्सक्रिप्शन प्लान अस्थायी रूप से बंद हैं।")
            return

        pcols = st.columns(len(plans))
        for idx, pl in enumerate(plans):
            tier = int(pl["tier"])
            card_cls = "sm-plan-card sm-plan-vip" if tier == 3 else "sm-plan-card"
            with pcols[idx]:
                st.markdown(
                    f'<div class="{card_cls}">'
                    f'<div style="font-size:0.75rem;font-weight:800;color:#B45309;">PLAN {tier} • {int(pl["days"])} दिन</div>'
                    f'<div style="font-size:1.05rem;font-weight:800;color:#111827;margin:4px 0;">{html.escape(str(pl["name"]))}</div>'
                    f'<div style="font-size:1.45rem;font-weight:900;color:#1A73E8;">₹{int(pl["price"]):,}</div>'
                    f'<div style="font-size:0.75rem;color:#4B5563;margin-top:4px;min-height:40px;">{html.escape(str(pl.get("desc","")))}</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                if st.button(f"चुनें: ₹{int(pl['price']):,}", key=f"sel_plan_{tier}", type=("primary" if tier == 2 else "secondary"), use_container_width=True):
                    st.session_state["_chosen_sub_tier"] = tier
                    st.rerun()

        chosen_t = int(st.session_state.get("_chosen_sub_tier") or plans[0]["tier"])
        chosen_pl = next((p for p in plans if int(p["tier"]) == chosen_t), plans[0])
        c_amt, c_hrs, c_name = int(chosen_pl["price"]), int(chosen_pl["hours"]), str(chosen_pl["name"])
        st.markdown(f"### 💳 चेकआउट: **{c_name}** — **₹{c_amt:,}** ({int(chosen_pl['days'])} दिन)")
        def_ph = clean_phone(user["whatsapp"]) or "9999999999"

        if has_rzp:
            if st.button(f"⚡ Razorpay से ₹{c_amt:,} Pay Now", key=f"rzp_sub_go_{chosen_t}", type="primary", use_container_width=True):
                sp = st.empty()
                sp.markdown(spinner_html("Razorpay पेमेंट लिंक बन रहा है..."), unsafe_allow_html=True)
                with db_session() as c:
                    so_id = db_insert(
                        c,
                        "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,plan_tier,plan_name,amount,payment_method,utr_number,status,hours,created_at) VALUES (?,?,?,?,?,?,'razorpay',?,'pending',?,?)",
                        (int(user["id"]), user["name"], def_ph, chosen_t, c_name, c_amt, f"RZPSUB-{secrets.token_hex(4).upper()}", c_hrs, now_str()),
                    )
                ok, ld = rzp_link(c_amt, f"Script Mandi {c_name}", user["name"], def_ph, f"SMSUB_{so_id}", RZP_ID, RZP_SEC)
                sp.empty()
                if ok and ld.get("short_url"):
                    with db_session() as c:
                        c.execute("UPDATE subscription_orders SET gateway_order_id=? WHERE id=?", (str(ld["id"]), so_id))
                    st.session_state[f"rzp_sub_wait_{chosen_t}"] = (so_id, ld["id"], ld["short_url"], c_amt)
                else:
                    st.error(f"❌ Razorpay लिंक त्रुटि: {ld}")

            if st.session_state.get(f"rzp_sub_wait_{chosen_t}"):
                soid, spl, surl, samt = st.session_state[f"rzp_sub_wait_{chosen_t}"]
                st.link_button("🔗 Pay Now on Razorpay", surl, type="primary", use_container_width=True)
                if st.button("🔄 सर्वर-साइड पेमेंट वेरिफाई करें", key=f"rzp_sub_chk_{chosen_t}", type="primary"):
                    sp = st.empty()
                    sp.markdown(spinner_html("सर्वर से Razorpay पेमेंट वेरिफाई हो रहा है..."), unsafe_allow_html=True)
                    ok_v, pid, msg_v = verify_rzp_payment_server(spl, int(samt), "SMSUB_", RZP_ID, RZP_SEC)
                    sp.empty()
                    if ok_v and approve_subscription_order(soid, pid):
                        st.session_state.pop(f"rzp_sub_wait_{chosen_t}", None)
                        st.success("🎉 सर्वर-वेरिफाइड! आपका सब्सक्रिप्शन तुरंत अनलॉक हो गया है।")
                        st.rerun()
                    else:
                        st.warning(f"⏳ {msg_v}")
        else:
            ok_g, ss_b64, utr_sub = _manual_pay_gate(f"sub_pay_gate_{chosen_t}", ADM_UPI, c_amt, f"SMSUB_{user['id']}_T{chosen_t}", f"subp_{chosen_t}")
            if ok_g and st.button(f"✅ ₹{c_amt:,} सब्सक्रिप्शन पेमेंट सबमिट करें", key=f"sub_upi_sub_{chosen_t}", type="primary"):
                ok_u, res_u = is_valid_utr(utr_sub)
                if not ok_u:
                    st.error(res_u)
                else:
                    with db_session() as c:
                        if is_utr_used_anywhere(c, res_u):
                            st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                        else:
                            c.execute(
                                "INSERT INTO subscription_orders (user_id,user_name,user_whatsapp,plan_tier,plan_name,amount,payment_method,utr_number,screenshot_b64,status,hours,created_at) VALUES (?,?,?,?,?,?,'upi',?,?,'pending',?,?)",
                                (int(user["id"]), user["name"], def_ph, chosen_t, c_name, c_amt, res_u, ss_b64, c_hrs, now_str()),
                            )
                            st.session_state[f"sub_pay_gate_{chosen_t}"] = False
                            st.success("✅ पेमेंट प्रूफ सबमिट! एडमिन वेरिफाई होते ही प्लान तुरंत चालू हो जाएगा।")
                            st.rerun()

        with db_session() as c:
            my_subs = c.execute("SELECT * FROM subscription_orders WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
        if my_subs:
            st.write("---")
            st.markdown("#### 🧾 मेरे सब्सक्रिप्शन ट्रांज़ैक्शन")
            for ms in my_subs:
                sc1, sc2 = st.columns([3, 1])
                sc1.write(f"• **#{ms['id']} {ms['plan_name']}** (₹{int(ms['amount']):,}) — **{ms['status'].upper()}** | Invoice: `{rget(ms,'invoice_no','-')}` | Refund: `{rget(ms,'refund_status','none')}` ({ms['created_at']})")
                if has_rzp and ms["status"] == "pending" and str(rget(ms, "gateway_order_id", "")).strip():
                    if sc2.button("🔄 Verify", key=f"sv_hist_{ms['id']}", use_container_width=True):
                        ok_v, pid, msg_v = verify_rzp_payment_server(ms["gateway_order_id"], int(ms["amount"]), "SMSUB_", RZP_ID, RZP_SEC)
                        if ok_v and approve_subscription_order(int(ms["id"]), pid):
                            st.success("🎉 अनलॉक हो गया!")
                            st.rerun()
                        else:
                            st.warning(f"⏳ {msg_v}")

    elif cur_pg == "notifications":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("bell", 44)}<div><div style="font-size:1.2rem;font-weight:800;">🔔 नोटिफ़िकेशन व ताज़ा अपडेट</div><div style="font-size:0.8rem;color:#4B5563;">ऑर्डर, सब्सक्रिप्शन, नई ई-बुक्स, मासिक पेआउट और ब्रॉडकास्ट संदेश</div></div></div>', unsafe_allow_html=True)
        is_adm = bool(show_admin_tab and st.session_state.is_admin)
        if is_adm:
            with st.expander("📣 Admin Broadcast Bar", expanded=True):
                with st.form("adm_bcast_f", clear_on_submit=True):
                    b_tgt = st.number_input("User ID (0 = सभी यूज़र्स)", min_value=0, value=0, step=1)
                    b_tit, b_msg = st.text_input("शीर्षक*"), st.text_area("संदेश*", height=70)
                    if st.form_submit_button("📣 नोटिफिकेशन भेजें", type="primary"):
                        if b_tit.strip() and b_msg.strip():
                            with db_session() as c:
                                c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(b_tgt), b_tit.strip(), b_msg.strip(), now_str()))
                            safe_clear_caches()
                            st.success("✅ भेज दिया गया!")
                            st.rerun()
        if not user:
            render_login_with_consent("notif", set_cookie_val)
            return
        alerts, _ = get_user_notifications(user)
        if not alerts:
            st.info("अभी कोई नया नोटिफ़िकेशन नहीं है।")
        for idx, al in enumerate(alerts):
            with st.container(border=True):
                c1, c2 = st.columns([3.5, 0.8] if (is_adm and al.get("is_bcast")) else [4, 0.1])
                c1.markdown(f"**{al['icon']} {html.escape(str(al['title']))}**")
                c1.caption(f"{al['msg']} • {al['time']}")
                if is_adm and al.get("is_bcast") and al.get("id"):
                    if c2.button("🗑️ Delete", key=f"del_bc_{al['id']}_{idx}", type="secondary"):
                        with db_session() as c:
                            c.execute("DELETE FROM broadcast_notifications WHERE id=?", (int(al["id"]),))
                        safe_clear_caches()
                        st.rerun()

    elif cur_pg == "profile":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("profile", 46)}<div><div style="font-size:1.2rem;font-weight:800;">👤 लेखक व पाठक प्रोफ़ाइल</div><div style="font-size:0.8rem;color:#4B5563;">Auto 1–3 KB DP • क्रिएटर रैंक बैज • सब्सक्रिप्शन स्थिति</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("prof", set_cookie_val)
            return

        sub_ok, _, sub_txt = has_active_sub(user)
        if sub_ok:
            st.success(f"👑 **सक्रिय प्लान:** {sub_txt}")
        else:
            sc1, sc2 = st.columns([2.2, 1])
            sc1.info("📖 अभी कोई सक्रिय रीडिंग प्लान नहीं है।")
            if sc2.button("👑 प्लान खरीदें", key="prof_go_sub", type="primary", use_container_width=True):
                go_page_cb("subscriptions")
                st.rerun()

        with db_session() as c:
            f_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM follows WHERE creator_id=?", (int(user["id"]),)).fetchone()["cnt"])
            my_live = [dict(x) for x in c.execute("SELECT id,title,low_comm_perk FROM scripts WHERE seller_id=? AND status='approved' AND COALESCE(is_sold_out,0)=0 ORDER BY id DESC", (int(user["id"]),)).fetchall()]
        rk_lbl, rk_bg, rk_fg = get_creator_rank_badge(f_cnt)
        st.markdown(f'<span style="display:inline-block;background:{rk_bg};color:{rk_fg};padding:4px 12px;border-radius:14px;font-weight:800;font-size:0.82rem;margin-bottom:8px;">{rk_lbl} • 👥 {f_cnt} फ़ॉलोअर्स</span>', unsafe_allow_html=True)

        dp_src = str(rget(user, "dp_b64", "") or "")
        c_dp1, c_dp2 = st.columns([1, 2.2])
        if dp_src.startswith("data:image/"):
            raw_kb = safe_b64_kb(dp_src)
            c_dp1.markdown(f'<img src="{html.escape(dp_src, quote=True)}" style="width:88px;height:88px;border-radius:50%;object-fit:cover;border:2.5px solid #D97706;">', unsafe_allow_html=True)
            c_dp1.caption(f"DP: {raw_kb:.2f} KB")
        else:
            c_dp1.markdown(svg_img_tag("profile", 84), unsafe_allow_html=True)
        with c_dp2:
            up_dp = st.file_uploader("📸 नई प्रोफ़ाइल फ़ोटो (Auto 1–3 KB)", type=["png", "jpg", "jpeg", "webp"], key="dp_auto_up")
            if up_dp is not None and HAS_PIL:
                try:
                    dp_b64 = compress_dp_1_to_3kb(up_dp.getvalue())
                    raw_kb = safe_b64_kb(dp_b64)
                    if 0 < raw_kb <= (MAX_DP_BYTES / 1024.0) and st.button(f"💾 DP सेव करें ({raw_kb:.2f} KB)", key="save_dp_btn", type="primary"):
                        with db_session() as c:
                            c.execute("UPDATE sm_users SET dp_b64=? WHERE id=?", (dp_b64, int(user["id"])))
                        safe_clear_caches()
                        invalidate_user_cache()
                        st.rerun()
                except Exception:
                    st.error("❌ कृपया वैध फोटो फ़ाइल चुनें।")

        with st.form("pub_prof_f"):
            pen_name = st.text_input("पेन नेम / उपनाम*", value=str(rget(user, "pen_name", "") or user["name"]))
            bio = st.text_area("शॉर्ट बायो*", value=str(rget(user, "bio", "")), height=80)
            genres, langs = st.text_input("विशेषज्ञता (Genre)", value=str(rget(user, "genres", ""))), st.text_input("मुख्य भाषाएँ", value=str(rget(user, "languages", "")))
            exp, slinks = st.text_input("लिखने का अनुभव", value=str(rget(user, "experience", ""))), st.text_input("सोशल मीडिया लिंक", value=str(rget(user, "social_links", "")))
            if st.form_submit_button("💾 पब्लिक प्रोफ़ाइल सेव करें", type="primary", use_container_width=True):
                if len(pen_name.strip()) < 2:
                    st.error("⚠️ सही पेन नेम लिखें।")
                else:
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET pen_name=?,bio=?,genres=?,languages=?,experience=?,social_links=? WHERE id=?", (pen_name.strip(), bio.strip(), genres.strip(), langs.strip(), exp.strip(), slinks.strip(), int(user["id"])))
                    safe_clear_caches()
                    invalidate_user_cache()
                    st.success("✅ प्रोफ़ाइल सेव!")
                    st.rerun()

        if is_creator_eligible_for_10pct_perk(int(user["id"])) and my_live:
            st.write("---")
            st.success("🏆 **VIP क्रिएटर लाभ खुला!** अपनी अगली/चुनिंदा **5 पुस्तकों** पर मात्र **10% कमीशन** चुनें:")
            cur_sel = [s["id"] for s in my_live if safe_int(s.get("low_comm_perk"), 0) == 1]
            opts = {f"#{s['id']} {s['title'][:35]}": int(s["id"]) for s in my_live}
            picked = st.multiselect("अधिकतम 5 पुस्तकें चुनें:", list(opts.keys()), default=[k for k, v in opts.items() if v in cur_sel], max_selections=5)
            if st.button("💾 10% कमीशन लाभ सेव करें", key="save_perk_btn", type="primary"):
                ids = {opts[p] for p in picked}
                with db_session() as c:
                    c.execute("UPDATE scripts SET low_comm_perk=0 WHERE seller_id=?", (int(user["id"]),))
                    for sid_p in ids:
                        c.execute("UPDATE scripts SET low_comm_perk=1 WHERE id=? AND seller_id=?", (int(sid_p), int(user["id"])))
                safe_clear_caches()
                st.success("✅ 10% कमीशन लाभ लागू!")
                st.rerun()

    elif cur_pg == "payouts":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("reports", 48)}<div><div style="font-size:1.2rem;font-weight:800;">🏦 लेखक पेआउट व KYC सेटअप</div><div style="font-size:0.8rem;color:#4B5563;">हर महीने की 1 तारीख को सीधे बैंक/UPI में ऑटो-पेआउट</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("pay_kyc", set_cookie_val)
            return

        pend_p = safe_int(rget(user, "pending_payout_paise", 0), 0)
        hold_rs = safe_int(rget(user, "hold_balance", 0), 0)
        is_held = (str(rget(user, "payout_hold_month", "") or "") == cur_month_str())
        st.markdown(
            f'<div class="sm-kpi-grid">'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">💰 उपलब्ध पेआउट बैलेंस</div><div class="sm-kpi-val" style="color:#047857;">{fmt_paise(pend_p)}</div></div>'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">⏸️ होल्ड / ज़ब्त राशि</div><div class="sm-kpi-val" style="color:#B91C1C;">₹{hold_rs}</div></div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        if is_held:
            st.error(f"⛔ **खाता इस माह Hold पर है:** {rget(user, 'hold_reason', 'गलत विवरण')} — अगले महीने की 1 तारीख को सही विवरण अपडेट पर अनलॉक होगा।")

        pt1, pt2 = st.tabs(["📅 पेआउट व KYC", "📜 पेआउट लेजर"])
        with pt1:
            prof_ok, missing_flds = is_profile_complete_for_payout(user)
            wa_req, wa_ok = (get_set("wa_verify_enabled", "1") == "1"), (safe_int(rget(user, "wa_verified", 0), 0) == 1)
            kyc_locked, kyc_edit_ok = (safe_int(rget(user, "kyc_locked", 0), 0) == 1), (safe_int(rget(user, "kyc_edit_unlocked", 0), 0) == 1)
            first_free = (not kyc_locked) or str(user["whatsapp"]).startswith("g_") or (not str(rget(user, "upi_id", "")).strip())

            if prof_ok and (not wa_req or wa_ok):
                st.success(f"✅ **पेआउट KYC वेरिफाइड!** हर महीने की 1 तारीख को राशि (≥₹{MIN_WITHDRAW_AMT}) सीधे `{mask_upi(user['upi_id'])}` पर भेजी जाएगी।")
                if get_set("withdrawal_mode", "monthly") == "ondemand" and (pend_p // 100) >= MIN_WITHDRAW_AMT:
                    req_w = st.number_input("On-Demand निकासी राशि (₹)", MIN_WITHDRAW_AMT, max(MIN_WITHDRAW_AMT, pend_p // 100), pend_p // 100, step=10, key="od_wd_amt")
                    if st.button("💸 Withdrawal Request भेजें", key="od_wd_btn", type="primary"):
                        ok_w, msg_w = request_on_demand_withdrawal(user, int(req_w))
                        st.success(msg_w) if ok_w else st.error(msg_w)
                        if ok_w:
                            st.rerun()
            elif not prof_ok:
                st.info(f"📋 पेआउट के लिए ये विवरण भरें (पहली बार ₹0 मुफ़्त): **{', '.join(missing_flds)}**")

            if wa_req and not wa_ok and validate_indian_phone(rget(user, "whatsapp", ""))[0]:
                st.warning("📲 **₹0 खर्च WhatsApp नंबर सत्यापन बाकी है**")
                adm_wa = clean_phone(get_set("admin_whatsapp", "9876543210"))
                cur_code = str(rget(user, "wa_verify_code", "") or "")
                if not cur_code:
                    cur_code = f"SM-{secrets.token_hex(3).upper()}"
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET wa_verify_code=? WHERE id=?", (cur_code, int(user["id"])))
                    invalidate_user_cache()
                wa_txt = f"Script Mandi Verification Code: {cur_code} (User #{user['id']})"
                wc1, wc2 = st.columns(2)
                wc1.link_button("📲 Verify on WhatsApp", f"https://wa.me/91{adm_wa}?text={urllib.parse.quote(wa_txt)}", type="primary", use_container_width=True)
                in_vc = wc2.text_input("कोड यहाँ लिखें (Exact Match):", placeholder="SM-XXXXXX", key="wa_vc_in")
                if st.button("✅ WhatsApp कोड वेरिफाई करें", key="wa_vc_btn"):
                    is_lk, rem = check_session_lock("wa_vc")
                    if is_lk:
                        st.error(f"🔒 {rem//60 + 1} मिनट के लिए लॉक है।")
                    elif in_vc.strip().upper() == cur_code.upper():
                        with db_session() as c:
                            c.execute("UPDATE sm_users SET wa_verified=1 WHERE id=?", (int(user["id"]),))
                        reset_failed_attempts("wa_vc", int(user["id"]))
                        invalidate_user_cache()
                        st.success("✅ नंबर वेरिफाइड!")
                        st.rerun()
                    else:
                        st.error(record_failed_attempt("wa_vc", int(user["id"])))

            if first_free or kyc_edit_ok:
                st.markdown("#### 🔒 पेआउट विवरण (दोहरा मिलान / Double-Entry Match)")
                cur_ph = clean_phone(rget(user, "whatsapp", "")) if not str(user["whatsapp"]).startswith("g_") else ""
                fname = st.text_input("असली पूरा नाम*", value=str(rget(user, "full_name", "") or user["name"]), key="kyc_fn")
                c1, c2 = st.columns([0.7, 2.3])
                c1.text_input("देश", value="🇮🇳 +91", disabled=True, key="kyc_cc")
                m1 = c2.text_input("मोबाइल नंबर (पहली बार)*", value=cur_ph, max_chars=10, key="kyc_m1")
                m2 = st.text_input("मोबाइल नंबर दोबारा टाइप करें (100% मिलान)*", value="", max_chars=10, placeholder="दोबारा टाइप करें", key="kyc_m2")
                u1 = st.text_input("UPI ID (पहली बार)*", value=str(rget(user, "upi_id", "")), placeholder="name@ybl", key="kyc_u1")
                u2 = st.text_input("UPI ID दोबारा टाइप करें (100% मिलान)*", value="", placeholder="दोबारा टाइप करें", key="kyc_u2")
                vil = st.text_input("गाँव / मोहल्ला*", value=str(rget(user, "address_village", "")), key="kyc_vil")
                c3, c4 = st.columns(2)
                cty, dist = c3.text_input("शहर / तहसील*", value=str(rget(user, "address_city", "")), key="kyc_cty"), c4.text_input("ज़िला*", value=str(rget(user, "address_district", "")), key="kyc_dist")
                c5, c6 = st.columns(2)
                stt, pin = c5.text_input("राज्य*", value=str(rget(user, "address_state", "")), key="kyc_stt"), c6.text_input("पिन कोड (6 अंक)*", value=str(rget(user, "pincode", "")), max_chars=6, key="kyc_pin")
                cf_cb = st.checkbox("मैं पुष्टि करता हूँ कि मेरा +91 मोबाइल व UPI ID 100% सही है।", key="kyc_cf_cb")
                if st.button("🔒 सत्यापित करके लॉक करें", key="kyc_save_btn", type="primary", use_container_width=True):
                    ok_p, clean_p = validate_indian_phone(m1)
                    cpin = re.sub(r"\D", "", pin)
                    bad_words = {"abc", "xyz", "test", "demo", "na", "none"}
                    if not cf_cb:
                        st.error("⚠️ कन्फ़र्मेशन चेकबॉक्स पर टिक करें।")
                    elif len(fname.strip()) < 3 or fname.strip().lower() in bad_words:
                        st.error("⚠️ कृपया असली पूरा नाम भरें।")
                    elif not ok_p:
                        st.error(clean_p)
                    elif m1.strip() != m2.strip():
                        st.error("❌ दोनों मोबाइल नंबर मेल नहीं खा रहे!")
                    elif not re.match(r"^[a-zA-Z0-9._-]{2,}@[a-zA-Z]{2,}$", u1.strip()) or u1.strip().lower() != u2.strip().lower():
                        st.error("❌ दोनों UPI ID सही (जैसे name@ybl) और समान होनी चाहिए!")
                    elif any(x.strip().lower() in bad_words or len(x.strip()) < 2 for x in (vil, cty, dist, stt)):
                        st.error("⚠️ कृपया गाँव, शहर, ज़िला व राज्य का सही नाम भरें।")
                    elif len(cpin) != 6 or len(set(cpin)) == 1 or cpin in ("123456", "654321"):
                        st.error("⚠️ कृपया असली 6-अंकों का पिन कोड डालें।")
                    else:
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE whatsapp=? AND id!=?", (clean_p, int(user["id"]))).fetchone():
                                st.error("❌ यह मोबाइल नंबर दूसरे खाते में जुड़ा है।")
                            else:
                                c.execute("UPDATE sm_users SET full_name=?,whatsapp=?,upi_id=?,address_village=?,address_city=?,address_district=?,address_state=?,pincode=?,kyc_locked=1,kyc_edit_unlocked=0,wa_verified=0,wa_verify_code='' WHERE id=?", (fname.strip(), clean_p, u1.strip(), vil.strip(), cty.strip(), dist.strip(), stt.strip(), cpin, int(user["id"])))
                                c.execute("UPDATE scripts SET seller_whatsapp=?, seller_upi=? WHERE seller_id=?", (clean_p, u1.strip(), int(user["id"])))
                        safe_clear_caches()
                        invalidate_user_cache()
                        st.success("✅ पेआउट जानकारी सेव व लॉक हो गई!")
                        st.rerun()
            else:
                chg_fee = safe_int(get_set("payout_change_fee", "100"), 100)
                st.info(f"🔒 **आपका मोबाइल ({mask_phone(user['whatsapp'])}) व UPI ({mask_upi(user['upi_id'])}) लॉक व सुरक्षित है।** बदलाव के लिए **₹{chg_fee} शुल्क** लागू है।")
                with db_session() as c:
                    pend_cf = c.execute("SELECT id FROM change_fee_orders WHERE user_id=? AND status='pending' LIMIT 1", (int(user["id"]),)).fetchone()
                if pend_cf:
                    st.warning(f"⏳ आपकी ₹{chg_fee} बदलाव रिक्वेस्ट (#{pend_cf['id']}) पेंडिंग है।")
                elif has_rzp:
                    if st.button(f"💳 Razorpay से ₹{chg_fee} बदलाव शुल्क भरें", key="rzp_cf_btn", type="primary"):
                        ph = clean_phone(user["whatsapp"]) or "9999999999"
                        with db_session() as c:
                            cf_id = db_insert(c, "INSERT INTO change_fee_orders (user_id,amount,payment_method,utr_number,status,created_at) VALUES (?,?,'razorpay',?,'pending',?)", (int(user["id"]), chg_fee, f"RZPCF-{secrets.token_hex(4).upper()}", now_str()))
                        ok, ld = rzp_link(chg_fee, "KYC Update Fee", user["name"], ph, f"SMCF_{cf_id}", RZP_ID, RZP_SEC)
                        if ok and ld.get("short_url"):
                            st.session_state["rzp_cf_wait"] = (cf_id, ld["id"], ld["short_url"], chg_fee)
                        else:
                            st.error(f"❌ Razorpay लिंक त्रुटि: {ld}")
                    if st.session_state.get("rzp_cf_wait"):
                        cfid, cpl, curl, camt = st.session_state["rzp_cf_wait"]
                        st.link_button("🔗 Pay Now on Razorpay", curl, type="primary")
                        if st.button("🔄 वेरिफाई करें", key="rzp_cf_chk"):
                            ok_v, pid, msg_v = verify_rzp_payment_server(cpl, int(camt), "SMCF_", RZP_ID, RZP_SEC)
                            if ok_v:
                                with db_session() as c:
                                    if c.execute("UPDATE change_fee_orders SET status='approved', utr_number=? WHERE id=? AND status='pending'", (pid, cfid)).rowcount == 1:
                                        c.execute("UPDATE sm_users SET kyc_edit_unlocked=1 WHERE id=?", (int(user["id"]),))
                                invalidate_user_cache()
                                st.session_state.pop("rzp_cf_wait", None)
                                st.rerun()
                            else:
                                st.warning(f"⏳ {msg_v}")
                else:
                    ok_g, ss_b64, utr_cf = _manual_pay_gate("cf_pay_gate", ADM_UPI, chg_fee, f"SMFEE_{user['id']}", "cfee")
                    if ok_g and st.button(f"✅ ₹{chg_fee} शुल्क सबमिट करें", key="cf_sub_btn", type="primary"):
                        ok_u, res_u = is_valid_utr(utr_cf)
                        if not ok_u:
                            st.error(res_u)
                        else:
                            with db_session() as c:
                                if is_utr_used_anywhere(c, res_u):
                                    st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                                else:
                                    c.execute("INSERT INTO change_fee_orders (user_id,amount,payment_method,utr_number,screenshot_b64,status,created_at) VALUES (?,?,'upi',?,?,'pending',?)", (int(user["id"]), chg_fee, res_u, ss_b64, now_str()))
                                    st.session_state["cf_pay_gate"] = False
                                    st.success("✅ शुल्क सबमिट! वेरिफाई होते ही एडिट खुलेगा।")
                                    st.rerun()

            with db_session() as c:
                my_wds = c.execute("SELECT * FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
            if my_wds:
                st.markdown("#### 📋 पेआउट इतिहास")
                for wd in my_wds:
                    st.write(f"• **#{wd['id']} ₹{wd['amount']}** (`{mask_upi(wd['upi_id'])}`) — **{wd['status']}** ({wd['created_at']})")
        with pt2:
            with db_session() as c:
                ldg = c.execute("SELECT * FROM payout_ledger WHERE user_id=? ORDER BY id DESC LIMIT 30", (user["id"],)).fetchall()
            if not ldg:
                st.info("अभी कोई लेजर प्रविष्टि नहीं है।")
            for x in ldg:
                ap = safe_int(rget(x, "amount_paise", 0), 0) or (safe_int(x["amount"], 0) * 100)
                st.write(f"• `{x['tx_type'].upper()}` **{fmt_paise(abs(ap))}** — {x['note']} ({x['created_at']})")

    elif cur_pg == "cart":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("bundle", 46)}<div><div style="font-size:1.2rem;font-weight:800;">🛒 आपका कार्ट (Book Cart)</div><div style="font-size:0.8rem;color:#4B5563;">चुनी हुई ई-बुक्स और बंडल्स का सीधा चेकआउट</div></div></div>', unsafe_allow_html=True)
        if not user:
            render_login_with_consent("crt_pg", set_cookie_val)
            return
        with db_session() as c:
            c_rows = [dict(x) for x in c.execute("SELECT ci.id AS cid, ci.license_type, s.* FROM cart_items ci INNER JOIN scripts s ON ci.script_id=s.id WHERE ci.user_id=? ORDER BY ci.id DESC", (int(user["id"]),)).fetchall()]
        if not c_rows:
            st.info("आपका कार्ट खाली है।")
            return
        sel_items, now_ts = [], int(time.time())
        for cr in c_rows:
            is_sold = safe_int(cr.get("is_sold_out"), 0) == 1
            res_busy = (cr["license_type"] == "exclusive" and safe_int(cr.get("exclusive_reserve_until"), 0) > now_ts and safe_int(cr.get("exclusive_reserve_by"), 0) != int(user["id"]))
            item_p = (safe_int(cr.get("bundle_price"), 0) or safe_int(cr["price"], 0) * 2) if cr["license_type"] == "exclusive" else safe_int(cr["price"], 0)
            c1, c2 = st.columns([3, 1])
            chk = c1.checkbox(f"{'💎 Exclusive' if cr['license_type']=='exclusive' else '📘 Standard'} — {cr['title']} (₹{item_p:,})", value=(not is_sold and not res_busy), disabled=(is_sold or res_busy), key=f"cart_chk_{cr['cid']}")
            if is_sold:
                c1.caption("❌ बीच में Sold Out हो चुका है")
            elif res_busy:
                c1.caption("⏳ किसी अन्य यूज़र द्वारा 10 मिनट के लिए रिज़र्व है")
            if c2.button("🗑️ हटाएं", key=f"cart_rm_{cr['cid']}"):
                with db_session() as c:
                    c.execute("DELETE FROM cart_items WHERE id=?", (int(cr["cid"]),))
                st.rerun()
            if chk and not is_sold and not res_busy:
                cr["_unit_price"] = item_p
                sel_items.append(cr)

        if sel_items:
            tot_p = sum(x["_unit_price"] for x in sel_items)
            st.markdown(f"### कुल देय राशि ({len(sel_items)} पुस्तकें): **₹{tot_p:,}**")
            def_ph = clean_phone(user["whatsapp"]) or "9999999999"
            if has_rzp:
                if st.button(f"💳 Razorpay से ₹{tot_p:,} Pay Now (Buy All)", key="cart_rzp_btn", type="primary", use_container_width=True):
                    oids = []
                    with db_session() as c:
                        for idx, it in enumerate(sel_items):
                            fresh = c.execute("SELECT is_sold_out FROM scripts WHERE id=?", (int(it["id"]),)).fetchone()
                            if not fresh or safe_int(fresh["is_sold_out"], 0) == 1:
                                st.error(f"❌ '{it['title']}' Sold Out हो गई!")
                                st.stop()
                            if it["license_type"] == "exclusive":
                                c.execute("UPDATE scripts SET exclusive_reserve_by=?, exclusive_reserve_until=? WHERE id=?", (int(user["id"]), int(time.time()) + RESERVE_LOCK_SECONDS, int(it["id"])))
                            oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'razorpay',?,?,20,0,0,?,'pending',?)",
                                            (int(it["id"]), it["title"], it["item_type"], it["license_type"], int(it["seller_id"]), it["author"], it["seller_whatsapp"], it["seller_upi"], int(user["id"]), user["name"], def_ph, f"RZPCART-{secrets.token_hex(4).upper()}-{idx}", it["_unit_price"], it["_unit_price"], it["_unit_price"], now_str()))
                            oids.append(oid)
                    ok, ld = rzp_link(tot_p, f"Script Mandi Bundle ({len(oids)} Books)", user["name"], def_ph, f"SMCART_{oids[0]}", RZP_ID, RZP_SEC)
                    if ok and ld.get("short_url"):
                        with db_session() as c:
                            for oid in oids:
                                c.execute("UPDATE orders SET gateway_order_id=? WHERE id=?", (str(ld["id"]), oid))
                        st.session_state["rzp_cart_wait"] = (oids, ld["id"], ld["short_url"], tot_p)
                    else:
                        st.error(f"❌ Razorpay लिंक त्रुटि: {ld}")
                if st.session_state.get("rzp_cart_wait"):
                    oids, pl_id, url_r, camt = st.session_state["rzp_cart_wait"]
                    st.link_button("🔗 Pay Now on Razorpay", url_r, type="primary", use_container_width=True)
                    if st.button("🔄 पेमेंट वेरिफाई करें", key="cart_rzp_chk"):
                        ok_v, pid, msg_v = verify_rzp_payment_server(pl_id, int(camt), "SMCART_", RZP_ID, RZP_SEC)
                        if ok_v:
                            for idx, oid in enumerate(oids):
                                approve_order_db(oid, pid if idx == 0 else f"{pid}-{idx}")
                            with db_session() as c:
                                c.execute("DELETE FROM cart_items WHERE user_id=?", (int(user["id"]),))
                            st.session_state.pop("rzp_cart_wait", None)
                            st.success("🎉 सभी पुस्तकें आपकी Library में अनलॉक हो गईं!")
                            st.rerun()
                        else:
                            st.warning(f"⏳ {msg_v}")
            else:
                ok_g, ss_b64, utr_c = _manual_pay_gate("cart_pay_gate", ADM_UPI, tot_p, f"SMCART_{user['id']}", "cartp")
                if ok_g and st.button(f"✅ ₹{tot_p:,} कार्ट पेमेंट सबमिट करें", key="cart_upi_sub", type="primary"):
                    ok_u, res_u = is_valid_utr(utr_c)
                    if not ok_u:
                        st.error(res_u)
                    else:
                        with db_session() as c:
                            if is_utr_used_anywhere(c, res_u):
                                st.error("❌ यह UTR पहले ही इस्तेमाल हो चुका है।")
                            else:
                                for idx, it in enumerate(sel_items):
                                    oid = db_insert(c, "INSERT INTO orders (script_id,script_title,item_type,license_type,seller_id,seller_name,seller_whatsapp,seller_upi,buyer_id,buyer_name,buyer_whatsapp,utr_number,payment_method,amount,orig_amount,commission_rate,commission_amount,admin_cut,seller_earning,payment_status,screenshot_b64,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'upi',?,?,20,0,0,?,'pending',?,?)",
                                                    (int(it["id"]), it["title"], it["item_type"], it["license_type"], int(it["seller_id"]), it["author"], it["seller_whatsapp"], it["seller_upi"], int(user["id"]), user["name"], def_ph, res_u if idx == 0 else f"{res_u}-{idx}", it["_unit_price"], it["_unit_price"], it["_unit_price"], ss_b64, now_str()))
                                    save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone(), note="Cart UPI")
                                c.execute("DELETE FROM cart_items WHERE user_id=?", (int(user["id"]),))
                                st.session_state["cart_pay_gate"] = False
                                st.success("✅ कार्ट ऑर्डर Pending में सबमिट!")
                                st.rerun()

    elif cur_pg == "copyright_portal":
        st.markdown("## ⚖️ Copyright Claim & Policy Portal")
        st.info("यदि Script Mandi पर आपकी कोई मूल पुस्तक बिना अनुमति अपलोड हुई है, तो आप 50% रॉयल्टी या Takedown का दावा कर सकते हैं।")
        with st.form("cpy_claim_f", clear_on_submit=True):
            csid = st.number_input("जिस ई-बुक पर क्लेम करना है उसकी Book ID*", min_value=1, step=1)
            cn, ce, cp = st.text_input("पूरा नाम*"), st.text_input("ईमेल ID*"), st.text_input("मोबाइल (+91)*")
            ctype = st.radio("क्लेम प्रकार*", ["Royalty Split (50% हिस्सा)", "Permanent Takedown (हटाएं)"], horizontal=True)
            cev = st.text_area("सबूत व विवरण लिखें*", height=100)
            cimg = st.file_uploader("सबूत स्क्रीनशॉट (≤45 KB)", type=["png", "jpg", "jpeg", "webp"])
            c_agree = st.checkbox("मैं Copyright & IT Act नीति स्वीकार करता हूँ व मेरा दावा सत्य है।")
            if st.form_submit_button("⚖️ क्लेम सबमिट करें", type="primary"):
                if c_agree and cn.strip() and "@" in ce and len(cev.strip()) >= 15:
                    eb64 = ""
                    if cimg is not None and HAS_PIL:
                        try:
                            eb64 = compress_image_b64(cimg.getvalue(), MAX_EVIDENCE_BYTES)
                        except Exception:
                            eb64 = ""
                    with db_session() as c:
                        c.execute("INSERT INTO copyright_claims (script_id,claimant_name,claimant_email,claimant_phone,claimant_user_id,claim_type,evidence_text,evidence_b64,status,created_at) VALUES (?,?,?,?,?,?,?,?,'pending',?)",
                                  (int(csid), cn.strip(), ce.strip(), cp.strip(), int(user["id"]) if user else None, ctype, cev.strip(), eb64, now_str()))
                    st.success("✅ कॉपीराइट क्लेम दर्ज हो गया!")
                else:
                    st.error("⚠️ नीति पर टिक करें और सही विवरण व सबूत भरें।")

    elif cur_pg == "help_desk":
        st.markdown("## 🎧 Help Desk (सहायता टिकट)")
        with st.form("help_tk_f", clear_on_submit=True):
            hn, he = st.text_input("नाम*", value=(user["name"] if user else "")), st.text_input("ईमेल*", value=(user["email"] if user else ""))
            hs, hm = st.text_input("समस्या का विषय*"), st.text_area("पूरी समस्या लिखें*", height=90)
            if st.form_submit_button("📩 सहायता टिकट भेजें", type="primary"):
                if hn.strip() and "@" in he and hs.strip() and hm.strip():
                    with db_session() as c:
                        tid = db_insert(c, "INSERT INTO help_tickets (user_id,user_name,user_email,subject,message,status,created_at) VALUES (?,?,?,?,?,'open',?)", (int(user["id"]) if user else None, hn.strip(), he.strip(), hs.strip(), hm.strip(), now_str()))
                    st.success(f"✅ टिकट #{tid} दर्ज हो गया!")
                else:
                    st.error("⚠️ सभी फ़ील्ड भरें।")
        if user:
            with db_session() as c:
                my_t = c.execute("SELECT * FROM help_tickets WHERE user_id=? ORDER BY id DESC LIMIT 10", (int(user["id"]),)).fetchall()
            for tk in my_t:
                with st.container(border=True):
                    st.write(f"**Ticket #{tk['id']} — {tk['subject']}** (`{tk['status']}`)")
                    if tk["admin_reply"]:
                        st.success(f"💬 जवाब: {tk['admin_reply']}")

    elif cur_pg == "follow":
        st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("follow", 48)}<div><div style="font-size:1.2rem;font-weight:800;">📣 Follow Us</div></div></div>', unsafe_allow_html=True)
        st.markdown(render_glossy_social_html(get_set("social_telegram", ""), get_set("social_instagram", ""), get_set("social_facebook", "")), unsafe_allow_html=True)

    elif cur_pg == "admin" and show_admin_tab:
        render_admin_panel(ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, render_live_edit_form, set_cookie_val, remove_cookie_val)