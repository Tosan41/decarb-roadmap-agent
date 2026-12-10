"""
Executive memo PDF — decision-useful summary for a building owner or CFO.

Layout is a small flowing document model on matplotlib: blocks measure their
height and start a new page when they don't fit; page numbers are added once
the page count is known. Content is generated from the roadmap — every
"What this means" paragraph, risk and next step is derived from the numbers.

Sections: financial highlights · KPIs · phase summary (+ interpretation) ·
MAC curve (+) · target achievement (+) · glide path (+) · SBTi (+) ·
[DE: GModG / BEG / heat planning / EPBD — findings only where rule + evidence support them] · recommended next steps · assumptions.
"""

from __future__ import annotations

import math
import os
import tempfile
from datetime import date
from typing import Optional

from src import carbon
from src.locale_profile import GROSS_LABEL, profile_for
from src.models import DecarbRoadmap, Locale
from src.output import palette as P
from src.output.highlights import compute_highlights
from src.roadmap_builder import sbti_required_targets
from src.sbti_reference import target_basis

W, H = 8.27, 11.69                 # A4, inches
M = 0.55                           # side margin
CW = W - 2 * M                     # content width
BOTTOM = 0.62                      # keep clear of the footer


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _wrap(text: str, chars: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > chars:
            lines.append(cur)
            cur = w
        else:
            cur += (" " if cur else "") + w
    if cur:
        lines.append(cur)
    return lines


def _compact(lp, v: float) -> str:
    """€1.2M / €704k / €950 — sign before the currency."""
    sign = "−" if v < 0 else ""
    a = abs(v)
    if a >= 1_000_000:
        return f"{sign}{lp.currency}{a / 1_000_000:,.2f}M"
    if a >= 10_000:
        return f"{sign}{lp.currency}{a / 1_000:,.0f}k"
    if a >= 1_000:
        return f"{sign}{lp.currency}{a / 1_000:,.1f}k"
    return f"{sign}{lp.currency}{a:,.0f}"


def _fit(text: str, n: int) -> str:
    """Shorten to n characters with an ellipsis, never mid-word without one."""
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _yrs(v: float) -> str:
    return "more than 50 years" if not math.isfinite(v) or v > 50 else f"{v:.1f} years"


def _yr_adj(v: float) -> str:
    """Adjectival form: 'a 5.7-year payback'."""
    return "50-plus-year" if not math.isfinite(v) or v > 50 else f"{v:.1f}-year"


# ---------------------------------------------------------------------------
# Flowing page model
# ---------------------------------------------------------------------------

class _Doc:
    def __init__(self, client: str, today: date):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
        self.plt, self.Rect = plt, Rectangle
        self.client, self.today = client, today
        self.pages: list = []
        self._new_page(first=True)

    # -- primitives ---------------------------------------------------------
    def _rect(self, x, y, w, h, color, z=1):
        self.ax.add_patch(self.Rect((x, y), w, h, color=color, zorder=z, linewidth=0))

    def _txt(self, x, y, s, size=8.5, color=P.INK, weight="normal", ha="left",
             style="normal", va="center"):
        self.ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha,
                     va=va, fontstyle=style, zorder=3)

    def _new_page(self, first: bool = False):
        fig = self.plt.figure(figsize=(W, H), facecolor=P.WARM_BG)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, W); ax.set_ylim(0, H); ax.set_axis_off()
        self.fig, self.ax = fig, ax
        self.pages.append((fig, ax))
        if first:
            self._rect(0, H - 1.05, W, 1.05, P.NAVY)
            self._rect(0, H - 1.09, W, 0.04, P.TEAL)
            self._txt(M, H - 0.42, "VERIDIS — DECARBONIZATION ROADMAP", 10, "white", "bold")
            self._txt(W - M, H - 0.42, self.today.strftime("%B %d, %Y"), 9, "white", ha="right")
            self._txt(M, H - 0.78, "Executive Memo  ·  Confidential", 8, "#B9C2CF")
            self.y = H - 1.40
        else:
            self._rect(0, H - 0.65, W, 0.65, P.NAVY)
            self._rect(0, H - 0.69, W, 0.04, P.TEAL)
            self._txt(M, H - 0.33, f"{self.client} — Decarbonization Roadmap", 9, "white", "bold")
            self._txt(W - M, H - 0.33, "Executive Memo (continued)", 9, "white", ha="right")
            self.y = H - 1.0

    def need(self, h: float):
        if self.y - h < BOTTOM:
            self._new_page()

    def gap(self, h: float = 0.15):
        self.y -= h

    # -- blocks -------------------------------------------------------------
    def title(self, name: str, subtitle: str):
        self._txt(M, self.y, name, 17, P.NAVY, "bold")
        self._txt(M, self.y - 0.36, subtitle, 9, P.MUTED)
        self.y -= 0.72

    def section(self, label: str):
        self.need(0.75)
        self._txt(M, self.y, label.upper(), 8.5, P.TEAL, "bold")
        self._rect(M, self.y - 0.14, CW, 0.012, P.LINE)
        self.y -= 0.36

    def para(self, text: str, size=8.5, color=P.INK, chars=108, style="normal"):
        lines = _wrap(text, chars)
        lh = size * 0.026
        for ln in lines:
            self.need(lh + 0.02)
            self._txt(M, self.y, ln, size, color, style=style)
            self.y -= lh
        self.y -= 0.06

    def callout(self, kind: str, text: str):
        """kind: 'means' (teal), 'risk' (amber), 'note' (slate)."""
        bg, bar, lab, labc = {
            "means": (P.TEAL_SOFT, P.TEAL, "WHAT THIS MEANS", P.TEAL_DARK),
            "risk":  (P.AMBER_SOFT, P.AMBER, "RISK", P.AMBER_DARK),
            "note":  (P.SLATE_SOFT, P.SLATE, "NOTE", P.SLATE),
        }[kind]
        lines = _wrap(text, 112)
        h = 0.36 + 0.205 * len(lines) + 0.06
        self.need(h + 0.08)
        top = self.y + 0.12
        self._rect(M, top - h, CW, h, bg)
        self._rect(M, top - h, 0.05, h, bar, z=2)
        self._txt(M + 0.18, top - 0.2, lab, 7.5, labc, "bold")
        yy = top - 0.42
        for ln in lines:
            self._txt(M + 0.18, yy, ln, 8.2, P.NAVY)
            yy -= 0.205
        self.y = top - h - 0.22

    def kv_box(self, title: str, rows: list[tuple[str, str]]):
        h = 0.42 + 0.25 * len(rows)
        self.need(h + 0.1)
        top = self.y + 0.12
        self._rect(M, top - h, CW, h, P.BLUE_GRAY)
        self._rect(M, top - 0.05, CW, 0.05, P.TEAL, z=2)
        self._txt(M + 0.18, top - 0.24, title, 8, P.TEAL_DARK, "bold")
        yy = top - 0.5
        for k, v in rows:
            self._txt(M + 0.18, yy, k, 8.3, P.MUTED)
            self._txt(M + 2.9, yy, v, 8.2, P.NAVY, "bold")
            yy -= 0.25
        self.y = top - h - 0.25

    def kpis(self, cards: list[tuple[str, str, str]]):
        n = len(cards)
        gap_ = 0.1
        cw = (CW - gap_ * (n - 1)) / n
        h = 0.7
        self.need(h + 0.1)
        top = self.y + 0.1
        for i, (val, lab, col) in enumerate(cards):
            x = M + i * (cw + gap_)
            self._rect(x, top - h, cw, h, P.BLUE_GRAY)
            self._txt(x + 0.12, top - 0.24, val, 12, col, "bold")
            self._txt(x + 0.12, top - h + 0.18, lab, 7.4, P.MUTED)
        self.y = top - h - 0.25

    def table(self, headers: list[str], rows: list[list[str]], xs: list[float],
              dots: Optional[list[str]] = None, total: Optional[list[str]] = None):
        rh = 0.3
        def header():
            self.need(rh * 2 + 0.1)
            top = self.y + 0.12
            self._rect(M - 0.05, top - rh, CW + 0.1, rh, P.BLUE_GRAY)
            self._rect(M - 0.05, top - rh - 0.02, CW + 0.1, 0.022, P.TEAL, z=2)
            for x, hd in zip(xs, headers):
                self._txt(M + x, top - rh / 2, hd, 7.5, P.NAVY, "bold")
            self.y = top - rh - 0.02
        header()
        for i, row in enumerate(rows):
            if self.y - rh < BOTTOM:
                self._new_page(); header()
            self._rect(M - 0.05, self.y - rh, CW + 0.1, rh, P.RAISED if i % 2 == 0 else P.BLUE_GRAY)
            if dots and dots[i]:
                self._rect(M, self.y - rh / 2 - 0.05, 0.07, 0.1, dots[i], z=2)
            for j, (x, v) in enumerate(zip(xs, row)):
                self._txt(M + x + (0.12 if j == 0 and dots else 0), self.y - rh / 2, v, 7.8,
                          P.NAVY if j < 2 else P.INK)
            self.y -= rh
        if total:
            self._rect(M - 0.05, self.y - rh, CW + 0.1, rh, P.LINE)
            for x, v in zip(xs, total):
                self._txt(M + x, self.y - rh / 2, v, 7.8, P.NAVY, "bold")
            self.y -= rh
        self.y -= 0.25

    def two_boxes(self, left: tuple[str, list[str]], right: tuple[str, list[str]]):
        """Two side-by-side boxes; headings and lines wrap to the box width."""
        bw = (CW - 0.15) / 2
        chars, head_chars = int(bw * 13.5), int(bw * 11.5)
        boxes = [([*_wrap(head, head_chars)], [w for ln in lines for w in _wrap(ln, chars)])
                 for head, lines in (left, right)]
        n = max(0.19 * len(hd) + 0.18 * len(ls) for hd, ls in boxes)
        h = 0.3 + n + 0.1
        self.need(h + 0.1)
        top = self.y + 0.1
        for x, (head, lines), bg, col in ((M, boxes[0], P.BLUE_GRAY, P.NAVY),
                                          (M + bw + 0.15, boxes[1], P.TEAL_SOFT, P.TEAL_DARK)):
            self._rect(x, top - h, bw, h, bg)
            yy = top - 0.18
            for ln in head:
                self._txt(x + 0.12, yy, ln, 8, col, "bold")
                yy -= 0.19
            yy -= 0.04
            for ln in lines:
                self._txt(x + 0.12, yy, ln, 7.8, col)
                yy -= 0.18
        self.y = top - h - 0.22

    def bullets(self, items: list[str], numbered: bool = True):
        for i, it in enumerate(items, 1):
            lines = _wrap(it, 100)
            self.need(0.21 * len(lines) + 0.08)
            mark = f"{i}." if numbered else "•"
            self._txt(M + 0.05, self.y, mark, 8.5, P.TEAL, "bold")
            for ln in lines:
                self._txt(M + 0.32, self.y, ln, 8.5, P.NAVY)
                self.y -= 0.21
            self.y -= 0.07
        self.y -= 0.1

    def image(self, path: str, max_h: float, min_h: float = 1.8):
        """Place an image; shrink it (down to min_h) to finish the page rather than break."""
        import matplotlib.image as mpimg
        img = mpimg.imread(path)
        ih, iw = img.shape[0], img.shape[1]
        w = CW
        h = w * ih / iw
        if h > max_h:
            h = max_h
            w = h * iw / ih
        room = self.y - BOTTOM - 0.1
        if h > room >= min_h:
            h = room
            w = h * iw / ih
        self.need(h + 0.1)
        x = M + (CW - w) / 2
        ax = self.fig.add_axes([x / W, (self.y - h) / H, w / W, h / H])
        ax.imshow(img)
        ax.set_axis_off()
        self.y -= h + 0.2

    def finish(self, pdf, footer_note: str):
        n = len(self.pages)
        for i, (fig, ax) in enumerate(self.pages, 1):
            ax.axhline(y=0.38, xmin=M / W, xmax=1 - M / W, color=P.LINE, linewidth=0.6)
            ax.text(W / 2, 0.22, footer_note if i == 1 else
                    "Generated by Veridis Platform  ·  Confidential — prepared for client use only",
                    fontsize=6.5, color=P.MUTED, ha="center", va="center")
            ax.text(W - M, 0.22, f"{i} / {n}", fontsize=6.5, color=P.MUTED, ha="right", va="center")
            pdf.savefig(fig, dpi=150, facecolor=P.WARM_BG)
            self.plt.close(fig)


# ---------------------------------------------------------------------------
# Interpretation text — derived from the roadmap
# ---------------------------------------------------------------------------

def _phase_meaning(rm, lp) -> str:
    ph = {p.phase_number: p for p in rm.phases}
    out = []
    p1 = ph.get(1)
    if p1 and p1.ecms:
        out.append(
            f"Phase 1 delivers the best return: {len(p1.ecms)} measures costing "
            f"{_compact(lp, p1.total_installed_cost)} gross that cut {p1.total_co2_reduction_tons:,.0f} "
            f"tCO₂e/yr with a {_yr_adj(p1.phase_simple_payback)} payback. These are low-risk "
            "operational and low-disruption improvements that can be approved now.")
    p2 = ph.get(2)
    if p2 and p2.ecms:
        envelope = sorted({e.ecm.name.split(" (")[0].lower() for e in p2.ecms
                           if e.ecm.domain.startswith(("Gebäudehülle", "Envelope"))})
        if envelope:
            names = ", ".join(envelope[:3])
            hp_later = any(e.ecm.scope_impact and e.ecm.scope_impact.name == "SCOPE_1_TO_2"
                           for e in ph.get(3).ecms) if ph.get(3) else False
            out.append(
                f"Phase 2 is the envelope and systems package ({names}) with a longer payback "
                f"({_yrs(p2.phase_simple_payback)}). These are strategic investments that also "
                "improve comfort and reduce maintenance"
                + (" — and they cut the heat load so the Phase 3 heat pump can be smaller."
                   if hp_later else "."))
        else:
            out.append(f"Phase 2 adds {len(p2.ecms)} medium-term investments with a "
                       f"{_yrs(p2.phase_simple_payback)} payback.")
    p3 = ph.get(3)
    if p3 and p3.ecms:
        conv = [e for e in p3.ecms if e.ecm.scope_impact and e.ecm.scope_impact.name == "SCOPE_1_TO_2"]
        if conv:
            out.append(
                f"Phase 3 replaces fossil heating ({conv[0].ecm.name.lower()}, "
                f"{conv[0].implementation_year}), removing most remaining Scope 1 emissions; "
                "its economics depend on the CO₂ price and available subsidies.")
        else:
            out.append(f"Phase 3 completes the deep-retrofit measures ({len(p3.ecms)} measures).")
    return " ".join(out)


def _mac_meaning(rm, lp) -> str:
    ecms = [e for e in rm.all_ecms if e.annual_co2_savings_tons > 0]
    if not ecms:
        return "No measures with positive CO₂ savings."
    neg = [e for e in ecms if e.mac < 0]
    total = sum(e.annual_co2_savings_tons for e in ecms)
    share = sum(e.annual_co2_savings_tons for e in neg) / total * 100 if total else 0
    worst = max(ecms, key=lambda e: e.mac)
    return (
        f"{len(neg)} of {len(ecms)} measures have a negative abatement cost — they save more "
        f"than they cost over their lifetime — and deliver {share:.0f}% of the CO₂ reduction. "
        f"The bars to the right cost money per tonne abated (highest: {worst.ecm.name}, "
        f"{lp.money(worst.mac)}/t); they need a case beyond energy savings: target "
        "commitments, asset value or a carbon price. " + lp.carbon_price_note)


def _target_meaning(rm) -> str:
    st = rm.scope_targets
    if rm.remaining_gap_tons <= 0:
        return ("Your roadmap meets both the Scope 1 and the Scope 2 target through physical "
                "measures alone — no offsets or green tariffs are needed. This is the strongest "
                "position for investor scrutiny and any later target validation.")
    gaps = [f"Scope {k[-1]} falls short by {v['gap_tons']:,.0f} tCO₂e/yr"
            for k, v in st.items() if v["gap_tons"] > 0]
    return ("; ".join(gaps) + " against your planning target. CNZS V2.0 requires progress "
            "reporting and an End-of-Cycle assessment at the end of each target cycle (Chapter 5); "
            "the workbook's barriers & levers section documents what that report needs.")


def _glide_meaning(rm) -> str:
    years = sorted(rm.annual_emissions)
    target = rm.baseline_co2_tons * (1 - rm.portfolio.target_reduction_pct / 100)
    hit = next((y for y in years if rm.annual_emissions[y] <= target), None)
    drops = [(rm.annual_emissions[a] - rm.annual_emissions[b], b) for a, b in zip(years, years[1:])]
    big, big_year = max(drops) if drops else (0, None)
    movers = sorted((e for e in rm.all_ecms if e.implementation_year == big_year),
                    key=lambda e: -e.annual_co2_savings_tons)
    final = rm.annual_emissions[years[-1]]
    txt = (f"Emissions fall from {rm.baseline_co2_tons:,.0f} to {final:,.0f} tCO₂e/yr by "
           f"{years[-1]} ({(1 - final / max(rm.baseline_co2_tons, 1)) * 100:.0f}% lower). ")
    txt += (f"The {rm.portfolio.target_reduction_pct:.0f}% target line is crossed in {hit}. " if hit
            else "The target line is not reached within the plan period. ")
    if big_year and movers:
        txt += (f"The largest single step comes in {big_year} ({big:,.0f} t) from the "
                f"{len(movers)} measure{'s' if len(movers) > 1 else ''} implemented that year"
                + (f" (largest: {movers[0].ecm.name.lower()})." if len(movers) > 1 else "."))
    return txt


def _sbti_meaning(rm) -> str:
    tb = target_basis(rm)
    st = rm.scope_targets
    s1, s2 = st["scope1"]["achieved_pct"], st["scope2"]["achieved_pct"]
    return (f"The results use your {tb['planning_target_pct']:.0f}% planning target per scope; no SBTi "
            f"methodology is applied. The roadmap achieves {s1:.0f}% on Scope 1 and {s2:.0f}% on Scope 2. "
            f"For reference, the SBTi ACA pathway (4.2%/yr) gives {tb['sbti_reference_pct']:.0f}% by "
            f"{tb['target_year']}; an SBTi submission needs targets modelled to the version you submit "
            "under.")


# ---------------------------------------------------------------------------
# German regulatory content
# ---------------------------------------------------------------------------

def _de_building_blocks(doc: _Doc, rm, lp, bd: dict, b, today: date):
    from src.de.regulatory import BOILER_TYPICAL_LIFE_YEARS, NO_PV_EXPLAINER, epc_after_lines

    wp = bd["waermeplan"]
    gen = next((e for e in rm.all_ecms if e.building is b and e.ecm.ecm_id == bd["heat_generator"]), None)

    doc.section(f"GModG — Building Modernisation Act (formerly GEG)  ·  {bd['building']}")
    for st_ in bd["heating_law_path"]:
        doc.para(f"{st_['year'] or '—'} · {st_['ref']}: {st_['text']}", size=8.2)
    hp = bd["heat_planning"]
    doc.para("Municipal heat planning"
             + (f" — {wp.municipality} (suggested by postcode)" if wp.municipality else "")
             + f", analysis date {hp['analysis_date']:%d %b %Y}:", size=8.2)
    for f in (hp["plan"], hp["designation"], hp["connection"]):
        doc.para(f"• {f.line()} {'Evidence' if f.verified else 'Verify at'}: {f.source}",
                 size=8, color=P.MUTED)
    doc.para(f"Heating pathway modelled: {hp['pathway_basis']}", size=8.2)

    fuel = {"natural_gas": "gas", "heating_oil": "oil", "lpg": "LPG"}.get(b.heating_carrier)
    if fuel and gen is not None:
        lost = gen.beg_subsidy_eur + gen.isfp_bonus_eur
        quota = (f"If it is replaced like-for-like with a {fuel} boiler instead, the new boiler "
                 "must draw a rising share of green fuel (10% from 2029 to 60% from 2040, "
                 "GModG §43) — a fuel-cost risk on top of the CO₂ price.")
        age = (f"Your {fuel} boiler is {b.boiler_age_years} years old"
               + (f" — beyond a typical {BOILER_TYPICAL_LIFE_YEARS}-year service life (not a legal "
                  "limit since the GModG repealed the 30-year rule)"
                  if b.boiler_age_years >= BOILER_TYPICAL_LIFE_YEARS else "")
               + ".")
        doc.callout("risk", f"{age} If it fails before the planned replacement in "
                            f"{gen.implementation_year}, an unplanned replacement would likely "
                            f"forfeit about {_compact(lp, lost)} of BEG funding (applications "
                            f"must precede contracts). {quota}")

    doc.section("BEG — Federal funding for efficient buildings")
    funded = sorted((e for e in rm.all_ecms if e.building is b and e.beg_subsidy_eur > 0),
                    key=lambda e: -e.beg_subsidy_eur)
    gross = sum(e.installed_cost for e in rm.all_ecms if e.building is b)
    beg = bd["beg_total_eur"] + bd["isfp_total_eur"]
    doc.para(f"{lp.money(bd['beg_total_eur'])} in BEG EM subsidies across {len(funded)} measures"
             + (f", plus {lp.money(bd['isfp_total_eur'])} iSFP bonus" if bd["isfp_total_eur"] else "")
             + ". Largest: " + ", ".join(f"{e.ecm.name} {lp.money(e.beg_subsidy_eur)} "
                                         f"({e.beg_rate_pct:.0f}%)" for e in funded[:3]) + ".")
    meaning = (f"{_compact(lp, beg)} in federal subsidies reduces the gross investment by "
               f"{beg / gross * 100 if gross else 0:.0f}%. BEG applications must be submitted "
               "BEFORE signing contracts with installers, and a BAFA-listed "
               "Energieeffizienz-Experte must prepare the application and supervise the work.")
    if not b.has_isfp:
        potential = sum(e.installed_cost * e.ecm.beg_funded_share *
                        min(5.0, 70.0 - e.beg_rate_pct) / 100
                        for e in rm.all_ecms if e.building is b and e.ecm.isfp_bonus and e.beg_rate_pct > 0)
        if potential > 0:
            meaning += (f" An iSFP (Sanierungsfahrplan) would add about {_compact(lp, potential)} "
                        "through the +5% bonus where eligible.")
    doc.callout("means", meaning)

    doc.section("Energy benchmark and EPBD minimum energy performance standards")
    from src.de.regulatory import REGULATORY_RULES
    m = bd["meps"]
    with_pv, no_pv = epc_after_lines(bd)
    doc.para(f"Benchmark (modelled): {m.benchmark} {with_pv} "
             f"({bd['primary_eui_after']:,.0f} kWh/m²). {no_pv} "
             f"({bd['primary_eui_after_no_pv']:,.0f} kWh/m²). {NO_PV_EXPLAINER}")
    if m.finding:
        doc.callout("risk" if m.status == "above threshold" else "means",
                    f"{m.headline} {m.finding}")
    else:
        doc.callout("means", m.headline + " To verify: "
                    + " ".join(f"({i}) {v}" for i, v in enumerate(m.verify, 1)))
    for k in m.rule_keys:
        r = REGULATORY_RULES.get(k)
        if r:
            doc.para(f"Source — {r.name}: {r.jurisdiction}; {r.version}; effective {r.effective}; "
                     f"status: {r.status}; {r.source}.", size=7.4, color=P.MUTED)
    doc.para(f"Analysis date {m.analysis_date:%d %b %Y}.", size=7.4, color=P.MUTED)


def _screening_building_block(doc: _Doc, rm, lp, bd: dict) -> None:
    """Single European site outside Germany: what was and was not assessed."""
    from src.country import country
    cov = bd["coverage"]
    doc.section(f"{country(bd['country']).name} — engineering screening  ·  {bd['building']}")
    doc.para("Measure physics with site-supplied tariffs, emission factors and installed costs. "
             "German factors, grants, benchmarks, heat planning and rules are not applied.")
    so = bd.get("screening_only", [])
    if so:
        doc.para("Screening only (no installed cost; energy/CO₂ applied alone to the baseline; "
                 "outside all totals): " + ", ".join(f"{m['id']} {m['name']} {m['co2_t']:.1f} t/yr"
                                                       for m in so) + ".", size=8)
    doc.callout("means", f"{cov.rollup_note} Funding not assessed. Local regulatory checks not "
                         "assessed. Benchmarks not assessed.")


def _coverage_section(doc: _Doc, rm) -> None:
    """Country and assessment coverage — same record as the app, workbook and JSON."""
    from src.scenario import coverage_rows, scenario_record
    rec = scenario_record(rm)
    rows = coverage_rows(rec)
    doc.section("Country and assessment coverage")
    doc.para(rec["rollup"].get("text", ""), size=8.2)
    short = {"localised": "full", "screening": "screen", "site-supplied": "site",
             "missing input": "MISSING", "not assessed": "n/a"}
    body = [[r[0][:22], r[1].split(" (")[-1].rstrip(")"),
             *[short.get(v, v) for v in r[5:10]], r[10], str(r[11])] for r in rows[1:]]
    doc.table(["Site", "Ctry", "Eng.", "Bench.", "Tariffs", "Funding", "Regul.", "Totals", "Missing"],
              body, [0, 1.75, 2.3, 2.95, 3.6, 4.25, 4.95, 5.6, 6.2])
    doc.para("full = localised national data and rules · screen = measure physics with site data · "
             "site = site-supplied with sources · n/a = not assessed (Funding not assessed / Local "
             "regulatory checks not assessed) · MISSING = cannot calculate. Sources and missing "
             "inputs: workbook 'Coverage & Location' and the scenario file.", size=7.4, color=P.MUTED)
    for fx in rec["exchange_rates"]:
        doc.para(f"Exchange rate: 1 {fx['currency']} = {fx['rate']:g} {fx['reporting']} "
                 f"({fx['basis']}, {fx['as_of']}).", size=7.4, color=P.MUTED)


def _de_portfolio_blocks(doc: _Doc, rm, lp, today: date):
    ld = rm.locale_details
    all_bds = ld["buildings"]
    bds = [d for d in all_bds if d.get("workflow", "de") == "de"]
    by_name = {b.name: b for b in rm.portfolio.buildings}
    from src.de.regulatory import BOILER_TYPICAL_LIFE_YEARS
    old = [b.name for b in rm.portfolio.buildings if b.is_germany
           and b.heating_carrier in ("natural_gas", "heating_oil", "lpg")
           and b.boiler_age_years >= BOILER_TYPICAL_LIFE_YEARS]
    inspections = [(d["building"], st_["year"]) for d in bds for st_ in d["heating_law_path"]
                   if st_["ref"] == "GModG §60b" and st_["year"]]
    meps_find = [d for d in bds if d["meps"].is_finding and d["meps"].status == "above threshold"]
    meps_verify = [d for d in bds if d["meps"].status == "verification required"]

    doc.section("Regulatory position (Germany)"
                + (f" — {len(bds)} of {len(all_bds)} sites" if len(bds) != len(all_bds) else ""))
    doc.para("Since 29 Jul 2026 the Gebäudemodernisierungsgesetz (GModG) has repealed the former "
             "GEG 65% renewable-heat rule, the 30-year boiler limit and the 2044 end date. New "
             "gas/oil boilers must instead draw rising green-fuel shares (10% from 2029 to 60% "
             "from 2040); heat pumps and district heating carry no quota. Each building's "
             "heating pathway is labelled as a verified WPG §26 designation or a scenario "
             f"assumption. {lp.money(ld['beg_total_eur'])} in BEG EM subsidies across the "
             + ("German sites" if len(bds) != len(all_bds) else "portfolio")
             + (f", plus {lp.money(ld['isfp_total_eur'])} iSFP bonus" if ld["isfp_total_eur"] else "")
             + ". Benchmark bands are modelled and shown with / without on-site PV credit; use the "
               "value without PV credit for financing and due diligence.")
    short = {"H05": "H₂-ready boiler", "H06": "Heat pump", "H07": "Hybrid HP", "H08": "District heat"}
    rows = []
    for d in all_bds:
        g = d["heat_generator"]
        if d.get("workflow") == "eu_screening":
            rows.append([d["building"][:28], "—", "not assessed",
                         f"{short.get(g[7:], g[7:])} ({d['heat_generator_year']})" if g else "—",
                         "n/a", "not assessed"])
            continue
        rows.append([
            d["building"][:28], str(next(n.din_zone for n, b in zip(rm.normalized_buildings,
                                                                    rm.portfolio.buildings)
                                         if b.name == d["building"])),
            f"{d['epc_before']} → {d['epc_after']} / {d['epc_after_no_pv']}",
            f"{short.get(g[7:], g[7:])} ({d['heat_generator_year']})" if g else "—",
            "/".join({"confirmed": "✓", "not verified": "?", "scenario assumption": "A",
                      "not applicable": "–", "not assessed": "n/a"}[d["heat_planning"][k].state]
                     for k in ("plan", "designation", "connection")),
            lp.money(d["beg_total_eur"]),
        ])
    doc.table(["Building", "Zone", "Benchmark (PV/no PV)", "Heating measure", "Plan/Area/Conn.", "BEG"],
              rows, [0, 1.85, 2.3, 3.75, 4.95, 6.25])
    risks = []
    if old:
        risks.append(f"Boilers beyond a typical {BOILER_TYPICAL_LIFE_YEARS}-year service life at "
                     f"{', '.join(old)}: no legal replacement deadline, but a breakdown before the "
                     "scheduled heating measure forces an unplanned replacement that would likely "
                     "forfeit its BEG funding.")
    if inspections:
        risks.append("GModG §60b heating inspection due at "
                     + ", ".join(f"{n} ({y})" for n, y in inspections) + ".")
    if meps_find:
        risks.append(f"EPBD MEPS: {', '.join(d['building'] for d in meps_find)} above the national "
                     "threshold on their Energieausweis — see the building pages.")
    if risks:
        doc.callout("risk", " ".join(risks))
    doc.para("Heat planning (Plan/Area/Conn.): ✓ confirmed · ? not verified · A scenario assumption. "
             "A postcode match only suggests the municipality."
             + (" Sites outside Germany: benchmarks, BEG, heat planning and German rules not "
                "applied (n/a) — see 'Country and assessment coverage'." if len(bds) != len(all_bds) else ""),
             size=7.4, color=P.MUTED)
    if meps_verify:
        doc.callout("means", f"EPBD MEPS: no building-level finding for {len(meps_verify)} of "
                             f"{len(bds)} buildings — no national threshold is in force in German law "
                             "and/or the Energieausweis is missing. The modelled benchmark band does "
                             "not establish a renovation obligation; see what to verify per building.")


# ---------------------------------------------------------------------------
# Budget scenario (same FundedPackage object as the app and workbook)
# ---------------------------------------------------------------------------

def _budget_scenario(doc: "_Doc", rm, lp) -> None:
    fp = rm.funded_package
    m = lp.money
    multi = len(rm.portfolio.buildings) > 1
    doc.section(f"Budget scenario — {fp.budget_period}")
    doc.para(f"Within your {m(fp.budget_gross)} budget, {len(fp.funded_measures)} measures can be "
             f"implemented for {m(fp.total_gross_cost)} gross capex "
             f"({m(max(fp.headroom, 0))} headroom). The gross budget is tested against gross capex; savings below "
             "are recalculated for this package alone, stacked sequentially, so they are lower "
             "than the full roadmap's.", color=P.NAVY)
    if fp.planning_note:
        doc.para(fp.planning_note, size=8, color=P.MUTED)
    from src.budget import short_id
    if fp.funded_measures:
        rows = [[_fit(f"{short_id(a.ecm.ecm_id)} {a.ecm.name}", 52 if not multi else 34)
                 + (" · " + _fit(a.building.name, 16) if multi else ""),
                 m(a.installed_cost), f"{fp.energy_of(a):,.0f}",
                 f"{a.annual_co2_savings_tons:,.2f}"]
                for a in fp.funded_measures]
        doc.table(["Funded measure", "Gross capex", f"{fp.energy_unit.split('/')[0]}/yr saved",
                   "tCO₂e/yr"], rows,
                  [0, 3.7, 4.95, 6.2],
                  total=["TOTAL", m(fp.total_gross_cost), f"{fp.funded_energy_savings:,.0f}",
                         f"{fp.funded_co2_savings_t:,.2f}"])
    kind = "Grant" if lp.is_de else "Incentive"
    doc.para(f"These measures may qualify for {m(fp.total_estimated_grants)} in "
             f"{fp.incentive_label}. Net capex if incentives are realised: {m(fp.net_cost_after_grants)}. "
             f"{kind} eligibility requires verification — see Next Steps.")
    pct = min(fp.target_achieved_pct, 100.0)
    if fp.target_gap_t > 0:
        doc.para(f"The funded package achieves {pct:.0f}% of your planning target. The remaining "
                 f"{fp.target_gap_t:,.1f} tCO₂e gap requires the full roadmap measures.")
    else:
        doc.para(f"The funded package achieves 100% of your planning target "
                 f"({fp.funded_co2_savings_t:,.1f} of {fp.target_t:,.1f} tCO₂e/yr).")
    if fp.deferred_measures:
        names = ", ".join(f"{short_id(a.ecm.ecm_id)} ({m(a.installed_cost)})" for a in fp.deferred_measures[:8])
        whole = [b.label for b in fp.bundles if not b.funded and len(b.member_ids) > 1]
        doc.para(f"Deferred within the budget period: {names}"
                 + (" …" if len(fp.deferred_measures) > 8 else "") + "."
                 + (f" Deferred as complete bundles with their prerequisites: {', '.join(whole)}."
                    if whole else ""),
                 color=P.MUTED)
    for u in fp.urgent:
        doc.callout("risk", f"ATTENTION: {short_id(u.measure.ecm.ecm_id)} {u.measure.ecm.name} "
                            f"({u.measure.building.name}) has a regulatory deadline of "
                            f"{u.deadline_year} ({u.rule.name}) but falls outside the current "
                            f"budget. Shortfall: {m(u.shortfall)}.")
    for note in fp.former_deadlines:
        doc.callout("note", note)


# ---------------------------------------------------------------------------
# Next steps
# ---------------------------------------------------------------------------

def _next_steps(rm, lp, today: date) -> list[str]:
    ph = {p.phase_number: p for p in rm.phases}
    p1, p2 = ph.get(1), ph.get(2)
    steps = []
    if lp.is_de:
        all_bds = rm.locale_details["buildings"]
        bds = [d for d in all_bds if d.get("workflow", "de") == "de"]
        de_blds = [b for b in rm.portfolio.buildings if b.is_germany]
        for d in bds:
            for st_ in d["heating_law_path"]:
                if st_["ref"] == "GModG §60b" and st_["year"]:
                    steps.append(f"Book the GModG §60b heating inspection and optimisation at "
                                 f"{d['building']} (due by {st_['year']}; covered by H04).")
        if p1 and p1.ecms:
            steps.append(f"Approve the Phase 1 measures ({_compact(lp, p1.total_installed_cost)} gross capex, "
                         f"{_yr_adj(p1.phase_simple_payback)} payback on net capex) — operational and low-disruption "
                         "improvements that need no structural work.")
        if bds:
            steps.append("Engage a BAFA-listed Energieeffizienz-Experte to prepare the BEG applications "
                         "for Phase 1 at the German sites — before signing any installer contract.")
        fp = getattr(rm, "funded_package", None)
        if fp is not None and fp.total_estimated_grants > 0:
            steps.append(f"Verify grant eligibility for the funded package "
                         f"({lp.money(fp.total_estimated_grants)} estimated BEG/iSFP): rates follow "
                         "the BEG EM rules applied for from 21 Jul 2026 (iSFP bonus only above "
                         "€30,000 eligible cost); eligible-cost caps are not modelled.")
        if de_blds and not all(b.has_isfp for b in de_blds):
            steps.append("Commission an iSFP (individueller Sanierungsfahrplan) to unlock the +5% BEG "
                         "bonus on subsequent phases where eligible (the iSFP is primarily a "
                         "residential instrument — confirm eligibility first).")
        if p2 and p2.ecms:
            env = [e for e in p2.ecms if e.ecm.domain.startswith("Gebäudehülle")]
            steps.append("Begin planning the Phase 2 " + ("envelope work" if env else "measures")
                         + f" ({p2.start_year}–{p2.end_year}) — lead times for façade and window work "
                         "are typically 6–12 months.")
        unverified = [d for d in bds if d["heat_generator"]
                      and not d["heat_planning"]["designation"].verified]
        if unverified:
            steps.append("Before committing to the heating measure, verify for "
                         + ", ".join(d["building"] for d in unverified)
                         + ": whether the municipal Wärmeplan is published, whether a WPG §26 "
                           "designation covers the site, and whether the network operator offers "
                           "a connection — the modelled pathway is otherwise a scenario assumption.")
        verify = [d for d in bds if d["meps"].status == "verification required"]
        if verify:
            steps.append("Obtain the Energieausweis for "
                         + ", ".join(d["building"] for d in verify)
                         + " and track Germany's transposition of EPBD Art. 9 (no national "
                           "non-residential threshold yet) — a MEPS obligation can only be "
                           "assessed against both.")
        for d in all_bds + rm.locale_details.get("excluded_sites", []):
            if d.get("workflow") != "eu_screening":
                continue
            cov = d["coverage"]
            if cov.missing_inputs:
                steps.append(f"Supply the {len(cov.missing_inputs)} missing input(s) for {d['building']} "
                             "(workbook 'Coverage & Location') — measures without them are "
                             "outside the totals.")
            steps.append(f"Confirm local funding and regulatory requirements for {d['building']} "
                         "with a local adviser — Funding not assessed; Local regulatory checks "
                         "not assessed.")
    else:
        if p1 and p1.ecms:
            steps.append(f"Approve the Phase 1 measures ({_compact(lp, p1.total_installed_cost)} gross capex, "
                         f"{_yr_adj(p1.phase_simple_payback)} payback on net capex) — low-risk operational improvements.")
        steps.append("Apply for utility rebates and confirm any federal solar credit with a tax adviser before "
                     "procurement — most rebates require pre-approval.")
        fp = getattr(rm, "funded_package", None)
        if fp is not None and fp.total_estimated_grants > 0:
            steps.append(f"Verify incentive eligibility for the funded package "
                         f"({lp.money(fp.total_estimated_grants)} estimated: "
                         f"{lp.money(fp.total_beg)} {fp.incentive_parts[0]}, "
                         f"{lp.money(fp.total_isfp)} {fp.incentive_parts[1].lower()}) — credit "
                         "rates and rebate amounts are typical values from the measure database, "
                         "not quotes; they never count against the gross budget.")
        if p2 and p2.ecms:
            steps.append(f"Commission an investment-grade audit for Phase 2 ({p2.start_year}–"
                         f"{p2.end_year}) to firm up costs and savings before capital approval.")
        steps.append("Check electrical service capacity ahead of electrification measures.")
    if rm.remaining_gap_tons > 0:
        steps.append("Document barriers and levers for the remaining planning-target gap in the annual "
                     "progress report (see the workbook).")
    return steps


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def generate_exec_memo(roadmap: DecarbRoadmap, output_path: str,
                       as_of: Optional[date] = None) -> str:
    import matplotlib
    # Two "$" in one line (e.g. "$3.7M gross → $3.3M net") would otherwise be
    # rendered as mathtext and the dollar signs swallowed
    with matplotlib.rc_context({"text.parse_math": False}):
        return _generate_exec_memo(roadmap, output_path, as_of)


def _carbon_section(doc: "_Doc", rm, lp) -> None:
    """Base result, carbon effect and the assumptions behind it (src/carbon.py)."""
    port = rm.portfolio
    icp = port.internal_carbon is not None
    doc.section("How carbon cost affects the financial case")

    def cell(v, kind, change):
        if v is None:
            return "N/A"
        if kind == "years":
            if change and abs(v) < 0.05:
                return "0.0 yr"
            return f"{v:+.1f} yr" if change else ("> 50 yr" if v >= 50 else f"{v:.1f} yr")
        v = round(v)
        return ("+" if change and v > 0 else "") + lp.money(v)
    heads = ["", "Base case", "Add: CO₂ cost", "Financial case"] + (["Add: internal", "With sensitivity"] if icp else [])
    xs = [0, 2.3, 3.2, 4.1, 5.0, 6.1] if icp else [0, 2.8, 4.1, 5.4]
    for title, c in (("Funded package", carbon.funded_case(rm)), ("Full roadmap", carbon.full_case(rm))):
        if c is None:
            continue
        doc.para(title + ":", size=8.5, color=P.NAVY)
        doc.table(heads, [[lab] + [cell(v[i], kind, i in (1, 3)) for i in range(len(heads) - 1)]
                          for lab, kind, v in c.rows(port.target_year)], xs)
    doc.para("Base case: tariffs as entered. Payback is net capex ÷ year-1 savings; NPV is over measure lives, after "
             "maintenance. Carbon prices do not change energy, emissions or the MWh to procure."
             + (" The internal price is a planning sensitivity, not part of the financial case." if icp else ""),
             size=8, color=P.MUTED)
    for a in carbon.carbon_assumptions(rm):
        doc.para(f"• {a.item}: {a.value} [{a.status}]" + (f". {a.source}" if a.source else ""), size=7.8, color=P.MUTED)


def _federal_section(doc: "_Doc", rm, lp) -> None:
    """Federal solar credit: eligibility, amount, sensitivity, open checks (src/us_credits.py)."""
    from src import us_credits as uc
    doc.section("Federal solar credit and other incentives")
    for title, ms in uc.views(rm):
        fed, reb = uc.incentive_split(ms)
        doc.para(f"{title}: federal solar credit {lp.money(fed)}; utility rebates {lp.money(reb)} (estimates)",
                 size=8.5, color=P.NAVY)
    for a in uc.federal_rows(rm):
        doc.para(f"• {a.item}: {a.value} [{a.status}]" + (f". {a.source}" if a.source else ""),
                 size=7.8, color=P.MUTED)
    for title, ms in uc.views(rm):
        rows = uc.sensitivity_rows(ms, rm.portfolio, lp.money)
        if rows:
            doc.para(f"{title}, user-entered credit sensitivity (not in the base case):", size=8.5, color=P.NAVY)
            doc.table(["", "Base case", "With sensitivity"], rows, [0, 2.8, 4.6])
    if uc.solar_measures(rm.all_ecms):
        doc.para("The app cannot determine: " + " ".join(uc.OPEN_CHECKS), size=7.8, color=P.MUTED)


def _handoff_note(rm) -> str:
    """The RE Procurement handoff in one line — same records and numbers as the app and workbook."""
    from src.output.summary_text import handoffs, imports_mwh
    funded, full = handoffs(rm)
    if not full:
        return ""
    parts = [f"{h['scenario_id']} ({label}) {imports_mwh(h):,.3f} MWh/yr"
             for h, label in ((funded, "funded package"), (full, "full roadmap")) if h]
    return (f"RE Procurement handoff — forecast grid imports after on-site generation, "
            f"{full['target_year']}: " + "; ".join(parts) + f" · load at {'; '.join(s['location_text'] for s in full['sites'])}. "
            "The scenario ID links this memo to the workbook and the procurement comparison.")


def _generate_exec_memo(roadmap: DecarbRoadmap, output_path: str,
                        as_of: Optional[date] = None) -> str:
    from matplotlib.backends.backend_pdf import PdfPages
    from src.mac_curve import generate_mac_curve
    from src.output.glide_path import generate_glide_path

    rm, port = roadmap, roadmap.portfolio
    lp = profile_for(port.locale)
    today = as_of or date.today()
    hl = compute_highlights(rm, as_of=today)
    de = lp.is_de

    tmp = tempfile.mkdtemp(prefix="memo_")
    mac_png, glide_png = os.path.join(tmp, "mac.png"), os.path.join(tmp, "glide.png")
    generate_mac_curve(rm.all_ecms, mac_png, title="Marginal abatement cost curve",
                       currency=lp.currency, figsize=(14, 5.6))
    generate_glide_path(rm, glide_png, title="Emissions glide path — Scope 1 + Scope 2")

    doc = _Doc(port.client_name, today)
    doc.title(port.client_name,
              f"Scope 1 + 2 Decarbonization Roadmap  ·  {port.base_year} baseline → "
              f"{port.target_year} target  ·  {len(port.buildings)} building(s)")

    # ── Financial highlights ──────────────────────────────────────────
    fc, ff = carbon.full_case(rm), carbon.funded_case(rm)
    pb = lambda c: "N/A" if c.payback() is None else _yrs(c.payback())          # noqa: E731
    rows = []
    for title, c in ((("Funded package", ff),) if ff else ()) + (("Full roadmap", fc),):
        rows += [(f"{title}: {GROSS_LABEL.lower()}", lp.money(c.gross)),
                 (f"{title}: estimated incentives",
                  f"{lp.money(c.incentives)}  →  net if realised {lp.money(c.net)}")]
    rows += [
        ("Full roadmap: annual savings, year 1",
         f"{lp.money(fc.annual)} = {lp.money(fc.annual_base)} energy + {lp.money(fc.annual_reg)} CO₂ cost avoided"
         if de else f"{lp.money(fc.annual)} energy cost"),
        ("Full roadmap: payback on net capex", pb(fc)),
        (f"Full roadmap: NPV over measure lives, {port.discount_rate * 100:g}%", lp.money(fc.npv)),
    ]
    if de and port.carbon_cost_enabled and round(hl.co2_cost_no_action):
        rows.append(("CO₂ cost without action",
                     f"{_compact(lp, hl.co2_cost_no_action)} cumulative {hl.exposure_from}–"
                     f"{hl.exposure_to} (cost added to tariffs as entered)"))
    doc.kv_box("FINANCIAL HIGHLIGHTS", rows)
    handoff = _handoff_note(rm)
    if handoff:
        doc.para(handoff, size=7.6, color=P.MUTED, chars=125)

    st = rm.scope_targets
    # from the unrounded tonnes, so the KPI, phase total and glide-path text agree
    red_pct = 100 * rm.total_co2_reduction_tons / max(rm.baseline_co2_tons, 1)
    kp = [
        (f"{rm.baseline_co2_tons:,.0f} tCO₂e/yr", "Baseline emissions (Scope 1+2)", P.NAVY),
        (f"{red_pct:.0f}%",
         f"Reduction · S1 {st['scope1']['achieved_pct']:.0f}% / S2 {st['scope2']['achieved_pct']:.0f}%",
         P.TEAL),
    ]
    if de and len(port.buildings) == 1:
        d0 = rm.locale_details["buildings"][0]
        kp.append((f"{d0['epc_before']} → {d0['epc_after_no_pv']}",
                   f"EPC without PV credit ({d0['epc_after']} with PV)", P.SLATE))
    else:
        kp.append((f"{rm.baseline_scope1_tons:,.0f} / {rm.baseline_scope2_tons:,.0f} t",
                   f"Scope 1 ({lp.scope1_label}) / Scope 2", P.SLATE))
    doc.kpis(kp)

    _carbon_section(doc, rm, lp)
    if not de:
        _federal_section(doc, rm, lp)

    # ── Phase summary + MAC ───────────────────────────────────────────
    doc.section("Phase summary")
    prows, dots = [], []
    for p in rm.phases:
        c = carbon.financial_case(p.ecms, port)
        prows.append([p.phase_name, f"{p.start_year}–{p.end_year}", str(len(p.ecms)),
                      lp.money(c.gross), lp.money(c.incentives), lp.money(c.net),
                      f"{p.total_co2_reduction_tons:,.0f}", pb(c).replace(" years", " yr")])
        dots.append(P.PHASE.get(p.phase_number))
    doc.table(["Phase", "Years", "ECMs", "Gross capex", "Est. incentives", "Net if realised",
               "CO₂ t/yr", "Payback"], prows,
              [0, 1.75, 2.5, 3.0, 3.85, 4.85, 5.8, 6.45], dots=dots,
              total=["TOTAL", "", str(len(rm.all_ecms)), lp.money(fc.gross), lp.money(fc.incentives),
                     lp.money(fc.net), f"{rm.total_co2_reduction_tons:,.0f}", pb(fc).replace(" years", " yr")])
    doc.callout("means", _phase_meaning(rm, lp))
    if getattr(rm, "funded_package", None) is not None:
        _budget_scenario(doc, rm, lp)
    doc.image(mac_png, max_h=3.0)
    doc.callout("means", _mac_meaning(rm, lp))

    # ── Targets + glide path ──────────────────────────────────────────
    doc.section("Target achievement — Scope 1 and Scope 2 (your planning target)")
    doc.para(target_basis(rm)["summary"])
    for key, label in (("scope1", f"Scope 1 ({lp.scope1_label})"),
                       ("scope2", f"Scope 2 ({lp.scope2_label})")):
        t = st[key]
        doc.para(f"{label}: target −{t['target_pct']:.0f}% ({t['target_tons']:,.0f} t/yr) · achieved "
                 f"{t['achieved_pct']:.1f}% ({t['achieved_tons']:,.0f} t) · "
                 + ("met" if t["gap_tons"] <= 0 else f"gap {t['gap_tons']:,.0f} t"))
    doc.callout("means" if rm.remaining_gap_tons <= 0 else "risk", _target_meaning(rm))
    doc.image(glide_png, max_h=3.2)
    doc.callout("means", _glide_meaning(rm))

    doc.section("SBTi reference — informational, not applied")
    cmp = rm.sbti_target_comparison
    doc.two_boxes(
        ("V1.3.1 — " + cmp["v1"]["status"],
         [f"ACA reference: {cmp['v1']['total_required_pct']:.0f}% by {port.target_year} "
          f"(4.2%/yr × {max(port.target_year - port.base_year, 0)} yrs; reference, not a requirement)",
          "1.5°C-aligned Scope 1+2; combined target permitted if each scope meets it (C20)",
          cmp["v1"]["source"]]),
        ("V2.0 — " + cmp["v2"]["status"],
         ["Separate Scope 1 AND Scope 2 targets; 5-year targets from the most recent base year",
          "No annual rate stated in the transition guide — no V2.0 target computed",
          cmp["v2"]["source"]]))
    doc.callout("means", _sbti_meaning(rm))
    cat = sbti_required_targets(port.sbti_category) + "."
    ns = rm.neutralization_schedule
    if ns:
        cat += (f" Ongoing-emissions responsibility (CNZS V2.0 Ch. 6): at least "
                f"{ns['target_2035_tons']:,.0f} tCO₂e in 2035 (1% of {ns['footprint_tons']:,.0f} t), "
                f"~{ns['target_2040_tons']:,.0f} t in 2040, 100% of residual emissions by "
                f"{ns['net_zero_year']} — long-lived removals for long-lived GHGs, not avoidance credits.")
    doc.para(f"{port.sbti_category.value}: {cat}")
    doc.para("This roadmap serves as the Scope 1 and Scope 2 building emissions component of "
             f"{port.client_name}'s SBTi V2.0 transition plan. It should be integrated with your "
             "broader corporate transition plan covering Scope 3 and other emission sources.",
             color=P.NAVY, style="italic")

    # ── German regulatory position (German sites only) ────────────────
    de_sites = [d for d in rm.locale_details.get("buildings", []) if d.get("workflow", "de") == "de"] if de else []
    mixed = de and len(de_sites) != len(rm.locale_details.get("all_sites", port.buildings))
    if de:
        if len(port.buildings) == 1:
            bd0 = rm.locale_details["buildings"][0]
            if bd0.get("workflow") == "eu_screening":
                _screening_building_block(doc, rm, lp, bd0)
            else:
                _de_building_blocks(doc, rm, lp, bd0, port.buildings[0], today)
        elif de_sites:
            _de_portfolio_blocks(doc, rm, lp, today)
        if de_sites:
            doc.section("Energy audit obligation" + (" (German sites)" if mixed else ""))
            doc.para("This roadmap is structured to satisfy DIN EN 16247-1 for the Energieauditpflicht "
                     "(EU EED Art. 8). Values flagged as assumptions in the workbook should be confirmed "
                     "by a BAFA-listed Energieeffizienz-Experte before funding applications.")
    _coverage_section(doc, rm)

    # ── Next steps + assumptions ──────────────────────────────────────
    doc.section("Recommended next steps")
    doc.bullets(_next_steps(rm, lp, today))
    doc.section("Key assumptions")
    assume = ([
        f"Energy balance: DIN V 18599; EPC classes A+–H; GEG Anlage 4 primary energy factors",
        "Emission factors (kg CO₂/kWh): gas 0.1814 per billed kWh (EBeV 2030 Annex 2); UBA grid 0.380, oil 0.266",
        "CO₂ cost: see 'How carbon cost affects the financial case'",
        "Funding: BEG EM (BAFA/KfW) deducted; iSFP +5% only on eligible cost above €30,000 (from 21 Jul 2026)",
        f"Discount rate {port.discount_rate * 100:.0f}%; useful life per measure (VDI 2067-based)",
        "Savings stacked sequentially (phase, then MAC); heat pumps at SCOP 3.0 (≤55 °C) / 2.5",
        "Costs are estimates from the Veridis German Locale Spec — confirm with contractor quotes",
    ] if de else [
        "Benchmark: ASHRAE 90.1-2022 / CBECS 2018",
        "Emission factors: EPA eGRID 2022 subregions; gas 0.00531 tCO₂e/therm",
        "Cost basis: RSMeans 2024 regional cost factors",
        f"Discount rate {port.discount_rate * 100:.0f}%; NPV over each measure's useful life",
        "Federal tax credits: solar only, and only where §48E eligibility is established; otherwise $0",
        "Interaction effects: compound reduction on shared end uses",
    ])
    if de and not de_sites:
        assume = [a for a in assume if a.startswith(("Discount rate", "Savings stacked"))]
        assume[-1] = "Savings stacked sequentially (phase, then MAC)"
    elif mixed:
        assume = [("German sites — " + a) if not a.startswith("Discount") else a for a in assume]
    if de and (mixed or not de_sites):
        assume.append("Sites outside Germany: site-supplied tariffs, emission factors, installed "
                      "costs, PV/solar yields and SCOP, each with its source (workbook 'Coverage & "
                      "Location'). German factors, CO₂ price, grants, benchmarks and rules are not "
                      "applied. End-use split: generic building-type profiles (screening assumption).")
    doc.bullets(assume, numbered=False)

    footer = ("Generated by Veridis Platform  ·  German ECM database v1.0  ·  EBeV and UBA emission factors  ·  "
              "DIN V 18599 / GEG 2024" if de else
              "Generated by Veridis Platform  ·  ECM database v1.0  ·  EPA eGRID 2022  ·  CBECS 2018")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with PdfPages(output_path) as pdf:
        doc.finish(pdf, footer)
    for f in (mac_png, glide_png):
        os.unlink(f)
    os.rmdir(tmp)
    return output_path
