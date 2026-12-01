"""Sun Life read from SEC EDGAR: discovery, declared identity, HTML text, and the official news row."""

from __future__ import annotations

from urllib.error import HTTPError

import pytest

from vigie_databricks import finance_acquisition, sec_edgar
from vigie_databricks.finance_extraction import extract_document_text
from vigie_databricks.official_news import acquire_sunlife_news
from vigie_databricks.sec_edgar import SLF_SUBMISSIONS_URL, discover_slf_edgar_documents, quarter_of

FOLDER = "https://www.sec.gov/Archives/edgar/data/1097362/"

# Shapes taken from Sun Life's EDGAR record of 2026-11 (accessions, cover names, exhibit names and sizes).
SUBMISSIONS = {"filings": {"recent": {
    "accessionNumber": ["0001279569-26-001089", "0001097362-26-000034", "0001097362-26-000032",
                        "0001279569-26-001042", "0001097362-26-000027", "0001097362-26-000020"],
    "form": ["6-K", "6-K", "6-K", "6-K", "N-PX", "6-K"],
    "reportDate": ["2026-11-18", "2026-09-30", "2026-09-30", "2026-11-04", "2026-06-30", "2026-06-30"],
    "primaryDocument": ["sunlife6k.htm", "a2026q3form6-kwrap3shareho.htm", "a2026q3form6-kwrap1enr.htm",
                        "sunlife6k.htm", "primary_doc.xml", "a2026q2form6-kwrap3shareho.htm"],
}}}
INDEXES = {
    "000109736226000034": [{"name": "a2026q3form6-kwrap3shareho.htm", "size": "17559"},
                           {"name": "q32026shareholdersreport.htm", "size": "3807568"},
                           {"name": "a2026q3certificationinteri.htm", "size": "24697"},
                           {"name": "hmh-signaturea.jpg", "size": "155777"},
                           {"name": "0001097362-26-000034-index.html", "size": ""}],
    "000109736226000032": [{"name": "a2026q3form6-kwrap1enr.htm", "size": "15000"},
                           {"name": "q32026newsrelease.htm", "size": "900000"}],
    "000109736226000020": [{"name": "q22026shareholdersreport.htm", "size": "3700000"}],
}


def fake_edgar(requests):
    def fetch(url):
        requests.append(url)
        if url == SLF_SUBMISSIONS_URL:
            return SUBMISSIONS
        accession = url.removeprefix(FOLDER).split("/")[0]
        return {"directory": {"item": INDEXES.get(accession, [])}}  # agent filings: no exhibit, skipped
    return fetch


def test_discovery_keeps_sun_life_quarter_end_filings_newest_first_report_before_release():
    requests = []
    documents = discover_slf_edgar_documents(fake_edgar(requests))

    assert [(item.title, item.source_url.removeprefix(FOLDER)) for item in documents] == [
        ("SLF Q3 2026 report to shareholders", "000109736226000034/q32026shareholdersreport.htm"),
        ("SLF Q3 2026 earnings release", "000109736226000032/q32026newsrelease.htm"),
        ("SLF Q2 2026 report to shareholders", "000109736226000020/q22026shareholdersreport.htm"),
    ]
    # The filing agent's 6-Ks and the N-PX are never opened.
    assert requests == [SLF_SUBMISSIONS_URL] + [f"{FOLDER}{accession}/index.json" for accession in
                                                ("000109736226000034", "000109736226000032", "000109736226000020")]


def test_discovery_is_bounded():
    requests = []
    documents = discover_slf_edgar_documents(fake_edgar(requests), max_filings=1)
    assert [item.title for item in documents] == ["SLF Q3 2026 report to shareholders"]
    assert len(requests) == 2
    with pytest.raises(ValueError):
        discover_slf_edgar_documents(fake_edgar([]), max_filings=0)


def test_filing_of_another_kind_is_ignored():
    submissions = {"filings": {"recent": {"accessionNumber": ["0001097362-26-000040"], "form": ["6-K"],
                                          "reportDate": ["2026-12-31"], "primaryDocument": ["a2026form6-kwrap.htm"]}}}
    fetch = lambda url: submissions if url == SLF_SUBMISSIONS_URL else {"directory": {"item": [
        {"name": "a2026form6-kwrap.htm", "size": "1000"}, {"name": "redemptionnotice.htm", "size": "5000"}]}}
    assert discover_slf_edgar_documents(fetch) == []


@pytest.mark.parametrize(("report_date", "period"), [
    ("2026-03-31", "2026-Q1"), ("2026-06-30", "2026-Q2"), ("2026-09-30", "2026-Q3"), ("2025-12-31", "2025-Q4"),
    ("2026-11-04", None), ("", None),
])
def test_quarter_of(report_date, period):
    assert quarter_of(report_date) == period


def test_sec_reader_refuses_other_hosts_before_any_request():
    # conftest replaces read_sec; the original is kept on the module's validator.
    with pytest.raises(ValueError, match="unapproved SEC URL"):
        sec_edgar._validate("https://www.sunlife.com/en/")
    with pytest.raises(ValueError, match="unapproved SEC URL"):
        sec_edgar._validate("http://www.sec.gov/Archives/")
    sec_edgar._validate("https://data.sec.gov/submissions/CIK0001097362.json")


def test_sec_document_download_declares_the_vigie_identity(monkeypatch):
    seen = []

    def unchanged(request, timeout):
        seen.append(request.get_header("User-agent"))
        raise HTTPError(request.full_url, 304, "Not Modified", {}, None)

    monkeypatch.setattr(finance_acquisition, "urlopen", unchanged)
    from pathlib import Path
    from vigie_databricks.insurer_contract import load_insurer_contract
    contract = load_insurer_contract(Path(__file__).resolve().parents[1] / "config")
    finance_acquisition.acquire_financial_document(
        contract, "SLF", "quarterly_report", f"{FOLDER}000109736226000034/q32026shareholdersreport.htm",
        known_content_hash="a" * 64, etag='"prior"')
    finance_acquisition.acquire_financial_document(
        contract, "IAG", "quarterly_report", "https://ia.ca/report.pdf", known_content_hash="a" * 64, etag='"p"')

    assert seen == [sec_edgar.SEC_USER_AGENT, "VigieDatabricks/1.0"]
    assert "contact" in sec_edgar.SEC_USER_AGENT and "@" in sec_edgar.SEC_USER_AGENT


def test_html_text_drops_markup_and_styles_before_the_bound():
    filler = "<div style='margin:0'>" + "<span style='font-family:Arial'></span>" * 20_000 + "</div>"
    html = (f"<html><head><style>td {{ color: red }}</style></head><body>{filler}"
            "<table><tr><td>Underlying net income</td><td>$</td><td>1,146</td></tr></table></body></html>")
    text = extract_document_text(html.encode(), "text/html", max_characters=200)

    assert text == "Underlying net income $ 1,146"


def test_sunlife_news_row_is_the_latest_results_filing():
    rows = acquire_sunlife_news(fake_edgar([]))

    assert len(rows) == 1
    assert rows[0]["title"] == "Sun Life — Résultats financiers 2026-Q3"
    assert rows[0]["source_url"] == f"{FOLDER}000109736226000032/q32026newsrelease.htm"
    assert rows[0]["company_id"] == "SLF"


def test_sunlife_news_fails_closed_without_a_filing():
    with pytest.raises(ValueError, match="no Sun Life results filing"):
        acquire_sunlife_news(lambda url: {"filings": {"recent": {}}})


def test_app_shows_official_news_hosted_on_sec_gov():
    from apps.gold_viewer.gold_data import _official_news_filters
    assert "'www.sec.gov'" in _official_news_filters()[-1]


# Sun Life's agent-filed 6-Ks of 2026-10/11: cover sunlife6k.htm, release in ex991.htm (titles and datelines as filed).
AGENT_RELEASES = {
    "000127956926001089": ("Sunlife redeems Series 2021-1 Subordinated Unsecured 2.46% Fixed/Floating Debentures",
                           "TORONTO, Nov. 18, 2026 /CNW/ -- "),
    "000127956926001042": ("Sunlife increases Common Share dividend and declares dividends on Preferred Shares payable in Q4 2026",
                           "TORONTO, Nov. 4, 2026 /CNW/ -- "),
    "000127956926000962": ("Sun Life cautions shareholders regarding Ocehan LLC's below-market bid for shares",
                           "TORONTO, Oct. 8, 2026 /CNW/ - "),
}
AGENT_SUBMISSIONS = {"filings": {"recent": {
    "accessionNumber": ["0001279569-26-001089", "0001097362-26-000034", "0001279569-26-001042", "0001279569-26-000962"],
    "form": ["6-K", "6-K", "6-K", "6-K"],
    "reportDate": ["2026-11-18", "2026-09-30", "2026-11-04", "2026-10-08"],
    "primaryDocument": ["sunlife6k.htm", "a2026q3form6-kwrap3shareho.htm", "sunlife6k.htm", "sunlife6k.htm"],
}}}


def release_html(headline, dateline, body="Sun Life Financial Inc. (TSX: SLF) (NYSE: SLF) today announced the item. " * 12):
    return (f"<html><head><title>ex991</title><style>p {{margin:0}}</style></head><body>"
            f"<p>EX-99.1 2 ex991.htm NEWS RELEASE DATED OCTOBER 8, 2026</p>"
            f"<p>Exhibit 99.1</p><img src='logo.jpg'><p>{headline}</p><p>{dateline}{body}</p>"
            "<p><b>About Sun Life</b></p></body></html>")


def agent_edgar(requests):
    def fetch_json(url):
        requests.append(url)
        if url == SLF_SUBMISSIONS_URL:
            return AGENT_SUBMISSIONS
        accession = url.removeprefix(FOLDER).split("/")[0]
        if accession in AGENT_RELEASES:
            return {"directory": {"item": [{"name": "sunlife6k.htm"}, {"name": "ex991.htm"}, {"name": "ex991.pdf"},
                                           {"name": "logo.jpg"}]}}
        return {"directory": {"item": INDEXES[accession]}}

    def fetch_html(url):
        requests.append(url)
        headline, dateline = AGENT_RELEASES[url.removeprefix(FOLDER).split("/")[0]]
        return release_html(headline, dateline)
    return fetch_json, fetch_html


def test_parse_release_reads_headline_date_and_opening():
    headline, dateline = AGENT_RELEASES["000127956926000962"]
    release = sec_edgar.parse_release(release_html(headline, dateline))
    assert release["headline"] == headline
    assert release["published_at"].isoformat() == "2026-10-08T00:00:00+00:00"
    assert release["summary"].startswith("Sun Life Financial Inc. (TSX: SLF)") and release["summary"].endswith(" ...")
    assert len(release["summary"]) <= 404


def test_parse_release_skips_an_unrecognized_exhibit():
    assert sec_edgar.parse_release("<p>Exhibit 99.1</p><p>Material change report</p>") is None
    assert sec_edgar.parse_release(release_html("", "TORONTO, Nov. 4, 2026 /CNW/ -- ")) is None


def test_agent_announcements_are_read_from_their_ex991_exhibit_only():
    requests = []
    fetch_json, fetch_html = agent_edgar(requests)
    found = sec_edgar.discover_slf_announcements(fetch_json, fetch_html)
    assert [item["headline"] for item in found] == [AGENT_RELEASES[a][0] for a in
                                                     ("000127956926001089", "000127956926001042", "000127956926000962")]
    assert all(item["source_url"].endswith("/ex991.htm") for item in found)
    # Sun Life's own quarterly filing is not opened here; each agent filing costs two requests.
    assert not any("000109736226000034" in url for url in requests)
    assert len(requests) == 1 + 2 * 3
    assert len(sec_edgar.discover_slf_announcements(*agent_edgar([]), max_filings=1)) == 1


def test_sunlife_news_adds_financial_announcements_after_the_results_row():
    fetch_json, fetch_html = agent_edgar([])
    combined = lambda url: (fake_edgar([])(url) if "index.json" in url and url.removeprefix(FOLDER).split("/")[0] in INDEXES
                            else fetch_json(url))
    rows = acquire_sunlife_news(combined, fetch_html)
    assert [row["title"] for row in rows] == [
        "Sun Life — Résultats financiers 2026-Q3",
        AGENT_RELEASES["000127956926001089"][0],
        AGENT_RELEASES["000127956926001042"][0],
    ]  # the mini-tender caution matches no financial keyword, as with the former newsroom filter
    assert rows[1]["published_at"].date().isoformat() == "2026-11-18"
    assert rows[1]["source_url"].endswith("000127956926001089/ex991.htm")


def test_parse_release_drops_the_edgar_document_header():
    # As published on 2026-11-30: the EDGAR header and marker preceded the headline in the extracted text.
    html = ("<p>EX-99.1 2 ex991.htm NEWS RELEASE DATED SEPTEMBER 29, 2026</p><p>Exhibit 99.1</p>"
            "<p>Sun Life Announces Executive Appointment to Lead Investor Relations</p>"
            "<p>TORONTO, Sept. 29, 2026 /CNW/ - Sun Life Financial Inc. today announced.</p>")
    release = sec_edgar.parse_release(html)
    assert release["headline"] == "Sun Life Announces Executive Appointment to Lead Investor Relations"
    assert release["published_at"].date().isoformat() == "2026-09-29"
    assert sec_edgar.parse_release("<p>EX-99.1 2 ex991.htm NEWS RELEASE</p><p>TORONTO, Sept. 29, 2026 /CNW/ - x</p>") is None


def test_parse_release_keeps_the_headline_without_its_sub_headline():
    # As published on 2026-11-30: the sub-headline was glued to the headline.
    html = ("<p>EX-99.1 2 ex991.htm NEWS RELEASE DATED SEPTEMBER 29, 2026</p><p>Exhibit 99.1</p><img src='logo.jpg'>"
            "<p><b>Sun Life Announces Executive Appointment to Lead Investor Relations</b></p>"
            "<p><i>Darko Mihelic joins Sun Life as Senior Vice-President, Head of Investor Relations</i></p>"
            "<p>TORONTO, Sept. 29, 2026 /CNW/ - Sun Life Financial Inc. today announced.</p>")
    release = sec_edgar.parse_release(html)
    assert release["headline"] == "Sun Life Announces Executive Appointment to Lead Investor Relations"
    assert release["summary"] == "Sun Life Financial Inc. today announced."


def test_parse_release_reads_a_headline_split_by_line_breaks_inside_one_block():
    html = "<div>Exhibit 99.1<br>Sunlife redeems Series 2021-1 Debentures<br>TORONTO, Nov. 18, 2026 /CNW/ -- Text.</div>"
    release = sec_edgar.parse_release(html)
    assert release["headline"] == "Sunlife redeems Series 2021-1 Debentures"
