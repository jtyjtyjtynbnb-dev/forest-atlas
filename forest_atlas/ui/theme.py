"""Forest Atlas visual theme: forest-green surfaces, soft cards and tiny escaped HTML helpers."""

from __future__ import annotations

from html import escape

import streamlit as st

PRIMARY = "#0E7A5F"
LEVEL_COLORS = {"high": "#C0392B", "medium": "#B7791F", "low": "#64748B"}
LEVEL_LABELS = {"high": "高", "medium": "中", "low": "低"}

CSS = """
<style>
:root{
  --fa-ink:#0B2521;--fa-ink-soft:#36524B;--fa-muted:#6B807A;--fa-line:#DCE7E2;
  --fa-paper:#FFFFFF;--fa-bg:#F2F7F4;--fa-primary:#0E7A5F;--fa-primary-dark:#085445;
  --fa-mint:#E4F5EE;--fa-gold:#C58A2E;--fa-danger:#C0392B;
  --fa-shadow:0 10px 30px rgba(11,37,33,.07);--fa-shadow-lg:0 24px 60px rgba(10,75,62,.22);
}
html,body,[class*="css"]{font-family:ui-sans-serif,-apple-system,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif}
.stApp{background:
  radial-gradient(1100px 520px at 92% -12%,rgba(14,122,95,.13),transparent 62%),
  radial-gradient(900px 460px at -8% 8%,rgba(197,138,46,.10),transparent 58%),
  linear-gradient(180deg,#F7FBF8 0%,#EFF6F2 55%,#EAF2EE 100%);
  color:var(--fa-ink)}
[data-testid="stMainBlockContainer"]{max-width:1480px;padding-top:3.2rem;min-width:0}
[data-testid="stSidebar"]{background:linear-gradient(180deg,rgba(255,255,255,.94),rgba(235,246,241,.96));
  border-right:1px solid var(--fa-line);box-shadow:8px 0 30px rgba(11,37,33,.03)}
[data-testid="stSidebar"]{z-index:99999!important}
[data-testid="stSidebarContent"]{padding-top:1rem}
h1,h2,h3,h4{letter-spacing:-.015em;color:var(--fa-ink)}
h1{font-weight:760}
p,li{line-height:1.65}
a{color:var(--fa-primary)}
::selection{background:#BFE9DA;color:#063B31}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:#C9DED5;border-radius:999px;border:2px solid transparent;background-clip:content-box}
::-webkit-scrollbar-track{background:transparent}

.fa-brand{display:flex;align-items:center;gap:12px;position:relative;overflow:hidden;
  background:linear-gradient(135deg,#0C5B4A 0%,#0A3B32 100%);color:#fff;border-radius:18px;
  padding:14px 16px;margin:0 0 12px;box-shadow:0 14px 28px rgba(8,60,50,.22)}
.fa-brand::after{content:"";position:absolute;right:-38px;top:-46px;width:130px;height:130px;border-radius:50%;
  background:radial-gradient(circle,rgba(126,227,190,.35),transparent 65%)}
.fa-brand .fa-logo{width:40px;height:40px;border-radius:13px;display:grid;place-items:center;flex:0 0 auto;
  background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.16)}
.fa-brand b{display:block;color:#fff;font-size:1.02rem;letter-spacing:.01em;line-height:1.2}
.fa-brand span{display:block;color:#A7D8C9;font-size:.68rem;letter-spacing:.16em;text-transform:uppercase;margin-top:3px}
.fa-brand i{display:block;color:#D6F3E9;font-size:.76rem;font-style:normal;margin-top:6px}

.fa-kicker{display:inline-flex;align-items:center;gap:8px;color:var(--fa-primary);font-size:.72rem;
  font-weight:750;letter-spacing:.14em;text-transform:uppercase;margin-bottom:.15rem}
.fa-kicker::before{content:"";width:20px;height:2px;border-radius:2px;background:linear-gradient(90deg,var(--fa-primary),#8FD3BE)}

.fa-hero{position:relative;overflow:hidden;border-radius:24px;padding:38px 42px;margin-bottom:20px;
  background:linear-gradient(120deg,#0A4A3C 0%,#0E7A5F 58%,#15957D 100%);
  box-shadow:var(--fa-shadow-lg);animation:faRise .5s ease both}
.fa-hero::before{content:"";position:absolute;right:-90px;top:-130px;width:380px;height:380px;border-radius:50%;
  background:radial-gradient(circle,rgba(157,240,208,.28),transparent 66%)}
.fa-hero::after{content:"";position:absolute;left:-80px;bottom:-160px;width:340px;height:340px;border-radius:50%;
  background:radial-gradient(circle,rgba(255,214,153,.16),transparent 65%)}
.fa-hero>*{position:relative;z-index:1}
.fa-hero h1{color:#fff;margin:0 0 10px;font-size:clamp(1.75rem,3vw,2.45rem);line-height:1.16;letter-spacing:-.025em}
.fa-hero p{color:#D3F1E7;margin:0;font-size:1rem;line-height:1.7;max-width:78ch}
.fa-hero-chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px}
.fa-hero-chip{display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border-radius:999px;
  background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.2);color:#EAFBF5;font-size:.8rem;font-weight:600}
.fa-hero-chip::before{content:"";width:6px;height:6px;border-radius:50%;background:#8FE6C4;box-shadow:0 0 0 3px rgba(143,230,196,.18)}

.fa-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:4px 0 20px}
.fa-step-card{position:relative;overflow:hidden;background:rgba(255,255,255,.92);border:1px solid var(--fa-line);
  border-radius:18px;padding:20px 20px 18px;box-shadow:var(--fa-shadow);transition:transform .2s ease,box-shadow .2s ease;
  animation:faRise .55s ease both}
.fa-step-card:nth-child(2){animation-delay:.05s}.fa-step-card:nth-child(3){animation-delay:.1s}
.fa-step-card:hover{transform:translateY(-3px);box-shadow:0 18px 38px rgba(11,37,33,.1)}
.fa-step-card::after{content:"";position:absolute;right:-30px;top:-40px;width:110px;height:110px;border-radius:50%;
  background:radial-gradient(circle,rgba(14,122,95,.09),transparent 66%)}
.fa-step-card .n{display:inline-flex;width:30px;height:30px;border-radius:10px;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#D8F2E7,#F7EBD5);color:#0B5B49;font-weight:800;margin-bottom:10px;font-size:.9rem}
.fa-step-card h4{margin:0 0 5px;color:var(--fa-ink);font-size:1.02rem}
.fa-step-card p{margin:0;color:var(--fa-muted);font-size:.88rem;line-height:1.6}

.fa-project-head{display:flex;align-items:flex-end;justify-content:space-between;gap:18px;flex-wrap:wrap;
  padding:2px 0 16px;margin-bottom:16px;border-bottom:1px solid var(--fa-line)}
.fa-project-head h1{margin:.1rem 0 .25rem;font-size:clamp(1.7rem,2.6vw,2.2rem)}
.fa-head-meta{color:var(--fa-muted);font-size:.84rem}
.fa-head-badges{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding-bottom:4px}
.fa-head-chip{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:5px 11px;font-size:.76rem;
  font-weight:650;color:var(--fa-ink-soft);background:#fff;border:1px solid var(--fa-line);box-shadow:0 2px 8px rgba(11,37,33,.04)}
.fa-head-chip b{color:var(--fa-primary-dark)}

.fa-stat-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:2px 0 18px}
.fa-stat{position:relative;overflow:hidden;background:rgba(255,255,255,.94);border:1px solid var(--fa-line);
  border-radius:16px;padding:16px 18px;box-shadow:var(--fa-shadow);transition:transform .2s ease,box-shadow .2s ease}
.fa-stat:hover{transform:translateY(-2px);box-shadow:0 16px 32px rgba(11,37,33,.09)}
.fa-stat::before{content:"";position:absolute;left:0;top:0;right:0;height:3px;
  background:linear-gradient(90deg,var(--fa-primary),#8FD3BE 70%,#F1D6A6)}
.fa-stat .l{color:var(--fa-muted);font-size:.76rem;font-weight:650;letter-spacing:.02em}
.fa-stat .v{color:var(--fa-primary-dark);font-size:1.55rem;font-weight:780;line-height:1.25;margin-top:2px}
.fa-stat .h{color:var(--fa-ink-soft);font-size:.73rem;margin-top:4px;line-height:1.45}

.fa-badge{display:inline-block;border-radius:999px;padding:1.5px 9px;font-size:.73rem;font-weight:650;margin-right:6px;
  vertical-align:1px;border:1px solid transparent;line-height:1.55;white-space:nowrap}
.fa-badge.knowledge{background:#ECFDF5;color:#065F46;border-color:#A7F3D0}
.fa-badge.code{background:#EFF6FF;color:#1E40AF;border-color:#BFDBFE}
.fa-badge.skim{background:#F8FAFC;color:#475569;border-color:#CBD5E1}
.fa-badge.biz{background:#FFF7ED;color:#9A3412;border-color:#FED7AA}
.fa-badge.high{background:#FEF2F2;color:#991B1B;border-color:#FECACA}
.fa-badge.medium{background:#FFFBEB;color:#92400E;border-color:#FDE68A}
.fa-badge.low{background:#F1F5F9;color:#334155;border-color:#E2E8F0}
.fa-badge.done{background:#0E7A5F;color:#fff;border-color:#0E7A5F}
.fa-badge.kb{background:#ECFDF5;color:#065F46;border-color:#A7F3D0}
.fa-badge.qa{background:#F5F3FF;color:#5B21B6;border-color:#DDD6FE}
.fa-badge.manual{background:#F0FDFA;color:#115E59;border-color:#99F6E4}
.fa-badge.import{background:#FFF7ED;color:#9A3412;border-color:#FED7AA}
.fa-badge.score{background:#F8FAFC;color:#475569;border-color:#E2E8F0;font-variant-numeric:tabular-nums}

.fa-step-title{font-weight:650;color:var(--fa-ink);font-size:.98rem}
.fa-step-meta{color:var(--fa-muted);font-size:.82rem;margin-top:2px}
.fa-step-reason{color:var(--fa-ink-soft);font-size:.88rem;margin-top:5px;line-height:1.6}
.fa-next{position:relative;background:linear-gradient(120deg,#FFFFFF,#F0FAF5);border:1px solid #99F6E4;
  border-left:5px solid var(--fa-primary);border-radius:14px;padding:14px 18px;margin:10px 0 14px;
  box-shadow:0 8px 20px rgba(14,122,95,.06)}
.fa-next b{color:var(--fa-primary-dark)}
.fa-muted{color:var(--fa-muted);font-size:.85rem}
.fa-empty{text-align:center;padding:38px 20px;color:var(--fa-muted);background:rgba(255,255,255,.6);
  border:1px dashed #C9DFD6;border-radius:18px}
.fa-empty strong{display:block;color:var(--fa-ink-soft);font-size:1.02rem;margin-bottom:4px}

.fa-source{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:2px 10px;font-size:.72rem;
  font-weight:650;background:#F8FAFC;color:#475569;border:1px solid #E2E8F0;margin-right:6px}
.fa-source.knowledge_base{background:#ECFDF5;color:#065F46;border-color:#A7F3D0}
.fa-source.code_answer{background:#EFF6FF;color:#1E40AF;border-color:#BFDBFE}
.fa-source.qa_answer{background:#F5F3FF;color:#5B21B6;border-color:#DDD6FE}
.fa-source.import{background:#FFF7ED;color:#9A3412;border-color:#FED7AA}
.fa-source.manual{background:#F0FDFA;color:#115E59;border-color:#99F6E4}

.fa-cite{border-left:3px solid #BFE9DA;padding:2px 0 2px 12px;margin:8px 0;color:var(--fa-ink-soft)}
.fa-cite b{color:var(--fa-primary-dark)}
.fa-scorebar{display:flex;align-items:center;gap:8px;margin:8px 0}
.fa-scorebar .track{flex:1;height:6px;border-radius:999px;background:#E8F2EE;overflow:hidden}
.fa-scorebar .fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#0E7A5F,#5FC3A5)}
.fa-scorebar .num{font-size:.72rem;color:var(--fa-muted);font-variant-numeric:tabular-nums}

.stButton button,.stDownloadButton button,[data-testid="stFormSubmitButton"] button{border-radius:11px;
  border:1px solid #CFE3DA;background:#fff;color:var(--fa-primary-dark);font-weight:640;
  box-shadow:0 1px 2px rgba(11,37,33,.05);transition:transform .16s ease,box-shadow .16s ease,background .16s ease}
.stButton button:hover,.stDownloadButton button:hover,[data-testid="stFormSubmitButton"] button:hover{
  border-color:#9CCFBE;background:#F3FBF7;transform:translateY(-1px);box-shadow:0 8px 18px rgba(14,122,95,.1)}
[data-testid="stBaseButton-primary"],[data-testid="stBaseButton-primaryFormSubmit"]{
  background:linear-gradient(135deg,#0E7A5F,#0A5A49)!important;color:#fff!important;border:0!important;
  box-shadow:0 8px 20px rgba(14,122,95,.24)!important}
[data-testid="stBaseButton-primary"]:hover,[data-testid="stBaseButton-primaryFormSubmit"]:hover{
  filter:brightness(1.06);transform:translateY(-1px);box-shadow:0 12px 24px rgba(14,122,95,.3)!important}
[data-testid="stBaseButton-primary"]:disabled,[data-testid="stBaseButton-primaryFormSubmit"]:disabled,
.stButton button:disabled,.stDownloadButton button:disabled,[data-testid="stFormSubmitButton"] button:disabled{
  opacity:.45!important;filter:saturate(.55);cursor:not-allowed!important;box-shadow:none!important;transform:none!important}
button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{
  outline:3px solid rgba(14,122,95,.28)!important;outline-offset:1px}

[data-baseweb="input"],[data-baseweb="textarea"],[data-baseweb="select"]>div{border-radius:11px!important;
  border-color:#D5E4DE!important;background:#fff!important}
[data-baseweb="input"]:focus-within,[data-baseweb="textarea"]:focus-within,[data-baseweb="select"]>div:focus-within{
  border-color:#7FC0AC!important;box-shadow:0 0 0 3px rgba(14,122,95,.1)!important}
[data-testid="stFileUploaderDropzone"]{border-radius:14px;border:1.5px dashed #BBD8CC;background:#F8FCFA}
[data-testid="stFileUploaderDropzone"]:hover{border-color:#7FC0AC;background:#F1FAF6}
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"],
[data-testid="stFileUploaderDropzone"] button [data-testid="stIconMaterial"]{display:none!important}
[data-testid="stFileUploaderDropzone"] button{font-size:.9rem!important}
[data-testid="stFileUploaderDropzone"] button::after{content:"选择文件";font-size:.9rem}
[data-testid="stFileUploaderDropzoneInstructions"]>div>span,[data-testid="stFileUploaderDropzoneInstructions"]>div>small{
  font-size:0!important}
[data-testid="stFileUploaderDropzoneInstructions"]>div>span::after{content:"拖拽文件到这里";font-size:.95rem}
[data-testid="stFileUploaderDropzoneInstructions"]>div>small::after{content:"单个文件不超过 25 MB";font-size:.8rem}

div[role="radiogroup"][aria-label="页面导航"]{display:flex;flex-wrap:wrap;gap:4px;padding:6px;margin:0 0 1.15rem;
  background:rgba(255,255,255,.72);border:1px solid var(--fa-line);border-radius:16px;
  box-shadow:0 4px 14px rgba(11,37,33,.035)}
div[role="radiogroup"][aria-label="页面导航"]>div{margin:0!important;padding:0!important}
div[role="radiogroup"][aria-label="页面导航"] label[data-testid="stRadioOption"]{display:inline-flex;align-items:center;
  margin:0!important;padding:7px 13px!important;border-radius:10px!important;cursor:pointer;
  transition:background .16s ease,color .16s ease,box-shadow .16s ease;color:var(--fa-ink-soft)}
div[role="radiogroup"][aria-label="页面导航"] label[data-testid="stRadioOption"]:hover{background:var(--fa-mint)!important}
div[role="radiogroup"][aria-label="页面导航"] label[data-testid="stRadioOption"]>div>div:first-child{display:none!important}
div[role="radiogroup"][aria-label="页面导航"] label[data-testid="stRadioOption"][data-selected="true"]{
  background:linear-gradient(135deg,#0E7A5F,#0A5A49)!important;box-shadow:0 7px 16px rgba(14,122,95,.24)}
div[role="radiogroup"][aria-label="页面导航"] label[data-testid="stRadioOption"][data-selected="true"] *{color:#fff!important}
div[role="radiogroup"][aria-label="页面导航"] label p{font-size:.85rem;font-weight:640;margin:0}

[data-testid="stTabs"] [role="tablist"]{gap:6px;border-bottom:1px solid var(--fa-line);padding:2px 0 0}
[data-testid="stTabs"] [role="tab"]{border-radius:11px 11px 0 0;padding:9px 15px;color:var(--fa-muted);
  font-weight:640;cursor:pointer;transition:background .16s ease,color .16s ease}
[data-testid="stTabs"] [role="tab"] p{font-size:.9rem;font-weight:640;margin:0}
[data-testid="stTabs"] [role="tab"]:hover{background:#F1FAF6}
[data-testid="stTabs"] [role="tab"][aria-selected="true"]{color:var(--fa-primary-dark)!important;
  background:linear-gradient(180deg,#EAF7F1,transparent);box-shadow:inset 0 -2px 0 var(--fa-primary)}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p{color:var(--fa-primary-dark)!important}
[data-testid="stTabs"] [role="tabpanel"]{padding-top:1rem}
[data-testid="stSegmentedControl"] button{white-space:nowrap;border-radius:9px!important;font-weight:620}
[data-testid="stSegmentedControl"] [data-testid="stBaseButton-segmented_control"]{border:1px solid transparent}
[data-testid="stSegmentedControl"] [data-testid="stBaseButton-segmented_controlActive"]{
  background:#fff!important;border:1px solid #BFE0D5!important;color:var(--fa-primary-dark)!important;
  box-shadow:0 2px 8px rgba(14,122,95,.1)!important}

[data-testid="stMetric"]{background:rgba(255,255,255,.94);border:1px solid var(--fa-line);border-radius:16px;
  padding:15px 18px;box-shadow:var(--fa-shadow);transition:transform .2s ease,box-shadow .2s ease}
[data-testid="stMetric"]:hover{transform:translateY(-2px);box-shadow:0 16px 32px rgba(11,37,33,.09)}
[data-testid="stMetricLabel"] p{color:var(--fa-muted);font-size:.78rem;font-weight:650}
[data-testid="stMetricValue"]{color:var(--fa-primary-dark);font-size:1.48rem;font-weight:770;line-height:1.25;
  overflow-wrap:anywhere}
[data-testid="stMetricDelta"]{font-size:.78rem}

[data-testid="stExpander"] details{border:1px solid var(--fa-line)!important;border-radius:14px!important;
  background:rgba(255,255,255,.88);overflow:hidden;box-shadow:0 3px 10px rgba(11,37,33,.03)}
[data-testid="stExpander"] summary{font-weight:640;color:var(--fa-ink)}
[data-testid="stExpander"] summary:hover{color:var(--fa-primary-dark)}
[data-testid="stDataFrame"]{border-radius:14px;overflow:hidden;border:1px solid var(--fa-line);
  box-shadow:0 4px 14px rgba(11,37,33,.04)}
[data-testid="stAlert"]{border-radius:13px;border:1px solid #D8E9E2;background:#fff;box-shadow:0 3px 10px rgba(11,37,33,.03)}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:16px!important;border-color:var(--fa-line)!important;
  background:rgba(255,255,255,.9)!important;box-shadow:0 4px 16px rgba(11,37,33,.04)}
[data-testid="stVerticalBlockBorderWrapper"] h3{font-size:1.12rem;margin:.15rem 0 .55rem}
[data-testid="stProgressBarTrack"]{background:#E6F1EC!important;border-radius:999px;height:10px;overflow:hidden}
[data-testid="stProgressBarTrack"]>div{background:linear-gradient(90deg,#0E7A5F,#5FC3A5)!important;
  border-radius:999px;transition:transform .3s ease}
[data-testid="stProgress"] [data-testid="stMarkdownContainer"] p{color:var(--fa-muted);font-size:.8rem}
[data-testid="stCode"]{border-radius:14px;overflow:hidden;border:1px solid var(--fa-line)}
[data-testid="stCaptionContainer"] p{color:var(--fa-muted)}
[data-testid="stCheckbox"] label span{font-weight:520}
[data-testid="stSlider"] [data-baseweb="slider"] div[role="slider"]{background:var(--fa-primary)}

.stDeployButton,[data-testid="stAppDeployButton"],[data-testid="stDecoration"]{display:none!important}
[data-testid="stHeader"]{z-index:999992!important;background:transparent!important;pointer-events:none!important}
[data-testid="stToolbar"]{background:transparent!important;pointer-events:none!important}
[data-testid="stMainMenu"],[data-testid="stMainMenu"] button,[data-testid="stExpandSidebarButton"],[data-testid="stExpandSidebarButton"] button{pointer-events:auto!important}
#MainMenu{display:block!important;position:fixed;left:12px;top:12px;z-index:100001}
[data-testid="stStatusWidget"]>*{visibility:hidden}
[data-testid="stStatusWidget"]::after{content:"处理中…";color:var(--fa-primary);font-size:.85rem}

@keyframes faRise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
@media(max-width:900px){
  .fa-steps{grid-template-columns:1fr}
  .fa-hero{padding:28px 24px;border-radius:20px}
  .fa-project-head{align-items:flex-start}
}
@media(prefers-reduced-motion:reduce){
  *,*::before,*::after{animation:none!important;transition:none!important}
}
</style>
"""


def apply_theme() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def brand(subtitle: str = "代码 → 知识 → 学习路线") -> None:
    st.markdown(
        '<div class="fa-brand"><div class="fa-logo">'
        '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        '<path d="M12 2.5 6.2 11h3.1L5 17.2h5v4.3h4v-4.3h5l-4.3-6.2h3.1L12 2.5Z" '
        'fill="#9DF0CE" stroke="#D9FFF1" stroke-width="1.1" stroke-linejoin="round"/></svg></div>'
        f'<div><b>Forest Atlas</b><span>Code Knowledge Forest</span><i>{escape(subtitle)}</i></div></div>',
        unsafe_allow_html=True,
    )


def badge(text: str, kind: str = "") -> str:
    return f'<span class="fa-badge {escape(kind)}">{escape(str(text))}</span>'


def source_badge(label: str, kind: str) -> str:
    return f'<span class="fa-source {escape(kind)}">{escape(label)}</span>'


def kicker(text: str) -> None:
    st.markdown(f'<div class="fa-kicker">{escape(text)}</div>', unsafe_allow_html=True)


def page_header(kicker_text: str, title: str, caption: str = "") -> None:
    if kicker_text.strip() and kicker_text.strip() != title.strip():
        kicker(kicker_text)
    st.subheader(title)
    if caption:
        st.caption(caption)


def hero(title: str, text: str, chips: tuple[str, ...] = ()) -> None:
    chip_html = "".join(f'<span class="fa-hero-chip">{escape(chip)}</span>' for chip in chips)
    st.markdown(
        f'<div class="fa-hero"><h1>{escape(title)}</h1><p>{escape(text)}</p>'
        + (f'<div class="fa-hero-chips">{chip_html}</div>' if chip_html else "")
        + "</div>",
        unsafe_allow_html=True,
    )


def project_header(kicker_text: str, title: str, meta: str = "", chips: tuple[tuple[str, str], ...] = ()) -> None:
    chip_html = "".join(f'<span class="fa-head-chip">{escape(label)} <b>{escape(value)}</b></span>'
                        for label, value in chips)
    st.markdown(
        f'<div class="fa-project-head"><div><div class="fa-kicker">{escape(kicker_text)}</div>'
        f"<h1>{escape(title)}</h1><div class=\"fa-head-meta\">{escape(meta)}</div></div>"
        f'<div class="fa-head-badges">{chip_html}</div></div>',
        unsafe_allow_html=True,
    )


def step_cards(items: list[tuple[str, str]]) -> None:
    cards = "".join(
        f'<div class="fa-step-card"><div class="n">{index}</div><h4>{escape(title)}</h4><p>{escape(text)}</p></div>'
        for index, (title, text) in enumerate(items, 1)
    )
    st.markdown(f'<div class="fa-steps">{cards}</div>', unsafe_allow_html=True)


def stat_cards(items: list[tuple[str, str, str]]) -> None:
    cards = "".join(
        f'<div class="fa-stat"><div class="l">{escape(label)}</div><div class="v">{escape(value)}</div>'
        f'<div class="h">{escape(hint)}</div></div>'
        for label, value, hint in items
    )
    st.markdown(f'<div class="fa-stat-grid">{cards}</div>', unsafe_allow_html=True)


def callout(html_body: str) -> None:
    """``html_body`` must already be escaped (build it with ``badge``/``escape``)."""
    st.markdown(f'<div class="fa-next">{html_body}</div>', unsafe_allow_html=True)


def empty_state(title: str, text: str) -> None:
    st.markdown(f'<div class="fa-empty"><strong>{escape(title)}</strong>{escape(text)}</div>', unsafe_allow_html=True)


def score_bar(value: float) -> str:
    width = max(0.0, min(1.0, float(value))) * 100
    return (f'<div class="fa-scorebar"><div class="track"><div class="fill" style="width:{width:.0f}%"></div></div>'
            f'<span class="num">{value:.0%}</span></div>')


def level_label(level: str) -> str:
    return LEVEL_LABELS.get(level, level)


def format_minutes(minutes: float) -> str:
    minutes = round(minutes or 0)
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} 分钟"
    return f"{hours} 小时" + (f" {rest} 分" if rest else "")


def compact_minutes(minutes: float) -> str:
    minutes = round(minutes or 0)
    if minutes < 60:
        return f"{minutes} 分钟"
    hours = minutes / 60
    text = f"{hours:.1f}".rstrip("0").rstrip(".")
    return f"{text} 小时"
