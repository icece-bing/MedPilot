"""个人医疗助理的 Streamlit 视觉主题与复用界面片段。"""

from __future__ import annotations

from html import escape
from urllib.parse import quote

import streamlit as st


_ICONS = {
    "stethoscope": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M6 3v5a6 6 0 0 0 12 0V3"/><path d="M4 3h4M16 3h4"/>
        <path d="M12 14v2a5 5 0 0 0 10 0v-1"/><circle cx="20" cy="13" r="2"/>
      </svg>""",
    "chat": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/>
        <path d="M12 7v8M8 11h8"/>
      </svg>""",
    "clinical-note": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 3V1h6v2"/>
        <path d="M9 9h6M9 13h6M9 17h4"/>
      </svg>""",
    "pill": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="m10.5 20.5-7-7a5 5 0 0 1 7-7l7 7a5 5 0 0 1-7 7z"/>
        <path d="m8.5 8.5 7 7"/>
      </svg>""",
    "heart-pulse": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M20.8 4.8a5.5 5.5 0 0 0-7.8 0L12 5.9l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.4a5.5 5.5 0 0 0 0-7.8z"/>
        <path d="M3.8 12h4l1.7-3.5 3 7 1.8-3.5h5.8"/>
      </svg>""",
    "brain": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M9.5 4.5A3.5 3.5 0 0 0 6 8v.3A3.5 3.5 0 0 0 4 14a3.5 3.5 0 0 0 5.5 4.5V4.5z"/>
        <path d="M14.5 4.5A3.5 3.5 0 0 1 18 8v.3a3.5 3.5 0 0 1 2 5.7 3.5 3.5 0 0 1-5.5 4.5V4.5z"/>
        <path d="M7 10h2.5M14.5 10H17M7 15h2.5M14.5 15H17"/>
      </svg>""",
    "medical-book": """
      <svg class="med-icon-svg" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V4H6.5A2.5 2.5 0 0 0 4 6.5z"/>
        <path d="M4 6.5v13M12 7v6M9 10h6"/>
      </svg>""",
}


def _icon(name: str) -> str:
    """返回项目内置的统一线性SVG图标。"""

    return _ICONS.get(name, _ICONS["stethoscope"])


_GLOBAL_CSS = r"""
<style>
:root {
  --med-primary: #2563eb;
  --med-primary-dark: #1d4ed8;
  --med-primary-soft: #eaf2ff;
  --med-bg: #f6f9fc;
  --med-panel: #ffffff;
  --med-border: #e3eaf3;
  --med-text: #172033;
  --med-muted: #6b7890;
  --med-success: #16a34a;
  --med-danger: #dc2626;
  --med-radius: 14px;
}

html, body, [class*="css"] {
  font-family: Inter, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  color: var(--med-text);
}

[data-testid="stAppViewContainer"], .stApp {
  background: var(--med-bg);
}

[data-testid="stHeader"] {
  background: transparent;
}

#MainMenu, footer, [data-testid="stToolbar"] {
  visibility: hidden;
}

.block-container {
  max-width: 1120px;
  padding-top: 1.4rem;
  padding-bottom: 7rem;
}

[data-testid="stSidebar"] {
  min-width: 254px;
  max-width: 254px;
  background: #ffffff;
  border-right: 1px solid var(--med-border);
}

[data-testid="stSidebar"] > div:first-child {
  padding-top: 0 !important;
}

[data-testid="stSidebarContent"],
[data-testid="stSidebarUserContent"] {
  padding-top: .75rem !important;
}

.med-brand {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 4px 2px 18px;
}

.med-brand-icon, .med-hero-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--med-primary);
  background: linear-gradient(145deg, #e9f3ff, #dcecff);
  border: 1px solid #cfe1ff;
  box-shadow: 0 8px 24px rgba(37, 99, 235, .14);
}

.med-brand-icon {
  width: 38px;
  height: 38px;
  border-radius: 11px;
}

.med-icon-svg {
  width: 22px;
  height: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.med-brand-icon .med-icon-svg { width: 23px; height: 23px; }

.med-brand-title {
  font-size: 15px;
  line-height: 1.2;
  font-weight: 760;
  color: var(--med-text);
}

.med-brand-subtitle {
  margin-top: 3px;
  font-size: 11px;
  color: var(--med-muted);
}

.med-nav-caption {
  margin: 3px 0 5px;
  color: #98a3b6;
  font-size: 11px;
  font-weight: 650;
  letter-spacing: .08em;
}

[data-testid="stSidebar"] div[role="radiogroup"] {
  gap: 4px;
}

[data-testid="stSidebar"] div[role="radiogroup"] label {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 42px;
  padding: 8px 10px;
  border-radius: 10px;
  transition: background .15s ease, color .15s ease;
}

[data-testid="stSidebar"] div[role="radiogroup"] label > div:first-child {
  display: none;
}

[data-testid="stSidebar"] div[role="radiogroup"] label::before {
  content: "";
  flex: 0 0 30px;
  width: 30px;
  height: 30px;
  border: 1px solid #dbe7f7;
  border-radius: 9px;
  background-color: #f4f8fe;
  background-position: center;
  background-repeat: no-repeat;
  background-size: 18px 18px;
}

[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked)::before {
  border-color: #c6dcff;
  background-color: #ffffff;
  box-shadow: 0 4px 12px rgba(37, 99, 235, .10);
}

[data-testid="stSidebar"] div[role="radiogroup"] label p {
  font-size: 14px;
  letter-spacing: .01em;
}

[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
  background: #f2f6fc;
}

[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
  color: var(--med-primary-dark);
  background: var(--med-primary-soft);
  font-weight: 650;
}

.med-user-card {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 16px;
  padding: 10px 11px;
  border: 1px solid var(--med-border);
  border-radius: 12px;
  background: #f8fafc;
}

.med-user-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 31px;
  height: 31px;
  border-radius: 50%;
  color: #ffffff;
  background: linear-gradient(135deg, #38bdf8, #2563eb);
  font-size: 13px;
  font-weight: 750;
}

.med-user-name { font-size: 13px; font-weight: 700; }
.med-user-role { color: var(--med-muted); font-size: 10px; }

.med-page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin: 0 0 24px;
  padding: 14px 18px;
  background: rgba(255,255,255,.86);
  border: 1px solid var(--med-border);
  border-radius: var(--med-radius);
  box-shadow: 0 8px 28px rgba(32, 56, 85, .05);
}

.med-page-title-wrap { display: flex; align-items: center; gap: 12px; }
.med-page-icon {
  display: inline-flex; align-items: center; justify-content: center;
  width: 38px; height: 38px; border-radius: 11px;
  color: var(--med-primary); background: var(--med-primary-soft);
}
.med-page-icon .med-icon-svg { width: 21px; height: 21px; }
.med-page-title { margin: 0; font-size: 17px; font-weight: 760; color: var(--med-text); }
.med-page-subtitle { margin: 3px 0 0; font-size: 11px; color: var(--med-muted); }
.med-online { display:flex; align-items:center; gap:6px; color:var(--med-muted); font-size:11px; white-space:nowrap; }
.med-online-dot { width:7px; height:7px; border-radius:50%; background:var(--med-success); box-shadow:0 0 0 4px #dcfce7; }

.med-welcome {
  padding: 48px 10px 20px;
  text-align: center;
}
.med-hero-icon { width: 66px; height: 66px; margin-bottom: 18px; border-radius: 20px; }
.med-hero-icon .med-icon-svg { width: 34px; height: 34px; stroke-width: 1.7; }
.med-welcome h1 { margin: 0; font-size: 26px; letter-spacing: -.02em; }
.med-welcome h1 span { color: var(--med-primary); }
.med-welcome p { max-width: 580px; margin: 10px auto 0; color: var(--med-muted); line-height: 1.7; font-size: 14px; }

.med-feature-grid { display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin:18px 0 28px; }
.med-feature-card {
  min-height: 116px; padding: 18px; text-align:left;
  border:1px solid var(--med-border); border-radius:var(--med-radius); background:#fff;
  box-shadow:0 8px 22px rgba(32,56,85,.045);
}
.med-feature-card strong { display:block; margin:9px 0 5px; font-size:14px; }
.med-feature-card span { display:block; color:var(--med-muted); font-size:12px; line-height:1.55; }
.med-feature-symbol {
  display:inline-flex; align-items:center; justify-content:center;
  width:36px; height:36px; border-radius:10px;
  color:var(--med-primary); background:var(--med-primary-soft);
}
.med-feature-symbol .med-icon-svg { width:20px; height:20px; }

.med-auth-intro { text-align:center; margin:64px auto 20px; }
.med-auth-intro .med-hero-icon { margin-bottom:14px; }
.med-auth-intro h1 { margin:0; font-size:27px; }
.med-auth-intro p { color:var(--med-muted); font-size:13px; margin:8px 0 0; }

div[data-testid="stForm"], div[data-testid="stExpander"] {
  border-color: var(--med-border) !important;
  border-radius: var(--med-radius) !important;
  background: #ffffff;
  box-shadow: 0 8px 24px rgba(32, 56, 85, .04);
}

div[data-testid="stForm"] { padding: 20px; }

.stButton > button, .stFormSubmitButton > button,
[data-testid="stButton"] > button, [data-testid="stFormSubmitButton"] > button {
  min-height: 40px;
  border-radius: 9px;
  border: 1px solid #d9e2ef;
  font-weight: 650;
  transition: transform .12s ease, box-shadow .12s ease;
}
.stButton > button:hover, .stFormSubmitButton > button:hover,
[data-testid="stButton"] > button:hover, [data-testid="stFormSubmitButton"] > button:hover {
  transform: translateY(-1px);
  border-color: #9bbcff;
  box-shadow: 0 7px 18px rgba(37,99,235,.12);
}
.stFormSubmitButton > button, [data-testid="stFormSubmitButton"] > button {
  color:#fff !important; border-color:var(--med-primary) !important; background:var(--med-primary) !important;
}
.stFormSubmitButton > button:hover, [data-testid="stFormSubmitButton"] > button:hover {
  color:#fff !important; background:var(--med-primary-dark) !important;
}

div[data-baseweb="input"] > div, div[data-baseweb="select"] > div,
div[data-baseweb="textarea"] > div {
  border-radius: 9px !important;
  border-color: #dce5f0 !important;
  background: #fbfdff !important;
}

[data-testid="stTabs"] [data-baseweb="tab-list"] { gap: 8px; }
[data-testid="stTabs"] button[role="tab"] { border-radius: 9px 9px 0 0; padding-left:16px; padding-right:16px; }

[data-testid="stChatMessage"] {
  padding: 16px 18px;
  margin-bottom: 12px;
  border: 1px solid var(--med-border);
  border-radius: var(--med-radius);
  background: #ffffff;
  box-shadow: 0 5px 18px rgba(32, 56, 85, .035);
}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
  margin-left: 18%;
  border-color: #cfe0ff;
  background: #edf4ff;
}

[data-testid="stChatInput"] {
  border: 1px solid #b9d0f8;
  border-radius: 13px;
  background: #ffffff;
  box-shadow: 0 10px 28px rgba(32, 56, 85, .10);
}

div[data-testid="stAlert"] { border-radius: 11px; }
[data-testid="stDataFrame"] { border:1px solid var(--med-border); border-radius:12px; overflow:hidden; }

@media (max-width: 860px) {
  .med-feature-grid { grid-template-columns: 1fr; }
  .med-page-header { align-items:flex-start; }
  [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) { margin-left: 5%; }
}
</style>
"""


def _svg_data_uri(name: str) -> str:
    """把内置线性图标转换成可用于CSS背景的本地data URI。"""

    svg = _icon(name).strip().replace(
        'class="med-icon-svg"',
        'xmlns="http://www.w3.org/2000/svg" fill="none" stroke="#2563eb" '
        'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"',
    )
    return "data:image/svg+xml," + quote(svg, safe="")


def _nav_icon_css() -> str:
    icon_names = (
        "chat",
        "clinical-note",
        "pill",
        "heart-pulse",
        "brain",
        "medical-book",
    )
    rules = "".join(
        '[data-testid="stSidebar"] div[role="radiogroup"] '
        f'label:nth-child({index})::before {{ background-image: url("{_svg_data_uri(name)}"); }}'
        for index, name in enumerate(icon_names, start=1)
    )
    return f"<style>{rules}</style>"


def apply_theme() -> None:
    """向当前页面注入统一主题。"""

    st.markdown(_GLOBAL_CSS + _nav_icon_css(), unsafe_allow_html=True)


def render_brand() -> None:
    """渲染侧栏品牌标识。"""

    st.markdown(
        f"""
        <div class="med-brand">
          <div class="med-brand-icon">{_icon('stethoscope')}</div>
          <div><div class="med-brand-title">个人医疗助理</div>
          <div class="med-brand-subtitle">AI 健康顾问</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(icon: str, title: str, subtitle: str) -> None:
    """渲染所有业务页面共用的标题栏。"""

    st.markdown(
        f"""
        <div class="med-page-header">
          <div class="med-page-title-wrap">
            <div class="med-page-icon">{_icon(icon)}</div>
            <div><div class="med-page-title">{escape(title)}</div>
            <div class="med-page-subtitle">{escape(subtitle)}</div></div>
          </div>
          <div class="med-online"><span class="med-online-dot"></span>在线</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_user_card(username: str, is_admin: bool) -> None:
    """渲染侧栏底部的当前账号信息。"""

    safe_name = escape(username or "用户")
    initial = escape((username or "U")[:1].upper())
    role = "管理员" if is_admin else "普通用户"
    st.markdown(
        f"""
        <div class="med-user-card">
          <div class="med-user-avatar">{initial}</div>
          <div><div class="med-user-name">{safe_name}</div>
          <div class="med-user-role">{role} · 数据已隔离</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_chat_welcome(username: str) -> None:
    """渲染尚无消息时的问答引导区。"""

    safe_name = escape(username or "朋友")
    st.markdown(
        f"""
        <div class="med-welcome">
          <div class="med-hero-icon">{_icon('stethoscope')}</div>
          <h1>您好，<span>{safe_name}</span>，我是您的个人医疗助理</h1>
          <p>我可以结合知识图谱、可信医学资料与您的授权记忆，协助整理信息、解释报告和回答健康问题。</p>
        </div>
        <div class="med-feature-grid">
          <div class="med-feature-card"><div class="med-feature-symbol">{_icon('clinical-note')}</div>
            <strong>病历整理</strong><span>整理零散就诊记录，生成结构清晰的病历摘要。</span></div>
          <div class="med-feature-card"><div class="med-feature-symbol">{_icon('pill')}</div>
            <strong>用药指导</strong><span>核对用药信息，通过可追溯规则提示潜在风险。</span></div>
          <div class="med-feature-card"><div class="med-feature-symbol">{_icon('heart-pulse')}</div>
            <strong>健康咨询</strong><span>基于知识图谱与可信资料回答常见健康问题。</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_auth_heading(mode: str) -> None:
    """渲染登录与注册页标题。"""

    descriptions = {
        "登录": "登录后访问个人档案、历史记录与知识问答。",
        "注册": "创建独立账号，数据与其他用户严格隔离。",
        "更新密码": "完成安全升级后继续使用个人医疗助理。",
    }
    st.markdown(
        f"""
        <div class="med-auth-intro">
          <div class="med-hero-icon">{_icon('stethoscope')}</div>
          <h1>{escape(mode)}个人医疗助理</h1>
          <p>{escape(descriptions.get(mode, ''))}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
