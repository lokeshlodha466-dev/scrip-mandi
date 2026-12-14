import inspect, os, re
import streamlit as st
import streamlit.components.v1 as components
from db_backend import (
    approve_order, approve_refund_with_reversal, check_rl, clean_phone, clear_rate_limit,
    create_otp, create_session, db_session, fail_rl, get_set, hash_pwd, init_db,
    is_unique_err, legacy_sha256, load_sample_data, log_adm, make_backup, now_str,
    push_notif, refund_demand_escrow, resolve_session, rzp_fetch_link, rzp_verify_sig,
    sanitize_and_validate_text, send_mail, set_set, today_str, upi_qr, validate_email,
    validate_pwd, verify_otp, verify_pwd,
)
from ui_theme import (
    FESTIVAL_ACCENTS, inject_mobile_theme, render_fixed_bottom_nav, render_fixed_topbar,
    render_floating_minicart,
)
from ai_notebook_tools import render_ai_notebook_studio
from tab_home_store import render_home_and_market
from tab_kdp_utkarsh_studio import render_kdp_and_utkarsh
from tab_orders_wallet_games import render_orders_wallet_and_games


def _is_falsey(val) -> bool:
    return str(val if val is not None else "0").strip().lower() in ("0", "false", "f", "none", "")


def _save_auth_state(role: str, uid: int, tok: str):
    """लॉगिन होने पर सेशन, URL और कुकी को एक साथ सुरक्षित सेट करता है"""
    st.session_state.stok = tok
    st.query_params["sid"] = tok
    st.session_state.pop("clear_cookie", None)
    st.session_state["pending_cookie"] = tok
    if role == "buyer":
        st.session_state.buyer_id = int(uid)
    elif role == "seller":
        st.session_state.seller_id = int(uid)
    elif role == "admin":
        st.session_state.is_admin = True
    try:
        log_adm("USER_LOGIN", role, int(uid), f"Session started at {now_str()}")
    except Exception:
        pass


def _logout_user(role: str):
    uid = st.session_state.get("buyer_id") if role == "buyer" else (st.session_state.get("seller_id") if role == "seller" else 1)
    try:
        log_adm("USER_LOGOUT", role, uid or 0, f"Session ended at {now_str()}")
    except Exception:
        pass
    if st.session_state.get("stok"):
        with db_session() as c:
            c.execute("DELETE FROM user_sessions WHERE token_hash=?", (legacy_sha256(st.session_state.stok),))
        st.session_state.stok = ""
    st.query_params.pop("sid", None)
    st.session_state.pop("pending_cookie", None)
    st.session_state["clear_cookie"] = True
    if role == "buyer":
        st.session_state.buyer_id = None
    elif role == "seller":
        st.session_state.seller_id = None
    else:
        st.session_state.is_admin = False
    st.rerun()


def _render_auth_card(role: str, client_fp: str):
    tbl, pcol = ("buyers", "password_hash") if role == "buyer" else ("sellers", "pin_hash")
    t1, t2 = st.tabs([f"🔑 {role.title()} Login", "🆕 Register (Email OTP)"])
    with t1:
        with st.form(f"au_l_{role}"):
            wa, pw = st.text_input("10-Digit Mobile*"), st.text_input("Password*", type="password")
            if st.form_submit_button("Login", type="primary"):
                cw, rk = clean_phone(wa), f"{role}:{clean_phone(wa)}:{client_fp}"
                okrl, ws = check_rl(rk)
                if not okrl:
                    st.error(f"🚫 {(ws+59)//60} min wait.")
                else:
                    with db_session() as c:
                        row = c.execute(f"SELECT * FROM {tbl} WHERE whatsapp=?", (cw,)).fetchone()
                    ok, _ = verify_pwd(pw, row[pcol]) if row else (False, False)
                    if row and ok and _is_falsey(row["is_blocked"]):
                        clear_rate_limit(rk)
                        tok = create_session(role, int(row["id"]), client_fp, hrs=24 * 30)
                        _save_auth_state(role, int(row["id"]), tok)
                        st.rerun()
                    else:
                        rem, _ = fail_rl(rk)
                        st.error(f"❌ Invalid (left: {rem})")
    with t2:
        em = st.text_input("Email for OTP*", key=f"reg_em_{role}")
        if st.button("📩 Send OTP", key=f"sotp_{role}") and validate_email(em):
            otp = create_otp(f"reg_{role}", em.strip().lower())
            if not send_mail(em, "Script Mandi (स्क्रिप्ट मंडी) OTP", f"Your OTP: {otp}") and get_set("demo_otp_preview", "0") == "1":
                st.warning(f"🧪 Demo OTP: `{otp}`")
            else:
                st.success("✅ OTP भेजा गया!")
        with st.form(f"au_r_{role}", clear_on_submit=True):
            nm, wa, otp_i, p1 = st.text_input("Name*"), st.text_input("10-Digit WhatsApp*"), st.text_input("6-Digit OTP*"), st.text_input("Strong Password*", type="password")
            upi = st.text_input("UPI ID*") if role == "seller" else ""
            if st.form_submit_button("✅ Verify & Register", type="primary"):
                cw = clean_phone(wa)
                okp, mp = validate_pwd(p1)
                oko, mo = verify_otp(f"reg_{role}", em.strip().lower(), otp_i)
                if not (nm.strip() and len(cw) == 10 and okp and oko):
                    st.error(mp if not okp else mo)
                elif role == "seller" and not upi.strip():
                    st.error("⚠️ कृपया UPI ID डालें।")
                else:
                    try:
                        with db_session() as c:
                            if role == "buyer":
                                c.execute(
                                    "INSERT INTO buyers (name,whatsapp,email,password_hash,super_coins,affiliate_code,referred_by_code,created_at) VALUES (?,?,?,?,25,?,?,?)",
                                    (nm.strip(), cw, em.strip(), hash_pwd(p1), f"SMB{cw[-4:]}", st.session_state.get("ref_code", ""), now_str()),
                                )
                            else:
                                c.execute(
                                    "INSERT INTO sellers (name,whatsapp,upi_id,pin_hash,email,affiliate_code,referred_by_code,created_at) VALUES (?,?,?,?,?,?,?,?)",
                                    (nm.strip(), cw, upi.strip(), hash_pwd(p1), em.strip(), f"SMS{cw[-4:]}", st.session_state.get("ref_code", ""), now_str()),
                                )
                        st.success("🎉 अकाउंट तैयार! अब Login करें।")
                    except Exception as exc:
                        st.error("❌ यह मोबाइल नंबर पहले से रजिस्टर्ड है।" if is_unique_err(exc) else f"❌ रजिस्ट्रेशन त्रुटि: {exc}")


def _render_menu_admin_legal(client_fp: str, stretch_kw: dict):
    sec = st.radio("Menu:", ["👤 Account", "💬 Private Chat & TG", "🛡️ Admin", "📘 Legal & 24x7"], horizontal=True)
    if sec.startswith("👤"):
        st.session_state.data_saver = st.checkbox("📶 4GB RAM Data Saver Mode", value=st.session_state.get("data_saver", False))
        st.info("📲 Chrome -> 'Add to Home screen' से Script Mandi (स्क्रिप्ट मंडी) को मोबाइल ऐप की तरह इंस्टॉल करें!")
        r_pick = st.radio("Role:", ["buyer", "seller"], horizontal=True)
        if st.session_state.get(f"{r_pick}_id"):
            with db_session() as c:
                u = c.execute(f"SELECT * FROM {'buyers' if r_pick=='buyer' else 'sellers'} WHERE id=?", (int(st.session_state[f"{r_pick}_id"]),)).fetchone()
            if u:
                st.success(f"✅ Logged in: **{u['name']}** (`{u['whatsapp']}`)")
                qrb, _ = upi_qr(get_set("admin_upi"), 99, f"Store_{u['name']}")
                if qrb:
                    st.download_button("🪪 Download Store QR Card", qrb, "ScriptMandi_Card.png")
            if st.button("🚪 Logout", key=f"lg_{r_pick}"):
                _logout_user(r_pick)
        else:
            _render_auth_card(r_pick, client_fp)

    elif sec.startswith("💬"):
        st.markdown("#### 💬 Private Direct Chat (Strictly Isolated)")
        ukey = sender_display = ""
        msgs, chans, sellers = [], [], []
        with db_session() as c:
            if st.session_state.get("buyer_id"):
                br = c.execute("SELECT id,name FROM buyers WHERE id=?", (int(st.session_state.buyer_id),)).fetchone()
                if br:
                    ukey, sender_display = f"buyer:{br['id']}", br["name"]
            elif st.session_state.get("seller_id"):
                sr = c.execute("SELECT id,name FROM sellers WHERE id=?", (int(st.session_state.seller_id),)).fetchone()
                if sr:
                    ukey, sender_display = f"seller:{sr['id']}", sr["name"]
            if ukey:
                sellers = c.execute(
                    "SELECT id,name FROM sellers WHERE LOWER(COALESCE(CAST(is_blocked AS TEXT), '0')) IN ('0', 'false', 'f', '')"
                ).fetchall()
                rec_opts = {"admin": "🛡️ Admin Support", **{f"seller:{s['id']}": f"✍️ {s['name']}" for s in sellers}}
                rec_key = st.selectbox("प्राप्तकर्ता चुनें:", list(rec_opts.keys()), format_func=lambda k: rec_opts[k])
                msgs = c.execute(
                    "SELECT * FROM direct_messages WHERE (sender_key=? AND receiver_key=?) OR (sender_key=? AND receiver_key=?) ORDER BY id DESC LIMIT 15",
                    (ukey, rec_key, rec_key, ukey),
                ).fetchall()
            chans = c.execute("SELECT * FROM tg_channels ORDER BY id DESC").fetchall()
        if not ukey:
            st.warning("🔒 Private Chat के लिए कृपया Account टैब में लॉगिन करें।")
        else:
            for m in msgs:
                st.caption(f"{'✓✓' if not _is_falsey(m['is_read']) else '✓'} **{m['sender_name']}**: {m['message']}")
            with st.form("dm_f", clear_on_submit=True):
                msg_in = st.text_input("निजी संदेश लिखें:")
                if st.form_submit_button("Send") and msg_in.strip():
                    ok, warn, cm = sanitize_and_validate_text(msg_in, "चैट")
                    if not ok:
                        st.error(warn)
                    else:
                        with db_session() as c:
                            c.execute(
                                "INSERT INTO direct_messages (sender_key,receiver_key,sender_name,message,is_read,created_at) VALUES (?,?,?,?,1,?)",
                                (ukey, rec_key, sender_display, cm, now_str()),
                            )
                        st.rerun()
        for ch in chans:
            st.info(f"📢 **{ch['title']}** — {ch['description']}")

    elif sec.startswith("🛡️"):
        if not st.session_state.get("is_admin"):
            sh = get_set("admin_pass_hash", "")
            rk = f"admin:{client_fp}"
            okrl, ws = check_rl(rk)
            if not okrl:
                st.error(f"🚫 Admin लॉगिन {(ws+59)//60} मिनट के लिए लॉक है।")
                return
            with st.form("adml"):
                pw = st.text_input("Admin Password" + (" (Set New Strong Password)" if not sh else ""), type="password")
                if st.form_submit_button("🔐 Admin Login", type="primary"):
                    if not sh and validate_pwd(pw)[0]:
                        set_set("admin_pass_hash", hash_pwd(pw))
                        tok = create_session("admin", 1, client_fp, hrs=24 * 30)
                        _save_auth_state("admin", 1, tok)
                        st.rerun()
                    elif sh and verify_pwd(pw, sh)[0]:
                        clear_rate_limit(rk)
                        tok = create_session("admin", 1, client_fp, hrs=24 * 30)
                        _save_auth_state("admin", 1, tok)
                        st.rerun()
                    else:
                        rem, _ = fail_rl(rk)
                        st.error(f"❌ Invalid / Weak password (शेष: {rem})")
        else:
            a1, a2 = st.columns([3, 1])
            a1.success("✅ Admin Mode Active")
            if a2.button("🚪 Logout", key="adm_lg"):
                _logout_user("admin")
            at1, at2, at3, at4, at5 = st.tabs(["🔔 Orders/KYC", "💸 Payouts", "📝 Scripts", "🎫 Support/Escrow", "⚙️ System"])
            with db_session() as c:
                pnd_o = c.execute("SELECT * FROM orders WHERE LOWER(COALESCE(CAST(payment_status AS TEXT), ''))='pending' ORDER BY id DESC").fetchall()
                pnd_k = c.execute("SELECT * FROM users_kyc WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='pending' ORDER BY id DESC").fetchall()
                pnd_p = c.execute("SELECT * FROM payout_requests WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='pending' ORDER BY id DESC").fetchall()
                pnd_s = c.execute("SELECT * FROM scripts WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='pending' ORDER BY id DESC").fetchall()
                pnd_r = c.execute("SELECT * FROM refund_requests WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='pending' ORDER BY id DESC").fetchall()
                pnd_d = c.execute("SELECT * FROM disputes WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='open' ORDER BY id DESC").fetchall()
                esc_d = c.execute("SELECT * FROM demand_posts WHERE LOWER(COALESCE(CAST(escrow_status AS TEXT), ''))='held' ORDER BY id DESC").fetchall()
            with at1:
                for o in pnd_o:
                    if st.button(f"✅ Approve Order #{o['id']} (₹{o['amount']} UTR:{o['utr_number']})", key=f"ao_{o['id']}"):
                        approve_order(int(o["id"]))
                        st.rerun()
                for k in pnd_k:
                    kid = int(k["id"])
                    c1, c2 = st.columns([3, 1])
                    c1.write(f"🪪 KYC #{kid} ({k['user_role']} #{k['user_id']}) PAN:`{k['pan_number']}` UPI:`{k['upi_id']}`")
                    if c2.button("✅Verify", key=f"kv_{kid}"):
                        with db_session() as c:
                            c.execute("UPDATE users_kyc SET status='verified' WHERE id=?", (kid,))
                        st.rerun()
                    if c2.button("❌Reject", key=f"kr_{kid}"):
                        with db_session() as c:
                            c.execute("UPDATE users_kyc SET status='rejected' WHERE id=?", (kid,))
                        st.rerun()
            with at2:
                for p in pnd_p:
                    pid = int(p["id"])
                    with st.container(border=True):
                        st.write(f"💸 #{pid} **{p['seller_name']}** ({p['user_role']}) ₹{p['requested_amount']} | `{p['seller_upi']}`")
                        c1, c2 = st.columns(2)
                        if c1.button("✅ Mark Paid", key=f"pp_{pid}", type="primary"):
                            with db_session() as c:
                                c.execute("UPDATE payout_requests SET status='paid',processed_at=? WHERE id=?", (now_str(), pid))
                            st.rerun()
                        if c2.button("❌ Reject & Refund Wallet", key=f"pr_{pid}"):
                            with db_session() as c:
                                c.execute("UPDATE payout_requests SET status='rejected',processed_at=? WHERE id=?", (now_str(), pid))
                                tbl = "buyers" if p["user_role"] == "buyer" else "sellers"
                                c.execute(f"UPDATE {tbl} SET wallet_balance=wallet_balance+? WHERE id=?", (int(p["requested_amount"]), int(p["seller_id"])))
                            st.rerun()
            with at3:
                for s in pnd_s:
                    sid = int(s["id"])
                    b1, b2 = st.columns(2)
                    if b1.button(f"✅ Approve #{sid} {s['title'][:18]}", key=f"as_{sid}"):
                        with db_session() as c:
                            c.execute("UPDATE scripts SET status='approved' WHERE id=?", (sid,))
                        st.rerun()
                    if b2.button(f"🚩 DMCA Strike #{sid}", key=f"dmca_{sid}"):
                        with db_session() as c:
                            c.execute("UPDATE scripts SET status='rejected',rejection_reason='DMCA Strike' WHERE id=?", (sid,))
                            c.execute("UPDATE sellers SET strike_count=strike_count+1 WHERE id=?", (int(s["seller_id"]),))
                        st.rerun()
            with at4:
                for rf in pnd_r:
                    if st.button(f"💸 Approve Refund + Reversal #{rf['id']} (₹{rf['amount']})", key=f"rf_{rf['id']}"):
                        approve_refund_with_reversal(int(rf["id"]))
                        st.rerun()
                for ed in esc_d:
                    if st.button(f"🔙 Refund Escrow Demand #{ed['id']} (₹{ed['escrow_amount']})", key=f"edr_{ed['id']}"):
                        refund_demand_escrow(int(ed["id"]))
                        st.rerun()
                for dp in pnd_d:
                    dpid = int(dp["id"])
                    with st.form(f"adp_{dpid}"):
                        st.write(f"🎫 #{dpid} {dp['subject']}: {dp['message']}")
                        rp = st.text_input("Admin Reply*")
                        if st.form_submit_button("Resolve") and rp.strip():
                            with db_session() as c:
                                c.execute("UPDATE disputes SET admin_reply=?,status='resolved' WHERE id=?", (rp.strip(), dpid))
                            st.rerun()
            with at5:
                c1, c2 = st.columns(2)
                if c1.button("🧪 Sample Data", type="primary", **stretch_kw):
                    st.success(load_sample_data())
                    st.rerun()
                if c2.button("💾 DB Backup", **stretch_kw):
                    st.success(f"Saved: {make_backup('admin')}")
                if st.button("🏆 Announce Mega Gift #1 Winner & Reset Season"):
                    with db_session() as c:
                        win = c.execute("SELECT id,name,super_coins FROM buyers ORDER BY super_coins DESC LIMIT 1").fetchone()
                        if win:
                            push_notif("buyer", int(win["id"]), "🏆 MEGA GIFT WINNER!", f"बधाई {win['name']}! आप {win['super_coins']} Coins के साथ सीज़न विजेता बने!")
                            log_adm("MEGA_GIFT_WINNER", "buyer", int(win["id"]), f"{win['name']} ({win['super_coins']} coins)")
                            c.execute("UPDATE buyers SET super_coins=0")
                            st.success("🎉 विजेता घोषित व नया सीज़न शुरू!")
                with st.form("adm_st"):
                    gk = st.text_input("Gemini API Key (Server Only)", value="", type="password")
                    aw = st.text_input("Admin WhatsApp", value=get_set("admin_whatsapp", "9876543210"))
                    mp = st.number_input("Min Payout ₹", 10, 10000, int(get_set("min_payout_amount", "100") or 100))
                    fest_opts = list(FESTIVAL_ACCENTS.keys())
                    cur_fest = get_set("festival_theme", "default")
                    fest = st.selectbox("Festival Theme", fest_opts, index=fest_opts.index(cur_fest) if cur_fest in fest_opts else 0)
                    rk_id = st.text_input("Razorpay Key ID", value=get_set("razorpay_key_id", ""))
                    rk_sec = st.text_input("Razorpay Key Secret", value="", type="password")
                    if st.form_submit_button("Save Settings", type="primary"):
                        if gk.strip():
                            set_set("gemini_api_key", gk.strip())
                        if rk_sec.strip():
                            set_set("razorpay_key_secret", rk_sec.strip())
                        set_set("razorpay_key_id", rk_id.strip())
                        set_set("admin_whatsapp", clean_phone(aw))
                        set_set("min_payout_amount", str(int(mp)))
                        set_set("festival_theme", fest)
                        st.success("✅ Saved!")
                        st.rerun()

    else:
        st.markdown("**About Us:** Script Mandi (स्क्रिप्ट मंडी) क्रिएटर्स का 100% सुरक्षित डिजिटल मार्केटप्लेस है।\n**Terms & Privacy:** PBKDF2 पासवर्ड सुरक्षा, डिजिटल अनलॉक के बाद No-Refund।")
        with st.form("sup_t", clear_on_submit=True):
            sub, msg = st.text_input("24x7 Support Ticket Subject*"), st.text_area("Message*")
            if st.form_submit_button("📩 Submit Ticket", type="primary") and sub.strip() and msg.strip():
                ok, w, _ = sanitize_and_validate_text(sub + " " + msg, "टिकट")
                if not ok:
                    st.error(w)
                else:
                    with db_session() as c:
                        c.execute("INSERT INTO disputes (user_role,user_name,user_contact,category,subject,message,created_at) VALUES ('user','User','verified','24x7',?,?,?)", (sub.strip(), msg.strip(), now_str()))
                    st.success("✅ 24x7 Support Ticket दर्ज!")


def main():
    st.set_page_config(page_title="Script Mandi (स्क्रिप्ट मंडी)", page_icon="🎬", layout="centered", initial_sidebar_state="collapsed")
    stretch_kw = {"width": "stretch"} if "width" in inspect.signature(st.button).parameters else {"use_container_width": True}
    rsec = {}
    try:
        for k in ("ADMIN_PASSWORD", "DATABASE_URL", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET"):
            if k in st.secrets:
                rsec[k] = str(st.secrets[k])
    except Exception:
        pass
    init_db(rsec.get("ADMIN_PASSWORD") or os.getenv("SCRIPT_MANDI_ADMIN_PASS", ""), rsec.get("DATABASE_URL", ""))

    for k, v in {"nav_page": "Home", "cart": [], "cart_addons": set(), "resell_ctx": {}, "unlocked": {}, "buyer_id": None, "seller_id": None, "is_admin": False, "stok": "", "ref_code": "", "data_saver": False, "client_fp": "local"}.items():
        if k not in st.session_state:
            st.session_state[k] = v

    qp = st.query_params
    if "ref" in qp and not st.session_state.ref_code:
        st.session_state.ref_code = str(qp["ref"])
    if "resell" in qp and "script" in qp and str(qp["resell"]).isdigit() and str(qp["script"]).isdigit():
        st.session_state.resell_ctx = {"resell_id": int(qp["resell"]), "script_id": int(qp["script"]), "margin": int(qp.get("margin", 0)) if str(qp.get("margin", 0)).isdigit() else 0}

    # 1. URL से सेशन रीस्टोर करें
    if "sid" in qp and not (st.session_state.buyer_id or st.session_state.seller_id or st.session_state.is_admin):
        s_tok = str(qp["sid"])
        rl, uid = resolve_session(s_tok)
        if rl == "buyer":
            st.session_state.buyer_id = int(uid)
            st.session_state.stok = s_tok
        elif rl == "seller":
            st.session_state.seller_id = int(uid)
            st.session_state.stok = s_tok
        elif rl == "admin":
            st.session_state.is_admin = True
            st.session_state.stok = s_tok
        else:
            st.query_params.pop("sid", None)

    # 2. कुकी से ऑटो-लॉगिन (जब URL में sid न हो)
    if "sid" not in qp and not (st.session_state.buyer_id or st.session_state.seller_id or st.session_state.is_admin):
        try:
            c_tok = st.context.cookies.get("idb_sid")
        except Exception:
            c_tok = None
        if c_tok:
            rl, uid = resolve_session(str(c_tok))
            if rl in ("buyer", "seller", "admin"):
                _save_auth_state(rl, int(uid), str(c_tok))

    # 3. हर री-रन पर URL में sid को सिंक रखें ताकि बटन क्लिक से लॉगआउट न हो
    if st.session_state.get("stok") and (st.session_state.buyer_id or st.session_state.seller_id or st.session_state.is_admin):
        if st.query_params.get("sid") != st.session_state.stok:
            st.query_params["sid"] = st.session_state.stok

    if "razorpay_payment_link_id" in qp and "razorpay_payment_link_status" in qp:
        pl, pst = str(qp.get("razorpay_payment_link_id", "")), str(qp.get("razorpay_payment_link_status", ""))
        pref, ppid, psig = str(qp.get("razorpay_payment_link_reference_id", "")), str(qp.get("razorpay_payment_id", "")), str(qp.get("razorpay_signature", ""))
        with db_session() as c:
            b_ords = c.execute(
                "SELECT * FROM orders WHERE gateway_order_id=? AND LOWER(COALESCE(CAST(payment_status AS TEXT), ''))='pending'",
                (pl,),
            ).fetchall()
        if b_ords:
            ok_a, ldata = rzp_fetch_link(pl, rsec)
            if (rzp_verify_sig(pl, pref, pst, ppid, psig, rsec) and pst == "paid") or (ok_a and ldata.get("status") == "paid"):
                pf = ppid or (ldata.get("payments") or [{}])[0].get("payment_id") or pl
                for idx, bo in enumerate(b_ords, 1):
                    u_final = pf if len(b_ords) == 1 else f"{pf}-{idx}"
                    approve_order(int(bo["id"]), pf, u_final)
                    st.session_state.unlocked[int(bo["script_id"])] = bo["buyer_name"]
                st.success("🎉 Razorpay पेमेंट सफल व सभी आइटम अनलॉक!")
                for rk in ("razorpay_payment_link_id", "razorpay_payment_link_status", "razorpay_payment_link_reference_id", "razorpay_payment_id", "razorpay_signature"):
                    st.query_params.pop(rk, None)

    fest = get_set("festival_theme", "default")
    inject_mobile_theme(fest, st.session_state.data_saver)

    coins, wallet, is_vip, unread, unread_rows, act_role, act_uid = 0, 0, False, 0, [], "", None
    with db_session() as c:
        if st.session_state.buyer_id:
            act_role, act_uid = "buyer", int(st.session_state.buyer_id)
            u = c.execute("SELECT super_coins,wallet_balance,vip_until FROM buyers WHERE id=?", (act_uid,)).fetchone()
            if u:
                coins, wallet, is_vip = int(u["super_coins"]), int(u["wallet_balance"]), bool(u["vip_until"] and str(u["vip_until"]) >= today_str())
        elif st.session_state.seller_id:
            act_role, act_uid = "seller", int(st.session_state.seller_id)
            u = c.execute("SELECT super_coins,wallet_balance FROM sellers WHERE id=?", (act_uid,)).fetchone()
            if u:
                coins, wallet = int(u["super_coins"]), int(u["wallet_balance"])
        if act_role and act_uid:
            unread_rows = c.execute(
                "SELECT title,message,created_at FROM notifications "
                "WHERE user_role=? AND user_id=? AND LOWER(COALESCE(CAST(is_read AS TEXT), '0')) IN ('0', 'false', 'f', '') "
                "ORDER BY id DESC LIMIT 10",
                (act_role, act_uid),
            ).fetchall()
            unread = len(unread_rows)
        cart_ids = [int(i) for i in st.session_state.cart if str(i).isdigit()]
        ct_tot = sum(int(x["price"]) for x in c.execute(f"SELECT price FROM scripts WHERE id IN ({','.join('?' for _ in cart_ids)})", tuple(cart_ids)).fetchall()) if cart_ids else 0
        ct_tot += 49 * len(st.session_state.cart_addons)
        r_ctx = st.session_state.get("resell_ctx") or {}
        if r_ctx.get("resell_id") and r_ctx.get("script_id") in cart_ids:
            ct_tot += int(r_ctx.get("margin", 0))

    render_fixed_topbar(fest, coins, wallet, is_vip, unread)
    if unread > 0 and act_role and act_uid:
        with st.expander(f"🔔 आपके पास {unread} नए नोटिफिकेशन हैं"):
            for nf in unread_rows:
                st.info(f"**{nf['title']}** — {nf['message']} ({nf['created_at']})")
            if st.button("✅ Mark All Read", key="mark_all_read", type="primary"):
                with db_session() as c:
                    c.execute(
                        "UPDATE notifications SET is_read=1 WHERE user_role=? AND user_id=? AND LOWER(COALESCE(CAST(is_read AS TEXT), '0')) IN ('0', 'false', 'f', '')",
                        (act_role, act_uid),
                    )
                st.rerun()

    pg = st.session_state.nav_page
    if pg == "Home":
        render_home_and_market(stretch_kw)
    elif pg in ("Studio", "KDP"):
        render_kdp_and_utkarsh(stretch_kw)
    elif pg == "AI":
        render_ai_notebook_studio(f"u:{st.session_state.buyer_id or st.session_state.seller_id or 'g'}", stretch_kw)
    elif pg == "Wallet":
        render_orders_wallet_and_games(rsec, stretch_kw)
    elif pg == "Orders":
        og_sub = st.radio(
            "Orders, Chat & Games:",
            ["🎮 Orders & Games", "💬 Account, Chat & Admin"],
            horizontal=True,
            key="orders_games_sub",
        )
        if og_sub.startswith("🎮"):
            render_orders_wallet_and_games(rsec, stretch_kw)
        else:
            _render_menu_admin_legal(st.session_state.client_fp, stretch_kw)
    else:
        _render_menu_admin_legal(st.session_state.client_fp, stretch_kw)

    render_floating_minicart(len(st.session_state.cart), ct_tot)
    render_fixed_bottom_nav(pg, stretch_kw)

    # पक्की कुकी सिंक (लॉगिन रहने पर हर बार अपडेट करें ताकि री-रन में मिस न हो)
    if st.session_state.pop("clear_cookie", False):
        components.html(
            "try{window.parent.document.cookie='idb_sid=; path=/; max-age=0; SameSite=Lax';}catch(e){}document.cookie='idb_sid=; path=/; max-age=0; SameSite=Lax';",
            height=0,
        )
    elif st.session_state.get("stok"):
        ptok = re.sub(r"[^A-Za-z0-9_-]", "", str(st.session_state.get("stok")))
        components.html(
            f"try{{window.parent.document.cookie='idb_sid={ptok}; path=/; max-age=2592000; SameSite=Lax';}}catch(e){{}}document.cookie='idb_sid={ptok}; path=/; max-age=2592000; SameSite=Lax';",
            height=0,
        )


if __name__ == "__main__":
    main()
# END OF app.py