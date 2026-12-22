"""Veridis home (page): start a Roadmap, reopen a decision record, try an example, or resume."""
from __future__ import annotations

import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app_scenarios_ui as sc
import app_workspace_ui as ws
from src import decision_record as dr
from src.models import Locale

st.set_page_config(page_title="Veridis", page_icon="🌱", layout="wide")
S = st.session_state
lib = sc.library(S)

ws.context_bar(S, "home")
st.title("🌱 Veridis")
st.caption("Plan how a site cuts its emissions, then compare offers for the electricity it still has to buy.")
ws.messages(S)

# ── Resume ───────────────────────────────────────────────────────────
if lib:
    with st.container(border=True):
        st.subheader("Continue")

        def _pick() -> None:
            try:
                sc.open_in_ppa(S, lib[S["home_pick"]])
            except dr.RecordError as exc:
                S["_saved_warn"] = [str(exc)]

        sel = ws.selected(S)
        S["home_pick"] = sel["record_id"] if sel else None
        st.selectbox("Selected scenario", list(lib), key="home_pick", on_change=_pick, index=None,
                     placeholder="Choose a saved scenario",
                     format_func=lambda i: f"{dr.title(lib[i])} · {dr.VIEW_LABEL[lib[i]['view']]} · {lib[i]['site']}")
        if sel:
            newest = max((r for r in lib.values() if r["lineage_id"] == sel["lineage_id"]), key=lambda r: r["revision"])
            if newest is not sel:
                st.caption(f"A newer revision is saved: {sc._md(dr.title(newest))}.")
        b = st.columns([1.5, 1, 1, 1.25])
        if b[0].button(ws.open_label(sel) if sel else "Open in procurement", key="home_open", type="primary",
                       width="stretch", disabled=not sel):
            ws.act(S, sc.open_in_ppa, S, sel, page=sc.PPA_PAGE)
        if b[1].button("Compare scenarios", key="home_compare", width="stretch", disabled=len(lib) < 2):
            st.switch_page(sc.SAVED_PAGE)
        if b[2].button("Edit in Roadmap", key="home_edit", width="stretch", disabled=not sel,
                       help="Loads the saved inputs. The saved results stay as they are."):
            ws.act(S, sc.edit_in_roadmap, S, sel, page=sc.ROADMAP_PAGE)
        b[3].download_button("⬇ Download decision record", data=dr.dump(lib.values()), file_name=sc.file_name("all"),
                             mime="application/json", key="home_dl", width="stretch", help="Every saved scenario, with its bid results.")
        results = [(r, c) for r in lib.values() for c in r["comparisons"]]
        st.markdown("**Saved bid results**")
        if not results:
            st.caption("None yet. Run a buyer comparison in procurement and choose **Save comparison**.")
        for r, c in sorted(results, key=lambda x: (x[0] is not sel, x[1]["saved_at"])):
            ws.comparison_row(S, r, c, "home_cmp")

# ── Start ────────────────────────────────────────────────────────────
c1, c2, c3 = st.columns(3)
with c1.container(border=True):
    st.subheader("Start a Roadmap")
    st.caption("The form opens with sample values. Replace them with your building's.")
    if ws.roadmap_in_progress(S):
        if st.button("Continue the current Roadmap", key="home_continue", type="primary", width="stretch"):
            st.switch_page(sc.ROADMAP_PAGE)
    for loc, text, key in ((Locale.DE, "New Roadmap: Germany / Europe", "home_new_de"),
                           (Locale.US, "New Roadmap: United States", "home_new_us")):
        if st.button(text, key=key, width="stretch"):
            ws.act(S, ws.start_roadmap, S, loc.value, page=sc.ROADMAP_PAGE)
with c2.container(border=True):
    st.subheader("Reopen a decision record")
    st.caption("Brings back saved scenarios and bid results exactly as they were. Nothing is recalculated.")
    ws.import_panel(S, "home_upload")
with c3.container(border=True):
    st.subheader("Try a fictional example")
    st.caption("A sample office with a funded package and a full roadmap, ready to compare. Not a real client.")
    for key, text in (("munich", "Munich example (fictional)"), ("philadelphia", "Philadelphia example (fictional)")):
        if st.button(text, key=f"home_ex_{key}", width="stretch"):
            with st.spinner("Calculating the example ..."):
                ws.load_example(S, key)
            st.switch_page(sc.SAVED_PAGE)
if ws.unsaved_roadmap(S):
    st.warning("The roadmap you calculated is not saved. A new Roadmap or an example replaces it on the form.")

st.caption("Or go straight to a tool:")
l1, l2, l3 = st.columns(3)
l1.page_link(sc.ROADMAP_PAGE, label="Decarbonization Roadmap", icon="🌱")
l2.page_link(sc.SAVED_PAGE, label="Saved Scenarios", icon="🗂️")
l3.page_link(sc.PPA_PAGE, label="RE Procurement & Co-Benefits", icon="⚡")
st.caption("Your work stays in this browser session and is visible only to you. A refresh clears it, so download the "
           "decision record to keep it.")
