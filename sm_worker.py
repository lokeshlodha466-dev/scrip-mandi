import os, re, threading, time
from datetime import datetime, timedelta
import streamlit as st

from sm_auth import invalidate_user_cache, mask_upi, validate_indian_phone
from sm_config import IST_TZ, MIN_WITHDRAW_AMT, clean_phone, cur_month_str, now_ist, now_str, rget, safe_int, today_iso
from sm_db import UPLOAD_DIR, add_app_setting_paise, db_session, get_all_settings, get_set, log_admin_audit, set_set
from sm_payments import approve_order_db, approve_subscription_order, safe_clear_caches, save_order_proof_row, verify_rzp_payment_server

def safe_run(fn, *args, fallback_msg: str = "⚠️ अस्थायी तकनीकी समस्या आई है, कृपया पुनः प्रयास करें।", **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        st.warning(fallback_msg)
        return None

def get_creator_rank_badge(f: int) -> tuple[str, str, str]:
    f = int(f or 0)
    if f >= 10000:
        return "👑 Crown", "#FEF3C7", "#92400E"
    if f >= 5000:
        return "💎 Diamond", "#E0F2FE", "#0369A1"
    if f >= 1000:
        return "🏆 Platinum", "#EDE9FE", "#6D28D9"
    if f >= 500:
        return "🥇 Gold", "#FEF9C3", "#A16207"
    if f >= 100:
        return "🥈 Silver", "#F1F5F9", "#334155"
    return "🥉 Bronze", "#FFEDD5", "#9A3412"

def is_creator_eligible_for_10pct_perk(creator_id: int) -> bool:
    with db_session() as c:
        if int(c.execute("SELECT COUNT(*) AS cnt FROM follows WHERE creator_id=?", (int(creator_id),)).fetchone()["cnt"]) < 1000:
            return False
        return int(c.execute("SELECT COUNT(DISTINCT f.follower_id) AS cnt FROM follows f INNER JOIN orders o ON f.follower_id=o.buyer_id AND o.payment_status='approved' WHERE f.creator_id=?", (int(creator_id),)).fetchone()["cnt"]) >= 50

def toggle_follow_creator(follower_id: int, creator_id: int) -> tuple[bool, str]:
    if int(follower_id) == int(creator_id):
        return False, "स्वयं को Follow नहीं कर सकते।"
    with db_session() as c:
        ex = c.execute("SELECT id FROM follows WHERE follower_id=? AND creator_id=?", (int(follower_id), int(creator_id))).fetchone()
        if ex:
            c.execute("DELETE FROM follows WHERE id=?", (int(ex["id"]),))
            safe_clear_caches()
            return False, "Unfollowed"
        c.execute("INSERT INTO follows (follower_id,creator_id,created_at) VALUES (?,?,?)", (int(follower_id), int(creator_id), now_str()))
    safe_clear_caches()
    return True, "✅ Following ✓"

@st.cache_data(ttl=45, show_spinner=False)
def get_active_global_alert():
    with db_session() as c:
        r = c.execute("SELECT * FROM global_alerts WHERE expires_at_ts > ? ORDER BY id DESC LIMIT 1", (int(time.time()),)).fetchone()
        return dict(r) if r else None

@st.cache_data(ttl=60, show_spinner=False)
def get_user_notifications_cached(uid: int) -> tuple[list[dict], int]:
    alerts, now_ts = [], int(time.time())
    with db_session() as c:
        for b in c.execute("SELECT id,target_user_id,title,message,created_at FROM broadcast_notifications WHERE (target_user_id=0 OR target_user_id=?) AND (expires_at_ts=0 OR expires_at_ts>?) ORDER BY id DESC LIMIT 10", (int(uid), now_ts)).fetchall():
            alerts.append({"id": b["id"], "is_bcast": True, "icon": "📣", "title": b["title"], "msg": b["message"], "time": b["created_at"]})
        for o in c.execute("SELECT id,script_title,amount,payment_status,invoice_no,created_at,approved_at FROM orders WHERE buyer_id=? ORDER BY id DESC LIMIT 5", (int(uid),)).fetchall():
            if o["payment_status"] == "approved":
                alerts.append({"is_bcast": False, "icon": "✅", "title": f"ऑर्डर #{o['id']} अप्रूव्ड: {o['script_title'][:26]}", "msg": f"Invoice: {o['invoice_no']} (₹{o['amount']})", "time": o["approved_at"] or o["created_at"]})
            elif o["payment_status"] == "rejected":
                alerts.append({"is_bcast": False, "icon": "🔄", "title": f"ऑर्डर #{o['id']} रिजेक्ट", "msg": f"₹{o['amount']} रिफंड अपडेट", "time": o["created_at"]})
        for w in c.execute("SELECT id,amount,upi_id,status,created_at,processed_at FROM sm_withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 3", (int(uid),)).fetchall():
            alerts.append({"is_bcast": False, "icon": "💸", "title": f"पेआउट ₹{w['amount']} ({w['status']})", "msg": f"UPI: {mask_upi(w['upi_id'])}", "time": w["processed_at"] or w["created_at"]})
    return alerts[:15], len(alerts)

get_user_notifications = lambda user: get_user_notifications_cached(int(user["id"])) if user else ([], 0)

def is_profile_complete_for_payout(u) -> tuple[bool, list[str]]:
    if not u:
        return False, ["लॉगिन आवश्यक"]
    missing = []
    if not str(rget(u, "full_name", "")).strip():
        missing.append("असली पूरा नाम")
    if not validate_indian_phone(rget(u, "whatsapp", ""))[0]:
        missing.append("असली +91 मोबाइल")
    for fld, lbl in (("address_village", "गाँव/मोहल्ला"), ("address_city", "शहर/तहसील"), ("address_district", "ज़िला"), ("address_state", "राज्य")):
        if not str(rget(u, fld, "")).strip():
            missing.append(lbl)
    pin = str(rget(u, "pincode", "")).strip()
    if not re.match(r"^\d{6}$", pin) or len(set(pin)) == 1 or pin in ("123456", "654321"):
        missing.append("सही 6-अंकों का पिन कोड")
    if "@" not in str(rget(u, "upi_id", "")).strip():
        missing.append("सही UPI ID")
    return (len(missing) == 0), missing

def mark_user_payout_hold(uid: int, reason: str = "गलत मोबाइल नंबर या UPI ID"):
    pm = cur_month_str()
    with db_session() as c:
        u = c.execute("SELECT pending_payout_paise FROM sm_users WHERE id=?", (int(uid),)).fetchone()
        if not u:
            return
        tot_p = safe_int(u["pending_payout_paise"], 0)
        c.execute("UPDATE sm_users SET pending_payout_paise=0, hold_balance=COALESCE(hold_balance,0)+?, payout_hold_month=?, hold_reason=? WHERE id=?", (tot_p // 100, pm, reason[:150], int(uid)))
        if tot_p > 0:
            add_app_setting_paise(c, "forfeited_paise", tot_p)
            c.execute("INSERT INTO payout_ledger (user_id,tx_type,amount,amount_paise,note,created_at) VALUES (?,'debit',?,?,?,?)", (int(uid), -(tot_p // 100), -tot_p, f"Forfeited Hold ({pm})", now_str()))
        c.execute("INSERT INTO broadcast_notifications (target_user_id,title,message,created_at) VALUES (?,?,?,?)", (int(uid), "⚠️ पेआउट खाता 1 महीने के लिए Hold", f"कारण: {reason}।", now_str()))
        log_admin_audit(c, "PAYOUT_HOLD_FORFEIT", f"User #{uid}", f"₹{tot_p/100:.2f}")
    get_all_settings.clear()
    invalidate_user_cache()

def generate_monthly_payouts(force_run: bool = False, clear_ui: bool = True) -> tuple[int, int]:
    if not force_run and now_ist().day != 1:
        return 0, 0
    pm, cnt, tot = cur_month_str(), 0, 0
    if not force_run:
        with db_session() as c:
            r = c.execute("SELECT value FROM app_settings WHERE key='last_auto_payout_month'").fetchone()
            if r and r["value"] == pm:
                return 0, 0
    with db_session() as c:
        for u in c.execute("SELECT * FROM sm_users WHERE COALESCE(pending_payout_paise,0) >= ? AND COALESCE(is_banned,0)=0", (MIN_WITHDRAW_AMT * 100,)).fetchall():
            if rget(u, "payout_hold_month", "") == pm:
                continue
            if get_set("wa_verify_enabled", "1") == "1" and safe_int(rget(u, "wa_verified", 0), 0) != 1:
                continue
            if not is_profile_complete_for_payout(u)[0]:
                continue
            uid = int(u["id"])
            if c.execute("SELECT id FROM sm_withdrawals WHERE user_id=? AND payout_month=?", (uid, pm)).fetchone():
                continue
            amt_rs = safe_int(u["pending_payout_paise"], 0) // 100
            if amt_rs >= MIN_WITHDRAW_AMT and c.execute("UPDATE sm_users SET pending_payout_paise=pending_payout_paise-? WHERE id=? AND pending_payout_paise>=?", (amt_rs * 100, uid, amt_rs * 100)).rowcount == 1:
                c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,payout_month,created_at) VALUES (?,?,?,?,?,?,'Pending (1st Monthly Auto-Payout)',?,?,?)", (uid, rget(u, "full_name", "") or u["name"], u["email"], u["whatsapp"], u["upi_id"], amt_rs, today_iso(), pm, now_str()))
                c.execute("INSERT INTO payout_ledger (user_id,tx_type,amount,amount_paise,note,created_at) VALUES (?,'debit',?,?,?,?)", (uid, -amt_rs, -(amt_rs * 100), f"Monthly Auto-Payout ({pm})", now_str()))
                cnt += 1
                tot += amt_rs
        if not force_run:
            c.execute("INSERT INTO app_settings (key,value) VALUES ('last_auto_payout_month',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (pm,))
    if clear_ui and cnt > 0:
        invalidate_user_cache()
    return cnt, tot

def request_on_demand_withdrawal(user, req_amt_rs: int) -> tuple[bool, str]:
    if not user:
        return False, "लॉगिन आवश्यक है।"
    uid = int(user["id"])
    ok_p, miss = is_profile_complete_for_payout(user)
    if not ok_p:
        return False, f"⚠️ पहले KYC पूरा करें: {', '.join(miss)}"
    if get_set("wa_verify_enabled", "1") == "1" and safe_int(rget(user, "wa_verified", 0), 0) != 1:
        return False, "⚠️ पहले WhatsApp नंबर वेरिफाई करें।"
    if rget(user, "payout_hold_month", "") == cur_month_str():
        return False, "⛔ आपका खाता इस माह Hold पर है।"
    amt_rs = int(req_amt_rs)
    if amt_rs < MIN_WITHDRAW_AMT:
        return False, f"⚠️ न्यूनतम निकासी ₹{MIN_WITHDRAW_AMT} है।"
    with db_session() as c:
        if c.execute("UPDATE sm_users SET pending_payout_paise=pending_payout_paise-? WHERE id=? AND pending_payout_paise>=?", (amt_rs * 100, uid, amt_rs * 100)).rowcount != 1:
            return False, "❌ उपलब्ध बैलेंस कम है।"
        c.execute("INSERT INTO sm_withdrawals (user_id,user_name,user_email,user_whatsapp,upi_id,amount,status,req_date,payout_month,created_at) VALUES (?,?,?,?,?,?,'Pending (On-Demand Request)',?,?,?)", (uid, rget(user, "full_name", "") or user["name"], user["email"], user["whatsapp"], user["upi_id"], amt_rs, today_iso(), cur_month_str(), now_str()))
        c.execute("INSERT INTO payout_ledger (user_id,tx_type,amount,amount_paise,note,created_at) VALUES (?,'debit',?,?,?,?)", (uid, -amt_rs, -(amt_rs * 100), "On-Demand Withdrawal Request", now_str()))
    invalidate_user_cache()
    return True, f"✅ ₹{amt_rs} की Withdrawal रिक्वेस्ट दर्ज हो गई!"

def get_monthly_payout_preview() -> tuple[list[dict], list[dict]]:
    ready, incomplete, pm = [], [], cur_month_str()
    with db_session() as c:
        for r in c.execute("SELECT * FROM sm_users WHERE COALESCE(pending_payout_paise,0) >= ? AND COALESCE(is_banned,0)=0 ORDER BY pending_payout_paise DESC", (MIN_WITHDRAW_AMT * 100,)).fetchall():
            d = dict(r)
            ok_p, miss = is_profile_complete_for_payout(d)
            if d.get("payout_hold_month") == pm:
                miss.append("Hold पर")
            if get_set("wa_verify_enabled", "1") == "1" and safe_int(d.get("wa_verified"), 0) != 1:
                miss.append("WhatsApp कोड")
            if ok_p and not miss:
                ready.append(d)
            else:
                d["_missing"] = miss
                incomplete.append(d)
    return ready, incomplete

def get_guest_orders_by_phone(phone: str, code: str = "") -> list[dict]:
    cp = clean_phone(phone)
    if len(cp) != 10:
        return []
    with db_session() as c:
        rows = [dict(r) for r in c.execute("SELECT o.*, s.full_content FROM orders o LEFT JOIN scripts s ON o.script_id=s.id WHERE o.buyer_whatsapp=? AND o.payment_status='approved' ORDER BY o.id DESC", (cp,)).fetchall()]
    if code.strip():
        return [r for r in rows if str(r.get("unlock_code") or "").strip().upper() == code.strip().upper()]
    return rows

def sync_orders_to_proof_archive():
    try:
        with db_session() as c:
            for o in c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 150").fetchall():
                save_order_proof_row(c, o)
    except Exception:
        pass

def delete_user_script(sid: int, uid: int, u_wh: str, cov_path: str = "", is_admin_override: bool = False) -> tuple[bool, str]:
    with db_session() as c:
        row = c.execute("SELECT unlocks_count, sub_page_reads, is_sold_out FROM scripts WHERE id=?", (int(sid),)).fetchone()
        if not row:
            return False, "किताब नहीं मिली।"
        if not is_admin_override:
            if safe_int(row["is_sold_out"], 0) == 1:
                return False, "🔒 Exclusive में बिकी हुई किताब डिलीट नहीं हो सकती।"
            if safe_int(row["unlocks_count"], 0) > 0 or safe_int(row["sub_page_reads"], 0) > 0:
                c.execute("UPDATE scripts SET status='hidden' WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(sid), int(uid), str(u_wh)))
                safe_clear_caches()
                return True, "👁️ इस किताब को पाठक खरीद/पढ़ चुके हैं—इसलिए इसे डिलीट के बजाय 'Hidden' किया गया है ताकि खरीदार की लाइब्रेरी सुरक्षित रहे।"
            c.execute("DELETE FROM scripts WHERE id=? AND (seller_id=? OR seller_whatsapp=?)", (int(sid), int(uid), str(u_wh)))
        else:
            c.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
    if cov_path and not str(cov_path).startswith(("data:image/", "http://", "https://")):
        p = os.path.join(UPLOAD_DIR, str(cov_path))
        if os.path.isfile(p):
            try:
                os.remove(p)
            except Exception:
                pass
    safe_clear_caches()
    return True, "🗑️ किताब डिलीट हो गई।"

def _run_background_maintenance():
    """Pure DB maintenance cycle — no Streamlit session/cache calls."""
    now_ts = int(time.time())
    now_dt = now_ist()
    with db_session() as c:
        # 1. Auto-expire subscriptions
        for u in c.execute("SELECT id, plan_tier, sub_expires_at FROM sm_users WHERE COALESCE(plan_tier,0) > 0 AND COALESCE(sub_expires_at,'') != ''").fetchall():
            try:
                exp_dt = IST_TZ.localize(datetime.strptime(str(u["sub_expires_at"]).strip(), "%Y-%m-%d %H:%M:%S"))
                if exp_dt <= now_dt:
                    c.execute("UPDATE sm_users SET plan_tier=0, sub_expires_at='' WHERE id=?", (int(u["id"]),))
            except Exception:
                pass

        # 2. Release expired 10-min Exclusive reservations
        c.execute("UPDATE scripts SET exclusive_reserve_until=0, exclusive_reserve_by=NULL WHERE exclusive_reserve_until > 0 AND exclusive_reserve_until <= ?", (now_ts,))

        # 3. Clean expired 24h banners & expired broadcasts
        c.execute("DELETE FROM global_alerts WHERE expires_at_ts <= ?", (now_ts,))
        c.execute("DELETE FROM broadcast_notifications WHERE expires_at_ts > 0 AND expires_at_ts <= ?", (now_ts,))

        # 4. Archive 24h+ refunded orders & strip heavy screenshots (>7d) to protect 1 GB DB
        cutoff_24h = now_dt - timedelta(hours=24)
        for r in c.execute("SELECT * FROM orders WHERE payment_status='rejected' AND refund_status='refunded'").fetchall():
            ts_str = str(rget(r, "refunded_at", "") or "").strip()
            try:
                if ts_str and IST_TZ.localize(datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")) <= cutoff_24h:
                    save_order_proof_row(c, r, note="Auto-archived 24h")
                    c.execute("DELETE FROM orders WHERE id=?", (int(r["id"]),))
            except Exception:
                pass
        c.execute("UPDATE orders SET screenshot_b64='' WHERE payment_status='approved' AND COALESCE(screenshot_b64,'') != '' AND id NOT IN (SELECT id FROM orders WHERE payment_status='approved' ORDER BY id DESC LIMIT 40)")
        c.execute("UPDATE subscription_orders SET screenshot_b64='' WHERE status IN ('approved','rejected') AND COALESCE(screenshot_b64,'') != '' AND id NOT IN (SELECT id FROM subscription_orders ORDER BY id DESC LIMIT 30)")

        # 5. Poll pending Razorpay payment links if keys exist
        s_map = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM app_settings WHERE key IN ('razorpay_key_id','razorpay_key_secret')").fetchall()}
        kid = os.getenv("RAZORPAY_KEY_ID") or s_map.get("razorpay_key_id", "")
        ksec = os.getenv("RAZORPAY_KEY_SECRET") or s_map.get("razorpay_key_secret", "")
    if kid and ksec:
        with db_session() as c:
            pend_o = [dict(x) for x in c.execute("SELECT id, amount, gateway_order_id FROM orders WHERE payment_status='pending' AND payment_method='razorpay' AND COALESCE(gateway_order_id,'') != '' ORDER BY id DESC LIMIT 12").fetchall()]
            pend_s = [dict(x) for x in c.execute("SELECT id, amount, gateway_order_id FROM subscription_orders WHERE status='pending' AND payment_method='razorpay' AND COALESCE(gateway_order_id,'') != '' ORDER BY id DESC LIMIT 12").fetchall()]
        for po in pend_o:
            ok, pid, _ = verify_rzp_payment_server(po["gateway_order_id"], safe_int(po["amount"], 0), "", kid, ksec)
            if ok:
                approve_order_db(int(po["id"]), pid, clear_ui_caches=False)
        for ps in pend_s:
            ok, pid, _ = verify_rzp_payment_server(ps["gateway_order_id"], safe_int(ps["amount"], 0), "", kid, ksec)
            if ok:
                approve_subscription_order(int(ps["id"]), pid, clear_ui_caches=False)

    # 6. Monthly 1st auto-payout check
    generate_monthly_payouts(force_run=False, clear_ui=False)

@st.cache_resource(show_spinner=False)
def start_background_worker() -> bool:
    def _loop():
        time.sleep(8)
        while True:
            try:
                _run_background_maintenance()
            except Exception:
                pass
            time.sleep(300)  # Runs every 5 minutes in background

    t = threading.Thread(target=_loop, name="sm_bg_worker", daemon=True)
    t.start()
    return True