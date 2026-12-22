"""
Saved scenarios in the interface: saving from the Roadmap, the active scenario and saved
comparisons on the procurement page. The records themselves are in src/decision_record.py.

Saved scenarios live in the browser session (st.session_state), so each user sees only their
own and a refresh clears them. The downloaded decision record is the lasting copy.
"""

from __future__ import annotations

import re

import streamlit as st

from src import decision_record as dr
from src.procurement_handoff import HANDOFF_KEY

PPA_PAGE, ROADMAP_PAGE, SAVED_PAGE = "views/impact_ppa.py", "views/decarb_roadmap.py", "views/saved_scenarios.py"
_LIB, _RUN, _LINKED, _LIVE = "saved_scenarios", "roadmap_run", "roadmap_saved_ids", "ppa_roadmap_state"
DOWNLOAD = "⬇ Download decision record"


def library(S) -> dict:
    return S.setdefault(_LIB, {})


def file_name(*names: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", "-".join(names).lower()).strip("-")[:60]
    return f"veridis_decision_record_{slug or 'scenario'}.json"


# ---------------------------------------------------------------------------
# Roadmap page
# ---------------------------------------------------------------------------

def roadmap_calculated(S, portfolio) -> None:
    """Called after each calculation: remembers the inputs behind the roadmap on screen."""
    S[_RUN] = {"fingerprint": dr.fingerprint(portfolio), "form": dr.form_snapshot(S, S.get("_roadmap_form_keys", ()))}


def save_panel(S, rm, key: str) -> None:
    lib, run = library(S), S.get(_RUN) or {}
    views = ([dr.FUNDED] if rm.funded_package is not None else []) + [dr.FULL]
    with st.container(border=True):
        st.markdown("**Save this scenario**")
        origin = lib.get((S.get(_LINKED) or [None])[-1])
        c1, c2 = st.columns([3, 2])
        name = c1.text_input("Scenario name", key=f"{key}_name", max_chars=80,
                             placeholder=origin["name"] if origin else "e.g. Funded package 2027")
        view = c2.radio("Results to save", views, key=f"{key}_view", format_func=dr.VIEW_LABEL.get)
        note = st.text_area("Decision note (optional)", key=f"{key}_note", height=70, max_chars=2000)
        st.caption("Reusing a saved name adds a revision and keeps the earlier one. Saved scenarios stay in this "
                   "browser session only: download the decision record to keep them.")
        if st.button("Save scenario", key=f"{key}_btn", type="primary"):
            try:
                rec = _save(S, rm, view, name, note, run)
                S["_scenario_saved"] = rec["record_id"]
                select_saved(S, rec)
                st.rerun()                  # the context bar above names the saved scenario
            except dr.RecordError as exc:
                st.error(str(exc))
        rec = lib.get(S.get("_scenario_saved"))
        if rec:
            st.success(f"Saved “{dr.title(rec)}” ({dr.VIEW_LABEL[rec['view']].lower()}"
                       + (f", {rec['scenario_id']})." if rec["scenario_id"] else ")."))
            d1, d2 = st.columns(2)
            d1.download_button(DOWNLOAD, data=dr.dump([rec]), file_name=file_name(dr.title(rec)),
                               mime="application/json", key=f"{key}_dl", width="stretch")
            if d2.button("View saved scenarios", key=f"{key}_open", width="stretch"):
                st.switch_page(SAVED_PAGE)


def select_saved(S, rec: dict) -> None:
    """A scenario just saved: selected if nothing is, or if it is the selected one getting its name."""
    h = S.get(HANDOFF_KEY)
    if not rec["handoff"]:
        return
    if not h:
        open_in_ppa(S, rec)
    elif not h.get("saved_record_id") and h["scenario_id"] == rec["scenario_id"] \
            and h.get("roadmap_fingerprint") == rec["inputs"]["fingerprint"]:
        new = dr.active_handoff(rec)
        if S.get("ppa_de_import_seen") == import_id(h):       # same demand: keep the comparison on screen
            S["ppa_de_import_seen"] = import_id(new)
        S[HANDOFF_KEY] = new


def _save(S, rm, view, name, note="", run=None, example=False) -> dict:
    lib, run = library(S), run or S.get(_RUN) or {}
    same = [r for r in lib.values() if r["name"].casefold() == (name or "").strip().casefold()]
    prev = max(same, key=lambda r: r["revision"]) if same else None
    origin = lib.get((S.get(_LINKED) or [None])[-1])
    parent = ({"record_id": prev["record_id"], "name": dr.title(prev), "relation": "revision of"} if prev else
              {"record_id": origin["record_id"], "name": dr.title(origin), "relation": "saved after"} if origin else None)
    rec = dr.make_scenario(rm, view, name, run.get("form"), note, parent=parent,
                           lineage_id=prev["lineage_id"] if prev else None,
                           revision=dr.next_revision(lib, prev["lineage_id"]) if prev else 1, example=example)
    lib[rec["record_id"]] = rec
    S[_LINKED] = [*(S.get(_LINKED) or []), rec["record_id"]]
    return rec


def edit_in_roadmap(S, rec: dict) -> None:
    """Load a saved scenario's inputs into the Roadmap form. Nothing is calculated."""
    S["bld_pond"] = False               # records saved before this input existed do not carry it
    dr.restore_form(S, rec["inputs"]["form"], dr.ROADMAP_KEY)
    S["roadmap"], S["step"] = None, 0
    S[_RUN] = {"fingerprint": rec["inputs"]["fingerprint"], "form": rec["inputs"]["form"]}
    S[_LINKED] = [rec["record_id"]]
    S.pop("_scenario_saved", None)
    if (S.get(HANDOFF_KEY) or {}).get("saved_record_id") == rec["record_id"]:
        S[_LIVE] = live_state(S)


# ---------------------------------------------------------------------------
# Procurement page
# ---------------------------------------------------------------------------

def live_state(S):
    """Identifies the Roadmap as it stands now: its last calculation and the inputs on its form."""
    run = S.get(_RUN)
    if not run:
        return None
    return [run["fingerprint"], dr.form_hash(dr.form_snapshot(S, run["form"]))]


def import_id(h: dict) -> str:
    return "|".join(str(h.get(k) or "") for k in ("scenario_id", "saved_record_id", "roadmap_fingerprint"))


def scenario_name(h: dict) -> str:
    return h.get("scenario_name") or f"{dr.VIEW_LABEL.get(h['scenario_view'], '')}, not saved"


def _roadmap_changed(S, h: dict) -> bool:
    linked = not h.get("saved_record_id") or h["saved_record_id"] in (S.get(_LINKED) or [])
    was = S.get(_LIVE)
    return bool(linked and was and live_state(S) and live_state(S) != was)


def _use_updated(S, h: dict) -> None:
    from src.procurement_handoff import build_handoff
    S[HANDOFF_KEY] = live_handoff(S, build_handoff(S["roadmap"], h["scenario_view"]))


def _keep(S) -> None:
    S[_LIVE] = live_state(S)


def live_handoff(S, h: dict) -> dict:
    """The handoff of the Roadmap on screen, under its saved name if it has been saved."""
    fp = (S.get(_RUN) or {}).get("fingerprint")
    rec = next((r for r in reversed(list(library(S).values())) if fp and r["scenario_id"] == h["scenario_id"]
                and r["inputs"]["fingerprint"] == fp and r["record_id"] in (S.get(_LINKED) or [])), None)
    return dr.active_handoff(rec) if rec else {**h, "roadmap_fingerprint": fp}


def render_active(S, h: dict) -> tuple:
    """Notes about the selected scenario (the context bar names it): (Roadmap changed since it was
    linked?, slot of the 'earlier comparison' note, which a new run clears)."""
    earlier, slot = S.get("ppa_earlier"), st.empty()
    if earlier:
        slot.warning(f"**Earlier comparison set aside.** It was run for {_md(earlier)}. Run the comparison again for the "
                   "active scenario. Saved comparisons stay in Saved scenarios with their original inputs.")
    if not _roadmap_changed(S, h):
        return False, slot
    run = S[_RUN]
    recalculated = S.get("roadmap") is not None and run["fingerprint"] != h.get("roadmap_fingerprint") \
        and dr.form_hash(run["form"]) == dr.form_hash(dr.form_snapshot(S, run["form"]))
    st.warning("**The Roadmap has changed since this scenario was linked.** The demand and any comparison below still "
               "use the earlier version. " + ("Use the updated Roadmap, then run the comparison again."
               if recalculated else "Recalculate the Roadmap, then run the comparison again."))
    c1, c2 = st.columns(2)
    if recalculated and (h["scenario_view"] != dr.FUNDED or S["roadmap"].funded_package is not None):
        c1.button("Use the updated Roadmap", key="ppa_btn_use_updated", on_click=_use_updated, args=(S, h), width="stretch")
    if h.get("saved_record_id"):
        c2.button("Keep the saved scenario", key="ppa_btn_keep_saved", on_click=_keep, args=(S,), width="stretch")
    return True, slot


def import_started(S, had_results: bool, previous: str | None) -> None:
    """A different scenario became active on the procurement page."""
    if had_results and previous:
        S["ppa_earlier"] = previous
    S[_LIVE] = live_state(S)


def save_comparison_panel(S, h: dict | None, kind: str, runs: dict, stale: bool) -> None:
    state = S.get(f"ppa_{kind}_run_state") or {}
    src = next(iter(runs.values()))["comparison"].get("source_scenario")
    with st.container(border=True):
        st.markdown("**Save this comparison with its scenario**")
        reopened = S.get("ppa_reopened")
        if reopened and not stale:
            st.caption(f"Reopened as saved on {reopened[:16].replace('T', ' ')} UTC, with its original inputs and results.")
        if not h or not src or src["scenario_id"] != h["scenario_id"]:
            st.caption("Only a comparison on imported Roadmap demand can be saved with a scenario.")
            return
        if stale:
            st.caption("This comparison is not current. Run it again before saving.")
            return
        lib = library(S)
        rec = lib.get(h.get("saved_record_id"))
        c1, c2 = st.columns(2)
        name = None
        if rec is None:
            name = c1.text_input("Scenario name", key=f"ppa_{kind}_save_name", max_chars=80,
                                 help="This scenario is not saved yet. It is saved with the comparison.")
        else:
            c1.markdown(f"Scenario: **{_md(dr.title(rec))}**")
        note = c2.text_area("Decision note (optional)", key=f"ppa_{kind}_save_note", height=70, max_chars=2000)
        if st.button("Save comparison", key=f"ppa_btn_{kind}_save", type="primary"):
            try:
                if rec is None:
                    rm = S.get("roadmap")
                    if rm is None or (S.get(_RUN) or {}).get("fingerprint") != h.get("roadmap_fingerprint"):
                        raise dr.RecordError("The Roadmap behind this demand is no longer open. Save the scenario on the "
                                             "Roadmap page, open it here, and run the comparison again.")
                    rec = _save(S, rm, h["scenario_view"], name)
                    select_saved(S, rec)
                cmp_ = dr.make_comparison(rec, kind, runs, state["form"], state["scoring"], state["existing"], note)
                rec["comparisons"].append(cmp_)
                S["_comparison_saved"] = [rec["record_id"], cmp_["comparison_id"]]
                st.rerun()
            except dr.RecordError as exc:
                st.error(str(exc))
        saved = S.get("_comparison_saved")
        if saved and rec and saved[0] == rec["record_id"]:
            st.success(f"Saved with “{dr.title(rec)}”: {len(rec['comparisons'])} comparison(s).")
            st.download_button(DOWNLOAD, data=dr.dump([rec]), file_name=file_name(dr.title(rec)),
                               mime="application/json", key=f"ppa_{kind}_save_dl")


def open_in_ppa(S, rec: dict) -> None:
    h = dr.active_handoff(rec)
    if import_id(h) != import_id(S.get(HANDOFF_KEY) or {}):
        S.pop("ppa_reopened", None)
    S[HANDOFF_KEY] = h
    S[_LIVE] = live_state(S)


def reopen_comparison(S, rec: dict, c: dict) -> None:
    """Show a saved comparison again: its scenario, inputs and results, nothing recalculated."""
    if c["kind"] == "de":
        from src.output.de_procurement_exports import comparison_pdf, comparison_workbook
    else:
        from src.output.us_procurement_exports import comparison_pdf, comparison_workbook
    try:
        files = {k: (comparison_workbook(r), comparison_pdf(r)) for k, r in c["results"].items()}
    except Exception as exc:
        raise dr.RecordError(f"The saved comparison could not be read ({exc}).") from exc
    h = dr.active_handoff(rec)
    S["ppa_us_imp_mwh"] = c["demand"]["used_mwh"]     # results saved before this input existed lack it
    dr.restore_form(S, c["form"], dr.PPA_KEY)
    S[HANDOFF_KEY] = h
    S["ppa_de_import_seen"] = import_id(h)
    for k in ("ppa_de_results", "ppa_us_result", "ppa_earlier", "ppa_imp_market_widget"):
        S.pop(k, None)
    if c["kind"] == "de":
        S["ppa_de_results"], S["ppa_de_files"], S["ppa_tab"] = c["results"], files, "🇩🇪 German buyer comparison"
    else:
        (S["ppa_us_result"],), (S["ppa_us_files"],) = c["results"].values(), files.values()
        S["ppa_tab"] = "🇺🇸 US buyer comparison"
    S[f"ppa_{c['kind']}_run_state"] = {"form": c["form"], "scoring": c["scoring"], "existing": c["existing_procurement"]}
    S["_ppa_adopt_sig"], S["ppa_reopened"] = c["kind"], c["saved_at"]
    S[_LIVE] = live_state(S)


def _md(text: str) -> str:
    """User text inside Markdown."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>$~:])", r"\\\1", str(text))
