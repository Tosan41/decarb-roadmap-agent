"""
Presentation profile per locale: currency, units, and the programme/regulation
names that deliverables cite. Analysis logic lives in the pipelines; this
module only decides how results are labelled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from src.models import Locale


# One set of capex terms for app, memo and workbook
GROSS_LABEL = "Gross installed capex"
INCENTIVE_LABEL = "Estimated incentives"
NET_LABEL = "Net capex if incentives are realised"


@dataclass(frozen=True)
class LocaleProfile:
    locale: Locale
    currency: str
    area_unit: str
    eui_unit: str
    incentive_name: str          # what "incentives" are called
    incentive_note: str          # what the estimated incentives are
    scope1_label: str
    scope2_label: str
    benchmark_name: str
    carbon_price_note: str

    @property
    def is_de(self) -> bool:
        return self.locale == Locale.DE

    def money(self, v: float, decimals: int = 0) -> str:
        if v is None or (isinstance(v, float) and (math.isinf(v) or math.isnan(v))):
            return "N/A"
        sign = "-" if v < 0 else ""
        return f"{sign}{self.currency}{abs(v):,.{decimals}f}"

    def per_t(self, v: float) -> str:
        return f"{self.money(v)}/t"


_PROFILES = {
    Locale.US: LocaleProfile(
        locale=Locale.US, currency="$", area_unit="sf", eui_unit="kBtu/sf",
        incentive_name="Incentives",
        incentive_note="Federal solar credit (if eligible) and utility rebates",
        scope1_label="gas", scope2_label="electricity",
        benchmark_name="CBECS 2018",
        carbon_price_note="MAC includes no carbon cost, so compare it directly with your internal carbon price.",
    ),
    Locale.DE: LocaleProfile(
        locale=Locale.DE, currency="€", area_unit="m²", eui_unit="kWh/m²",
        incentive_name="BEG subsidies",
        incentive_note="BEG grants (BAFA/KfW) and iSFP bonus",
        scope1_label="on-site combustion", scope2_label="electricity + district heat",
        benchmark_name="EPC class / GEG Referenzgebäude",
        carbon_price_note="MAC is already net of the CO₂ cost in the financial case, so do not subtract that cost again.",
    ),
}


def profile_for(locale: Locale) -> LocaleProfile:
    return _PROFILES[locale]
