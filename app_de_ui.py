"""
Streamlit UI for the EU-Germany locale: building form, Wärmeplan check,
baseline benchmark, and the GEG/Wärmeplan results panel.

Imported by app_decarb.py; widget keys are prefixed "de_" and seeded from
DE_DEFAULTS through the app's session-state defaults.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from src.de.climate import plz_to_din_zone, zone_label
from src.de.constants import (
    BUILDING_TYPE_DE, DEFAULT_RATES_EUR, EPC_BANDS, EPC_NONRESIDENTIAL_NOTE,
)
from src.de.models import (COOLING_SYSTEMS, AutomationClass, EpcEvidence, GermanBuilding,
                           HeatingSystem, WaermeplanPathway, cooling_present)
from src.de.portfolio_csv import OPTIONAL, REQUIRED, parse_german_portfolio_csv
from src.de.regulatory import NO_PV_EXPLAINER, REGULATORY_RULES, epc_after_lines
from src.de.waermeplan import check_waermeplan

import os
from src.models import BudgetTier, BuildingType

ZONE_LABELS = [zone_label(z) for z in range(1, 16)]
TYPE_LABELS = [f"{bt.value} — {BUILDING_TYPE_DE[bt]}" if bt in BUILDING_TYPE_DE else bt.value
               for bt in BuildingType]
_TYPE_OF = dict(zip(TYPE_LABELS, BuildingType))
HEATING_LABELS = [h.value for h in HeatingSystem]

# European workflow: heating and cooling are separate fields (the US workflow keeps its
# single "HVAC type" dropdown). Each category maps onto the model's HeatingSystem.
HEAT_BOILER, HEAT_DH = "Gas/oil boiler (Gaskessel/Ölkessel)", "District heating (Fernwärme)"
HEAT_HP_AIR = "Heat pump — air-source (Luft-Wärmepumpe)"
HEAT_HP_GROUND = "Heat pump — ground-source (Sole-Wärmepumpe)"
HEAT_ELECTRIC = "Electric resistance (Elektroheizung)"
HEAT_OTHER, HEAT_UNKNOWN = "Other / mixed", "Don't know"
HEATING_CATEGORIES = [HEAT_BOILER, HEAT_DH, HEAT_HP_AIR, HEAT_HP_GROUND, HEAT_ELECTRIC,
                      HEAT_OTHER, HEAT_UNKNOWN]
BOILER_TYPES = [h.value for h in (HeatingSystem.GAS_BOILER, HeatingSystem.GAS_CONDENSING,
                                  HeatingSystem.OIL_BOILER, HeatingSystem.LPG_BOILER,
                                  HeatingSystem.WOOD_PELLETS)]
# "Other / mixed" and "Don't know": the baseline still needs a carrier, so ask for the main fuel
MAIN_FUELS = {"Natural gas": HeatingSystem.GAS_BOILER, "Heating oil": HeatingSystem.OIL_BOILER,
              "LPG": HeatingSystem.LPG_BOILER, "Wood pellets": HeatingSystem.WOOD_PELLETS,
              "District heating": HeatingSystem.DISTRICT_HEATING,
              "Electricity (direct electric heating)": HeatingSystem.ELECTRIC_RESISTANCE}
_CATEGORY_SYSTEM = {HEAT_DH: HeatingSystem.DISTRICT_HEATING, HEAT_HP_AIR: HeatingSystem.HEAT_PUMP,
                    HEAT_HP_GROUND: HeatingSystem.HEAT_PUMP,
                    HEAT_ELECTRIC: HeatingSystem.ELECTRIC_RESISTANCE}
COOLING_LABELS = list(COOLING_SYSTEMS.values())          # "None" first = default
_COOLING_CODE = {v: k for k, v in COOLING_SYSTEMS.items()}


def heating_from_state(S, p: str) -> HeatingSystem:
    """Model heating system from the category (+ boiler type / main fuel) widgets."""
    cat = S.get(f"{p}_heat_cat", HEAT_BOILER)
    if cat == HEAT_BOILER:
        return HeatingSystem(S.get(f"{p}_boiler", BOILER_TYPES[0]))
    if cat in (HEAT_OTHER, HEAT_UNKNOWN):
        return MAIN_FUELS[S.get(f"{p}_main_fuel", next(iter(MAIN_FUELS)))]
    return _CATEGORY_SYSTEM[cat]


def heating_details(S, p: str) -> dict:
    """GermanBuilding kwargs that record how the heating system was stated."""
    cat = S.get(f"{p}_heat_cat", HEAT_BOILER)
    return {"heating_system_basis": {HEAT_OTHER: "other_mixed", HEAT_UNKNOWN: "unknown"}.get(cat, "stated"),
            "heat_pump_source": {HEAT_HP_AIR: "air", HEAT_HP_GROUND: "ground"}.get(cat)}


def cooling_code(S, p: str) -> str:
    return _COOLING_CODE.get(S.get(f"{p}_cooling_sys"), "none")


def render_heating_select(S, p: str, fh) -> HeatingSystem:
    """Heating system category, then boiler type or main fuel where needed."""
    st.selectbox("Heating system *", HEATING_CATEGORIES, key=f"{p}_heat_cat")
    cat = S[f"{p}_heat_cat"]
    if cat == HEAT_BOILER:
        st.selectbox("Boiler type and fuel", BOILER_TYPES, key=f"{p}_boiler")
    elif cat in (HEAT_OTHER, HEAT_UNKNOWN):
        st.selectbox("Main heating fuel *", list(MAIN_FUELS), key=f"{p}_main_fuel")
        fh("The baseline needs the fuel you pay for. The system is modelled from it and labelled "
           "as an assumption — confirm it before relying on heating-system measures.")
    elif cat == HEAT_ELECTRIC:
        fh("Night-storage or direct electric heaters. Eligible for heat pump replacement (H06); "
           "the cost of a new heat distribution system is not included.")
    heat = heating_from_state(S, p)
    S[f"{p}_heat"] = heat.value
    return heat


def render_cooling_select(S, p: str, building_type, fh) -> None:
    st.selectbox("Cooling system", COOLING_LABELS, key=f"{p}_cooling_sys")
    code = cooling_code(S, p)
    if code == "none":
        fh("Most German buildings are heated only. No cooling measures are recommended.")
    elif code == "unknown":
        fh("Counted as cooled only for data centres, healthcare and laboratories (assumption).")
    if cooling_present(code, building_type):
        st.number_input("Cooling system age (years)", min_value=0, max_value=50,
                        key=f"{p}_cooling_age")


def fuel_kwh_label(heat: HeatingSystem) -> str:
    if heat == HeatingSystem.ELECTRIC_RESISTANCE:
        return "Of which electric heating (kWh/yr) *"
    return "Heating fuel / district heat (kWh/yr) *"


def heating_energy_errors(heat: HeatingSystem, elec_kwh, fuel_kwh) -> list[str]:
    elec_kwh, fuel_kwh = elec_kwh or 0, fuel_kwh or 0
    if heat == HeatingSystem.HEAT_PUMP:
        return []
    if fuel_kwh <= 0:
        return ["Electric heating consumption must be greater than 0." if
                heat == HeatingSystem.ELECTRIC_RESISTANCE else
                "Heating fuel / district heat consumption must be greater than 0."]
    if heat == HeatingSystem.ELECTRIC_RESISTANCE and fuel_kwh > elec_kwh:
        return ["Electric heating is part of the electricity total, so it cannot exceed it."]
    return []
PATHWAY_LABELS = [p.value for p in WaermeplanPathway]
AUTOMATION_LABELS = [a.value for a in AutomationClass]
VENT_LABELS = ["None (window ventilation)", "Mechanical, no heat recovery",
               "Mechanical with heat recovery"]
WINDOW_LABELS = {"Single glazing": "single", "Double glazing": "double", "Triple glazing": "triple"}
POP_LABELS = {"Over 100,000 inhabitants": "over_100k", "Up to 100,000 inhabitants": "up_to_100k"}

BUDGET_LABELS_DE = [
    "Low cost only (under €50K)",
    "Moderate investment (€50K–€250K)",
    "Aggressive investment (€250K–€1M)",
    "No budget constraint",
]
BUDGET_TIER_DE = dict(zip(BUDGET_LABELS_DE, [BudgetTier.LOW_COST, BudgetTier.MODERATE,
                                             BudgetTier.AGGRESSIVE, BudgetTier.DEEP_RETROFIT]))
BUDGET_AMOUNTS_DE = {BudgetTier.LOW_COST: 50_000, BudgetTier.MODERATE: 150_000,
                     BudgetTier.AGGRESSIVE: 750_000, BudgetTier.DEEP_RETROFIT: float("inf")}

# Spec §6 sample building — 1,500 m² office in Munich, built 1985
GAS_SYSTEMS = (HeatingSystem.GAS_BOILER, HeatingSystem.GAS_CONDENSING)
GAS_BASIS_LABELS = {"Billed, gross (Brennwert, Hs)": "gross", "Net (Heizwert, Hi)": "net"}
TARIFF_CO2_LABELS = {"Excludes the CO₂ charge": "excluded",
                     "Already includes the CO₂ charge": "included",
                     "Not recorded": "not_recorded"}

DE_DEFAULTS: dict = {
    "de_name":        "Bürogebäude München",
    "de_type":        TYPE_LABELS[0],
    "de_plz":         "80331",
    "de_city":        "München",
    "de_zone":        zone_label(13),
    "_last_plz":      "",
    "de_area":        1_500,
    "de_floors":      3,
    "de_year":        1985,
    "de_elec_kwh":    60_000,
    "de_elec_rate":   DEFAULT_RATES_EUR["electricity"],
    "de_heat":        HeatingSystem.GAS_BOILER.value,
    "de_heat_cat":    HEAT_BOILER,                       # Munich sample: gas boiler,
    "de_boiler":      HeatingSystem.GAS_BOILER.value,
    "de_main_fuel":   "Natural gas",
    "de_cooling_sys": COOLING_SYSTEMS["none"],           # … no cooling
    "de_fuel_kwh":    165_000,
    "de_fuel_rate":   DEFAULT_RATES_EUR["natural_gas"],
    "de_dh_rate":     DEFAULT_RATES_EUR["district_heating"],
    "de_dh_ef":       0.150,
    "de_dh_avail":    False,
    "de_dh_evidence": "",
    "de_dh_evidence_date": None,
    "de_epc_id":      "",
    "de_epc_issued":  None,
    "de_epc_kind":    "Verbrauchsausweis",
    "de_epc_primary": None,
    "de_epc_final":   None,
    "de_flow_temp":   70,
    "de_boiler_age":  25,
    "de_units":       None,
    "de_hydraulic":   False,
    "de_facade":      False,
    "de_windows":     "Double glazing",
    "de_roof":        False,
    "de_basement":    True,
    "de_vent":        VENT_LABELS[0],
    "de_cooling_age": 15,
    "de_led":         False,
    "de_automation":  AutomationClass.D.value,
    "de_pv":          False,
    "de_solar":       False,
    "de_isfp":        False,
    "de_owner":       False,
    "de_income":      False,
    "de_hp_eff":      True,
    "de_pop":         list(POP_LABELS)[0],
    "de_pathway":     WaermeplanPathway.UNKNOWN.value,
    "de_co2_esc":     10.0,
    "de_tariff_co2":  "Excludes the CO₂ charge",
    "de_tariff_co2_price": None,
    "de_gas_basis":   "Billed, gross (Brennwert, Hs)",
    "de_budget_mode":    "none",      # "none" = no budget limit | "set" = gross budget below
    "de_capital_budget": None,
    "de_budget_phases":  "Phase 1 only (near-term, default)",
    "de_input_mode":  "Manual entry — single building",
    "de_client":      "German portfolio",
    "de_csv_buildings": None,
}

INPUT_MODES = ["Manual entry — single building", "Portfolio CSV — multiple buildings"]
TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "examples", "sample_portfolio_de.csv")
EUROPE_TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "examples", "portfolio_template_europe.csv")


def is_portfolio_mode(S) -> bool:
    return S.get("de_input_mode", INPUT_MODES[0]) == INPUT_MODES[1]


def render_portfolio_upload(S, tip, fh) -> None:
    """Portfolio CSV mode: template, column guide, upload with per-row error report."""
    tip(
        "<b>Portfolio CSV:</b> one row per building. The PLZ sets each building's DIN climate "
        "zone and Wärmeplan check. German Excel exports work as-is — semicolons, decimal commas "
        "(0,28) and umlauts are handled. Add a <code>waermeplan</code> column with each "
        "municipality's designated pathway where you know it.<br>"
        "<b>Other European countries:</b> add a <code>country</code> column (ISO code, e.g. FR). "
        "Those rows run engineering screening and need their own tariffs, emission factors and "
        "installed costs, each with a source column — see the Europe template. Rows without a "
        "country use the portfolio default, else Germany, so existing German files load unchanged."
    )
    st.text_input("Portfolio / client name", key="de_client")
    from app_eu_ui import render_default_country
    render_default_country(S, fh)
    if os.path.exists(TEMPLATE_PATH):
        with open(TEMPLATE_PATH, "rb") as f:
            st.download_button("⬇ Download German portfolio template (CSV)", f.read(),
                               file_name="veridis_portfolio_template_de.csv", mime="text/csv")
    if os.path.exists(EUROPE_TEMPLATE_PATH):
        with open(EUROPE_TEMPLATE_PATH, "rb") as f:
            st.download_button("⬇ Download Europe portfolio template — all columns (CSV)", f.read(),
                               file_name="veridis_portfolio_template_europe.csv", mime="text/csv",
                               key="dl_template_europe")
    st.markdown(
        '<div class="vrd-col-note"><b>Required:</b> '
        + ", ".join(f"<code>{c}</code>" for c in REQUIRED)
        + ", and <code>heating_kwh</code> unless the system is a heat pump.<br>"
        "<b>Values:</b> <code>heating_system</code> = gas_boiler · gas_condensing · oil · lpg · "
        "pellets · district_heating · heat_pump · heat_pump_air · heat_pump_ground · electric "
        "(German terms such as Fernwärme also work; for electric, <code>heating_kwh</code> is the "
        "heating electricity, included in <code>elec_kwh</code>); "
        "<code>cooling_system</code> = none · split · chiller · vrf · fan_coil · other · unknown "
        "(blank = use the yes/no <code>cooling</code> column; unknown counts as cooled only for "
        "data centres, healthcare and laboratories); "
        "<code>waermeplan</code> = heat_pump · district_heating · hydrogen · unknown; "
        "<code>population</code> = over_100k · up_to_100k (only needed outside the bundled city "
        "table); yes/no columns accept ja/nein.<br><b>Optional:</b> "
        + ", ".join(f"<code>{c}</code>" for c in OPTIONAL if c != "heating_kwh")
        + "</div>",
        unsafe_allow_html=True,
    )

    up = st.file_uploader("Upload German portfolio CSV", type="csv", key="de_portfolio_file",
                          label_visibility="collapsed")
    if up is not None:
        from app_eu_ui import default_country_code
        res = parse_german_portfolio_csv(up.getvalue(), default_country=default_country_code(S))
        if res.errors:
            S["de_csv_buildings"] = None
            st.error(f"{len(res.errors)} problem(s) in {up.name} — fix them and re-upload. "
                     "Nothing was imported.")
            st.markdown(
                '<div class="vrd-gap-close">'
                + "<br>".join(escape(str(e)) for e in res.errors[:40])
                + (f"<br>… and {len(res.errors) - 40} more" if len(res.errors) > 40 else "")
                + "</div>",
                unsafe_allow_html=True,
            )
            return
        S["de_csv_buildings"] = res.buildings
        fmt = "German format (semicolon, decimal comma)" if res.decimal_comma else "comma-separated"
        st.success(f"✓ Loaded {len(res.buildings)} building(s) from {up.name} · {fmt}")
        for w in res.warnings:
            st.warning(w)
    if S.get("de_csv_buildings"):
        st.dataframe(preview_rows(S["de_csv_buildings"]), width="stretch", hide_index=True)


def preview_rows(buildings) -> list[dict]:
    rows = []
    for b in buildings:
        if not b.is_germany and b.country is not None:
            from src.country import country
            li = b.local_inputs
            rows.append({
                "Building": b.name, "Country": f"{country(b.country).name} ({b.country})",
                "Type": b.building_type.value, "Postcode": b.plz, "DIN zone": None,
                "Area": f"{b.area_m2:,.0f} m²", "Heating": b.heating_system.value.split(" (")[0],
                "Heat kWh": f"{b.heating_fuel_kwh:,.0f}", "Elec kWh": f"{b.electricity_kwh:,.0f}",
                "Pathway to model": "engineering screening",
                "Heat plan due": "not assessed",
                "Local inputs": (f"{len(li.tariffs)} tariff(s), {len(li.emission_factors)} factor(s), "
                                 f"{len(li.installed_costs)} cost(s)"),
            })
            continue
        wp = check_waermeplan(b.plz, b.municipality_population_class)
        rows.append({
            "Building": b.name,
            "Country": "Germany (DE)" if b.country else "Germany (DE) — default",
            "Type": BUILDING_TYPE_DE.get(b.building_type, b.building_type.value),
            "PLZ": b.plz,
            "DIN zone": b.din_zone,
            "Area": f"{b.area_m2:,.0f} m²",
            "Heating": b.heating_system.value.split(" (")[0],
            "Heat kWh": f"{b.heating_fuel_kwh:,.0f}",
            "Elec kWh": f"{b.electricity_kwh:,.0f}",
            "Pathway to model": b.waermeplan_pathway.value,
            "Heat plan due": (f"{wp.deadline:%d %b %Y}" if wp.deadline else "set population"),
        })
    return rows


def portfolio_baseline_rows(rm, money) -> list[dict]:
    rows = []
    for b, n, d in zip(rm.portfolio.buildings, rm.normalized_buildings,
                       rm.locale_details["buildings"]):
        if d.get("workflow") == "eu_screening":
            rows.append({
                "Building": f"{b.name} ({d['country']})",
                "Benchmark band": "not assessed", "After (with PV credit)": "—",
                "After (without PV credit)": "—",
                "Final kWh/m²": round(n.final_eui_kwh_m2), "Primary kWh/m²": None,
                "tCO₂e": round(n.total_co2_tons, 1), "Scope 1 t": round(n.scope1_tons, 1),
                "Scope 2 t": round(n.scope2_tons, 1), "Energy cost": money(n.total_energy_cost),
                "EPBD MEPS": "Local regulatory checks not assessed",
                "Heat plan / designation / connection": "not assessed",
            })
            continue
        rows.append({
            "Building": b.name,
            "Benchmark band": n.epc_class + (" *" if n.epc_benchmark_only else ""),
            "After (with PV credit)": d["epc_after"],
            "After (without PV credit)": d["epc_after_no_pv"],
            "Final kWh/m²": round(n.final_eui_kwh_m2),
            "Primary kWh/m²": round(n.primary_eui_kwh_m2),
            "tCO₂e": round(n.total_co2_tons, 1),
            "Scope 1 t": round(n.scope1_tons, 1),
            "Scope 2 t": round(n.scope2_tons, 1),
            "Energy cost": money(n.total_energy_cost),
            "EPBD MEPS": d["meps"].short(),
            "Heat plan / designation / connection": " · ".join(
                d["heat_planning"][k].state for k in ("plan", "designation", "connection")),
        })
    return rows


def render_building_form(S, section, fh) -> None:
    """Step 1 form for a German building. section/fh are the app's layout helpers."""
    c1, c2 = st.columns(2)
    with c1:
        st.text_input("Building name *", key="de_name")
        st.selectbox("Building type *", TYPE_LABELS, key="de_type")
        st.text_input("City", key="de_city")
    with c2:
        st.text_input("Postleitzahl (PLZ) *", key="de_plz", max_chars=5)
        plz = S.get("de_plz", "").strip()
        if plz != S.get("_last_plz"):
            S["_last_plz"] = plz
            try:
                S["de_zone"] = zone_label(plz_to_din_zone(plz)[0])
            except ValueError:
                pass
        st.selectbox("DIN V 18599 climate zone", ZONE_LABELS, key="de_zone")
        try:
            exact = plz_to_din_zone(plz)[1]
            fh("Auto-filled from the PLZ" + ("." if exact else
               " by postal region (approximate) — override for mountain or valley sites."))
        except ValueError:
            fh("Enter a 5-digit PLZ to auto-fill the climate zone.")

    c3, c4, c5 = st.columns(3)
    with c3:
        st.number_input("Net floor area (m²) *", min_value=50, max_value=500_000, step=50, key="de_area")
    with c4:
        st.number_input("Storeys", min_value=1, max_value=60, step=1, key="de_floors")
    with c5:
        st.number_input("Year built", min_value=1850, max_value=2026, step=1, key="de_year")

    section("Annual energy (final energy, kWh)")
    e1, e2 = st.columns(2)
    with e1:
        st.number_input("Electricity (kWh/yr) *", min_value=0, step=1_000, key="de_elec_kwh")
        heat = render_heating_select(S, "de", fh)
        if heat == HeatingSystem.ELECTRIC_RESISTANCE:
            st.number_input(fuel_kwh_label(heat), min_value=0, step=1_000, key="de_fuel_kwh")
            fh("Heating + hot-water electricity (e.g. the Heizstrom meter). It is part of the "
               "electricity total above.")
        elif heat != HeatingSystem.HEAT_PUMP:
            st.number_input(fuel_kwh_label(heat), min_value=0, step=1_000, key="de_fuel_kwh")
            fh("Space heating + hot water.")
            if heat in GAS_SYSTEMS:
                st.selectbox("Basis of the gas kWh", list(GAS_BASIS_LABELS), key="de_gas_basis")
                fh("Gas bills use gross kWh (Brennwert, Hs). Net kWh (Heizwert, Hi) are converted once "
                   "(÷ 0.903). Emissions: 0.1814 kg CO₂ per billed kWh (EBeV 2030 Annex 2). Enter the "
                   "fuel price per billed kWh.")
        else:
            fh("Heat pump electricity is included in the electricity figure above.")
    with e2:
        st.number_input("Electricity price (€/kWh)", min_value=0.05, max_value=1.0, step=0.01,
                        format="%.3f", key="de_elec_rate")
        if heat not in (HeatingSystem.HEAT_PUMP, HeatingSystem.DISTRICT_HEATING,
                        HeatingSystem.ELECTRIC_RESISTANCE):
            st.number_input("Fuel price (€/kWh)", min_value=0.01, max_value=0.5,
                            step=0.005, format="%.3f", key="de_fuel_rate")
            if heat != HeatingSystem.WOOD_PELLETS:
                st.selectbox("Does this fuel price include the CO₂ charge?", list(TARIFF_CO2_LABELS),
                             key="de_tariff_co2")
                if S.get("de_tariff_co2") == "Already includes the CO₂ charge":
                    st.number_input("CO₂ price inside the tariff (€/t, if the bill states it)",
                                    min_value=0.0, max_value=500.0, step=5.0, key="de_tariff_co2_price",
                                    placeholder="Optional")
                    fh("Veridis will not add this charge again. If you give the amount, only later rises "
                       "above it are added; if not, no CO₂ cost is added.")
                else:
                    fh("The BEHG CO₂ charge (€65/t in 2026) is added separately. German supply bills "
                       "normally itemise it, so check yours.")
    if heat == HeatingSystem.DISTRICT_HEATING or S.get("de_dh_avail"):
        d1, d2 = st.columns(2)
        with d1:
            st.number_input("District heating price (€/kWh)", min_value=0.02, max_value=0.5,
                            step=0.005, format="%.3f", key="de_dh_rate")
        with d2:
            st.number_input("District heating factor (kg CO₂/kWh)", min_value=0.0, max_value=0.5,
                            step=0.01, format="%.3f", key="de_dh_ef")
            fh("Use your network's published factor — it ranges 0.05–0.25.")

    section("Systems & building condition")
    s1, s2, s3 = st.columns(3)
    with s1:
        st.number_input("Design flow temperature (°C)", min_value=30, max_value=90, step=5,
                        key="de_flow_temp")
        fh("≤55 °C lets a full heat pump run efficiently; otherwise envelope work comes first.")
        st.number_input("Boiler age (years)", min_value=0, max_value=60, step=1, key="de_boiler_age")
        st.number_input("Dwellings / units (Nutzungseinheiten)", min_value=1, step=1,
                        key="de_units", placeholder="Optional")
        fh("From 6 units, GModG §60b requires a dated heating inspection (pre-2009 systems by "
           "30 Sep 2027).")
        st.checkbox("Hydraulic balancing done", key="de_hydraulic")
    with s2:
        st.selectbox("Windows", list(WINDOW_LABELS), key="de_windows")
        st.checkbox("Facade insulated (WDVS)", key="de_facade")
        st.checkbox("Roof / top-floor ceiling insulated", key="de_roof")
        st.checkbox("Unheated basement below ground floor", key="de_basement")
    with s3:
        st.selectbox("Ventilation", VENT_LABELS, key="de_vent")
        st.selectbox("Building automation (EN 15232)", AUTOMATION_LABELS, key="de_automation")
        render_cooling_select(S, "de", _TYPE_OF[S["de_type"]], fh)
    t1, t2, t3 = st.columns(3)
    with t1:
        st.checkbox("LED lighting throughout", key="de_led")
    with t2:
        st.checkbox("Existing rooftop PV", key="de_pv")
    with t3:
        st.checkbox("Existing solar thermal", key="de_solar")

    section("Funding eligibility (BEG)")
    f1, f2 = st.columns(2)
    with f1:
        st.checkbox("Building has an iSFP / Sanierungsfahrplan", key="de_isfp")
        fh("+5% BEG bonus on envelope and system measures. The iSFP is a residential "
           "instrument — confirm eligibility for non-residential buildings.")
        st.checkbox("Heat pump with natural refrigerant or ground source", key="de_hp_eff")
        fh("BEG efficiency bonus +5%.")
    with f2:
        st.checkbox("Owner-occupied residential", key="de_owner")
        fh("Unlocks the BEG Klimageschwindigkeits-bonus (+20%) for old fossil heating.")
        if S.get("de_owner"):
            st.checkbox("Household taxable income ≤ €40,000", key="de_income")

    section("Energieausweis (optional evidence)")
    fh("Only the building's issued energy performance certificate can show whether a "
       "minimum-performance threshold applies. Without it, the roadmap shows a modelled "
       "benchmark and what to verify.")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.text_input("Registration number", key="de_epc_id", placeholder="e.g. BY-2024-123456789")
        st.selectbox("Certificate type", ["Verbrauchsausweis", "Bedarfsausweis"], key="de_epc_kind")
    with c2:
        st.date_input("Issued on", key="de_epc_issued", value=None, format="DD.MM.YYYY")
    with c3:
        st.number_input("Primary energy on certificate (kWh/(m²·a))", min_value=0.0, step=1.0,
                        key="de_epc_primary", placeholder="Optional")
        st.number_input("Final energy on certificate (kWh/(m²·a))", min_value=0.0, step=1.0,
                        key="de_epc_final", placeholder="Optional")

    section("Wärmeplan check")
    render_waermeplan_check(S, fh)


def render_waermeplan_check(S, fh) -> None:
    plz = S.get("de_plz", "").strip()
    if len(plz) != 5 or not plz.isdigit():
        fh("Enter a valid PLZ to run the Wärmeplan check.")
        return
    pre = check_waermeplan(plz)
    pop = pre.population_class
    if pre.municipality is None:
        st.selectbox("Municipality size", list(POP_LABELS), key="de_pop")
        pop = POP_LABELS[S["de_pop"]]
    res = check_waermeplan(plz, population_class=pop)
    tone = "vrd-gap-met" if res.designated_pathway else "vrd-gap-close"
    st.markdown(
        f'<div class="{tone}">' + "<br>".join(escape(m) for m in res.messages) + "</div>",
        unsafe_allow_html=True,
    )
    if res.designated_pathway and S.get("de_pathway") == WaermeplanPathway.UNKNOWN.value:
        S["de_pathway"] = res.designated_pathway.value
    st.selectbox("Heating pathway to model", PATHWAY_LABELS, key="de_pathway")
    fh("District heating area → district heating connection (H08). Hydrogen area → H₂-ready "
       "boiler as a bridge (H05). Heat pump area or unknown → heat pump (H06/H07). Unless the "
       "site has a verified WPG §26 designation, a choice here is a scenario assumption and is "
       "labelled as such in every output.")
    if S.get("de_heat") != HeatingSystem.DISTRICT_HEATING.value:
        st.checkbox("District heating connection available at this address", key="de_dh_avail")
        if S.get("de_dh_avail"):
            o1, o2 = st.columns([2, 1])
            with o1:
                st.text_input("Operator confirmation (reference)", key="de_dh_evidence",
                              placeholder="e.g. connection offer no. / letter reference")
            with o2:
                st.date_input("Confirmed on", key="de_dh_evidence_date", value=None,
                              format="DD.MM.YYYY")
            fh("Without an operator confirmation the connection is modelled as a scenario "
               "assumption" + (f" — check: {res.connection_check}" if res.connection_check else "")
               + ".")


def validate(S) -> list[str]:
    if is_portfolio_mode(S):
        return [] if S.get("de_csv_buildings") else [
            "Upload a German portfolio CSV without errors before continuing."]
    errs = []
    try:
        plz_to_din_zone(S.get("de_plz", ""))
    except ValueError as e:
        errs.append(str(e))
    if not S.get("de_name", "").strip():
        errs.append("Building name is required.")
    if S.get("de_elec_kwh", 0) <= 0:
        errs.append("Annual electricity must be greater than 0.")
    errs += heating_energy_errors(heating_from_state(S, "de"), S.get("de_elec_kwh"),
                                  S.get("de_fuel_kwh"))
    return errs


def _epc_evidence(S):
    """The Energieausweis as entered — only with a registration number and issue date."""
    cid, issued = (S.get("de_epc_id") or "").strip(), S.get("de_epc_issued")
    if not cid or not issued:
        return None
    return EpcEvidence(certificate_id=cid, issued=issued, kind=S.get("de_epc_kind", "Verbrauchsausweis"),
                       primary_kwh_m2=S.get("de_epc_primary"), final_kwh_m2=S.get("de_epc_final"))


def build_german_building(S, budget_tier: BudgetTier) -> GermanBuilding:
    heat = heating_from_state(S, "de")
    vent = S.get("de_vent", VENT_LABELS[0])
    pop = None
    if check_waermeplan(S["de_plz"]).municipality is None:
        pop = POP_LABELS.get(S.get("de_pop"))
    return GermanBuilding(
        name=S["de_name"].strip(),
        building_type=_TYPE_OF[S["de_type"]],
        plz=S["de_plz"].strip(),
        city=S.get("de_city", ""),
        din_zone=ZONE_LABELS.index(S["de_zone"]) + 1,
        area_m2=float(S["de_area"]),
        num_floors=int(S["de_floors"]),
        year_built=int(S["de_year"]),
        electricity_kwh=float(S["de_elec_kwh"]),
        heating_system=heat,
        heating_fuel_kwh=0.0 if heat == HeatingSystem.HEAT_PUMP else float(S["de_fuel_kwh"]),
        gas_input_basis=(GAS_BASIS_LABELS.get(S.get("de_gas_basis"), "gross")
                         if heat in GAS_SYSTEMS else "gross"),
        electricity_rate=float(S["de_elec_rate"]),
        heating_fuel_rate=float(S["de_dh_rate"] if heat == HeatingSystem.DISTRICT_HEATING
                                else S["de_fuel_rate"]),
        fuel_tariff_co2=TARIFF_CO2_LABELS.get(S.get("de_tariff_co2"), "not_recorded"),
        tariff_co2_price=(S.get("de_tariff_co2_price")
                          if S.get("de_tariff_co2") == "Already includes the CO₂ charge" else None),
        district_heating_rate=float(S["de_dh_rate"]),
        district_heating_ef=float(S["de_dh_ef"]),
        district_heating_available=bool(S.get("de_dh_avail")),
        dh_connection_evidence=(S.get("de_dh_evidence") or "").strip() if S.get("de_dh_avail") else "",
        dh_connection_confirmed_on=S.get("de_dh_evidence_date") if S.get("de_dh_avail") else None,
        epc_evidence=_epc_evidence(S),
        flow_temp_c=int(S["de_flow_temp"]),
        boiler_age_years=int(S["de_boiler_age"]),
        num_units=int(S["de_units"]) if S.get("de_units") is not None else None,
        hydraulic_balancing_done=bool(S.get("de_hydraulic")),
        facade_insulated=bool(S.get("de_facade")),
        window_type=WINDOW_LABELS[S["de_windows"]],
        roof_insulated=bool(S.get("de_roof")),
        has_unheated_basement=bool(S.get("de_basement")),
        has_mechanical_ventilation=vent != VENT_LABELS[0],
        ventilation_heat_recovery=vent == VENT_LABELS[2],
        cooling_system=cooling_code(S, "de"),
        cooling_system_age_years=int(S.get("de_cooling_age", 0)),
        **heating_details(S, "de"),
        lighting_led=bool(S.get("de_led")),
        automation_class=AutomationClass(S["de_automation"]),
        has_pv=bool(S.get("de_pv")),
        has_solar_thermal=bool(S.get("de_solar")),
        has_isfp=bool(S.get("de_isfp")),
        owner_occupied_residential=bool(S.get("de_owner")),
        income_bonus_eligible=bool(S.get("de_owner")) and bool(S.get("de_income")),
        heat_pump_efficiency_bonus=bool(S.get("de_hp_eff")),
        waermeplan_pathway=WaermeplanPathway(S["de_pathway"]),
        municipality_population_class=pop,
        budget_tier=budget_tier,
    )


# Muted EPC scale (teal → amber → terracotta) matching the app palette
_EPC_COLORS = {"A+": "#2A7F6F", "A": "#4A9180", "B": "#7AA48A", "C": "#A7B486", "D": "#C9B873",
               "E": "#D4A843", "F": "#C78A48", "G": "#B26A43", "H": "#94503C"}


def epc_after_html(bd) -> str:
    """Both after-measures EPC values, side by side; the no-PV one is the honest baseline."""
    with_pv, no_pv = epc_after_lines(bd)
    est = (" Existing PV self-use is estimated and added back."
           if bd.get("existing_pv_estimated") else "")
    return (
        '<div class="vrd-sbti-cmp" style="margin-top:8px">'
        f'<div class="vrd-sbti-col">{escape(with_pv)}<br>'
        f'<span class="note">{bd["primary_eui_after"]:,.0f} kWh/(m²·a) primary</span></div>'
        f'<div class="vrd-sbti-col v2"><b>{escape(no_pv)}</b><br>'
        f'<span class="note">{bd["primary_eui_after_no_pv"]:,.0f} kWh/(m²·a) primary</span></div>'
        '</div>'
        f'<div class="note" style="margin-top:6px">{escape(NO_PV_EXPLAINER)}{est}</div>'
    )


def epc_benchmark_html(norm, bd=None) -> str:
    """EPC class scale with the building's class highlighted, plus kWh/m² figures.
    With roadmap details (bd), also shows both after-measures EPC values."""
    cells = "".join(
        f'<div style="flex:1;text-align:center;padding:6px 0;font-size:11px;font-weight:600;'
        f'color:{"#1B2A4A" if c in ("B", "C", "D", "E") else "white"};background:{_EPC_COLORS[c]};'
        f'{"outline:3px solid #1B2A4A;outline-offset:-3px;" if c == norm.epc_class else "opacity:0.55;"}">'
        f'{c}</div>'
        for c, _, _ in EPC_BANDS
    )
    ref = (f" · GEG Referenzgebäude (new office): <b>{norm.geg_reference_primary_kwh_m2:.0f}</b>"
           if norm.geg_reference_primary_kwh_m2 else "")
    return (
        '<div class="vrd-sbti-box">'
        '<h4>Energy performance — modelled benchmark</h4>'
        f'<div style="display:flex;border-radius:6px;overflow:hidden;margin:6px 0 10px">{cells}</div>'
        f'Modelled final energy <b>{norm.final_eui_kwh_m2:,.0f} kWh/(m²·a)</b> '
        f'(climate-adjusted to Potsdam: {norm.climate_adjusted_final_eui_kwh_m2:,.0f}) · '
        f'Modelled primary energy <b>{norm.primary_eui_kwh_m2:,.0f} kWh/(m²·a)</b>{ref}<br>'
        f'Benchmark band <b>{norm.epc_class}</b> — {escape(norm.epc_rating)}. '
        '<span class="note">Existing German offices average 150–180 kWh/(m²·a) final energy. '
        'Values come from metered consumption, not from an Energieausweis.</span>'
        + (f'<div class="note" style="margin-top:6px">{escape(EPC_NONRESIDENTIAL_NOTE)}</div>'
           if norm.epc_benchmark_only else "")
        + (meps_html(bd["meps"]) if bd else "")
        + (('<h4 style="margin-top:12px">After the roadmap</h4>' + epc_after_html(bd)) if bd else "")
        + '</div>'
    )


def _rule_line(key: str) -> str:
    r = REGULATORY_RULES[key]
    return (f"<li><b>{escape(r.name)}</b> — {escape(r.jurisdiction)} · {escape(r.version)} · "
            f"effective: {escape(r.effective)} · status: {escape(r.status)} · "
            f"<span class='note'>{escape(r.source)}</span></li>")


def meps_html(m) -> str:
    """EPBD MEPS: a finding only with rule + threshold + evidence; otherwise what to verify."""
    body = (f'<p>{escape(m.headline)}</p>'
            + (f'<p><b>Finding:</b> {escape(m.finding)}</p>' if m.finding else "")
            + ('<p><b>To verify:</b></p><ul>' + "".join(f"<li>{escape(v)}</li>" for v in m.verify)
               + "</ul>" if m.verify else "")
            + '<details><summary class="note">Sources and rule status (analysis date '
            f'{m.analysis_date:%d %b %Y})</summary><ul>'
            + "".join(_rule_line(k) for k in m.rule_keys if k in REGULATORY_RULES)
            + "</ul></details>")
    return f'<h4 style="margin-top:12px">EPBD minimum energy performance standards</h4>{body}'


def heat_planning_html(hp: dict) -> str:
    """The three heat-planning facts, kept separate, each with its evidence or source."""
    rows = "".join(
        f'<li><b>{escape(f.question)}: {escape(f.state)}</b> — {escape(f.detail)}'
        + (f'<br><span class="note">{"Evidence" if f.verified else "Verify at"}: '
           f'{escape(f.source)}</span>' if f.source else "")
        + (f'<br><span class="note">Action: {escape(f.action)}</span>' if f.action else "")
        + "</li>"
        for f in (hp["plan"], hp["designation"], hp["connection"]))
    return (f"<ul>{rows}</ul>Heating pathway modelled: <b>{escape(hp['pathway_basis'])}</b>"
            f'<br><span class="note">Analysis date {hp["analysis_date"]:%d %b %Y}.</span>')


def regulatory_panel_html(rm, money) -> str:
    """Results-page panel: Wärmeplan, GModG heating-law path, EPC change, BEG."""
    return "".join(regulatory_panels(rm, money))


def regulatory_panels(rm, money) -> list[str]:
    """One regulatory panel (HTML) per building."""
    out = []
    for bd in rm.locale_details.get("buildings", []):
        if bd.get("workflow") == "eu_screening":
            from app_eu_ui import screening_site_html
            out.append(screening_site_html(bd, money))
            continue
        wp = bd["waermeplan"]
        steps = "".join(
            f"<li><b>{s['year'] or '—'} · {escape(s['ref'])}</b> — {escape(s['text'])}</li>"
            for s in bd["heating_law_path"]
        )
        notes = bd["selection_notes"] + bd["schedule_notes"]
        notes_html = ("<h4>Sequencing decisions</h4><ul>"
                      + "".join(f"<li>{escape(n)}</li>" for n in notes) + "</ul>") if notes else ""
        out.append(
            '<div class="vrd-sbti-box">'
            '<h4>Municipal heat planning — '
            + escape(f"{wp.municipality} (suggested by postcode)" if wp.municipality
                     else "municipality not identified")
            + '</h4>'
            + heat_planning_html(bd["heat_planning"])
            + f'<h4>Heating law path (GModG, formerly GEG)</h4><ul>{steps}</ul>'
            '<h4>Energy benchmark and funding</h4>'
            f'Modelled benchmark band today <b>{bd["epc_before"]}</b> '
            f'({bd["primary_eui_before"]:,.0f} kWh/m² modelled primary energy).'
            + meps_html(bd["meps"])
            + epc_after_html(bd)
            + (f'<span class="note">{escape(EPC_NONRESIDENTIAL_NOTE)}</span>'
               if bd["epc_benchmark_only"] else "")
            + '<br>'
            f'BEG subsidies <b>{money(bd["beg_total_eur"])}</b>'
            + (f' + iSFP bonus <b>{money(bd["isfp_total_eur"])}</b>' if bd["isfp_total_eur"] else "")
            + ' — apply before signing contracts.'
            + notes_html
            + '</div>'
        )
    return out


# ─────────────────────────────────────────────────────────────────────
# Budget-constrained funded package (src/de/budget.py)
# ─────────────────────────────────────────────────────────────────────

# Funded Package view is shared with the US locale (app_budget_ui.py)
from app_budget_ui import BUDGET_PHASE_LABELS, BUDGET_PHASES_OF  # noqa: E402,F401


def render_funded_package(rm, money=None) -> None:
    """Kept for existing callers; the view is locale-neutral now."""
    from app_budget_ui import render_funded_package as _render
    _render(rm)
