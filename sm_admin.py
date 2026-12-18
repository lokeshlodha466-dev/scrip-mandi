import csv, html, io, json, re
import streamlit as st

from sm_admin_ops import render_admin_ops_tabs
from sm_backend import (
    clear_script_caches, db_session, fmt_paise, get_all_settings, get_gstc_rate,
    get_gw_fee_rate, get_ref_settings, get_set, hash_pwd, invalidate_user_cache,
    log_admin_audit, make_auth_token, now_str, rget, set_set,
    sync_orders_to_proof_archive, verify_pwd,
)

def _export_db_json() -> str:
    tables = [
        "app_settings", "settings", "sm_users", "scripts", "orders", "subscription_orders",
        "gstc_ledger", "coupons", "copyright_claims", "help_tickets", "broadcast_notifications",
        "reviews", "followers", "sm_withdrawals", "wallet_ledger",
    ]
    dump = {"exported_at": now_str(), "tables": {}}
    with db_session() as c:
        for t in tables:
            try: dump["tables"][t] = [dict(r) for r in c.execute(f"SELECT * FROM {t}").fetchall()]
            except Exception: dump["tables"][t] = []
    return json.dumps(dump, ensure_ascii=False, default=str)

def _restore_db_json(raw_json: str) -> tuple[bool, str]:
    try:
        tbls = (json.loads(raw_json).get("tables") or {})
        restored = 0
        with db_session() as c:
            for t, rows in tbls.items():
                if not re.match(r"^[a-z_]+$", str(t)) or not isinstance(rows, list): continue
                for r in rows:
                    if not isinstance(r, dict) or not r: continue
                    cols = [k for k in r.keys() if re.match(r"^[a-z_]+$", str(k))]
                    if not cols: continue
                    try:
                        c.execute(f"INSERT OR IGNORE INTO {t} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", tuple(r[k] for k in cols))
                        restored += 1
                    except Exception: pass
            log_admin_audit(c, "DB_RESTORE", f"{restored} rows", "JSON backup restored")
        get_all_settings.clear(); clear_script_caches(); invalidate_user_cache()
        return True, f"✅ बैकअप से {restored} रिकॉर्ड रीस्टोर हो गए!"
    except Exception as e:
        return False, f"❌ रीस्टोर त्रुटि: {e}"

def render_admin_panel(
    ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC, SUB_PRICE, PER_PAGE_RATE,
    render_live_edit_form, set_cookie_val, remove_cookie_val,
):
    st.markdown("## 🛡️ Admin Control Panel")
    if not st.session_state.is_admin:
        sh = get_set("admin_pass_hash", "")
        with st.form("adm_l"):
            ap = st.text_input("Admin Password" + (" (पहली बार नया सेट करें)" if not sh else ""), type="password")
            if st.form_submit_button("🔐 Admin Login", type="primary"):
                if (not sh and len(ap.strip()) >= 6) or (sh and verify_pwd(ap, sh)):
                    if not sh: set_set("admin_pass_hash", hash_pwd(ap))
                    st.session_state.is_admin, st.session_state._adm_logged_out = True, False
                    set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7); st.rerun()
                else: st.error("❌ गलत पासवर्ड (≥6 अक्षर)।")
        return

    if st.button("🚪 Admin Logout", key="adm_logout_btn"):
        st.session_state.is_admin, st.session_state._adm_logged_out = False, True
        remove_cookie_val("sm_adm"); st.rerun()

    sync_orders_to_proof_archive()
    at1, at2, at3, at4, at5, at6, at7, at8 = st.tabs([
        "🔔 Orders & Sub", "📝 Pending", "📚 Live & Exclusive",
        "📅 Payouts & KYC", "💰 GSTC & कमीशन", "⚖️ Claims & Coupons",
        "🗄️ Master DB", "⚙️ Settings",
    ])
    render_admin_ops_tabs(at1, at2, at3, at4, render_live_edit_form)

    with db_session() as c:
        ao_all = c.execute("SELECT * FROM orders WHERE payment_status='approved' ORDER BY id DESC LIMIT 120").fetchall()
        gstc_rows = c.execute("SELECT * FROM gstc_ledger ORDER BY id DESC LIMIT 100").fetchall()
        claims = c.execute("SELECT * FROM copyright_claims ORDER BY id DESC LIMIT 60").fetchall()
        coupons = c.execute("SELECT * FROM coupons ORDER BY id DESC").fetchall()
        tickets = c.execute("SELECT * FROM help_tickets ORDER BY id DESC LIMIT 60").fetchall()
        audits = c.execute("SELECT * FROM admin_audit_logs ORDER BY id DESC LIMIT 60").fetchall()
        bcasts = c.execute("SELECT * FROM broadcast_notifications ORDER BY id DESC LIMIT 40").fetchall()
        proof_rows = [dict(x) for x in c.execute("SELECT * FROM order_proof_archive ORDER BY orig_order_id DESC LIMIT 200").fetchall()]

    with at5:
        gstc_bal_p = int(float(get_set("gstc_wallet_paise", "0") or 0))
        adm_bal_p = int(float(get_set("admin_comm_paise", "0") or 0))
        forf_bal_p = int(float(get_set("forfeited_paise", "0") or 0))
        st.markdown("### 🏦 अलग 'GSTC / Tax Reserve Wallet' और मुख्य कमीशन वॉलेट")
        st.markdown(
            f'<div class="sm-kpi-grid">'
            f'<div class="sm-kpi-card" style="border:2px solid #D97706;background:#FFFBEB;"><div class="sm-kpi-lbl">🏛️ GSTC Reserve ({get_gstc_rate()}%)</div><div class="sm-kpi-val" style="color:#B45309;">{fmt_paise(gstc_bal_p)}</div></div>'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ ऐप कमीशन ({SAVED_COMM_RATE}%)</div><div class="sm-kpi-val" style="color:#1A73E8;">{fmt_paise(adm_bal_p)}</div></div>'
            f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">⚖️ ज़ब्त खाता</div><div class="sm-kpi-val" style="color:#B91C1C;">{fmt_paise(forf_bal_p)}</div></div></div>',
            unsafe_allow_html=True,
        )
        if gstc_rows:
            st.markdown("#### 🧾 GSTC टैक्स लेजर")
            g_html = [f"<tr><td>#{g['order_id']}</td><td>{html.escape(str(g['script_title']))}</td><td>₹{g['sale_amount']}</td><td>{g['gstc_rate']}%</td><td style='color:#B45309;font-weight:700;'>{fmt_paise(g['gstc_paise'])}</td><td>{fmt_paise(g['gateway_fee_paise'])}</td><td>{g['created_at']}</td></tr>" for g in gstc_rows]
            st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Order</th><th>रचना</th><th>बिक्री</th><th>GSTC%</th><th>GSTC जमा</th><th>GW शुल्क</th><th>समय</th></tr></thead><tbody>" + "".join(g_html) + "</tbody></table></div>", unsafe_allow_html=True)
        if ao_all:
            st.markdown("#### 📊 अप्रूव्ड बिक्री व इनवॉइस रिपोर्ट")
            o_html = [f"<tr><td>{html.escape(str(o['invoice_no'] or ('#'+str(o['id']))))}</td><td>{html.escape(str(o['script_title'])[:22])}</td><td>₹{o['amount']}</td><td>₹{o['admin_cut']}</td><td>₹{rget(o,'gstc_amount',0)}</td><td>{fmt_paise(rget(o,'gateway_fee_paise',0))}</td><td style='color:#047857;font-weight:700;'>{fmt_paise(rget(o,'seller_paise',0) or int(o['seller_earning'])*100)}</td></tr>" for o in ao_all[:60]]
            st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Invoice</th><th>रचना</th><th>बिक्री</th><th>ऐप</th><th>GSTC</th><th>GW शुल्क</th><th>लेखक शुद्ध</th></tr></thead><tbody>" + "".join(o_html) + "</tbody></table></div>", unsafe_allow_html=True)

    with at6:
        st.markdown("### ⚖️ कॉपीराइट क्लेम (50% / 30% / 3% / 17% स्प्लिट)")
        for cl in claims:
            cid = int(cl["id"])
            with st.container(border=True):
                st.write(f"**Claim #{cid}** | Script **#{cl['script_id']}** | {cl['claimant_name']} (`{cl['claimant_email']}`) | **{cl['claim_type']}** | **{cl['status']}**")
                st.caption(cl["evidence_text"])
                if str(rget(cl, "evidence_b64", "")).startswith("data:image/"):
                    with st.expander("🖼️ सबूत फ़ोटो"): st.image(cl["evidence_b64"], width=240)
                if cl["status"] == "pending":
                    cc1, cc2, cc3 = st.columns(3)
                    if cc1.button("✅ 50/30 Split", key=f"capp_{cid}", type="primary", use_container_width=True):
                        with db_session() as c:
                            if cl["claimant_user_id"]:
                                c.execute("UPDATE scripts SET copy_claim_approved=1, copy_match_pct=50, copy_orig_author_id=?, exclusive_price=0 WHERE id=?", (int(cl["claimant_user_id"]), int(cl["script_id"])))
                            c.execute("UPDATE copyright_claims SET status='approved', resolved_at=? WHERE id=?", (now_str(), cid))
                            log_admin_audit(c, "CLAIM_APPROVE", f"Claim #{cid}", f"Script #{cl['script_id']}")
                        clear_script_caches(); st.rerun()
                    if cc2.button("🚫 Takedown", key=f"ctd_{cid}", use_container_width=True):
                        with db_session() as c:
                            c.execute("UPDATE scripts SET status='rejected', reject_reason='Copyright Takedown' WHERE id=?", (int(cl["script_id"]),))
                            c.execute("UPDATE copyright_claims SET status='takedown', resolved_at=? WHERE id=?", (now_str(), cid))
                        clear_script_caches(); st.rerun()
                    if cc3.button("❌ Reject", key=f"crej_{cid}", use_container_width=True):
                        with db_session() as c: c.execute("UPDATE copyright_claims SET status='rejected', resolved_at=? WHERE id=?", (now_str(), cid))
                        st.rerun()

        st.write("---"); st.markdown("### 🎟️ डिस्काउंट कूपन कोड")
        with st.form("new_cp_f", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            cp_code, cp_pct, cp_max = c1.text_input("कूपन कोड*", placeholder="FESTIVAL15"), c2.number_input("छूट %*", 1, 75, 15), c3.number_input("अधिकतम उपयोग*", 1, 10000, 100)
            if st.form_submit_button("➕ कूपन बनाएं", type="primary"):
                cc_clean = re.sub(r"[^A-Z0-9]", "", cp_code.strip().upper())
                if cc_clean:
                    try:
                        with db_session() as c: c.execute("INSERT INTO coupons (code,discount_pct,max_uses,created_at) VALUES (?,?,?,?)", (cc_clean, int(cp_pct), int(cp_max), now_str()))
                        st.success(f"✅ कूपन {cc_clean} बना!"); st.rerun()
                    except Exception: st.error("❌ पहले से मौजूद।")
        for cp in coupons:
            col1, col2 = st.columns([3, 1])
            col1.write(f"• **`{cp['code']}`** — {cp['discount_pct']}% छूट ({cp['used_count']}/{cp['max_uses']})")
            if col2.button("🗑️ Delete", key=f"dcp_{cp['id']}"):
                with db_session() as c: c.execute("DELETE FROM coupons WHERE id=?", (int(cp["id"]),))
                st.rerun()

        st.write("---"); st.markdown("### 🎧 Help Desk सहायता टिकट")
        for tk in tickets:
            with st.container(border=True):
                st.write(f"**Ticket #{tk['id']}** — {tk['subject']} | {tk['user_name']} (`{tk['user_email']}`) | **{tk['status']}**")
                st.caption(tk["message"])
                if tk["status"] == "open":
                    rep_txt = st.text_input("जवाब लिखें:", key=f"tkrep_{tk['id']}")
                    if st.button("✅ जवाब भेजें व बंद करें", key=f"tkbtn_{tk['id']}"):
                        with db_session() as c:
                            c.execute("UPDATE help_tickets SET status='closed', admin_reply=? WHERE id=?", (rep_txt.strip(), int(tk["id"])))
                            if tk["user_id"]:
                                c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(tk["user_id"]), f"🎧 टिकट #{tk['id']} का जवाब", rep_txt.strip(), now_str()))
                        clear_script_caches(); st.rerun()

    with at7:
        st.markdown("### 🗄️ Master Database Manager, Backup/Restore व Audit Log")
        b1, b2 = st.columns(2)
        b1.download_button("⬇️ 1-Click Database Backup (.json)", _export_db_json(), f"ScriptMandi_Backup_{now_str().replace(' ', '_')}.json", mime="application/json", use_container_width=True)
        if proof_rows:
            csv_buf = io.StringIO(); wcsv = csv.writer(csv_buf)
            wcsv.writerow(["OrderID", "ScriptTitle", "BuyerName", "BuyerWhatsApp", "UTR", "Amount", "PaymentStatus", "RefundStatus", "UnlockCode", "Note"])
            for pr in proof_rows: wcsv.writerow([pr.get("orig_order_id"), pr.get("script_title"), pr.get("buyer_name"), pr.get("buyer_whatsapp"), pr.get("utr_number"), pr.get("amount"), pr.get("payment_status"), pr.get("refund_status"), pr.get("unlock_code"), pr.get("note")])
            b2.download_button("⬇️ Proof Archive (.csv)", csv_buf.getvalue(), "ScriptMandi_Proof_Archive.csv", mime="text/csv", use_container_width=True)

        up_bak = st.file_uploader("♻️ बैकअप फ़ाइल (.json) से डेटा रीस्टोर करें", type=["json"], key="adm_bak_up")
        if up_bak is not None and st.button("♻️ अभी Restore करें", key="adm_rst_btn", type="primary"):
            ok_r, msg_r = _restore_db_json(up_bak.getvalue().decode("utf-8", errors="ignore"))
            st.success(msg_r) if ok_r else st.error(msg_r)

        st.write("---"); st.markdown("#### 🧹 1-क्लिक मास्टर डिलीट")
        md1, md2 = st.columns(2)
        del_tbl = md1.selectbox("डेटा प्रकार", ["broadcast_notifications (मैसेज)", "help_tickets (टिकट)", "scripts (खराब फ़ाइल)", "orders (ऑर्डर)"], key="md_tbl")
        del_id = md2.number_input("ID नंबर*", min_value=1, step=1, key="md_id")
        if st.button("🗑️ तुरंत डिलीट करें", key="md_del_btn", type="secondary"):
            tbl_name = del_tbl.split()[0]
            with db_session() as c:
                c.execute(f"DELETE FROM {tbl_name} WHERE id=?", (int(del_id),))
                log_admin_audit(c, "MASTER_DELETE", f"{tbl_name} #{int(del_id)}", "Admin master delete")
            clear_script_caches(); st.success(f"🗑️ {tbl_name} #{int(del_id)} डिलीट हो गया!"); st.rerun()

        if bcasts:
            with st.expander(f"📣 हाल के ब्रॉडकास्ट मैसेज ({len(bcasts)})"):
                for b in bcasts: st.write(f"• **#{b['id']}** (User `{b['target_user_id']}`): **{b['title']}** — {b['message']}")
        if audits:
            with st.expander(f"📜 Admin Audit Log ({len(audits)})"):
                for au in audits: st.write(f"• `{au['action']}` | {au['target_info']} | {au['details']} ({au['created_at']})")

    with at8:
        rs_cur = get_ref_settings()
        with st.form("adm_s_f"):
            nu = st.text_input("Admin UPI*", ADM_UPI)
            n_adm_wa = st.text_input("Admin WhatsApp (6-अंक वेरिफिकेशन हेतु, 10 अंक)*", value=get_set("admin_whatsapp", "9876543210"))
            sc1, sc2, sc3 = st.columns(3)
            nsub_p = sc1.number_input("Subscription (₹)*", 10, 10000, int(SUB_PRICE), 10)
            npage_r = sc2.number_input("Per-Page Rate (₹)*", 0.05, 50.0, float(PER_PAGE_RATE), 0.05, format="%.2f")
            nc = sc3.number_input("App Commission %", 0, 50, SAVED_COMM_RATE)

            sc4, sc5, sc6 = st.columns(3)
            n_gstc = sc4.number_input("GSTC Tax % (2 या 3)", 0.0, 10.0, float(get_gstc_rate()), 0.5, format="%.2f")
            n_gw = sc5.number_input("Gateway Fee % (लेखक से)", 0.0, 10.0, float(get_gw_fee_rate()), 0.05, format="%.2f")
            n_chg_fee = sc6.number_input("Mobile/UPI बदलाव शुल्क (₹)", 0, 1000, int(float(get_set("payout_change_fee", "100") or 100)), 10)

            sc7, sc8 = st.columns(2)
            n_max_pp = sc7.number_input("प्रति पेज अधिकतम कीमत सीमा (₹)", 10, 5000, int(float(get_set("max_price_per_page", "100") or 100)), 10)
            n_wpp = sc8.number_input("1 पेज में शब्द (Word->Page)", 50, 1000, int(float(get_set("words_per_page", "250") or 250)), 50)
            wa_on = st.checkbox("📲 पेआउट के लिए WhatsApp 6-अंक वेरिफिकेशन अनिवार्य रखें", value=(get_set("wa_verify_enabled", "1") == "1"))

            rk, rs_sec = st.text_input("Razorpay Key ID (भरते ही मैन्युअल UTR बंद)", RZP_ID), st.text_input("Razorpay Key Secret", "", type="password")
            st.write("---")
            ref_on = st.checkbox("🎁 रेफ़रल प्रोग्राम चालू रखें", value=rs_cur["enabled"])
            rc1, rc2, rc3, rc4 = st.columns(4)
            n_ref_disc, n_ref_deals = rc1.number_input("छूट %", 0, 80, int(rs_cur["discount_pct"]), 5), rc2.number_input("डील्स", 0, 20, int(rs_cur["max_deals"]), 1)
            n_ref_min, n_ref_comm = rc3.number_input("न्यूनतम (₹)", 1, 10000, int(rs_cur["min_order"]), 10), rc4.number_input("कमीशन %", 0, 50, int(rs_cur["comm_pct"]), 1)
            n_tg, n_ig, n_fb = st.text_input("Telegram लिंक", value=get_set("social_telegram", "")), st.text_input("Instagram लिंक", value=get_set("social_instagram", "")), st.text_input("Facebook लिंक", value=get_set("social_facebook", ""))
            if st.form_submit_button("💾 सभी सेटिंग्स सेव करें", type="primary", use_container_width=True):
                set_set("admin_upi", nu.strip()); set_set("admin_whatsapp", re.sub(r"\D", "", n_adm_wa)[-10:] or "9876543210")
                set_set("commission_rate", str(int(nc))); set_set("gstc_rate", f"{float(n_gstc):.2f}"); set_set("gateway_fee_rate", f"{float(n_gw):.2f}")
                set_set("payout_change_fee", str(int(n_chg_fee))); set_set("max_price_per_page", str(int(n_max_pp))); set_set("words_per_page", str(int(n_wpp)))
                set_set("wa_verify_enabled", "1" if wa_on else "0"); set_set("razorpay_key_id", rk.strip())
                set_set("subscription_price", str(int(nsub_p)), in_kdp_settings=True); set_set("per_page_rate", f"{float(npage_r):.2f}", in_kdp_settings=True)
                set_set("ref_enabled", "1" if ref_on else "0"); set_set("ref_discount_pct", str(int(n_ref_disc))); set_set("ref_max_deals", str(int(n_ref_deals)))
                set_set("ref_min_order", str(int(n_ref_min))); set_set("ref_comm_pct", str(int(n_ref_comm)))
                set_set("social_telegram", n_tg.strip()); set_set("social_instagram", n_ig.strip()); set_set("social_facebook", n_fb.strip())
                if rs_sec.strip(): set_set("razorpay_key_secret", rs_sec.strip())
                with db_session() as c: log_admin_audit(c, "SETTINGS_UPDATE", "Admin Settings", f"GSTC={n_gstc}%, GW={n_gw}%")
                st.success("✅ सभी सेटिंग्स सेव हो गईं!"); st.rerun()