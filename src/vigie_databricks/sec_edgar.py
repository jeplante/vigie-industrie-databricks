"""Official Sun Life filings read from SEC EDGAR.

sunlife.com has answered every automated reader with HTTP 403 since 2026-11-21 (DataDome bot protection). Sun Life
files its quarterly report to shareholders and its earnings release with the SEC as exhibits to a Form 6-K, so EDGAR
is the official fallback. EDGAR's fair-access policy requires a declared User-Agent with a contact address; the Vigie
reuses the identity it already declares to the P&C insurers. Requests stay a handful per run, far below EDGAR's limit.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from html.parser import HTMLParser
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


def fetch_sec_html(url: str) -> str:
    payload, content_type = read_sec(url, accept="text/html")
    if content_type not in {"text/html", "application/xhtml+xml"}:
        raise ValueError(f"unexpected SEC content type: {content_type}")
    return payload.decode("utf-8", errors="replace")


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0

    # Block boundaries become line breaks, so a headline and its sub-headline stay apart.
    BLOCKS = {"p", "div", "br", "tr", "td", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"}

    def handle_starttag(self, tag, attrs):
        self._hidden += tag in {"style", "script", "title"}
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"style", "script", "title"} and self._hidden:
            self._hidden -= 1
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._hidden:
            self.parts.append(data)


_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
# CNW dateline: ``TORONTO, Nov. 18, 2026 /CNW/ --`` (dash style varies between releases).
_DATELINE = re.compile(r"\b[A-Z][A-Z .'-]+, (?P<month>[A-Z][a-z]{2,8})\.? (?P<day>\d{1,2}), (?P<year>\d{4}) /CNW/ *[-\u2013\u2014]*")


def parse_release(html: str) -> dict[str, object] | None:
    """Headline, date and opening of a Sun Life news release exhibit; None when its shape is not recognized.

    The headline is the first block after the last ``Exhibit 99.x`` marker and before the CNW dateline, which every
    release filed by Sun Life's agent carries; a sub-headline in the next block is left out. The exhibit opens
    with EDGAR's document header (``EX-99.1 2 ex991.htm NEWS RELEASE DATED ...``) before that marker. Nothing is
    guessed: an unrecognized exhibit is skipped.
    """
    parser = _Text()
    parser.feed(html)
    parser.close()
    raw = "".join(parser.parts)
    text = re.sub(r"\s+", " ", raw).strip()
    match = _DATELINE.search(text)
    if not match:
        return None
    blocks = [line for line in (re.sub(r"\s+", " ", part).strip() for part in raw.split("\n")) if line]
    head: list[str] = []
    for block in blocks:
        found = _DATELINE.search(block)
        if found:
            head.append(block[:found.start()].strip())
            break
        head.append(block)
    marker = max((index for index, block in enumerate(head) if re.search(r"Exhibit\s+99\.\d+", block, re.I)),
                 default=None)
    if marker is not None:
        rest = re.split(r"Exhibit\s+99\.\d+", head[marker], flags=re.I)[-1].strip()
        head = ([rest] if rest else []) + head[marker + 1:]
    head = [block for block in head if block]
    headline = head[0] if head else ""
    if re.match(r"EX-99", headline, flags=re.I):
        return None
    month = _MONTHS.get(match["month"][:3].lower())
    if not headline or len(headline) > 300 or month is None:
        return None
    try:
        published = datetime(int(match["year"]), month, int(match["day"]), tzinfo=UTC)
    except ValueError:
        return None
    body = text[match.end():].strip()
    summary = body[:400].rsplit(" ", 1)[0] + " ..." if len(body) > 400 else body
    return {"headline": headline, "published_at": published, "summary": summary}


def discover_slf_announcements(fetch_json: Callable[[str], dict[str, Any]] = fetch_sec_json,
                               fetch_html: Callable[[str], str] = fetch_sec_html, *,
                               max_filings: int = 6) -> list[dict[str, object]]:
    """Releases Sun Life's filing agent submitted as 6-K exhibits (dividends, debentures, notices), newest first.

    At most ``max_filings`` agent filings are opened (two requests each: index and release exhibit).
    """
    if not 1 <= max_filings <= 10:
        raise ValueError("max_filings must be between 1 and 10")
    recent = fetch_json(SLF_SUBMISSIONS_URL).get("filings", {}).get("recent", {})
    own_prefix = f"{int(SLF_CIK):010d}-"
    found: list[dict[str, object]] = []
    inspected = 0
    for accession, form in zip(recent.get("accessionNumber", []), recent.get("form", [])):
        if form != "6-K" or str(accession).startswith(own_prefix):
            continue
        if inspected >= max_filings:
            break
        inspected += 1
        folder = f"https://www.sec.gov/Archives/edgar/data/{SLF_CIK}/{str(accession).replace('-', '')}"
        names = [str(item.get("name", "")) for item in fetch_json(f"{folder}/index.json").get("directory", {}).get("item", [])]
        exhibits = sorted(name for name in names if re.fullmatch(r"ex99\d*\.html?", name, re.I))
        if not exhibits:
            continue
        release = parse_release(fetch_html(f"{folder}/{exhibits[0]}"))
        if release:
            found.append({**release, "source_url": f"{folder}/{exhibits[0]}"})
    return found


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
