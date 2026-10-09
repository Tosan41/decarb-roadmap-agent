"""
Veridis brand palette — single source for every client-facing output
(Streamlit charts, PDF memo, PNG charts, Excel workbook). The app's CSS
variables in app_decarb.py mirror these values.
"""

# Core palette
NAVY      = "#1B2A4A"   # headings, primary text
TEAL      = "#2A7F6F"   # accents, primary actions, "good" states
WARM_BG   = "#F5F5F0"   # page / sheet background
BLUE_GRAY = "#E8EDF2"   # cards, table headers, alternating rows
AMBER     = "#D4A843"   # highlights, warnings (fills, bars, borders)

# Derived tints / shades
INK        = "#3D4B63"  # body text
MUTED      = "#5E6B7E"  # labels, secondary text
FAINT      = "#8C97A6"  # notes, gridline labels
LINE       = "#D6DBE0"  # borders, gridlines
RAISED     = "#FAFAF7"  # content surfaces inside cards
TEAL_DARK  = "#1F5F53"
TEAL_SOFT  = "#DDEDE9"
SLATE      = "#4F6D8F"  # secondary data colour (Scope 2, Phase 2)
SLATE_SOFT = "#DFE6EE"
AMBER_DARK = "#8C6D1F"  # amber for text (D4A843 is too light to read as text)
AMBER_SOFT = "#F6EDD3"
TERRACOTTA = "#A8503F"  # target lines, strong negatives
TERRA_SOFT = "#F1DDD6"

PHASE   = {1: TEAL, 2: SLATE, 3: AMBER}
SCOPE1  = AMBER
SCOPE2  = SLATE
END_USE = [TEAL, SLATE, AMBER, "#7E95AD", "#9DB59A", "#B79F72", "#C3CAD2"]


def xl(hex_color: str) -> str:
    """'#RRGGBB' → openpyxl ARGB 'FFRRGGBB'."""
    return "FF" + hex_color.lstrip("#").upper()


def mpl_style() -> dict:
    """matplotlib rcParams for charts that match the app."""
    return {
        "figure.facecolor": WARM_BG,
        "axes.facecolor":   WARM_BG,
        "savefig.facecolor": WARM_BG,
        "axes.edgecolor":   LINE,
        "axes.labelcolor":  INK,
        "axes.titlecolor":  NAVY,
        "axes.titleweight": "bold",
        "axes.grid":        True,
        "grid.color":       LINE,
        "grid.linewidth":   0.6,
        "xtick.color":      MUTED,
        "ytick.color":      MUTED,
        "text.color":       INK,
        "legend.frameon":   True,
        "legend.facecolor": RAISED,
        "legend.edgecolor": LINE,
        "axes.spines.top":  False,
        "axes.spines.right": False,
    }
