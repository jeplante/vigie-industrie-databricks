import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from contextlib import nullcontext

from source_status import (SidebarSection, SourceRow, alert_rows, audit_freshness_row, finance_sources, format_time, news_sources,
                           pnc_acquisition_rows, pnc_news_rows, pnc_sources, render_sidebar, source_list_html, worst_level)

NOW = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)


def good(period="2026-Q2"):
    return {"reporting_period": period, "fetched_at": datetime(2026, 10, 7, 10, 16, 36, tzinfo=timezone.utc)}


def by_name(rows):
    return {row.name: row for row in rows}


def test_finance_flags_the_failing_source_with_its_reason_and_the_last_good_period():
    rows = by_name(finance_sources(
        ["MFC", "SLF", "GWO", "IAG"],
        {"MFC": good(), "SLF": good("2026-Q1"), "GWO": None, "IAG": good()},
        {"MFC": {"acquisition_status": "unchanged"},
         "SLF": {"acquisition_status": "failed", "error_code": "http_503"},
         "IAG": {"acquisition_status": "fetched"}},
        "2026-Q2"))
    assert rows["MFC"].level == "ok" and "à jour" in rows["MFC"].text and "2026-10-07 06:16" in rows["MFC"].text
    assert rows["SLF"].level == "error" and "http_503" in rows["SLF"].text and "2026-Q1" in rows["SLF"].text
    assert rows["GWO"].level == "error" and "Aucun document" in rows["GWO"].text
    assert rows["IAG"].level == "ok"


def test_finance_flags_a_late_period_as_warning_not_error():
    (row,) = finance_sources(["MFC"], {"MFC": good("2026-Q1")}, {"MFC": {"acquisition_status": "unchanged"}}, "2026-Q2")
    assert row.level == "warn" and "2026-Q1" in row.text and "2026-Q2" in row.text


def test_news_lists_counts_and_flags_a_company_without_articles_and_partial_runs():
    counts = {"MFC": {"n": 1, "last_fetch": "2026-09-06T20:26:46+00:00"},
              "SLF": {"n": 6, "last_fetch": "2026-10-07 13:06:31+00:00"}}
    rows = by_name(news_sources(["MFC", "SLF", "IAG"], counts, {"sources_succeeded": 3}))
    assert rows["MFC"].text.startswith("1 article ·") and "2026-09-06 16:26" in rows["MFC"].text
    assert rows["SLF"].text.startswith("6 articles ·")
    assert rows["IAG"].level == "warn" and "Aucun article" in rows["IAG"].text
    assert rows["Dernier run"].level == "warn" and "3/4" in rows["Dernier run"].text


def test_a_stale_audit_is_flagged_even_though_runs_may_succeed():
    row = audit_freshness_row("Actualités officielles", {"observed_at": NOW - timedelta(days=22)}, NOW, 18, 72)
    assert row.level == "error" and "22 j" in row.text
    assert audit_freshness_row("x", {"observed_at": NOW - timedelta(hours=20)}, NOW, 18, 72).level == "warn"
    assert audit_freshness_row("x", {"observed_at": NOW - timedelta(hours=2)}, NOW, 18, 72) is None
    assert audit_freshness_row("x", None, NOW, 18, 72).level == "error"
    assert audit_freshness_row("x", {"observed_at": "2026-10-07 11:00:00+00:00"}, NOW, 18, 72) is None


def test_alerts_html_and_helpers_are_safe_and_explicit():
    rows = alert_rows([{"status": "alert", "entity": "vigie-gold-viewer", "message": "App=<STOPPED>"},
                       {"status": "healthy", "entity": "vigie", "message": "ok"}])
    assert [row.name for row in rows] == ["vigie-gold-viewer"] and worst_level(rows) == "error"
    html = source_list_html(rows)
    assert "&lt;STOPPED&gt;" in html and "Problème" in html and "<STOPPED>" not in html
    assert source_list_html([]) == "" and worst_level([]) == "ok"
    assert format_time(None) == "—" and format_time("2026-10-07T10:16:36.5+00:00") == "2026-10-07 06:16"


COMPANIES = [("IFC", "Intact Financial"), ("AV", "Aviva Canada"), ("TD", "TD Insurance"), ("DFY", "Definity Financial")]


def pnc(company, period, end="2026-06-30", basis="calendar"):
    return {"company_id": company, "period_id": period, "period_end": end, "calendar_basis": basis}


def test_pnc_coverage_marks_missing_values_as_na_not_as_failures():
    current = [pnc("IFC", "2026-Q2"), pnc("IFC", "2026-Q2"), pnc("TD", "2026-Q2", "2026-04-30", "fiscal")]
    history = current + [pnc("AV", "2025-Q1", "2025-03-31")]
    rows = by_name(pnc_sources(COMPANIES, current, history, "2026-Q2"))
    assert rows["IFC"].level == "ok" and "2 KPI" in rows["IFC"].text and "Civil" in rows["IFC"].text
    assert rows["TD"].level == "ok" and "Fiscal" in rows["TD"].text and "2026-04-30" in rows["TD"].text
    assert rows["AV"].level == "na" and "2025-Q1" in rows["AV"].text
    assert rows["DFY"].level == "na" and "dernière" not in rows["DFY"].text
    assert all(row.level == "na" for row in pnc_sources(COMPANIES, [], [], None))


class FakeStreamlit:
    sidebar = nullcontext()

    def __init__(self):
        self.calls = []

    def caption(self, text): self.calls.append(("caption", text))
    def metric(self, label, value): self.calls.append(("metric", label, value))
    def markdown(self, html, **kwargs): self.calls.append(("markdown", html))
    def success(self, text): self.calls.append(("success", text))


def test_one_sidebar_layout_serves_both_universes():
    life = FakeStreamlit()
    render_sidebar(life, [SidebarSection("Finance", "4 / 4", "Vérifié : x", [SourceRow("MFC", "ok", "a")])], [])
    pnc_ui = FakeStreamlit()
    render_sidebar(pnc_ui, [SidebarSection("Assureurs de dommages", "3 / 4", None, [SourceRow("AV", "na", "b")])],
                   [SourceRow("vigie-gold-viewer", "error", "App=UNAVAILABLE")])
    kinds = lambda fake: [call[0] for call in fake.calls]
    assert kinds(life) == ["caption", "metric", "caption", "markdown"]          # no alert, no alert block
    assert kinds(pnc_ui) == ["caption", "metric", "markdown", "caption", "markdown"]
    assert life.calls[0] == ("caption", "État des sources") and pnc_ui.calls[0] == ("caption", "État des sources")
    assert "N/A" in pnc_ui.calls[2][1] and "vigie-gold-viewer" in pnc_ui.calls[4][1]


def test_pnc_acquisition_separates_failures_known_gaps_and_incomplete_runs():
    attempts = {"IFC": {"acquisition_status": "unchanged", "reporting_period": "2026-Q2", "fetched_at": "2026-10-07T01:43:56+00:00"},
                "AV": {"acquisition_status": "fetched", "reporting_period": "2026-Q1", "fetched_at": "2026-10-07T01:41:41+00:00"},
                "TD": {"acquisition_status": "failed", "error_code": "http_503"}}
    audit = {"status": "needs_review", "candidate_count": 11, "observed_at": "2026-10-07T01:44:17+00:00", "missing_sources_json": '["AV"]'}
    rows = by_name(pnc_acquisition_rows(["IFC", "AV", "TD", "DFY"], attempts, audit))
    assert rows["Dernier run"].level == "ok" and "11 candidats" in rows["Dernier run"].text and "needs_review" in rows["Dernier run"].text
    assert rows["IFC"].level == "ok" and "2026-Q2" in rows["IFC"].text
    assert rows["AV"].level == "na" and "lacune déclarée" in rows["AV"].text  # a collected document without KPI is a declared gap
    assert rows["TD"].level == "error" and "http_503" in rows["TD"].text
    assert rows["DFY"].level == "error" and "Aucune acquisition" in rows["DFY"].text
    incomplete = by_name(pnc_acquisition_rows(["AV"], {}, dict(audit, status="extraction_incomplete")))
    assert incomplete["AV"].level == "warn" and incomplete["Dernier run"].level == "warn"
    assert by_name(pnc_acquisition_rows(["AV"], {}, dict(audit, status="acquisition_failed")))["Dernier run"].level == "error"
    assert by_name(pnc_acquisition_rows(["IFC"], {}, None))["Dernier run"].level == "na"
    assert by_name(pnc_acquisition_rows(["AV"], {}, dict(audit, missing_sources_json="not json")))["AV"].level == "error"


def test_pnc_news_status_names_the_failing_source_and_flags_a_stale_run():
    audit = {"observed_at": NOW - timedelta(hours=3), "sources_succeeded": 2,
             "per_source_json": '{"IFC": {"status": "ok"}, "DFY": {"status": "failed", "error": "TimeoutError: timed out"}, "AV": {"status": "ok"}}'}
    counts = {"IFC": {"n": 5, "latest": datetime(2026, 10, 6, tzinfo=timezone.utc)}, "AV": {"n": 0}}
    rows = by_name(pnc_news_rows(["IFC", "DFY", "AV", "TD"], counts, audit, NOW))
    assert rows["IFC"].level == "ok" and rows["IFC"].text == "5 articles · dernier 2026-10-06"
    assert rows["DFY"].level == "error" and "TimeoutError" in rows["DFY"].text  # the failing source is named
    assert rows["AV"].level == "na" and rows["TD"].level == "warn" and "absente" in rows["TD"].text
    old = dict(audit, observed_at=NOW - timedelta(days=5))
    assert by_name(pnc_news_rows(["IFC"], counts, old, NOW))["Actualités"].level == "error"
    assert pnc_news_rows(["IFC"], {}, None, NOW)[0].level == "na"
    assert by_name(pnc_news_rows(["IFC"], counts, dict(audit, per_source_json="oops"), NOW))["IFC"].level == "warn"


def test_life_news_names_the_failing_source_when_the_audit_records_it_per_source():
    counts = {"MFC": {"n": 1, "last_fetch": "2026-09-06T20:26:46+00:00"}, "GWO": {"n": 4, "last_fetch": "2026-09-15T20:58:48+00:00"}}
    audit = {"sources_succeeded": 3, "per_source_json": '{"MFC": {"status": "ok"}, "GWO": {"status": "failed", "error": "HTTPError: 503"}}'}
    rows = by_name(news_sources(["MFC", "GWO"], counts, audit))
    assert rows["GWO"].level == "error" and "HTTPError: 503" in rows["GWO"].text  # named, although articles exist from an older batch
    assert rows["MFC"].level == "ok" and "Dernier run" not in rows  # no generic "3/4" row once the audit is detailed
    legacy = by_name(news_sources(["MFC"], counts, {"sources_succeeded": 3}))
    assert legacy["Dernier run"].level == "warn" and "n'est pas détaillée" in legacy["Dernier run"].text  # rows recorded before the column
    assert by_name(news_sources(["MFC"], counts, {"sources_succeeded": 4, "per_source_json": "broken"}))["MFC"].level == "ok"


def test_audit_read_falls_back_when_the_per_source_column_does_not_exist_yet():
    from apps.gold_viewer.gold_data import GoldConfig, fetch_official_news_audit

    class Cursor:
        def __init__(self, owner): self.owner = owner; self.description = [("run_id",)]
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, statement, parameters=()):
            self.owner.statements.append(statement)
            if "per_source_json" in statement:
                raise RuntimeError("UNRESOLVED_COLUMN per_source_json")
        def fetchall(self): return [("r1",)]

    class Connection:
        def __init__(self): self.statements = []
        def cursor(self): return Cursor(self)

    connection = Connection()
    assert fetch_official_news_audit(connection, GoldConfig("workspace", "vigie", "gold_observations")) == {"run_id": "r1"}
    assert len(connection.statements) == 2 and "per_source_json" in connection.statements[0] and "per_source_json" not in connection.statements[1]


# --- 2026-12-20 redesign: compact status, readable Toronto times, alerts kept visible ---------------
from source_status import render_critical_alerts, render_source_status, status_summary  # noqa: E402


class Recorder:
    """Minimal Streamlit stand-in: keeps what a page would show, in order."""
    def __init__(self):
        self.text, self.errors = "", []
        self.sidebar = nullcontext()

    def markdown(self, body, **kwargs):
        self.text += body

    def caption(self, body):
        self.text += body

    def metric(self, label, value, *args, **kwargs):
        self.text += f"{label} {value}"

    def error(self, body):
        self.errors.append(body)

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def test_format_time_is_toronto_minute_precision():
    assert format_time("2026-12-20 11:16:03.463908+00:00") == "2026-12-20 06:16"
    assert format_time(datetime(2026, 7, 1, 12, 0)) == "2026-07-01 08:00"   # naive means UTC; summer time
    assert format_time(None) == "—"
    assert format_time("pas une date") == "pas une date"


def test_status_summary_puts_critical_alerts_first():
    ok = [SourceRow("MFC", "ok", "")]
    assert status_summary(ok, []) == ("ok", "Données à jour")
    assert status_summary(ok + [SourceRow("SLF", "warn", "x")], []) == ("warn", "1 source(s) à vérifier")
    assert status_summary(ok, [SourceRow("TD", "error", "KPI non publiés")]) == ("error", "1 alerte(s) critique(s)")


def test_compact_sidebar_has_no_sentences_and_full_status_has_them():
    rows = [SourceRow("MFC", "ok", "2026-Q3 · à jour · collecté 2026-12-20 11:16")]
    compact, full = Recorder(), Recorder()
    render_sidebar(compact, [SidebarSection("Finance", "4 / 4", None, rows)], [])
    render_source_status(full, [SidebarSection("Finance", "4 / 4", None, rows)], [])
    assert "collecté" not in compact.text and "MFC" in compact.text
    assert "collecté" in full.text


def test_critical_alerts_are_rendered_as_errors():
    view = Recorder()
    render_critical_alerts(view, [SourceRow("TD", "error", "2026-Q4: KPI P&C non publiés")])
    assert view.errors == ["TD : 2026-Q4: KPI P&C non publiés"]
    quiet = Recorder()
    render_critical_alerts(quiet, [])
    assert quiet.errors == []


def test_alert_rows_show_a_retried_alert_once():
    alert = {"status": "alert", "entity": "TD", "message": "2026-Q4: KPI P&C non publiés"}
    assert alert_rows([alert, dict(alert, observed_at="later")]) == [SourceRow("TD", "error", "2026-Q4: KPI P&C non publiés")]


def test_pnc_last_run_time_is_toronto_without_a_utc_label():
    audit = {"status": "needs_review", "candidate_count": 1, "observed_at": "2026-12-20T16:16:00+00:00", "missing_sources_json": "[]"}
    text = by_name(pnc_acquisition_rows(["IFC"], {}, audit))["Dernier run"].text
    assert text.startswith("2026-12-20 11:16 ·") and "UTC" not in text
