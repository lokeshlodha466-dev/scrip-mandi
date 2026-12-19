import html, time, urllib.parse
from datetime import datetime, timedelta
import streamlit as st

from sm_auth import invalidate_user_cache
from sm_books import check_copyright_cross_match, cover_html_tag
from sm_config import IST_TZ, REJECT_REASONS, clean_phone, now_ist, now_str, rget, safe_int
from sm_db import db_session, decompress_content, get_all_sub_plans, log_admin_audit
from sm_fast import safe_delete_confirm
from sm_payments import (
    approve_order_db, approve_subscription_order, reject_order_db,
    reject_subscription_order, safe_clear_caches, save_order_proof_row,
)
from sm_worker import delete_user_script, generate_monthly_payouts, get_monthly_payout_preview, mark_user_payout_hold

def render_admin_ops_tabs(at1, at2, at3, at4, render_live_edit_form):
    with db_session() as c:
        po = c.execute("SELECT * FROM orders WHERE payment_status='pending' ORDER BY id DESC").fetchall()
        psub = c.execute("SELECT * FROM subscription_orders WHERE status='pending' ORDER BY id DESC").fetchall()
        rsub = c.execute("SELECT * FROM subscription_orders WHERE status='rejected' ORDER BY id DESC LIMIT 30").fetchall()
        rej_orders = c.execute("SELECT * FROM orders WHERE payment_status='rejected' ORDER BY id DESC").fetchall()
        pchg = c.execute("SELECT cf.*, u.name AS uname, u.whatsapp AS uph FROM change_fee_orders cf LEFT JOIN sm_users u ON cf.user_id=u.id WHERE cf.status='pending' ORDER BY cf.id DESC").fetchall()
        ps = [dict(x) for x in c.execute("SELECT * FROM scripts WHERE status='pending' ORDER BY id DESC").fetchall()]
        all_books = [dict(x) for x in c.execute("SELECT * FROM scripts ORDER BY id DESC LIMIT 300").fetchall()]
        other_live = c.execute("SELECT id, seller_id, full_content FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 120").fetchall()
        pwd_reqs = c.execute("SELECT w.*, u.full_name, u.address_village, u.address_city, u.address_district, u.address_state, u.pincode FROM sm_withdrawals w LEFT JOIN sm_users u ON w.user_id=u.id WHERE w.status LIKE 'Pending%' ORDER BY w.id DESC").fetchall()
        all_users = [dict(x) for x in c.execute("SELECT id,name,full_name,email,whatsapp,upi_id,pending_payout_paise,hold_balance,payout_hold_month,kyc_locked,wa_verified,is_verified_creator,is_banned,plan_tier,sub_expires_at FROM sm_users ORDER BY id DESC LIMIT 200").fetchall()]

    with at1:
        if psub:
            st.markdown("### 👑 Pending Subscription Orders")
            for so in psub:
                with st.container(border=True):
                    st.write(f"**Sub #{so['id']} — {so['plan_name']}** (₹{safe_int(so['amount'],0):,} | {so['hours']}h) | {so['user_name']} (`{so['user_whatsapp']}`) | UTR: `{so['utr_number']}`")
                    if str(rget(so, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ सब्सक्रिप्शन स्क्रीनशॉट"):
                            st.image(so["screenshot_b64"], width=220)
                    sc1, sc2, sc3 = st.columns(3)
                    if sc1.button("✅ Activate Plan", key=f"asub_{so['id']}", type="primary", use_container_width=True):
                        approve_subscription_order(int(so["id"]))
                        st.rerun()
                    if sc2.button("❌ Reject", key=f"rsub_{so['id']}", type="secondary", use_container_width=True):
                        reject_subscription_order(int(so["id"]))
                        st.rerun()
                    with sc3:
                        if safe_delete_confirm(f"dsub_{so['id']}", "🗑️ Delete", f"Sub #{so['id']} डिलीट करें?"):
                            with db_session() as c:
                                c.execute("DELETE FROM subscription_orders WHERE id=?", (int(so["id"]),))
                            st.rerun()

        if rsub:
            with st.expander(f"🔄 रिजेक्टेड सब्सक्रिप्शन व रिफंड ({len(rsub)})"):
                for rs in rsub:
                    st.write(f"• **Sub #{rs['id']} {rs['plan_name']}** (₹{rs['amount']}) — {rs['user_name']} (`{rs['user_whatsapp']}`) | Refund: `{rget(rs,'refund_status','pending_refund')}`")
                    if str(rget(rs, "refund_status", "pending_refund")).lower() != "refunded":
                        if st.button("✅ Mark Sub Refunded", key=f"mrsub_{rs['id']}"):
                            with db_session() as c:
                                c.execute("UPDATE subscription_orders SET refund_status='refunded' WHERE id=?", (int(rs["id"]),))
                            st.rerun()

        if pchg:
            st.markdown("### 🔓 Pending ₹100 Mobile/UPI Change Fees")
            for cf in pchg:
                with st.container(border=True):
                    st.write(f"**Fee #{cf['id']}** (₹{cf['amount']}) | {cf['uname']} (`{cf['uph']}`) | UTR: `{cf['utr_number']}`")
                    if str(rget(cf, "screenshot_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ स्क्रीनशॉट"):
                            st.image(cf["screenshot_b64"], width=220)
                    fc1, fc2, fc3 = st.columns(3)
                    if fc1.button("✅ Unlock Edit", key=f"acf_{cf['id']}", type="primary", use_container_width=True):
                        with db_session() as c:
                            if c.execute("UPDATE change_fee_orders SET status='approved' WHERE id=? AND status='pending'", (int(cf["id"]),)).rowcount == 1:
                                c.execute("UPDATE sm_users SET kyc_edit_unlocked=1 WHERE id=?", (int(cf["user_id"]),))
                                log_admin_audit(c, "CHANGE_FEE_OK", f"User #{cf['user_id']}", f"Fee #{cf['id']}")
                        invalidate_user_cache()
                        st.rerun()
                    if fc2.button("❌ Reject", key=f"rcf_{cf['id']}", type="secondary", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE change_fee_orders SET status='rejected' WHERE id=?", (int(cf["id"]),))
                        st.rerun()
                    with fc3:
                        if safe_delete_confirm(f"dcf_{cf['id']}", "🗑️ Delete", f"Fee #{cf['id']} डिलीट करें?"):
                            with db_session() as c:
                                c.execute("DELETE FROM change_fee_orders WHERE id=?", (int(cf["id"]),))
                            st.rerun()

        st.markdown("### 🛒 Pending E-book / Bundle Orders")
        if not po:
            st.info("कोई पेंडिंग ऑर्डर नहीं।")
        for o in po:
            with st.container(border=True):
                lic = "💎 Exclusive" if rget(o, "license_type", "standard") == "exclusive" else "📘 Standard"
                st.write(f"**#{o['id']} {o['script_title']}** ({lic} | ₹{o['amount']}) | {o['buyer_name']} (`{o['buyer_whatsapp']}`) | Ref/UTR: `{o['utr_number']}`")
                if str(rget(o, "screenshot_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ पेमेंट स्क्रीनशॉट"):
                        st.image(o["screenshot_b64"], width=240)
                oc1, oc2, oc3 = st.columns(3)
                if oc1.button("✅ Approve", key=f"ao_{o['id']}", type="primary", use_container_width=True):
                    approve_order_db(int(o["id"]))
                    with db_session() as c:
                        log_admin_audit(c, "ORDER_APPROVE", f"Order #{o['id']}", f"₹{o['amount']}")
                    st.rerun()
                if oc2.button("❌ Reject", key=f"ro_{o['id']}", type="secondary", use_container_width=True):
                    reject_order_db(int(o["id"]))
                    with db_session() as c:
                        log_admin_audit(c, "ORDER_REJECT", f"Order #{o['id']}", "Rejected")
                    st.rerun()
                with oc3:
                    if safe_delete_confirm(f"do_{o['id']}", "🗑️ Delete", f"ऑर्डर #{o['id']} डिलीट करें?"):
                        with db_session() as c:
                            c.execute("DELETE FROM orders WHERE id=?", (int(o["id"]),))
                            c.execute("DELETE FROM order_proof_archive WHERE orig_order_id=?", (int(o["id"]),))
                            log_admin_audit(c, "ORDER_DELETE", f"Order #{o['id']}", "Deleted")
                        st.rerun()

        if rej_orders:
            st.write("---")
            st.markdown("### 🔄 रिजेक्टेड ऑर्डर्स व रिफंड")
        for ro in rej_orders:
            roid, amt_r = int(ro["id"]), safe_int(rget(ro, "amount", 0), 0)
            ref_raw = str(rget(ro, "refund_phone", "") or rget(ro, "buyer_whatsapp", "") or "").strip()
            rst = str(rget(ro, "refund_status", "pending_refund") or "pending_refund").lower()
            pa_val = ref_raw if "@" in ref_raw else f"{clean_phone(ref_raw) or ref_raw}@ybl"
            upi_url = f"upi://pay?pa={urllib.parse.quote(pa_val)}&pn={urllib.parse.quote(str(ro['buyer_name']))}&am={amt_r}&cu=INR"
            with st.container(border=True):
                st.write(f"**#{roid} — {ro['script_title']}** | ₹{amt_r} | Ref: `{ref_raw}`")
                rc1, rc2, rc3 = st.columns(3)
                rc1.markdown(f'<a href="{html.escape(upi_url, quote=True)}" style="display:block;width:100%;text-align:center;background:#1A73E8;color:#FFFFFF;font-weight:700;font-size:0.8rem;padding:0.44rem;border-radius:16px;text-decoration:none;">📲 ₹{amt_r} रिफंड</a>', unsafe_allow_html=True)
                if rst == "refunded":
                    rc2.success("✅ Refunded")
                elif rc2.button("✅ Mark Refunded", key=f"mark_ref_{roid}", type="primary", use_container_width=True):
                    ref_ts = datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                    with db_session() as c:
                        c.execute("UPDATE orders SET refund_status='refunded', refunded_at=? WHERE id=?", (ref_ts, roid))
                        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (roid,)).fetchone(), note=f"Refunded to {ref_raw}")
                    st.rerun()
                with rc3:
                    if safe_delete_confirm(f"dro_{roid}", "🗑️ Delete", f"रिजेक्टेड ऑर्डर #{roid} डिलीट करें?"):
                        with db_session() as c:
                            c.execute("DELETE FROM orders WHERE id=?", (roid,))
                        st.rerun()

    with at2:
        st.markdown("### 📝 पेंडिंग पुस्तक अप्रूवल कतार")
        if not ps:
            st.info("कोई पेंडिंग ई-बुक नहीं।")
        for s in ps:
            sid_p = int(s["id"])
            full_dec = decompress_content(s["full_content"])
            with st.container(border=True):
                ai_lbl = " | 🤖 AI" if safe_int(s.get("is_ai_generated"), 0) == 1 else ""
                t_lbl = " | ⚠️ Tier 4/5 (90/10)" if safe_int(s.get("daily_upload_tier"), 1) >= 4 else ""
                st.write(f"**`{s.get('book_code') or f'SM-{sid_p:04d}'}` — {s['title']}** (`{s['item_type']}` | `{s.get('language','')}` | ₹{s['price']}{ai_lbl}{t_lbl}) — {s['author']}")
                _, sim_pct, m_sid, _, warns = check_copyright_cross_match(s["title"], s["preview"], full_dec, [r for r in other_live if int(r["id"]) != sid_p])
                st.warning(f"🔍 {sim_pct}% मैच (#{m_sid}) | {' | '.join(warns)}") if (sim_pct >= 35 or warns) else st.success("🔍 ✅ Original Content")
                c_p1, c_p2 = st.columns([0.8, 2.5])
                c_p1.markdown(cover_html_tag(s, "sm-kdp-cov"), unsafe_allow_html=True)
                c_p2.text_area("कंटेंट प्रीव्यू:", full_dec[:700], height=110, key=f"apv_{sid_p}")
                b1, b2 = st.columns(2)
                if b1.button("✅ Live करें", key=f"as_{sid_p}", type="primary", use_container_width=True):
                    exp_24h = int(time.time()) + 86400
                    with db_session() as c:
                        c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid_p,))
                        c.execute("INSERT INTO global_alerts (script_id,title,author_name,expires_at_ts,created_at) VALUES (?,?,?,?,?)", (sid_p, s["title"], s["author"], exp_24h, now_str()))
                        c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,expires_at_ts,created_at) VALUES (0,?,?,?,?)", (f"🆕 नई ई-बुक: {s['title'][:32]}", f"लेखक {s['author']} की नई रचना अब उपलब्ध है!", exp_24h, now_str()))
                        for fr in c.execute("SELECT follower_id FROM follows WHERE creator_id=?", (int(s["seller_id"]),)).fetchall():
                            c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,expires_at_ts,created_at) VALUES (?,?,?,?,?)", (int(fr["follower_id"]), f"🆕 {s['author']} की नई ई-बुक!", f"'{s['title'][:35]}' अब लाइव है।", exp_24h, now_str()))
                        log_admin_audit(c, "BOOK_APPROVE", f"Book #{sid_p} ({s.get('book_code')})", s["title"])
                    safe_clear_caches()
                    st.rerun()
                if b2.button("❌ Reject", key=f"rs_{sid_p}", use_container_width=True):
                    st.session_state.rejecting_sid = sid_p
                    st.rerun()
                if st.session_state.get("rejecting_sid") == sid_p:
                    with st.form(f"rej_form_{sid_p}"):
                        r_drop, r_msg = st.selectbox("कारण*", REJECT_REASONS, key=f"rdrop_{sid_p}"), st.text_input("मैसेज", key=f"rmsg_{sid_p}")
                        if st.form_submit_button("🚫 रिजेक्ट कन्फर्म करें", type="primary"):
                            with db_session() as c:
                                c.execute("UPDATE scripts SET status='rejected', reject_reason=? WHERE id=?", (r_drop + (f" — {r_msg.strip()}" if r_msg.strip() else ""), sid_p))
                                log_admin_audit(c, "BOOK_REJECT", f"Book #{sid_p}", r_drop)
                            safe_clear_caches()
                            st.session_state.rejecting_sid = None
                            st.rerun()

    with at3:
        st.markdown("### 🔍 एडमिन बुक कोड सर्च बार व नियंत्रण (Hide / Unhide / Edit / Safe Delete)")
        sc1, sc2 = st.columns([2.2, 1])
        bq = sc1.text_input("Book Code (`SM-0001`), ID, नाम या लेखक खोजें*", placeholder="जैसे: SM-0001 या किताब का नाम...", key="adm_bk_srch").strip().lower()
        bst = sc2.selectbox("स्टेटस फ़िल्टर", ["सभी", "approved (Live)", "hidden (छुपी हुई)", "pending", "rejected", "Exclusive Sold"], key="adm_bk_st")

        for bk in all_books:
            bk_id = int(bk["id"])
            bk_code = str(bk.get("book_code") or f"SM-{bk_id:04d}")
            if bq and not any(bq in str(v).lower() for v in (bk_id, bk_code, bk.get("title", ""), bk.get("author", ""), bk.get("series_name", ""))):
                continue
            if bst == "approved (Live)" and not (bk["status"] == "approved" and safe_int(bk.get("is_sold_out"), 0) == 0):
                continue
            if bst == "hidden (छुपी हुई)" and bk["status"] != "hidden":
                continue
            if bst == "pending" and bk["status"] != "pending":
                continue
            if bst == "rejected" and bk["status"] != "rejected":
                continue
            if bst == "Exclusive Sold" and safe_int(bk.get("is_sold_out"), 0) != 1:
                continue

            st_badge = "🟢 LIVE" if (bk["status"] == "approved" and safe_int(bk.get("is_sold_out"), 0) == 0) else ("💎 EXCL SOLD" if safe_int(bk.get("is_sold_out"), 0) == 1 else f"🟡 {str(bk['status']).upper()}")
            with st.container(border=True):
                c_inf, c_b1, c_b2, c_b3 = st.columns([2.3, 0.75, 0.65, 0.8])
                c_inf.write(f"**`{bk_code}`** | **{bk['title']}** ({st_badge} | ₹{bk['price']} | Sales: {safe_int(bk.get('unlocks_count'),0)} | SubReads: {safe_int(bk.get('sub_page_reads'),0)}) — {bk['author']}")
                is_hid = (bk["status"] == "hidden")
                if c_b1.button(("👁️ Unhide" if is_hid else "🙈 Hide"), key=f"adm_hd_{bk_id}", type="secondary", use_container_width=True):
                    new_s = "approved" if is_hid else "hidden"
                    with db_session() as c:
                        c.execute("UPDATE scripts SET status=? WHERE id=?", (new_s, bk_id))
                        log_admin_audit(c, "BOOK_VISIBILITY", f"{bk_code}", f"status={new_s}")
                    safe_clear_caches()
                    st.rerun()
                if c_b2.button("✏️ Edit", key=f"adm_led_{bk_id}", type="secondary", use_container_width=True):
                    st.session_state.adm_edit_sid = None if st.session_state.get("adm_edit_sid") == bk_id else bk_id
                    st.rerun()
                with c_b3:
                    if safe_delete_confirm(f"adm_ldel_{bk_id}", "🗑️ Del", f"`{bk_code}` को हमेशा के लिए डिलीट करें?"):
                        delete_user_script(bk_id, 0, "", str(bk.get("cover_path") or ""), is_admin_override=True)
                        with db_session() as c:
                            log_admin_audit(c, "BOOK_DELETE", f"{bk_code}", bk["title"])
                        st.rerun()
                with st.expander("📖 सामग्री देखें"):
                    st.text_area("Full Text", decompress_content(bk["full_content"])[:2500], height=130, key=f"adm_vtxt_{bk_id}")
                if st.session_state.get("adm_edit_sid") == bk_id:
                    render_live_edit_form(bk, "aed", "adm_edit_sid", is_admin_mode=True)

    with at4:
        ready_u, _ = get_monthly_payout_preview()
        tot_pend_rs = sum(int(w["amount"] or 0) for w in pwd_reqs)
        if pwd_reqs:
            st.warning(f"🔔 **लेखक पेआउट कतार:** **{len(pwd_reqs)} रिक्वेस्ट** (कुल **₹{tot_pend_rs:,}**) भेजने के लिए तैयार!")
        if ready_u:
            st.info(f"📅 **1 तारीख कतार:** {len(ready_u)} पूर्ण KYC लेखक (₹{sum(int(u['pending_payout_paise'] or 0)//100 for u in ready_u):,}) तैयार।")
        mc1, mc2 = st.columns(2)
        if mc1.button("📅 1 तारीख पेआउट तैयार करें", key="adm_gen_mpay", type="primary", use_container_width=True):
            cnt_g, amt_g = generate_monthly_payouts(force_run=True)
            st.toast(f"✅ {cnt_g} पेआउट (₹{amt_g}) जोड़े गए!" if cnt_g else "ℹ️ कोई नया योग्य लेखक नहीं।")
            st.rerun()
        if pwd_reqs and mc2.button(f"✅ सभी {len(pwd_reqs)} Paid मार्क करें", key="adm_app_all_mpay", type="secondary", use_container_width=True):
            with db_session() as c:
                c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE status LIKE 'Pending%'", (now_str(),))
                log_admin_audit(c, "PAYOUT_APPROVE_ALL", f"{len(pwd_reqs)} payouts", f"₹{tot_pend_rs}")
            st.rerun()

        for w in pwd_reqs:
            wid, amt_w = int(w["id"]), int(w["amount"] or 0)
            pay_uri = f"upi://pay?pa={urllib.parse.quote(str(w['upi_id']))}&pn={urllib.parse.quote(str(rget(w, 'full_name', '') or w['user_name']))}&am={amt_w}&cu=INR"
            with st.container(border=True):
                st.write(f"**#{wid} ₹{amt_w}** — **{rget(w, 'full_name', '') or w['user_name']}** (`{w['user_whatsapp']}`) | UPI: `{w['upi_id']}` | `{w['status']}`")
                st.caption(f"📍 {rget(w, 'address_village', '-')}, {rget(w, 'address_city', '-')}, {rget(w, 'address_district', '-')}, {rget(w, 'address_state', '-')} - {rget(w, 'pincode', '-')}")
                wb1, wb2, wb3 = st.columns(3)
                wb1.markdown(f'<a href="{html.escape(pay_uri, quote=True)}" style="display:block;width:100%;text-align:center;background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;font-weight:700;font-size:0.8rem;padding:0.42rem;border-radius:16px;text-decoration:none;">📲 UPI भेजें</a>', unsafe_allow_html=True)
                if wb2.button("✅ Paid", key=f"wd_ok_{wid}", type="primary", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE sm_withdrawals SET status='Approved / Paid (Monthly)', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid))
                        log_admin_audit(c, "PAYOUT_PAID", f"WD #{wid}", f"₹{amt_w}")
                    st.rerun()
                if wb3.button("❌ Reject", key=f"wd_rej_{wid}", type="secondary", use_container_width=True):
                    with db_session() as c:
                        if c.execute("UPDATE sm_withdrawals SET status='Rejected', processed_at=? WHERE id=? AND status LIKE 'Pending%'", (now_str(), wid)).rowcount == 1:
                            c.execute("UPDATE sm_users SET pending_payout_paise=COALESCE(pending_payout_paise,0)+? WHERE id=?", (amt_w * 100, int(w["user_id"])))
                            c.execute("INSERT INTO payout_ledger (user_id,tx_type,amount,amount_paise,note,created_at) VALUES (?,'credit',?,?,?,?)", (int(w["user_id"]), amt_w, amt_w * 100, f"Payout Refund (#{wid})", now_str()))
                    invalidate_user_cache()
                    st.rerun()

        st.write("---")
        st.markdown("### 👤 यूज़र अकाउंट, KYC रीसेट, सब्सक्रिप्शन कंट्रोल व बैन")
        uq = st.text_input("यूज़र खोजें (नाम, ईमेल, मोबाइल या ID)", key="adm_u_srch").strip().lower()
        plans_map = {safe_int(p.get("tier"), i): p for i, p in enumerate(get_all_sub_plans(), 1)}
        for u in all_users:
            if uq and not any(uq in str(u.get(f, "")).lower() for f in ("id", "name", "full_name", "email", "whatsapp", "upi_id")):
                continue
            uid = int(u["id"])
            pt = safe_int(u.get("plan_tier"), 0)
            sub_lbl = f"👑 Tier {pt} (Exp: {u.get('sub_expires_at') or '-'})" if pt > 0 else "Free"
            with st.container(border=True):
                st.write(f"**#{uid} {u['name']}** | +91`{u['whatsapp']}` | UPI: `{u['upi_id'] or '-'}` | Balance: ₹{safe_int(u.get('pending_payout_paise'),0)/100:.2f} | Plan: `{sub_lbl}`")
                uc1, uc2, uc3, uc4 = st.columns(4)
                if uc1.button("🔓 Free KYC Reset", key=f"fkyc_{uid}", use_container_width=True):
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET kyc_locked=0, kyc_edit_unlocked=1, wa_verified=0 WHERE id=?", (uid,))
                        log_admin_audit(c, "FREE_KYC_RESET", f"User #{uid}", "Admin reset KYC")
                    invalidate_user_cache()
                    st.rerun()
                if uc2.button("⛔ Hold & Forfeit", key=f"hld_{uid}", use_container_width=True):
                    mark_user_payout_hold(uid, "गलत मोबाइल या UPI ID")
                    st.rerun()
                if uc3.button("✓ Unverify" if safe_int(u.get("is_verified_creator"), 0) == 1 else "✓ Verify", key=f"ver_{uid}", use_container_width=True):
                    nv = 0 if safe_int(u.get("is_verified_creator"), 0) == 1 else 1
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET is_verified_creator=? WHERE id=?", (nv, uid))
                    safe_clear_caches()
                    st.rerun()
                if uc4.button("Unban" if safe_int(u.get("is_banned"), 0) == 1 else "🚫 Ban", key=f"ban_{uid}", use_container_width=True):
                    nb = 0 if safe_int(u.get("is_banned"), 0) == 1 else 1
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET is_banned=? WHERE id=?", (nb, uid))
                        log_admin_audit(c, "USER_BAN", f"User #{uid}", f"banned={nb}")
                    invalidate_user_cache()
                    st.rerun()
                with st.expander(f"👑 सब्सक्रिप्शन कंट्रोल (#{uid})"):
                    sc_a, sc_b, sc_c = st.columns([1.4, 1, 1])
                    grant_t = sc_a.selectbox("प्लान चुनें", [1, 2, 3], format_func=lambda t: f"Plan {t}: {plans_map.get(t,{}).get('name','')}", key=f"u_gt_{uid}")
                    if sc_b.button("✅ Grant / Extend", key=f"u_grb_{uid}", type="primary", use_container_width=True):
                        hrs = safe_int(plans_map.get(grant_t, {}).get("hours"), 720)
                        exp_dt = (now_ist() + timedelta(hours=hrs)).strftime("%Y-%m-%d %H:%M:%S")
                        with db_session() as c:
                            c.execute("UPDATE sm_users SET plan_tier=?, sub_started_at=?, sub_expires_at=? WHERE id=?", (int(grant_t), now_ist().strftime("%Y-%m-%d %H:%M:%S"), exp_dt, uid))
                            log_admin_audit(c, "ADMIN_SUB_GRANT", f"User #{uid}", f"Tier {grant_t}, Exp {exp_dt}")
                        invalidate_user_cache()
                        st.rerun()
                    if pt > 0 and sc_c.button("🔒 Revoke Plan", key=f"u_rvb_{uid}", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE sm_users SET plan_tier=0, sub_expires_at='' WHERE id=?", (uid,))
                            log_admin_audit(c, "ADMIN_SUB_REVOKE", f"User #{uid}", "Revoked by Admin")
                        invalidate_user_cache()
                        st.rerun()