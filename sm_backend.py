import base64, hashlib, hmac, html, io, math, os, re, secrets, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
import streamlit as st

from sm_db import *

POLICY_TEXTS = {
    "about": "**Script Mandi** भारत का डिजिटल स्क्रिप्ट और ई-बुक मार्केटप्लेस है, जहाँ लेखक अपनी ओरिजिनल रचनाएँ प्रकाशित कर सकते हैं और क्रिएटर्स/पाठक सुरक्षित लाइसेंस के साथ खरीद सकते हैं।\n\n**संचालक:** Lokesh Kumar | **ईमेल:** lokeshlodha466@gmail.com | **स्थान:** राजस्थान, भारत",
    "contact": "**संचालक का नाम:** Lokesh Kumar (Script Mandi)\n\n**ईमेल:** lokeshlodha466@gmail.com\n\n**पता:** राजस्थान, भारत",
    "terms": (
        "1. **IT Act Section 79 (Safe Harbor):** Script Mandi केवल एक तकनीकी मध्यस्थ है; अपलोड की गई सामग्री की संपूर्ण कानूनी व कॉपीराइट ज़िम्मेदारी केवल अपलोड करने वाले लेखक की होगी।\n"
        "2. **Indemnity (जुर्माना भरपाई):** किसी लेखक की सामग्री के कारण प्लेटफ़ॉर्म या मालिक पर कोई केस/जुर्माना होने पर पूरा हर्जाना व कानूनी खर्च उस लेखक से वसूला जाएगा और उसका वॉलेट ज़ब्त होगा।\n"
        "3. **Zero-Tolerance Content Policy:** अश्लील, हिंसात्मक, नफ़रत फैलाने वाली या गैर-कानूनी सामग्री अपलोड करने पर तुरंत स्थायी बैन व कानूनी कार्रवाई होगी।\n"
        "4. **Tax, GSTC & Gateway Fee Compliance:** प्रत्येक लेखक अपने करों के लिए स्वयं ज़िम्मेदार होगा। प्लेटफ़ॉर्म को लागू GSTC (3%), पेमेंट गेटवे प्रोसेसिंग शुल्क (~2.36% लेखक के हिस्से से), व TDS काटने का पूरा अधिकार होगा।\n"
        "5. **Exclusive Jurisdiction:** किसी भी कानूनी विवाद की सुनवाई केवल **राजस्थान (संचालक के गृह ज़िले)** के न्यायालय के अधीन होगी।"
    ),
    "privacy": "1. नाम, +91 मोबाइल, ईमेल, पता और UPI ID केवल अकाउंट व 1 तारीख ऑटो-पेआउट सत्यापन हेतु सुरक्षित रखे जाते हैं।\n2. हम आपका निजी डेटा किसी थर्ड-पार्टी को नहीं बेचते।\n3. सभी ऑनलाइन भुगतान **Razorpay** के सुरक्षित व एन्क्रिप्टेड गेटवे से प्रोसेस होते हैं।",
    "refund": "1. डिजिटल कंटेंट (Script / eBook / Exclusive Rights) अनलॉक होने के बाद कोई रिफंड नहीं होगा।\n2. तकनीकी कारण से पेमेंट कटने व कंटेंट अनलॉक न होने पर **5–7 कार्यदिवसों (Working Days)** में मूल माध्यम पर रिफंड कर दिया जाएगा।\n3. गलत मोबाइल/UPI या नियम उल्लंघन पर उस माह की कमाई ज़ब्त की जा सकती है।",
}

def render_all_policies_block():
    for title, key in (("🏢 About Us", "about"), ("📞 Contact Us", "contact"), ("📜 Terms & Conditions", "terms"), ("🔒 Privacy Policy", "privacy"), ("💸 Refund & Cancellation Policy", "refund")):
        st.markdown(f"**{title}**\n\n{POLICY_TEXTS[key]}\n\n---")

def render_policies_footer(user=None, go_page_cb=None):
    st.write("---")
    st.markdown("#### 🛡️ सहायता, कानूनी नीतियाँ व संपर्क (Policies & Contact Us)")
    if go_page_cb:
        fc1, fc2 = st.columns(2)
        fc1.button("⚖️ Copyright Claim & Policy", key="ftr_cpy_btn", on_click=go_page_cb, args=("copyright_portal",), use_container_width=True)
        fc2.button("🎧 Help Desk (सहायता टिकट)", key="ftr_hlp_btn", on_click=go_page_cb, args=("help_desk",), use_container_width=True)
    with st.expander("🏢 About Us & Contact Us"): st.markdown(POLICY_TEXTS["about"] + "\n\n" + POLICY_TEXTS["contact"])
    with st.expander("📜 Terms & Conditions (IT Act Sec 79, Indemnity, Rajasthan Jurisdiction)"): st.markdown(POLICY_TEXTS["terms"])
    with st.expander("🔒 Privacy Policy"): st.markdown(POLICY_TEXTS["privacy"])
    with st.expander("💸 Refund & Cancellation Policy"): st.markdown(POLICY_TEXTS["refund"])

def validate_indian_phone(raw_p: str) -> tuple[bool, str]:
    digits = re.sub(r"\D", "", str(raw_p or ""))
    if len(digits) == 12 and digits.startswith("91"): digits = digits[2:]
    if not re.match(r"^[6-9]\d{9}$", digits):
        return False, "⚠️ कृपया +91 के साथ 6, 7, 8 या 9 से शुरू होने वाला असली 10-अंकों का नंबर डालें।"
    if len(set(digits)) == 1 or digits in ("9876543210", "9876543211", "6789012345", "9123456780", "8765432109") or digits == digits[:2] * 5:
        return False, "🚫 नकली या क्रमबद्ध मोबाइल नंबर स्वीकार्य नहीं हैं।"
    return True, digits

def is_valid_utr(utr: str) -> tuple[bool, str]:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not re.match(r"^\d{12}$", u): return False, "⚠️ कृपया सही 12 अंकों का UTR नंबर दर्ज करें।"
    if len(set(u)) == 1 or u in "01234567890123456789012" or u in "98765432109876543210987" or u in ("112233445566", "665544332211", "000000000001") or u == u[:2] * 6 or u == u[:3] * 4 or u == u[:4] * 3:
        return False, "🚫 फर्जी या क्रमबद्ध UTR (जैसे 123456789012, 111111111111) ब्लॉक है।"
    return True, u

def is_utr_used_anywhere(c: DualConn, utr: str) -> bool:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not u: return True
    for tbl, col in (("orders", "utr_number"), ("subscription_orders", "utr_number"), ("wallet_requests", "upi_or_utr"), ("order_proof_archive", "utr_number"), ("change_fee_orders", "utr_number")):
        if c.execute(f"SELECT id FROM {tbl} WHERE {col}=? LIMIT 1", (u,)).fetchone(): return True
    return False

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
            with db_session() as c: c.execute("UPDATE sm_users SET login_fail_count=5, lock_until_ts=? WHERE id=?", (lock_ts, int(user_id)))
        return "🔒 लगातार 5 गलत प्रयास! सुरक्षा कारणों से 15 मिनट के लिए लॉक किया गया है।"
    return f"❌ गलत विवरण! (बाकी प्रयास: {5 - cnt})"

def reset_failed_attempts(scope: str = "auth", user_id: int = 0):
    st.session_state[f"_fail_cnt_{scope}"], st.session_state[f"_lock_until_{scope}"] = 0, 0
    if user_id:
        with db_session() as c: c.execute("UPDATE sm_users SET login_fail_count=0, lock_until_ts=0 WHERE id=?", (int(user_id),))

def trigger_google_login():
    try: st.login()
    except Exception as e: st.error(f"⚠️ Google Login त्रुटि: {e}")

_sign_secret = lambda: get_set("cookie_secret", "") or (lambda s: (set_set("cookie_secret", s), s)[1])(secrets.token_hex(32))

def make_auth_token(sub: str, days: int = 7) -> str:
    msg = f"{sub}:{int(time.time()) + days * 86400}"
    return f"{msg}:{hmac.new(_sign_secret().encode(), msg.encode(), hashlib.sha256).hexdigest()}"

def verify_auth_token(token: str, expected_prefix: str = "") -> str:
    try:
        sub, exp_s, sig = str(token).split(":", 2)
        if int(exp_s) < int(time.time()) or (expected_prefix and not sub.startswith(expected_prefix)): return ""
        return sub if hmac.compare_digest(sig, hmac.new(_sign_secret().encode(), f"{sub}:{exp_s}".encode(), hashlib.sha256).hexdigest()) else ""
    except Exception: return ""

def get_current_user(get_cookie_fn=None):
    u_obj = getattr(st, "user", None)
    g_email = str(getattr(u_obj, "email", "") or "").strip().lower() if (u_obj and getattr(u_obj, "is_logged_in", False)) else ""
    tok_uid = None
    if not g_email:
        tok = st.session_state.get("_local_auth_tok") or (get_cookie_fn("sm_usr") if get_cookie_fn else "")
        sub = verify_auth_token(tok, "u_") if tok else ""
        if sub:
            try: tok_uid = int(sub[2:])
            except Exception: tok_uid = None
    if not g_email and not tok_uid: return None, ""
    cached, cts = st.session_state.get("_cached_user_row"), float(st.session_state.get("_cached_user_ts", 0.0) or 0.0)
    if cached and (time.time() - cts) < 30:
        if (g_email and str(cached.get("email", "")).lower() == g_email) or (tok_uid and int(cached["id"]) == tok_uid): return cached, ""
    out = None
    with db_session() as c:
        if g_email:
            row = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?)", (g_email,)).fetchone()
            if row:
                if not str(rget(row, "referral_code", "")).strip():
                    generate_unique_ref_code(c, int(row["id"])); row = c.execute("SELECT * FROM sm_users WHERE id=?", (int(row["id"]),)).fetchone()
                out = dict(row)
            else:
                if int(c.execute("SELECT COUNT(*) AS cnt FROM sm_users").fetchone()["cnt"]) >= MAX_USERS_LIMIT: return None, "रजिस्ट्रेशन बंद हैं।"
                g_name = str(getattr(u_obj, "name", "") or g_email.split("@")[0] or "User").strip()
                nid = db_insert(c, "INSERT INTO sm_users (name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,'','',?,0,0,'',?)", (g_name, f"g_{hashlib.sha256(g_email.encode()).hexdigest()[:14]}", g_email, hash_pwd(secrets.token_hex(16)), now_str()))
                generate_unique_ref_code(c, nid); out = dict(c.execute("SELECT * FROM sm_users WHERE id=?", (nid,)).fetchone())
        elif tok_uid:
            row = c.execute("SELECT * FROM sm_users WHERE id=?", (tok_uid,)).fetchone()
            if row: out = dict(row)
    if not out: return None, ""
    if int(out.get("is_banned") or 0) == 1: return None, "🚫 आपका अकाउंट नियम उल्लंघन के कारण स्थायी रूप से प्रतिबंधित है।"
    if out.get("payout_hold_month") and out["payout_hold_month"] != cur_month_str() and is_profile_complete_for_payout(out)[0]:
        with db_session() as c:
            c.execute("UPDATE sm_users SET payout_hold_month='', hold_reason='' WHERE id=?", (int(out["id"]),))
            c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(out["id"]), "🎉 पेआउट अकाउंट अनलॉक!", "नए महीने से आपका पेआउट अकाउंट अनलॉक हो गया है और नई कमाई फिर से चालू है।", now_str()))
        out["payout_hold_month"] = ""
    st.session_state["_cached_user_row"], st.session_state["_cached_user_ts"] = out, time.time()
    return out, ""

def invalidate_user_cache():
    st.session_state.pop("_cached_user_row", None); st.session_state.pop("_cached_user_ts", None); get_user_notifications_cached.clear()

def _red_warn(txt: str):
    st.markdown(f'<div style="background:#FEF2F2;border:1.5px solid #DC2626;color:#B91C1C;font-weight:700;border-radius:10px;padding:0.55rem 0.85rem;margin:0.35rem 0;">{txt}</div>', unsafe_allow_html=True)

def render_login_with_consent(key_pfx: str, set_cookie_fn=None):
    is_locked, rem_s = check_session_lock("auth")
    if is_locked:
        st.error(f"🔒 गलत प्रयासों के कारण लॉगिन {math.ceil(rem_s/60)} मिनट के लिए लॉक है।"); return
    t_log, t_reg, t_fgt = st.tabs(["🔐 Login", "🆕 Register (नया खाता)", "🔑 Forgot Password"])
    with t_log:
        em_ph = st.text_input("ईमेल या +91 मोबाइल नंबर*", key=f"{key_pfx}_lem")
        pw_l = st.text_input("पासवर्ड (कम से कम 6 अक्षर)*", type="password", key=f"{key_pfx}_lpw")
        cb1 = st.checkbox("मैं सभी नियम और शर्तें (Terms & Conditions) स्वीकार करता हूँ।", key=f"{key_pfx}_ltnc")
        cb2 = st.checkbox("मैं गोपनीयता नीति (Privacy Policy) और नो-रिफंड नीति से सहमत हूँ।", key=f"{key_pfx}_lpriv")
        with st.expander("नियम, शर्तें और गोपनीयता नीति पढ़ें"): render_all_policies_block()
        c1, c2 = st.columns(2)
        if c1.button("🔐 Login करें", key=f"{key_pfx}_lbtn", type="primary", use_container_width=True):
            if not (cb1 and cb2): _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            elif len(pw_l.strip()) < 6 or not em_ph.strip(): st.error("⚠️ सही ईमेल/मोबाइल और कम से कम 6 अक्षरों का पासवर्ड डालें।")
            else:
                v_in, cp = em_ph.strip(), clean_phone(em_ph)
                with db_session() as c: u = c.execute("SELECT * FROM sm_users WHERE LOWER(email)=LOWER(?) OR whatsapp=?", (v_in.lower(), cp or v_in)).fetchone()
                if not u or not verify_pwd(pw_l.strip(), u["password_hash"]): st.error(record_failed_attempt("auth", int(u["id"]) if u else 0))
                elif int(rget(u, "is_banned", 0) or 0) == 1: st.error("🚫 यह अकाउंट प्रतिबंधित है।")
                else:
                    reset_failed_attempts("auth", int(u["id"]))
                    tok = make_auth_token(f"u_{u['id']}", 7); st.session_state["_local_auth_tok"] = tok
                    if set_cookie_fn: set_cookie_fn("sm_usr", tok, 7)
                    invalidate_user_cache(); st.rerun()
        if c2.button("🔵 Continue with Google", key=f"{key_pfx}_gbtn", type="secondary", use_container_width=True):
            if not (cb1 and cb2): _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            else: trigger_google_login()
    with t_reg:
        rn, re_em = st.text_input("आपका पूरा नाम*", key=f"{key_pfx}_rn"), st.text_input("ईमेल ID*", key=f"{key_pfx}_rem")
        rc1, rc2 = st.columns([0.8, 2.2])
        rc1.text_input("देश", value="🇮🇳 +91", disabled=True, key=f"{key_pfx}_rcc")
        rph = rc2.text_input("10-अंकों का मोबाइल*", max_chars=10, key=f"{key_pfx}_rph")
        rpw1, rpw2 = st.text_input("पासवर्ड (≥6 अक्षर)*", type="password", key=f"{key_pfx}_rpw1"), st.text_input("पासवर्ड दोबारा*", type="password", key=f"{key_pfx}_rpw2")
        rcb1 = st.checkbox("मैं सभी नियम और शर्तें (Terms & Conditions) स्वीकार करता हूँ।", key=f"{key_pfx}_rtnc")
        rcb2 = st.checkbox("मैं गोपनीयता नीति (Privacy Policy) और नो-रिफंड नीति से सहमत हूँ।", key=f"{key_pfx}_rpriv")
        with st.expander("नियम, शर्तें और गोपनीयता नीति पढ़ें"): render_all_policies_block()
        if st.button("🆕 नया अकाउंट बनाएं (Register)", key=f"{key_pfx}_rbtn", type="primary", use_container_width=True):
            if not (rcb1 and rcb2): _red_warn("⚠️ कृपया आगे बढ़ने के लिए दोनों नियम और शर्तों पर टिक करें।")
            else:
                ok_p, clean_p = validate_indian_phone(rph)
                if not (rn.strip() and "@" in re_em and "." in re_em): st.error("⚠️ सही नाम और ईमेल ID डालें।")
                elif not ok_p: st.error(clean_p)
                elif len(rpw1.strip()) < 6 or rpw1 != rpw2: st.error("⚠️ पासवर्ड ≥6 अक्षर का हो और दोनों बार समान हो।")
                else:
                    try:
                        with db_session() as c:
                            if c.execute("SELECT id FROM sm_users WHERE LOWER(email)=LOWER(?) OR whatsapp=?", (re_em.strip().lower(), clean_p)).fetchone(): st.error("❌ ईमेल या मोबाइल पहले से पंजीकृत है।")
                            else:
                                nid = db_insert(c, "INSERT INTO sm_users (name,full_name,whatsapp,email,upi_id,withdrawal_password,password_hash,wallet_balance,wallet_paise,sub_expires_at,created_at) VALUES (?,?,?,?,'','',?,0,0,'',?)", (rn.strip(), rn.strip(), clean_p, re_em.strip().lower(), hash_pwd(rpw1.strip()), now_str()))
                                generate_unique_ref_code(c, nid)
                                tok = make_auth_token(f"u_{nid}", 7); st.session_state["_local_auth_tok"] = tok
                                if set_cookie_fn: set_cookie_fn("sm_usr", tok, 7)
                                invalidate_user_cache(); st.rerun()
                    except Exception as e: st.error(f"❌ त्रुटि: {e}")
    with t_fgt:
        fem, fph, fpw = st.text_input("पंजीकृत ईमेल ID*", key=f"{key_pfx}_fem"), st.text_input("पंजीकृत +91 मोबाइल*", max_chars=10, key=f"{key_pfx}_fph"), st.text_input("नया पासवर्ड (≥6 अक्षर)*", type="password", key=f"{key_pfx}_fpw")
        if st.button("🔄 पासवर्ड रीसेट करें", key=f"{key_pfx}_fbtn", type="secondary", use_container_width=True):
            ok_p, cp = validate_indian_phone(fph)
            if not (ok_p and "@" in fem and len(fpw.strip()) >= 6): st.error("⚠️ सही ईमेल, मोबाइल व ≥6 अक्षर पासवर्ड भरें।")
            else:
                with db_session() as c:
                    u = c.execute("SELECT id FROM sm_users WHERE LOWER(email)=LOWER(?) AND whatsapp=?", (fem.strip().lower(), cp)).fetchone()
                    if not u: st.error(record_failed_attempt("auth"))
                    else:
                        c.execute("UPDATE sm_users SET password_hash=? WHERE id=?", (hash_pwd(fpw.strip()), int(u["id"])))
                        reset_failed_attempts("auth", int(u["id"])); st.success("✅ नया पासवर्ड सेव! अब Login करें।")

def get_gstc_rate() -> float:
    try: return max(0.0, min(10.0, float(get_set("gstc_rate", str(DEFAULT_GSTC_RATE)))))
    except Exception: return DEFAULT_GSTC_RATE

def get_gw_fee_rate() -> float:
    try: return max(0.0, min(10.0, float(get_set("gateway_fee_rate", str(DEFAULT_GW_FEE_RATE)))))
    except Exception: return DEFAULT_GW_FEE_RATE

def compute_sale_split(sale_amount_rs: int, script_row: dict, payment_method: str) -> dict:
    amt_p = int(round(max(1, int(sale_amount_rs)) * 100))
    gstc_rate, gw_rate = get_gstc_rate(), (get_gw_fee_rate() if payment_method in ("razorpay", "upi") else 0.0)
    base_comm = int(float(get_set("commission_rate", str(COMM_RATE)) or COMM_RATE))
    gstc_p, gw_p = int(round(amt_p * gstc_rate / 100.0)), int(round(amt_p * gw_rate / 100.0))
    match_pct, claim_ok, orig_auth_id = int(rget(script_row, "copy_match_pct", 0) or 0), int(rget(script_row, "copy_claim_approved", 0) or 0), rget(script_row, "copy_orig_author_id", None)
    tier, perk, orig_auth_p = int(rget(script_row, "daily_upload_tier", 1) or 1), int(rget(script_row, "low_comm_perk", 0) or 0), 0
    if match_pct >= 35:
        up_g = int(round(amt_p * 30.0 / 100.0)); seller_p = max(0, up_g - gw_p)
        orig_auth_p = int(round(amt_p * 50.0 / 100.0)) if (claim_ok == 1 and orig_auth_id) else 0
        app_p = max(0, amt_p - up_g - orig_auth_p - gstc_p); comm_used = round(app_p * 100.0 / max(1, amt_p))
    elif tier >= 4:
        sel_g = int(round(amt_p * 10.0 / 100.0)); seller_p = max(0, sel_g - gw_p); app_p = max(0, amt_p - sel_g - gstc_p); comm_used = 90
    else:
        comm_used = 10 if perk == 1 else base_comm; app_p = int(round(amt_p * comm_used / 100.0))
        seller_p = max(0, amt_p - app_p - gstc_p - gw_p)
    return {"amount_rs": int(sale_amount_rs), "comm_rate": int(comm_used), "app_paise": int(app_p), "app_rs": int(round(app_p / 100.0)), "gstc_rate": float(gstc_rate), "gstc_paise": int(gstc_p), "gstc_rs": int(round(gstc_p / 100.0)), "gw_rate": float(gw_rate), "gw_paise": int(gw_p), "seller_paise": int(seller_p), "seller_rs": seller_p // 100, "orig_author_id": int(orig_auth_id) if (claim_ok == 1 and orig_auth_id) else None, "orig_author_paise": int(orig_auth_p)}

def _credit_user_paise(c: DualConn, uid: int, add_paise: int, note: str):
    if add_paise <= 0: return
    row = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    if not row: return
    tot_p = int(rget(row, "wallet_paise", 0) or 0) + int(add_paise)
    c.execute("UPDATE sm_users SET wallet_balance=COALESCE(wallet_balance,0)+?, wallet_paise=? WHERE id=?", (tot_p // 100, tot_p % 100, int(uid)))
    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'credit',?,?,?)", (int(uid), tot_p // 100, f"{note} (+₹{add_paise/100:.2f})", now_str()))

def _debit_user_paise(c: DualConn, uid: int, sub_paise: int, note: str):
    if sub_paise <= 0: return
    row = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    if not row: return
    new_tot = max(0, int(rget(row, "wallet_balance", 0) or 0) * 100 + int(rget(row, "wallet_paise", 0) or 0) - int(sub_paise))
    c.execute("UPDATE sm_users SET wallet_balance=?, wallet_paise=? WHERE id=?", (new_tot // 100, new_tot % 100, int(uid)))
    c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(uid), -(sub_paise // 100), f"{note} (-₹{sub_paise/100:.2f})", now_str()))

def get_creator_rank_badge(f: int) -> tuple[str, str, str]:
    f = int(f or 0)
    if f >= 10000: return "👑 Crown", "#FEF3C7", "#92400E"
    if f >= 5000: return "💎 Diamond", "#E0F2FE", "#0369A1"
    if f >= 1000: return "🏆 Platinum", "#EDE9FE", "#6D28D9"
    if f >= 500: return "🥇 Gold", "#FEF9C3", "#A16207"
    if f >= 100: return "🥈 Silver", "#F1F5F9", "#334155"
    return "🥉 Bronze", "#FFEDD5", "#9A3412"

def is_creator_eligible_for_10pct_perk(creator_id: int) -> bool:
    with db_session() as c:
        if int(c.execute("SELECT COUNT(*) AS cnt FROM followers WHERE creator_id=?", (int(creator_id),)).fetchone()["cnt"]) < 1000: return False
        return int(c.execute("SELECT COUNT(DISTINCT f.follower_id) AS cnt FROM followers f INNER JOIN orders o ON f.follower_id=o.buyer_id AND o.payment_status='approved' WHERE f.creator_id=?", (int(creator_id),)).fetchone()["cnt"]) >= 100

def toggle_follow_creator(follower_id: int, creator_id: int) -> tuple[bool, str]:
    if int(follower_id) == int(creator_id): return False, "आप स्वयं को Follow नहीं कर सकते।"
    with db_session() as c:
        ex = c.execute("SELECT id FROM followers WHERE follower_id=? AND creator_id=?", (int(follower_id), int(creator_id))).fetchone()
        if ex: c.execute("DELETE FROM followers WHERE id=?", (int(ex["id"]),)); clear_script_caches(); return False, "Unfollowed"
        c.execute("INSERT INTO followers (follower_id,creator_id,created_at) VALUES (?,?,?)", (int(follower_id), int(creator_id), now_str()))
    clear_script_caches(); return True, "✅ Following!"

@st.cache_data(ttl=120, show_spinner=False)
def get_approved_scripts_cached() -> list[dict]:
    with db_session() as c:
        return [dict(r) for r in c.execute("SELECT s.id,s.seller_id,s.item_type,s.sub_category,s.subject,s.title,s.author,s.category,s.price,s.exclusive_price,s.preview,s.seller_whatsapp,s.status,s.unlocks_count,s.cover_path,s.is_enrolled_sub,s.sub_page_reads,s.edit_month,s.monthly_edits,s.is_sold_out,s.word_count,s.page_count,s.avg_rating,s.rating_count,s.low_comm_perk,s.created_at,COALESCE(u.is_verified_creator,0) AS is_verified_creator FROM scripts s LEFT JOIN sm_users u ON s.seller_id=u.id WHERE s.status='approved' AND COALESCE(s.is_sold_out,0)=0 ORDER BY s.id DESC").fetchall()]

@st.cache_data(ttl=90, show_spinner=False)
def get_script_by_id_cached(sid: int):
    with db_session() as c:
        r = c.execute("SELECT s.*, COALESCE(u.is_verified_creator,0) AS is_verified_creator FROM scripts s LEFT JOIN sm_users u ON s.seller_id=u.id WHERE s.id=? AND s.status='approved'", (int(sid),)).fetchone()
        return dict(r) if r else None

@st.cache_data(ttl=120, show_spinner=False)
def get_author_info_cached(aid: int) -> tuple[dict, list[dict]]:
    with db_session() as c:
        au = c.execute("SELECT id,name,dp_b64,pen_name,bio,genres,languages,experience,social_links,is_verified_creator FROM sm_users WHERE id=?", (int(aid),)).fetchone()
        f_cnt = int(c.execute("SELECT COUNT(*) AS cnt FROM followers WHERE creator_id=?", (int(aid),)).fetchone()["cnt"])
        items = [dict(r) for r in c.execute("SELECT id,seller_id,item_type,sub_category,subject,title,author,price,exclusive_price,unlocks_count,cover_path,is_enrolled_sub,sub_page_reads,avg_rating,rating_count FROM scripts WHERE seller_id=? AND status='approved' AND COALESCE(is_sold_out,0)=0 ORDER BY id DESC", (int(aid),)).fetchall()]
        prof = dict(au) if au else {"id": aid, "name": (items[0]["author"] if items else "अज्ञात लेखक")}
        prof["follower_count"] = f_cnt
        return prof, items

@st.cache_data(ttl=60, show_spinner=False)
def get_user_notifications_cached(uid: int) -> tuple[list[dict], int]:
    alerts = []
    with db_session() as c:
        for b in c.execute("SELECT title,message,created_at FROM broadcast_notifications WHERE target_user_id=0 OR target_user_id=? ORDER BY id DESC LIMIT 6", (int(uid),)).fetchall():
            alerts.append({"icon": "📣", "title": b["title"], "msg": b["message"], "time": b["created_at"]})
        for o in c.execute("SELECT id,script_title,amount,payment_status,refund_status,unlock_code,invoice_no,created_at,approved_at FROM orders WHERE buyer_id=? ORDER BY id DESC LIMIT 5", (int(uid),)).fetchall():
            st_o = str(o["payment_status"] or "").lower()
            if st_o == "approved": alerts.append({"icon": "✅", "title": f"ऑर्डर #{o['id']} अप्रूव्ड: {o['script_title'][:26]}", "msg": f"कोड: {o['unlock_code']} | {o['invoice_no'] or '-'} (₹{o['amount']})", "time": o["approved_at"] or o["created_at"]})
            elif st_o == "rejected": alerts.append({"icon": "🔄", "title": f"ऑर्डर #{o['id']} रिजेक्ट", "msg": f"₹{o['amount']} अपडेट", "time": o["created_at"]})
            else: alerts.append({"icon": "⏳", "title": f"ऑर्डर #{o['id']} Pending", "msg": o["script_title"][:28], "time": o["created_at"]})
        for s in c.execute("SELECT id,title,status,reject_reason,created_at FROM scripts WHERE seller_id=? ORDER BY id DESC LIMIT 4", (int(uid),)).fetchall():
            if s["status"] == "approved": alerts.append({"icon": "📢", "title": f"पोस्ट लाइव हुई: {s['title'][:28]}", "msg": "अब बाज़ार में उपलब्ध।", "time": s["created_at"]})
            elif s["status"] == "rejected": alerts.append({"icon": "⚠️", "title": f"पोस्ट अस्वीकृत: {s['title'][:25]}", "msg": f"कारण: {s['reject_reason'] or '-'}", "time": s["created_at"]})
        for w in c.execute("SELECT id,amount,upi_id,status,created_at,processed_at FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 3", (int(uid),)).fetchall():
            alerts.append({"icon": "💸", "title": f"मासिक पेआउट ₹{w['amount']} ({w['status']})", "msg": f"UPI: {w['upi_id']}", "time": w["processed_at"] or w["created_at"]})
    return alerts[:15], len(alerts)

get_user_notifications = lambda user: get_user_notifications_cached(int(user["id"])) if user else ([], 0)
clear_script_caches = lambda: (get_approved_scripts_cached.clear(), get_script_by_id_cached.clear(), get_author_info_cached.clear(), get_user_notifications_cached.clear())

def normalize_cat_match(row: dict, selected_cat: str) -> bool:
    if not selected_cat or selected_cat == "सभी आइटम": return True
    it = str(row.get("item_type") or "").strip()
    if selected_cat == "सभी ई-बुक्स": return it == "eBook"
    if selected_cat == "सभी स्क्रिप्ट्स": return it == "Script"
    sc, sj, sel = str(row.get("sub_category") or "").lower(), str(row.get("subject") or "").lower(), selected_cat.strip().lower()
    if sel == sc or sel == sj: return True
    if selected_cat == "वीडियो स्क्रिप्ट" and ("वीडियो स्क्रिप्ट" in sc or "video script" in sc): return True
    if selected_cat == "ऑडियो स्क्रिप्ट" and ("ऑडियो स्क्रिप्ट" in sc or "audio script" in sc): return True
    if selected_cat == "माइक्रो-ड्रामा" and ("माइक्रो" in sc or "micro" in sc or "माइक्रो" in sj): return True
    if selected_cat == "यूट्यूब वीडियो" and ("यूट्यूब" in sc or "youtube" in sc or "यूट्यूब" in sj): return True
    if selected_cat == "रील्स व शॉर्ट्स" and ("रील्स" in sc or "reels" in sc or "रील्स" in sj): return True
    return False

def is_profile_complete_for_payout(u) -> tuple[bool, list[str]]:
    if not u: return False, ["लॉगिन आवश्यक"]
    missing = []
    if not str(rget(u, "full_name", "")).strip(): missing.append("असली पूरा नाम")
    if not validate_indian_phone(rget(u, "whatsapp", ""))[0]: missing.append("असली +91 मोबाइल")
    for fld, lbl in (("address_village", "गाँव/मोहल्ला"), ("address_city", "शहर/तहसील"), ("address_district", "ज़िला"), ("address_state", "राज्य")):
        if not str(rget(u, fld, "")).strip(): missing.append(lbl)
    if not re.match(r"^\d{6}$", str(rget(u, "pincode", "")).strip()): missing.append("6-अंकों का पिन कोड")
    if "@" not in str(rget(u, "upi_id", "")).strip(): missing.append("सही UPI ID")
    return (len(missing) == 0), missing

def mark_user_payout_hold(uid: int, reason: str = "गलत मोबाइल नंबर या UPI ID"):
    pm = cur_month_str()
    with db_session() as c:
        u = c.execute("SELECT wallet_balance, wallet_paise FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not u: return
        rs, tot_p = int(u["wallet_balance"] or 0), int(u["wallet_balance"] or 0) * 100 + int(u["wallet_paise"] or 0)
        c.execute("UPDATE sm_users SET wallet_balance=0, wallet_paise=0, hold_balance=COALESCE(hold_balance,0)+?, payout_hold_month=?, hold_reason=? WHERE id=?", (rs, pm, reason[:150], int(uid)))
        if tot_p > 0:
            cur_f = int(float(get_set("forfeited_paise", "0") or 0)) + tot_p
            c.execute("INSERT INTO app_settings (key,value) VALUES ('forfeited_paise',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(cur_f),))
            c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (int(uid), -rs, f"Forfeited Hold ({pm})", now_str()))
        c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(uid), "⚠️ पेआउट अकाउंट 1 महीने के लिए Hold", f"कारण: {reason}। अगले महीने की 1 तारीख को सही विवरण पर खाता अनलॉक होगा।", now_str()))
        log_admin_audit(c, "PAYOUT_HOLD_FORFEIT", f"User #{uid}", f"₹{rs}")
    get_all_settings.clear(); invalidate_user_cache()

def generate_monthly_payouts(force_run: bool = False) -> tuple[int, int]:
    if not force_run and now_ist().day != 1: return 0, 0
    pm, cnt, tot = cur_month_str(), 0, 0
    if not force_run and get_set("last_auto_payout_month", "") == pm: return 0, 0
    with db_session() as c:
        for u in c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ? AND COALESCE(is_banned,0)=0", (MIN_WITHDRAW_AMT,)).fetchall():
            if rget(u, "payout_hold_month", "") == pm: continue
            if get_set("wa_verify_enabled", "1") == "1" and int(rget(u, "wa_verified", 0) or 0) != 1: continue
            if not is_profile_complete_for_payout(u)[0]: continue
            uid = int(u["id"])
            if c.execute("SELECT id FROM sm_withdrawals WHERE user_id=? AND payout_month=?", (uid, pm)).fetchone(): continue
            amt = int(u["wallet_balance"] or 0)
            if amt >= MIN_WITHDRAW_AMT and c.execute("UPDATE sm_users SET wallet_balance=wallet_balance-? WHERE id=? AND wallet_balance>=?", (amt, uid, amt)).rowcount == 1:
                c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,payout_month,created_at) VALUES (?,?,?,?,?,?,'Pending (1st Monthly Auto-Payout)',?,?,?)", (uid, rget(u, "full_name", "") or u["name"], u["email"], u["whatsapp"], u["upi_id"], amt, today_iso(), pm, now_str()))
                c.execute("INSERT INTO wallet_ledger (user_id,tx_type,amount,note,created_at) VALUES (?,'debit',?,?,?)", (uid, -amt, f"Monthly Auto-Payout ({pm})", now_str()))
                cnt += 1; tot += amt
    if not force_run: set_set("last_auto_payout_month", pm)
    if cnt > 0: invalidate_user_cache()
    return cnt, tot

def get_monthly_payout_preview() -> tuple[list[dict], list[dict]]:
    ready, incomplete, pm = [], [], cur_month_str()
    with db_session() as c:
        for r in c.execute("SELECT * FROM sm_users WHERE COALESCE(wallet_balance,0) >= ? AND COALESCE(is_banned,0)=0 ORDER BY wallet_balance DESC", (MIN_WITHDRAW_AMT,)).fetchall():
            d = dict(r); ok_p, miss = is_profile_complete_for_payout(d)
            if d.get("payout_hold_month") == pm: miss.append("Hold पर")
            if get_set("wa_verify_enabled", "1") == "1" and int(d.get("wa_verified") or 0) != 1: miss.append("WhatsApp कोड")
            if ok_p and not miss: ready.append(d)
            else: d["_missing"] = miss; incomplete.append(d)
    return ready, incomplete

get_ref_settings = lambda: {"enabled": get_set("ref_enabled", "1") == "1", "discount_pct": max(0, min(80, int(float(get_set("ref_discount_pct", "20") or 20)))), "max_deals": max(0, min(20, int(float(get_set("ref_max_deals", "2") or 2)))), "min_order": max(1, int(float(get_set("ref_min_order", "50") or 50))), "comm_pct": max(0, min(50, int(float(get_set("ref_comm_pct", "10") or 10))))}

def generate_unique_ref_code(c: DualConn, uid: int) -> str:
    row = c.execute("SELECT referral_code FROM sm_users WHERE id=?", (int(uid),)).fetchone()
    if row and str(row["referral_code"] or "").strip(): return str(row["referral_code"]).strip().upper()
    cand = f"SM{int(uid)}{secrets.token_hex(2).upper()}"
    c.execute("UPDATE sm_users SET referral_code=? WHERE id=?", (cand, int(uid)))
    return cand

def _same_identity(u1, u2) -> bool:
    if int(u1["id"]) == int(u2["id"]): return True
    e1, e2 = str(rget(u1, "email", "")).strip().lower(), str(rget(u2, "email", "")).strip().lower()
    w1, w2 = clean_phone(rget(u1, "whatsapp", "")), clean_phone(rget(u2, "whatsapp", ""))
    up1, up2 = str(rget(u1, "upi_id", "")).strip().lower(), str(rget(u2, "upi_id", "")).strip().lower()
    return bool((e1 and e2 and e1 == e2) or (w1 and w2 and w1 == w2) or (up1 and up2 and up1 == up2))

def apply_referral_code_to_user(uid: int, code: str) -> tuple[bool, str]:
    clean_c = re.sub(r"[^A-Z0-9]", "", str(code or "").strip().upper())
    if not clean_c: return False, "सही रेफ़रल कोड डालें।"
    with db_session() as c:
        me = c.execute("SELECT * FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not me or rget(me, "referred_by", None): return False, "रेफ़रल पहले से लिंक है।"
        if c.execute("SELECT id FROM orders WHERE buyer_id=? AND payment_status IN ('approved','pending') LIMIT 1", (int(uid),)).fetchone(): return False, "रेफ़रल केवल पहली डील से पहले लागू होता है।"
        ref_u = c.execute("SELECT * FROM sm_users WHERE UPPER(referral_code)=?", (clean_c,)).fetchone()
        if not ref_u: return False, "❌ अमान्य रेफ़रल कोड।"
        if _same_identity(me, ref_u): return False, "🚫 सेल्फ़-रेफ़रल वर्जित है!"
        c.execute("UPDATE sm_users SET referred_by=? WHERE id=?", (int(ref_u["id"]), int(uid)))
    invalidate_user_cache(); return True, f"🎉 रेफ़रल कोड {clean_c} लागू!"

def calculate_discounted_price(user, orig_price: int, promo_code: str = "") -> dict:
    rs, orig = get_ref_settings(), max(1, int(orig_price or 0))
    res = {"orig_price": orig, "final_price": orig, "discount_amt": 0, "coupon_code": "", "coupon_disc": 0, "referrer_id": None, "ref_comm_amt": 0, "eligible": False, "note": ""}
    ref_eligible = False
    if user and rs["enabled"]:
        ref_by, used = rget(user, "referred_by", None), int(rget(user, "referral_deals_used", 0) or 0)
        if ref_by and used < rs["max_deals"] and orig >= rs["min_order"]:
            with db_session() as c:
                ref_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_by),)).fetchone()
                if ref_u and not _same_identity(user, ref_u):
                    ref_eligible = True
                    if str(promo_code or "").strip(): res["note"] = "रेफ़रल छूट के साथ कूपन लागू नहीं होगा।"
                    final_p = max(1, orig - int(round(orig * rs["discount_pct"] / 100.0)))
                    comm_amt = int(round(final_p * rs["comm_pct"] / 100.0)) if rs["comm_pct"] > 0 else 0
                    res.update({"final_price": final_p, "discount_amt": orig - final_p, "referrer_id": int(ref_by), "ref_comm_amt": comm_amt, "eligible": True, "note": f"🎁 रेफ़रल डील #{used + 1}/{rs['max_deals']}: {rs['discount_pct']}% छूट!"})
                    return res
    cp = re.sub(r"[^A-Z0-9]", "", str(promo_code or "").strip().upper())
    if cp and not ref_eligible:
        with db_session() as c:
            row = c.execute("SELECT * FROM coupons WHERE UPPER(code)=? AND active=1", (cp,)).fetchone()
            if not row or int(row["used_count"] or 0) >= int(row["max_uses"] or 0): res["note"] = "❌ कूपन अमान्य या समाप्त।"
            else:
                cd = int(round(orig * int(row["discount_pct"]) / 100.0))
                res.update({"final_price": max(1, orig - cd), "coupon_code": cp, "coupon_disc": cd, "note": f"🎟️ कूपन {cp}: {row['discount_pct']}% छूट!"})
    return res

get_sub_price = lambda: max(10, int(float(get_set("subscription_price", "199") or 199)))
get_per_page_rate = lambda: max(0.01, float(get_set("per_page_rate", "0.30") or 0.30))

def has_active_sub(u) -> tuple[bool, str]:
    exp_s = str(rget(u, "sub_expires_at", "")).strip()
    if exp_s:
        try:
            exp_dt = IST_TZ.localize(datetime.strptime(exp_s, "%Y-%m-%d %H:%M:%S"))
            if exp_dt > now_ist(): return True, exp_dt.strftime("%d-%m-%Y %I:%M %p")
        except Exception: pass
    return False, ""

def activate_user_subscription(c: DualConn, uid: int, days: int = 30) -> str:
    row, base = c.execute("SELECT sub_expires_at FROM sm_users WHERE id=?", (int(uid),)).fetchone(), now_ist()
    if row and str(row["sub_expires_at"] or "").strip():
        try:
            old_dt = IST_TZ.localize(datetime.strptime(row["sub_expires_at"], "%Y-%m-%d %H:%M:%S"))
            if old_dt > base: base = old_dt
        except Exception: pass
    new_exp = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE sm_users SET sub_expires_at=? WHERE id=?", (new_exp, int(uid)))
    invalidate_user_cache(); return new_exp

def split_content_pages(text: str, max_chars: int = CHARS_PER_PAGE) -> list[str]:
    clean = str(text or "").strip()
    if not clean: return [""]
    pages, cur = [], ""
    for p in clean.split("\n"):
        if len(cur) + len(p) + 1 <= max_chars: cur = f"{cur}\n{p}".strip() if cur else p
        else:
            if cur: pages.append(cur); cur = ""
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars); cut = cut if cut > max_chars // 2 else max_chars
                pages.append(p[:cut].strip()); p = p[cut:].strip()
            cur = p
    if cur: pages.append(cur)
    return pages or [clean]

def credit_page_read_earning(reader_id: int, script_id: int, seller_id: int, script_title: str, page_no: int, elapsed_sec: int, rate_rs: float) -> tuple[bool, str]:
    if elapsed_sec < PAGE_READ_SECONDS: return False, f"⏳ अभी {elapsed_sec}s हुए हैं। कृपया 3 मिनट पढ़ें।"
    if int(reader_id) == int(seller_id): return False, "ℹ️ स्वयं के पढ़ने पर कमाई नहीं जुड़ती।"
    rate_paise, rdate = max(1, int(round(float(rate_rs) * 100))), today_iso()
    with db_session() as c:
        if c.execute("SELECT id FROM page_reads WHERE reader_id=? AND script_id=? AND page_no=? AND read_date=?", (int(reader_id), int(script_id), int(page_no), rdate)).fetchone():
            return False, "✅ आज इस पेज का व्यू पहले ही गिना जा चुका है।"
        c.execute("INSERT INTO page_reads (reader_id,script_id,seller_id,page_no,duration_sec,rate_paise,read_date,created_at) VALUES (?,?,?,?,?,?,?,?)", (int(reader_id), int(script_id), int(seller_id), int(page_no), int(elapsed_sec), rate_paise, rdate, now_str()))
        c.execute("UPDATE scripts SET sub_page_reads=COALESCE(sub_page_reads,0)+1 WHERE id=?", (int(script_id),))
        _credit_user_paise(c, int(seller_id), rate_paise, f"KDP Read: {script_title[:18]} P.{page_no}")
    clear_script_caches(); invalidate_user_cache()
    return True, f"🎉 3 मिनट पूरे! लेखक को ₹{rate_paise/100:.2f} जुड़े।"

def _shingles(txt: str, n: int = 4) -> set[str]:
    words = re.findall(r"\w+", str(txt or "").lower())
    return set(words) if len(words) < n else {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}

def check_copyright_cross_match(title: str, preview: str, full_text: str, existing_rows=None) -> tuple[bool, int, int, int, list[str]]:
    all_txt, words = f"{title}\n{preview}\n{full_text}".lower(), re.findall(r"\w+", full_text.lower())
    uniq_words, warnings = set(words), []
    if len(words) < 12 or len(uniq_words) < 8: return True, 0, 0, 0, ["❌ जानकारी बहुत कम है (≥12 सही शब्द लिखें)।"]
    if len(words) >= 30 and (len(uniq_words) / len(words)) < 0.18: return True, 0, 0, 0, ["❌ Spam Detected."]
    for pat, msg in [(r"©|copyright|all rights reserved|isbn\s*[-:]?\s*\d", "कॉपीराइट चिन्ह"), (r"pocket\s*fm|kukufm|pratlipi|wattpad|scribd", "दूसरे प्लेटफॉर्म का नाम"), (r"https?://|www\.|t\.me/", "बाहरी लिंक")]:
        if re.search(pat, all_txt, flags=re.I): warnings.append(msg)
    max_sim, match_sid, match_uid = 0, 0, 0
    if existing_rows:
        s_new = _shingles(full_text, 4)
        for er in existing_rows:
            s_old = _shingles(er["full_content"], 4)
            if s_new and s_old:
                sim = int(round(100 * len(s_new & s_old) / max(1, min(len(s_new), len(s_old)))))
                if sim > max_sim: max_sim, match_sid, match_uid = sim, int(er["id"]), int(er["seller_id"])
    if max_sim >= 35: warnings.append(f"पुरानी रचना #{match_sid} से {max_sim}% समानता (30% स्प्लिट लागू)")
    return False, max_sim, match_sid, match_uid, warnings

def _prepare_rgb(raw_bytes: bytes):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255)); rgba = img.convert("RGBA"); bg.paste(rgba, mask=rgba.split()[3]); return bg
    return img.convert("RGB")

def compress_image_b64(raw_bytes: bytes, max_bytes: int, max_dim: tuple[int, int] = (600, 800)) -> str:
    img = _prepare_rgb(raw_bytes); img.thumbnail(max_dim); best = None; fmt = "WEBP" if max_bytes <= 45 * 1024 else "JPEG"
    for _ in range(5):
        for q in (80, 68, 56, 44, 34, 24):
            buf = io.BytesIO(); img.save(buf, format=fmt, quality=q, optimize=True); data = buf.getvalue(); best = data
            if len(data) <= max_bytes: return f"data:{'image/webp' if fmt=='WEBP' else 'image/jpeg'};base64," + base64.b64encode(data).decode("ascii")
        img = img.resize((max(100, int(img.width * 0.75)), max(120, int(img.height * 0.75))))
    return f"data:{'image/webp' if fmt=='WEBP' else 'image/jpeg'};base64," + base64.b64encode(best).decode("ascii")

compress_cover_b64 = lambda rb, mb=MAX_COVER_BYTES: compress_image_b64(rb, mb, (600, 800))
compress_screenshot_b64 = lambda rb, mb=MAX_SCREENSHOT_BYTES: compress_image_b64(rb, mb, (900, 1200))

def compress_dp_1_to_3kb(raw_bytes: bytes) -> str:
    base_img, best_under_3k = _prepare_rgb(raw_bytes), None
    for side in (96, 84, 72, 64, 56, 48, 40, 120, 144):
        sq = ImageOps.fit(base_img, (side, side))
        for q in (82, 70, 58, 46, 36, 26, 18, 12, 92):
            buf = io.BytesIO(); sq.save(buf, format="JPEG", quality=q, optimize=True); data = buf.getvalue()
            if MIN_DP_BYTES <= len(data) <= MAX_DP_BYTES: return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
            if len(data) <= MAX_DP_BYTES and (best_under_3k is None or len(data) > len(best_under_3k)): best_under_3k = data
    if best_under_3k is None:
        buf = io.BytesIO(); ImageOps.fit(base_img, (32, 32)).save(buf, format="JPEG", quality=10, optimize=True); best_under_3k = buf.getvalue()[:MAX_DP_BYTES]
    return "data:image/jpeg;base64," + base64.b64encode(best_under_3k).decode("ascii")

def extract_docx_text(raw_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(raw_bytes))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            rt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if rt: parts.append(rt)
    return "\n\n".join(parts)

make_upi_uri = lambda upi, amt, note: f"upi://pay?pa={urllib.parse.quote(str(upi).strip())}&pn=ScriptMandi&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"

@st.cache_data(ttl=300, show_spinner=False)
def make_qr_cached(upi: str, amt: int, note: str):
    uri = make_upi_uri(upi, amt, note)
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2); qr.add_data(uri); qr.make(fit=True)
        buf = io.BytesIO(); qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def rzp_link(amt: int, desc: str, name: str, phone: str, ref_id: str, kid: str, ksec: str):
    if not (kid and ksec): return False, "Razorpay Keys सेट नहीं हैं।"
    pl = {"amount": int(amt) * 100, "currency": "INR", "description": desc[:150], "reference_id": ref_id[:40], "customer": {"name": name[:60], "contact": f"+91{clean_phone(phone) or '9999999999'}"}}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request("https://api.razorpay.com/v1/payment_links", data=json.dumps(pl).encode(), headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r: return True, json.loads(r.read().decode())
    except Exception as e: return False, str(e)

def rzp_check(plink_id: str, kid: str, ksec: str):
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(f"https://api.razorpay.com/v1/payment_links/{plink_id}", headers={"Authorization": f"Basic {auth}"})
        with urllib.request.urlopen(req, timeout=10) as r: return True, json.loads(r.read().decode())
    except Exception as e: return False, {"error": str(e)}

def save_order_proof_row(c: DualConn, o, note: str = ""):
    if not o: return
    c.execute("INSERT INTO order_proof_archive (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(orig_order_id) DO UPDATE SET refund_phone=excluded.refund_phone,payment_status=excluded.payment_status,refund_status=excluded.refund_status,unlock_code=excluded.unlock_code,refunded_at=excluded.refunded_at,archived_at=excluded.archived_at,note=CASE WHEN excluded.note!='' THEN excluded.note ELSE order_proof_archive.note END",
              (int(o["id"]), int(rget(o, "script_id", 0) or 0), str(rget(o, "script_title", "") or ""), str(rget(o, "buyer_name", "") or ""), str(rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or ""), str(rget(o, "utr_number", "") or ""), str(rget(o, "payment_method", "upi") or "upi"), int(rget(o, "amount", 0) or 0), str(rget(o, "payment_status", "pending") or "pending"), str(rget(o, "refund_status", "none") or "none"), str(rget(o, "unlock_code", "") or ""), str(rget(o, "created_at", "") or ""), str(rget(o, "refunded_at", "") or ""), now_str(), str(note or "")))

def sync_orders_to_proof_archive():
    try:
        with db_session() as c:
            for o in c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall(): save_order_proof_row(c, o)
    except Exception: pass

def cleanup_old_refunded_orders(force: bool = False):
    now_ts = time.time()
    if not force and (now_ts - float(st.session_state.get("_last_refund_cleanup_ts", 0.0) or 0.0)) < 300: return
    st.session_state["_last_refund_cleanup_ts"] = now_ts
    cutoff = now_ist() - timedelta(hours=24)
    try:
        with db_session() as c:
            for r in c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall():
                ts_str, dt = str(rget(r, "refunded_at", "") or "").strip(), None
                if ts_str:
                    try: dt = IST_TZ.localize(datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S"))
                    except Exception: dt = None
                if dt is not None and dt <= cutoff:
                    save_order_proof_row(c, r, note="Auto-archived 24h"); c.execute("DELETE FROM orders WHERE id=? AND payment_status='rejected' AND refund_status='refunded'", (int(r["id"]),))
    except Exception: pass

def approve_order_db(oid: int, new_utr: str = "") -> str:
    code, inv_no = f"SM-{secrets.token_hex(3).upper()}", f"INV-{now_ist().strftime('%Y%m%d')}-{int(oid)}"
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
        if not o or o["payment_status"] == "approved": return o["unlock_code"] if o else code
        res = c.execute("UPDATE orders SET payment_status='approved',unlock_code=?,invoice_no=?,approved_at=?,utr_number=COALESCE(NULLIF(?,''),utr_number) WHERE id=? AND payment_status='pending'", (code, inv_no, now_str(), new_utr, int(oid)))
        if res.rowcount != 1: return code
        s_row = c.execute("SELECT * FROM scripts WHERE id=?", (int(o["script_id"]),)).fetchone()
        split = compute_sale_split(int(o["amount"] or 0), dict(s_row) if s_row else {}, str(rget(o, "payment_method", "upi")))
        c.execute("UPDATE orders SET commission_rate=?,commission_amount=?,admin_cut=?,gstc_amount=?,gateway_fee_paise=?,seller_earning=?,seller_paise=?,orig_author_id=?,orig_author_earning=? WHERE id=?",
                  (split["comm_rate"], split["app_rs"], split["app_rs"], split["gstc_rs"], split["gw_paise"], split["seller_rs"], split["seller_paise"], split["orig_author_id"], split["orig_author_paise"] // 100, int(oid)))
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (int(o["script_id"]),))
        if str(rget(o, "license_type", "normal")) == "exclusive" and o["buyer_id"]:
            c.execute("UPDATE scripts SET is_sold_out=1, exclusive_buyer_id=?, exclusive_reserve_until=0 WHERE id=?", (int(o["buyer_id"]), int(o["script_id"])))
            c.execute("DELETE FROM cart_items WHERE script_id=?", (int(o["script_id"]),))
        _credit_user_paise(c, int(o["seller_id"]), split["seller_paise"], f"Sale #{oid} ({inv_no} | GW:-₹{split['gw_paise']/100:.2f})")
        if split["orig_author_id"] and split["orig_author_paise"] > 0:
            _credit_user_paise(c, split["orig_author_id"], split["orig_author_paise"], f"Royalty 50% (#{oid})")
        cur_gstc, cur_adm = int(float(get_set("gstc_wallet_paise", "0") or 0)) + split["gstc_paise"], int(float(get_set("admin_comm_paise", "0") or 0)) + split["app_paise"]
        c.execute("INSERT INTO app_settings (key,value) VALUES ('gstc_wallet_paise',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(cur_gstc),))
        c.execute("INSERT INTO app_settings (key,value) VALUES ('admin_comm_paise',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(cur_adm),))
        c.execute("INSERT INTO gstc_ledger (order_id,script_title,sale_amount,gstc_rate,gstc_paise,gateway_fee_paise,note,created_at) VALUES (?,?,?,?,?,?,?,?)", (int(oid), str(o["script_title"])[:40], int(o["amount"] or 0), split["gstc_rate"], split["gstc_paise"], split["gw_paise"], f"{inv_no}", now_str()))
        cp_c = str(rget(o, "coupon_code", "") or "").strip()
        if cp_c: c.execute("UPDATE coupons SET used_count=COALESCE(used_count,0)+1 WHERE UPPER(code)=?", (cp_c.upper(),))
        ref_id, ref_comm, buyer_id = rget(o, "referrer_id", None), int(rget(o, "referral_commission", 0) or 0), rget(o, "buyer_id", None)
        if buyer_id and int(rget(o, "discount_amount", 0) or 0) > 0: c.execute("UPDATE sm_users SET referral_deals_used=COALESCE(referral_deals_used,0)+1 WHERE id=?", (int(buyer_id),))
        if ref_id and ref_comm > 0 and int(rget(o, "referral_rewarded", 0) or 0) == 0:
            ref_u, buy_u = c.execute("SELECT * FROM sm_users WHERE id=?", (int(ref_id),)).fetchone(), (c.execute("SELECT * FROM sm_users WHERE id=?", (int(buyer_id),)).fetchone() if buyer_id else None)
            if ref_u and (not buy_u or not _same_identity(ref_u, buy_u)):
                _credit_user_paise(c, int(ref_id), ref_comm * 100, f"Referral Bonus (#{oid})"); c.execute("UPDATE orders SET referral_rewarded=1 WHERE id=?", (int(oid),))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note=f"Approved {inv_no}")
    get_all_settings.clear(); clear_script_caches(); invalidate_user_cache(); return code

def reject_order_and_reverse_referral(oid: int):
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
        if not o: return
        if int(rget(o, "referral_rewarded", 0) or 0) == 1 and rget(o, "referrer_id", None) and int(rget(o, "referral_commission", 0) or 0) > 0:
            _debit_user_paise(c, int(o["referrer_id"]), int(o["referral_commission"]) * 100, f"Referral Reversal (#{oid})")
            c.execute("UPDATE orders SET referral_rewarded=0 WHERE id=?", (int(oid),))
        c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=?", (int(oid),))
        if str(rget(o, "license_type", "")) == "exclusive": c.execute("UPDATE scripts SET exclusive_reserve_until=0, exclusive_reserve_by=NULL WHERE id=?", (int(o["script_id"]),))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note="Rejected")
    clear_script_caches(); invalidate_user_cache()

def delete_user_script(sid: int, uid: int, u_wh: str, cov_path: str = "", is_admin_override: bool = False):
    with db_session() as c:
        if is_admin_override: c.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
        else: c.execute("DELETE FROM scripts WHERE id=? AND (seller_id=? OR seller_whatsapp=?) AND COALESCE(is_sold_out,0)=0", (int(sid), int(uid), str(u_wh)))
    if cov_path and not str(cov_path).startswith(("data:image/", "http://", "https://")):
        p = os.path.join(UPLOAD_DIR, str(cov_path))
        if os.path.isfile(p):
            try: os.remove(p)
            except Exception: pass
    clear_script_caches()

is_item_owner = lambda item, u: bool(u and int(rget(item, "is_sold_out", 0) or 0) == 0 and (int(rget(item, "seller_id", 0)) == int(u["id"]) or (str(rget(item, "seller_whatsapp", "")) == str(u["whatsapp"]) and not str(u["whatsapp"]).startswith("g_"))))

@st.cache_data(ttl=300, show_spinner=False)
def load_file(rel: str):
    if rel and not str(rel).startswith(("data:image/", "http://", "https://")) and os.path.isfile(os.path.join(UPLOAD_DIR, rel)):
        with open(os.path.join(UPLOAD_DIR, rel), "rb") as f: return f.read()
    return None

def render_cover(item):
    cov = str(rget(item, "cover_path", "")).strip()
    if cov.startswith(("data:image/", "http://", "https://")):
        st.markdown(f'<div style="margin:0.35rem 0 0.6rem 0;"><img src="{html.escape(cov, quote=True)}" style="width:190px;height:250px;object-fit:cover;border-radius:12px;border:1.5px solid #D97706;"></div>', unsafe_allow_html=True); return
    ob = load_file(cov)
    if ob: st.image(ob, width=200); return
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t, sub, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "subject", ""))), html.escape(str(rget(item, "author", "")))
    st.markdown(f'<div style="width:205px;min-height:265px;background:linear-gradient(155deg,{bg1},{bg2});border:1.5px solid {accent};border-left:8px solid {accent};border-radius:12px;padding:1rem;margin:0.45rem 0 0.8rem 0;display:flex;flex-direction:column;justify-content:space-between;"><div><div style="font-size:0.72rem;font-weight:800;color:#B45309;">{"📘 eBook" if rget(item, "item_type", "") == "eBook" else "🎬 Script"}</div><div style="font-size:0.76rem;color:#1F1F1F;background:#FFFFFF;display:inline-block;padding:0.15rem 0.45rem;border-radius:6px;margin-top:0.25rem;">{sub}</div></div><div style="font-size:1.12rem;font-weight:800;color:#1F1F1F;line-height:1.3;margin:0.8rem 0;">{t}</div><div style="border-top:1px solid rgba(0,0,0,0.12);padding-top:0.45rem;font-size:0.8rem;font-weight:700;color:#B45309;">✍️ {auth}</div></div>', unsafe_allow_html=True)

def render_yt_list_card(item):
    cov = str(rget(item, "cover_path", "")).strip()
    bg1, bg2, accent = COVER_THEMES.get(rget(item, "subject", ""), ("#F8FAFC", "#E2E8F0", "#B45309"))
    t, auth = html.escape(str(rget(item, "title", ""))), html.escape(str(rget(item, "author", "")))
    sub_lbl = str(rget(item, "sub_category", "")) if rget(item, "item_type", "") == "Script" else ""
    cat_txt, itype_icon, unlocks = html.escape(sub_lbl or str(rget(item, "subject", ""))), ("📘" if rget(item, "item_type", "") == "eBook" else "🎬"), int(rget(item, "unlocks_count", 0) or 0)
    badges = []
    if int(rget(item, "is_verified_creator", 0) or 0) == 1: badges.append('<span class="sm-ver-badge">✓ Verified</span>')
    if unlocks >= 5: badges.append('<span class="sm-best-badge">🔥 Bestseller</span>')
    if int(rget(item, "is_enrolled_sub", 0) or 0) == 1: badges.append('<span class="sm-subfree-badge">👑 Sub</span>')
    avg_r = float(rget(item, "avg_rating", 0) or 0); r_html = f' • ⭐ {avg_r:.1f}' if avg_r > 0 else ""
    if cov.startswith(("data:image/", "http://", "https://")):
        thumb = f'<img src="{html.escape(cov, quote=True)}" style="width:108px;height:72px;object-fit:cover;border-radius:10px;border:1px solid #DADCE0;display:block;">'
    else:
        ob = load_file(cov)
        thumb = f'<img src="data:image/png;base64,{base64.b64encode(ob).decode("ascii")}" style="width:108px;height:72px;object-fit:cover;border-radius:10px;border:1px solid #DADCE0;display:block;">' if ob else f'<div style="width:108px;height:72px;border-radius:10px;background:linear-gradient(135deg,{bg1},{bg2});border:1px solid {accent};padding:6px 7px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;box-sizing:border-box;"><div style="font-size:0.62rem;color:#B45309;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{itype_icon} {html.escape(str(rget(item, "subject", "")))}</div><div style="font-size:0.72rem;color:#1F1F1F;font-weight:800;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">{t}</div></div>'
    st.markdown(f'<div class="sm-yt-card"><div class="sm-yt-thumb">{thumb}</div><div class="sm-yt-meta"><div class="sm-yt-title">{t}</div><div class="sm-yt-sub">{cat_txt} • ✍️ {auth} {" ".join(badges)}</div><div class="sm-yt-price">₹{int(rget(item, "price", 0) or 0)} <span class="sm-yt-unlock">• 🔓 {unlocks}{r_html} • 📄 {int(rget(item, "page_count", 1) or 1)}p</span></div></div></div>', unsafe_allow_html=True)

def render_user_refund_notice(o):
    amt, ref_ph = int(rget(o, "amount", 0) or 0), str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or "-")
    st.success(f"आपका ₹{amt} का रिफंड {ref_ph} पर भेज दिया गया है।") if str(rget(o, "refund_status", "none") or "none").lower() == "refunded" else st.warning(f"पेमेंट रिजेक्ट: ₹{amt} का रिफंड {ref_ph} पर प्रोसेस में है।")

def render_protected_script_reader(text: str, user_label: str):
    wm_txt, safe_txt = html.escape(f"SCRIPT MANDI • {user_label} • DO NOT COPY"), html.escape(str(text or ""))
    st.markdown(f"""<div id="sm_prot_wrap" style="position:relative;overflow:hidden;background:#FFFFFF;border:1.5px solid #D97706;border-radius:12px;padding:1.1rem;user-select:none;-webkit-user-select:none;" oncontextmenu="return false;" oncopy="return false;"><div style="position:absolute;inset:0;pointer-events:none;opacity:0.09;font-size:0.82rem;font-weight:800;color:#B45309;transform:rotate(-24deg);display:flex;flex-wrap:wrap;gap:28px;justify-content:center;">{"<span>" + wm_txt + "</span>" * 16}</div><div style="position:relative;z-index:2;white-space:pre-wrap;line-height:1.8;font-size:1rem;color:#1F1F1F;">{safe_txt}</div></div><script>document.addEventListener('keydown',function(e){{if((e.ctrlKey||e.metaKey)&&['c','p','s','u'].includes(e.key.toLowerCase()))e.preventDefault();if(e.key==='PrintScreen'){{var el=document.getElementById('sm_prot_wrap');if(el){{el.style.filter='blur(12px)';setTimeout(function(){{el.style.filter='none';}},1800);}}}}}});</script>""", unsafe_allow_html=True)

def _popup_inner_body(nid: int):
    st.markdown(f'<div style="padding:0.35rem 0.2rem 0.7rem 0.2rem;text-align:center;"><div style="font-size:2.6rem;">✅</div><div style="font-size:1.1rem;font-weight:800;color:#B45309;margin:0.35rem 0;">सबमिट सफल! (#{nid})</div><div style="font-size:0.9rem;color:#1F1F1F;">आपकी रचना <b>Pending</b> में भेज दी गई है।</div></div>', unsafe_allow_html=True)
    if st.button("ठीक है (OK)", key=f"popup_ok_{nid}", type="primary", use_container_width=True): st.session_state._create_popup_id = None; st.rerun()

if hasattr(st, "dialog"):
    @st.dialog(" ")
    def show_upload_popup(nid: int): _popup_inner_body(nid)
else:
    def show_upload_popup(nid: int):
        with st.container(border=True): _popup_inner_body(nid)