import csv, html, io, json, re, time
import streamlit as st

from sm_admin_ops import render_admin_ops_tabs
from sm_auth import make_auth_token
from sm_config import (
    DEFAULT_APP_SUB_PCT, DEFAULT_AUTH_SUB_PCT, DEFAULT_MAX_PAGE_PAISE,
    fmt_paise, now_str, rget, safe_int, spinner_html,
)
from sm_db import (
    db_session, get_all_settings, get_all_sub_plans, get_db_storage_info,
    get_set, hash_pwd, is_pg, log_admin_audit, set_set, verify_pwd,
)
from sm_fast import safe_delete_confirm
from sm_payments import (
    distribute_author_revenue_fund, get_gstc_rate, get_gw_fee_rate, safe_clear_caches,
)
from sm_worker import sync_orders_to_proof_archive

def _adm_safe(label: str, fn):
    try:
        fn()
    except Exception as e:
        st.error(f"⚠️ {label} में अस्थायी त्रुटि: {type(e).__name__}: {e}")

def _export_db_json() -> str:
    tables = [
        "app_settings", "platform_settings", "sm_users", "scripts", "orders",
        "subscription_orders", "page_reads", "reading_progress", "bookmarks",
        "order_proof_archive", "gstc_ledger", "coupons", "copyright_claims",
        "help_tickets", "broadcast_notifications", "global_alerts", "reviews",
        "follows", "sm_withdrawals", "payout_ledger", "change_fee_orders", "security_evidence_logs",
    ]
    dump = {"exported_at": now_str(), "tables": {}}
    with db_session() as c:
        for t in tables:
            try:
                dump["tables"][t] = [dict(r) for r in c.execute(f"SELECT * FROM {t}").fetchall()]
            except Exception:
                dump["tables"][t] = []
    return json.dumps(dump, ensure_ascii=False, default=str)

def _restore_db_json(raw_json: str) -> tuple[bool, str]:
    try:
        tbls = json.loads(raw_json).get("tables") or {}
        restored, touched = 0, set()
        with db_session() as c:
            for t, rows in tbls.items():
                if not re.match(r"^[a-z_]+$", str(t)) or not isinstance(rows, list):
                    continue
                for r in rows:
                    if not isinstance(r, dict) or not r:
                        continue
                    cols = [k for k in r.keys() if re.match(r"^[a-z_]+$", str(k))]
                    if not cols:
                        continue
                    try:
                        c.execute(
                            f"INSERT OR IGNORE INTO {t} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                            tuple(r[k] for k in cols),
                        )
                        restored += 1
                        touched.add(t)
                    except Exception:
                        pass
            if is_pg():
                for t in touched:
                    if t not in ("app_settings", "platform_settings"):
                        try:
                            c.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'), COALESCE((SELECT MAX(id) FROM {t}), 1), true)")
                        except Exception:
                            pass
            log_admin_audit(c, "DB_RESTORE", f"{restored} rows", "JSON backup restored")
        get_all_settings.clear()
        safe_clear_caches()
        return True, f"✅ बैकअप से {restored} रिकॉर्ड रीस्टोर हो गए!"
    except Exception as e:
        return False, f"❌ रीस्टोर त्रुटि: {e}"

def render_admin_panel(
    ADM_UPI, SAVED_COMM_RATE, RZP_ID, RZP_SEC,
    render_live_edit_form, set_cookie_val, remove_cookie_val,
):
    st.markdown("## 🛡️ Admin Control Panel")
    if not st.session_state.is_admin:
        sh = get_set("admin_pass_hash", "")
        with st.form("adm_l"):
            ap = st.text_input("Admin Password" + (" (पहली बार नया सेट करें)" if not sh else ""), type="password")
            if st.form_submit_button("🔐 Admin Login", type="primary"):
                if (not sh and len(ap.strip()) >= 6) or (sh and verify_pwd(ap, sh)):
                    if not sh:
                        set_set("admin_pass_hash", hash_pwd(ap))
                    st.session_state.is_admin, st.session_state._adm_logged_out = True, False
                    set_cookie_val("sm_adm", make_auth_token("admin", days=7), days=7)
                    st.rerun()
                else:
                    st.error("❌ गलत पासवर्ड (≥6 अक्षर)।")
        return

    if st.button("🚪 Admin Logout", key="adm_logout_btn"):
        st.session_state.is_admin, st.session_state._adm_logged_out = False, True
        remove_cookie_val("sm_adm")
        st.rerun()

    sync_orders_to_proof_archive()

    with db_session() as c:
        sec_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM security_evidence_logs").fetchone()["cnt"])
        latest_sec = c.execute("SELECT event_type, user_name, target_info, created_at FROM security_evidence_logs ORDER BY id DESC LIMIT 1").fetchone()
    if sec_cnt > 0 and latest_sec:
        st.warning(f"🚨 **Admin Security Vault Alert ({sec_cnt} कुल लॉग):** `{latest_sec['event_type']}` — {latest_sec['user_name']} ({latest_sec['target_info']}) • {latest_sec['created_at']}")

    at1, at2, at3, at4, at5, at6, at7, at8 = st.tabs([
        "🔔 Orders & Subs", "📝 Pending Books", "🔍 Books & Hide/Del",
        "📅 Payouts & Users", "💰 60/40, GSTC & Analytics", "⚖️ Claims & Coupons",
        "💾 1GB Storage & Vault", "⚙️ Plans & Master Toggle",
    ])
    _adm_safe("Orders/Books/Users Tabs", lambda: render_admin_ops_tabs(at1, at2, at3, at4, render_live_edit_form))

    with db_session() as c:
        ao_all = c.execute("SELECT * FROM orders WHERE payment_status='approved' ORDER BY id DESC LIMIT 100").fetchall()
        gstc_rows = c.execute("SELECT * FROM gstc_ledger ORDER BY id DESC LIMIT 80").fetchall()
        unsettled_pgs = int(c.execute("SELECT COUNT(*) AS cnt FROM page_reads WHERE settled=0").fetchone()["cnt"])
        total_v_pgs = int(c.execute("SELECT COUNT(*) AS cnt FROM page_reads").fetchone()["cnt"])
        top_read_books = [dict(x) for x in c.execute("SELECT s.book_code, s.title, s.author, COUNT(pr.id) AS v_pages FROM page_reads pr LEFT JOIN scripts s ON pr.script_id=s.id GROUP BY pr.script_id, s.book_code, s.title, s.author ORDER BY v_pages DESC LIMIT 15").fetchall()]
        claims = c.execute("SELECT * FROM copyright_claims ORDER BY id DESC LIMIT 60").fetchall()
        coupons = c.execute("SELECT * FROM coupons ORDER BY id DESC").fetchall()
        tickets = c.execute("SELECT * FROM help_tickets ORDER BY id DESC LIMIT 60").fetchall()
        audits = c.execute("SELECT * FROM admin_audit_logs ORDER BY id DESC LIMIT 60").fetchall()
        sec_ev = [dict(x) for x in c.execute("SELECT * FROM security_evidence_logs ORDER BY id DESC LIMIT 150").fetchall()]
        bcasts = c.execute("SELECT * FROM broadcast_notifications ORDER BY id DESC LIMIT 40").fetchall()
        proof_rows = [dict(x) for x in c.execute("SELECT * FROM order_proof_archive ORDER BY orig_order_id DESC LIMIT 200").fetchall()]

    with at5:
        def _render_at5():
            sub_app_p = safe_int(float(get_set("sub_app_paise", "0") or 0), 0)
            auth_fund_p = safe_int(float(get_set("author_fund_paise", "0") or 0), 0)
            gstc_bal_p = safe_int(float(get_set("gstc_wallet_paise", "0") or 0), 0)
            adm_bal_p = safe_int(float(get_set("admin_comm_paise", "0") or 0), 0)
            forf_bal_p = safe_int(float(get_set("forfeited_paise", "0") or 0), 0)
            max_pp_p = safe_int(float(get_set("max_page_rate_paise", str(DEFAULT_MAX_PAGE_PAISE)) or DEFAULT_MAX_PAGE_PAISE), DEFAULT_MAX_PAGE_PAISE)

            st.markdown("### 💰 रेवेन्यू, 60/40 Author Fund व GSTC सारांश")
            st.markdown(
                f'<div class="sm-kpi-grid">'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">👑 Sub App ({get_set("app_sub_pct","60")}%)</div><div class="sm-kpi-val" style="color:#1A73E8;">{fmt_paise(sub_app_p)}</div></div>'
                f'<div class="sm-kpi-card" style="border:2px solid #047857;"><div class="sm-kpi-lbl">✍️ Author Fund ({get_set("author_sub_pct","40")}%)</div><div class="sm-kpi-val" style="color:#047857;">{fmt_paise(auth_fund_p)}</div></div>'
                f'<div class="sm-kpi-card" style="border:2px solid #D97706;"><div class="sm-kpi-lbl">🏛️ GSTC ({get_gstc_rate()}%)</div><div class="sm-kpi-val" style="color:#B45309;">{fmt_paise(gstc_bal_p)}</div></div>'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">🛡️ Direct Comm ({SAVED_COMM_RATE}%)</div><div class="sm-kpi-val">{fmt_paise(adm_bal_p)}</div></div>'
                f'<div class="sm-kpi-card"><div class="sm-kpi-lbl">⚖️ Forfeited</div><div class="sm-kpi-val" style="color:#B91C1C;">{fmt_paise(forf_bal_p)}</div></div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.info(f"📊 **Reading Analytics:** कुल वेरिफाइड पेज व्यू: **{total_v_pgs:,}** | अनसेटल्ड: **{unsettled_pgs:,}** | अधिकतम पेज सीमा: **{fmt_paise(max_pp_p)}/पेज**")
            if st.button(f"💸 Author Revenue Fund बाँटें ({unsettled_pgs} पेज, {fmt_paise(auth_fund_p)} फंड)", key="adm_dist_fund", type="primary", use_container_width=True):
                sp = st.empty()
                sp.markdown(spinner_html("Author Revenue Fund का हिसाब हो रहा है..."), unsafe_allow_html=True)
                cnt_p, rate_p, tot_p = distribute_author_revenue_fund()
                sp.empty()
                if cnt_p > 0:
                    st.success(f"✅ {cnt_p} वेरिफाइड पेजों पर {fmt_paise(rate_p)}/पेज की दर से कुल {fmt_paise(tot_p)} लेखकों में बाँटा गया!")
                    st.rerun()
                else:
                    st.warning("ℹ️ बाँटने के लिए पर्याप्त फंड या अनसेटल्ड वेरिफाइड पेज उपलब्ध नहीं हैं।")

            if top_read_books:
                st.markdown("#### 📖 सबसे अधिक पढ़ी गई किताबें (Verified Pages)")
                tr_html = [f"<tr><td>{html.escape(str(r.get('book_code') or '-'))}</td><td>{html.escape(str(r.get('title') or '-')[:28])}</td><td>{html.escape(str(r.get('author') or '-'))}</td><td style='font-weight:800;color:#047857;'>{r['v_pages']}</td></tr>" for r in top_read_books]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Code</th><th>पुस्तक</th><th>लेखक</th><th>Verified Pages</th></tr></thead><tbody>" + "".join(tr_html) + "</tbody></table></div>", unsafe_allow_html=True)

            if gstc_rows:
                st.markdown("#### 🧾 GSTC टैक्स लेजर")
                g_html = [f"<tr><td>#{g['order_id']}</td><td>{html.escape(str(g['script_title']))}</td><td>₹{g['sale_amount']}</td><td>{g['gstc_rate']}%</td><td style='color:#B45309;font-weight:700;'>{fmt_paise(g['gstc_paise'])}</td><td>{fmt_paise(g['gateway_fee_paise'])}</td><td>{g['created_at']}</td></tr>" for g in gstc_rows]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Order</th><th>पुस्तक</th><th>बिक्री</th><th>GSTC%</th><th>GSTC जमा</th><th>GW शुल्क</th><th>समय</th></tr></thead><tbody>" + "".join(g_html) + "</tbody></table></div>", unsafe_allow_html=True)

            if ao_all:
                st.markdown("#### 📊 अप्रूव्ड डायरेक्ट बिक्री रिपोर्ट")
                o_html = [f"<tr><td>{html.escape(str(o['invoice_no'] or ('#'+str(o['id']))))}</td><td>{html.escape(str(o['script_title'])[:22])}</td><td>₹{o['amount']}</td><td>₹{o['admin_cut']}</td><td>₹{rget(o,'gstc_amount',0)}</td><td>{fmt_paise(rget(o,'gateway_fee_paise',0))}</td><td style='color:#047857;font-weight:700;'>{fmt_paise(rget(o,'seller_paise',0) or safe_int(o['seller_earning'],0)*100)}</td></tr>" for o in ao_all[:50]]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>Invoice</th><th>पुस्तक</th><th>बिक्री</th><th>ऐप</th><th>GSTC</th><th>GW शुल्क</th><th>लेखक शुद्ध</th></tr></thead><tbody>" + "".join(o_html) + "</tbody></table></div>", unsafe_allow_html=True)
        _adm_safe("Revenue & Analytics Tab", _render_at5)

    with at6:
        def _render_at6():
            st.markdown("### ⚖️ कॉपीराइट क्लेम (50% / 30% / 3% / 17% स्प्लिट)")
            for cl in claims:
                cid = int(cl["id"])
                with st.container(border=True):
                    st.write(f"**Claim #{cid}** | Book **#{cl['script_id']}** | {cl['claimant_name']} (`{cl['claimant_email']}`) | **{cl['claim_type']}** | **{cl['status']}**")
                    st.caption(cl["evidence_text"])
                    if str(rget(cl, "evidence_b64", "")).startswith("data:image/"):
                        with st.expander("🖼️ सबूत फ़ोटो"):
                            st.image(cl["evidence_b64"], width=240)
                    if cl["status"] == "pending":
                        ext_uid = safe_int(cl["claimant_user_id"], 0)
                        if not ext_uid:
                            ext_uid = st.number_input("असली लेखक की User ID डालें (50% रॉयल्टी हेतु)*", min_value=0, value=0, step=1, key=f"c_uid_{cid}")
                        cc1, cc2, cc3 = st.columns(3)
                        if cc1.button("✅ 50/30 Split", key=f"capp_{cid}", type="primary", use_container_width=True):
                            with db_session() as c:
                                if ext_uid > 0:
                                    c.execute("UPDATE scripts SET copy_claim_approved=1, copy_match_pct=50, copy_orig_author_id=?, bundle_price=0 WHERE id=?", (int(ext_uid), int(cl["script_id"])))
                                c.execute("UPDATE copyright_claims SET status='approved', claimant_user_id=?, resolved_at=? WHERE id=?", (int(ext_uid) if ext_uid > 0 else None, now_str(), cid))
                                log_admin_audit(c, "CLAIM_APPROVE", f"Claim #{cid}", f"Book #{cl['script_id']}, Author #{ext_uid}")
                            safe_clear_caches()
                            st.rerun()
                        if cc2.button("🚫 Takedown", key=f"ctd_{cid}", use_container_width=True):
                            with db_session() as c:
                                c.execute("UPDATE scripts SET status='rejected', reject_reason='Copyright Takedown' WHERE id=?", (int(cl["script_id"]),))
                                c.execute("UPDATE copyright_claims SET status='takedown', resolved_at=? WHERE id=?", (now_str(), cid))
                            safe_clear_caches()
                            st.rerun()
                        if cc3.button("❌ Reject", key=f"crej_{cid}", use_container_width=True):
                            with db_session() as c:
                                c.execute("UPDATE copyright_claims SET status='rejected', resolved_at=? WHERE id=?", (now_str(), cid))
                            st.rerun()

            st.write("---")
            st.markdown("### 🎟️ डिस्काउंट कूपन कोड")
            with st.form("new_cp_f", clear_on_submit=True):
                c1, c2, c3, c4 = st.columns(4)
                cp_code = c1.text_input("कूपन कोड*", placeholder="READER20")
                cp_pct = c2.number_input("छूट %*", 1, 75, 15)
                cp_max = c3.number_input("अधिकतम उपयोग*", 1, 10000, 100)
                cp_exp = c4.text_input("Expiry (YYYY-MM-DD)", placeholder="2026-12-31")
                if st.form_submit_button("➕ कूपन बनाएं", type="primary"):
                    cc_clean = re.sub(r"[^A-Z0-9]", "", cp_code.strip().upper())
                    if cc_clean:
                        try:
                            with db_session() as c:
                                c.execute("INSERT INTO coupons (code,discount_pct,max_uses,expires_at,created_at) VALUES (?,?,?,?,?)", (cc_clean, int(cp_pct), int(cp_max), cp_exp.strip(), now_str()))
                            st.success(f"✅ कूपन {cc_clean} बना!")
                            st.rerun()
                        except Exception:
                            st.error("❌ पहले से मौजूद।")
            for cp in coupons:
                col1, col2 = st.columns([2.6, 1.4])
                col1.write(f"• **`{cp['code']}`** — {cp['discount_pct']}% छूट ({cp['used_count']}/{cp['max_uses']}) | Exp: `{rget(cp,'expires_at','-') or 'Never'}`")
                with col2:
                    if safe_delete_confirm(f"dcp_{cp['id']}", "🗑️ Delete", f"कूपन `{cp['code']}` डिलीट करें?"):
                        with db_session() as c:
                            c.execute("DELETE FROM coupons WHERE id=?", (int(cp["id"]),))
                        st.rerun()

            st.write("---")
            st.markdown("### 🎧 Help Desk (यूज़र संदेश व सहायता टिकट)")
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
                            safe_clear_caches()
                            st.rerun()
        _adm_safe("Claims & Help Desk Tab", _render_at6)

    with at7:
        def _render_at7():
            st.markdown("### 💾 1 GB डेटाबेस स्टोरेज मॉनिटर व ऑटो-सफ़ाई")
            s_info = get_db_storage_info()
            st.progress(min(1.0, s_info["pct"] / 100.0), text=f"{s_info['engine']} Storage: {s_info['used_mb']} MB / {s_info['limit_mb']} MB ({s_info['pct']}%)")
            if s_info["pct"] >= 80:
                st.error("🚨 चेतावनी: स्टोरेज 80% से ऊपर है! नीचे क्लीनअप बटन दबाएँ।")
            if st.button("🧹 पुराने स्क्रीनशॉट व एक्सपायर्ड लॉग साफ़ करें", key="adm_clean_db", type="primary"):
                with db_session() as c:
                    c.execute("UPDATE orders SET screenshot_b64='' WHERE payment_status='approved'")
                    c.execute("UPDATE subscription_orders SET screenshot_b64='' WHERE status IN ('approved','rejected')")
                    c.execute("DELETE FROM global_alerts WHERE expires_at_ts <= ?", (int(time.time()),))
                    log_admin_audit(c, "STORAGE_CLEANUP", "Screenshots & Alerts", "Cleaned old base64 screenshots")
                st.success("✅ पुराने भारी स्क्रीनशॉट साफ़ हो गए (सभी UTR व Invoice सुरक्षित हैं)!")
                st.rerun()

            st.write("---")
            st.markdown("### 🛡️ Security Evidence Vault (केवल Admin के लिए)")
            if sec_ev:
                ev_buf = io.StringIO()
                wev = csv.writer(ev_buf)
                wev.writerow(["ID", "UserID", "Name", "Phone", "DeviceToken", "Event", "Target", "ForfeitedPaise", "Action", "IST_Time"])
                for ev in sec_ev:
                    wev.writerow([ev.get("id"), ev.get("user_id"), ev.get("user_name"), ev.get("user_phone"), ev.get("device_token"), ev.get("event_type"), ev.get("target_info"), ev.get("forfeited_paise"), ev.get("action_taken"), ev.get("created_at")])
                st.download_button("⬇️ Evidence Vault CSV डाउनलोड करें", ev_buf.getvalue(), "ScriptMandi_Evidence_Vault.csv", mime="text/csv", use_container_width=True)
                ev_html = [f"<tr><td>#{ev['id']}</td><td>{ev['user_id'] or '-'} ({html.escape(str(ev['user_name']))})</td><td><code>{html.escape(str(ev['event_type']))}</code></td><td>{html.escape(str(ev['target_info'])[:22])}</td><td>{fmt_paise(ev['forfeited_paise'])}</td><td>{html.escape(str(ev['action_taken'])[:35])}</td><td>{ev['created_at']}</td></tr>" for ev in sec_ev[:60]]
                st.markdown("<div class='sm-table-wrap'><table class='sm-table'><thead><tr><th>ID</th><th>यूज़र</th><th>घटना</th><th>लक्ष्य</th><th>ज़ब्त</th><th>कार्रवाई</th><th>IST समय</th></tr></thead><tbody>" + "".join(ev_html) + "</tbody></table></div>", unsafe_allow_html=True)
            else:
                st.info("अभी कोई सुरक्षा उल्लंघन रिकॉर्ड नहीं।")

            st.write("---")
            st.markdown("### 🗄️ Master Backup, Restore व Safe Delete")
            b1, b2 = st.columns(2)
            b1.download_button("⬇️ Full DB Backup (.json)", _export_db_json(), f"ScriptMandi_Backup_{now_str().replace(' ', '_')}.json", mime="application/json", use_container_width=True)
            if proof_rows:
                csv_buf = io.StringIO()
                wcsv = csv.writer(csv_buf)
                wcsv.writerow(["OrderID", "BookTitle", "BuyerName", "BuyerPhone", "UTR", "Amount", "PaymentStatus", "RefundStatus", "UnlockCode", "Note"])
                for pr in proof_rows:
                    wcsv.writerow([pr.get("orig_order_id"), pr.get("script_title"), pr.get("buyer_name"), pr.get("buyer_whatsapp"), pr.get("utr_number"), pr.get("amount"), pr.get("payment_status"), pr.get("refund_status"), pr.get("unlock_code"), pr.get("note")])
                b2.download_button("⬇️ Order Proof Archive (.csv)", csv_buf.getvalue(), "ScriptMandi_Proof_Archive.csv", mime="text/csv", use_container_width=True)

            up_bak = st.file_uploader("♻️ बैकअप फ़ाइल (.json) से डेटा रीस्टोर करें", type=["json"], key="adm_bak_up")
            if up_bak is not None and st.button("♻️ अभी Restore करें", key="adm_rst_btn", type="primary"):
                ok_r, msg_r = _restore_db_json(up_bak.getvalue().decode("utf-8", errors="ignore"))
                st.success(msg_r) if ok_r else st.error(msg_r)

            md1, md2 = st.columns(2)
            del_tbl = md1.selectbox("डेटा प्रकार", ["broadcast_notifications (मैसेज)", "global_alerts (बैनर)", "help_tickets (टिकट)", "scripts (पुस्तक)", "orders (ऑर्डर)", "subscription_orders (सब्सक्रिप्शन)"], key="md_tbl")
            del_id = md2.number_input("ID नंबर*", min_value=1, step=1, key="md_id")
            if safe_delete_confirm("md_del_btn", "🗑️ रिकॉर्ड डिलीट करें", f"{del_tbl.split()[0]} #{int(del_id)} को हमेशा के लिए डिलीट करें?"):
                tbl_name = del_tbl.split()[0]
                with db_session() as c:
                    c.execute(f"DELETE FROM {tbl_name} WHERE id=?", (int(del_id),))
                    log_admin_audit(c, "MASTER_DELETE", f"{tbl_name} #{int(del_id)}", "Admin master delete")
                safe_clear_caches()
                st.success(f"🗑️ {tbl_name} #{int(del_id)} डिलीट हो गया!")
                st.rerun()

            if bcasts:
                with st.expander(f"📣 ब्रॉडकास्ट संदेश ({len(bcasts)})"):
                    for b in bcasts:
                        st.write(f"• **#{b['id']}** (User `{b['target_user_id']}`): **{b['title']}** — {b['message']}")
            if audits:
                with st.expander(f"📜 Admin Audit Log ({len(audits)})"):
                    for au in audits:
                        st.write(f"• `{au['action']}` | {au['target_info']} | {au['details']} ({au['created_at']})")
        _adm_safe("Storage & Vault Tab", _render_at7)

    with at8:
        def _render_at8():
            st.markdown("### 📦 Hard Copy Master Lock, 3 Plans & 60/40/₹1 Settings")
            hc_now = get_set("enable_hardcopy", "0") == "1"
            hc_new = st.toggle("📚 Enable Hard Copy / Paperback Feature (शुरुआत में OFF रखें)", value=hc_now, key="adm_hc_tgl")
            if hc_new != hc_now:
                set_set("enable_hardcopy", "1" if hc_new else "0")
                with db_session() as c:
                    log_admin_audit(c, "HARDCOPY_TOGGLE", "Master Lock", f"enable_hardcopy={'ON' if hc_new else 'OFF'}")
                st.success(f"✅ Hard Copy फ़ीचर अब **{'ON (सक्रिय)' if hc_new else 'OFF (बंद/लॉक)'}** है!")
                st.rerun()

            st.write("---")
            st.markdown("#### 👑 3 Subscription Plans सेटिंग्स")
            plans_cur = get_all_sub_plans()
            with st.form("adm_plans_f"):
                ed_plans = []
                for idx, pl in enumerate(plans_cur, 1):
                    t = safe_int(pl.get("tier"), idx)
                    st.markdown(f"**Plan {t}**")
                    pc1, pc2, pc3, pc4, pc5 = st.columns([1.6, 1, 0.8, 0.8, 0.7])
                    p_nm = pc1.text_input("नाम*", value=str(pl.get("name") or f"Plan {t}"), key=f"pln_n_{t}")
                    p_pr = pc2.number_input("कीमत (₹)*", 1, 500000, max(1, safe_int(pl.get("price"), 49)), 1, key=f"pln_p_{t}")
                    p_dy = pc3.number_input("दिन*", 1, 3650, max(1, safe_int(pl.get("days"), 1)), 1, key=f"pln_d_{t}")
                    p_hr = pc4.number_input("घंटे*", 1, 87600, max(1, safe_int(pl.get("hours"), 24)), 1, key=f"pln_h_{t}")
                    p_en = pc5.checkbox("चालू", value=(safe_int(pl.get("enabled", 1), 1) == 1), key=f"pln_e_{t}")
                    p_mx = st.number_input(f"Plan {t} दैनिक वेरिफाइड पेज सीमा", 10, 500, max(10, min(500, safe_int(pl.get("max_pages_day"), 100))), 10, key=f"pln_m_{t}")
                    ed_plans.append({"tier": t, "name": p_nm.strip(), "price": int(p_pr), "days": int(p_dy), "hours": int(p_hr), "enabled": 1 if p_en else 0, "max_pages_day": int(p_mx), "desc": str(pl.get("desc", ""))})
                if st.form_submit_button("💾 तीनों सब्सक्रिप्शन प्लान सेव करें", type="primary"):
                    for ep in ed_plans:
                        if ep["name"] and ep["price"] >= 1 and ep["hours"] >= 1:
                            set_set(f"sub_plan_{ep['tier']}", json.dumps(ep, ensure_ascii=False), tbl="platform_settings")
                    with db_session() as c:
                        log_admin_audit(c, "SUB_PLANS_UPDATE", "Plans 1-3", json.dumps([(x["tier"], x["price"], x["hours"]) for x in ed_plans]))
                    st.success("✅ तीनों प्लान सेव हो गए!")
                    st.rerun()

            st.write("---")
            with st.form("adm_s_f"):
                st.markdown("#### 💹 60/40 Revenue Sharing, प्रति-पेज दर व प्लेटफ़ॉर्म सेटिंग्स")
                rc1, rc2, rc3, rc4 = st.columns(4)
                n_app_pct = rc1.number_input("App Sub Share %*", 0, 100, safe_int(get_set("app_sub_pct", str(DEFAULT_APP_SUB_PCT)), DEFAULT_APP_SUB_PCT))
                n_auth_pct = rc2.number_input("Author Fund %*", 0, 100, safe_int(get_set("author_sub_pct", str(DEFAULT_AUTH_SUB_PCT)), DEFAULT_AUTH_SUB_PCT))
                n_max_pg_p = rc3.number_input("Max ₹/Page (पैसे में, 100=₹1)*", 1, 10000, safe_int(get_set("max_page_rate_paise", str(DEFAULT_MAX_PAGE_PAISE)), DEFAULT_MAX_PAGE_PAISE), 10)
                n_auth_pg_p = rc4.number_input("Fixed Rate (पैसे, 0=Auto)", 0, 10000, safe_int(get_set("author_page_rate_paise", "0"), 0), 5)

                nu = st.text_input("Admin UPI*", ADM_UPI)
                n_adm_wa = st.text_input("Admin WhatsApp (10 अंक)*", value=get_set("admin_whatsapp", "9876543210"))
                n_site = st.text_input("Custom Domain / Site URL (भविष्य के .com/.in हेतु)", value=get_set("site_url", ""), placeholder="https://scriptmandi.in")
                wd_mode = st.selectbox("लेखक Withdrawal मोड", ["monthly", "ondemand"], index=(0 if get_set("withdrawal_mode", "monthly") == "monthly" else 1), format_func=lambda x: "Monthly 1st Auto-Payout" if x == "monthly" else "On-Demand + Monthly 1st")

                sc1, sc2, sc3 = st.columns(3)
                nc = sc1.number_input("App Commission %", 0, 50, SAVED_COMM_RATE)
                n_gstc = sc2.number_input("GSTC Tax %", 0.0, 10.0, float(get_gstc_rate()), 0.5, format="%.2f")
                n_gw = sc3.number_input("Gateway Fee % (लेखक से)", 0.0, 10.0, float(get_gw_fee_rate()), 0.05, format="%.2f")
                sc4, sc5, sc6 = st.columns(3)
                n_chg_fee = sc4.number_input("Mobile/UPI बदलाव शुल्क (₹)", 0, 1000, safe_int(get_set("payout_change_fee", "100"), 100), 10)
                n_max_pp = sc5.number_input("प्रति पेज अधिकतम किताब कीमत (₹)", 10, 5000, safe_int(get_set("max_price_per_page", "100"), 100), 10)
                n_wpp = sc6.number_input("1 पेज में शब्द", 50, 1000, safe_int(get_set("words_per_page", "250"), 250), 50)
                wa_on = st.checkbox("📲 पेआउट के लिए WhatsApp वेरिफिकेशन अनिवार्य रखें", value=(get_set("wa_verify_enabled", "1") == "1"))
                rk, rs_sec = st.text_input("Razorpay Key ID", RZP_ID), st.text_input("Razorpay Key Secret (खाली छोड़ें यदि न बदलना हो)", "", type="password")
                n_tg, n_ig, n_fb = st.text_input("Telegram लिंक", value=get_set("social_telegram", "")), st.text_input("Instagram लिंक", value=get_set("social_instagram", "")), st.text_input("Facebook लिंक", value=get_set("social_facebook", ""))

                if st.form_submit_button("💾 सभी फाइनेंशियल व सिस्टम सेटिंग्स सेव करें", type="primary", use_container_width=True):
                    if int(n_app_pct) + int(n_auth_pct) != 100:
                        st.error("❌ App Share % और Author Fund % का योग ठीक 100% होना चाहिए!")
                    elif int(n_auth_pg_p) > int(n_max_pg_p):
                        st.error("❌ Fixed Author Page Rate, Max ₹/Page सीमा से अधिक नहीं हो सकता!")
                    else:
                        set_set("app_sub_pct", str(int(n_app_pct)))
                        set_set("author_sub_pct", str(int(n_auth_pct)))
                        set_set("max_page_rate_paise", str(int(n_max_pg_p)))
                        set_set("author_page_rate_paise", str(int(n_auth_pg_p)))
                        set_set("admin_upi", nu.strip())
                        set_set("admin_whatsapp", re.sub(r"\D", "", n_adm_wa)[-10:] or "9876543210")
                        set_set("site_url", n_site.strip())
                        set_set("withdrawal_mode", wd_mode)
                        set_set("commission_rate", str(int(nc)))
                        set_set("gstc_rate", f"{float(n_gstc):.2f}")
                        set_set("gateway_fee_rate", f"{float(n_gw):.2f}")
                        set_set("payout_change_fee", str(int(n_chg_fee)))
                        set_set("max_price_per_page", str(int(n_max_pp)))
                        set_set("words_per_page", str(int(n_wpp)))
                        set_set("wa_verify_enabled", "1" if wa_on else "0")
                        set_set("razorpay_key_id", rk.strip())
                        set_set("social_telegram", n_tg.strip())
                        set_set("social_instagram", n_ig.strip())
                        set_set("social_facebook", n_fb.strip())
                        if rs_sec.strip():
                            set_set("razorpay_key_secret", rs_sec.strip())
                        with db_session() as c:
                            log_admin_audit(c, "SETTINGS_UPDATE", "Financial & Platform", f"Sub={n_app_pct}/{n_auth_pct}%, MaxPg={n_max_pg_p}p, GSTC={n_gstc}%")
                        st.success("✅ सभी सेटिंग्स सुरक्षित रूप से सेव हो गईं!")
                        st.rerun()
        _adm_safe("Settings & Master Toggle Tab", _render_at8)