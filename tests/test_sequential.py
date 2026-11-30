"""Sequential savings stacking (src/sequential.py) and its use in both engines."""

import itertools
from datetime import date

import pytest

from src.de.constants import EF_KG_PER_KWH, OVERLAP_CAPS, PV_MAX_SELF_SUFFICIENCY_WITH_BATTERY
from src.de.ecm_database import load_german_ecm_database
from src.de.engine import apply_measure, initial_state
from src.de.normalization import normalize_german_building
from src.de.pipeline import run_german_analysis
from src.sequential import (
    DOMAIN_END_USES, end_uses_for_domain, group_capped_pct, stack_sequential, stacking_order,
)
from tests.test_de_locale import munich, portfolio

AS_OF = date(2026, 11, 30)


@pytest.fixture(scope="module")
def db():
    return {e.ecm_id: e for e in load_german_ecm_database()}


@pytest.fixture(scope="module")
def roadmap():
    return run_german_analysis(portfolio(munich()), as_of=AS_OF)


class TestStackingArithmetic:
    def test_worked_example(self):
        saved, remaining = stack_sequential(200_000, [0.15, 0.20, 0.10])
        assert saved == pytest.approx([30_000, 34_000, 13_600])
        assert remaining == pytest.approx(122_400)
        assert sum(saved) / 200_000 == pytest.approx(0.388)      # not 0.45

    def test_never_exceeds_baseline(self):
        saved, remaining = stack_sequential(100.0, [0.6, 0.6, 0.6, 0.6, 0.6])
        assert sum(saved) < 100.0 and remaining > 0

    def test_order_changes_individual_not_total(self):
        pcts = [0.15, 0.20, 0.10, 0.25]
        results = [stack_sequential(1_000, list(p)) for p in itertools.permutations(pcts)]
        totals = {round(sum(s), 6) for s, _ in results}
        firsts = {round(s[0], 6) for s, _ in results}
        assert len(totals) == 1                    # same total reduction
        assert len(firsts) == len(pcts)            # credit depends on position

    def test_group_cap(self):
        factors = {}
        cuts = [group_capped_pct(factors, "g", 0.15, 0.30) for _ in range(4)]
        combined = 1 - (1 - cuts[0]) * (1 - cuts[1]) * (1 - cuts[2]) * (1 - cuts[3])
        assert combined == pytest.approx(0.30)
        assert cuts[-1] == 0.0


class TestStackingOrder:
    def test_phase_then_mac_with_prerequisites(self):
        items = [("A", 2, -50, []), ("B", 1, 300, []), ("C", 1, -100, []),
                 ("D", 1, -500, ["B"]), ("E", 3, -900, [])]
        out = stacking_order(items, key=lambda x: x[0], phase=lambda x: x[1],
                             mac=lambda x: x[2], must_follow=lambda x: x[3])
        # D has the lowest Phase 1 MAC but must follow B
        assert [x[0] for x in out] == ["C", "B", "D", "A", "E"]


class TestDomainMapping:
    def test_every_database_domain_maps(self, db):
        for e in db.values():
            assert end_uses_for_domain(e.domain)

    def test_mapping_matches_spec(self):
        assert DOMAIN_END_USES["Gebäudehülle"] == ("heating",)
        assert DOMAIN_END_USES["Fernwärme"] == ("heating",)
        assert DOMAIN_END_USES["Gebäudeautomation"] == ("heating", "lighting", "ventilation")

    def test_automation_only_touches_mapped_end_uses(self, db):
        b = munich()
        n = normalize_german_building(b, 2025)
        state = initial_state(n.end_use_kwh)
        apply_measure(db["ECM-DE-A01"], b, state, True)
        for use in ("dhw", "plug_loads", "other"):
            assert state.end_use[use] == n.end_use_kwh[use]
        for use in ("heating", "lighting", "ventilation"):
            assert sum(state.end_use[use].values()) < sum(n.end_use_kwh[use].values())


class TestEngineStacking:
    def test_five_heating_measures_stay_below_baseline(self, db):
        b = munich()
        n = normalize_german_building(b, 2025)
        base = n.end_use_kwh["heating"]["natural_gas"]
        state = initial_state(n.end_use_kwh)
        ids = ["E01", "E03", "E04", "H03", "V01", "E02"]
        saved = [apply_measure(db[f"ECM-DE-{i}"], b, state, True).delta_kwh.get("natural_gas", 0)
                 for i in ids]
        naive = sum(db[f"ECM-DE-{i}"].effects[0]["pct"][1] for i in ids) / 100 * base
        assert sum(saved) < base
        assert sum(saved) < naive
        assert state.end_use["heating"]["natural_gas"] > 0

    def test_heating_controls_cap_still_bounds(self, db):
        b = munich()
        n = normalize_german_building(b, 2025)
        base = n.end_use_kwh["heating"]["natural_gas"]
        state = initial_state(n.end_use_kwh)
        for i in ("H02", "H04", "H09", "A01", "A02", "A03", "F01"):
            apply_measure(db[f"ECM-DE-{i}"], b, state, True)
        assert 1 - state.end_use["heating"]["natural_gas"] / base <= OVERLAP_CAPS["heating_controls"] + 1e-9

    def test_order_same_total_different_credit(self, db):
        b = munich()
        n = normalize_german_building(b, 2025)
        ids = ["E01", "E03", "E04", "H03"]          # uncapped heating reductions

        def run(seq):
            state = initial_state(n.end_use_kwh)
            return [apply_measure(db[f"ECM-DE-{i}"], b, state, True).delta_kwh["natural_gas"]
                    for i in seq]
        fwd, rev = run(ids), run(list(reversed(ids)))
        assert sum(fwd) == pytest.approx(sum(rev))
        assert fwd[0] != pytest.approx(rev[-1])     # E01 credited differently by position

    def test_heat_pump_moves_gas_to_electricity_and_cuts_co2(self, roadmap):
        hp = next(a for a in roadmap.all_ecms if a.ecm.ecm_id == "ECM-DE-H06")
        assert hp.energy_delta_kwh["natural_gas"] > 0          # gas goes down
        assert hp.energy_delta_kwh["electricity"] < 0          # electricity goes up
        assert hp.annual_co2_savings_tons > 0                   # net emissions fall
        # electricity added = useful heat / SCOP
        assert -hp.energy_delta_kwh["electricity"] == pytest.approx(
            hp.energy_delta_kwh["natural_gas"] * 0.90 / 3.0, rel=0.01)

    def test_heat_pump_converts_only_remaining_gas(self, roadmap):
        n = roadmap.normalized_buildings[0]
        base_gas = sum(v.get("natural_gas", 0) for v in n.end_use_kwh.values())
        hp = next(a for a in roadmap.all_ecms if a.ecm.ecm_id == "ECM-DE-H06")
        earlier = sum(a.energy_delta_kwh.get("natural_gas", 0) for a in roadmap.all_ecms
                      if a is not hp)
        assert hp.energy_delta_kwh["natural_gas"] == pytest.approx(base_gas - earlier, abs=5)

    def test_pv_cap_after_electricity_savings(self, roadmap):
        ctx = roadmap.locale_details["buildings"][0]["context"]
        from src.de.pipeline import run_sequence
        recs = {a.ecm.ecm_id: a.ecm for a in roadmap.all_ecms}
        _, state = run_sequence(list(recs.values()), ctx, roadmap.portfolio, set(recs))
        # Self-use never exceeds 70% of the load left after every efficiency measure
        assert state.pv_self_kwh <= state.load_electricity() * PV_MAX_SELF_SUFFICIENCY_WITH_BATTERY + 1

    def test_roadmap_savings_never_exceed_baseline_per_carrier(self, roadmap):
        n = roadmap.normalized_buildings[0]
        for carrier in ("natural_gas", "electricity"):
            base = sum(v.get(carrier, 0) for v in n.end_use_kwh.values())
            saved = sum(a.energy_delta_kwh.get(carrier, 0) for a in roadmap.all_ecms)
            assert saved <= base + 1
        co2 = sum(a.annual_co2_savings_tons for a in roadmap.all_ecms)
        assert co2 <= roadmap.baseline_co2_tons

    def test_stack_order_phase_then_mac(self, roadmap):
        ctx = roadmap.locale_details["buildings"][0]["context"]
        from src.de.pipeline import stack_order
        order = stack_order([a.ecm for a in roadmap.all_ecms], ctx)
        phases = [ctx.phases[e.ecm_id] for e in order]
        assert phases == sorted(phases)
        pos = {e.ecm_id: i for i, e in enumerate(order)}
        for e in order:
            for d in e.prerequisites:
                if d in pos:
                    assert pos[d] < pos[e.ecm_id]
        p1 = [ctx.standalone_mac[e.ecm_id] for e in order if ctx.phases[e.ecm_id] == 1]
        assert p1 == sorted(p1)


class TestUsEngineStacking:
    """The US engine already stacks on remaining energy; it now uses the shared cap."""

    def test_us_controls_family_uses_shared_cap(self):
        import src.us_engine as us
        assert us.group_capped_pct is group_capped_pct
