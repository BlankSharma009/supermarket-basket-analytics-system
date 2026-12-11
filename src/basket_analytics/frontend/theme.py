"""Visual theme for the dashboard: one palette and one stylesheet.

The palette is shared with the charts (``services/visualisation.py`` uses the
same hex values) so the whole app reads as one system. The stylesheet only
restyles Streamlit's own elements and never hides content (only the decorative
top stripe), so the app still works if a selector stops matching after a
Streamlit upgrade.
"""

from __future__ import annotations

from string import Template

import streamlit as st

TEAL = "#0d9488"
TEAL_DARK = "#115e59"
INDIGO = "#4f46e5"
AMBER = "#f59e0b"
ROSE = "#e11d48"
NAVY = "#0f172a"
SLATE = "#64748b"
SURFACE = "#f8fafc"

# Cycled across metric cards and quick-link cards.
CARD_ACCENTS = [TEAL, INDIGO, AMBER, ROSE]

_CSS = Template(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

.stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea,
.stApp button, .stApp h1, .stApp h2, .stApp h3 {
  font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
}
/* keep Streamlit's icon font: icons are ligatures, so another font shows their names */
[data-testid="stIconMaterial"], .material-symbols-rounded {
  font-family: 'Material Symbols Rounded' !important;
}

/* ---- page frame ---------------------------------------------------------- */
[data-testid="stAppViewContainer"] > .main, [data-testid="stMain"] {
  background:
    radial-gradient(1200px 400px at 100% -10%, rgba(13,148,136,0.07), transparent 60%),
    radial-gradient(900px 300px at -10% -10%, rgba(79,70,229,0.06), transparent 60%),
    $surface;
}
.block-container { padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1400px; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stDecoration"] { display: none; }  /* Streamlit's coloured top stripe */

/* ---- hero header (st.container(key="hero")) ------------------------------- */
.st-key-hero {
  background: linear-gradient(120deg, $navy 0%, $teal_dark 55%, $teal 100%);
  border-radius: 18px;
  padding: 1.6rem 2rem 1.4rem 2rem;
  margin-bottom: 1.2rem;
  box-shadow: 0 12px 30px -12px rgba(15,23,42,0.45);
  position: relative;
  overflow: hidden;
}
.st-key-hero::after {
  content: ""; position: absolute; right: -60px; top: -60px;
  width: 260px; height: 260px; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,0.16), transparent 70%);
}
.st-key-hero h1 {
  color: #ffffff !important; font-weight: 800; letter-spacing: -0.02em;
  padding: 0.1rem 0 0.2rem 0; font-size: 2.1rem;
}
.st-key-hero [data-testid="stCaptionContainer"], .st-key-hero p {
  color: rgba(255,255,255,0.82) !important; font-size: 0.98rem; max-width: 900px;
}
.st-key-hero [data-testid="stCaptionContainer"] code {
  background: rgba(255,255,255,0.15); color: #fff;
}
.hero-eyebrow {
  display: inline-flex; gap: .5rem; align-items: center;
  font-size: .72rem; font-weight: 700; letter-spacing: .12em; text-transform: uppercase;
  color: #99f6e4; background: rgba(255,255,255,0.10);
  border: 1px solid rgba(255,255,255,0.18);
  padding: .25rem .7rem; border-radius: 999px;
}

/* ---- headings ------------------------------------------------------------ */
h2, h3 { color: $navy; font-weight: 700; letter-spacing: -0.01em; }
[data-testid="stHeadingWithActionElements"] h3 {
  border-left: 4px solid $teal; padding-left: .7rem; margin-top: 1rem;
  font-size: 1.35rem;
}

/* ---- metric cards -------------------------------------------------------- */
[data-testid="stMetric"] {
  background: #ffffff;
  border: 1px solid #e2e8f0 !important;
  border-top: 4px solid $teal !important;
  border-radius: 14px;
  padding: 1rem 1.1rem;
  box-shadow: 0 1px 2px rgba(15,23,42,0.04), 0 6px 16px -8px rgba(15,23,42,0.12);
  transition: transform .15s ease, box-shadow .15s ease;
}
[data-testid="stMetric"]:hover {
  transform: translateY(-2px);
  box-shadow: 0 2px 4px rgba(15,23,42,0.06), 0 12px 24px -10px rgba(15,23,42,0.22);
}
[data-testid="stColumn"]:nth-child(4n+2) [data-testid="stMetric"] {
  border-top-color: $indigo !important;
}
[data-testid="stColumn"]:nth-child(4n+3) [data-testid="stMetric"] {
  border-top-color: $amber !important;
}
[data-testid="stColumn"]:nth-child(4n+4) [data-testid="stMetric"] {
  border-top-color: $rose !important;
}
[data-testid="stMetricLabel"] p {
  font-size: .76rem !important; font-weight: 600; color: $slate;
  text-transform: uppercase; letter-spacing: .06em;
}
[data-testid="stMetricValue"] { color: $navy; font-weight: 700; font-size: 1.65rem; }

/* ---- cards (bordered containers) ----------------------------------------- */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]),
div[data-testid="stVerticalBlock"][class*="st-key-card"] {
  border-radius: 14px;
}
[data-testid="stVerticalBlockBorderWrapper"] { background: #ffffff; }

/* ---- tabs ---------------------------------------------------------------- */
[data-testid="stTabs"] [role="tablist"] {
  gap: .35rem; background: #ffffff; padding: .35rem; border-radius: 12px;
  border: 1px solid #e2e8f0; box-shadow: 0 1px 2px rgba(15,23,42,0.04);
  flex-wrap: wrap; margin-bottom: .6rem;
}
[data-testid="stTab"] {
  border-radius: 9px; padding: .45rem .95rem; transition: background .15s ease;
}
[data-testid="stTab"] p { font-weight: 600; color: $slate; }
[data-testid="stTab"]:hover { background: #f0fdfa; }
[data-testid="stTab"][aria-selected="true"] {
  background: linear-gradient(120deg, $teal 0%, $teal_dark 100%);
  box-shadow: 0 6px 14px -8px rgba(13,148,136,0.8);
}
[data-testid="stTab"][aria-selected="true"] p { color: #ffffff; }
[data-testid="stTabs"] .react-aria-SelectionIndicator { display: none; }

/* ---- buttons ------------------------------------------------------------- */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
  border-radius: 10px; font-weight: 600; padding: .45rem 1.1rem;
  transition: transform .12s ease, box-shadow .12s ease;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"] {
  background: linear-gradient(120deg, $teal 0%, $teal_dark 100%); border: none;
  box-shadow: 0 6px 14px -6px rgba(13,148,136,0.7);
}
.stButton > button:hover, .stDownloadButton > button:hover { transform: translateY(-1px); }

/* ---- tables, forms, alerts ----------------------------------------------- */
[data-testid="stDataFrame"] {
  border-radius: 12px; overflow: hidden; border: 1px solid #e2e8f0;
  box-shadow: 0 1px 2px rgba(15,23,42,0.04);
}
[data-testid="stForm"] {
  background: #ffffff; border-radius: 14px; border: 1px solid #e2e8f0;
  box-shadow: 0 1px 2px rgba(15,23,42,0.04);
}
[data-testid="stAlert"] { border-radius: 12px; }
[data-testid="stExpander"] details { border-radius: 12px; background: #ffffff; }
[data-testid="stCode"] pre { border-radius: 12px; }

/* ---- page links (quick actions and next step) ----------------------------- */
[data-testid="stPageLink"] a {
  background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;
  padding: .7rem 1rem; box-shadow: 0 1px 2px rgba(15,23,42,0.04);
  transition: border-color .15s ease, transform .15s ease, box-shadow .15s ease;
}
[data-testid="stPageLink"] a:hover {
  border-color: $teal; transform: translateY(-2px);
  box-shadow: 0 10px 20px -12px rgba(13,148,136,0.55);
}
[data-testid="stPageLink"] a p { font-weight: 600; color: $navy; }
.st-key-next_step {
  margin-top: 2.2rem; padding-top: 1.1rem; border-top: 1px dashed #cbd5e1;
}
.st-key-next_step [data-testid="stColumn"]:last-child [data-testid="stVerticalBlock"] {
  align-items: flex-end; text-align: right;
}
.st-key-next_step [data-testid="stColumn"]:last-child p { text-align: right; }
.quick-desc { color: $slate; font-size: .86rem; margin: .35rem .2rem 0 .2rem; }

/* ---- insight cards and summary boxes ------------------------------------ */
.ins-card {
  background: #ffffff; border: 1px solid #e2e8f0; border-left: 5px solid $slate;
  border-radius: 14px; padding: 1rem 1.15rem; height: 100%;
  box-shadow: 0 1px 2px rgba(15,23,42,0.04), 0 8px 18px -12px rgba(15,23,42,0.18);
  font-family: 'Inter', 'Segoe UI', system-ui, sans-serif;
}
.ins-high { border-left-color: $rose; }
.ins-medium { border-left-color: $amber; }
.ins-low { border-left-color: $teal; }
.ins-top { display: flex; align-items: center; gap: .5rem; margin-bottom: .45rem; }
.ins-badge {
  font-size: .68rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  padding: .15rem .55rem; border-radius: 999px;
}
.ins-badge-high { background: #ffe4e6; color: #9f1239; }
.ins-badge-medium { background: #fef3c7; color: #92400e; }
.ins-badge-low { background: #ccfbf1; color: #115e59; }
.ins-area { font-size: .78rem; font-weight: 600; color: $slate; }
.ins-metric {
  margin-left: auto; font-size: .8rem; font-weight: 700; color: $navy;
  background: #f1f5f9; padding: .15rem .55rem; border-radius: 8px;
}
.ins-title { font-size: 1.02rem; font-weight: 700; color: $navy; margin-bottom: .4rem; }
.ins-action { font-size: .9rem; color: #1e293b; line-height: 1.45; margin-bottom: .45rem; }
.ins-evidence { font-size: .8rem; color: $slate; line-height: 1.45; }
[class*="st-key-summary_"] {
  background: linear-gradient(120deg, #f0fdfa 0%, #eef2ff 100%);
  border: 1px solid #99f6e4; border-radius: 14px; padding: .9rem 1.2rem;
}
[class*="st-key-summary_"] p { color: $navy; margin: 0; }

/* ---- sidebar ------------------------------------------------------------- */
[data-testid="stSidebar"] {
  background: linear-gradient(180deg, $navy 0%, #132a3a 60%, $teal_dark 140%);
}
[data-testid="stSidebar"] p, [data-testid="stSidebar"] li,
[data-testid="stSidebar"] span, [data-testid="stSidebar"] div { color: #e2e8f0; }
[data-testid="stSidebarNavLink"] { border-radius: 10px; margin: 1px 0; }
[data-testid="stSidebarNavLink"]:hover { background: rgba(255,255,255,0.08); }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: linear-gradient(90deg, rgba(13,148,136,0.55), rgba(13,148,136,0.15));
  box-shadow: inset 3px 0 0 #5eead4;
}
[data-testid="stSidebarNavLink"] span { color: #f1f5f9 !important; font-weight: 500; }
[data-testid="stNavSectionHeader"] {
  color: #5eead4 !important; font-size: .7rem; font-weight: 700;
  letter-spacing: .14em; text-transform: uppercase;
}
[data-testid="stSidebar"] code { background: rgba(255,255,255,0.12); color: #ccfbf1; }
.side-card {
  background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12);
  border-radius: 12px; padding: .8rem .9rem; font-size: .82rem; line-height: 1.5;
}
.side-card b { color: #ffffff; }
.side-dot {
  display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  background: #34d399; margin-right: .4rem; box-shadow: 0 0 0 3px rgba(52,211,153,0.25);
}
.side-grid {
  display: grid; grid-template-columns: auto 1fr; gap: .2rem .8rem; margin-top: .55rem;
}
.side-grid span { color: #94a3b8 !important; white-space: nowrap; }
.side-grid b { text-align: right; font-weight: 600; white-space: nowrap; }
.side-note { margin-top: .55rem; color: #94a3b8 !important; font-size: .76rem; }
.side-ver {
  margin-top: .7rem; font-size: .72rem; color: #64748b !important; letter-spacing: .04em;
}

/* ---- hero extras: product tag and data-scope chips ------------------------- */
.hero-top { display: flex; align-items: center; gap: .5rem; }
.hero-tag {
  font-size: .66rem; font-weight: 800; letter-spacing: .14em; color: $navy;
  background: #5eead4; padding: .2rem .55rem; border-radius: 6px;
}
.scope-bar { display: flex; flex-wrap: wrap; gap: .45rem; margin-top: .55rem; }
.scope-chip {
  display: inline-flex; align-items: center; gap: .4rem;
  font-size: .78rem; font-weight: 600; color: #e2e8f0;
  background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.16);
  padding: .28rem .7rem; border-radius: 999px; font-family: 'Inter', system-ui, sans-serif;
}
.scope-ok {
  color: #ecfdf5; background: rgba(52,211,153,0.18); border-color: rgba(52,211,153,0.45);
  cursor: help;
}
.scope-warn {
  color: #fef3c7; background: rgba(245,158,11,0.2); border-color: rgba(245,158,11,0.5);
}
.scope-dot {
  width: 7px; height: 7px; border-radius: 50%; background: #34d399;
  box-shadow: 0 0 0 3px rgba(52,211,153,0.3);
}

/* ---- section subtitles ----------------------------------------------------- */
.section-sub {
  color: $slate; font-size: .9rem; margin: -.35rem 0 .7rem 1.05rem;
  font-family: 'Inter', system-ui, sans-serif;
}

/* ---- KPI cards (sparklines and deltas) ------------------------------------- */
.st-key-kpis [data-testid="stMetric"] { padding-bottom: .4rem; }
.st-key-kpis [data-testid="stMetricValue"] { font-size: 1.9rem; }
[data-testid="stMetricDelta"] { font-weight: 700; }

/* ---- compact dataset totals ------------------------------------------------- */
.st-key-totals [data-testid="stMetric"] {
  border-top: 1px solid #e2e8f0 !important; box-shadow: none; padding: .65rem .85rem;
  background: #ffffff;
}
.st-key-totals [data-testid="stMetric"]:hover { transform: none; box-shadow: none; }
.st-key-totals [data-testid="stMetricValue"] { font-size: 1.15rem; }
.st-key-totals [data-testid="stMetricLabel"] p { font-size: .68rem !important; }

/* ---- data pipeline panel ----------------------------------------------------- */
.pipe {
  display: flex; align-items: stretch; gap: .4rem; flex-wrap: wrap;
  font-family: 'Inter', system-ui, sans-serif; margin-bottom: .8rem;
}
.pipe-step {
  flex: 1 1 150px; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 14px;
  padding: .85rem 1rem; box-shadow: 0 1px 2px rgba(15,23,42,0.04);
}
.pipe-raw { background: #f8fafc; border-style: dashed; }
.pipe-final {
  background: linear-gradient(120deg, $teal 0%, $teal_dark 100%); border: none;
  box-shadow: 0 10px 22px -12px rgba(13,148,136,0.85);
}
.pipe-final .pipe-label, .pipe-final .pipe-num, .pipe-final .pipe-sub { color: #ffffff; }
.pipe-label {
  font-size: .7rem; font-weight: 700; color: $slate; text-transform: uppercase;
  letter-spacing: .07em;
}
.pipe-num { font-size: 1.45rem; font-weight: 800; color: $navy; margin: .15rem 0; }
.pipe-sub { font-size: .76rem; color: $slate; line-height: 1.35; overflow-wrap: anywhere; }
.pipe-arrow {
  display: flex; align-items: center; color: #94a3b8; font-size: 1.3rem; font-weight: 700;
}

/* ---- footer ----------------------------------------------------------------- */
.app-footer {
  margin-top: 1.6rem; padding: 1rem 0 .2rem 0; border-top: 1px solid #e2e8f0;
  display: flex; justify-content: space-between; flex-wrap: wrap; gap: .5rem;
  font-size: .78rem; color: $slate; font-family: 'Inter', system-ui, sans-serif;
}
.app-footer b { color: $navy; }
</style>
"""
).substitute(
    teal=TEAL,
    teal_dark=TEAL_DARK,
    indigo=INDIGO,
    amber=AMBER,
    rose=ROSE,
    navy=NAVY,
    slate=SLATE,
    surface=SURFACE,
)


def apply_theme() -> None:
    """Inject the stylesheet. Safe to call more than once per run."""
    st.html(_CSS)
