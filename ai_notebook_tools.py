import json, urllib.request
import streamlit as st
from db_backend import db_session, generate_tts_audio, get_set, now_str, sanitize_and_validate_text


def call_gemini_ai(prompt: str, user_api_key: str = "") -> str:
    key = (user_api_key.strip() or get_set("gemini_api_key", "")).strip()
    if key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
            body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:
            return f"⚠️ Gemini API त्रुटि ({e}) — नीचे स्मार्ट ऑफलाइन ड्राफ्ट देखें:\n\n" + _offline_ai_fallback(prompt)
    return _offline_ai_fallback(prompt)


def _offline_ai_fallback(prompt: str) -> str:
    return (
        "🎬 [Script Mandi (स्क्रिप्ट मंडी) Smart Studio Draft]\n"
        f"विषय/अनुरोध: {prompt[:120]}\n\n"
        "सीन 1 (Hook): रात का सन्नाटा है। मुख्य किरदार चौंककर फोन देखता है — 'ये राज़ आज तक किसी को नहीं पता था!'\n"
        "सीन 2 (Conflict): पुरानी डायरी खुलती है और कहानी में बड़ा मोड़ आता है।\n"
        "सीन 3 (Climax): भावुक संवाद और अगली कड़ी का सस्पेंस हुक!\n"
        "(प्रो AI आउटपुट के लिए Admin Settings में Gemini API Key जोड़ें।)"
    )


def render_ai_notebook_studio(user_key: str, stretch_kw: dict):
    st.markdown("### 🤖 AI Script & NotebookLM Studio")
    api_key = st.text_input("🔑 अपनी Gemini API Key (वैकल्पिक Override)", value="", type="password")

    t1, t2, t3, t4, t5 = st.tabs(["✍️ AI Writer", "📓 NotebookLM", "🎙️ 2-Host Podcast", "🌐 Translator", "💡 Idea Vault"])

    with t1:
        topic = st.text_input("विषय या कहानी का आइडिया*")
        tone = st.selectbox("टोन / शैली", ["इमोशनल माइक्रो-ड्रामा", "सस्पेंस थ्रिलर", "वायरल रील्स हुक", "रॉयल राजपूती", "KDP ई-बुक चैप्टर"])
        if st.button("✨ स्क्रिप्ट व Character Bible जनरेट करें", type="primary", **stretch_kw):
            ok, msg, clean_t = sanitize_and_validate_text(topic, "विषय")
            if not ok: st.error(msg)
            elif clean_t: st.session_state["ai_gen_out"] = call_gemini_ai(f"Write a {tone} Hindi script AND a short Character/Plot Bible for: {clean_t}", api_key)
        if st.session_state.get("ai_gen_out"):
            st.text_area("AI आउटपुट:", st.session_state["ai_gen_out"], height=220)

    with t2:
        src = st.text_area("NotebookLM Source (लेख, नोट्स या किताब का अंश पेस्ट करें):", height=130)
        q_chat = st.text_input("Chat with Script / Book (सोर्स से सवाल पूछें):")
        c1, c2 = st.columns(2)
        if c1.button("🎬 Source-to-Script", type="primary", **stretch_kw) and src.strip():
            st.session_state["nb_out"] = call_gemini_ai(f"Convert this source into a multi-scene Hindi script:\n{src[:3000]}", api_key)
        if c2.button("💬 सोर्स से पूछें", **stretch_kw) and src.strip() and q_chat.strip():
            st.session_state["nb_out"] = call_gemini_ai(f"Answer in Hindi based on this text:\n{src[:3000]}\nQ: {q_chat}", api_key)
        if st.session_state.get("nb_out"):
            st.info(st.session_state["nb_out"])

    with t3:
        pod_src = st.text_area("पॉडकास्ट के लिए स्क्रिप्ट/टेक्स्ट डालें:", height=110)
        if st.button("🎙️ 2-Host AI Podcast Audio बनाएं", type="primary", **stretch_kw) and pod_src.strip():
            pod_txt = call_gemini_ai(f"Create a short 2-host (Host A & Host B) Hindi podcast discussion summarizing:\n{pod_src[:2000]}", api_key)
            st.write(pod_txt)
            aud = generate_tts_audio(pod_txt, lang="hi")
            if aud: st.audio(aud, format="audio/mp3")
            else: st.caption("ℹ️ लाइव वॉइस प्लेबैक के लिए `gTTS` और इंटरनेट आवश्यक है।")

    with t4:
        tr_txt = st.text_area("अनुवाद के लिए टेक्स्ट डालें:", height=100)
        tr_lang = st.selectbox("लक्ष्य भाषा:", ["Hindi", "Rajasthani (मारवाड़ी)", "English", "Marathi", "Tamil", "Telugu"])
        if st.button("🌐 अनुवाद करें", type="primary", **stretch_kw) and tr_txt.strip():
            st.success(call_gemini_ai(f"Translate naturally for drama dialogue into {tr_lang}:\n{tr_txt[:2500]}", api_key))

    with t5:
        with st.form("vault_f", clear_on_submit=True):
            it, inote = st.text_input("आइडिया का नाम*"), st.text_area("नोट्स*")
            if st.form_submit_button("💾 Idea Vault में सेव करें", type="primary") and it.strip() and inote.strip():
                ok1, m1, ct = sanitize_and_validate_text(it, "आइडिया")
                ok2, m2, cn = sanitize_and_validate_text(inote, "नोट्स")
                if not ok1 or not ok2: st.error(m1 or m2)
                else:
                    with db_session() as c: c.execute("INSERT INTO idea_vault (user_key,title,notes,created_at) VALUES (?,?,?,?)", (user_key, ct, cn, now_str()))
                    st.success("✅ आइडिया सेव हो गया!"); st.rerun()
        with db_session() as c:
            ideas = c.execute("SELECT * FROM idea_vault WHERE user_key=? ORDER BY id DESC LIMIT 15", (user_key,)).fetchall()
        for id_row in ideas:
            with st.expander(f"💡 {id_row['title']} ({id_row['created_at']})"): st.write(id_row["notes"])
# END OF ai_notebook_tools.py