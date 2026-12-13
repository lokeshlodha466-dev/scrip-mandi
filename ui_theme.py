import html
import streamlit as st

FESTIVAL_ACCENTS = {
    "default": ("#F59E0B", "#E50914", "#7C3AED", "🎬 Script Mandi (स्क्रिप्ट मंडी)"),
    "diwali": ("#FBBF24", "#F97316", "#B45309", "🪔 Script Mandi (Diwali Special)"),
    "holi": ("#EC4899", "#8B5CF6", "#06B6D4", "🎨 Script Mandi (Holi Fest)"),
    "eid": ("#10B981", "#F59E0B", "#047857", "🌙 Script Mandi (Eid Mubarak)"),
}


def inject_mobile_theme(festival_theme: str = "default", data_saver: bool = False):
    gold, c1, c2, _ = FESTIVAL_ACCENTS.get(festival_theme, FESTIVAL_ACCENTS["default"])
    blur_css = "backdrop-filter: none !important;" if data_saver else "backdrop-filter: blur(12px) !important;"
    st.markdown(f"""
    <meta name="description" content="Script Mandi - India's Mobile-First Script, E-Book, KDP, Audio & Creator Super-App">
    <meta property="og:title" content="Script Mandi - Script & Book Marketplace">
    <meta property="og:type" content="website">
    <meta name="theme-color" content="#0B0B0F">
    <style>
    #MainMenu, header, footer, [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"], [data-testid="stSidebarNav"] {{
        display: none !important; visibility: hidden !important;
    }}
    .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
        background-color: #0B0B0F !important; color: #F3F4F6 !important;
    }}
    .block-container {{
        max-width: 480px !important;
        margin: 0 auto !important;
        padding: 4.3rem 0.65rem 6.8rem 0.65rem !important;
        background: #0F0F16;
        min-height: 100vh;
        box-shadow: 0 0 32px rgba(245, 158, 11, 0.08);
    }}
    .sm-topbar {{
        position: fixed; top: 0; left: 50%; transform: translateX(-50%);
        width: 100%; max-width: 480px; z-index: 9998;
        background: linear-gradient(135deg, #13131F 0%, #1E112A 100%);
        border-bottom: 1px solid {gold}55;
        padding: 0.5rem 0.75rem;
        display: flex; justify-content: space-between; align-items: center;
    }}
    .sm-brand {{
        font-size: 1.02rem; font-weight: 800; margin: 0;
        background: linear-gradient(90deg, {gold}, #FEF08A, {c1});
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }}
    .sm-pill {{
        display: inline-block; padding: 0.14rem 0.48rem; border-radius: 999px;
        font-size: 0.7rem; font-weight: 700; margin-right: 0.25rem;
        background: rgba(245, 158, 11, 0.16); color: {gold}; border: 1px solid {gold}66;
    }}
    .sm-pill-neon {{ background: rgba(236, 72, 153, 0.18); color: #F9A8D4; border-color: #EC489988; }}
    .sm-pill-cyan {{ background: rgba(6, 182, 212, 0.18); color: #67E8F9; border-color: #06B6D488; }}
    .sm-grid-note {{ font-size: 0.78rem; color: #9CA3AF; margin-bottom: 0.25rem; }}
    .sm-scroll-row {{
        display: flex; gap: 0.55rem; overflow-x: auto; padding-bottom: 0.45rem; scrollbar-width: none;
    }}
    .sm-scroll-row::-webkit-scrollbar {{ display: none; }}
    .sm-story {{
        min-width: 74px; text-align: center; background: #161622;
        border: 2px solid {c1}; border-radius: 14px; padding: 0.4rem 0.3rem; flex-shrink: 0;
        font-size: 0.68rem; color: #F3F4F6;
    }}
    .sm-danmu-wrap {{
        background: #12121B; border: 1px solid rgba(255,255,255,0.08);
        border-radius: 10px; padding: 0.35rem 0.6rem; overflow: hidden; white-space: nowrap;
        font-size: 0.76rem; color: #FDE68A; margin: 0.35rem 0;
    }}
    .sm-safe-reader {{
        user-select: none !important; -webkit-user-select: none !important;
        border-radius: 12px; padding: 0.85rem; line-height: 1.65; white-space: pre-wrap;
        border: 1px solid {gold}44;
    }}
    .sm-reader-night {{ background: #101018; color: #E5E7EB; }}
    .sm-reader-sepia {{ background: #F4ECD8; color: #3B2F2F; }}
    .sm-reader-day {{ background: #FFFFFF; color: #111827; }}
    .sm-tracker {{
        display: flex; justify-content: space-between; background: #14141F;
        border: 1px solid rgba(255,255,255,0.1); border-radius: 10px;
        padding: 0.45rem 0.6rem; margin: 0.35rem 0; font-size: 0.72rem;
    }}
    .sm-floating-cart {{
        position: fixed; bottom: 62px; left: 50%; transform: translateX(-50%);
        width: calc(100% - 1.2rem); max-width: 462px; z-index: 9997;
        background: linear-gradient(90deg, {c1}, {c2});
        color: #FFFFFF; border-radius: 12px; padding: 0.45rem 0.8rem;
        display: flex; justify-content: space-between; align-items: center;
        font-size: 0.82rem; font-weight: 700; box-shadow: 0 4px 16px rgba(0,0,0,0.65);
    }}
    div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button {{
        background: linear-gradient(90deg, {c1} 0%, {c2} 100%) !important;
        color: #FFFFFF !important; border: none !important; border-radius: 10px !important; font-weight: 700 !important;
    }}
    div.stButton > button[kind="secondary"] {{
        background: #171724 !important; color: {gold} !important;
        border: 1px solid {gold}55 !important; border-radius: 10px !important;
    }}
    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] {{
        position: fixed !important; bottom: 0 !important; left: 50% !important;
        transform: translateX(-50%) !important; width: 100% !important; max-width: 480px !important;
        z-index: 9999 !important; background: rgba(11, 11, 15, 0.97) !important; {blur_css}
        border-top: 1px solid {gold}55 !important; padding: 0.35rem 0.35rem !important; margin: 0 !important;
    }}
    div.stButton > button {{ font-size: 0.76rem !important; padding: 0.32rem 0.35rem !important; }}
    </style>
    """, unsafe_allow_html=True)


def render_fixed_topbar(festival_theme: str, coins: int, wallet: int, is_vip: bool = False, unread: int = 0):
    _, _, _, brand = FESTIVAL_ACCENTS.get(festival_theme, FESTIVAL_ACCENTS["default"])
    vip_h = "<span class='sm-pill sm-pill-neon'>👑 VIP</span>" if is_vip else ""
    notif_h = f"<span class='sm-pill sm-pill-cyan'>🔔 {unread}</span>" if unread else ""
    st.markdown(f"""
    <div class="sm-topbar">
        <p class="sm-brand">{brand}</p>
        <div>{vip_h}{notif_h}<span class="sm-pill">🪙 {coins}</span><span class="sm-pill">💰 ₹{wallet}</span></div>
    </div>
    """, unsafe_allow_html=True)


def render_floating_minicart(cart_count: int, cart_total: int, free_gift_at: int = 299):
    if cart_count <= 0:
        return
    pct = min(100, int((cart_total / max(1, free_gift_at)) * 100))
    gift_msg = "🎁 Free Gift Unlocked!" if cart_total >= free_gift_at else f"₹{free_gift_at - cart_total} और = 🎁 Free Gift"
    st.markdown(f"""
    <div class="sm-floating-cart">
        <span>🛒 {cart_count} Items | ₹{cart_total} ({pct}%)</span>
        <span>{gift_msg}</span>
    </div>
    """, unsafe_allow_html=True)


def render_live_tracker(step_index: int, labels=("1. Pending", "2. Approved", "3. Unlocked")):
    parts = []
    for i, lbl in enumerate(labels):
        col = "#34D399" if i <= step_index else "#6B7280"
        ico = "✅" if i <= step_index else "⏳"
        parts.append(f"<span style='color:{col};font-weight:700;'>{ico} {html.escape(lbl)}</span>")
    st.markdown(f"<div class='sm-tracker'>{' ➡️ '.join(parts)}</div>", unsafe_allow_html=True)


def render_danmu_bar(comments: list[str]):
    if not comments:
        return
    joined = " &nbsp;•&nbsp; ".join(f"💬 {html.escape(c)}" for c in comments[:6])
    st.markdown(f"<div class='sm-danmu-wrap'><marquee scrollamount='3'>{joined}</marquee></div>", unsafe_allow_html=True)


def render_fixed_bottom_nav(active_tab: str, stretch_kw: dict):
    st.markdown("<div class='sm-bottom-anchor'></div>", unsafe_allow_html=True)
    cols = st.columns(5)
    items = [("🏠Home", "Home"), ("📚KDP", "KDP"), ("🤖AI", "AI"), ("👛Wallet", "Wallet"), ("☰Menu", "Menu")]
    for i, (lbl, tgt) in enumerate(items):
        if cols[i].button(lbl, key=f"fnav_{tgt}", type=("primary" if active_tab == tgt else "secondary"), **stretch_kw):
            st.session_state.nav_page = tgt
            st.rerun()
# END OF ui_theme.py