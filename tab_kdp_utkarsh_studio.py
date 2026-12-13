import html
import streamlit as st
from db_backend import (
    AGE_RATINGS, AI_DISCLOSURES, CATEGORIES, MOOD_TAGS, check_dup_script,
    credit_wallet, db_insert_id, db_session, generate_auto_thumbnail, is_verified_buyer,
    is_unique_err, legacy_sha256, normalize_content, now_str, sanitize_and_validate_text,
    save_media_file, tg_alert, update_script_price_with_alerts, validate_media_bytes, watermark_text,
)


def render_kdp_and_utkarsh(stretch_kw: dict):
    t_pub, t_read, t_lib, t_pw = st.tabs(["📝 KDP Publish", "📖 Smart Reader & Quiz", "📚 My Library", "🎓 PW & Saarthi"])

    with t_pub:
        if not st.session_state.get("seller_id"):
            st.warning("✍️ पब्लिश करने के लिए कृपया Menu में Seller लॉगिन करें।")
        else:
            with db_session() as c:
                sl = c.execute("SELECT * FROM sellers WHERE id=?", (st.session_state.seller_id,)).fetchone()
            step = st.radio("KDP स्टेप:", ["1️⃣ Details", "2️⃣ Content", "3️⃣ Rights & Pricing", "🎟️ Self-Coupons"], horizontal=True)
            kdp = st.session_state.setdefault("kdp_draft", {})

            if step.startswith("1"):
                kdp["title"] = st.text_input("Book / Script Title*", value=kdp.get("title", ""))
                kdp["subtitle"] = st.text_input("Subtitle", value=kdp.get("subtitle", ""))
                c1, c2 = st.columns(2)
                kdp["series"] = c1.text_input("Series / Part", value=kdp.get("series", ""))
                kdp["contrib"] = c2.text_input("Contributors", value=kdp.get("contrib", ""))
                kdp["cat1"] = c1.selectbox("Primary Category", CATEGORIES)
                kdp["cat2"] = c2.selectbox("Secondary Category", ["कोई नहीं"] + CATEGORIES)
                kdp["mood"] = c1.selectbox("Mood", MOOD_TAGS)
                kdp["age"] = c2.selectbox("Reading Age", AGE_RATINGS)
                kdp["is_18"] = st.checkbox("🔞 18+ Adult Filter", value=kdp.get("is_18", False))
                kdp["keywords"] = st.text_input("7 Keywords (comma separated)", value=kdp.get("keywords", ""))
                kdp["ai_disc"] = st.selectbox("🤖 Mandatory AI Disclosure*", AI_DISCLOSURES)
                kdp["bio"] = st.text_area("A+ Author Bio", value=kdp.get("bio", sl["bio"] or ""), height=70)

            elif step.startswith("2"):
                kdp["preview"] = st.text_area("Look Inside Preview (10% Free)*", value=kdp.get("preview", ""), height=90)
                kdp["ep_free"] = st.text_area("Free Episodes (Ep 1-2)", value=kdp.get("ep_free", ""), height=90)
                kdp["content"] = st.text_area("Full Script / Book Content*", value=kdp.get("content", ""), height=160)
                kdp["isbn"] = st.text_input("ISBN / SM-Catalog ID", value=kdp.get("isbn", "SM-ISBN-AUTO"))
                up_pdf = st.file_uploader("Print-Ready PDF (Optional)", type=["pdf"])
                if up_pdf:
                    okp, errp, _ = validate_media_bytes(up_pdf.getvalue(), "pdf", 5)
                    if okp: kdp["pdf_path"] = save_media_file("pdfs", up_pdf.getvalue(), "pdf"); st.success("PDF तैयार!")
                    else: st.error(errp)
                if st.button("🎨 Auto-Thumbnail जनरेट करें"):
                    tb = generate_auto_thumbnail(kdp.get("title", "Script Mandi"), sl["name"], kdp.get("mood", "Drama"))
                    if tb: kdp["thumb_path"] = save_media_file("thumbnails", tb, "png"); st.image(tb)

            elif step.startswith("3"):
                prc = st.number_input("Price ₹*", 10, 50000, int(kdp.get("price", 99)), 10)
                kdp["price"] = prc
                kdp["preorder"] = st.text_input("Pre-Order Date (YYYY-MM-DD, Optional)", value=kdp.get("preorder", ""))
                c1, c2 = st.columns(2)
                kdp["cw_wa"] = c1.text_input("Co-Writer WhatsApp (Optional)", value=kdp.get("cw_wa", ""))
                kdp["cw_pct"] = c2.number_input("Co-Writer Royalty %", 0, 50, int(kdp.get("cw_pct", 0)), 5)
                comm = int(round(prc * 0.15)); net = prc - comm; cw_share = int(round(net * kdp["cw_pct"] / 100.0))
                st.info(f"📊 **Royalty:** बिक्री ₹{prc} | शुल्क ₹{comm} | आपकी कमाई **₹{net - cw_share}** | Co-Writer **₹{cw_share}**")

                b1, b2 = st.columns(2)
                save_draft, publish_now = b1.button("💾 Save as Draft", **stretch_kw), b2.button("🚀 Publish Now", type="primary", **stretch_kw)
                if save_draft or publish_now:
                    ok_t, wt, ct = sanitize_and_validate_text(kdp.get("title", ""), "शीर्षक")
                    ok_p, wp, cpv = sanitize_and_validate_text(kdp.get("preview", ""), "प्रीव्यू")
                    if not ok_t or not ok_p: st.error(wt or wp)
                    elif not (ct and cpv and len(kdp.get("content", "").strip()) >= 50):
                        st.error("⚠️ Step 1 व 2 की सभी ज़रूरी जानकारी भरें (कंटेंट >= 50 अक्षर)।")
                    else:
                        isd, dm = check_dup_script(kdp["content"])
                        if isd: st.error(f"🚫 {dm}")
                        else:
                            with db_session() as c:
                                nid = db_insert_id(c, """
                                    INSERT INTO scripts (seller_id,title,subtitle,author,category,category2,price,preview,full_content,content_hash,seller_whatsapp,seller_upi,status,thumbnail_path,pdf_path,free_episodes_content,ai_disclosure,series_name,contributors,keywords_7,age_rating,is_adult_18,isbn_code,preorder_date,author_bio,cowriter_whatsapp,cowriter_split_pct,is_draft,mood_tag,is_budget_99,created_at,updated_at)
                                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                                """, (sl["id"], ct, kdp.get("subtitle", ""), sl["name"], kdp.get("cat1", CATEGORIES[0]), kdp.get("cat2", ""), int(prc), cpv, kdp["content"].strip(), legacy_sha256(normalize_content(kdp["content"])), sl["whatsapp"], sl["upi_id"], kdp.get("thumb_path", ""), kdp.get("pdf_path", ""), kdp.get("ep_free", ""), kdp.get("ai_disc", "100% Human Written"), kdp.get("series", ""), kdp.get("contrib", ""), kdp.get("keywords", ""), kdp.get("age", AGE_RATINGS[0]), 1 if kdp.get("is_18") else 0, kdp.get("isbn", ""), kdp.get("preorder", ""), kdp.get("bio", ""), kdp.get("cw_wa", ""), int(kdp.get("cw_pct", 0)), 1 if save_draft else 0, kdp.get("mood", "इमोशनल"), 1 if prc <= 99 else 0, now_str(), now_str()))
                            tg_alert(f"📚 KDP {'Draft' if save_draft else 'Publish'} #{nid}: {ct}")
                            st.success(f"🎉 {'Draft' if save_draft else 'Publish Request'} `#{nid}` सेव हो गई!")

                st.write("---")
                with db_session() as c: my_sc = c.execute("SELECT id,title,price FROM scripts WHERE seller_id=? AND status='approved' ORDER BY id DESC", (sl["id"],)).fetchall()
                if my_sc:
                    sc_pick = st.selectbox("कीमत अपडेट करें (Wishlist Price-Drop Alert):", [x["id"] for x in my_sc], format_func=lambda i: next(f"#{x['id']} {x['title']} (₹{x['price']})" for x in my_sc if x["id"] == i))
                    new_p = st.number_input("नई कीमत ₹", 10, 50000, 79, 10, key="np_upd")
                    if st.button("🔔 कीमत अपडेट व Wishlist अलर्ट भेजें"):
                        update_script_price_with_alerts(sc_pick, int(new_p)); st.success("✅ कीमत अपडेट व अलर्ट भेज दिए गए!")

            else:
                with st.form("cpn_f", clear_on_submit=True):
                    cc, dp = st.text_input("कूपन कोड (जैसे: DIWALI20)*"), st.number_input("छूट %", 5, 70, 20, 5)
                    if st.form_submit_button("🎟️ कूपन बनाएं", type="primary") and cc.strip():
                        ok_c, wc, clean_c = sanitize_and_validate_text(cc, "कूपन कोड")
                        if not ok_c: st.error(wc)
                        else:
                            try:
                                with db_session() as c: c.execute("INSERT INTO creator_coupons (seller_id,code,discount_pct,created_at) VALUES (?,?,?,?)", (sl["id"], clean_c.upper(), int(dp), now_str()))
                                st.success(f"✅ कूपन `{clean_c.upper()}` ({dp}% OFF) केवल आपकी स्क्रिप्ट्स के लिए सक्रिय!")
                            except Exception as exc:
                                st.error("❌ यह कूपन कोड पहले से मौजूद है।" if is_unique_err(exc) else f"त्रुटि: {exc}")

    with t_read:
        bid = st.session_state.get("buyer_id")
        ukey = f"buyer:{bid}" if bid else f"guest:{st.session_state.get('client_fp','local')}"
        b_name, b_phone = "Guest", ""
        with db_session() as c:
            if bid:
                br = c.execute("SELECT name,whatsapp FROM buyers WHERE id=?", (bid,)).fetchone()
                if br: b_name, b_phone = br["name"], br["whatsapp"]
            sc_list = c.execute("SELECT * FROM scripts WHERE status='approved' ORDER BY id DESC LIMIT 20").fetchall()
        if sc_list:
            pick = st.selectbox("पढ़ने के लिए चुनें:", [s["id"] for s in sc_list], format_func=lambda i: next(f"#{x['id']} {x['title']}" for x in sc_list if x["id"] == i))
            sr = next(x for x in sc_list if x["id"] == pick)
            unlocked = (pick in st.session_state.get("unlocked", {})) or bool(bid and is_verified_buyer(pick, bid))
            c1, c2 = st.columns(2)
            rmode, fsize = c1.radio("रीडर मोड:", ["Night", "Sepia", "Day"], horizontal=True), c2.slider("Font Size", 13, 22, 16)
            cls_map = {"Night": "sm-reader-night", "Sepia": "sm-reader-sepia", "Day": "sm-reader-day"}
            txt_show = watermark_text(sr["full_content"], sr["title"], sr["author"], b_name, b_phone, pick) if unlocked else sr["preview"]
            st.markdown(f"<div class='sm-safe-reader {cls_map[rmode]}' style='font-size:{fsize}px;'>{html.escape(txt_show)}</div>", unsafe_allow_html=True)

            with st.form("rn_f", clear_on_submit=True):
                hl, mn = st.text_input("हाइलाइट टेक्स्ट*"), st.text_input("मार्जिन नोट*")
                if st.form_submit_button("🖍️ हाइलाइट व नोट सेव करें") and hl.strip():
                    ok, w, _ = sanitize_and_validate_text(hl + " " + mn, "नोट")
                    if not ok: st.error(w)
                    else:
                        with db_session() as c: c.execute("INSERT INTO reader_notes (user_key,script_id,highlight_text,margin_note,created_at) VALUES (?,?,?,?,?)", (ukey, pick, hl.strip(), mn.strip(), now_str()))
                        st.rerun()

            with db_session() as c: qs = c.execute("SELECT * FROM quiz_questions WHERE script_id=?", (pick,)).fetchall()
            if qs:
                st.markdown("#### 🧠 Chapter MCQ Quiz (+10 SuperCoins | 1/Quiz)")
                for q in qs:
                    ans = st.radio(q["question"], ["A: " + q["opt_a"], "B: " + q["opt_b"], "C: " + q["opt_c"]], key=f"qz_{q['id']}")
                    if st.button("✅ जवाब जांचें", key=f"qzb_{q['id']}"):
                        if ans.startswith(q["correct_opt"]):
                            if bid:
                                with db_session() as c:
                                    done = c.execute("SELECT id FROM quiz_attempts WHERE user_key=? AND quiz_id=?", (ukey, q["id"])).fetchone()
                                    if not done:
                                        c.execute("INSERT INTO quiz_attempts (user_key,quiz_id,created_at) VALUES (?,?,?)", (ukey, q["id"], now_str()))
                                        rewarded = True
                                    else:
                                        rewarded = False
                                if rewarded:
                                    credit_wallet("buyer", bid, coins=10, desc=f"MCQ Quiz #{q['id']}")
                                    st.success("🎉 सही जवाब! +10 SuperCoins मिले!")
                                else:
                                    st.info("✅ सही जवाब! (इस क्विज़ के कॉइन पहले ही मिल चुके हैं)")
                            else:
                                st.success("🎉 सही जवाब! (कॉइन्स पाने के लिए लॉगिन करें)")
                        else:
                            st.error(f"❌ गलत! सही उत्तर: {q['correct_opt']}")

    with t_lib:
        bid = st.session_state.get("buyer_id")
        if not bid: st.info("📚 लाइब्रेरी देखने के लिए Menu में लॉगिन करें।")
        else:
            with db_session() as c:
                br = c.execute("SELECT name,whatsapp FROM buyers WHERE id=?", (bid,)).fetchone()
                my_bks = c.execute("SELECT o.*,s.full_content,s.author FROM orders o JOIN scripts s ON o.script_id=s.id WHERE o.buyer_id=? AND o.payment_status='approved' ORDER BY o.id DESC", (bid,)).fetchall()
            if not my_bks: st.info("अभी आपकी लाइब्रेरी खाली है।")
            for bk in my_bks:
                st.write(f"📘 **{bk['script_title']}** (`{bk['unlock_code']}`)")
                st.download_button("📥 Offline Reading Copy (.txt)", watermark_text(bk["full_content"], bk["script_title"], bk["author"], br["name"], br["whatsapp"], bk["id"]), f"Offline_{bk['script_id']}.txt", key=f"off_{bk['id']}")

    with t_pw:
        st.markdown("#### 🎓 PW Batches / Khazana")
        with db_session() as c:
            batches = c.execute("SELECT * FROM pw_batches ORDER BY id DESC").fetchall()
            doubts = c.execute("SELECT * FROM pw_doubts ORDER BY id DESC LIMIT 10").fetchall()
        for bt in batches: st.info(f"🎓 **{bt['title']}** | Mentor: {bt['mentor_name']} | ₹{bt['price']} | 🕒 {bt['schedule']}")
        with st.form("pw_dbt", clear_on_submit=True):
            dq = st.text_input("❓ Doubt Engine (सवाल पूछें)*")
            if st.form_submit_button("पूछें", type="primary") and dq.strip():
                ok, w, cd = sanitize_and_validate_text(dq, "सवाल")
                if not ok: st.error(w)
                else:
                    with db_session() as c: c.execute("INSERT INTO pw_doubts (user_name,question,created_at) VALUES (?,?,?)", ("Creator", cd, now_str()))
                    st.rerun()
        for d in doubts: st.caption(f"❓ {d['question']} — *{d['mentor_reply'] or 'Mentor जवाब प्रतीक्षा में'}*")
        with st.form("srth_f", clear_on_submit=True):
            st.markdown("#### 🤝 Saarthi 1-on-1 Mentorship Booking")
            sm, ss, stp = st.selectbox("Mentor", ["आरव राइटर (KDP Expert)", "प्रिया शर्मा (Reels Growth)"]), st.selectbox("Slot", ["शाम 6:00 PM", "रात 8:30 PM"]), st.text_input("Topic*")
            if st.form_submit_button("📅 स्लॉट बुक करें") and stp.strip():
                ok, w, ct = sanitize_and_validate_text(stp, "Topic")
                if not ok: st.error(w)
                else:
                    with db_session() as c: c.execute("INSERT INTO saarthi_bookings (user_name,mentor_name,slot,topic,created_at) VALUES ('User',?,?,?,?)", (sm, ss, ct, now_str()))
                    st.success("✅ Saarthi सेशन बुक हो गया!")
# END OF tab_kdp_utkarsh_studio.py