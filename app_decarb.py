"""
Veridis — one Streamlit app, sidebar navigation.

    Veridis home                    views/home.py             (default page: start, reopen, examples)
    Decarbonization Roadmap         views/decarb_roadmap.py
    Saved Scenarios                 views/saved_scenarios.py  (session only; src/decision_record.py)
    RE Procurement & Co-Benefits    views/impact_ppa.py       (Impact PPA engine, src/impact_ppa/)

Run:  streamlit run app_decarb.py
"""
from __future__ import annotations

import os
import sys

import streamlit as st

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# A deploy that updates files in a running process must not leave pages calling the
# previous commit's modules (src/stale_modules.py).
from src.stale_modules import purge_stale_modules

if _dropped := purge_stale_modules(ROOT):
    print(f"[veridis] source changed since import — reloading {len(_dropped)} project modules",
          file=sys.stderr)

try:   # local API keys for the Impact PPA live mode; Streamlit Cloud uses secrets instead
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
except ImportError:
    pass

st.set_page_config(page_title="Veridis", page_icon="🌱", initial_sidebar_state="expanded")

# Streamlit drops a widget's value on any run where the widget is not drawn, i.e.
# every run spent on the other page.  Each page registers its input keys in
# "_persist_keys"; re-asserting them here, before any page draws, keeps them.
for _k in st.session_state.get("_persist_keys", ()):
    if _k in st.session_state:
        st.session_state[_k] = st.session_state[_k]

page = st.navigation([
    st.Page(os.path.join(ROOT, "views", "home.py"), title="Veridis Home", icon="🏠", default=True),
    st.Page(os.path.join(ROOT, "views", "decarb_roadmap.py"), title="Decarbonization Roadmap",
            icon="🌱", url_path="roadmap"),
    st.Page(os.path.join(ROOT, "views", "saved_scenarios.py"), title="Saved Scenarios",
            icon="🗂️", url_path="saved-scenarios"),
    st.Page(os.path.join(ROOT, "views", "impact_ppa.py"), title="RE Procurement & Co-Benefits",
            icon="⚡", url_path="re-procurement"),
])
page.run()
