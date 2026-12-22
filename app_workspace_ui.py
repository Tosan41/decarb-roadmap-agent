"""
The workspace around the three tools: the context bar on every page, the worked examples,
and what a user can resume from the home screen.

The *selected scenario* is the procurement handoff in the session (HANDOFF_KEY), so the bar,
the home screen and the procurement page can never name different scenarios.
"""

from __future__ import annotations

from html import escape

import streamlit as st

import app_roadmap_form as form
import app_scenarios_ui as sc
from src import decision_record as dr
from src.models import Locale
from src.procurement_handoff import HANDOFF_KEY, build_handoff, buyer_route, handoff_title, market_text

ROUTE_NAME = {"de": "German buyer comparison", "us": "US buyer comparison", None: "procurement (choose a market)"}
EXAMPLE_LABEL = "FICTIONAL EXAMPLE"

# Each example is the form's sample building plus a gross budget, so it has both variants.
EXAMPLES = {
    "munich": {"name": "Munich office", "inputs": {
        "locale": Locale.DE.value, "tgt_budget": form.de_ui.BUDGET_LABELS_DE[1],
        "de_budget_mode": "set", "de_capital_budget": 50_000.0}},
    "philadelphia": {"name": "Philadelphia office", "inputs": {
        "locale": Locale.US.value, "us_budget_mode": "set", "us_capital_budget": 250_000.0}},
}


# ---------------------------------------------------------------------------
# Which scenario a page is about
# ---------------------------------------------------------------------------

def roadmap_handoff(S, rm, view: str) -> dict:
    """build_handoff, cached per view for the roadmap object in the session."""
    cache = S.setdefault("_handoff_cache", {})
    if view not in cache or cache[view][0] is not rm:
        cache[view] = (rm, build_handoff(rm, view))
    return cache[view][1]


def roadmap_on_screen(S) -> dict | None:
    """The handoff of the calculated roadmap (funded package if it has one), or None."""
    rm = S.get("roadmap")
    if rm is None:
        return None
    try:
        return sc.live_handoff(S, roadmap_handoff(S, rm, dr.FUNDED if rm.funded_package is not None else dr.FULL))
    except Exception:            # e.g. no site has the inputs a handoff needs
        return None


def current(S, page: str) -> tuple[dict | None, list[str]]:
    """(the scenario this page shows, notes about it)."""
    h, rm, run = S.get(HANDOFF_KEY), S.get("roadmap"), S.get(sc._RUN) or {}
    if page == "roadmap" and rm is not None:
        notes = []
        if run and dr.form_hash(run["form"]) != dr.form_hash(dr.form_snapshot(S, run["form"])):
            notes.append("The inputs have changed since this roadmap was calculated.")
        if h and run.get("fingerprint") and h.get("roadmap_fingerprint") == run["fingerprint"]:
            return h, notes
        live = roadmap_on_screen(S)
        if h:
            notes.append(f"Procurement still uses {sc.scenario_name(h)} ({h['scenario_id']}).")
        elif live and rm.funded_package is not None:
            notes.append("This roadmap also has a full-roadmap variant.")
        return live, notes
    if h:
        return h, (["The inputs on this page have not been calculated. The scenario above stays selected."]
                   if page == "roadmap" else [])
    if page == "procurement":
        return None, ["No scenario is selected, so buyer demand is entered by hand on this page."]
    live = roadmap_on_screen(S)
    return live, (["This is the roadmap you last calculated. It is not selected for procurement yet."] if live else
                  ["No scenario yet."])


_CSS = """<style>
.vrd-ctx { display:flex; flex-wrap:wrap; gap:8px 26px; background:#E8EDF2; border:1px solid #D6DBE0;
  border-left:3px solid #2A7F6F; border-radius:8px; padding:10px 16px; margin:0 0 6px; color:#1B2A4A;
  font-size:13px; line-height:1.4; }
.vrd-ctx div { min-width:0; overflow-wrap:anywhere; }
.vrd-ctx .k { display:block; font-size:11px; color:#5E6B7E; }
.vrd-ctx .v { font-weight:600; }
.vrd-ctx .s { display:block; font-size:12px; color:#3D4B63; }
.vrd-ctx .ex { flex-basis:100%; font-size:11.5px; font-weight:700; color:#6B4E00; }
.vrd-ctx .n { flex-basis:100%; font-size:12px; color:#3D4B63; }
/* metric labels carry the year and unit: wrap them, never cut them off */
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * { white-space:normal !important; overflow:visible !important; }
</style>"""


def context_html(h: dict | None, notes: list[str]) -> str:
    def item(k, v, sub=""):
        return (f'<div><span class="k">{k}</span><span class="v">{escape(str(v))}</span>'
                + (f'<span class="s">{escape(sub)}</span>' if sub else "") + "</div>")
    if h:
        label = h["scenario_label"].split(" — ", 1)
        name = h.get("scenario_name")
        body = (item("Site", handoff_title(h)) + item("Market", market_text(h))
                + item("Scenario", name or "Not saved", h["scenario_id"])
                + item("Basis", dr.VIEW_LABEL[h["scenario_view"]], label[1] if len(label) > 1 else "")
                + item("Forecast year", h["target_year"]))
        if h.get("example"):
            body = (f'<div class="ex">{EXAMPLE_LABEL}: sample building and inputs, not a real client</div>') + body
    else:
        body = "".join(item(k, "—") for k in ("Site", "Market", "Scenario", "Basis", "Forecast year"))
    return (_CSS + '<div class="vrd-ctx" role="region" aria-label="Current scenario">' + body
            + "".join(f'<div class="n">{escape(n)}</div>' for n in notes) + "</div>")


def context_bar(S, page: str) -> None:
    """The same strip at the top of every page."""
    h, notes = current(S, page)
    st.html(context_html(h, notes))
    if page == "procurement" and not h and (live := roadmap_on_screen(S)):
        st.button(f"Use the roadmap you calculated ({live['scenario_id']})", key="ppa_btn_use_live",
                  on_click=lambda: S.update({HANDOFF_KEY: live}))


# ---------------------------------------------------------------------------
# Starting work
# ---------------------------------------------------------------------------

def _reset_form(S, **inputs) -> None:
    for k, v in {**form.DEFAULTS, **inputs}.items():
        S[k] = v
    S.setdefault("_persist_keys", set()).update(form.DEFAULTS)
    S["_roadmap_form_keys"] = sorted(form.DEFAULTS)
    S[sc._LINKED] = []
    S.pop(sc._RUN, None)
    S.pop("_scenario_saved", None)


def start_roadmap(S, locale: str) -> None:
    _reset_form(S, locale=locale)


def roadmap_in_progress(S) -> bool:
    return S.get("roadmap") is not None or any(
        k in S and S[k] != v for k, v in form.DEFAULTS.items() if k != "show_help" and not k.startswith("_"))


def unsaved_roadmap(S) -> bool:
    fp = (S.get(sc._RUN) or {}).get("fingerprint")
    return S.get("roadmap") is not None and not any(
        r["inputs"]["fingerprint"] == fp for r in sc.library(S).values())


def load_example(S, key: str) -> list[dict]:
    """Calculate an example, save its funded and full-roadmap variants, and select the funded one."""
    from src.orchestrator import run_decarb_analysis
    ex = EXAMPLES[key]
    _reset_form(S, **ex["inputs"])
    portfolio = form.portfolio_from_state(S)
    rm = S["roadmap"] = run_decarb_analysis(portfolio)
    S["step"] = 3
    sc.roadmap_calculated(S, portfolio)
    fp, lib, recs = S[sc._RUN]["fingerprint"], sc.library(S), []
    for view in (dr.FUNDED, dr.FULL):
        rec = next((r for r in lib.values() if r.get("example") and r["view"] == view
                    and r["inputs"]["fingerprint"] == fp), None)
        if rec is None:
            rec = sc._save(S, rm, view, f"Example (fictional): {ex['name']}, {dr.VIEW_LABEL[view].lower()}", example=True)
        elif rec["record_id"] not in S[sc._LINKED]:
            S[sc._LINKED] = [*S[sc._LINKED], rec["record_id"]]
        recs.append(rec)
    S["saved_cmp_a"], S["saved_cmp_b"] = (r["record_id"] for r in recs)
    sc.open_in_ppa(S, recs[0])
    return recs


# ---------------------------------------------------------------------------
# Resuming work
# ---------------------------------------------------------------------------

def selected(S) -> dict | None:
    """The saved scenario that is selected, if the selection has been saved."""
    return sc.library(S).get((S.get(HANDOFF_KEY) or {}).get("saved_record_id"))


def import_panel(S, key: str) -> None:
    """Upload a decision record. The first usable scenario is selected if none is."""
    up = st.file_uploader("Reopen a decision record (.json)", type="json", key=key)
    if up is not None and S.get("_saved_upload_id") != up.file_id:
        S["_saved_upload_id"] = up.file_id
        lib = sc.library(S)
        try:
            recs, warns = dr.load(up.getvalue())
            S["_saved_said"], S["_saved_warn"] = dr.merge(lib, recs), warns
            usable = [lib[r["record_id"]] for r in recs if lib[r["record_id"]]["handoff"]]
            if usable and not S.get(HANDOFF_KEY):
                sc.open_in_ppa(S, max(usable, key=lambda r: (bool(r["comparisons"]), r["view"] == dr.FUNDED)))
        except dr.RecordError as exc:
            S["_saved_said"], S["_saved_warn"] = [], [str(exc)]
        st.rerun()                      # the context bar above was drawn before the file was read


def messages(S) -> None:
    for t in S.pop("_saved_said", []):
        st.success(t)
    for t in S.pop("_saved_warn", []):
        st.warning(t)


def act(S, fn, *args, page=None, done=None) -> None:
    """Run an action; show its error, or move on."""
    try:
        fn(*args)
    except dr.RecordError as exc:
        st.error(str(exc))
        return
    if done:
        S["_saved_said"] = [done]
    if page:
        st.switch_page(page)
    st.rerun()


_ICON = {"current": "✅", "revision": "⚠️", "other": "➖", "mismatch": "⛔"}


def comparison_row(S, rec: dict, c: dict, key: str) -> None:
    """One saved bid result: what it is, whether it belongs to the selected revision, reopen."""
    kind, text = dr.comparison_status(c, rec, selected(S))
    x, y = st.columns([4, 1], vertical_alignment="center")
    x.markdown(f"⚡ {sc._md(dr.comparison_label(c))}  \n{_ICON[kind]} {sc._md(text)}"
               + (f"  \nNote: {sc._md(c['decision_note'])}" if c["decision_note"] else ""))
    if y.button("Reopen result", key=f"{key}_{rec['record_id']}_{c['comparison_id']}", width="stretch"):
        act(S, sc.reopen_comparison, S, rec, c, page=sc.PPA_PAGE)


def open_label(rec: dict, what: str = "Open") -> str:
    return f"{what} in {ROUTE_NAME[buyer_route(rec['handoff'])]}" if rec["handoff"] else "No procurement handoff"
