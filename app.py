elif cur_pg == "refer":
    rs = get_ref_settings()
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("refer", 52)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">🎁 Refer & Earn (एजेंट प्रोग्राम)</div><div style="font-size:0.8rem;color:#E2E8F0;">दोस्त को शुरुआती {rs["max_deals"]} डील्स पर {rs["discount_pct"]}% छूट • आपको {rs["comm_pct"]}% बोनस</div></div></div>', unsafe_allow_html=True)
    if not rs["enabled"]:
        st.warning("रेफ़रल प्रोग्राम अभी एडमिन द्वारा बंद है।")
    elif not user:
        if st.button("🔵 Continue with Google", key="ref_g_login", type="primary", use_container_width=True):
            trigger_google_login()
    else:
        my_code = str(rget(user, "referral_code", "") or "")
        share_link = f"?ref={my_code}"
        with db_session() as c:
            tot_refs = int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users WHERE referred_by=?", (int(user["id"]),)).fetchone()["cnt"])
            tot_comm = int(c.execute("SELECT COALESCE(SUM(referral_commission),0) AS s FROM orders WHERE referrer_id=? AND referral_rewarded=1", (int(user["id"]),)).fetchone()["s"])
        st.markdown(f'<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">🎟️ आपका कोड</div><div class="sm-kpi-val" style="color:#F5B942;">{html.escape(my_code)}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">👥 जुड़े दोस्त</div><div class="sm-kpi-val">{tot_refs}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">💰 एजेंट कमाई</div><div class="sm-kpi-val" style="color:#10B981;">₹{tot_comm}</div></div></div>', unsafe_allow_html=True)
        st.markdown("#### 🔗 आपका शेयर लिंक (ऐप URL के आगे जोड़ें)")
        st.code(share_link, language=None)
        st.info(
            f"**एंटी-फ़्रॉड व छूट नियम:**\n"
            f"1. आपके रेफ़रल से जुड़ने वाले नए यूज़र को **केवल शुरुआती {rs['max_deals']} खरीदारी** पर **{rs['discount_pct']}% छूट** मिलेगी।\n"
            f"2. छूट व कमीशन कम से कम **₹{rs['min_order']}** के ऑर्डर पर ही लागू होगा (कोई दूसरा प्रोमो कोड एक साथ नहीं लगेगा)।\n"
            f"3. ऑर्डर **Approve** होने पर ही **{rs['comm_pct']}% एजेंट कमीशन** वॉलेट में जुड़ेगा (रिजेक्ट/रिफंड पर नहीं)।\n"
            f"4. समान मोबाइल, ईमेल या UPI ID से खुद को रेफ़र करना सख्त वर्जित है।"
        )
        if not rget(user, "referred_by", None):
            with st.form("apply_ref_f"):
                in_rc = st.text_input("दोस्त का रेफ़रल कोड डालें (पहली डील से पहले):", placeholder="SM12A3B")
                if st.form_submit_button("✅ रेफ़रल कोड लागू करें", type="primary"):
                    ok_a, msg_a = apply_referral_code_to_user(int(user["id"]), in_rc)
                    if ok_a:
                        st.success(msg_a)
                        st.rerun()
                    else:
                        st.error(msg_a)
        else:
            st.success(f"✅ आप रेफ़रल से जुड़े हैं! उपयोग की गई डील्स: **{int(rget(user, 'referral_deals_used', 0) or 0)} / {rs['max_deals']}**")

elif cur_pg == "follow":
    st.markdown(f'<div class="sm-logo-banner">{svg_img_tag("follow", 52)}<div><div style="font-size:1.25rem;font-weight:900;color:#F5B942;">📣 Follow Us / हमसे जुड़ें</div><div style="font-size:0.8rem;color:#E2E8F0;">Telegram, Instagram और Facebook से जुड़ें</div></div></div>', unsafe_allow_html=True)
    tg_u, ig_u, fb_u = get_set("social_telegram", ""), get_set("social_instagram", ""), get_set("social_facebook", "")
    st.markdown(render_glossy_social_html(tg_u, ig_u, fb_u), unsafe_allow_html=True)
    if not any((tg_u, ig_u, fb_u)):
        st.info("एडमिन पैनल के Settings से Telegram, Instagram और Facebook लिंक जोड़े जा सकते हैं।")

elif cur_pg == "admin" and show_admin_tab:
    cleanup_old_refunded_orders(force=True)
    st.markdown("## 🛡️ Admin Control Panel")
    if not st.session_state.is_admin:
        sh = get_set("admin_pass_hash", "")
        with st.form("adm_l"):
            ap = st.text_input("Admin Password" + (" (पहली बार नया सेट करें)" if not sh else ""), type="password")
            if st.form_submit_button("🔐 Admin Login", type="primary"):
                if not sh and len(ap.strip()) >= 6:
                    set_set("admin_pass_hash", hash_pwd(ap))
                    st.session_state.is_admin = True
                    st.session_state._adm_logged_out = False
                    set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7)
                    st.rerun()
                elif sh and verify_pwd(ap, sh):
                    st.session_state.is_admin = True
                    st.session_state._adm_logged_out = False
                    set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7)
                    st.rerun()
                else:
                    st.error("❌ गलत पासवर्ड (≥6 अक्षर)।")
    else:
        if st.button("🚪 Admin Logout", key="adm_logout_btn"):
            st.session_state.is_admin = False
            st.session_state._adm_logged_out = True
            remove_cookie_val("sm_adm")
            st.rerun()
        sync_orders_to_proof_archive()
        at1, at2, at3, at4, at5, at6, at7 = st.tabs(["🔔 Orders & Sub", "📝 Pending", "📚 Live Books", "💸 Withdrawals", "📊 कमीशन", "🗂️ सबूत", "⚙️ Settings"])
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
            for so in psub:
                with st.container(border=True):
                    c1, c2 = st.columns([3, 1.2])
                    c1.write(f"**Sub #{so['id']}** (₹{so['amount']}) | {so['user_name']} (`{so['user_whatsapp']}`) | UTR: `{so['utr_number']}`")
                    if str(rget(so, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ स्क्रीनशॉट"):
                            st.image(so["screenshot_b64"], width=220)
                    if c2.button("✅ Activate", key=f"asub_{so['id']}", type="primary"):
                        with db_session() as c:
                            if c.execute("UPDATE subscription_orders SET status='approved', approved_at=? WHERE id=? AND status='pending'", (now_str(), int(so["id"]))).rowcount == 1:
                                activate_user_subscription(c, int(so["user_id"]), int(so["days"] or 30))
                        st.rerun()
                    if c2.button("❌ Reject", key=f"rsub_{so['id']}"):
                        with db_session() as c:
                            c.execute("UPDATE subscription_orders SET status='rejected' WHERE id=?", (int(so["id"]),))
                        st.rerun()

            st.write("---")
            st.markdown("### 🛒 Pending Orders")
            for o in po:
                with st.container(border=True):
                    c1, c2, c3 = st.columns([2.6, 1, 1])
                    ref_disp = str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
                    c1.write(f"**#{o['id']} {o['script_title']}** (₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | UTR: `{o['utr_number']}` | Ref: `{ref_disp}`")
                    if str(rget(o, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ पेमेंट स्क्रीनशॉट"):
                            st.image(o["screenshot_b64"], width=240)
                    if c2.button("✅ Approve", key=f"ao_{o['id']}", type="primary", use_container_width=True):
                        approve_order_db(int(o["id"]))
                        st.rerun()
                    if c3.button("❌ Reject", key=f"ro_{o['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=?", (int(o["id"]),))
                            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(o["id"]),)).fetchone(), note="Rejected")
                        st.rerun()

            st.write("---")
            st.markdown("### 🔄 रिजेक्टेड ऑर्डर्स व रिफंड")
            for ro in rej_orders:
                roid = int(ro["id"])
                amt_r = int(rget(ro, "amount", 0) or 0)
                bname_r = str(rget(ro, "buyer_name", "") or "Buyer")
                ref_raw = str(rget(ro, "refund_phone", "") or rget(ro, "buyer_whatsapp", "") or "").strip()
                rst = str(rget(ro, "refund_status", "pending_refund") or "pending_refund").lower()
                pa_val = ref_raw if "@" in ref_raw else f"{clean_phone(ref_raw) or ref_raw}@ybl"
                upi_refund_url = f"upi://pay?pa={urllib.parse.quote(pa_val)}&pn={urllib.parse.quote(bname_r)}&am={amt_r}&cu=INR"
                with st.container(border=True):
                    st.markdown(f"**#{roid} — {ro['script_title']}** | **{html.escape(bname_r)}** | **₹{amt_r}** | UTR: `{ro['utr_number']}`")
                    st.code(ref_raw or "-", language=None)
                    rc1, rc2 = st.columns(2)
                    rc1.markdown(f'<a href="{html.escape(upi_refund_url, quote=True)}" style="display:block;width:100%;text-align:center;background:#E11D48;color:#FFFFFF;font-weight:800;font-size:0.86rem;padding:0.52rem 0.6rem;border-radius:8px;text-decoration:none;border:1.5px solid #F5B942;">📲 PhonePe से ₹{amt_r} रिफंड भेजें</a>', unsafe_allow_html=True)
                    if rst == "refunded":
                        rc2.success(f"✅ Refunded ({rget(ro, 'refunded_at', '') or 'Done'})")
                    elif rc2.button("✅ Mark as Refunded", key=f"mark_ref_{roid}", type="primary", use_container_width=True):
                        ref_ts = datetime.now(APP_IST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                        with db_session() as c:
                            c.execute("UPDATE orders SET refund_status='refunded', refunded_at=? WHERE id=?", (ref_ts, roid))
                            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (roid,)).fetchone(), note=f"Refunded to {ref_raw}")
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
                            r_drop = st.selectbox("कारण*", REJECT_REASONS, key=f"rdrop_{sid_p}")
                            r_msg = st.text_input("मैसेज", key=f"rmsg_{sid_p}")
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
            for w in pwd_reqs:
                wid = int(w["id"])
                with st.container(border=True):
                    st.write(f"**#{wid} ₹{w['amount']}** — **{rget(w, 'full_name', '') or w['user_name']}** (`{w['user_whatsapp']}`) | UPI: `{w['upi_id']}`")
                    st.caption(f"📍 पता: {rget(w, 'address_village', '-')}, {rget(w, 'address_city', '-')}, {rget(w, 'address_district', '-')}, {rget(w, 'address_state', '-')} - {rget(w, 'pincode', '-')}")
                    wb1, wb2 = st.columns(2)
                    if wb1.button("✅ Approve / Paid", key=f"wd_ok_{wid}", type="primary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE sm_withdrawals SET status='Approved / Paid', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                        st.rerun()
                    if wb2.button("❌ Reject (रिफंड)", key=f"wd_rej_{wid}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid)).rowcount == 1:
                                c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(w["amount"]), int(w["user_id"])))
                                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(w["user_id"]), int(w["amount"]), f"Withdrawal Rejected Refund (#{wid})", now_str()))
                        st.rerun()
            for tp in ptop:
                c1, c2 = st.columns([3, 1.2])
                c1.write(f"**#{tp['id']} TOPUP** ₹{tp['amount']} | {tp['user_name']} | UTR: `{tp['upi_or_utr']}`")
                if str(rget(tp, "screenshot_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ स्क्रीनशॉट"):
                        st.image(tp["screenshot_b64"], width=220)
                if c2.button("✅ Approve", key=f"aw_{tp['id']}", type="primary"):
                    with db_session() as c:
                        if c.execute("UPDATE wallet_requests SET status='approved' WHERE id=? AND status='pending'", (int(tp["id"]),)).rowcount == 1:
                            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(tp["amount"]), int(tp["user_id"])))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(tp["user_id"]), int(tp["amount"]), f"Wallet Top-up #{tp['id']}", now_str()))
                    st.rerun()

        with at5:
            tot_sales = sum(int(o["amount"] or 0) for o in ao_all)
            tot_adm = sum(int(o["admin_cut"] or o["commission_amount"] or 0) for o in ao_all)
            tot_sel = sum(int(o["seller_earning"] or 0) for o in ao_all)
            st.markdown(f'<div class="sm-kpi-grid"><div class="sm-kpi-card"><div class="sm-kpi-lbl">📦 कुल बिक्री</div><div class="sm-kpi-val">₹{tot_sales}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ एडमिन</div><div class="sm-kpi-val" style="color:#F5B942;">₹{tot_adm}</div></div><div class="sm-kpi-card"><div class="sm-kpi-lbl">✍️ लेखक</div><div class="sm-kpi-val" style="color:#10B981;">₹{tot_sel}</div></div></div>', unsafe_allow_html=True)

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
                st.markdown("#### 💳 भुगतान व KDP सेटिंग्स")
                nu = st.text_input("Admin UPI*", ADM_UPI)
                sc1, sc2 = st.columns(2)
                nsub_p = sc1.number_input("Subscription Price (₹/माह)*", 10, 10000, int(SUB_PRICE), 10)
                npage_r = sc2.number_input("Per-Page Rate (₹/3-min)*", 0.05, 50.0, float(PER_PAGE_RATE), 0.05, format="%.2f")
                nc = st.number_input("Direct Sale Commission %", 0, 50, SAVED_COMM_RATE)
                rk, rs_sec = st.text_input("Razorpay Key ID", RZP_ID), st.text_input("Razorpay Key Secret", "", type="password")

                st.write("---")
                st.markdown("#### 🎁 रेफ़रल व डिस्काउंट नियंत्रण (बिना कोडिंग के बदलें)")
                ref_on = st.checkbox("रेफ़रल प्रोग्राम चालू रखें (Enable Referral)", value=rs_cur["enabled"])
                rc1, rc2 = st.columns(2)
                n_ref_disc = rc1.number_input("डिस्काउंट % (जैसे 20%)", 0, 80, int(rs_cur["discount_pct"]), 5)
                n_ref_deals = rc2.number_input("शुरुआती डील्स की संख्या (जैसे 2)", 0, 20, int(rs_cur["max_deals"]), 1)
                rc3, rc4 = st.columns(2)
                n_ref_min = rc3.number_input("न्यूनतम ऑर्डर सीमा (₹)", 1, 10000, int(rs_cur["min_order"]), 10)
                n_ref_comm = rc4.number_input("एजेंट कमीशन % (जैसे 10%)", 0, 50, int(rs_cur["comm_pct"]), 1)

                st.write("---")
                st.markdown("#### 📣 सोशल मीडिया लिंक्स (Follow Us में दिखेंगे)")
                n_tg = st.text_input("Telegram चैनल/ग्रुप लिंक", value=get_set("social_telegram", ""), placeholder="https://t.me/yourchannel")
                n_ig = st.text_input("Instagram अकाउंट लिंक", value=get_set("social_instagram", ""), placeholder="https://instagram.com/yourpage")
                n_fb = st.text_input("Facebook पेज लिंक", value=get_set("social_facebook", ""), placeholder="https://facebook.com/yourpage")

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

# =========================================================
# INSTAGRAM-STYLE FIXED BOTTOM NAVIGATION BAR
# =========================================================
bn1, bn2, bn3 = st.columns([1, 0.8, 1])
bn1.button("🏠 Home", key="bnav_home", on_click=go_page_cb, args=("home",), type=("primary" if cur_pg == "home" else "secondary"), use_container_width=True)
bn2.button("＋", key="bnav_create", on_click=go_page_cb, args=("create",), type="primary", use_container_width=True)
bn3.button("📚 Library", key="bnav_lib", on_click=go_page_cb, args=("library",), type=("primary" if cur_pg in ("library", "profile") else "secondary"), use_container_width=True)