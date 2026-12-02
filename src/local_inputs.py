"""
Site-supplied local inputs for sites outside the fully localised countries.

Every value carries its source, so outputs can show where a number came from.
Money values are in the site's currency; the pipeline converts them to the
portfolio's reporting currency only with an explicit exchange-rate basis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

CARRIERS = ("electricity", "natural_gas", "heating_oil", "lpg", "wood_pellets", "district_heating")
CARRIER_LABELS = {"electricity": "Electricity", "natural_gas": "Natural gas",
                  "heating_oil": "Heating oil", "lpg": "LPG", "wood_pellets": "Wood pellets",
                  "district_heating": "District heat"}


@dataclass(frozen=True)
class Sourced:
    value: float
    source: str

    def __post_init__(self):
        if self.value is None or self.value < 0:
            raise ValueError("a supplied value must be non-negative")
        if not (self.source or "").strip():
            raise ValueError("every supplied value needs a source")


@dataclass
class LocalInputs:
    tariffs: dict[str, Sourced] = field(default_factory=dict)            # carrier → per kWh
    emission_factors: dict[str, Sourced] = field(default_factory=dict)   # carrier → kg CO₂/kWh
    installed_costs: dict[str, Sourced] = field(default_factory=dict)    # measure short id → total
    pv_yield_kwh_per_kwp: Optional[Sourced] = None
    solar_thermal_yield_kwh_per_m2: Optional[Sourced] = None
    export_tariff: Optional[Sourced] = None                              # per kWh exported
    carbon_price: Optional[Sourced] = None                               # per t, flat, fossil fuels
    heat_pump_scop: Optional[Sourced] = None

    # Set by the pipeline: money values are in the site currency; fx_rate converts them
    # into the reporting currency (1.0 = same currency). Never set by users directly.
    fx_rate: float = 1.0
    fx_note: str = ""

    def _money(self, s: Optional[Sourced]) -> Optional[float]:
        return None if s is None else s.value * self.fx_rate

    def tariff(self, carrier: str) -> Optional[float]:
        return self._money(self.tariffs.get(carrier))

    def emission_factor(self, carrier: str) -> Optional[float]:
        s = self.emission_factors.get(carrier)
        return None if s is None else s.value

    def installed_cost(self, short_id: str) -> Optional[float]:
        return self._money(self.installed_costs.get(short_id))

    def export_value(self) -> Optional[float]:
        return self._money(self.export_tariff)

    def carbon_price_value(self) -> Optional[float]:
        return self._money(self.carbon_price)

    def sources(self) -> list[dict]:
        """Flat list for exports: what, value, source."""
        out = []
        for k, v in self.tariffs.items():
            out.append({"input": f"Tariff — {CARRIER_LABELS.get(k, k)} (per kWh)", "value": v.value, "source": v.source, "money": True})
        for k, v in self.emission_factors.items():
            out.append({"input": f"Emission factor — {CARRIER_LABELS.get(k, k)} (kg CO₂/kWh)", "value": v.value, "source": v.source})
        for k, v in self.installed_costs.items():
            out.append({"input": f"Installed cost — {k}", "value": v.value, "source": v.source, "money": True})
        for label, v in (("PV specific yield (kWh/kWp·a)", self.pv_yield_kwh_per_kwp),
                         ("Solar thermal yield (kWh/m²·a)", self.solar_thermal_yield_kwh_per_m2),
                         ("Export tariff (per kWh)", self.export_tariff),
                         ("Carbon price (per t)", self.carbon_price),
                         ("Heat pump SCOP", self.heat_pump_scop)):
            if v is not None:
                out.append({"input": label, "value": v.value, "source": v.source,
                            "money": label.startswith(("Export", "Carbon"))})
        return out
