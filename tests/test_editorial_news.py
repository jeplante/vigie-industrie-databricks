from datetime import UTC, datetime
from pathlib import Path

import pytest

from vigie_databricks.editorial_news import editorial_row, load_editorial_news, load_sources
from vigie_databricks.news_bronze import NewsSource, parse_sources_json


def test_editorial_sources_are_allowlisted_and_typed():
    sources = load_sources(Path(__file__).parents[1] / "config" / "editorial_news_sources.json")
    assert {source.source_id for source in sources} == {
        "advisor_ca", "investment_executive", "insurance_journal",
        "insurance_canada", "naifa_advisor_today", "artemis",
    }
    assert {source.source_id for source in sources if source.enabled} == {
        "insurance_journal", "insurance_canada", "naifa_advisor_today", "artemis",
    }
    assert {source.source_type for source in sources} == {"editorial_wealth", "editorial_insurance"}


def test_editorial_row_assigns_company_and_editorial_category():
    source = NewsSource("investment_executive", "https://www.investmentexecutive.com/feed/", source_type="editorial_wealth")
    row = editorial_row({"article_id": "a", "source_url": "https://www.investmentexecutive.com/a", "title_raw": "Manulife wealth update", "description_raw": "Sun Life also commented.", "published_at_iso": "2026-09-10T10:00:00+00:00", "fetched_at": datetime.now(UTC).isoformat(), "content_hash": "h"}, source)
    assert row["relevant_company_ids"] == ["MFC", "SLF"]
    assert row["categories"] == ["Gestion de patrimoine"]


def test_editorial_source_type_is_accepted_but_unknown_type_is_not():
    assert parse_sources_json('[{"source_id":"advisors","url":"https://www.advisor.ca/feed/","source_type":"editorial_wealth"}]')[0].source_type == "editorial_wealth"


def test_editorial_lookback_is_bounded():
    with pytest.raises(ValueError, match="lookback_days"):
        load_editorial_news(None, "unused", "unused", lookback_days=0)


SOURCES = Path(__file__).parents[1] / "config" / "editorial_news_sources.json"


class NoWriteSpark:
    """Any table access fails the test: a short batch must not reach Delta."""
    def __getattr__(self, name):
        raise AssertionError(f"Spark used for {name} although the batch is below the source threshold")


def _article(source_id):
    return {"article_id": source_id, "source": source_id, "source_url": f"https://example.com/{source_id}",
            "title_raw": "Manulife update", "description_raw": "", "content_hash": "h",
            "published_at_iso": datetime.now(UTC).isoformat(), "fetched_at": datetime.now(UTC).isoformat()}


def test_short_batch_is_not_written_and_retention_does_not_run(monkeypatch):
    monkeypatch.setattr("vigie_databricks.editorial_news.acquire_sources",
                        lambda sources, max_articles: ([_article("artemis")], 1, 3))
    result = load_editorial_news(NoWriteSpark(), str(SOURCES), "t", dry_run=False, minimum_sources=2)
    assert result["published"] is False and result["sources_succeeded"] == 1 and result["inserted_rows"] == 0


def test_batch_at_threshold_is_written(monkeypatch):
    monkeypatch.setattr("vigie_databricks.editorial_news.acquire_sources",
                        lambda sources, max_articles: ([_article("artemis"), _article("insurance_journal")], 2, 2))
    with pytest.raises(AssertionError, match="Spark used"):
        load_editorial_news(NoWriteSpark(), str(SOURCES), "t", dry_run=False, minimum_sources=2)


def test_minimum_sources_is_bounded_by_enabled_sources():
    with pytest.raises(ValueError, match="enabled sources"):
        load_editorial_news(None, str(SOURCES), "t", minimum_sources=5)
    with pytest.raises(ValueError, match="enabled sources"):
        load_editorial_news(None, str(SOURCES), "t", minimum_sources=0)


def test_task_fails_after_a_short_batch_without_writing(monkeypatch):
    import sys
    from types import ModuleType, SimpleNamespace
    pyspark, sql = ModuleType("pyspark"), ModuleType("pyspark.sql")
    sql.SparkSession = SimpleNamespace(builder=SimpleNamespace(getOrCreate=lambda: NoWriteSpark()))
    monkeypatch.setitem(sys.modules, "pyspark", pyspark)
    monkeypatch.setitem(sys.modules, "pyspark.sql", sql)
    monkeypatch.delitem(sys.modules, "vigie_databricks.tasks.editorial_news", raising=False)
    monkeypatch.delitem(sys.modules, "vigie_databricks.editorial_news", raising=False)
    import importlib
    task = importlib.import_module("vigie_databricks.tasks.editorial_news")
    calls = []

    def short(spark, sources_path, target, **kwargs):
        calls.append(kwargs)
        return {"sources_succeeded": 1, "published": False}

    monkeypatch.setattr(task, "load_editorial_news", short)
    monkeypatch.setattr(sys, "argv", ["editorial_news", "--sources-path", str(SOURCES), "--dry-run", "false"])
    with pytest.raises(ValueError, match="last published articles are kept"):
        task.main()
    assert calls[0]["minimum_sources"] == 2
