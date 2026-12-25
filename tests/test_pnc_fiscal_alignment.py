"""TD's fiscal quarter shown beside a calendar quarter is its latest one closing at most 45 days later."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

import pnc_chat  # noqa: E402
from pnc_data import current_pnc_rows  # noqa: E402
from pnc_view import pnc_comparison_html, pnc_company_table  # noqa: E402
from source_status import pnc_sources  # noqa: E402

ENDS = {"Q1": "01-31", "Q2": "04-30", "Q3": "07-31", "Q4": "10-31"}
CIVIL_ENDS = {"Q1": "03-31", "Q2": "06-30", "Q3": "09-30", "Q4": "12-31"}


def row(company, period, value, metric="net_income"):
    fiscal = company == "TD"
    end = (ENDS if fiscal else CIVIL_ENDS)[period[5:]]
    return dict(company_id=company, metric_id=metric, period_id=period, value=value, unit="CAD_BILLION",
                period_end=f"{period[:4]}-{end}", calendar_basis="fiscal" if fiscal else "calendar",
                disclosure_scope="s", source_url=f"https://example.com/{company}/{period}")


ROWS = [row("IFC", "2026-Q3", 0.562), row("DFY", "2026-Q3", -0.0324), row("IFC", "2025-Q3", 0.4),
        row("TD", "2026-Q3", 0.188), row("TD", "2026-Q4", 0.139), row("TD", "2025-Q4", 0.142)]


def periods(rows):
    reference, current = current_pnc_rows(rows)
    return reference, {r["company_id"]: r["period_id"] for r in current}


def ask(question, rows=ROWS):
    return pnc_chat.deterministic_answer(question, pnc_chat.compact_pnc_context(rows, []))


def test_td_q4_closing_in_october_sits_beside_the_september_quarter():
    assert periods(ROWS) == ("2026-Q3", {"IFC": "2026-Q3", "DFY": "2026-Q3", "TD": "2026-Q4"})


def test_td_keeps_its_previous_quarter_until_the_next_is_published():
    assert periods([r for r in ROWS if r["period_id"] != "2026-Q4"])[1]["TD"] == "2026-Q3"


def test_td_first_quarter_crosses_the_year_and_a_later_quarter_waits():
    rows = [row("IFC", "2026-Q4", 0.5), row("TD", "2026-Q4", 0.139), row("TD", "2027-Q1", 0.2), row("TD", "2027-Q2", 0.3)]
    assert periods(rows) == ("2026-Q4", {"IFC": "2026-Q4", "TD": "2027-Q1"})


def test_an_old_td_quarter_is_not_shown_as_current():
    assert periods([row("IFC", "2026-Q3", 0.5), row("TD", "2026-Q1", 0.183)]) == ("2026-Q3", {"IFC": "2026-Q3"})


def test_page_labels_td_with_its_own_quarter_and_yoy():
    reference, current = current_pnc_rows(ROWS)
    html = pnc_comparison_html(reference, current, ROWS)
    assert "TD.2026-Q4" in html and "IFC.2026-Q3" in html and "0.139 G$" in html and "0.188 G$" not in html
    assert "vs 2025-Q4" in html
    td = [r for r in current if r["company_id"] == "TD"]
    line = next(r for r in pnc_company_table(td, ROWS, reference) if r["Indicateur"] == "Résultat net")
    assert line["Période"] == "2026-Q4" and line["Comparaison"] == "vs 2025-Q4"
    status = {s.name: s.text for s in pnc_sources([("TD", "TD"), ("IFC", "Intact")], current, ROWS, reference)}
    assert status["TD"].startswith("2026-Q4") and status["IFC"].startswith("2026-Q3")


def test_chat_without_a_period_answers_for_calendar_issuers():
    answer = ask("Quel est le résultat net de Definity?")
    assert answer["answer"] == "Résultat net 2026-Q3 — DFY : -0.032 G$ (clôture 2026-09-30, civil)."
    assert ask("Quel est le résultat net de TD Insurance?")["answer"].startswith("Résultat net 2026-Q4 — TD : 0.139 G$")


def test_chat_comparison_cites_each_issuers_own_quarter():
    for question in ("Compare le résultat net des assureurs", "Classe les assureurs par résultat net",
                     "Quelle est la variation annuelle du résultat net?"):
        answer = ask(question)
        assert "0.562 G$" in answer["answer"] and "0.139 G$" in answer["answer"] and "2026-Q4" in answer["answer"]
        assert {(k["company_id"], k["period_id"]) for k in answer["used_kpis"]} == {
            ("IFC", "2026-Q3"), ("DFY", "2026-Q3"), ("TD", "2026-Q4")}
        assert "https://example.com/TD/2026-Q4" in {c["url"] for c in answer["citations"]}


def test_chat_with_an_explicit_quarter_keeps_the_published_label():
    answer = ask("Résultat net au T3 2026?")
    assert "TD : 0.188 G$ (clôture 2026-07-31, fiscal)" in answer["answer"]
