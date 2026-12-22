"""Planning window: work is scheduled from the analysis date, never before it.

Regression for the hosted preview, where the app's default 2024 baseline produced
"Phase 1 (2024–2026)" for an analysis run in Dec 2026 — the label started at the
baseline year, measures were scheduled 2025–2026, and all of it lay in the past.
"""

from datetime import date

import pytest

from src.de.engine import phase_windows, planning_start_year
from src.de.pipeline import run_german_analysis
from tests.test_de_locale import munich, portfolio

DEC_2026 = date(2026, 12, 2)


def app_default_portfolio(**kw):
    p = portfolio(munich(), **kw)
    p.base_year = 2024                    # the app's prefilled baseline (tgt_base)
    return p


@pytest.fixture(scope="module")
def rm_app_default():
    return run_german_analysis(app_default_portfolio(capital_budget_eur=50_000), as_of=DEC_2026)


class TestPlanningStartYear:
    @pytest.mark.parametrize("base, as_of, expected", [
        (2024, date(2026, 12, 2), 2027),   # Q4 analysis → next January
        (2024, date(2026, 10, 1), 2027),
        (2024, date(2026, 9, 30), 2026),   # still time in the current year
        (2024, date(2026, 3, 1), 2026),
        (2025, date(2025, 6, 1), 2026),    # current baseline → year after baseline
        (2030, date(2026, 3, 1), 2031),    # future baseline wins
    ])
    def test_rule(self, base, as_of, expected):
        assert planning_start_year(base, as_of) == expected

    def test_current_baseline_unchanged(self):
        # When the baseline is current, the windows match the previous behaviour
        assert phase_windows(2025, 2035, planning_start_year(2025, date(2025, 6, 1))) \
            == phase_windows(2025, 2035)

    def test_windows_contiguous_and_end_at_target(self):
        w = phase_windows(2024, 2035, 2027)
        assert w[1][0] == 2027 and w[3][1] == 2035
        assert w[2][0] == w[1][1] + 1 and w[3][0] == w[2][1] + 1


class TestNoWorkBeforeAnalysis:
    def test_no_measure_before_planning_start(self, rm_app_default):
        assert min(a.implementation_year for a in rm_app_default.all_ecms) >= 2027

    def test_phase_labels_match_scheduled_years(self, rm_app_default):
        # Labels used to start at the baseline year while measures started a year later
        for ph in rm_app_default.phases:
            for a in ph.ecms:
                assert ph.start_year <= a.implementation_year <= ph.end_year, \
                    (ph.phase_number, ph.start_year, ph.end_year, a.ecm.ecm_id, a.implementation_year)
        assert rm_app_default.phases[0].start_year == 2027

    def test_budget_period_after_analysis(self, rm_app_default):
        fp = rm_app_default.funded_package
        assert fp.period_start == 2027 and fp.budget_period == "Phase 1 (2027–2028)"

    def test_planning_basis_recorded(self, rm_app_default):
        plan = rm_app_default.locale_details["planning"]
        assert plan["analysis_date"] == DEC_2026 and plan["start_year"] == 2027
        note = rm_app_default.funded_package.planning_note
        assert "scheduled from 2027" in note and "02 Dec 2026" in note and "2024" in note

    def test_legal_deadline_not_before_start(self):
        # §60b deadline (2027 for a pre-2009 boiler) still schedules H04 within its year
        rm = run_german_analysis(app_default_portfolio(), as_of=DEC_2026)
        rm8 = run_german_analysis(portfolio(munich(num_units=8)), as_of=DEC_2026)
        h04 = next(a for a in rm8.all_ecms if a.ecm.ecm_id == "ECM-DE-H04")
        assert h04.implementation_year == 2027
        assert rm.phases[0].start_year == 2027


class TestPlanningNoteInOutputs:
    def test_workbook_and_memo_state_planning_basis(self, rm_app_default, tmp_path, monkeypatch):
        from openpyxl import load_workbook
        from src.output import pdf_exec_memo as memo
        from src.output.excel_workbook_de import FP, generate_german_workbook
        note = rm_app_default.funded_package.planning_note
        path = tmp_path / "w.xlsx"
        generate_german_workbook(rm_app_default, str(path))
        wb = load_workbook(path)
        assert note in wb[FP]["A2"].value
        es = wb["Targets & Totals"]
        assert any(es[f"A{r}"].value == note for r in range(1, es.max_row + 1))
        captured = []
        orig = memo._Doc.para
        monkeypatch.setattr(memo._Doc, "para", lambda self, t, *a, **k: (captured.append(t), orig(self, t, *a, **k))[1])
        memo.generate_exec_memo(rm_app_default, str(tmp_path / "m.pdf"), as_of=DEC_2026)
        assert note in captured


def test_app_default_munich_schedules_from_analysis_date():
    """End-to-end through the app's own prefilled inputs (base year 2024)."""
    pytest.importorskip("streamlit")
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from src.models import Locale
    app = Path(__file__).resolve().parents[1] / "app_decarb.py"
    at = AppTest.from_file(str(app), default_timeout=240)
    at.run()
    at.switch_page("views/decarb_roadmap.py").run()      # the app opens on the home page
    at.radio(key="locale").set_value(Locale.DE.value).run()
    at.session_state["step"] = 1
    at.run()
    at.radio(key="de_budget_mode").set_value("set").run()
    at.number_input(key="de_capital_budget").set_value(50_000).run()
    at.button(key="btn_analyze").click().run()
    assert not at.exception
    rm = at.session_state["roadmap"]
    start = planning_start_year(rm.portfolio.base_year, date.today())
    assert rm.portfolio.base_year == 2024
    assert rm.funded_package.period_start == start > rm.portfolio.base_year
    assert min(a.implementation_year for a in rm.all_ecms) >= start
    at.session_state["step"] = 3
    at.run()
    assert not at.exception
    assert any(f"Phase 1 ({start}–" in e.label for e in at.expander)
    assert any(rm.funded_package.planning_note in c.value for c in at.caption)
