import urllib.parse
import streamlit as st

from sm_config import render_header_logo_html, rget
from sm_db import get_set

def fast_go(page_name: str):
    st.session_state.current_page = page_name
    st.session_state.show_share_box = False
    for rk in ("open_id", "author_id", "lib_edit_sid", "adm_edit_sid", "show_sample_sid"):
        st.session_state[rk] = None

def fast_go_cat(cat_val: str, sub_tab: str = "All"):
    st.session_state.menu_cat = cat_val
    st.session_state.subnav_tab = sub_tab
    st.session_state.home_limit = 16
    fast_go("home")

def fast_go_book(sid: int):
    st.session_state.current_page = "book_view"
    st.session_state.open_id = int(sid)
    st.session_state.show_share_box = False
    st.session_state.show_sample_sid = None
    rv = [x for x in st.session_state.get("recently_viewed", []) if x != int(sid)]
    st.session_state.recently_viewed = ([int(sid)] + rv)[:6]

def fast_go_author(aid: int):
    st.session_state.current_page = "author_profile"
    st.session_state.author_id = int(aid)
    st.session_state.show_share_box = False
    st.session_state.open_id = None

def fast_toggle_share():
    st.session_state.show_share_box = not bool(st.session_state.get("show_share_box", False))

def fast_set_state(key: str, val):
    st.session_state[key] = val

def safe_delete_confirm(unique_key: str, btn_label: str = "🗑️ Delete", warn_txt: str = "क्या आप वाकई इसे डिलीट करना चाहते हैं?") -> bool:
    """2-Step Delete Guard: 1st click asks confirmation; returns True ONLY when 'हाँ, डिलीट करें' is clicked."""
    arm_key = f"_del_arm_{unique_key}"
    if st.session_state.get(arm_key):
        st.warning(f"⚠️ {warn_txt}")
        c_yes, c_no = st.columns(2)
        if c_yes.button("✅ हाँ, डिलीट करें", key=f"{unique_key}_dyes", type="primary", use_container_width=True):
            st.session_state[arm_key] = False
            return True
        if c_no.button("✖️ नहीं (रद्द करें)", key=f"{unique_key}_dno", type="secondary", use_container_width=True):
            st.session_state[arm_key] = False
            st.rerun()
        return False
    if st.button(btn_label, key=f"{unique_key}_dask", type="secondary", use_container_width=True):
        st.session_state[arm_key] = True
        st.rerun()
    return False

def get_share_base_url() -> str:
    custom = str(get_set("site_url", "") or "").strip()
    if custom:
        return custom if custom.startswith(("http://", "https://")) else f"https://{custom}"
    try:
        host_hdr = str(st.context.headers.get("Host", "") or "").strip()
        if host_hdr:
            return f"https://{host_hdr}"
    except Exception:
        pass
    return "https://scrip-mandi.streamlit.app"

def render_share_panel(book_title: str = "", book_code: str = ""):
    url = get_share_base_url()
    if book_title:
        msg = f"📘 Script Mandi पर '{book_title}' ({book_code}) पढ़ें: {url}"
    else:
        msg = f"📘 Script Mandi — भारत का डिजिटल ई-बुक, सीरीज़ और बंडल स्टोर: {url}"
    with st.container(border=True):
        st.markdown("#### 📤 शेयर करें (Share)")
        st.code(url, language=None)
        s1, s2, s3 = st.columns([1.2, 1.2, 0.8])
        s1.link_button("📲 WhatsApp शेयर", f"https://wa.me/?text={urllib.parse.quote(msg)}", type="primary", use_container_width=True)
        s2.link_button("✈️ Telegram शेयर", f"https://t.me/share/url?url={urllib.parse.quote(url)}&text={urllib.parse.quote(msg)}", type="secondary", use_container_width=True)
        s3.button("✖️ बंद करें", key="cls_share_pnl", on_click=fast_set_state, args=("show_share_box", False), use_container_width=True)