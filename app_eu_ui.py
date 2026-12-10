"""
Streamlit UI for the European workflow outside Germany (engineering screening), plus
the country selector and coverage panels shared by every workflow.

Germany keeps its own form (app_de_ui.py). For any other European country the form
asks only for what the measure models need and takes tariffs, emission factors,
installed costs, PV / solar-thermal yields and heat-pump SCOP from the user, each
with its source. German grants, heat planning, benchmarks and defaults are never shown
or applied. Widget keys are prefixed "eu_".
"""

from __future__ import annotations

from datetime import date
from html import escape

import streamlit as st

from src.country import (
    ASSESSMENT_LABELS, ASSESSMENTS, EUROPEAN_COUNTRIES, FULL, MISSING, NOT_ASSESSED,
    FxRate, country, country_coverage,
)
from src.de.models import AutomationClass, GermanBuilding, HeatingSystem
from src.local_inputs import LocalInputs, Sourced
from src.models import BudgetTier

COUNTRY_LABELS = [f"{c.name} ({c.code})" for c in EUROPEAN_COUNTRIES]   # Germany first
_CODE_OF = {lbl: c.code for lbl, c in zip(COUNTRY_LABELS, EUROPEAN_COUNTRIES)}
NO_DEFAULT = "None — each row's country (blank rows = Germany)"
DEFAULT_LABELS = [NO_DEFAULT] + COUNTRY_LABELS

FUEL_CARRIER = {HeatingSystem.GAS_BOILER: "natural_gas", HeatingSystem.GAS_CONDENSING: "natural_gas",
                HeatingSystem.OIL_BOILER: "heating_oil", HeatingSystem.LPG_BOILER: "lpg",
                HeatingSystem.WOOD_PELLETS: "wood_pellets",
                HeatingSystem.DISTRICT_HEATING: "district_heating"}

# Neutral defaults: building facts only. No tariff, factor, yield, SCOP or cost is
# pre-filled — those must come from the user with a source.
EU_DEFAULTS: dict = {
    "eu_country": COUNTRY_LABELS[0],
    "eu_default_country": NO_DEFAULT,
    "eu_name": "", "eu_type": None, "eu_region": "", "eu_municipality": "", "eu_postcode": "",
    "eu_market": "", "eu_currency": "",
    "eu_area": 1_000, "eu_floors": 3, "eu_year": 1990,
    "eu_elec_kwh": 0, "eu_heat": HeatingSystem.GAS_BOILER.value, "eu_fuel_kwh": 0,
    "eu_heat_cat": "Gas/oil boiler (Gaskessel/Ölkessel)", "eu_boiler": HeatingSystem.GAS_BOILER.value,
    "eu_main_fuel": "Natural gas", "eu_cooling_sys": "None",
    "eu_elec_rate": None, "eu_fuel_rate": None, "eu_dh_rate": None, "eu_export_tariff": None,
    "eu_tariff_source": "",
    "eu_ef_elec": None, "eu_ef_fuel": None, "eu_dh_ef": None, "eu_ef_source": "",
    "eu_pv_yield": None, "eu_pv_yield_source": "",
    "eu_solar_yield": None, "eu_solar_yield_source": "",
    "eu_scop": None, "eu_scop_source": "",
    "eu_carbon_price": None, "eu_carbon_price_source": "",
    "eu_costs_text": "", "eu_cost_source": "",
    "eu_fx_rate": None, "eu_fx_basis": "", "eu_fx_date": None,
    "eu_flow_temp": 70, "eu_boiler_age": 20, "eu_hydraulic": False, "eu_facade": False,
    "eu_windows": "Double glazing", "eu_roof": False, "eu_basement": True,
    "eu_vent": "None (window ventilation)", "eu_cooling_age": 15,
    "eu_led": False, "eu_automation": AutomationClass.D.value, "eu_pv": False, "eu_solar": False,
    "eu_dh_avail": False,
}


# ---------------------------------------------------------------------------
# Country selection
# ---------------------------------------------------------------------------

def selected_country(S) -> str:
    return _CODE_OF.get(S.get("eu_country"), "DE")


def default_country_code(S):
    lbl = S.get("eu_default_country", NO_DEFAULT)
    return None if lbl == NO_DEFAULT else _CODE_OF.get(lbl)


def is_screening_single(S, portfolio_mode: bool) -> bool:
    return not portfolio_mode and selected_country(S) != "DE"


def render_country_select(S, fh) -> None:
    st.selectbox("Site country", COUNTRY_LABELS, key="eu_country")
    code = selected_country(S)
    fh("Germany runs the fully localised German workflow. Other countries run engineering "
       "screening with your own tariffs, emission factors and installed costs. Country, "
       "municipality, currency and interface language (English) are separate settings.")
    st.markdown(country_coverage_html(code), unsafe_allow_html=True)


def render_default_country(S, fh) -> None:
    st.selectbox("Portfolio default country", DEFAULT_LABELS, key="eu_default_country")
    fh("Applies only to rows with a blank country column. Rows with a country keep it. "
       "Re-upload the file after changing this.")


# ---------------------------------------------------------------------------
# Coverage panels (all workflows)
# ---------------------------------------------------------------------------

_LEVEL_STYLE = {FULL: ("#2E7D5B", "✓"), "screening": ("#8C6D1F", "◐"),
                "site-supplied": ("#4F6D8F", "✎"), MISSING: ("#B23B3B", "!"),
                NOT_ASSESSED: ("#888888", "–")}


def _chip(level: str, text: str) -> str:
    col, sym = _LEVEL_STYLE.get(level, ("#888", "?"))
    return (f'<span style="display:inline-block;margin:2px 6px 2px 0;padding:2px 8px;'
            f'border-radius:10px;border:1px solid {col};color:{col};font-size:0.82em">'
            f'{sym} {escape(text)}</span>')


def country_coverage_html(code: str) -> str:
    cov = country_coverage(code)
    prof = country(code)
    chips = "".join(_chip(cov[a].level, f"{ASSESSMENT_LABELS[a]}: {cov[a].level}") for a in ASSESSMENTS)
    gaps = [cov[a].text for a in ASSESSMENTS if cov[a].level == NOT_ASSESSED]
    return (f'<div class="vrd-col-note"><b>Coverage — {escape(prof.name)}</b><br>{chips}'
            + (f'<br><span style="font-size:0.85em">{escape(" · ".join(gaps))}</span>' if gaps else "")
            + "</div>")


def coverage_panel_html(rm) -> str:
    """Per-site coverage and the rollup statement — from the saved scenario record."""
    from src.scenario import coverage_rows, scenario_record
    rec = scenario_record(rm)
    rows = coverage_rows(rec)
    head = "".join(f"<th>{escape(h)}</th>" for h in rows[0])
    body = ""
    for r in rows[1:]:
        cells = []
        for i, v in enumerate(r):
            cells.append(f"<td>{_chip(v, v) if 5 <= i <= 9 else escape(str(v))}</td>")
        body += "<tr>" + "".join(cells) + "</tr>"
    s = rec["rollup"]
    tone = "vrd-gap-met" if s.get("complete") else "vrd-gap-close"
    fx = "".join(f"<br>Exchange rate: 1 {escape(f['currency'])} = {f['rate']:g} {escape(f['reporting'])} "
                 f"({escape(f['basis'])}, {escape(f['as_of'])})" for f in rec["exchange_rates"])
    return (f'<div class="{tone}"><b>Country and assessment coverage.</b> {escape(s.get("text", ""))}{fx}</div>'
            f'<div style="overflow-x:auto"><table class="vrd-table" style="font-size:0.85em">'
            f"<tr>{head}</tr>{body}</table></div>")


def screening_site_html(bd: dict, money) -> str:
    """Roadmap/baseline panel for a site outside Germany: what was screened, what is missing."""
    cov = bd["coverage"]
    prof = country(bd["country"])
    chips = "".join(_chip(v.level, f"{ASSESSMENT_LABELS[k]}: {v.level}") for k, v in cov.assessments.items())
    so = bd.get("screening_only", [])
    ns = bd.get("not_screened", [])
    parts = [f'<div class="vrd-col-note"><b>{escape(prof.name)} — engineering screening · '
             f'{escape(bd["building"])}</b><br>{chips}<br>'
             "Funding not assessed. Local regulatory checks not assessed. Benchmarks not assessed."]
    if bd.get("fx_note"):
        parts.append(f"<br>Currency: {escape(bd['fx_note'])}")
    if so:
        parts.append("<br><b>Screening only</b> (no installed cost — energy/CO₂ applied alone to the "
                     "baseline, outside all totals): " + ", ".join(
                         f"{escape(m['id'])} {escape(m['name'])} {m['co2_t']:.1f} t/yr" for m in so))
    if ns:
        parts.append("<br><b>Not screened — missing input:</b> " + "; ".join(
            f"{escape(m['id'])} {escape(m['name'])}: {escape(', '.join(m['missing']))}" for m in ns))
    if bd.get("local_inputs"):
        parts.append("<br><b>Site-supplied inputs:</b> " + "; ".join(
            f"{escape(i['input'])} = {i['value']:g} ({escape(i['source'])})" for i in bd["local_inputs"][:12])
            + (f" … and {len(bd['local_inputs']) - 12} more (workbook 'Coverage & Location')"
               if len(bd["local_inputs"]) > 12 else ""))
    for a in bd.get("assumptions", []):
        parts.append(f"<br><i>Assumption:</i> {escape(a)}")
    return "".join(parts) + "</div>"


def incentive_note(rm, lp) -> str:
    """Incentives subtitle: German grants are named only where German sites are present."""
    if not lp.is_de:
        return lp.incentive_note
    de = [b for b in rm.portfolio.buildings if b.is_germany]
    if len(de) == len(rm.portfolio.buildings):
        return lp.incentive_note
    if not de:
        return "Funding not assessed"
    return "BEG/iSFP at German sites · Funding not assessed elsewhere"


def excluded_sites_html(rm) -> str:
    ex = (rm.locale_details or {}).get("excluded_sites", [])
    if not ex:
        return ""
    return ('<div class="vrd-gap-close"><b>Left out of portfolio totals — baseline cannot be '
            "calculated:</b><br>" + "<br>".join(
                f"{escape(d['building'])} ({escape(d['country'])}): missing "
                + escape("; ".join(d["coverage"].missing_inputs)) for d in ex) + "</div>")


# ---------------------------------------------------------------------------
# Screening form (single site outside Germany)
# ---------------------------------------------------------------------------

def render_screening_form(S, section, fh) -> None:
    from app_de_ui import TYPE_LABELS, VENT_LABELS, WINDOW_LABELS, AUTOMATION_LABELS
    code = selected_country(S)
    prof = country(code)
    if S.get("eu_type") not in TYPE_LABELS:
        S["eu_type"] = TYPE_LABELS[0]
    if not S.get("eu_currency"):
        S["eu_currency"] = prof.currency
    if S.get("_eu_last_country") != code:     # market default follows the country
        S["_eu_last_country"] = code
        S["eu_market"] = prof.electricity_market or ""
        S["eu_currency"] = prof.currency

    c1, c2 = st.columns(2)
    with c1:
        st.text_input("Site name *", key="eu_name")
        st.selectbox("Building type *", TYPE_LABELS, key="eu_type")
        st.text_input("Municipality", key="eu_municipality")
        st.text_input("Region", key="eu_region")
    with c2:
        st.text_input("Postcode *", key="eu_postcode")
        st.text_input("Electricity market / bidding zone", key="eu_market")
        fh(prof.market_note + ". Used for the PPA handoff (buyer load location).")
        st.text_input("Site currency (ISO 4217)", key="eu_currency", max_chars=3)
        fh("Results are reported in EUR. Another currency needs an exchange-rate basis below.")

    c3, c4, c5 = st.columns(3)
    with c3:
        st.number_input("Net floor area (m²) *", min_value=50, max_value=500_000, step=50, key="eu_area")
    with c4:
        st.number_input("Storeys", min_value=1, max_value=60, step=1, key="eu_floors")
    with c5:
        st.number_input("Year built", min_value=1850, max_value=2026, step=1, key="eu_year")

    cur = (S.get("eu_currency") or "EUR").upper()
    if cur != "EUR":
        section(f"Exchange-rate basis ({cur} → EUR) *")
        x1, x2, x3 = st.columns(3)
        with x1:
            st.number_input(f"1 {cur} = … EUR", min_value=0.0, step=0.0001, format="%.4f", key="eu_fx_rate")
        with x2:
            st.text_input("Basis", key="eu_fx_basis", placeholder="e.g. ECB euro reference rate")
        with x3:
            st.date_input("Rate date", key="eu_fx_date", value=None, format="DD.MM.YYYY")

    section("Annual energy (final energy, kWh)")
    e1, e2 = st.columns(2)
    with e1:
        st.number_input("Electricity (kWh/yr) *", min_value=0, step=1_000, key="eu_elec_kwh")
        from app_de_ui import fuel_kwh_label, render_heating_select
        heat = render_heating_select(S, "eu", fh)
        if heat != HeatingSystem.HEAT_PUMP:
            st.number_input(fuel_kwh_label(heat), min_value=0, step=1_000, key="eu_fuel_kwh")
            if heat == HeatingSystem.ELECTRIC_RESISTANCE:
                fh("Heating + hot-water electricity; part of the electricity total above.")
    with e2:
        st.checkbox("District heating connection available", key="eu_dh_avail")
        fh("Engineering option only — local heat planning is not assessed.")

    section(f"Tariffs and emission factors (site-supplied, {cur})")
    fh("No defaults: a carrier without a tariff and factor cannot be calculated. Give the source "
       "for each group (supplier invoice, national factor database, …).")
    t1, t2, t3 = st.columns(3)
    with t1:
        st.number_input(f"Electricity tariff ({cur}/kWh)", min_value=0.0, step=0.01, format="%.3f",
                        key="eu_elec_rate")
        if heat not in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                        HeatingSystem.ELECTRIC_RESISTANCE):
            st.number_input(f"Fuel tariff ({cur}/kWh)", min_value=0.0, step=0.005, format="%.3f",
                            key="eu_fuel_rate")
        if heat == HeatingSystem.DISTRICT_HEATING or S.get("eu_dh_avail"):
            st.number_input(f"District heat tariff ({cur}/kWh)", min_value=0.0, step=0.005,
                            format="%.3f", key="eu_dh_rate")
        st.number_input(f"PV export tariff ({cur}/kWh, optional)", min_value=0.0, step=0.005,
                        format="%.3f", key="eu_export_tariff")
        st.text_input("Tariff source *", key="eu_tariff_source")
    with t2:
        st.number_input("Electricity factor (kg CO₂/kWh)", min_value=0.0, max_value=2.0, step=0.01,
                        format="%.3f", key="eu_ef_elec")
        if heat not in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                        HeatingSystem.ELECTRIC_RESISTANCE):
            st.number_input("Fuel factor (kg CO₂/kWh)", min_value=0.0, max_value=2.0, step=0.01,
                            format="%.3f", key="eu_ef_fuel")
        if heat == HeatingSystem.DISTRICT_HEATING or S.get("eu_dh_avail"):
            st.number_input("District heat factor (kg CO₂/kWh)", min_value=0.0, max_value=2.0,
                            step=0.01, format="%.3f", key="eu_dh_ef")
        st.text_input("Emission factor source *", key="eu_ef_source")
    with t3:
        st.number_input(f"Carbon price ({cur}/t, optional)", min_value=0.0, step=1.0,
                        key="eu_carbon_price")
        st.text_input("Carbon price source", key="eu_carbon_price_source")
        fh("Applied flat to fossil heating fuels if given; otherwise no carbon cost is modelled. "
           "Leave it blank if the tariffs already include a carbon charge.")

    section("Measure model inputs (site-supplied)")
    m1, m2, m3 = st.columns(3)
    with m1:
        st.number_input("PV specific yield (kWh/kWp·a)", min_value=0.0, step=10.0,
                        key="eu_pv_yield")
        st.text_input("PV yield source", key="eu_pv_yield_source", placeholder="e.g. PVGIS run")
    with m2:
        st.number_input("Solar thermal yield (kWh/m²·a)", min_value=0.0, step=10.0,
                        key="eu_solar_yield")
        st.text_input("Solar thermal source", key="eu_solar_yield_source")
    with m3:
        st.number_input("Heat pump SCOP", min_value=0.0, max_value=8.0, step=0.1,
                        key="eu_scop")
        st.text_input("SCOP source", key="eu_scop_source", placeholder="e.g. manufacturer data")
    fh("Measures whose model needs a missing value are not screened; the missing input is listed.")

    section(f"Installed costs (site-supplied, {cur})")
    st.text_area("One per line or separated by ';' — MEASURE=AMOUNT (e.g. L01=42000)",
                 key="eu_costs_text", height=90)
    st.text_input("Cost source *", key="eu_cost_source", placeholder="e.g. contractor quote Q-1234")
    fh("A measure without a cost is screened for energy and CO₂ only and kept out of all "
       "financial totals. Measure IDs: H01–H09, E01–E06, L01–L03, V01–V03, W01–W03, A01–A03, "
       "K01–K02, R01–R04, S01–S02, F01.")

    section("Systems & building condition")
    s1, s2, s3 = st.columns(3)
    with s1:
        st.number_input("Design flow temperature (°C)", min_value=30, max_value=90, step=5, key="eu_flow_temp")
        st.number_input("Boiler age (years)", min_value=0, max_value=60, step=1, key="eu_boiler_age")
        st.checkbox("Hydraulic balancing done", key="eu_hydraulic")
    with s2:
        st.selectbox("Windows", list(WINDOW_LABELS), key="eu_windows")
        st.checkbox("Facade insulated", key="eu_facade")
        st.checkbox("Roof / top-floor ceiling insulated", key="eu_roof")
        st.checkbox("Unheated basement below ground floor", key="eu_basement")
    with s3:
        st.selectbox("Ventilation", VENT_LABELS, key="eu_vent")
        st.selectbox("Building automation (EN 15232)", AUTOMATION_LABELS, key="eu_automation")
        from app_de_ui import _TYPE_OF, render_cooling_select
        render_cooling_select(S, "eu", _TYPE_OF.get(S.get("eu_type")), fh)
    u1, u2, u3 = st.columns(3)
    with u1:
        st.checkbox("LED lighting throughout", key="eu_led")
    with u2:
        st.checkbox("Existing rooftop PV", key="eu_pv")
    with u3:
        st.checkbox("Existing solar thermal", key="eu_solar")


def parse_costs(text: str) -> tuple[dict[str, float], list[str]]:
    out, errs = {}, []
    for part in (text or "").replace("\n", ";").replace("|", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            errs.append(f"Installed costs: '{part}' — use MEASURE=AMOUNT")
            continue
        k, v = (x.strip() for x in part.split("=", 1))
        try:
            out[k.upper().removeprefix("ECM-DE-")] = float(v.replace(",", ""))
        except ValueError:
            errs.append(f"Installed costs: '{v}' is not a number ({k})")
    return out, errs


def _sourced(S, key, src_key, label, errs) -> Sourced | None:
    v = S.get(key)
    if v is None:
        return None
    src = (S.get(src_key) or "").strip()
    if not src:
        errs.append(f"{label}: a source is required.")
        return None
    return Sourced(float(v), src)


def local_inputs_from_state(S, errs: list[str]) -> LocalInputs:
    from app_de_ui import heating_from_state
    heat = heating_from_state(S, "eu")
    li = LocalInputs()
    fuel = FUEL_CARRIER.get(heat)
    for carrier, key in (("electricity", "eu_elec_rate"),
                         (fuel if fuel != "district_heating" else None, "eu_fuel_rate"),
                         ("district_heating", "eu_dh_rate")):
        if carrier:
            s = _sourced(S, key, "eu_tariff_source", "Tariff", errs)
            if s:
                li.tariffs[carrier] = s
    for carrier, key in (("electricity", "eu_ef_elec"),
                         (fuel if fuel != "district_heating" else None, "eu_ef_fuel"),
                         ("district_heating", "eu_dh_ef")):
        if carrier:
            s = _sourced(S, key, "eu_ef_source", "Emission factor", errs)
            if s:
                li.emission_factors[carrier] = s
    li.export_tariff = _sourced(S, "eu_export_tariff", "eu_tariff_source", "Export tariff", errs)
    li.carbon_price = _sourced(S, "eu_carbon_price", "eu_carbon_price_source", "Carbon price", errs)
    li.pv_yield_kwh_per_kwp = _sourced(S, "eu_pv_yield", "eu_pv_yield_source", "PV yield", errs)
    li.solar_thermal_yield_kwh_per_m2 = _sourced(S, "eu_solar_yield", "eu_solar_yield_source",
                                                 "Solar thermal yield", errs)
    li.heat_pump_scop = _sourced(S, "eu_scop", "eu_scop_source", "Heat pump SCOP", errs)
    costs, cerr = parse_costs(S.get("eu_costs_text", ""))
    errs.extend(cerr)
    if costs:
        src = (S.get("eu_cost_source") or "").strip()
        if not src:
            errs.append("Installed costs: a cost source is required.")
        else:
            li.installed_costs = {k: Sourced(v, src) for k, v in costs.items()}
    return li


def fx_rates_from_state(S) -> list[FxRate]:
    cur = (S.get("eu_currency") or "EUR").upper()
    if cur == "EUR" or not S.get("eu_fx_rate"):
        return []
    return [FxRate(cur, float(S["eu_fx_rate"]), (S.get("eu_fx_basis") or "").strip(),
                   S.get("eu_fx_date") or date.today())]


def validate(S) -> list[str]:
    errs = []
    if not (S.get("eu_name") or "").strip():
        errs.append("Site name is required.")
    if not (S.get("eu_postcode") or "").strip():
        errs.append("Postcode is required.")
    if (S.get("eu_elec_kwh") or 0) <= 0:
        errs.append("Annual electricity must be greater than 0.")
    from app_de_ui import heating_energy_errors, heating_from_state
    errs += heating_energy_errors(heating_from_state(S, "eu"), S.get("eu_elec_kwh"),
                                  S.get("eu_fuel_kwh"))
    cur = (S.get("eu_currency") or "").strip().upper()
    if len(cur) != 3 or not cur.isalpha():
        errs.append("Site currency must be an ISO 4217 code (e.g. EUR, PLN, GBP).")
    elif cur != "EUR" and not (S.get("eu_fx_rate") and (S.get("eu_fx_basis") or "").strip()
                               and S.get("eu_fx_date")):
        errs.append(f"Financial results are reported in EUR: give the {cur}→EUR exchange rate, "
                    "its basis and its date.")
    local_inputs_from_state(S, errs)
    return errs


def build_screening_building(S, budget_tier: BudgetTier) -> GermanBuilding:
    from app_de_ui import (_TYPE_OF, VENT_LABELS, WINDOW_LABELS, cooling_code, heating_details,
                           heating_from_state)
    errs: list[str] = []
    li = local_inputs_from_state(S, errs)
    if errs:
        raise ValueError("; ".join(errs))
    heat = heating_from_state(S, "eu")
    vent = S.get("eu_vent", VENT_LABELS[0])
    return GermanBuilding(
        name=S["eu_name"].strip(), building_type=_TYPE_OF[S["eu_type"]],
        plz=S["eu_postcode"].strip(), city=S.get("eu_municipality", ""), din_zone=None,
        area_m2=float(S["eu_area"]), num_floors=int(S["eu_floors"]), year_built=int(S["eu_year"]),
        electricity_kwh=float(S["eu_elec_kwh"]), heating_system=heat,
        heating_fuel_kwh=0.0 if heat == HeatingSystem.HEAT_PUMP else float(S["eu_fuel_kwh"]),
        district_heating_available=bool(S.get("eu_dh_avail")),
        flow_temp_c=int(S["eu_flow_temp"]), boiler_age_years=int(S["eu_boiler_age"]),
        hydraulic_balancing_done=bool(S.get("eu_hydraulic")),
        facade_insulated=bool(S.get("eu_facade")), window_type=WINDOW_LABELS[S["eu_windows"]],
        roof_insulated=bool(S.get("eu_roof")), has_unheated_basement=bool(S.get("eu_basement")),
        has_mechanical_ventilation=vent != VENT_LABELS[0], ventilation_heat_recovery=vent == VENT_LABELS[2],
        cooling_system=cooling_code(S, "eu"), cooling_system_age_years=int(S.get("eu_cooling_age") or 0),
        **heating_details(S, "eu"), lighting_led=bool(S.get("eu_led")),
        automation_class=AutomationClass(S["eu_automation"]), has_pv=bool(S.get("eu_pv")),
        has_solar_thermal=bool(S.get("eu_solar")), heat_pump_efficiency_bonus=False,
        budget_tier=budget_tier,
        country=selected_country(S), currency=(S.get("eu_currency") or "EUR").upper(),
        municipality=S.get("eu_municipality", ""), region=S.get("eu_region", ""),
        electricity_market=(S.get("eu_market") or "").strip() or None, local_inputs=li,
    )
