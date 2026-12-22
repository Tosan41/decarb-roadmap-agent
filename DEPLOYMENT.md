# Veridis Streamlit app — structure and deployment

One Streamlit URL, one workspace, four pages in the sidebar:

| Page | Direct link | File | Engine |
|---|---|---|---|
| Veridis Home (default) | `/` | `views/home.py` | `app_workspace_ui.py` |
| Decarbonization Roadmap | `/roadmap` | `views/decarb_roadmap.py` | `src/` |
| Saved Scenarios | `/saved-scenarios` | `views/saved_scenarios.py` | `src/decision_record.py` |
| RE Procurement & Co-Benefits | `/re-procurement` | `views/impact_ppa.py` | `src/impact_ppa/` (vendored) via `src/impact_ppa_ui.py` |

`app_decarb.py` is the entry point (Streamlit Community Cloud main file; locally
`streamlit run app_decarb.py`). It only sets up `st.navigation` and keeps each
page's inputs alive while the other page is open: pages register their widget
keys in `st.session_state["_persist_keys"]` and the router re-asserts them on
every run.

## The workspace

`app_workspace_ui.py` holds what the pages share. The selected scenario is the handoff in
`st.session_state["procurement_handoff"]`; the context bar at the top of every page (site,
market, scenario name and ID, funded or full-roadmap basis, forecast year) reads only that.

- **Home** starts a Roadmap, reopens a decision record, loads a fictional example (Munich or
  Philadelphia, calculated on the spot, flagged `example` in the record), or continues.
- **Saved Scenarios** compares two scenarios and opens either in its buyer comparison.
- **Saved bid results** show whether they belong to the selected scenario revision
  (`decision_record.comparison_status`).

One set of demand words is used on screen, in Excel, PDF, Markdown and the decision record
(`impact_ppa_ui.demand_chain`), in MWh/yr with the forecast year:

1. Forecast grid imports after on-site generation (original forecast; never overwritten)
2. Demand used in this comparison (differs only if overridden or an hourly profile is uploaded)
3. Confirmed existing procurement (term covers the forecast year, market matches), deducted
4. Remaining volume to procure = 2 less 3, not below 0. Bid coverage is measured against it
5. Unconfirmed applicable procurement, not deducted, and the remaining volume if it were confirmed

Results saved before this rule deducted unconfirmed positions too. They carry no
`demand_basis`, so `demand_basis()` recognises them: they reopen with their own figures,
labelled "basis including unconfirmed positions".

## How the Impact PPA code is brought in: vendored copy (option B)

The Impact PPA engine is copied into `src/impact_ppa/` by
`scripts/vendor_impact_ppa.py`, which rewrites its imports and data paths. Why
not the alternatives:

- **Git submodule (A)** or **pip install from GitHub (C)**: the
  `Tosan41/impact-ppa-agent` repo is private, so Community Cloud cannot fetch
  it without extra credential setup. Either way, its top-level package is
  also called `src` and would collide with this app's `src` package. Fixing
  that would mean restructuring the Impact PPA repo.
- **Vendored copy (B)**: needs no credentials, deploys as plain files, and
  pins an exact source commit (recorded in `src/impact_ppa/VENDORED.md`). The
  cost is a manual sync step, and the script makes that step one command.

To pick up changes from the Impact PPA repo:

```bash
.venv/bin/python scripts/vendor_impact_ppa.py ~/Projects/impact-ppa-agent/impact-ppa-agent
.venv/bin/python -m pytest tests/impact_ppa tests/test_impact_ppa_page.py -m "not integration"
```

Don't edit `src/impact_ppa/` or `tests/impact_ppa/` by hand, because the next
sync overwrites them. Page code lives in `views/impact_ppa.py`. Engine glue
lives in `src/impact_ppa_ui.py`, which calls the engine directly. The Impact
PPA FastAPI backend, HTML frontend and single-run CLI are not used here.

## Secrets

These are used only by the Impact PPA page's **Live public APIs** mode:

| Key | Without it |
|---|---|
| `CENSUS_API_KEY` | **Required for live mode.** The Census API rejects keyless calls and the analysis fails, which the original Impact PPA app does too. The page starts in Demo mode and shows a warning. |
| `EIA_API_KEY` | Optional. Without it, electricity rates fall back to 2023 state averages. |

During verification (December 2026), a live run with both keys got no EPA EJScreen
data, so the engine used its national-average EJ fallback. The PDF outputs flag
this. It is Impact PPA behaviour, unchanged here.

On Community Cloud, add them under App settings → Secrets (see
`.streamlit/secrets.toml.example`). Locally, use `.env` or
`.streamlit/secrets.toml`; both are git-ignored. **Demo data** mode needs no
keys and makes no network calls.

Runtime files the engine writes (API cache, logs, audit trail) go to
`data/impact_ppa/`, which is git-ignored. On Community Cloud they are
ephemeral.

## Tests

```bash
.venv/bin/python -m pytest -m "not integration"   # whole suite, no live API calls
```

## Decarb scenario → RE procurement handoff

The results page (step 4, Roadmap) has a **Use this scenario in RE Procurement** button
for the full roadmap, plus one inside the Funded Package panel when a budget is set.
`src/procurement_handoff.py` builds the record and stores it in
`st.session_state["procurement_handoff"]` (schema `veridis.procurement_handoff/1`).
The record holds:

- the scenario ID (`DS-` + content hash) and view
- sites, with location from `src/country.site_location` and grid region (EU: bidding
  zone; US: eGRID subregion)
- post-retrofit grid demand, on-site generation and net grid demand (kWh/yr). These come
  from re-running each building's measure sequence with exactly the scenario's measures.
- time resolution (`"annual"`), the measures and the analysis date

The RE Procurement page pre-fills the German pilot buyer from it. Every value can be
overridden. The scenario ID goes into the comparison dict, the Markdown report, the JSON
and the evidence-checklist CSV. An annual-only import leaves hourly matching open. A
representative profile or an uploaded 8,760-hour CSV can be chosen instead, and
representative profiles are labelled ESTIMATE.
