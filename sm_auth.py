import hashlib, hmac, math, re, secrets, time, urllib.parse
from datetime import datetime
import streamlit as st

try:
    from streamlit_cookies_controller import CookieController
    HAS_COOKIE = True
except ImportError:
    CookieController = None
    HAS_COOKIE = False

from sm_config import (
    FAIL_LOCK_SECONDS, IST_TZ, MAX_USERS_LIMIT, POLICY_TEXTS, clean_phone,
    now_ist, now_str, rget, safe_int, spinner_html,
)
from sm_db import (
    db_insert, db_session, get_set, get_sub_plan, hash_pwd, log_security_evidence, verify_pwd,
)

def render_all_policies_block():
    for title, key in (
        ("🏢 About Us", "about"),
        ("📞 Contact Us", "contact"),
        ("📜 Terms & Conditions", "terms"),
        ("🔒 Privacy Policy", "privacy"),
        ("💸 Refund & Cancellation Policy", "refund"),
    ):
        st.markdown(f"**{title}**\n\n{POLICY_TEXTS[key]}\n\n---")

def render_policies_footer(user=None, go_page_cb=None):
    st.write("---")
    if go_page_cb:
        fc1, fc2 = st.columns(2)
        fc1.button("⚖️ Copyright Claim & Policy", key="ftr_cpy_btn", on_click=go_page_cb, args=("copyright_portal",), use_container_width=True)
        fc2.button("🎧 Help Desk (Admin को संदेश)", key="ftr_hlp_btn", on_click=go_page_cb, args=("help_desk",), use_container_width=True)
    with st.expander("🏢 About Us & Contact Us"):
        st.markdown(POLICY_TEXTS["about"] + "\n\n" + POLICY_TEXTS["contact"])
    with st.expander("📜 Terms & Conditions"):
        st.markdown(POLICY_TEXTS["terms"])
    with st.expander("🔒 Privacy Policy"):
        st.markdown(POLICY_TEXTS["privacy"])
    with st.expander("💸 Refund & Cancellation Policy"):
        st.markdown(POLICY_TEXTS["refund"])
    st.markdown(
        '<div class="sm-dark-footer">'
        '<div style="font-size:1rem;font-weight:800;">Script <span style="color:#FF9900;">Mandi</span> — Digital eBook Store</div>'
        '<div style="font-size:0.78rem;color:#D1D5DB;margin-top:4px;">About Us • Contact Us • Terms & Conditions • Privacy Policy • Refund Policy</div>'
        '<div style="font-size:0.74rem;color:#9CA3AF;margin-top:4px;">📧 lokeshlodha466@gmail.com | 📍 Lokesh Kumar, राजस्थान, भारत</div>'
        '</div>',
        unsafe_allow_html=True,
    )

def mask_phone(p: str) -> str:
    d = clean_phone(p)
    return f"+91 XXXXXX{d[-4:]}" if len(d) == 10 else "-"

def mask_upi(u: str) -> str:
    s = str(u or "").strip()
    if "@" not in s:
        return "-"
    l, r = s.split("@", 1)
    return f"{l[:4]}XXXX@{r}" if len(l) > 4 else f"{l[:1]}XXX@{r}"

def validate_indian_phone(raw_p: str) -> tuple[bool, str]:
    digits = re.sub(r"\D", "", str(raw_p or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if not re.match(r"^[6-9]\d{9}$", digits):
        return False, "⚠️ कृपया +91 के साथ 6, 7, 8 या 9 से शुरू होने वाला असली 10-अंकों का नंबर डालें।"
    if len(set(digits)) == 1 or digits in ("9876543210", "9876543211", "6789012345", "9123456780", "8765432109") or digits == digits[:2] * 5:
        return False, "🚫 नकली या क्रमबद्ध मोबाइल नंबर अमान्य है।"
    return True, digits

def check_session_lock(scope: str = "auth") -> tuple[bool, int]:
    rem = int(st.session_state.get(f"_lock_until_{scope}", 0) or 0) - int(time.time())
    return (rem > 0), max(0, rem)

def record_failed_attempt(scope: str = "auth", user_id: int = 0) -> str:
    cnt = int(st.session_state.get(f"_fail_cnt_{scope}", 0) or 0) + 1
    st.session_state[f"_fail_cnt_{scope}"] = cnt
    if cnt >= 5:
        lock_ts = int(time.time()) + FAIL_LOCK_SECONDS
        st.session_state[f"_lock_until_{scope}"], st.session_state[f"_fail_cnt_{scope}"] = lock_ts, 0
        if user_id:
            with db_session() as c:
                c.execute("UPDATE sm_users SET login_fail_count=5, lock_until_ts=? WHERE id=?", (lock_ts, int(user_id)))
        return "🔒 लगातार 5 गलत प्रयास! सुरक्षा कारणों से 15 मिनट के लिए लॉक किया गया।"
    return f"❌ गलत विवरण! (बाकी प्रयास: {5 - cnt})"

def reset_failed_attempts(scope: str = "auth", user_id: int = 0):
    st.session_state[f"_fail_cnt_{scope}"], st.session_state[f"_lock_until_{scope}"] = 0, 0
    if user_id:
        with db_session() as c:
            c.execute("UPDATE sm_users SET login_fail_count=0, lock_until_ts=0 WHERE id=?", (int(user_id),))

def trigger_google_login():
    if not hasattr(st, "login"):
        st.warning("⚠️ इस सर्वर वर्जन में Google Login उपलब्ध नहीं है। कृपया ईमेल/मोबाइल से Login करें।")
        return
    try:
        has_auth = "auth" in st.secrets
    except Exception:
        has_auth = False
    if not has_auth:
        st.warning("⚠️ Google Login के लिए सर्वर पर OAuth Secrets सेट नहीं हैं। कृपया ईमेल/मोबाइल से Login करें।")
        return
    try:
        st.login()
    except Exception:
        st.warning("⚠️ Google Login अभी उपलब्ध नहीं है। कृपया ईमेल/मोबाइल और पासवर्ड से Login करें।")

_sign_secret = lambda: get_set("cookie_secret", "") or "sm_fallback_secret_key"

def make_auth_token(sub: str, days: int = 7) -> str:
    msg = f"{sub}:{int(time.time()) + days * 86400}"
    sig = hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()
    return f"{msg}:{sig}"

def verify_auth_token(token: str, expected_prefix: str = "") -> str:
    try:
        sub, exp_s, sig = str(token).rsplit(":", 2)
        if int(exp_s) < int(time.time()):
            return ""
        if expected_prefix and not sub.startswith(expected_prefix):
            return ""
        expected_sig = hmac.new(_sign_secret().encode(), f"{sub}:{exp_s}".encode(), hashlib.sha256).hexdigest()
        return sub if hmac.compare_digest(sig, expected_sig) else ""
    except Exception:
        return ""

def make_page_read_token(uid: int, sid: int, page_no: int) -> str:
    ts = int(time.time())
    msg = f"{int(uid)}:{int(sid)}:{int(page_no)}:{ts}"
    sig = hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()[:24]
    return f"{msg}:{sig}"

def verify_page_read_token(token: str, uid: int, sid: int, page_no: int) -> tuple[bool, int]:
    try:
        u_s, s_s, p_s, ts_s, sig = str(token).split(":", 4)
        if int(u_s) != int(uid) or int(s_s) != int(sid) or int(p_s) != int(page_no):
            return False, 0
        msg = f"{u_s}:{s_s}:{p_s}:{ts_s}"
        expected = hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(sig, expected):
            return False, 0
        return True, max(0, int(time.time()) - int(ts_s))
    except Exception:
        return False, 0

def invalidate_user_cache():
    st.session_state.pop("_cached_user_row", None)
    st.session_state.pop("_cached_user_ts", None)

def get_current_user(get_cookie_fn=None):
    u_obj = getattr(st, "user", None)
    g_email = str(getattr(u_obj, "email", "") or "").strip().lower() if (u_obj and getattr(u_obj, "is_logged_in", False)) else ""
    tok_uid, tok_dtok = None, ""
    if not g_email:
        tok = st.session_state.get("_local_auth_tok") or (get_cookie_fn("sm_usr") if get_cookie_fn else "")
        sub = verify_auth_token(tok, "u_") if tok else ""
        if sub:
            parts = sub[2:].split(":", 1)
            tok_uid = safe_int(parts[0], 0) or None
            tok_dtok = parts[1] if len(parts) > 1 else ""
    if not g_email and not tok_uid:
        return None, ""

    cached, cts = st.session_state.get("_cached_user_row"), float(st.session_state.get("_cached_user_ts", 0.0) or 0.0)
    if cached and (time.time() - cts) < 120:
        if (g_email and str(cached.get("email", "")).lower() == g_email) or (tok_uid and int(cached["id"]) == tok_uid):
            if tok_dtok and not st.session_state.get("_my_dev_tok"):
                st.session_state["_my_dev_tok"] = tok_dtok
            return cached, ""

    out = None
    with db_session() as c:
        if g_email:
            row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
            if row:
                out = dict(row)
                if not st.session_state.get("_g_session_bound"):
                    dtok = secrets.token_hex(10)
                    c.execute("UPDATE sm_users SET active_device_token=? WHERE id=?", (dtok, int(out["id"])))
                    out["active_device_token"] = dtok
                    st.session_state["_my_dev_tok"], st.session_state["_g_session_bound"] = dtok, True
            else:
                if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT:
                    return None, "रजिस्ट्रेशन सीमा पूरी हो चुकी है।"
                g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
                dtok = secrets.token_hex(10)
                nid = db_insert(
                    c,
                    "INSERT INTO sm_users (name,whatsapp,email,upi_id,password_hash,active_device_token,created_at) VALUES (?,?,?,'',?,?,?)",
                    (g_name, f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}", g_email, hash_pwd(secrets.token_hex(16)), dtok, now_str()),
                )
                st.session_state["_my_dev_tok"], st.session_state["_g_session_bound"] = dtok, True
                out = dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone())
        elif tok_uid:
            row = c.execute("SELECT * FROM sm_users WHERE id=?", (tok_uid,)).fetchone()
            if row:
                out = dict(row)
                if tok_dtok:
                    st.session_state["_my_dev_tok"] = tok_dtok

    if not out:
        return None, ""
    st.session_state["_cached_user_row"], st.session_state["_cached_user_ts"] = out, time.time()
    return out, ""

def security_guard(user) -> tuple[bool, str]:
    if not user:
        return True, ""
    if safe_int(rget(user, "is_banned", 0), 0) == 1:
        return False, "🚫 आपका अकाउंट नियम उल्लंघन (Zero-Tolerance Policy) के कारण स्थायी रूप से प्रतिबंधित है।"
    db_tok = str(rget(user, "active_device_token", "") or "")
    my_tok = str(st.session_state.get("_my_dev_tok", "") or "")
    if db_tok and my_tok and db_tok != my_tok:
        return False, "⚠️ यह अकाउंट किसी दूसरे डिवाइस पर लॉगिन हुआ है। सुरक्षा हेतु यह सत्र लॉक किया गया — कृपया दोबारा लॉगिन करें।"

    pt = safe_int(rget(user, "plan_tier", 0), 0)
    exp_s = str(rget(user, "sub_expires_at", "") or "").strip()
    if pt > 0 and exp_s:
        try:
            if IST_TZ.localize(datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S")) <= now_ist():
                with db_session() as c:
                    c.execute("UPDATE sm_users SET plan_tier=0, sub_expires_at='' WHERE id=?", (int(user["id"]),))
                    log_security_evidence(c, user["id"], user["name"], user["whatsapp"], db_tok, "SUB_EXPIRED_LOCK", f"Plan Tier {pt}", 0, "Auto-locked to FREE on expiry")
                user["plan_tier"], user["sub_expires_at"] = 0, ""
                invalidate_user_cache()
        except Exception:
            pass
    return True, ""

def has_active_sub(u) -> tuple[bool, dict, str]:
    if not u:
        return False, {}, ""
    pt = safe_int(rget(u, "plan_tier", 0), 0)
    exp_s = str(rget(u, "sub_expires_at", "") or "").strip()
    if pt <= 0 or not exp_s:
        return False, {}, ""
    try:
        exp_dt = IST_TZ.localize(datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S"))
        if exp_dt > now_ist():
            pl = get_sub_plan(pt)
            rem = exp_dt - now_ist()
            rem_txt = f"{rem.days} दिन {rem.seconds//3600} घंटे" if rem.days > 0 else f"{rem.seconds//3600} घंटे {(rem.seconds%3600)//60} मिनट"
            return True, pl, f"{pl.get('name', 'Plan')} • शेष: {rem_txt} ({exp_dt.strftime('%d-%m-%Y %I:%M %p')})"
    except Exception:
        pass
    return False, {}, ""

def _red_warn(txt: str):
    st.markdown(f'<div style="background:#FEF2F2;border:1.5px solid #DC2626;color:#B91C1C;font-weight:700;border-radius:10px;padding:0.55rem 0.85rem;margin:0.35rem 0;">{txt}</div>', unsafe_allow_html=True)

def render_login_with_consent(key_pfx: str, set_cookie_fn=None):
    is_locked, rem_s = check_session_lock("auth")
    if is_locked:
        st.error(f"🔒 लॉगिन {math.ceil(rem_s/60)} मिनट के लिए लॉक है।")
        return

    t_log, t_reg, t_fgt = st.tabs(["🔐 Login", "🆕 Register (नया खाता)", "🔑 Forgot Password"])
    with t_log:
        em_ph = st.text_input("ईमेल या +91 मोबाइल नंबर*", key=f"{key_pfx}_lem")
        pw_l = st.text_input("पासवर्ड (≥6 अक्षर)*", type="password", key=f"{key_pfx}_lpw")
        cb1 = st.checkbox("मैं सभी नियम और शर्तें (Terms & Conditions) स्वीकार करता हूँ।", key=f"{key_pfx}_ltnc")
        cb2 = st.checkbox("मैं गोपनीयता नीति (Privacy Policy) और नो-रिफंड नीति से सहमत हूँ।", key=f"{key_pfx}_lpriv")
        with st.expander("नियम, शर्तें और गोपनीयता नीति पढ़ें"):
            render_all_policies_block()
        c1, c2 = st.columns(2)
        if c1.button("🔐 Login करें", key=f"{key_pfx}_lbtn", type="primary", use_container_width=True):
            if not (cb1 and cb2):
                _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            elif len(pw_l.strip()) < 6 or not em_ph.strip():
                st.error("⚠️ सही ईमेल/मोबाइल व ≥6 अक्षर का पासवर्ड डालें।")
            else:
                ph_slot = st.empty()
                ph_slot.markdown(spinner_html("अकाउंट सत्यापित हो रहा है..."), unsafe_allow_html=True)
                v_in, cp = em_ph.strip(), clean_phone(em_ph)
                with db_session() as c:
                    u = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?) OR whatsapp=?", (v_in.lower(), cp or v_in)).fetchone()
                if not u or not verify_pwd(pw_l.strip(), u["password_hash"]):
                    ph_slot.empty()
                    st.error(record_failed_attempt("auth", int(u["id"]) if u else 0))
                elif safe_int(rget(u, "is_banned", 0), 0) == 1:
                    ph_slot.empty()
                    st.error("🚫 यह अकाउंट प्रतिबंधित है।")
                else:
                    dtok = secrets.token_hex(10)
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET active_device_token=? WHERE id=?", (dtok, int(u["id"])))
                    reset_failed_attempts("auth", int(u["id"]))
                    tok = make_auth_token(f"u_{u['id']}:{dtok}", 7)
                    st.session_state["_local_auth_tok"], st.session_state["_my_dev_tok"] = tok, dtok
                    if set_cookie_fn:
                        set_cookie_fn("sm_usr", tok, 7)
                    invalidate_user_cache()
                    ph_slot.empty()
                    st.rerun()
        if c2.button("🔵 Continue with Google", key=f"{key_pfx}_gbtn", type="secondary", use_container_width=True):
            if not (cb1 and cb2):
                _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            else:
                trigger_google_login()

    with t_reg:
        rn, re_em = st.text_input("आपका पूरा नाम*", key=f"{key_pfx}_rn"), st.text_input("ईमेल ID*", key=f"{key_pfx}_rem")
        rc1, rc2 = st.columns([0.8, 2.2])
        rc1.text_input("देश", value="🇮🇳 +91", disabled=True, key=f"{key_pfx}_rcc")
        rph = rc2.text_input("10-अंकों का मोबाइल*", max_chars=10, key=f"{key_pfx}_rph")
        rpw1 = st.text_input("पासवर्ड (≥6 अक्षर)*", type="password", key=f"{key_pfx}_rpw1")
        rpw2 = st.text_input("पासवर्ड दोबारा*", type="password", key=f"{key_pfx}_rpw2")
        rcb1 = st.checkbox("मैं सभी नियम और शर्तें (Terms & Conditions) स्वीकार करता हूँ।", key=f"{key_pfx}_rtnc")
        rcb2 = st.checkbox("मैं गोपनीयता नीति (Privacy Policy) और नो-रिफंड नीति से सहमत हूँ।", key=f"{key_pfx}_rpriv")
        with st.expander("नियम, शर्तें और गोपनीयता नीति पढ़ें"):
            render_all_policies_block()
        if st.button("🆕 नया अकाउंट बनाएं (Register)", key=f"{key_pfx}_rbtn", type="primary", use_container_width=True):
            if not (rcb1 and rcb2):
                _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            else:
                ok_p, clean_p = validate_indian_phone(rph)
                if len(rn.strip()) < 3 or rn.strip().lower() in ("test", "admin", "user", "demo"):
                    st.error("⚠️ कृपया अपना असली नाम लिखें।")
                elif "@" not in re_em or "." not in re_em:
                    st.error("⚠️ सही ईमेल ID डालें।")
                elif not ok_p:
                    st.error(clean_p)
                elif len(rpw1.strip()) < 6 or rpw1 != rpw2:
                    st.error("⚠️ पासवर्ड ≥6 अक्षर का हो और दोनों बार समान हो।")
                else:
                    try:
                        dtok = secrets.token_hex(10)
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE LOWER(email)=LOWER(?) OR whatsapp=?", (re_em.strip().lower(), clean_p)).fetchone():
                                st.error("❌ ईमेल या मोबाइल पहले से पंजीकृत है।")
                            else:
                                nid = db_insert(
                                    c,
                                    "INSERT INTO sm_users (name,full_name,whatsapp,email,upi_id,password_hash,active_device_token,created_at) VALUES (?,?,?,?,'',?,?,?)",
                                    (rn.strip(), rn.strip(), clean_p, re_em.strip().lower(), hash_pwd(rpw1.strip()), dtok, now_str()),
                                )
                                tok = make_auth_token(f"u_{nid}:{dtok}", 7)
                                st.session_state["_local_auth_tok"], st.session_state["_my_dev_tok"] = tok, dtok
                                if set_cookie_fn:
                                    set_cookie_fn("sm_usr", tok, 7)
                                invalidate_user_cache()
                                st.rerun()
                    except Exception:
                        st.error("⚠️ खाता बनाने में अस्थायी समस्या हुई, कृपया पुनः प्रयास करें।")

    with t_fgt:
        st.caption("सुरक्षित पासवर्ड रीसेट: पहले 6-अंकों का कोड एडमिन WhatsApp पर सत्यापित करें।")
        fem = st.text_input("पंजीकृत ईमेल ID*", key=f"{key_pfx}_fem")
        fph = st.text_input("पंजीकृत +91 मोबाइल*", max_chars=10, key=f"{key_pfx}_fph")
        if st.button("📲 WhatsApp सत्यापन कोड जनरेट करें", key=f"{key_pfx}_fgen"):
            ok_p, cp = validate_indian_phone(fph)
            if ok_p and "@" in fem:
                with db_session() as c:
                    u = c.execute("SELECT id FROM sm_users WHERE LOWER(email)=LOWER(?) AND whatsapp=?", (fem.strip().lower(), cp)).fetchone()
                if u:
                    rc = f"SM-{secrets.token_hex(3).upper()}"
                    st.session_state["_fgt_code"], st.session_state["_fgt_uid"] = rc, int(u["id"])
                    adm_wa = clean_phone(get_set("admin_whatsapp", "9876543210"))
                    wa_msg = f"Password Reset Code: {rc} (+91{cp})"
                    st.link_button("📲 WhatsApp पर कोड भेजें", f"https://wa.me/91{adm_wa}?text={urllib.parse.quote(wa_msg)}", type="primary")
                else:
                    st.error(record_failed_attempt("auth"))
        if st.session_state.get("_fgt_code"):
            f_in = st.text_input("कोड यहाँ लिखें (Exact Match)*", key=f"{key_pfx}_fcode")
            fpw = st.text_input("नया पासवर्ड (≥6 अक्षर)*", type="password", key=f"{key_pfx}_fpw")
            if st.button("🔄 पासवर्ड अपडेट करें", key=f"{key_pfx}_fbtn", type="primary"):
                if f_in.strip().upper() == st.session_state["_fgt_code"] and len(fpw.strip()) >= 6:
                    with db_session() as c:
                        c.execute("UPDATE sm_users SET password_hash=? WHERE id=?", (hash_pwd(fpw.strip()), int(st.session_state["_fgt_uid"])))
                    st.session_state.pop("_fgt_code", None)
                    st.success("✅ नया पासवर्ड सेव! अब Login करें।")
                else:
                    st.error(record_failed_attempt("auth"))