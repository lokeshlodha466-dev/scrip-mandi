import base64, io, json, re, secrets, urllib.parse, urllib.request
from datetime import datetime, timedelta
import streamlit as st

try:
    import qrcode
    HAS_QR = True
except ImportError:
    HAS_QR = False

from sm_auth import has_active_sub, invalidate_user_cache
from sm_config import (
    COMM_RATE, DEFAULT_APP_SUB_PCT, DEFAULT_AUTH_SUB_PCT, DEFAULT_GSTC_RATE,
    DEFAULT_GW_FEE_RATE, DEFAULT_MAX_PAGE_PAISE, IST_TZ, clean_phone, now_ist,
    now_str, rget, safe_float, safe_int, today_iso,
)
from sm_db import (
    add_app_setting_paise, db_session, get_all_settings, get_set, log_admin_audit,
)

def safe_clear_caches():
    try:
        st.cache_data.clear()
    except Exception:
        pass

def is_valid_utr(utr: str) -> tuple[bool, str]:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not re.match(r"^\d{12}$", u):
        return False, "⚠️ सही 12 अंकों का UTR नंबर दर्ज करें।"
    if (
        len(set(u)) == 1
        or u in "01234567890123456789012"
        or u in "98765432109876543210987"
        or u in ("112233445566", "665544332211", "000000000001")
        or u == u[:2] * 6
        or u == u[:3] * 4
        or u == u[:4] * 3
    ):
        return False, "🚫 फर्जी या क्रमबद्ध UTR ब्लॉक है।"
    return True, u

def is_utr_used_anywhere(c, utr: str) -> bool:
    u = re.sub(r"\s+", "", str(utr or ""))
    if not u:
        return True
    for tbl, col in (
        ("orders", "utr_number"),
        ("subscription_orders", "utr_number"),
        ("order_proof_archive", "utr_number"),
        ("change_fee_orders", "utr_number"),
    ):
        if c.execute(f"SELECT id FROM {tbl} WHERE {col}=? LIMIT 1", (u,)).fetchone():
            return True
    return False

make_upi_uri = lambda upi, amt, note: (
    f"upi://pay?pa={urllib.parse.quote(str(upi).strip())}&pn=ScriptMandi"
    f"&am={int(amt)}&cu=INR&tn={urllib.parse.quote(note)}"
)

@st.cache_data(ttl=300, show_spinner=False)
def make_qr_cached(upi: str, amt: int, note: str):
    uri = make_upi_uri(upi, amt, note)
    if HAS_QR:
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(uri)
        qr.make(fit=True)
        buf = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return buf.getvalue(), uri
    return None, uri

def rzp_link(amt: int, desc: str, name: str, phone: str, ref_id: str, kid: str, ksec: str):
    if not (kid and ksec):
        return False, "Razorpay Keys सेट नहीं हैं।"
    uniq_ref = f"{ref_id[:32]}_{secrets.token_hex(2)}"
    pl = {
        "amount": int(amt) * 100,
        "currency": "INR",
        "description": desc[:150],
        "reference_id": uniq_ref[:40],
        "customer": {"name": name[:60], "contact": f"+91{clean_phone(phone) or '9999999999'}"},
    }
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(
            "https://api.razorpay.com/v1/payment_links",
            data=json.dumps(pl).encode(),
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as r:
            return True, json.loads(r.read().decode())
    except Exception as e:
        return False, str(e)

def rzp_check(plink_id: str, kid: str, ksec: str):
    if not (kid and ksec and plink_id):
        return False, {"error": "Missing credentials"}
    auth = base64.b64encode(f"{kid}:{ksec}".encode()).decode()
    try:
        req = urllib.request.Request(
            f"https://api.razorpay.com/v1/payment_links/{plink_id}",
            headers={"Authorization": f"Basic {auth}"},
        )
        with urllib.request.urlopen(req, timeout=12) as r:
            return True, json.loads(r.read().decode())
    except Exception as e:
        return False, {"error": str(e)}

def verify_rzp_payment_server(plink_id: str, expected_rs: int, expected_ref_prefix: str, kid: str, ksec: str) -> tuple[bool, str, str]:
    """Server-side verification of status, amount, currency, and reference_id."""
    ok, fd = rzp_check(plink_id, kid, ksec)
    if not ok:
        return False, "", f"Razorpay संपर्क त्रुटि: {fd.get('error', 'Retry')}"
    status = str(fd.get("status") or "").lower()
    if status != "paid":
        return False, "", f"स्टेटस: {status or 'pending'}"
    paid_paise = safe_int(fd.get("amount_paid") or fd.get("amount"), 0)
    if paid_paise < int(expected_rs) * 100 or str(fd.get("currency") or "").upper() != "INR":
        return False, "", "⚠️ पेमेंट राशि या मुद्रा मेल नहीं खा रही।"
    ref_got = str(fd.get("reference_id") or "")
    if expected_ref_prefix and not ref_got.startswith(expected_ref_prefix):
        return False, "", "⚠️ ऑर्डर रेफ़रेंस मेल नहीं खा रहा।"
    pid = str((fd.get("payments") or [{}])[0].get("payment_id") or plink_id)
    return True, pid, "paid"

get_gstc_rate = lambda: max(0.0, min(10.0, safe_float(get_set("gstc_rate", str(DEFAULT_GSTC_RATE)), DEFAULT_GSTC_RATE)))
get_gw_fee_rate = lambda: max(0.0, min(10.0, safe_float(get_set("gateway_fee_rate", str(DEFAULT_GW_FEE_RATE)), DEFAULT_GW_FEE_RATE)))

def apply_coupon_discount(orig_price: int, promo_code: str = "") -> dict:
    orig = max(1, int(orig_price or 0))
    res = {"orig_price": orig, "final_price": orig, "coupon_code": "", "coupon_disc": 0, "note": ""}
    cp = re.sub(r"[^A-Z0-9]", "", str(promo_code or "").strip().upper())
    if cp:
        with db_session() as c:
            row = c.execute("SELECT * FROM coupons WHERE UPPER(code)=? AND active=1", (cp,)).fetchone()
            exp_s = str(rget(row, "expires_at", "") or "").strip() if row else ""
            expired = bool(exp_s and exp_s < today_iso())
            if not row or expired or safe_int(row["used_count"], 0) >= safe_int(row["max_uses"], 0):
                res["note"] = "❌ कूपन अमान्य, उपयोग पूरा या समाप्त हो चुका है।"
            else:
                cd = int(round(orig * safe_int(row["discount_pct"], 0) / 100.0))
                res.update({"final_price": max(1, orig - cd), "coupon_code": cp, "coupon_disc": cd, "note": f"🎟️ कूपन {cp}: {row['discount_pct']}% छूट!"})
    return res

def compute_sale_split(sale_amount_rs: int, script_row: dict, payment_method: str, seller_penalty_90: int = 0) -> dict:
    amt_p = int(round(max(1, int(sale_amount_rs)) * 100))
    gstc_rate = get_gstc_rate()
    gw_rate = get_gw_fee_rate() if payment_method in ("razorpay", "upi") else 0.0
    base_comm = safe_int(get_set("commission_rate", str(COMM_RATE)), COMM_RATE)
    gstc_p = int(round(amt_p * gstc_rate / 100.0))
    gw_p = int(round(amt_p * gw_rate / 100.0))
    match_pct = safe_int(rget(script_row, "copy_match_pct", 0), 0)
    claim_ok = safe_int(rget(script_row, "copy_claim_approved", 0), 0)
    orig_auth_id = rget(script_row, "copy_orig_author_id", None)
    tier = safe_int(rget(script_row, "daily_upload_tier", 1), 1)
    perk = safe_int(rget(script_row, "low_comm_perk", 0), 0)
    orig_auth_p = 0

    if seller_penalty_90 == 1 or tier >= 4:
        sel_g = int(round(amt_p * 10.0 / 100.0))
        seller_p = max(0, sel_g - gw_p)
        app_p = max(0, amt_p - sel_g - gstc_p)
        comm_used = 90
    elif match_pct >= 35:
        up_g = int(round(amt_p * 30.0 / 100.0))
        seller_p = max(0, up_g - gw_p)
        orig_auth_p = int(round(amt_p * 50.0 / 100.0)) if (claim_ok == 1 and orig_auth_id) else 0
        app_p = max(0, amt_p - up_g - orig_auth_p - gstc_p)
        comm_used = round(app_p * 100.0 / max(1, amt_p))
    else:
        comm_used = 10 if perk == 1 else base_comm
        app_p = int(round(amt_p * comm_used / 100.0))
        seller_p = max(0, amt_p - app_p - gstc_p - gw_p)

    return {
        "amount_rs": int(sale_amount_rs), "comm_rate": int(comm_used),
        "app_paise": int(app_p), "app_rs": int(round(app_p / 100.0)),
        "gstc_rate": float(gstc_rate), "gstc_paise": int(gstc_p), "gstc_rs": int(round(gstc_p / 100.0)),
        "gw_rate": float(gw_rate), "gw_paise": int(gw_p),
        "seller_paise": int(seller_p), "seller_rs": seller_p // 100,
        "orig_author_id": int(orig_auth_id) if (claim_ok == 1 and orig_auth_id) else None,
        "orig_author_paise": int(orig_auth_p),
    }

def _credit_author_payout_paise(c, uid: int, add_paise: int, note: str):
    if add_paise <= 0:
        return
    c.execute(
        "UPDATE sm_users SET pending_payout_paise=COALESCE(pending_payout_paise,0)+?, total_earned_paise=COALESCE(total_earned_paise,0)+? WHERE id=?",
        (int(add_paise), int(add_paise), int(uid)),
    )
    c.execute(
        "INSERT INTO payout_ledger (user_id,tx_type,amount,amount_paise,note,created_at) VALUES (?,'credit',?,?,?,?)",
        (int(uid), int(add_paise) // 100, int(add_paise), f"{note} (+₹{add_paise/100:.2f})", now_str()),
    )

def save_order_proof_row(c, o, note: str = ""):
    if not o:
        return
    c.execute(
        "INSERT INTO order_proof_archive (orig_order_id,script_id,script_title,buyer_name,buyer_whatsapp,refund_phone,utr_number,payment_method,amount,payment_status,refund_status,unlock_code,order_created_at,refunded_at,archived_at,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(orig_order_id) DO UPDATE SET refund_phone=excluded.refund_phone,payment_status=excluded.payment_status,refund_status=excluded.refund_status,unlock_code=excluded.unlock_code,refunded_at=excluded.refunded_at,archived_at=excluded.archived_at,note=CASE WHEN excluded.note!='' THEN excluded.note ELSE order_proof_archive.note END",
        (
            int(o["id"]), safe_int(rget(o, "script_id", 0), 0), str(rget(o, "script_title", "") or ""),
            str(rget(o, "buyer_name", "") or ""), str(rget(o, "buyer_whatsapp", "") or ""),
            str(rget(o, "refund_phone", "") or rget(o, "buyer_whatsapp", "") or ""),
            str(rget(o, "utr_number", "") or ""), str(rget(o, "payment_method", "razorpay") or "razorpay"),
            safe_int(rget(o, "amount", 0), 0), str(rget(o, "payment_status", "pending") or "pending"),
            str(rget(o, "refund_status", "none") or "none"), str(rget(o, "unlock_code", "") or ""),
            str(rget(o, "created_at", "") or ""), str(rget(o, "refunded_at", "") or ""), now_str(), str(note or ""),
        ),
    )

def approve_order_db(oid: int, new_utr: str = "", clear_ui_caches: bool = True) -> str:
    code = f"SM-{secrets.token_hex(3).upper()}"
    inv_no = f"INV-{now_ist().strftime('%Y%m%d')}-{int(oid):04d}"
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
        if not o or o["payment_status"] == "approved":
            return o["unlock_code"] if o else code
        s_row = c.execute("SELECT * FROM scripts WHERE id=?", (int(o["script_id"]),)).fetchone()
        if s_row and str(rget(o, "license_type", "standard")) == "exclusive" and safe_int(s_row["is_sold_out"], 0) == 1:
            c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=? AND payment_status='pending'", (int(oid),))
            save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note="Auto-Rejected: Already Exclusive Sold")
            return ""
        res = c.execute(
            "UPDATE orders SET payment_status='approved',unlock_code=?,invoice_no=?,approved_at=?,utr_number=COALESCE(NULLIF(?,''),utr_number) WHERE id=? AND payment_status='pending'",
            (code, inv_no, now_str(), new_utr, int(oid)),
        )
        if res.rowcount != 1:
            return code
        sel_u = c.execute("SELECT penalty_90_10 FROM sm_users WHERE id=?", (int(o["seller_id"]),)).fetchone()
        pen90 = safe_int(sel_u["penalty_90_10"], 0) if sel_u else 0
        split = compute_sale_split(safe_int(o["amount"], 0), dict(s_row) if s_row else {}, str(rget(o, "payment_method", "razorpay")), pen90)
        c.execute(
            "UPDATE orders SET commission_rate=?,commission_amount=?,admin_cut=?,gstc_amount=?,gateway_fee_paise=?,seller_earning=?,seller_paise=?,orig_author_id=?,orig_author_earning=? WHERE id=?",
            (split["comm_rate"], split["app_rs"], split["app_rs"], split["gstc_rs"], split["gw_paise"], split["seller_rs"], split["seller_paise"], split["orig_author_id"], split["orig_author_paise"] // 100, int(oid)),
        )
        c.execute("UPDATE scripts SET unlocks_count=unlocks_count+1 WHERE id=?", (int(o["script_id"]),))
        if str(rget(o, "license_type", "standard")) == "exclusive" and o["buyer_id"]:
            c.execute("UPDATE scripts SET is_sold_out=1, exclusive_buyer_id=?, exclusive_reserve_until=0 WHERE id=?", (int(o["buyer_id"]), int(o["script_id"])))
            c.execute("DELETE FROM cart_items WHERE script_id=?", (int(o["script_id"]),))
        _credit_author_payout_paise(c, int(o["seller_id"]), split["seller_paise"], f"Sale #{oid} ({inv_no} | GW:-₹{split['gw_paise']/100:.2f})")
        if split["orig_author_id"] and split["orig_author_paise"] > 0:
            _credit_author_payout_paise(c, split["orig_author_id"], split["orig_author_paise"], f"Royalty 50% (#{oid})")
        add_app_setting_paise(c, "gstc_wallet_paise", split["gstc_paise"])
        add_app_setting_paise(c, "admin_comm_paise", split["app_paise"])
        c.execute(
            "INSERT INTO gstc_ledger (order_id,script_title,sale_amount,gstc_rate,gstc_paise,gateway_fee_paise,note,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (int(oid), str(o["script_title"])[:40], safe_int(o["amount"], 0), split["gstc_rate"], split["gstc_paise"], split["gw_paise"], inv_no, now_str()),
        )
        cp_c = str(rget(o, "coupon_code", "") or "").strip()
        if cp_c:
            c.execute("UPDATE coupons SET used_count=COALESCE(used_count,0)+1 WHERE UPPER(code)=?", (cp_c.upper(),))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note=f"Approved {inv_no}")
    if clear_ui_caches:
        safe_clear_caches()
        invalidate_user_cache()
    return code

def reject_order_db(oid: int):
    with db_session() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone()
        if not o:
            return
        c.execute("UPDATE orders SET payment_status='rejected', refund_status='pending_refund' WHERE id=?", (int(oid),))
        if str(rget(o, "license_type", "")) == "exclusive":
            c.execute("UPDATE scripts SET exclusive_reserve_until=0, exclusive_reserve_by=NULL WHERE id=?", (int(o["script_id"]),))
        save_order_proof_row(c, c.execute("SELECT * FROM orders WHERE id=?", (int(oid),)).fetchone(), note="Rejected")
    safe_clear_caches()
    invalidate_user_cache()

def approve_subscription_order(so_id: int, new_utr: str = "", clear_ui_caches: bool = True) -> bool:
    inv_no = f"SUB-{now_ist().strftime('%Y%m%d')}-{int(so_id):04d}"
    with db_session() as c:
        so = c.execute("SELECT * FROM subscription_orders WHERE id=?", (int(so_id),)).fetchone()
        if not so or so["status"] == "approved":
            return False
        if c.execute("UPDATE subscription_orders SET status='approved', invoice_no=?, approved_at=?, utr_number=COALESCE(NULLIF(?,''),utr_number) WHERE id=? AND status='pending'", (inv_no, now_str(), new_utr, int(so_id))).rowcount != 1:
            return False
        amt_p = safe_int(so["amount"], 0) * 100
        app_pct = max(0, min(100, safe_int(get_set("app_sub_pct", str(DEFAULT_APP_SUB_PCT)), DEFAULT_APP_SUB_PCT)))
        auth_pct = max(0, min(100 - app_pct, safe_int(get_set("author_sub_pct", str(DEFAULT_AUTH_SUB_PCT)), DEFAULT_AUTH_SUB_PCT)))
        app_p = int(round(amt_p * app_pct / 100.0))
        auth_p = int(round(amt_p * auth_pct / 100.0))
        add_app_setting_paise(c, "sub_app_paise", app_p)
        add_app_setting_paise(c, "author_fund_paise", auth_p)

        hrs = max(1, safe_int(rget(so, "hours", 720), 720))
        u_cur = c.execute("SELECT plan_tier, sub_expires_at FROM sm_users WHERE id=?", (int(so["user_id"]),)).fetchone()
        base_dt = now_ist()
        new_tier = safe_int(so["plan_tier"], 1)
        if u_cur and str(u_cur["sub_expires_at"] or "").strip():
            try:
                old_exp = IST_TZ.localize(datetime.strptime(str(u_cur["sub_expires_at"]).strip(), "%Y-%m-%d %H:%M:%S"))
                if old_exp > base_dt:
                    base_dt = old_exp
                    new_tier = max(safe_int(u_cur["plan_tier"], 1), new_tier)
            except Exception:
                pass
        exp_dt = base_dt + timedelta(hours=hrs)
        c.execute(
            "UPDATE sm_users SET plan_tier=?, sub_started_at=?, sub_expires_at=? WHERE id=?",
            (new_tier, now_ist().strftime("%Y-%m-%d %H:%M:%S"), exp_dt.strftime("%Y-%m-%d %H:%M:%S"), int(so["user_id"])),
        )
        c.execute(
            "INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)",
            (int(so["user_id"]), f"👑 {so['plan_name']} सक्रिय!", f"इनवॉइस {inv_no} • वैधता: {exp_dt.strftime('%d-%m-%Y %I:%M %p')}", now_str()),
        )
        log_admin_audit(c, "SUB_APPROVE", f"Sub #{so_id} (User #{so['user_id']})", f"₹{so['amount']} | App ₹{app_p/100:.2f} | Fund ₹{auth_p/100:.2f}")
    if clear_ui_caches:
        safe_clear_caches()
        invalidate_user_cache()
    return True

def reject_subscription_order(so_id: int) -> bool:
    with db_session() as c:
        res = c.execute("UPDATE subscription_orders SET status='rejected', refund_status='pending_refund' WHERE id=? AND status='pending'", (int(so_id),))
        if res.rowcount == 1:
            log_admin_audit(c, "SUB_REJECT", f"Sub #{so_id}", "Marked rejected / pending_refund")
            invalidate_user_cache()
            return True
    return False

def distribute_author_revenue_fund(clear_ui_caches: bool = True) -> tuple[int, int, int]:
    """Distributes 40% Author Revenue Fund among eligible authors up to configured max ₹/page."""
    with db_session() as c:
        row_f = c.execute("SELECT value FROM app_settings WHERE key='author_fund_paise'").fetchone()
        fund_p = safe_int(float(row_f["value"]) if row_f else 0, 0)
        row_m = c.execute("SELECT value FROM app_settings WHERE key='max_page_rate_paise'").fetchone()
        max_p = max(1, safe_int(float(row_m["value"]) if row_m else DEFAULT_MAX_PAGE_PAISE, DEFAULT_MAX_PAGE_PAISE))
        row_a = c.execute("SELECT value FROM app_settings WHERE key='author_page_rate_paise'").fetchone()
        admin_rate_p = max(0, safe_int(float(row_a["value"]) if row_a else 0, 0))
        cap_p = min(max_p, admin_rate_p) if admin_rate_p > 0 else max_p

        rows = c.execute("SELECT pr.id, pr.seller_id FROM page_reads pr INNER JOIN sm_users u ON pr.seller_id=u.id WHERE pr.settled=0 AND COALESCE(u.is_banned,0)=0").fetchall()
        cnt = len(rows)
        if cnt == 0 or fund_p <= 0:
            return 0, 0, 0
        per_page_p = min(cap_p, fund_p // cnt)
        if per_page_p <= 0:
            return 0, 0, 0

        by_seller = {}
        for r in rows:
            by_seller[int(r["seller_id"])] = by_seller.get(int(r["seller_id"]), 0) + 1
        total_paid = cnt * per_page_p
        for sid, p_cnt in by_seller.items():
            amt_p = p_cnt * per_page_p
            _credit_author_payout_paise(c, sid, amt_p, f"Sub Royalty ({p_cnt}p @ ₹{per_page_p/100:.2f}/p)")
        c.execute("UPDATE page_reads SET settled=1, settled_paise=? WHERE settled=0", (per_page_p,))
        add_app_setting_paise(c, "author_fund_paise", -total_paid)
        log_admin_audit(c, "AUTHOR_FUND_DIST", f"{cnt} pages", f"₹{per_page_p/100:.2f}/page (cap ₹{cap_p/100:.2f}), Total ₹{total_paid/100:.2f}")
    if clear_ui_caches:
        safe_clear_caches()
        invalidate_user_cache()
    return cnt, per_page_p, total_paid