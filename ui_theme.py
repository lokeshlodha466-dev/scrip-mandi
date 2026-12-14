import html
import streamlit as st

FESTIVAL_ACCENTS = {
    "default": ("#F59E0B", "#D97706", "#B45309", "🎬 Script Mandi (स्क्रिप्ट मंडी)"),
    "diwali": ("#FBBF24", "#F59E0B", "#B45309", "🪔 Script Mandi (Diwali Special)"),
    "holi": ("#F59E0B", "#EC4899", "#8B5CF6", "🎨 Script Mandi (Holi Fest)"),
    "eid": ("#F59E0B", "#10B981", "#047857", "🌙 Script Mandi (Eid Mubarak)"),
}


def inject_mobile_theme(festival_theme: str = "default", data_saver: bool = False):
    gold, c1, c2, _ = FESTIVAL_ACCENTS.get(festival_theme, FESTIVAL_ACCENTS["default"])
    st.markdown(f"""
    <meta name="description" content="Script Mandi - India's Mobile-First Script, E-Book, KDP, Audio & Creator Super-App">
    <meta property="og:title" content="Script Mandi - Script & Book Marketplace">
    <meta property="og:type" content="website">
    <meta name="theme-color" content="#09090D">
    <style>
    /* Hide all Streamlit default chrome for 100% Native App Look */
    #MainMenu, header, footer,
    [data-testid="stHeader"],
    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    [data-testid="stStatusWidget"],
    [data-testid="stSidebar"],
    [data-testid="stSidebarNav"],
    [data-testid="manage-app-button"],
    .viewerBadge_container__1QSob {{
        display: none !important;
        visibility: hidden !important;
        height: 0 !important;
    }}

    .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
        background-color: #09090D !important;
        color: #F3F4F6 !important;
        overflow-x: hidden !important;
    }}

    .block-container {{
        max-width: 480px !important;
        margin: 0 auto !important;
        padding: 4.1rem 0.65rem 7.8rem 0.65rem !important;
        background: #0D0D14 !important;
        min-height: 100vh !important;
        border-left: 1px solid rgba(245, 158, 11, 0.12);
        border-right: 1px solid rgba(245, 158, 11, 0.12);
    }}

    .sm-topbar {{
        position: fixed;
        top: 0;
        left: 50%;
        transform: translateX(-50%);
        width: 100%;
        max-width: 480px;
        z-index: 9998;
        background: linear-gradient(135deg, #0E0E16 0%, #1B1610 100%);
        border-bottom: 1px solid {gold}55;
        padding: 0.5rem 0.75rem;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }}

    .sm-brand {{
        font-size: 0.98rem;
        font-weight: 800;
        margin: 0;
        background: linear-gradient(90deg, #FDE68A, {gold}, #F97316);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }}

    .sm-pill {{
        display: inline-block;
        padding: 0.14rem 0.45rem;
        border-radius: 999px;
        font-size: 0.68rem;
        font-weight: 700;
        margin-right: 0.22rem;
        background: rgba(245, 158, 11, 0.14);
        color: #FCD34D;
        border: 1px solid {gold}66;
    }}
    .sm-pill-neon {{ background: rgba(236, 72, 153, 0.16); color: #F9A8D4; border-color: #EC489977; }}
    .sm-pill-cyan {{ background: rgba(6, 182, 212, 0.16); color: #67E8F9; border-color: #06B6D477; }}
    .sm-grid-note {{ font-size: 0.78rem; color: #D1D5DB; margin-bottom: 0.3rem; }}

    .sm-scroll-row {{
        display: flex;
        gap: 0.5rem;
        overflow-x: auto;
        padding-bottom: 0.45rem;
        scrollbar-width: none;
        -webkit-overflow-scrolling: touch;
    }}
    .sm-scroll-row::-webkit-scrollbar {{ display: none; }}

    .sm-story {{
        min-width: 76px;
        text-align: center;
        background: #14141E;
        border: 1.5px solid {gold}88;
        border-radius: 14px;
        padding: 0.4rem 0.3rem;
        flex-shrink: 0;
        font-size: 0.68rem;
        color: #F3F4F6;
    }}

    .sm-danmu-wrap {{
        background: #12121B;
        border: 1px solid rgba(245, 158, 11, 0.2);
        border-radius: 10px;
        padding: 0.32rem 0.55rem;
        overflow: hidden;
        white-space: nowrap;
        font-size: 0.75rem;
        color: #FDE68A;
        margin: 0.35rem 0;
    }}
    .sm-danmu-track {{
        display: inline-block;
        padding-left: 100%;
        will-change: transform;
        animation: sm-danmu-scroll 16s linear infinite;
    }}
    @keyframes sm-danmu-scroll {{
        0% {{ transform: translateX(0); }}
        100% {{ transform: translateX(-100%); }}
    }}

    .sm-safe-reader {{
        user-select: none !important;
        -webkit-user-select: none !important;
        border-radius: 12px;
        padding: 0.85rem;
        line-height: 1.65;
        white-space: pre-wrap;
        border: 1px solid {gold}44;
    }}
    .sm-reader-night {{ background: #101018; color: #E5E7EB; }}
    .sm-reader-sepia {{ background: #F4ECD8; color: #3B2F2F; }}
    .sm-reader-day {{ background: #FFFFFF; color: #111827; }}

    .sm-tracker {{
        display: flex;
        justify-content: space-between;
        background: #14141F;
        border: 1px solid rgba(245, 158, 11, 0.22);
        border-radius: 10px;
        padding: 0.45rem 0.6rem;
        margin: 0.35rem 0;
        font-size: 0.72rem;
    }}

    .sm-floating-cart {{
        position: fixed;
        bottom: 66px;
        left: 50%;
        transform: translateX(-50%);
        width: calc(100% - 1.2rem);
        max-width: 462px;
        z-index: 9997;
        background: linear-gradient(90deg, {gold} 0%, #D97706 100%);
        color: #09090D;
        border-radius: 12px;
        padding: 0.42rem 0.8rem;
        display: flex;
        justify-content: space-between;
        align-items: center;
        font-size: 0.8rem;
        font-weight: 800;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.6);
    }}

    /* General Buttons - Dark-Gold Theme */
    div.stButton > button[kind="primary"],
    div[data-testid="stFormSubmitButton"] > button {{
        background: linear-gradient(135deg, {gold} 0%, {c1} 100%) !important;
        color: #09090D !important;
        border: none !important;
        border-radius: 10px !important;
        font-weight: 800 !important;
    }}
    div.stButton > button[kind="secondary"] {{
        background: #161622 !important;
        color: #FCD34D !important;
        border: 1px solid {gold}44 !important;
        border-radius: 10px !important;
        font-weight: 600 !important;
    }}
    div.stButton > button {{
        font-size: 0.75rem !important;
        padding: 0.34rem 0.35rem !important;
    }}

    /* Fixed Bottom Navigation Bar (Supports both legacy & latest Streamlit DOM) */
    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"],
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"],
    div.element-container:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"],
    div[data-testid="stLayoutWrapper"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] {{
        position: fixed !important;
        bottom: 0 !important;
        left: 50% !important;
        transform: translateX(-50%) !important;
        width: 100% !important;
        max-width: 480px !important;
        z-index: 9999 !important;
        background: #0B0B11 !important;
        border-top: 1px solid {gold}66 !important;
        padding: 0.32rem 0.25rem calc(0.32rem + env(safe-area-inset-bottom, 0px)) 0.25rem !important;
        margin: 0 !important;
        gap: 0.22rem !important;
        box-shadow: 0 -4px 18px rgba(0, 0, 0, 0.75) !important;
    }}

    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] div[data-testid="column"],
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] div[data-testid="column"],
    div.element-container:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] div[data-testid="column"],
    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] div[data-testid="stColumn"],
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] div[data-testid="stColumn"] {{
        padding: 0 !important;
        min-width: 0 !important;
        flex: 1 1 0 !important;
    }}

    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] button,
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button,
    div.element-container:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button {{
        font-size: 0.65rem !important;
        line-height: 1.15 !important;
        padding: 0.32rem 0.12rem !important;
        min-height: 2.75rem !important;
        white-space: pre-line !important;
        border-radius: 10px !important;
    }}

    /* Active Bottom Nav Tab: Highlighted in Gold */
    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] button[kind="primary"],
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button[kind="primary"],
    div.element-container:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button[kind="primary"] {{
        background: linear-gradient(135deg, #FBBF24 0%, #D97706 100%) !important;
        color: #09090D !important;
        font-weight: 800 !important;
        box-shadow: 0 0 10px rgba(245, 158, 11, 0.45) !important;
    }}

    .sm-bottom-anchor + div[data-testid="stHorizontalBlock"] button[kind="secondary"],
    div[data-testid="stElementContainer"]:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button[kind="secondary"],
    div.element-container:has(.sm-bottom-anchor) + div[data-testid="stHorizontalBlock"] button[kind="secondary"] {{
        background: #12121A !important;
        color: #9CA3AF !important;
        border: 1px solid rgba(245, 158, 11, 0.18) !important;
    }}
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
    gift_msg = "🎁 Free Gift Unlocked!" if cart_total >= free_gift_at else f"₹{free_gift_at - cart_total} और = 🎁 Gift"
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
    st.markdown(f"<div class='sm-danmu-wrap'><div class='sm-danmu-track'>{joined}</div></div>", unsafe_allow_html=True)


def render_fixed_bottom_nav(active_tab: str, stretch_kw: dict):
    st.markdown("<div class='sm-bottom-anchor'></div>", unsafe_allow_html=True)
    cols = st.columns(5)
    items = [
        ("🏠\nHome", "Home"),
        ("🎬\nStudio", "Studio"),
        ("🤖\nAI Tools", "AI"),
        ("👛\nWallet", "Wallet"),
        ("🎮\nOrders & Games", "Orders"),
    ]
    norm_active = "Studio" if active_tab == "KDP" else ("Orders" if active_tab == "Menu" else active_tab)
    for i, (lbl, tgt) in enumerate(items):
        if cols[i].button(lbl, key=f"fnav_{tgt}", type=("primary" if norm_active == tgt else "secondary"), **stretch_kw):
            st.session_state.nav_page = tgt
            st.rerun()
# END OF ui_theme.py