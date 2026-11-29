"""Official Sun Life filings read from SEC EDGAR.

sunlife.com has answered every automated reader with HTTP 403 since 2026-11-21 (DataDome bot protection). Sun Life
files its quarterly report to shareholders and its earnings release with the SEC as exhibits to a Form 6-K, so EDGAR
is the official fallback. EDGAR's fair-access policy requires a declared User-Agent with a contact address; the Vigie
reuses the identity it already declares to the P&C insurers. Requests stay a handful per run, far below EDGAR's limit.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Callable
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from vigie_databricks.finance_discovery import DiscoveredFinancialDocument
# One declared identity for the whole Vigie; only the string is shared, no P&C data or table.
from vigie_databricks.pnc_discovery import USER_AGENT as SEC_USER_AGENT

SEC_HOSTS = frozenset({"data.sec.gov", "www.sec.gov"})
SLF_CIK = "1097362"
SLF_SUBMISSIONS_URL = f"https://data.sec.gov/submissions/CIK{int(SLF_CIK):010d}.json"
_QUARTER_ENDS = {(3, 31): 1, (6, 30): 2, (9, 30): 3, (12, 31): 4}
_SHAREHOLDER_REPORT = re.compile(r"shareho|shrpt", re.I)
_EARNINGS_RELEASE = re.compile(r"enr|earning|release", re.I)


def is_sec_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname in SEC_HOSTS


def _validate(url: str) -> None:
    parts = urlsplit(url)
    if not is_sec_url(url) or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("unapproved SEC URL")


def read_sec(url: str, *, accept: str = "application/json", timeout_seconds: int = 20,
             max_response_bytes: int = 2_000_000) -> tuple[bytes, str]:
    """Read one SEC resource with the declared identity, refusing any redirect off the SEC hosts."""
    _validate(url)

    class Redirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _validate(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    request = Request(url, headers={"User-Agent": SEC_USER_AGENT, "Accept": accept})
    with build_opener(Redirect()).open(request, timeout=timeout_seconds) as response:
        payload = response.read(max_response_bytes + 1)
        if len(payload) > max_response_bytes:
            raise ValueError("SEC response exceeds the configured size limit")
        return payload, response.headers.get_content_type().lower()


def fetch_sec_json(url: str) -> dict[str, Any]:
    payload, content_type = read_sec(url)
    if content_type not in {"application/json", "text/json"}:
        raise ValueError(f"unexpected SEC content type: {content_type}")
    return json.loads(payload.decode("utf-8"))


def quarter_of(report_date: str) -> str | None:
    """``2026-09-30`` -> ``2026-Q3``; any date that is not a calendar quarter end -> None."""
    try:
        value = date.fromisoformat(report_date)
    except ValueError:
        return None
    quarter = _QUARTER_ENDS.get((value.month, value.day))
    return f"{value.year}-Q{quarter}" if quarter else None


def _main_exhibit(items: list[dict[str, Any]], primary_document: str) -> tuple[str, int] | None:
    """The filing's largest HTML exhibit, ranked shareholder report (2) before earnings release (1).

    The kind is read from the exhibit name, then from the 6-K cover name (``...wrap3shareho.htm``,
    ``...wrap1enr.htm``). A filing of any other kind is ignored.
    """
    exhibits = []
    for item in items:
        name = str(item.get("name", ""))
        lowered = name.lower()
        if not lowered.endswith((".htm", ".html")) or name == primary_document or "index" in lowered:
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        exhibits.append((size, name))
    if not exhibits:
        return None
    name = max(exhibits)[1]
    for label in (name, primary_document):
        if _SHAREHOLDER_REPORT.search(label):
            return name, 2
        if _EARNINGS_RELEASE.search(label):
            return name, 1
    return None


def discover_slf_edgar_documents(fetch_json: Callable[[str], dict[str, Any]] = fetch_sec_json, *,
                                 max_filings: int = 4) -> list[DiscoveredFinancialDocument]:
    """Sun Life's own quarter-end 6-K exhibits, newest period first and shareholder report before release.

    Only filings submitted by Sun Life itself (accession prefix = its CIK) are read: its filing agent submits the
    other 6-Ks (debenture notices, appointments), which never carry the quarterly metrics. At most ``max_filings``
    filing indexes are requested.
    """
    if not 1 <= max_filings <= 8:
        raise ValueError("max_filings must be between 1 and 8")
    recent = fetch_json(SLF_SUBMISSIONS_URL).get("filings", {}).get("recent", {})
    columns = ("accessionNumber", "form", "reportDate", "primaryDocument")
    own_prefix = f"{int(SLF_CIK):010d}-"
    ranked = []
    inspected = 0
    for accession, form, report_date, primary_document in zip(*(recent.get(column, []) for column in columns)):
        period = quarter_of(str(report_date))
        if form != "6-K" or not str(accession).startswith(own_prefix) or period is None:
            continue
        if inspected >= max_filings:
            break
        inspected += 1
        folder = f"https://www.sec.gov/Archives/edgar/data/{SLF_CIK}/{str(accession).replace('-', '')}"
        exhibit = _main_exhibit(fetch_json(f"{folder}/index.json").get("directory", {}).get("item", []),
                                str(primary_document))
        if exhibit is None:
            continue
        name, preference = exhibit
        year, quarter = period.split("-Q")
        kind = "report to shareholders" if preference == 2 else "earnings release"
        ranked.append((period, preference, DiscoveredFinancialDocument(
            "quarterly_report", f"{folder}/{name}", f"SLF Q{quarter} {year} {kind}",
        )))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in ranked]
