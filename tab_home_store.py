import html, urllib.parse
import streamlit as st
from db_backend import (
    AI_DISCLOSURES, CATEGORIES, MOOD_TAGS, accept_demand_with_escrow, clean_phone,
    credit_wallet, db_session, generate_tts_audio, get_set, is_verified_buyer,
    load_media_file, now_str, push_notif, refund_demand_escrow, release_demand_escrow,
    sanitize_and_validate_text, wa_link, watermark_text,
)
from ui_theme import render_danmu_bar, render_live_tracker


def _is_truthy(val) -> bool:
    return str(val if val is not None else "0").strip().lower() in ("1", "true", "t", "yes")


def _user_ctx():
    if st.session_state.get("buyer_id"):
        with db_session() as c:
            b = c.execute("SELECT * FROM buyers WHERE id=?", (int(st.session_state.buyer_id),)).fetchone()
        if b:
            return "buyer", b
    if st.session_state.get("seller_id"):
        with db_session() as c:
            s = c.execute("SELECT * FROM sellers WHERE id=?", (int(st.session_state.seller_id),)).fetchone()
        if s:
            return "seller", s
    return None, None


def render_home_and_market(stretch_kw: dict):
    urole, urow = _user_ctx()
    ukey = f"{urole}:{urow['id']}" if urow else f"guest:{st.session_state.get('client_fp', 'local')}"
    data_saver = st.session_state.get("data_saver", False)
    adm_wa = get_set("admin_whatsapp", "9876543210")

    st.markdown("<div class='sm-grid-note'>⚡ <b>Script Mandi (स्क्रिप्ट मंडी) — All Services</b></div>", unsafe_allow_html=True)
    g_cols = st.columns(4)
    for i, (lbl, tgt) in enumerate([("🛒Store", "store"), ("🔨Bid", "bid"), ("📋Demand", "demand"), ("❤️Wishlist", "wish")]):
        if g_cols[i].button(lbl, key=f"srv_{tgt}", type=("primary" if st.session_state.get("home_sub", "store") == tgt else "secondary"), **stretch_kw):
            st.session_state.home_sub = tgt
            st.rerun()

    g2 = st.columns(4)
    if g2[0].button("🎬Studio", key="srv_kdp", **stretch_kw):
        st.session_state.nav_page = "Studio"
        st.rerun()
    if g2[1].button("🤖AI Tools", key="srv_ai", **stretch_kw):
        st.session_state.nav_page = "AI"
        st.rerun()
    if g2[2].button("🎮Games", key="srv_gm", **stretch_kw):
        st.session_state.nav_page = "Orders"
        st.rerun()
    if g2[3].button("💬Account", key="srv_ch", **stretch_kw):
        st.session_state.nav_page = "Menu"
        st.rerun()

    with db_session() as c:
        stories = c.execute("SELECT * FROM stories_24h ORDER BY id DESC LIMIT 8").fetchall()
    if stories:
        st.markdown(
            "".join([
                "<div class='sm-scroll-row'>",
                *[f"<div class='sm-story'>🔥 <b>{html.escape(str(s['author_name'])[:10])}</b><br>{html.escape(str(s['caption'])[:22])}</div>" for s in stories],
                "</div>",
            ]),
            unsafe_allow_html=True,
        )

    sub = st.session_state.get("home_sub", "store")

    if sub == "store":
        with db_session() as c:
            all_titles = [
                r["title"]
                for r in c.execute(
                    "SELECT title FROM scripts "
                    "WHERE LOWER(COALESCE(CAST(status AS TEXT), ''))='approved' "
                    "AND LOWER(COALESCE(CAST(is_draft AS TEXT), '0')) IN ('0', 'false', 'f', '') "
                    "ORDER BY id DESC LIMIT 30"
                ).fetchall()
            ]
        sq = st.text_input("🔍 Search Omnibox (नाम, ISBN या कीवर्ड)", placeholder="खोजें...")
        if all_titles and not sq:
            pa = st.selectbox("⚡ त्वरित सुझाव:", [""] + all_titles, format_func=lambda x: "सुझाव चुनें..." if not x else x)
            if pa:
                sq = pa

        c1, c2 = st.columns(2)
        cat_f, ai_f = c1.selectbox("📂 कैटेगरी", ["सभी"] + CATEGORIES), c2.selectbox("🤖 AI / Human", ["सभी"] + AI_DISCLOSURES)
        c3, c4 = st.columns(2)
        mood_f, allow_18 = c3.selectbox("🎭 मूड", ["सभी"] + MOOD_TAGS), c4.checkbox("🔞 18+ Mature दिखाएं", value=False)

        with db_session() as c:
            sql = (
                "SELECT s.*, sel.is_verified_writer "
                "FROM scripts s "
                "LEFT JOIN sellers sel ON CAST(s.seller_id AS TEXT)=CAST(sel.id AS TEXT) "
                "WHERE LOWER(COALESCE(CAST(s.status AS TEXT), ''))='approved' "
                "AND LOWER(COALESCE(CAST(s.is_draft AS TEXT), '0')) IN ('0', 'false', 'f', '')"
            )
            pr = []
            if cat_f != "सभी":
                sql += " AND CAST(s.category AS TEXT)=?"
                pr.append(str(cat_f))
            if ai_f != "सभी":
                sql += " AND CAST(s.ai_disclosure AS TEXT)=?"
                pr.append(str(ai_f))
            if mood_f != "सभी":
                sql += " AND CAST(s.mood_tag AS TEXT)=?"
                pr.append(str(mood_f))
            if not allow_18:
                sql += " AND LOWER(COALESCE(CAST(s.is_adult_18 AS TEXT), '0')) IN ('0', 'false', 'f', '')"
            if sq.strip():
                lk = f"%{sq.strip().lower()}%"
                sql += (
                    " AND (LOWER(CAST(COALESCE(s.title, '') AS TEXT)) LIKE ? "
                    "OR LOWER(CAST(COALESCE(s.preview, '') AS TEXT)) LIKE ? "
                    "OR LOWER(CAST(COALESCE(s.author, '') AS TEXT)) LIKE ? "
                    "OR LOWER(CAST(COALESCE(s.isbn_code, '') AS TEXT)) LIKE ?)"
                )
                pr.extend([lk, lk, lk, lk])
            items = c.execute(sql + " ORDER BY s.is_featured DESC, s.unlocks_count DESC, s.id DESC", pr).fetchall()

        per_pg = 6
        tot_pg = max(1, (len(items) + per_pg - 1) // per_pg)
        pg_num = st.number_input("📄 पेज", 1, tot_pg, 1, 1)
        page_items = items[(pg_num - 1) * per_pg: pg_num * per_pg]
        if not page_items:
            st.info("कोई स्क्रिप्ट/बुक नहीं मिली। Orders & Games -> Admin से Sample Data लोड करें!")
            return

        r_ctx = st.session_state.get("resell_ctx") or {}
        addons = st.session_state.setdefault("cart_addons", set())

        for r in page_items:
            sid = int(r["id"])
            auc_blocked = _is_truthy(r["is_exclusive_sold"]) or str(r["auction_status"] or "").lower() in ("awaiting_payment", "sold")
            rm_val = int(r_ctx["margin"]) if (r_ctx.get("script_id") == sid and r_ctx.get("resell_id")) else 0
            eff_price = int(r["price"]) + rm_val
            is_un = (sid in st.session_state.unlocked) or bool(urole == "buyer" and urow and is_verified_buyer(sid, urow["id"], urow["whatsapp"]))

            with st.container(border=True):
                if not data_saver:
                    th = load_media_file(r["thumbnail_path"], r["thumbnail_bytes"])
                    if th:
                        st.image(th, **stretch_kw)
                ai_badge = "✍️ Human" if r["ai_disclosure"] == "100% Human Written" else f"🤖 {r['ai_disclosure']}"
                st.markdown(
                    f"<span class='sm-pill'>⚡ 10-Sec Delivery</span><span class='sm-pill sm-pill-neon'>{ai_badge}</span><span class='sm-pill sm-pill-cyan'>₹{eff_price}</span>",
                    unsafe_allow_html=True,
                )
                st.markdown(f"#### {r['title']} {'🔒LOCKED/SOLD' if auc_blocked else ''}")
                st.caption(f"✍️ {r['author']} {'☑️' if _is_truthy(r['is_verified_writer']) else ''} | 👍 {r['likes_count']} | 🔓 {r['unlocks_count']}")

                with db_session() as c:
                    danmus = [d["message"] for d in c.execute("SELECT message FROM danmu_comments WHERE script_id=? ORDER BY id DESC LIMIT 6", (sid,)).fetchall()]
                render_danmu_bar(danmus)
                st.markdown(f"<div class='sm-safe-reader sm-reader-night'>{html.escape(r['free_episodes_content'] or r['preview'])}</div>", unsafe_allow_html=True)

                b1, b2, b3, b4 = st.columns(4)
                if b1.button("🔥Triple", key=f"trp_{sid}", help="Like + 2 Coins + Wishlist", **stretch_kw):
                    added_trp = False
                    with db_session() as c:
                        if not c.execute("SELECT id FROM triple_supports WHERE user_key=? AND script_id=?", (str(ukey), sid)).fetchone():
                            c.execute("INSERT INTO triple_supports (user_key,script_id,created_at) VALUES (?,?,?)", (str(ukey), sid, now_str()))
                            c.execute("UPDATE scripts SET likes_count=likes_count+1 WHERE id=?", (sid,))
                            c.execute(
                                "INSERT OR IGNORE INTO wishlists (user_key,user_role,user_id,script_id,saved_price,created_at) VALUES (?,?,?,?,?,?)",
                                (str(ukey), urole or "guest", int(urow["id"]) if urow else None, sid, int(eff_price), now_str()),
                            )
                            added_trp = True
                    if added_trp:
                        credit_wallet("seller", int(r["seller_id"]), coins=2, desc=f"Triple Support #{sid}")
                        st.toast("🔥 Triple Support भेजा गया!")
                        st.rerun()
                    else:
                        st.toast("ℹ️ आप पहले ही Triple Support दे चुके हैं।")

                if b2.button("🛒+Cart", key=f"crt_{sid}", disabled=auc_blocked, **stretch_kw):
                    if sid not in st.session_state.cart:
                        st.session_state.cart.append(sid)
                    st.toast("🛒 Cart में जोड़ा गया!")
                    st.rerun()

                if b3.button("🎧TTS", key=f"tts_{sid}", **stretch_kw):
                    aud = load_media_file(r["audio_path"]) or generate_tts_audio(r["preview"], "hi")
                    if aud:
                        st.audio(aud, format="audio/mp3")
                    else:
                        st.caption("TTS उपलब्ध नहीं।")

                if b4.button("🔓खोलें", key=f"op_{sid}", type="primary", **stretch_kw):
                    st.session_state["active_script_id"] = sid

                with st.expander("📖 पूरी डिटेल्स, Danmu, Add-On व WhatsApp ऑर्डर", expanded=(st.session_state.get("active_script_id") == sid)):
                    if is_un:
                        bnm = urow["name"] if urow else st.session_state.unlocked.get(sid, "Buyer")
                        bph = urow["whatsapp"] if urow else st.session_state.get("v_phone", "")
                        wmt = watermark_text(r["full_content"], r["title"], r["author"], bnm, bph, f"S{sid}")
                        st.markdown(f"<div class='sm-safe-reader sm-reader-night'>{html.escape(wmt)}</div>", unsafe_allow_html=True)
                        st.download_button("⬇️ डाउनलोड (.txt)", wmt, f"ScriptMandi_{sid}.txt", key=f"hdl_{sid}")
                        render_live_tracker(2)
                    elif auc_blocked:
                        st.error("🔒 यह एक्सक्लूसिव नीलामी स्क्रिप्ट लॉक/सोल्ड है।")
                    else:
                        c_add, c_go = st.columns(2)
                        if c_add.button("➕ ₹49 Viral Hook Add-on", key=f"ado_{sid}", **stretch_kw):
                            if sid not in st.session_state.cart:
                                st.session_state.cart.append(sid)
                            addons.add(sid)
                            st.session_state.nav_page = "Wallet"
                            st.rerun()
                        if c_go.button("💳 Checkout पर जाएं", key=f"chk_{sid}", type="primary", **stretch_kw):
                            if sid not in st.session_state.cart:
                                st.session_state.cart.append(sid)
                            st.session_state.nav_page = "Wallet"
                            st.rerun()

                        if urole == "buyer" and urow:
                            mg = st.number_input("Meesho Resell मार्जिन ₹:", 10, 500, 30, 10, key=f"rmg_{sid}")
                            base_u = get_set("app_base_url", "https://scriptmandi.in").strip() or "https://scriptmandi.in"
                            rlink = f"{base_u}?script={sid}&resell={urow['id']}&margin={int(mg)}"
                            title_str = r["title"]
                            share_txt = f"{title_str} ₹{eff_price + int(mg)}: {rlink}"
                            st.link_button("📲 WhatsApp Share & Earn", f"https://wa.me/?text={urllib.parse.quote(share_txt)}")

                        wa_ord = wa_link(adm_wa, f"नमस्ते! मुझे Script Mandi (स्क्रिप्ट मंडी) से '{r['title']}' (#{sid}, ₹{eff_price}) ऑर्डर करनी है।")
                        if wa_ord:
                            st.link_button("🟢 1-Click WhatsApp Catalogue Order", wa_ord)

                    with st.form(f"dnm_{sid}", clear_on_submit=True):
                        d_txt = st.text_input("💬 लाइव Danmu कमेंट लिखें:")
                        if st.form_submit_button("भेजें") and d_txt.strip():
                            ok, warn, clean_d = sanitize_and_validate_text(d_txt, "कमेंट")
                            if not ok:
                                st.error(warn)
                            else:
                                with db_session() as c:
                                    c.execute(
                                        "INSERT INTO danmu_comments (script_id,user_name,message,created_at) VALUES (?,?,?,?)",
                                        (sid, urow["name"] if urow else "Guest", clean_d, now_str()),
                                    )
                                st.rerun()

    elif sub == "bid":
        st.markdown("### 🔨 Live Copyright Bidding")
        with db_session() as c:
            aucs = c.execute(
                "SELECT * FROM scripts "
                "WHERE LOWER(COALESCE(CAST(is_auction AS TEXT), '0')) IN ('1', 'true', 't') "
                "AND LOWER(COALESCE(CAST(status AS TEXT), ''))='approved' "
                "ORDER BY id DESC"
            ).fetchall()
        if not aucs:
            st.info("कोई सक्रिय नीलामी नहीं है।")
        for a in aucs:
            aid = int(a["id"])
            with db_session() as c:
                top = c.execute("SELECT * FROM live_bids WHERE script_id=? ORDER BY bid_amount DESC LIMIT 1", (aid,)).fetchone()
            high = int(top["bid_amount"]) if top else int(a["auction_min_bid"] or a["price"])
            with st.container(border=True):
                st.markdown(f"**#{aid} {a['title']}** | `{str(a['auction_status']).upper()}` | बोली: **₹{high}**")
                if _is_truthy(a["is_exclusive_sold"]):
                    st.error("🔒 SOLD (Exclusive Rights Transferred)")
                elif str(a["auction_status"] or "").lower() == "awaiting_payment":
                    if urow and str(a["auction_winner_id"]) == str(urow["id"]) and urole == "buyer":
                        st.success("🏆 आप विजेता हैं! भुगतान करके स्क्रिप्ट लॉक करें:")
                        if st.button(f"💳 ₹{high} भुगतान करें (Auction Win)", key=f"winp_{aid}", type="primary"):
                            if aid not in st.session_state.cart:
                                st.session_state.cart.append(aid)
                            st.session_state.nav_page = "Wallet"
                            st.rerun()
                    else:
                        st.warning("⏳ विजेता का पेमेंट प्रतीक्षा में है।")
                elif urow:
                    is_own = (urole == "seller" and str(urow["id"]) == str(a["seller_id"])) or (clean_phone(urow["whatsapp"]) == clean_phone(a["seller_whatsapp"]))
                    if is_own:
                        st.caption("ℹ️ सेलर अपनी ही स्क्रिप्ट पर बोली नहीं लगा सकता।")
                    else:
                        with st.form(f"bf_{aid}"):
                            nb = st.number_input("आपकी बोली ₹", high + 50, 500000, high + 100, 50)
                            if st.form_submit_button("🔨 बोली लगाएं", type="primary"):
                                with db_session() as c:
                                    c.execute(
                                        "INSERT INTO live_bids (script_id,bidder_role,bidder_id,bidder_name,bidder_phone,bid_amount,created_at) VALUES (?,?,?,?,?,?,?)",
                                        (aid, urole, int(urow["id"]), urow["name"], urow["whatsapp"], int(nb), now_str()),
                                    )
                                st.rerun()
                    if st.session_state.get("is_admin") or (urole == "seller" and str(urow["id"]) == str(a["seller_id"])):
                        if top and st.button("🏁 नीलामी बंद करें व विजेता लॉक करें", key=f"cl_{aid}"):
                            with db_session() as c:
                                c.execute(
                                    "UPDATE scripts SET auction_status='awaiting_payment',price=?,auction_winner_id=? WHERE id=?",
                                    (high, int(top["bidder_id"]), aid),
                                )
                            push_notif(top["bidder_role"], int(top["bidder_id"]), "🏆 आप नीलामी जीत गए!", f"स्क्रिप्ट #{aid} ₹{high} में आपकी हुई — Wallet से पेमेंट करें।")
                            st.rerun()

    elif sub == "demand":
        st.markdown("### 📋 Custom Demand Board (Escrow Protected)")
        with st.expander("➕ नई कस्टम स्क्रिप्ट डिमांड पोस्ट करें"):
            with st.form("dm_new", clear_on_submit=True):
                dt, db, dc, dr = st.text_input("शीर्षक*"), st.number_input("बजट ₹*", 100, 100000, 500, 50), st.selectbox("कैटेगरी", CATEGORIES), st.text_area("ज़रूरत*")
                if st.form_submit_button("📢 पोस्ट करें", type="primary"):
                    ok1, w1, ct = sanitize_and_validate_text(dt, "शीर्षक")
                    ok2, w2, cr = sanitize_and_validate_text(dr, "विवरण")
                    if not ok1 or not ok2:
                        st.error(w1 or w2)
                    elif ct and cr:
                        with db_session() as c:
                            c.execute(
                                "INSERT INTO demand_posts (requester_role,requester_id,requester_name,requester_contact,category,budget,title,requirements,status,created_at) VALUES (?,?,?,?,?,?,?,?,'open',?)",
                                (urole or "buyer", int(urow["id"]) if urow else None, urow["name"] if urow else "Producer", urow["whatsapp"] if urow else "verified", dc, int(db), ct, cr, now_str()),
                            )
                        st.rerun()
        with db_session() as c:
            posts = c.execute("SELECT * FROM demand_posts ORDER BY id DESC LIMIT 15").fetchall()
        for p in posts:
            pid = int(p["id"])
            with st.container(border=True):
                st.markdown(f"**#{pid} {p['title']}** | ₹{p['budget']} | `{str(p['status']).upper()}` | Escrow: `{p['escrow_status']}`")
                st.write(p["requirements"])
                with db_session() as c:
                    props = c.execute("SELECT * FROM demand_proposals WHERE demand_id=? ORDER BY id DESC", (pid,)).fetchall()
                for pr in props:
                    pr_id = int(pr["id"])
                    pc1, pc2 = st.columns([3, 1.3])
                    pc1.info(f"✍️ {pr['seller_name']} (₹{pr['proposed_price']}): {pr['pitch']}")
                    if str(p["status"]).lower() == "open" and urole == "buyer" and urow and str(p["requester_id"]) == str(urow["id"]):
                        if pc2.button("🔒 Escrow Hold", key=f"eh_{pr_id}", type="primary"):
                            ok, msg = accept_demand_with_escrow(pid, pr_id, int(urow["id"]))
                            st.success(msg) if ok else st.error(msg)
                            if ok:
                                st.rerun()
                if str(p["status"]).lower() == "in_progress" and urole == "buyer" and urow and str(p["requester_id"]) == str(urow["id"]):
                    ec1, ec2 = st.columns(2)
                    if ec1.button("✅ डिलीवरी मिली (Release)", key=f"er_{pid}", type="primary"):
                        ok, msg = release_demand_escrow(pid)
                        st.success(msg) if ok else st.error(msg)
                        if ok:
                            st.rerun()
                    if ec2.button("❌ रद्द व Escrow Refund", key=f"erf_{pid}"):
                        ok, msg = refund_demand_escrow(pid)
                        st.success(msg) if ok else st.error(msg)
                        if ok:
                            st.rerun()
                if urole == "seller" and urow and str(p["status"]).lower() == "open":
                    with st.form(f"prp_{pid}"):
                        pp, pt = st.number_input("शुल्क ₹", 50, 100000, int(p["budget"]), 50), st.text_input("प्रपोजल पिच*")
                        if st.form_submit_button("📩 भेजें"):
                            ok, w, cp = sanitize_and_validate_text(pt, "प्रपोजल")
                            if not ok:
                                st.error(w)
                            elif cp:
                                with db_session() as c:
                                    c.execute(
                                        "INSERT INTO demand_proposals (demand_id,seller_id,seller_name,proposed_price,pitch,status,created_at) VALUES (?,?,?,?,?,'pending',?)",
                                        (pid, int(urow["id"]), urow["name"], int(pp), cp, now_str()),
                                    )
                                st.rerun()

    else:
        st.markdown("### ❤️ मेरी Wishlist (Price-Drop Alerts सक्रिय)")
        with db_session() as c:
            ws = c.execute(
                "SELECT w.*,s.title,s.price,s.author FROM wishlists w "
                "JOIN scripts s ON CAST(w.script_id AS TEXT)=CAST(s.id AS TEXT) "
                "WHERE w.user_key=? ORDER BY w.id DESC",
                (str(ukey),),
            ).fetchall()
        if not ws:
            st.info("किसी स्क्रिप्ट पर 🔥Triple दबाने पर वह Wishlist में जुड़ जाती है।")
        for w in ws:
            diff = int(w["saved_price"]) - int(w["price"])
            p_lbl = f"₹{w['price']}"
            badge = f"🔥 ₹{diff} सस्ता हुआ!" if diff > 0 else p_lbl
            st.write(f"• **{w['title']}** ({w['author']}) — **{badge}**")
# END OF tab_home_store.py