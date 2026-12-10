"""Saved scenarios (page): reopen, compare two, duplicate, edit, and open in procurement."""
from __future__ import annotations

import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app_scenarios_ui as ui
from app_finance_ui import _table
from src import decision_record as dr

st.set_page_config(page_title="Veridis — Saved scenarios", page_icon="🗂️", layout="wide")
S = st.session_state
lib = ui.library(S)


def money(v, cur) -> str:
    return "N/A" if v is None else f"{'-' if round(v) < 0 else ''}{'€' if cur == 'EUR' else '$' if cur == 'USD' else cur + ' '}{abs(round(v)):,}"


def show(v, kind, cur) -> str:
    if v is None:
        return "N/A"
    if kind == "money":
        return money(v, cur)
    if kind == "years":
        return f"{v:.1f} yr"
    return f"{v:,.3f}" if kind == "mwh" else f"{v:,.1f}"


def label(rid) -> str:
    r = lib[rid]
    return f"{dr.title(r)} · {dr.VIEW_LABEL[r['view']]} · {r['site']}"


def act(fn, *args, page=None, done=None) -> None:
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


st.title("🗂️ Saved scenarios")
st.caption("Saved scenarios stay in this browser session and are visible only to you. Nothing is stored on the server. "
           "A refresh clears them, so download the decision record to keep your work.")

# ── Reopen / download ────────────────────────────────────────────────
c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
up = c1.file_uploader("Reopen a decision record (.json)", type="json", key="saved_upload")
if up is not None and S.get("_saved_upload_id") != up.file_id:
    S["_saved_upload_id"] = up.file_id
    try:
        recs, warns = dr.load(up.getvalue())
        S["_saved_said"], S["_saved_warn"] = dr.merge(lib, recs), warns
    except dr.RecordError as exc:
        S["_saved_said"], S["_saved_warn"] = [], [str(exc)]
for t in S.pop("_saved_said", []):
    st.success(t)
for t in S.pop("_saved_warn", []):
    st.warning(t)
if lib:
    c2.download_button("⬇ Download decision record (all scenarios)", data=dr.dump(lib.values()),
                       file_name=ui.file_name("all"), mime="application/json", key="saved_dl_all", width="stretch")
else:
    st.info("Nothing saved yet. Calculate a roadmap and choose **Save scenario**, or reopen a decision record above.")
    st.stop()

# ── Compare two ──────────────────────────────────────────────────────
ids = list(lib)
if len(ids) > 1:
    st.subheader("Compare two scenarios")
    for k, d in (("saved_cmp_a", ids[0]), ("saved_cmp_b", ids[1])):
        if S.get(k) not in lib:
            S[k] = d
    c1, c2 = st.columns(2)
    c1.selectbox("Scenario A", ids, key="saved_cmp_a", format_func=label)
    c2.selectbox("Scenario B", ids, key="saved_cmp_b", format_func=label)
    a, b = lib[S.saved_cmp_a], lib[S.saved_cmp_b]
    if a["record_id"] == b["record_id"]:
        st.caption("Choose two different scenarios.")
    else:
        ba, bb = a["basis"], b["basis"]
        _table([{"": t, "A": x, "B": y} for t, x, y in (
            ("Scenario", dr.title(a), dr.title(b)),
            ("Results shown", dr.VIEW_LABEL[a["view"]], dr.VIEW_LABEL[b["view"]]),
            ("Site", a["site"], b["site"]),
            ("Baseline → forecast year", f"{ba['base_year']} → {ba['target_year']}", f"{bb['base_year']} → {bb['target_year']}"),
            ("Currency", ba["currency"], bb["currency"]),
            ("Scenario ID", a["scenario_id"] or "none", b["scenario_id"] or "none"))], numeric=False)
        rows = []
        for r in dr.compare(a, b):
            d = r["delta"]
            diff = ("not comparable" if r["hidden"] else "N/A" if d is None else
                    ("+" if round(d, 3) > 0 else "") + show(d, r["kind"], bb["currency"]))
            rows.append({"": r["label"], "A": show(r["a"], r["kind"], ba["currency"]),
                         "B": show(r["b"], r["kind"], bb["currency"]), "Difference (B − A)": diff,
                         "Check": "; ".join(r["notes"])})
        if not any(r["Check"] for r in rows):
            rows = [{k: v for k, v in r.items() if k != "Check"} for r in rows]
        _table(rows)
        st.caption("Emissions are tCO₂e per year, Scope 1 + 2. Grid imports are the forecast MWh to procure after on-site "
                   "generation. A funded package and a full roadmap contain different measures, so they differ by design."
                   if a["view"] != b["view"] else
                   "Emissions are tCO₂e per year, Scope 1 + 2. Grid imports are the forecast MWh to procure after on-site generation.")
        if ba["measure_scope"] != bb["measure_scope"]:
            st.caption("The two scenarios consider different measures (cost tier, renewables or electrification).")
        if a["versions"]["app_commit"] != b["versions"]["app_commit"]:
            st.caption(f"Saved by different app versions: A {a['versions']['app_commit']}, B {b['versions']['app_commit']}.")
        with st.expander("Material assumptions"):
            xa, xb = ({x["item"]: x["value"] for x in r["assumptions"]} for r in (a, b))
            _table([{"Assumption": k, "A": xa.get(k, "not in this scenario"), "B": xb.get(k, "not in this scenario"),
                     "": "" if xa.get(k) == xb.get(k) else "differs"} for k in dict.fromkeys([*xa, *xb])], numeric=False)

# ── Each scenario ────────────────────────────────────────────────────
st.subheader("Scenarios")
for rid in ids:
    r = lib[rid]
    cur = r["basis"]["currency"]
    with st.container(border=True):
        st.markdown(f"**{ui._md(dr.title(r))}** · {dr.VIEW_LABEL[r['view']]} · {ui._md(r['site'])}")
        p = r.get("parent")
        st.caption(f"{r['scenario_id'] or 'no procurement ID'} · saved {r['saved_at'][:16].replace('T', ' ')} UTC · "
                   f"app version {r['versions']['app_commit']}" + (f" · {p['relation']} {ui._md(p['name'])}" if p else ""))
        res = r["results"]
        for col, (key, lab, kind) in zip(st.columns(5), [m for m in dr.METRICS if m[0] in (
                "gross", "net", "annual", "reduction_t", "grid_mwh")]):
            col.metric(lab.split(" (")[0].replace(" if incentives are realised", ""), show(res.get(key), kind, cur))
        b = st.columns(5)
        if b[0].button("Open in procurement", key=f"sv_ppa_{rid}", width="stretch", disabled=not r["handoff"],
                       help=r.get("handoff_unavailable") or None):
            act(ui.open_in_ppa, S, r, page=ui.PPA_PAGE)
        if b[1].button("Duplicate", key=f"sv_dup_{rid}", width="stretch"):
            def _dup():
                n = dr.duplicate(r)
                lib[n["record_id"]] = n
            act(_dup, done=f"Duplicated “{dr.title(r)}”.")
        if b[2].button("Edit in Roadmap", key=f"sv_edit_{rid}", width="stretch",
                       help="Loads the saved inputs. The saved results stay as they are; saving again adds a new record."):
            act(ui.edit_in_roadmap, S, r, page=ui.ROADMAP_PAGE)
        if b[3].button("Recalculate", key=f"sv_re_{rid}", width="stretch",
                       help="Runs today's model on the saved inputs and saves the result as a new revision."):
            def _re():
                try:
                    with st.spinner("Recalculating ..."):
                        n = dr.recalculate(r, lib)
                except dr.RecordError:
                    raise
                except Exception as exc:
                    raise dr.RecordError(f"The calculation failed: {exc}") from exc
                lib[n["record_id"]] = n
            act(_re, done=f"Recalculated “{dr.title(r)}” as a new revision. The original is unchanged.")
        b[4].download_button(ui.DOWNLOAD, data=dr.dump([r]), file_name=ui.file_name(dr.title(r)),
                             mime="application/json", key=f"sv_dl_{rid}", width="stretch")

        for c in r["comparisons"]:
            x, y = st.columns([4, 1], vertical_alignment="center")
            x.markdown(f"⚡ {ui._md(dr.comparison_label(c))}" + (f"  \nNote: {ui._md(c['decision_note'])}" if c["decision_note"] else ""))
            if y.button("Open comparison", key=f"sv_cmp_{rid}_{c['comparison_id']}", width="stretch"):
                act(ui.reopen_comparison, S, r, c, page=ui.PPA_PAGE)

        with st.expander("Saved results and assumptions"):
            st.caption("As calculated when saved. Nothing here is recalculated.")
            _table([{"Result": lab, "Value": show(res.get(k), kind, cur)} for k, lab, kind in dr.METRICS]
                   + [{"Result": "Baseline emissions (tCO₂e/yr)", "Value": f"{res['baseline_t']:,.1f}"},
                      {"Result": "Measures", "Value": str(res["measure_count"])}])
            st.dataframe([{"Measure": f"{m['id']} {m['name']}", "Building": m["building"], "Year": m["year"],
                           f"Gross capex ({cur})": round(m["gross"]), f"Net capex ({cur})": round(m["net"]),
                           "tCO₂e/yr": round(m["co2_t"], 2)} for m in r["measures"]], width="stretch", hide_index=True)
            _table([{"Assumption": x["item"], "Value": x["value"], "Status": x["status"], "Source": x["source"]}
                    for x in r["assumptions"]], numeric=False)
        note = st.text_area("Decision note", value=r["decision_note"], key=f"sv_note_{rid}", height=70, max_chars=2000)
        if note.strip() != r["decision_note"]:
            r["decision_note"] = note.strip()
        if st.button("Remove from this session", key=f"sv_rm_{rid}", type="tertiary"):
            del lib[rid]
            st.rerun()
