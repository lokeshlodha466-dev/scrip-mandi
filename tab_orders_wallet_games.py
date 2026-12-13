import secrets, urllib.parse
import streamlit as st
from db_backend import (
    approve_order, calc_cart_totals, clean_phone, credit_wallet, db_session, get_set,
    is_unique_err, now_str, pay_from_wallet, process_cart_order_batch, redeem_promo_code,
    request_atomic_withdrawal, rzp_create_link, rzp_creds, rzp_fetch_link, tg_alert,
    today_str, upi_qr, validate_pan, validate_utr,
)
from ui_theme import render_live_tracker


def render_orders_wallet_and_games(runtime_secrets: dict, stretch_kw: dict):
    t_chk, t_wal, t_gam, t_ff = st.tabs(["🛒 Cart & Pay", "👛 Passbook & KYC", "🎰 1Win & Top10", "🔥 FF/GTA6 & Redeem"])

    bid, sid_sel = st.session_state.get("buyer_id"), st.session_state.get("seller_id")
    buyer = seller = None
    with db_session() as c:
        if bid: buyer = c.execute("SELECT * FROM buyers WHERE id=?", (bid,)).fetchone()
        if sid_sel: seller = c.execute("SELECT * FROM sellers WHERE id=?", (sid_sel,)).fetchone()

    with t_chk:
        cart_ids = st.session_state.get("cart", [])
        addons = st.session_state.setdefault("cart_addons", set())
        r_ctx = st.session_state.get("resell_ctx") or {}
        if not cart_ids:
            st.info("🛒 आपका कार्ट खाली है। Home स्टोर से स्क्रिप्ट्स जोड़ें।")
        else:
            with db_session() as c:
                ph = ",".join("?" for _ in cart_ids)
                c_items = c.execute(f"SELECT * FROM scripts WHERE id IN ({ph})", tuple(cart_ids)).fetchall()
            cpn = st.text_input("🎟️ क्रिएटर कूपन कोड (केवल उसी क्रिएटर के आइटम्स पर लागू):")
            res_id = r_ctx.get("resell_id")
            res_m = int(r_ctx.get("margin", 0)) if (res_id and r_ctx.get("script_id") in cart_ids) else 0
            tot, breakdown = calc_cart_totals(c_items, cpn, addons, res_id, res_m)

            for bd in breakdown:
                ci = bd["item"]
                c1, c2 = st.columns([4, 1])
                add_lbl = " + ₹49 Hook Add-on" if bd["has_addon"] else ""
                c1.write(f"• **{ci['title']}**{add_lbl} — **₹{bd['item_tot']}**")
                if c2.button("❌", key=f"wrm_{ci['id']}"):
                    st.session_state.cart.remove(ci["id"]); addons.discard(ci["id"]); st.rerun()
            st.markdown(f"### कुल देय राशि: **₹{tot}**")

            if buyer:
                if st.button(f"👛 Pay from Wallet (बैलेंस: ₹{buyer['wallet_balance']})", type="primary", **stretch_kw):
                    ok, msg = pay_from_wallet(buyer["id"], c_items, cpn, st.session_state.get("ref_code", ""), res_id, res_m, addons)
                    if ok:
                        for x in c_items: st.session_state.unlocked[x["id"]] = buyer["name"]
                        st.session_state.cart = []; st.session_state.cart_addons = set(); st.session_state.resell_ctx = {}
                        st.balloons(); st.toast("🔊 पेमेंट प्राप्त! अनलॉक सफल!"); st.success(msg)
                    else:
                        st.error(msg)

            rkid, rksec = rzp_creds(runtime_secrets)
            if rkid and rksec:
                st.markdown("#### 💳 ऑनलाइन पेमेंट (Razorpay Instant Unlock)")
                with st.form("cart_rzp_form"):
                    r_bn = st.text_input("आपका नाम*", value=(buyer["name"] if buyer else ""))
                    r_bw = st.text_input("10 अंकों का WhatsApp*", value=(buyer["whatsapp"] if buyer else ""))
                    r_bm = st.text_input("ईमेल (वैकल्पिक)", value=(buyer["email"] if buyer else ""))
                    if st.form_submit_button(f"💳 Pay Online (Razorpay ₹{tot})", type="primary"):
                        cw = clean_phone(r_bw)
                        if not (r_bn.strip() and len(cw) == 10):
                            st.error("⚠️ कृपया सही नाम और 10 अंकों का WhatsApp नंबर डालें।")
                        else:
                            temp_utr = f"RZP-{secrets.token_hex(5).upper()}"
                            b_id_str, _ = process_cart_order_batch(
                                c_items, r_bn.strip(), cw, r_bm.strip(), "razorpay", temp_utr,
                                bid=bid, coupon_code=cpn, aff_code=st.session_state.get("ref_code", ""),
                                resell_id=res_id, resell_margin=res_m, addon_ids=addons,
                            )
                            ok_l, ld = rzp_create_link(tot, f"Script Mandi {b_id_str}", r_bn.strip(), cw, r_bm.strip(), b_id_str, get_set("app_base_url", ""), runtime_secrets)
                            if ok_l and ld.get("short_url"):
                                with db_session() as c:
                                    c.execute("UPDATE orders SET gateway_order_id=? WHERE cart_batch_id=?", (ld["id"], b_id_str))
                                st.session_state["rzp_cart_wait"] = (b_id_str, ld["id"], ld["short_url"], r_bn.strip(), cw)
                            else:
                                st.error(f"❌ Razorpay त्रुटि: {ld.get('error')}")
                if st.session_state.get("rzp_cart_wait"):
                    wb_id, wpl, wurl, wbn, wbw = st.session_state["rzp_cart_wait"]
                    st.link_button("🔗 Pay Now on Razorpay", wurl, type="primary", **stretch_kw)
                    if st.button("🔄 Verify Razorpay Payment", key="chk_rzp_batch", **stretch_kw):
                        okf, fd = rzp_fetch_link(wpl, runtime_secrets)
                        if okf and fd.get("status") == "paid":
                            pid = (fd.get("payments") or [{}])[0].get("payment_id") or wpl
                            with db_session() as c:
                                b_ords = c.execute("SELECT id,script_id FROM orders WHERE cart_batch_id=?", (wb_id,)).fetchall()
                            for idx, bo in enumerate(b_ords, 1):
                                u_final = pid if len(b_ords) == 1 else f"{pid}-{idx}"
                                approve_order(bo["id"], pid, u_final)
                                st.session_state.unlocked[bo["script_id"]] = wbn
                            st.session_state.v_phone = wbw; st.session_state.cart = []; st.session_state.cart_addons = set()
                            st.session_state.resell_ctx = {}; st.session_state.pop("rzp_cart_wait", None)
                            st.balloons(); st.success("🎉 Razorpay पेमेंट सफल! सभी आइटम अनलॉक हो गए!"); st.rerun()
                        else:
                            st.warning(f"स्टेटस: {fd.get('status', 'pending')}")
            else:
                st.caption("ℹ️ Razorpay ऑनलाइन पेमेंट चालू करने के लिए Admin -> System में API Keys सेट करें।")

            adm_upi = get_set("admin_upi", "scriptmandi@upi")
            qrb, _ = upi_qr(adm_upi, tot, f"SM_Cart_{len(c_items)}")
            if qrb: st.image(qrb, width=170)
            u_enc = urllib.parse.quote(f"pa={adm_upi}&pn=ScriptMandi&am={tot}&cu=INR")
            d1, d2, d3 = st.columns(3)
            d1.link_button("PhonePe", f"phonepe://pay?{u_enc}", **stretch_kw)
            d2.link_button("Paytm", f"paytmmp://pay?{u_enc}", **stretch_kw)
            d3.link_button("GPay", f"tez://upi/pay?{u_enc}", **stretch_kw)

            with st.form("cart_upi_submit", clear_on_submit=True):
                bn = st.text_input("नाम*", value=(buyer["name"] if buyer else ""))
                bw = st.text_input("10 अंकों का WhatsApp*", value=(buyer["whatsapp"] if buyer else ""))
                bu = st.text_input("12 अंकों का UTR*")
                if st.form_submit_button("✅ मल्टी-आइटम UPI ऑर्डर सबमिट करें", type="primary"):
                    cw = clean_phone(bw); oku, ures = validate_utr(bu)
                    if not (bn.strip() and len(cw) == 10 and oku):
                        st.error(ures if not oku else "⚠️ सही नाम व 10 अंकों का नंबर डालें।")
                    else:
                        try:
                            b_id_str, oids = process_cart_order_batch(c_items, bn.strip(), cw, "", "upi_manual", ures, bid=bid, coupon_code=cpn, aff_code=st.session_state.get("ref_code", ""), resell_id=res_id, resell_margin=res_m, addon_ids=addons)
                            st.session_state.cart = []; st.session_state.cart_addons = set(); st.session_state.resell_ctx = {}
                            tg_alert(f"🛒 Cart Batch {b_id_str} ({len(oids)} items) ₹{tot} UTR:{ures}")
                            st.success(f"🎉 बैच `{b_id_str}` ({len(oids)} ऑर्डर्स) सबमिट! अप्रूव होते ही सभी अनलॉक होंगे।")
                        except Exception as exc:
                            st.error("❌ यह UTR पहले ही उपयोग हो चुका है।" if is_unique_err(exc) else f"❌ त्रुटि: {exc}")

        if buyer:
            gstin = get_set("company_gstin", "").strip()
            with db_session() as c: my_o = c.execute("SELECT * FROM orders WHERE buyer_id=? ORDER BY id DESC LIMIT 10", (buyer["id"],)).fetchall()
            for o in my_o:
                render_live_tracker(2 if o["payment_status"] == "approved" else 0, (f"Order #{o['id']} {o['payment_status']}", "Approved", "Unlocked"))
                if o["payment_status"] == "approved":
                    hdr = f"TAX INVOICE (GSTIN: {gstin})" if gstin else "Digital Order Receipt (Script Mandi (स्क्रिप्ट मंडी))"
                    inv = f"{hdr}\nReceipt: SM-REC-{o['id']}\nBuyer: {o['buyer_name']}\nItem: {o['script_title']}\nAmount: INR {o['amount']}\nUTR: {o['utr_number']}\nDate: {o['approved_at']}"
                    st.download_button(f"🧾 Receipt #{o['id']}", inv, f"Receipt_{o['id']}.txt", key=f"inv_{o['id']}")

    with t_wal:
        if not (buyer or seller): st.warning("कृपया Menu से लॉगिन करें।")
        else:
            role, u = ("buyer", buyer) if buyer else ("seller", seller)
            st.metric("💰 वॉलेट बैलेंस", f"₹{u['wallet_balance']}", f"🪙 {u['super_coins']} SuperCoins")
            st.code(f"2-Level Affiliate (L1 10% + L2 3%): https://scriptmandi.in/?ref={u['affiliate_code']}")

            with db_session() as c:
                txs = c.execute("SELECT * FROM wallet_transactions WHERE user_role=? AND user_id=? ORDER BY id DESC LIMIT 20", (role, u["id"])).fetchall()
                kyc = c.execute("SELECT * FROM users_kyc WHERE user_role=? AND user_id=? ORDER BY id DESC LIMIT 1", (role, u["id"])).fetchone()
                prs = c.execute("SELECT * FROM payout_requests WHERE user_role=? AND seller_id=? ORDER BY id DESC LIMIT 5", (role, u["id"])).fetchall()
            if txs: st.dataframe([{"प्रकार": x["tx_type"], "₹": x["amount"], "Coins": x["coins"], "विवरण": x["description"], "समय": x["created_at"]} for x in txs], hide_index=True, **stretch_kw)

            kyc_stat = kyc["status"] if kyc else "not_submitted"
            st.info(f"🪪 **KYC स्टेटस:** `{kyc_stat.upper()}`")
            with st.form("kyc_sub_f", clear_on_submit=True):
                st.markdown("#### 1️⃣ KYC सबमिट करें (Admin वेरिफिकेशन आवश्यक)")
                pan = st.text_input("PAN नंबर (जैसे: ABCDE1234F)*", value=(kyc["pan_number"] if kyc else ""))
                k_upi = st.text_input("UPI ID*", value=(kyc["upi_id"] if kyc else (u["upi_id"] if role == "seller" else "")))
                if st.form_submit_button("💾 KYC वेरिफिकेशन के लिए भेजें"):
                    if not validate_pan(pan) or not k_upi.strip():
                        st.error("⚠️ कृपया वैध PAN फॉर्मेट (ABCDE1234F) और UPI ID डालें।")
                    else:
                        with db_session() as c: c.execute("INSERT INTO users_kyc (user_role,user_id,pan_number,upi_id,status,created_at) VALUES (?,?,?,?,'pending',?)", (role, u["id"], pan.strip().upper(), k_upi.strip(), now_str()))
                        st.success("✅ KYC पेंडिंग में दर्ज! Admin अप्रूवल के बाद विड्रॉल चालू होगा।"); st.rerun()

            with st.form("wd_req_f"):
                st.markdown("#### 2️⃣ Zero-Fee Instant UPI Withdrawal")
                w_upi = st.text_input("Verified UPI ID*", value=(kyc["upi_id"] if kyc else ""))
                if st.form_submit_button(f"💸 ₹{u['wallet_balance']} विड्रॉल रिक्वेस्ट भेजें", type="primary"):
                    ok, msg = request_atomic_withdrawal(role, u["id"], w_upi)
                    st.success(msg) if ok else st.error(msg)
                    if ok: st.rerun()
            for p in prs: st.caption(f"• Withdrawal #{p['id']}: ₹{p['requested_amount']} — `{p['status'].upper()}` ({p['created_at']})")

    with t_gam:
        st.markdown("#### 🎰 Daily SuperCoins Spin Wheel (1 Spin/Day | Free Coins Only)")
        st.info(get_set("mega_gift_banner", "🎁 Mega Gift Drop: #1 SuperCoins Winner को मिलेगा इनाम!"))
        if buyer or seller:
            role, u = ("buyer", buyer) if buyer else ("seller", seller)
            tbl = "buyers" if role == "buyer" else "sellers"
            td = today_str()
            if st.button("🎡 Daily Spin घुमाएं (10–500 Coins)!", type="primary", **stretch_kw):
                with db_session() as c:
                    cur = c.execute(f"UPDATE {tbl} SET last_spin_date=? WHERE id=? AND last_spin_date!=?", (td, u["id"], td))
                    ok_spin = (cur.rowcount == 1)
                if ok_spin:
                    prize = secrets.choice([10, 20, 30, 50, 100, 150, 250, 500])
                    credit_wallet(role, u["id"], coins=prize, desc="Daily Spin Wheel")
                    st.balloons(); st.success(f"🎉 बधाई! आपने **{prize} SuperCoins** जीते!")
                else:
                    st.warning("⏳ आज का आपका Daily Spin पूरा हो चुका है।")

            pred = st.radio("🎯 Coin Prediction League (1/Day +5 Coins):", ["माइक्रो-ड्रामा", "सस्पेंस ई-बुक", "रील्स हुक्स"], horizontal=True)
            if st.button("प्रेडिक्शन सबमिट (+5 Coins)"):
                with db_session() as c:
                    cur = c.execute(f"UPDATE {tbl} SET last_pred_date=? WHERE id=? AND last_pred_date!=?", (td, u["id"], td))
                    ok_p = (cur.rowcount == 1)
                if ok_p: credit_wallet(role, u["id"], coins=5, desc=f"Prediction: {pred}"); st.success("✅ +5 SuperCoins मिले!")
                else: st.warning("⏳ आज की प्रेडिक्शन पहले ही दर्ज हो चुकी है।")

        if buyer: st.info(f"💳 **Navi BNPL Credit Line:** उपलब्ध ₹{buyer['bnpl_limit'] - buyer['bnpl_used']} / ₹{buyer['bnpl_limit']}")
        st.markdown("#### 🏆 Top 10 SuperCoins Leaderboard (Mega Gift Race)")
        with db_session() as c: top_c = c.execute("SELECT name,super_coins,rank_xp FROM buyers ORDER BY super_coins DESC LIMIT 10").fetchall()
        if top_c: st.dataframe([{"रैंक": f"#{i}", "खरीदार": x["name"], "🪙 SuperCoins": x["super_coins"], "XP": x["rank_xp"]} for i, x in enumerate(top_c, 1)], hide_index=True, **stretch_kw)

    with t_ff:
        if buyer or seller:
            u = buyer or seller; xp = int(u["rank_xp"])
            tier = "🏆 Conqueror / Heroic" if xp >= 1000 else ("🥇 Gold" if xp >= 400 else ("🥈 Silver" if xp >= 150 else "🥉 Bronze"))
            st.metric("🎮 Rank", tier, f"{xp} XP")
        st.progress(0.78, text="🔥 GTA 6 Viral Hype Meter (78% Trending)")

        with st.form("rdm_f", clear_on_submit=True):
            rc = st.text_input("🎁 1-Time Redeem Code डालें (टेस्ट: SCRIPT50, FREEFIRE99):")
            if st.form_submit_button("Redeem करें", type="primary") and (buyer or seller) and rc.strip():
                role, u = ("buyer", buyer) if buyer else ("seller", seller)
                ok, msg = redeem_promo_code(role, u["id"], rc)
                st.success(msg) if ok else st.error(msg)
        with db_session() as c: glds = c.execute("SELECT * FROM guilds ORDER BY points DESC").fetchall()
        for g in glds: st.write(f"⚔️ **Guild:** {g['name']} (Leader: {g['leader_name']}) — **{g['points']} pts**")
# END OF tab_orders_wallet_games.py