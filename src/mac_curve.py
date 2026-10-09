"""
Marginal Abatement Cost (MAC) curve generator.

generate_mac_curve: Renders a waterfall bar chart to a file and returns the path.
mac_curve_data:     Returns structured data for the chart without rendering.
"""

from __future__ import annotations
from src.models import AppliedECM
from src.output import palette as P

PHASE_COLORS: dict[int, str] = dict(P.PHASE)   # teal / slate / amber
_DEFAULT_COLOR = P.FAINT


def mac_curve_data(applied_ecms: list[AppliedECM]) -> list[dict]:
    """Return sorted MAC curve data without rendering.

    Each entry: {ecm_id, name, mac, co2_savings, cumulative_co2, phase, color}
    Only ECMs with positive CO2 savings are included.
    """
    positive = [e for e in applied_ecms if e.annual_co2_savings_tons > 0]
    sorted_ecms = sorted(positive, key=lambda e: e.mac)

    records = []
    cumulative = 0.0
    for e in sorted_ecms:
        records.append({
            "ecm_id":        e.ecm.ecm_id,
            "name":          e.ecm.name,
            "mac":           e.mac,
            "co2_savings":   e.annual_co2_savings_tons,
            "cumulative_co2": cumulative + e.annual_co2_savings_tons / 2.0,
            "bar_left":      cumulative,
            "phase":         e.recommended_phase,
            "color":         PHASE_COLORS.get(e.recommended_phase, _DEFAULT_COLOR),
        })
        cumulative += e.annual_co2_savings_tons

    return records


def generate_mac_curve(
    applied_ecms: list[AppliedECM],
    output_path: str,
    title: str = "Marginal Abatement Cost Curve",
    currency: str = "$",
    figsize: tuple[float, float] = (14, 7),
) -> str:
    """Render a MAC curve to a PNG file and return the output path.

    X-axis: cumulative annual CO2 abatement (tCO2e/yr)
    Y-axis: marginal abatement cost ($/tCO2e)

    Bars below zero → net cost-saving ECMs.
    Bars colored by phase (green/blue/orange).
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    with plt.rc_context(P.mpl_style()):
        return _render_mac(applied_ecms, output_path, title, currency, plt, Patch, figsize)


def _render_mac(applied_ecms, output_path, title, currency, plt, Patch, figsize=(14, 7)) -> str:
    import matplotlib
    data = mac_curve_data(applied_ecms)
    if not data:
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.text(0.5, 0.5, "No ECMs with positive CO₂ savings",
                ha="center", va="center", transform=ax.transAxes, fontsize=12)
        ax.set_title(title)
        plt.tight_layout()
        plt.savefig(output_path, dpi=150, bbox_inches="tight")
        plt.close()
        return output_path

    fig, ax = plt.subplots(figsize=figsize)

    total_co2 = data[-1]["bar_left"] + data[-1]["co2_savings"]
    label_threshold = total_co2 * 0.04  # label bars wider than 4% of total

    for row in data:
        width  = row["co2_savings"]
        height = row["mac"]
        left   = row["bar_left"]

        ax.bar(
            left + width / 2,
            height,
            width=width,
            color=row["color"],
            edgecolor=P.WARM_BG,
            linewidth=0.5,
            alpha=0.92,
        )

        if width >= label_threshold:
            va = "bottom" if height >= 0 else "top"
            ax.text(
                left + width / 2,
                height,
                row["name"][:22],
                ha="center",
                va=va,
                fontsize=6.5,
                rotation=45,
                color=P.INK,
            )

    ax.axhline(y=0, color=P.NAVY, linewidth=0.8)
    ax.grid(axis="x", visible=False)
    ax.set_xlabel("Cumulative Annual CO₂ Abatement (tCO₂e/year)", fontsize=11)
    ax.set_ylabel(f"Marginal Abatement Cost ({currency}/tCO₂e)", fontsize=11)
    ax.set_title(title, fontsize=13)
    ax.set_xlim(0, total_co2 * 1.02)

    # Clip y-axis to the 5th–95th percentile of MAC values so outliers don't
    # collapse the readable range.  Add an annotation if bars are clipped.
    macs = [r["mac"] for r in data]
    import numpy as np
    p5  = float(np.percentile(macs, 5))
    p95 = float(np.percentile(macs, 95))
    pad = max(abs(p5), abs(p95)) * 0.15
    y_lo = min(p5 - pad, -50)
    y_hi = max(p95 + pad,  50)
    ax.set_ylim(y_lo, y_hi)

    n_clipped = sum(1 for m in macs if m > y_hi or m < y_lo)
    if n_clipped:
        ax.text(
            0.99, 0.97,
            f"{n_clipped} outlier bar{'s' if n_clipped != 1 else ''} not shown",
            transform=ax.transAxes, ha="right", va="top",
            fontsize=8, color=P.MUTED, style="italic",
        )
    ax.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda x, _: f"{'-' if x < 0 else ''}{currency}{abs(x):,.0f}")
    )

    # German phases follow the spec and prerequisite chains, not payback bands
    by_payback = not hasattr(applied_ecms[0], "beg_rate_pct")
    labels = (["Phase 1: Quick wins (≤3yr payback)", "Phase 2: Medium-term (3–7yr payback)",
               "Phase 3: Deep retrofit (>7yr payback)"] if by_payback else
              ["Phase 1: Quick wins", "Phase 2: Envelope & systems", "Phase 3: Deep decarbonization"])
    legend_elements = [Patch(facecolor=PHASE_COLORS[i + 1], label=lab) for i, lab in enumerate(labels)]
    ax.legend(handles=legend_elements, loc="upper left", fontsize=9)

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()

    return output_path
