"""
Capex, carbon-cost inputs and the financial reconciliation on the roadmap pages (US and Europe).
The numbers come from src/carbon.py, which also feeds the memo and the workbook.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from src import carbon
from src.locale_profile import GROSS_LABEL, INCENTIVE_LABEL, NET_LABEL

FINANCE_DEFAULTS: dict = {
    "de_carbon_on": True,
    "icp_on": False, "icp_price": None, "icp_esc": 0.0, "icp_start": 2027, "icp_end": 2050,
    "icp_scope": carbon.SCOPE_LABELS[carbon.SCOPE_1], "icp_source": "",
}


def render_carbon_inputs(S, *, european: bool, germany: bool, fh) -> None:
    """Carbon-cost settings on the targets step."""
    if european:
        st.checkbox("Include regulatory CO₂ cost in the financial case" if germany else
                    "Include the site carbon price in the financial case", key="de_carbon_on")
        if germany:
            fh("Adds the BEHG CO₂ cost to saved gas, oil and LPG, unless the site's fuel price already "
               "includes it (set in step 1). <b>Regulation:</b> the law sets a €55–65/t corridor for 2026 "
               "and 2027; every 2026 auction cleared at €65 (BEHG §10; DEHSt, 3 Dec 2026), so €65 is used.")
            st.number_input("CO₂ price rise after 2027 (€/t per year): planning assumption",
                            min_value=0.0, max_value=50.0, step=2.5, key="de_co2_esc",
                            disabled=not S.get("de_carbon_on", True))
            fh("From 2028 the price comes from the EU ETS 2 market, which is not known. This sets the "
               "assumed yearly rise from €65, capped at €200/t.")
    cur, sym = ("EUR", "€") if european else ("USD", "$")
    st.checkbox("Test an internal carbon price (sensitivity)", key="icp_on")
    fh("Your own planning assumption, per metric tonne of CO₂e. It is shown beside the financial case and never changes the "
       "headline payback or NPV, the measures, the energy forecast or the MWh to procure.")
    if S.get("icp_on"):
        a, b, c, d = st.columns(4)
        a.number_input(f"Price ({sym}/tCO₂e)", min_value=0.0, step=5.0,
                       key="icp_price", placeholder="e.g. 100")
        b.number_input(f"Yearly rise ({sym}/t)", min_value=0.0, step=1.0, key="icp_esc")
        c.number_input("First year", min_value=2020, max_value=2080, step=1, key="icp_start")
        d.number_input("Last year", min_value=2020, max_value=2100, step=1, key="icp_end")
        st.selectbox("Emissions it applies to", list(carbon.SCOPE_LABELS.values()), key="icp_scope")
        st.text_input("Source or basis *", key="icp_source",
                      placeholder="e.g. Company carbon policy, approved May 2026")
        if european:
            fh("On gas, oil and LPG, only the part above the regulatory CO₂ cost already paid is counted.")


def internal_carbon_from_state(S, european: bool):
    if not S.get("icp_on"):
        return None
    scope = next((k for k, v in carbon.SCOPE_LABELS.items() if v == S.get("icp_scope")), carbon.SCOPE_1)
    return carbon.InternalCarbonPrice(
        price=float(S.get("icp_price") or 0), start_year=int(S.get("icp_start", 2027)),
        end_year=int(S.get("icp_end", 2050)), source=(S.get("icp_source") or "").strip(),
        escalation=float(S.get("icp_esc") or 0), scopes=scope, currency="EUR" if european else "USD")


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def years(v) -> str:
    return "N/A" if v is None else (f"{v:.1f} yr" if v < 50 else ">50 yr")


def capex_cards(fc, money, incentive_note: str, gross_note: str) -> list[tuple[str, str, str]]:
    return [(money(fc.gross), GROSS_LABEL, gross_note),
            (money(fc.incentives), INCENTIVE_LABEL, incentive_note),
            (money(fc.net), NET_LABEL, "Gross capex less estimated incentives. Not yet secured.")]


def payback_text(fc) -> str:
    return f"on net capex; {years(fc.payback(gross=True))} on gross capex"


def _cell(v, kind: str, money, change: bool = False) -> str:
    if v is None:
        return "N/A"
    if kind == "years":
        if change and abs(v) < 0.05:
            return "0.0 yr"
        return f"{v:+.1f} yr" if change else years(v)
    if change and round(v) == 0:
        return money(0)
    return (("+" if v > 0 else "") if change else "") + money(round(v))


def reconciliation_rows(fc, portfolio, money) -> list[dict]:
    cols = carbon.COLUMNS if portfolio.internal_carbon else carbon.COLUMNS[:3]
    return [{"": label, **{c: _cell(v[i], kind, money, i in (1, 3)) for i, c in enumerate(cols)}}
            for label, kind, v in fc.rows(portfolio.target_year)]


def _table(rows: list[dict], numeric: bool = True) -> None:
    """HTML table: every column wraps to the page instead of scrolling out of view."""
    def tag(t, v, right):
        style = "padding:7px 9px;border:1px solid rgba(130,140,150,.25);vertical-align:top;"
        return f'<{t} style="{style}text-align:{"right" if right else "left"}">{escape(str(v))}</{t}>'
    heads = list(rows[0])
    body = "".join("<tr>" + "".join(tag("td", r[h], numeric and i > 0) for i, h in enumerate(heads)) + "</tr>"
                   for r in rows)
    head = "".join(tag("th", h, numeric and i > 0) for i, h in enumerate(heads))
    st.markdown(f'<table style="width:100%;border-collapse:collapse;font-size:.85rem;margin-bottom:1rem">'
                f"<tr>{head}</tr>{body}</table>".replace("$", "&#36;"), unsafe_allow_html=True)


def render_reconciliation(rm, money) -> None:
    p = rm.portfolio
    with st.expander("How carbon cost affects the financial case", expanded=True):
        views = [("Full roadmap", carbon.full_case(rm))]
        if rm.funded_package is not None:
            views.insert(0, ("Funded Package", carbon.funded_case(rm)))
        for title, fc in views:
            st.markdown(f"**{title}**")
            _table(reconciliation_rows(fc, p, money))
        st.caption("Year 1 is each measure's first year of operation. Payback is net capex ÷ year-1 savings. "
                   "NPV covers each measure's life, after maintenance, at "
                   f"{p.discount_rate * 100:g}%. Changing a carbon price changes these figures only: energy, "
                   "emissions and the MWh to procure stay the same.")
        st.markdown("**Carbon assumptions**")
        _table([{"Item": a.item, "Value": a.value, "Status": a.status, "Source": a.source}
                for a in carbon.carbon_assumptions(rm)], numeric=False)
