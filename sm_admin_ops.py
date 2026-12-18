import html, urllib.parse
from datetime import datetime
import streamlit as st

from sm_backend import (
    IST_TZ, MIN_WITHDRAW_AMT, REJECT_REASONS, activate_user_subscription,
    approve_order_db, check_copyright_cross_match, clean_phone, clear_script_caches,
    db_session, delete_user_script, generate_monthly_payouts, get_monthly_payout_preview,
    invalidate_user_cache, log_admin_audit, mark_user_payout_hold, now_str,
    reject_order_and_reverse_referral, render_cover, rget, save_order_proof_row,
)

def render_admin_ops_tabs(at1, at2, at3, at4, render_live_edit_form):
    with db_session() as c:
        po = c.execute("SELECT * FROM orders WHERE payment_status='pending' ORDER BY id DESC").fetchall()
        rej_orders = c.execute("SELECT * FROM orders WHERE payment_status='rejected' ORDER BY id DESC").fetchall()
        psub = c.execute("SELECT * FROM subscription_orders WHERE status='pending' ORDER BY id DESC").fetchall()
        pchg = c.execute("SELECT cf.*, u.name AS uname, u.whatsapp AS uph FROM change_fee_orders cf LEFT JOIN sm_users u ON cf.user_id=u.id WHERE cf.status='pending' ORDER BY cf.id DESC").fetchall()
        ps = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='pending' ORDER BY id DESC").fetchall()]
        live_s = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='approved' AND COALESCE(is_sold_out,0)=0 ORDER BY id DESC").fetchall()]
        excl_s = [dict(x) for x in c.execute("SELECT s.*, u.name AS bname, u.email AS bemail FROM scripts s LEFT JOIN sm_users u ON s.exclusive_buyer_id=u.id WHERE COALESCE(s.is_sold_out,0)=1 ORDER BY s.id DESC").fetchall()]
        other_live = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 120").fetchall()
        pwd_reqs = c.execute("SELECT w.*, u.full_name, u.address_village, u.address_city, u.address_district, u.address_state, u.pincode FROM sm_withdrawals w LEFT JOIN sm_users u ON w.user_id=u.id WHERE w.status LIKE 'Pending%' ORDER BY w.id DESC").fetchall()
        ptop = c.execute("SELECT * FROM wallet_requests WHERE status='pending' AND req_type='topup' ORDER BY id DESC").fetchall()
        all_users = [dict(x) for x in c.execute("SELECT id,name,full_name,email,whatsapp,upi_id,wallet_balance,hold_balance,payout_hold_month,kyc_locked,wa_verified,is_verified_creator,is_banned FROM sm_users ORDER BY id DESC LIMIT 200").fetchall()]

    with at1:
        st.markdown("### 👑 Pending Subscriptions")
        if not psub: st.info("कोई पेंडिंग सब्सक्रिप्शन नहीं।")
        for so in psub:
            with st.container(border=True):
                st.write(f"**Sub #{so['id']}** (₹{so['amount']}) | {so['user_name']} (`{so['user_whatsapp']}`) | UTR: `{so['utr_number']}`")
                if str(rget(so, "screenshot_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ स्क्रीनशॉट"): st.image(so["screenshot_b64"], width=220)
                sc1, sc2, sc3 = st.columns(3)
                if sc1.button("✅ Activate", key=f"asub_{so['id']}", type="primary", use_container_width=True):
                    with db_session() as c:
                        if c.execute("UPDATE subscription_orders SET status='approved', approved_at=? WHERE id=? AND status='pending'", (now_str(), int(so["id"]))).rowcount == 1:
                            activate_user_subscription(c, int(so["user_id"]), int(so["days"] or 30))
                            log_admin_audit(c, "SUB_APPROVE", f"Sub #{so['id']}", f"User #{so['user_id']}")
                    st.rerun()
                if sc2.button("❌ Reject", key=f"rsub_{so['id']}", type="secondary", use_container_width=True):
                    with db_session() as c: c.execute("UPDATE subscription_orders SET status='rejected' WHERE id=?", (int(so["id"]),))
                    st.rerun()
                if sc3.button("🗑️ Delete", key=f"dsub_{so['id']}", type="secondary", use_container_width=True):
                    with db_session() as c:
                        c.execute("DELETE FROM subscription_orders WHERE id=?", (int(so["id"]),))
                        log_admin_audit(c, "SUB_DELETE", f"Sub #{so['id']}", "Deleted")
                    st.rerun()

        if pchg:
            st.write("---"); st.markdown("### 🔓 Pending ₹100 Mobile/UPI Change Fees")
            for cf in pchg:
                with st.container(border=True):
                    st.write(f"**Fee #{cf['id']}** (₹{cf['amount']}) | {cf['uname']} (`{cf['uph']}`) | UTR: `{cf['utr_number']}`")
                    if str(rget(cf, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ स्क्रीनशॉट"): st.image(cf["screenshot_b64"], width=220)
                    fc1, fc2, fc3 = st.columns(3)
                    if fc1.button("✅ Unlock Edit", key=f"acf_{cf['id']}", type="primary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE change_fee_orders SET status='approved' WHERE id=? AND status='pending'", (int(cf["id"]),)).rowcount == 1:
                                c.execute("UPDATE sm_users SET kyc_edit_unlocked=1 WHERE id=?", (int(cf["user_id"]),))
                                log_admin_audit(c, "CHANGE_FEE_OK", f"User #{cf['user_id']}", f"Fee #{cf['id']}")
                        invalidate_user_cache(); st.rerun()
                    if fc2.button("❌ Reject", key=f"rcf_{cf['id']}", type="secondary", use_container_width=True):
                        with db_session() as c: c.execute("UPDATE change_fee_orders SET status='rejected' WHERE id=?", (int(cf["id"]),))
                        st.rerun()
                    if fc3.button("🗑️ Delete", key=f"dcf_{cf['id']}", type="secondary", use_container_width=True):
                        with db_session() as c: c.execute("DELETE FROM change_fee_orders WHERE id=?", (int(cf["id"]),))
                        st.rerun()

        st.write("---"); st.markdown("### 🛒 Pending Orders")
        if not po: st.info("कोई पेंडिंग ऑर्डर नहीं।")
        for o in po:
            with st.container(border=True):
                lic = "💎 Exclusive" if rget(o, "license_type", "normal") == "exclusive" else "📘 Normal"
                st.write(f"**#{o['id']} {o['script_title']}** ({lic} | ₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | UTR: `{o['utr_number']}`")
                if str(rget(o, "screenshot_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ पेमेंट स्क्रीनशॉट"): st.image(o["screenshot_b64"], width=240)
                oc1, oc2, oc3 = st.columns(3)
                if oc1.button("✅ Approve", key=f"ao_{o['id']}", type="primary", use_container_width=True):
                    approve_order_db(int(o["id"]))
                    with db_session() as c: log_admin_audit(c, "ORDER_APPROVE", f"Order #{o['id']}", f"₹{o['amount']}")
                    st.rerun()
                if oc2.button("❌ Reject", key=f"ro_{o['id']}", type="secondary", use_container_width=True):
                    reject_order_and_reverse_referral(int(o["id"]))
                    with db_session() as c: log_admin_audit(c, "ORDER_REJECT", f"Order #{o['id']}", "Rejected")
                    st.rerun()
                if oc3.button("🗑️ Delete", key=f"do_{o['id']}", type="secondary", use_container_width=True):
                    with db_session() as c:
                        c.execute("DELETE FROM orders WHERE id=?", (int(o["id"]),))
                        c.execute("DELETE FROM order_proof_archive WHERE orig_order_id=?", (int(o["id"]),))
                        log_admin_audit(c, "ORDER_DELETE", f"Order #{o['id']}", "Deleted")
                    st.rerun()

        for ro in rej_orders:
            roid, amt_r = int(ro["id"]), int(rget(ro, "amount", 0) or 0)
            ref_raw = str(rget(ro, "refund_phone", "") or rget(ro, "buyer_whatsapp", "") or "").strip()
            rst = str(rget(ro, "refund_status", "pending_refund") or "pending_refund").lower()
            pa_val = ref_raw if "@" in ref_raw else f"{clean_phone(ref_raw) or ref_raw}@ybl"
            upi_url = f"upi://pay?pa={urllib.parse.quote(pa_val)}&pn={urllib.parse.quote(str(ro['buyer_name']))}&am={amt_r}&cu=INR"
            with st.container(border=True):
                st.write(f"**#{roid} — {ro['script_title']}** | ₹{amt_r} | Ref: `{ref_raw}`")
                rc1, rc2, rc3 = st.columns(3)
                rc1.markdown(f'<a href="{html.escape(upi_url, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.8rem;padding:0.44rem;border-radius:16px;text-decoration:none;">📲 ₹{amt_r} रिफंड</a>', unsafe_allow_html=True)
                if rst == "refunded": rc2.success("✅ Refunded")
                elif rc2.button("✅ Mark Refunded", key=f"mark_ref_{roid}", type="primary", use_container_width=True):
                    ref_ts = datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                    with db_session() as c:
                        c.execute("UPDATE orders SET refund_status='refunded', refunded_at=? WHERE id=?", (ref_ts, roid))
                        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (roid,)).fetchone(), note=f"Refunded to {ref_raw}")
                    st.rerun()
                if rc3.button("🗑️ Delete", key=f"dro_{roid}", type="secondary", use_container_width=True):
                    with db_session() as c: c.execute("DELETE FROM orders WHERE id=?", (roid,))
                    st.rerun()

    with at2:
        if not ps: st.info("कोई पेंडिंग रचना नहीं।")
        for s in ps:
            sid_p = int(s["id"])
            with st.container(border=True):
                ai_lbl = " | 🤖 AI" if int(s.get("is_ai_generated") or 0) == 1 else ""
                t_lbl = " | ⚠️ Tier 4/5 (90/10)" if int(s.get("daily_upload_tier") or 1) >= 4 else ""
                st.write(f"**#{sid_p} {s['title']}** (`{s['item_type']}` | ₹{s['price']}{ai_lbl}{t_lbl}) — {s['author']}")
                _, sim_pct, m_sid, _, warns = check_copyright_cross_match(s["title"], s["preview"], s["full_content"], [r for r in other_live if int(r["id"]) != sid_p])
                st.warning(f"🔍 {sim_pct}% मैच (#{m_sid}) | {' | '.join(warns)}") if (sim_pct >= 35 or warns) else st.success("🔍 ✅ Original")
                render_cover(s)
                st.text_area("कंटेंट:", s["full_content"][:600], height=90, key=f"apv_{sid_p}")
                b1, b2 = st.columns(2)
                if b1.button("✅ Live करें", key=f"as_{sid_p}", type="primary", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid_p,))
                        for fr in c.execute("SELECT follower_id FROM followers WHERE creator_id=?", (int(s["seller_id"]),)).fetchall():
                            c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(fr["follower_id"]), f"🆕 {s['author']} की नई रचना!", f"'{s['title'][:35]}' अब लाइव है।", now_str()))
                        log_admin_audit(c, "SCRIPT_APPROVE", f"Script #{sid_p}", s["title"])
                    clear_script_caches(); st.rerun()
                if b2.button("❌ Reject", key=f"rs_{sid_p}", use_container_width=True):
                    st.session_state.rejecting_sid = sid_p; st.rerun()
                if st.session_state.rejecting_sid == sid_p:
                    with st.form(f"rej_form_{sid_p}"):
                        r_drop, r_msg = st.selectbox("कारण*", REJECT_REASONS, key=f"rdrop_{sid_p}"), st.text_input("मैसेज", key=f"rmsg_{sid_p}")
                        if st.form_submit_button("🚫 रिजेक्ट कन्फर्म करें", type="primary"):
                            with db_session() as c:
                                c.execute("UPDATE scripts SET status='rejected', reject_reason=? WHERE id=?", (r_drop + (f" — {r_msg.strip()}" if r_msg.strip() else ""), sid_p))
                                log_admin_audit(c, "SCRIPT_REJECT", f"Script #{sid_p}", r_drop)
                            clear_script_caches(); st.session_state.rejecting_sid = None; st.rerun()

    with at3:
        st.markdown("### 📚 लाइव रचनाएँ")
        for ls in live_s:
            lsid = int(ls["id"])
            with st.container(border=True):
                lc1, lc2, lc3 = st.columns([2.6, 0.7, 0.7])
                lc1.write(f"**#{lsid} {ls['title']}** (`{ls['item_type']}` | ₹{ls['price']}) — {ls['author']}")
                if lc2.button("✏️ Edit", key=f"adm_led_{lsid}", type="secondary", use_container_width=True):
                    st.session_state.adm_edit_sid = None if st.session_state.adm_edit_sid == lsid else lsid; st.rerun()
                if lc3.button("🗑️ Del", key=f"adm_ldel_{lsid}", type="secondary", use_container_width=True):
                    delete_user_script(lsid, 0, "", str(ls.get("cover_path") or ""), is_admin_override=True); st.rerun()
                if st.session_state.adm_edit_sid == lsid:
                    render_live_edit_form(ls, "aed", "adm_edit_sid", is_admin_mode=True)

        st.write("---"); st.markdown("### 💎 Exclusive Sold Manager (केवल एडमिन नियंत्रण)")
        if not excl_s: st.info("अभी कोई Exclusive Rights स्क्रिप्ट नहीं बिकी है।")
        for es in excl_s:
            esid = int(es["id"])
            with st.container(border=True):
                st.write(f"**#{esid} {es['title']}** | खरीदार: **{es.get('bname') or '-'}** (`{es.get('bemail') or '-'}`) | लेखक: {es['author']}")
                with st.expander("👁️ Exclusive स्क्रिप्ट खोलें"): st.text_area("Content", es["full_content"], height=160, key=f"ex_adm_{esid}")
                if st.button("🗑️ Exclusive हटाएं", key=f"ex_del_{esid}", type="secondary"):
                    delete_user_script(esid, 0, "", str(es.get("cover_path") or ""), is_admin_override=True); st.rerun()

    with at4:
        ready_u, _ = get_monthly_payout_preview()
        tot_pend_rs = sum(int(w["amount"] or 0) for w in pwd_reqs)
        if pwd_reqs: st.warning(f"🔔 **मासिक पेआउट:** **{len(pwd_reqs)} यूज़र्स** का **₹{tot_pend_rs}** भेजने के लिए तैयार है!")
        if ready_u: st.info(f"📅 **1 तारीख कतार:** {len(ready_u)} पूर्ण KYC यूज़र्स (₹{sum(int(u['wallet_balance'] or 0) for u in ready_u)}) तैयार।")
        mc1, mc2 = st.columns(2)
        if mc1.button("📅 1 तारीख पेआउट तैयार करें", key="adm_gen_mpay", type="primary", use_container_width=True):
            cnt_g, amt_g = generate_monthly_payouts(force_run=True)
            st.toast(f"✅ {cnt_g} पेआउट (₹{amt_g}) जोड़े गए!" if cnt_g else "ℹ️ कोई नया योग्य यूज़र नहीं।"); st.rerun()
        if pwd_reqs and mc2.button(f"✅ सभी {len(pwd_reqs)} Paid मार्क करें", key="adm_app_all_mpay", type="secondary", use_container_width=True):
            with db_session() as c:
                c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE status LIKE 'Pending%'", (now_str(),))
                log_admin_audit(c, "PAYOUT_APPROVE_ALL", f"{len(pwd_reqs)} payouts", f"₹{tot_pend_rs}")
            st.rerun()

        for w in pwd_reqs:
            wid, amt_w = int(w["id"]), int(w["amount"] or 0)
            pay_uri = f"upi://pay?pa={urllib.parse.quote(str(w['upi_id']))}&pn={urllib.parse.quote(str(rget(w, 'full_name', '') or w['user_name']))}&am={amt_w}&cu=INR"
            with st.container(border=True):
                st.write(f"**#{wid} ₹{amt_w}** — **{rget(w, 'full_name', '') or w['user_name']}** (`{w['user_whatsapp']}`) | UPI: `{w['upi_id']}`")
                st.caption(f"📍 {rget(w, 'address_village', '-')}, {rget(w, 'address_city', '-')}, {rget(w, 'address_district', '-')}, {rget(w, 'address_state', '-')} - {rget(w, 'pincode', '-')}")
                wb1, wb2, wb3 = st.columns(3)
                wb1.markdown(f'<a href="{html.escape(pay_uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;font-weight:700;font-size:0.8rem;padding:0.42rem;border-radius:16px;text-decoration:none;">📲 UPI भेजें</a>', unsafe_allow_html=True)
                if wb2.button("✅ Paid", key=f"wd_ok_{wid}", type="primary", use_container_width=True):
                    with db_session() as c: c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                    st.rerun()
                if wb3.button("❌ Reject", key=f"wd_rej_{wid}", type="secondary", use_container_width=True):
                    with db_session() as c:
                        if c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid)).rowcount == 1:
                            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (amt_w, int(w["user_id"])))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(w["user_id"]), amt_w, f"Payout Refund (#{wid})", now_str()))
                    invalidate_user_cache(); st.rerun()

        st.write("---"); st.markdown("### 👤 यूज़र KYC रीसेट (बिना ₹100 शुल्क), Hold/जब्ती व Verified")
        uq = st.text_input("यूज़र खोजें (नाम, ईमेल, मोबाइल या ID)", key="adm_u_srch").strip().lower()
        for u in all_users:
            if uq and not any(uq in str(u.get(f, "")).lower() for f in ("id", "name", "full_name", "email", "whatsapp", "upi_id")): continue
            uid = int(u["id"])
            with st.container(border=True):
                st.write(f"**#{uid} {u['name']}** | +91`{u['whatsapp']}` | UPI: `{u['upi_id'] or '-'}` | Bal: ₹{u['wallet_balance']} | Hold: `{u['payout_hold_month'] or 'No'}`")
                uc1, uc2, uc3, uc4 = st.columns(4)
                if uc1.button("🔓 Free KYC Reset", key=f"fkyc_{uid}", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET kyc_locked=0, kyc_edit_unlocked=1, wa_verified=0 WHERE id=?", (uid,))
                        log_admin_audit(c, "FREE_KYC_RESET", f"User #{uid}", "Admin reset KYC")
                    invalidate_user_cache(); st.rerun()
                if uc2.button("⛔ Hold & Forfeit", key=f"hld_{uid}", use_container_width=True):
                    mark_user_payout_hold(uid, "गलत मोबाइल या UPI ID"); st.rerun()
                if uc3.button("✓ Unverify" if int(u.get("is_verified_creator") or 0) == 1 else "✓ Verify", key=f"ver_{uid}", use_container_width=True):
                    nv = 0 if int(u.get("is_verified_creator") or 0) == 1 else 1
                    with db_session() as c: c.execute("UPDATE sm_users SET is_verified_creator=? WHERE id=?", (nv, uid))
                    clear_script_caches(); st.rerun()
                if uc4.button("Unban" if int(u.get("is_banned") or 0) == 1 else "🚫 Ban", key=f"ban_{uid}", use_container_width=True):
                    nb = 0 if int(u.get("is_banned") or 0) == 1 else 1
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET is_banned=? WHERE id=?", (nb, uid))
                        log_admin_audit(c, "USER_BAN", f"User #{uid}", f"banned={nb}")
                    st.rerun()

        for tp in ptop:
            with st.container(border=True):
                st.write(f"**#{tp['id']} TOPUP** ₹{tp['amount']} | {tp['user_name']} | UTR: `{tp['upi_or_utr']}`")
                if str(rget(tp, "screenshot_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ स्क्रीनशॉट"): st.image(tp["screenshot_b64"], width=220)
                tc1, tc2 = st.columns(2)
                if tc1.button("✅ Approve", key=f"aw_{tp['id']}", type="primary", use_container_width=True):
                    with db_session() as c:
                        if c.execute("UPDATE wallet_requests SET status='approved' WHERE id=? AND status='pending'", (int(tp["id"]),)).rowcount == 1:
                            c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+? WHERE id=?", (int(tp["amount"]), int(tp["user_id"])))
                            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(tp["user_id"]), int(tp["amount"]), f"Top-up #{tp['id']}", now_str()))
                    invalidate_user_cache(); st.rerun()
                if tc2.button("🗑️ Delete", key=f"dw_{tp['id']}", type="secondary", use_container_width=True):
                    with db_session() as c: c.execute("DELETE FROM wallet_requests WHERE id=?", (int(tp["id"]),))
                    st.rerun()