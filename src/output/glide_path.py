"""
Emissions glide path chart — Section 8.1 + 8.4.

generate_glide_path: Stacked Scope 1 (amber) / Scope 2 (blue) bar chart showing
annual CO₂ declining toward target, with cumulative capital investment overlay.
"""

from __future__ import annotations
from src.models import DecarbRoadmap

from src.output import palette as P

_SCOPE1_COLOR = P.SCOPE1    # amber — on-site combustion / Scope 1
_SCOPE2_COLOR = P.SCOPE2    # slate — electricity (+ district heat) / Scope 2


def generate_glide_path(
    roadmap: DecarbRoadmap,
    output_path: str,
    title: str = "Decarbonization Glide Path",
) -> str:
    """Render the emissions glide path to a PNG file and return the path.

    Bars are stacked: amber = Scope 1 (on-site combustion), slate = Scope 2 (electricity).
    Right axis shows cumulative capital investment.
    Overlays: baseline reference and target dashed lines.
    """
    from src.locale_profile import profile_for
    lp  = profile_for(roadmap.portfolio.locale)
    cur = lp.currency
    import matplotlib.pyplot as _plt
    with _plt.rc_context(P.mpl_style()):
        return _render_glide(roadmap, output_path, title, lp, cur)


def _render_glide(roadmap, output_path, title, lp, cur) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mticker
    from matplotlib.patches import Patch

    years   = sorted(roadmap.annual_emissions.keys())
    scope1  = [roadmap.annual_scope1_emissions.get(y, 0) for y in years]
    scope2  = [roadmap.annual_scope2_emissions.get(y, 0) for y in years]

    fig, ax1 = plt.subplots(figsize=(13, 6))

    # Stacked bars: Scope 2 on bottom (blue), Scope 1 on top (amber)
    bars2 = ax1.bar(years, scope2, color=_SCOPE2_COLOR, alpha=0.92,
                    edgecolor=P.WARM_BG, linewidth=0.4, label=f"Scope 2 ({lp.scope2_label})")
    bars1 = ax1.bar(years, scope1, bottom=scope2, color=_SCOPE1_COLOR, alpha=0.92,
                    edgecolor=P.WARM_BG, linewidth=0.4, label=f"Scope 1 ({lp.scope1_label})")
    ax1.grid(axis="x", visible=False)

    # Baseline reference
    ax1.axhline(
        y=roadmap.baseline_co2_tons,
        color=P.MUTED, linestyle=":", linewidth=1.2, alpha=0.8,
        label=f"Baseline ({roadmap.baseline_co2_tons:,.0f} tCO₂e)",
    )

    # Target line
    target_co2 = roadmap.baseline_co2_tons * (1 - roadmap.portfolio.target_reduction_pct / 100)
    ax1.axhline(
        y=target_co2,
        color=P.TERRACOTTA, linestyle="--", linewidth=1.8,
        label=(
            f"Planning target: {roadmap.portfolio.target_reduction_pct:.0f}% reduction "
            f"({target_co2:,.0f} tCO₂e by {roadmap.portfolio.target_year})"
        ),
    )

    # Informational SBTi reference: ACA 4.2%/yr linear from the base year (not applied)
    base_year = roadmap.portfolio.base_year
    sbti = [roadmap.baseline_co2_tons * max(0.0, 1 - 0.042 * (y - base_year)) for y in years]
    ax1.plot(years, sbti, color=P.NAVY, linestyle="-.", linewidth=1.3, alpha=0.8,
             label="SBTi ACA reference (4.2%/yr, informational)")

    # Phase boundary lines
    for phase in roadmap.phases[:-1]:
        ax1.axvline(x=phase.end_year + 0.5, color=P.FAINT,
                    linewidth=0.6, linestyle="-", alpha=0.35)

    ax1.set_xlabel("Year", fontsize=11)
    ax1.set_ylabel("Annual CO₂ Emissions (tCO₂e)", fontsize=11)
    ax1.set_title(title, fontsize=13)
    ax1.set_xlim(min(years) - 0.6, max(years) + 0.6)
    ax1.set_xticks(years)
    ax1.tick_params(axis="x", rotation=45)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax1.set_ylim(bottom=0)

    # Legend — scope bars + reference lines
    scope_patches = [
        Patch(facecolor=_SCOPE2_COLOR, alpha=0.92, label=f"Scope 2 ({lp.scope2_label})"),
        Patch(facecolor=_SCOPE1_COLOR, alpha=0.92, label=f"Scope 1 ({lp.scope1_label})"),
    ]
    ref_handles, _ = ax1.get_legend_handles_labels()
    # ref_handles contains bar artists + axhline artists; keep only the hlines
    hline_handles = [h for h in ref_handles if hasattr(h, "get_linestyle")]

    # Secondary axis: cumulative investment ($M)
    ax2 = ax1.twinx()
    investments = [roadmap.cumulative_investment.get(y, 0) / 1_000_000 for y in years]
    ax2.grid(False)
    ax2.plot(years, investments, color=P.TEAL, linewidth=2,
             marker="o", markersize=4, label=f"Cumulative investment ({cur}M)")
    ax2.set_ylabel(f"Cumulative Capital Investment ({cur}M)", fontsize=10, color=P.TEAL)
    ax2.tick_params(axis="y", labelcolor=P.TEAL)
    ax2.spines["right"].set_visible(True)
    ax2.spines["right"].set_color(P.LINE)
    ax2.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{cur}{x:,.1f}M"))
    ax2.set_ylim(bottom=0)
    # One legend below the plot area, so it never covers bars or lines.
    inv_handles, _ = ax2.get_legend_handles_labels()
    ax1.legend(handles=scope_patches + hline_handles + inv_handles, loc="upper center",
               bbox_to_anchor=(0.5, -0.13), ncol=3, fontsize=8, frameon=False)

    # Scope breakdown annotation in baseline bar
    if scope1 and scope2:
        b1_pct = roadmap.baseline_scope1_tons / max(roadmap.baseline_co2_tons, 1) * 100
        b2_pct = roadmap.baseline_scope2_tons / max(roadmap.baseline_co2_tons, 1) * 100
        ax1.text(
            0.0, 1.01,
            f"Baseline: {b1_pct:.0f}% Scope 1  |  {b2_pct:.0f}% Scope 2",
            transform=ax1.transAxes, ha="left", va="bottom",
            fontsize=8, color=P.MUTED, style="italic",
        )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()

    return output_path
