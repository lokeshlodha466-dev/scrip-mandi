import base64, html, re
from datetime import datetime
import pytz
import streamlit as st

IST_TZ = pytz.timezone("Asia/Kolkata")
SCHEMA_VERSION = 5

MAX_USERS_LIMIT = 25000
MAX_DOCX_BYTES = 2 * 1024 * 1024
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_CONTENT_WORDS = 50000
MAX_COVER_BYTES = 30 * 1024
MAX_SCREENSHOT_BYTES = 45 * 1024
MAX_EVIDENCE_BYTES = 45 * 1024
MIN_DP_BYTES, MAX_DP_BYTES = 1024, 3 * 1024

MAX_DAILY_UPLOADS, NORMAL_DAILY_UPLOADS, MAX_MONTHLY_EDITS = 5, 3, 2
COMM_RATE, DEFAULT_GSTC_RATE, DEFAULT_GW_FEE_RATE, MIN_WITHDRAW_AMT = 20, 3.0, 2.36, 200
DEFAULT_APP_SUB_PCT, DEFAULT_AUTH_SUB_PCT, DEFAULT_MAX_PAGE_PAISE = 60, 40, 100
MIN_SUB_READ_SEC, MAX_DAILY_SUB_PAGES_PER_USER = 30, 150
CHARS_PER_PAGE, HOME_PAGE_SIZE = 1200, 16
RESERVE_LOCK_SECONDS, FAIL_LOCK_SECONDS = 600, 900

CATALOG_TYPES = ["Single E-book", "Book Series", "Value Bundle"]
SUBJECTS = [
    "Story Collections (कहानी संग्रह)",
    "Historical Tales (ऐतिहासिक कथाएँ)",
    "Creator Guides (गाइड व हैंडबुक)",
    "Self-Help & Motivation (प्रेरणा व विकास)",
    "Business & Finance (बिज़नेस गाइड)",
    "Mystery & Thriller (रहस्य व रोमांच)",
    "Education & Study (शिक्षा व अध्ययन)",
]
HEADER_CATEGORIES = [
    "All eBooks",
    "History",
    "Storytelling",
    "Editing Guides",
    "Bundles",
    "eBook Series",
] + SUBJECTS
SUBNAV_TABS = ["Best Sellers", "New Releases", "eBook Series", "Value Bundles", "Free Samples"]
LANGUAGES = ["Hindi (हिन्दी)", "English", "Hinglish", "Marathi (मराठी)", "Bengali (বাংলা)", "Tamil (தமிழ்)", "Other"]
REJECT_REASONS = ["कॉपीराइट कंटेंट", "अधूरी जानकारी / अंड-शंड सामग्री", "कवर फोटो सही नहीं है", "अश्लील / प्रतिबंधित सामग्री", "अन्य"]

COVER_THEMES = {
    "Story Collections (कहानी संग्रह)": ("#DBEAFE", "#BFDBFE", "#1D4ED8"),
    "Historical Tales (ऐतिहासिक कथाएँ)": ("#FEF3C7", "#FDE68A", "#B45309"),
    "Creator Guides (गाइड व हैंडबुक)": ("#E0F2FE", "#BAE6FD", "#0369A1"),
    "Self-Help & Motivation (प्रेरणा व विकास)": ("#FEF9C3", "#FEF08A", "#A16207"),
    "Business & Finance (बिज़नेस गाइड)": ("#D1FAE5", "#A7F3D0", "#047857"),
    "Mystery & Thriller (रहस्य व रोमांच)": ("#F1F5F9", "#E2E8F0", "#334155"),
    "Education & Study (शिक्षा व अध्ययन)": ("#EDE9FE", "#DDD6FE", "#6D28D9"),
}

DEFAULT_PLANS = [
    {"tier": 1, "name": "One Day Pass", "price": 49, "days": 1, "hours": 24, "enabled": 1, "max_pages_day": 50, "desc": "24 घंटे • सभी ई-बुक्स इन-ऐप पढ़ें (डाउनलोड बंद)"},
    {"tier": 2, "name": "Monthly Premium", "price": 1999, "days": 30, "hours": 720, "enabled": 1, "max_pages_day": 150, "desc": "30 दिन • अनलिमिटेड इन-ऐप रीडिंग + बुकमार्क व प्रोग्रेस"},
    {"tier": 3, "name": "Annual VIP", "price": 9900, "days": 365, "hours": 8760, "enabled": 1, "max_pages_day": 250, "desc": "365 दिन • VIP इन-ऐप ई-बुक व सीरीज़ रीडिंग + प्रोग्रेस सेव"},
]

POLICY_TEXTS = {
    "about": "**Script Mandi** भारत का समर्पित डिजिटल **E-book, Book Series और Value Bundle Store** है, जहाँ लेखक अपनी मौलिक रचनाएँ प्रकाशित करते हैं और पाठक सुरक्षित इन-ऐप रीडर में पढ़ सकते हैं।\n\n**संचालक:** Lokesh Kumar | **ईमेल:** lokeshlodha466@gmail.com | **पता:** राजस्थान, भारत",
    "contact": "**संचालक का नाम:** Lokesh Kumar (Script Mandi)\n\n**ईमेल:** lokeshlodha466@gmail.com\n\n**पता:** राजस्थान, भारत",
    "terms": (
        "1. **IT Act Section 79 (Safe Harbor):** Script Mandi केवल तकनीकी मध्यस्थ है; अपलोड की गई सामग्री की संपूर्ण कानूनी व कॉपीराइट ज़िम्मेदारी लेखक की होगी।\n"
        "2. **Indemnity:** किसी लेखक की सामग्री से प्लेटफ़ॉर्म पर कोई केस या जुर्माना होने पर पूरा हर्जाना उस लेखक से वसूला जाएगा।\n"
        "3. **Zero-Tolerance Policy:** अश्लील, गाली-गलौज, हिंसात्मक या गैर-कानूनी सामग्री अपलोड करने पर तुरंत स्थायी बैन होगा।\n"
        "4. **In-App Reading Only:** सभी ई-बुक्स केवल ऐप की लाइब्रेरी में ही पढ़ी जा सकती हैं; किसी भी प्रकार का डाउनलोड व स्क्रीन कैप्चर सख्त वर्जित है।\n"
        "5. **Tax, GSTC & Gateway Fee:** लागू GSTC (3%), पेमेंट गेटवे शुल्क (~2.36% लेखक के हिस्से से), व TDS काटने का अधिकार प्लेटफ़ॉर्म के पास रहेगा।\n"
        "6. **Exclusive Jurisdiction:** किसी भी कानूनी विवाद की सुनवाई केवल **राजस्थान (संचालक के गृह ज़िले)** के न्यायालय के अधीन होगी।"
    ),
    "privacy": "1. आपका नाम, +91 मोबाइल, ईमेल, पता व UPI ID केवल ऑर्डर डिलीवरी, सब्सक्रिप्शन और मासिक लेखक भुगतान हेतु सुरक्षित रखे जाते हैं।\n2. हम आपका व्यक्तिगत डेटा किसी थर्ड-पार्टी को नहीं बेचते।\n3. सभी ऑनलाइन भुगतान **Razorpay** के सुरक्षित व एन्क्रिप्टेड पेमेंट गेटवे से प्रोसेस किए जाते हैं।",
    "refund": "1. डिजिटल ई-बुक, सीरीज़, बंडल या Reading Subscription अनलॉक होने के बाद कोई रिफंड या रद्दीकरण नहीं होगा।\n2. तकनीकी कारण से पेमेंट कट जाए व एक्सेस अनलॉक न हो, तो **5–7 कार्यदिवसों (Working Days)** में राशि मूल माध्यम पर वापस कर दी जाएगी।",
}

now_ist = lambda: datetime.now(IST_TZ)
now_str = lambda: now_ist().strftime("%d-%m-%Y %I:%M %p")
today_str = lambda: now_ist().strftime("%d-%m-%Y")
today_iso = lambda: now_ist().strftime("%Y-%m-%d")
cur_month_str = lambda: now_ist().strftime("%Y-%m")
clean_phone = lambda p: re.sub(r"\D", "", str(p or ""))[-10:] if len(re.sub(r"\D", "", str(p or ""))) >= 10 else ""
fmt_paise = lambda paise: f"₹{int(paise or 0) / 100.0:.2f}"

def safe_int(val, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default

def safe_float(val, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default

def rget(row, key: str, default=""):
    if row is None:
        return default
    try:
        val = row[key]
        return default if val is None else val
    except (KeyError, IndexError, TypeError):
        return default

def safe_b64_kb(data_uri: str) -> float:
    try:
        if "," in str(data_uri or ""):
            return len(base64.b64decode(str(data_uri).split(",", 1)[1])) / 1024.0
    except Exception:
        pass
    return 0.0

SVG_ICONS = {
    "brand": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="6" y="10" width="52" height="44" rx="12" fill="#FFFFFF" stroke="#FF9900" stroke-width="3.5"/><path d="M18 22h20l6 6v16H18z" fill="#FEF3C7" stroke="#B45309" stroke-width="2.5"/><path d="M24 30h14M24 36h10" stroke="#1A73E8" stroke-width="3" stroke-linecap="round"/></svg>',
    "crown": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M8 46L12 18L24 30L32 12L40 30L52 18L56 46Z" fill="#F59E0B" stroke="#92400E" stroke-width="2.5" stroke-linejoin="round"/><rect x="10" y="48" width="44" height="7" rx="3" fill="#D97706" stroke="#92400E" stroke-width="2"/></svg>',
    "ebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M12 12h18c4 0 6 2 6 6v34c-2-2-5-3-8-3H12z" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M52 12H34c-4 0-6 2-6 6v34c2-2 5-3 8-3h16z" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/></svg>',
    "bundle": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="22" width="44" height="30" rx="6" fill="#FEF3C7" stroke="#B45309" stroke-width="3"/><path d="M10 22l8-10h28l8 10z" fill="#DBEAFE" stroke="#1A73E8" stroke-width="2.8"/><path d="M32 12v40" stroke="#B45309" stroke-width="3"/></svg>',
    "bell": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M32 10c-10 0-16 7-16 17v11l-5 7h42l-5-7V27c0-10-6-17-16-17z" fill="#FEF3C7" stroke="#1F1F1F" stroke-width="3.2" stroke-linejoin="round"/><path d="M25 48a7 7 0 0014 0" fill="none" stroke="#B45309" stroke-width="3.5" stroke-linecap="round"/></svg>',
    "reports": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><rect x="8" y="10" width="48" height="44" rx="8" fill="#F8FAFC" stroke="#1F1F1F" stroke-width="3"/><rect x="17" y="34" width="7" height="12" rx="2" fill="#93C5FD"/><rect x="28" y="24" width="7" height="22" rx="2" fill="#1A73E8"/><rect x="39" y="17" width="7" height="29" rx="2" fill="#D97706"/></svg>',
    "profile": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="26" fill="#F1F5F9" stroke="#1F1F1F" stroke-width="3"/><circle cx="32" cy="24" r="9" fill="#D97706"/><path d="M16 50c3-9 9-13 16-13s13 4 16 13" fill="#1A73E8"/></svg>',
    "follow": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="25" fill="#EFF6FF" stroke="#1A73E8" stroke-width="3"/><path d="M32 46s-14-9-14-19a8 8 0 0114-5 8 8 0 0114 5c0 10-14 19-14 19z" fill="#F59E0B" stroke="#92400E" stroke-width="2"/></svg>',
    "telegram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#0284C7" stroke="#BAE6FD" stroke-width="3"/><path d="M47 19L15 31.5l10 3.6 3.8 11.9 5.9-6.1 9.5 7.1z" fill="#FFFFFF"/></svg>',
    "instagram": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="ig2" x1="0" y1="1" x2="1" y2="0"><stop offset="0%" stop-color="#F59E0B"/><stop offset="50%" stop-color="#EC4899"/><stop offset="100%" stop-color="#6366F1"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#ig2)" stroke="#FDE68A" stroke-width="3"/><rect x="17" y="17" width="30" height="30" rx="8" fill="none" stroke="#FFFFFF" stroke-width="3.2"/><circle cx="32" cy="32" r="7" fill="none" stroke="#FFFFFF" stroke-width="3.2"/></svg>',
    "facebook": '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="32" r="30" fill="#1D4ED8" stroke="#BFDBFE" stroke-width="3"/><path d="M36 52V35h6l1-7h-7v-4c0-2 1-4 4-4h3v-6h-5c-6 0-9 4-9 10v4h-5v7h5v17z" fill="#FFFFFF"/></svg>',
}

@st.cache_data(show_spinner=False)
def _svg_b64(name: str) -> str:
    return base64.b64encode(SVG_ICONS.get(name, SVG_ICONS["brand"]).encode("utf-8")).decode("ascii")

svg_img_tag = lambda name, size=28: f'<img src="data:image/svg+xml;base64,{_svg_b64(name)}" width="{size}" height="{size}" style="vertical-align:middle;display:inline-block;"/>'

def render_header_logo_html(page_label: str = "Digital eBook Store", dark_bg: bool = True) -> str:
    t_col = "#FFFFFF" if dark_bg else "#111827"
    s_col = "#D1D5DB" if dark_bg else "#5F6368"
    return (
        f'<div style="display:flex;align-items:center;gap:6px;padding:1px 0;white-space:nowrap;">'
        f'{svg_img_tag("brand", 26)}'
        f'<div style="line-height:1.1;"><div style="font-size:0.96rem;font-weight:800;color:{t_col};">'
        f'Script <span style="color:#FF9900;">Mandi</span></div>'
        f'<div style="font-size:0.62rem;color:{s_col};font-weight:600;">{html.escape(page_label)}</div></div></div>'
    )

def spinner_html(label: str = "कनेक्ट व लोड हो रहा है...") -> str:
    return f'<div class="sm-spin-box"><span class="sm-spin"></span><span>{html.escape(label)}</span></div>'

def render_glossy_social_html(tg_url: str, ig_url: str, fb_url: str) -> str:
    cards = []
    for key, label, url in (("telegram", "Telegram", tg_url), ("instagram", "Instagram", ig_url), ("facebook", "Facebook", fb_url)):
        cu = str(url or "").strip()
        if cu and not cu.startswith(("http://", "https://")):
            cu = "https://" + cu
        cards.append(
            f'<a href="{html.escape(cu, quote=True) if cu else "#"}" {"target=_blank rel=noopener" if cu else ""} '
            f'style="flex:1 1 110px;text-decoration:none;background:#FFFFFF;border:1px solid #DADCE0;border-radius:16px;padding:0.9rem 0.5rem;text-align:center;">'
            f'<div style="margin-bottom:0.4rem;">{svg_img_tag(key, 54)}</div>'
            f'<div style="font-size:0.9rem;font-weight:800;color:#1F1F1F;">{label}</div>'
            f'<div style="font-size:0.74rem;font-weight:700;color:#B45309;margin-top:2px;">{"जुड़ें ➡️" if cu else "जल्द आ रहा है"}</div></a>'
        )
    return f'<div style="display:flex;gap:0.7rem;flex-wrap:wrap;margin:0.6rem 0 1rem 0;">{"".join(cards)}</div>'

HIDE_STREAMLIT_CHROME_CSS = """<style>
#MainMenu, footer, [data-testid="stToolbarActions"], [data-testid="stHeaderActionElements"],
[data-testid="stMainMenu"], [data-testid="stAppDeployButton"], [data-testid="stDecoration"],
[data-testid="manage-app-button"], [data-testid="stStatusWidget"], [class*="viewerBadge"],
a[href*="github.com"], button[aria-label*="Fork"], a[title*="Fork"], a[href*="streamlit.io"], button[title*="Manage"] {
  display: none !important; visibility: hidden !important; pointer-events: none !important;
}
</style>"""

APP_CSS = """<style>
@keyframes smSpin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
.sm-spin-box { display:inline-flex; align-items:center; gap:9px; background:#FFFBEB; border:1px solid #F59E0B; color:#92400E; padding:0.45rem 0.85rem; border-radius:20px; font-weight:700; font-size:0.84rem; margin:0.25rem 0; }
.sm-spin { width:18px; height:18px; border:3px solid #FDE68A; border-top:3px solid #1A73E8; border-radius:50%; display:inline-block; animation: smSpin 0.75s linear infinite; }

[data-testid="stHeader"] { background: #131921 !important; height: 2.55rem !important; border-bottom: 1px solid #232F3E !important; }
[data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"], [data-testid="stExpandSidebarButton"], [data-testid="stHeader"] button[kind="header"], [data-testid="stHeader"] button[aria-label*="sidebar" i] {
  display: flex !important; visibility: visible !important; opacity: 1 !important; color: #FFFFFF !important; background-color: #232F3E !important; border: 1px solid #4B5563 !important; border-radius: 8px !important;
}
[data-testid="stSidebarCollapsedControl"] svg, [data-testid="stExpandSidebarButton"] svg { fill: #FFFFFF !important; color: #FFFFFF !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background-color: #FFFFFF !important; color: #111827 !important; }
.block-container { max-width: 1240px !important; padding: 2.75rem 0.85rem 88px 0.85rem !important; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp li { color: #111827 !important; }
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, label, label p { color: #111827 !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption, small { color: #4B5563 !important; opacity: 1 !important; }

/* Compact Dark Navy Top Header (#131921) — always stays horizontal */
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) {
  background: #131921 !important; border-radius: 12px !important; padding: 0.42rem 0.65rem !important; margin-bottom: 0.25rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]),
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_srch_go"]) {
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important; gap: 0.28rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"]:nth-child(1) { flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"]:nth-child(2),
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"]:nth-child(3) { flex: 0 0 42px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"]:nth-child(4),
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_bell_btn"]) > [data-testid="stColumn"]:nth-child(5) { flex: 0 0 auto !important; max-width: 105px !important; }

[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_srch_go"]) > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_srch_go"]) > [data-testid="stColumn"]:nth-child(1) { flex: 0 0 105px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_srch_go"]) > [data-testid="stColumn"]:nth-child(2) { flex: 1 1 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-hdr_srch_go"]) > [data-testid="stColumn"]:nth-child(3) { flex: 0 0 44px !important; }

[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) input,
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) [data-baseweb="select"] > div {
  background-color: #FFFFFF !important; color: #111827 !important; border-radius: 8px !important; min-height: 2.15rem !important; font-size: 0.82rem !important;
}
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) button {
  background: #232F3E !important; color: #FFFFFF !important; border: 1px solid #4B5563 !important; border-radius: 8px !important;
  min-height: 2.15rem !important; padding: 0.15rem 0.35rem !important; font-size: 0.76rem !important; font-weight: 700 !important; white-space: nowrap !important;
}
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) button * { color: #FFFFFF !important; }
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) [class*="st-key-hdr_srch_go"] button {
  background: #FF9900 !important; color: #111827 !important; border-color: #FF9900 !important;
}
[data-testid="stVerticalBlock"]:has(> .element-container .sm-top-hdr-mark) [class*="st-key-hdr_srch_go"] button * { color: #111827 !important; }

/* Dark Slate Sub-Nav (#232F3E) */
[data-testid="stHorizontalBlock"]:has([class*="st-key-subnav_"]) {
  background: #232F3E !important; border-radius: 10px !important; padding: 0.24rem 0.4rem !important; margin-bottom: 0.55rem !important;
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; overflow-x: auto !important; gap: 0.28rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-subnav_"]) > [data-testid="stColumn"] { min-width: 96px !important; width: auto !important; flex: 1 0 auto !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-subnav_"]) button {
  background: transparent !important; color: #F9FAFB !important; border: 1px solid transparent !important; border-radius: 6px !important;
  min-height: 1.85rem !important; font-size: 0.75rem !important; font-weight: 600 !important; padding: 0.12rem 0.4rem !important; white-space: nowrap !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-subnav_"]) button[kind="primary"] {
  background: #37475A !important; border: 1px solid #FF9900 !important; color: #FF9900 !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-subnav_"]) button * { color: inherit !important; }

[data-testid="stSidebar"], [data-testid="stSidebarContent"] { background-color: #FFFFFF !important; border-right: 1px solid #E5E7EB !important; }
.sb-sec-lbl { font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; color: #6B7280; margin: 0.55rem 0 0.25rem 0.25rem; text-transform: uppercase; }
[data-testid="stSidebar"] div.stButton > button { justify-content: flex-start !important; text-align: left !important; border-radius: 18px !important; padding: 0.35rem 0.75rem !important; font-size: 0.85rem !important; }
[data-testid="stSidebar"] div.stButton > button > div { width: 100%; text-align: left !important; }
[data-testid="stSidebar"] div.stButton > button[kind="secondary"] { background: transparent !important; border: none !important; color: #111827 !important; }
[data-testid="stSidebar"] div.stButton > button[kind="primary"] { background: #FEF3C7 !important; color: #92400E !important; border: 1px solid #F59E0B !important; font-weight: 700 !important; }
[data-testid="stSidebar"] div.stButton > button[kind="primary"] * { color: #92400E !important; }

input, textarea, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="textarea"], [data-baseweb="textarea"] > div, [data-baseweb="select"] > div {
  background-color: #F8FAFC !important; color: #111827 !important; border-color: #D1D5DB !important; border-radius: 10px !important;
}
[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] input, [data-baseweb="select"] svg { color: #111827 !important; fill: #111827 !important; }
[data-baseweb="popover"], [data-baseweb="menu"], ul[role="listbox"] { background-color: #FFFFFF !important; border: 1px solid #D1D5DB !important; }
li[role="option"] { background-color: #FFFFFF !important; color: #111827 !important; }
button[data-baseweb="tab"][aria-selected="true"], button[data-baseweb="tab"][aria-selected="true"] p { color: #B45309 !important; font-weight: 800 !important; }
[data-testid="stExpander"] { background-color: #F9FAFB !important; border: 1px solid #E5E7EB !important; border-radius: 12px !important; }
[data-testid="stAlert"], [data-testid="stAlertContainer"], div[role="alert"], div[role="alert"] > div { background-color: #FFFBEB !important; border-color: #F59E0B !important; color: #111827 !important; border-radius: 12px !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] span { color: #111827 !important; }
[data-testid="stFileUploaderDropzone"] { background-color: #F8FAFC !important; border: 1.5px dashed #B45309 !important; border-radius: 12px !important; }
[data-testid="stFileUploaderDropzone"] * { color: #111827 !important; }
[data-testid="stFileUploaderDropzone"] button { background-color: #1A73E8 !important; color: #FFFFFF !important; border: none !important; border-radius: 18px !important; }
[data-testid="stFileUploaderDropzone"] button * { color: #FFFFFF !important; }

.sm-store-card { background:#FFFFFF; border:1px solid #E5E7EB; border-radius:12px; padding:0.65rem; margin-bottom:0.35rem; }
.sm-store-cov { width:100%; aspect-ratio: 2 / 3; max-height: 225px; object-fit:cover; border-radius:8px; border:1px solid #E5E7EB; display:block; margin-bottom:0.45rem; }
.sm-store-tit { font-size:0.88rem; font-weight:700; color:#111827; line-height:1.25; height:2.2rem; overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
.sm-store-auth { font-size:0.74rem; color:#4B5563; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.sm-store-rat { font-size:0.75rem; color:#D97706; font-weight:700; margin-top:3px; }
.sm-unlim-badge { display:inline-block; font-size:0.68rem; font-weight:800; color:#D97706; background:#FFFBEB; border:1px solid #FCD34D; border-radius:5px; padding:1px 6px; margin-top:3px; }
.sm-pdf-tag { font-size:0.7rem; color:#4B5563; font-weight:600; margin-top:2px; }
.sm-store-price { font-size:1.05rem; font-weight:800; color:#111827; margin-top:3px; }

.sm-kdp-card { display:flex; flex-direction:row; gap:14px; background:#FFFFFF; border:1px solid #D1D5DB; border-left:5px solid #FF9900; border-radius:12px; padding:0.9rem; margin-bottom:0.5rem; align-items:flex-start; flex-wrap:wrap; }
.sm-kdp-cov { width:84px; height:122px; object-fit:cover; border-radius:8px; border:1px solid #D1D5DB; flex-shrink:0; }
.sm-kdp-info { flex:2 1 220px; min-width:0; }
.sm-kdp-stats { flex:1 1 180px; background:#F8FAFC; border:1px solid #E5E7EB; border-radius:10px; padding:0.65rem 0.8rem; font-size:0.82rem; }

.sm-buy-box { background:#FFFFFF; border:1.5px solid #D1D5DB; border-top:4px solid #FF9900; border-radius:14px; padding:1rem; box-shadow:0 4px 14px rgba(15,23,42,0.05); }
.sm-plan-card { background:#FFFFFF; border:1.5px solid #DADCE0; border-top:4px solid #D97706; border-radius:16px; padding:0.95rem 1rem; margin-bottom:0.65rem; }
.sm-plan-vip { border-top: 4px solid #1A73E8; background: linear-gradient(160deg, #FFFFFF, #EFF6FF); }
.sm-ticker { background: linear-gradient(90deg,#FFFBEB,#EFF6FF); border: 1.5px solid #F59E0B; border-radius: 10px; padding: 7px 12px; margin-bottom: 8px; font-size: 0.84rem; color: #111827; font-weight: 700; }
.sm-logo-banner { display:flex; align-items:center; gap:12px; background:#F8FAFC; border:1px solid #E5E7EB; border-left:4px solid #FF9900; border-radius:14px; padding:0.75rem 1rem; margin-bottom:0.75rem; }
.sm-kpi-grid { display: flex; gap: 0.6rem; flex-wrap: wrap; margin: 0.6rem 0 1rem 0; }
.sm-kpi-card { flex: 1 1 140px; background: #F8FAFC; border: 1px solid #DADCE0; border-radius: 12px; padding: 0.85rem 0.9rem; text-align: center; }
.sm-kpi-lbl { font-size: 0.76rem; color: #B45309; font-weight: 700; margin-bottom: 0.2rem; }
.sm-kpi-val { font-size: 1.38rem; color: #111827; font-weight: 800; }
.sm-table-wrap { overflow-x: auto; border: 1px solid #DADCE0; border-radius: 10px; margin-top: 0.5rem; }
.sm-table { width: 100%; border-collapse: collapse; background: #FFFFFF; font-size: 0.82rem; }
.sm-table th { background: #F8FAFC; color: #B45309; padding: 0.55rem 0.45rem; text-align: left; border-bottom: 1.5px solid #DADCE0; white-space: nowrap; }
.sm-table td { color: #111827; padding: 0.5rem 0.45rem; border-bottom: 1px solid #F1F3F4; }
.sm-badge { display: inline-block; padding: 0.16rem 0.55rem; border-radius: 6px; font-size: 0.75rem; font-weight: 700; background: #EFF6FF; color: #1A73E8; border: 1px solid #BFDBFE; margin-right: 0.35rem; }
.sm-badge-dark { background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; }

.sm-dark-footer { background:#131921; color:#F9FAFB; border-radius:12px; padding:1.1rem 1.2rem; margin-top:1.4rem; }
.sm-dark-footer h4, .sm-dark-footer p, .sm-dark-footer div { color:#F9FAFB !important; }

[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) {
  position: fixed !important; bottom: 0 !important; left: 50% !important; transform: translateX(-50%) !important;
  width: 100% !important; max-width: 720px !important; z-index: 9998 !important; background: rgba(255,255,255,0.97) !important;
  border-top: 1px solid #E5E7EB !important; padding: 0.35rem 0.55rem 0.42rem 0.55rem !important;
  display: flex !important; flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important; gap: 0.28rem !important;
}
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"] { width: auto !important; min-width: 0 !important; flex: 1 1 auto !important; display: flex; justify-content: center; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) > [data-testid="stColumn"]:nth-child(2) { flex: 0 0 48px !important; }
[data-testid="stHorizontalBlock"]:has([class*="st-key-bnav_"]) button { min-height: 2.05rem !important; padding: 0.18rem 0.3rem !important; font-size: 0.72rem !important; border-radius: 18px !important; white-space: nowrap !important; }
[class*="st-key-bnav_create"] button { background: #FF9900 !important; color: #111827 !important; border: 2px solid #131921 !important; border-radius: 50% !important; width: 44px !important; height: 44px !important; min-height: 44px !important; padding: 0 !important; font-size: 1.45rem !important; font-weight: 800 !important; margin-top: -10px !important; }

@media (max-width: 768px) {
  .block-container { padding: 2.65rem 0.5rem 88px 0.5rem !important; }
  [data-testid="stHorizontalBlock"]:has([class*="st-key-stgrid_"]) {
    display: grid !important; grid-template-columns: repeat(2, minmax(0, 1fr)) !important; gap: 0.48rem !important;
  }
  [data-testid="stHorizontalBlock"]:has([class*="st-key-stgrid_"]) > [data-testid="stColumn"] { width: 100% !important; min-width: 0 !important; }
}

div.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button { background-color: #FF9900 !important; color: #111827 !important; border: 1px solid #D97706 !important; border-radius: 20px !important; font-weight: 800 !important; }
div.stButton > button[kind="primary"] *, div[data-testid="stFormSubmitButton"] > button * { color: #111827 !important; }
div.stButton > button[kind="secondary"] { background-color: #F3F4F6 !important; color: #111827 !important; border: 1px solid #D1D5DB !important; border-radius: 20px !important; font-weight: 600 !important; }
div.stButton > button:disabled { opacity: 0.45 !important; cursor: not-allowed !important; }
</style>"""