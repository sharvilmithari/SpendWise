import base64
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
LOGO = base64.b64encode((ROOT / "logo.png").read_bytes()).decode("ascii")
BRAND = f'<div class="brand"><img alt="SpendWise" src="data:image/png;base64,{LOGO}"></div>'


def apply_styles():
    styles = (ROOT / "styles" / "app.css").read_text(encoding="utf-8")
    styles += (ROOT / "styles" / "motion.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{styles}</style>", unsafe_allow_html=True)
    script = (ROOT / "assets" / "workspace.js").read_text(encoding="utf-8")
    st.html(f"<div hidden></div><script>{script}</script>", unsafe_allow_javascript=True)


def open_account(tab):
    st.session_state.page = "login"
    st.session_state.login_tab = tab


def show_landing_page():
    css = (ROOT / "styles" / "landing.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    with st.container(key="landing_hero"):
        with st.container(key="hero_nav", horizontal=True, vertical_alignment="center"):
            st.markdown(BRAND, unsafe_allow_html=True)
            st.html('<nav class="sw-links"><a href="#tour" target="_self">Features</a>'
                    '<a href="#walkthrough" target="_self">How it works</a>'
                    '<a href="#copilot" target="_self">AI Copilot</a>'
                    '<a href="#faq" target="_self">FAQs</a>'
                    '<a href="#terms" target="_self">Terms</a></nav>')
            st.button("Log In", key="cta_login", on_click=open_account, args=("login",))
            st.button("Get Started", key="nav_signup", type="primary", on_click=open_account, args=("signup",))
        with st.container(key="hero_body"):
            copy, preview = st.columns([.96, 1.04], vertical_alignment="center")
            with copy, st.container(key="hero_copy"):
                st.html('<h1>Your money.<br><span>Understood.</span></h1>'
                        '<p>Track spending, build savings, and make smarter decisions with your AI finance companion.</p>')
            with st.container(horizontal=True, key="hero_actions"):
                    st.button("Get Started Free", key="cta_get_started", icon=":material/arrow_forward:",
                              icon_position="right", type="primary", on_click=open_account, args=("signup",))
            with preview:
                st.html((ROOT / "assets" / "preview.html").read_text(encoding="utf-8"))
    # This static component receives no account data. Auth stays in Streamlit.
    tour = (ROOT / "assets" / "tour.html").read_text(encoding="utf-8")
    script = (ROOT / "assets" / "motion.js").read_text(encoding="utf-8")
    st.html(tour)
    st.html((ROOT / "assets" / "legal.html").read_text(encoding="utf-8"))
    st.html(f"<div hidden></div><script>{script}</script>", unsafe_allow_javascript=True)
    with st.container(key="preview_footer"):
        st.html('<h2>Ready to see your own numbers?</h2>')
        st.button("Get Started Free", key="footer_signup", type="primary", on_click=open_account, args=("signup",))
    st.html('<footer class="sw-footer"><div class="sw-footer-inner">'
            '<span>&copy; 2026 SpendWise India. Personal finance &amp; budgeting workspace.</span>'
            '<div class="sw-footer-links">'
            '<a href="#tour" target="_self">Features</a>'
            '<a href="#copilot" target="_self">AI Copilot</a>'
            '<a href="#faq" target="_self">FAQs</a>'
            '<a href="#terms" target="_self">Terms &amp; Conditions</a>'
            '</div></div></footer>')
