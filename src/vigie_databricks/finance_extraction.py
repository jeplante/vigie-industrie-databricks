"""Deterministic, source-specific financial KPI extraction."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
import re

from pypdf import PdfReader

from vigie_databricks.insurer_contract import InsurerContract


ALIASES = {
    # Manulife states its total assets under management and administration as "AUMA as at June 30, 2026 was $1.7 trillion";
    # the same concept as Great-West Lifeco's total client assets.
    "MFC": {"core_eps": ("core EPS", "BPA tire des activites de base"), "core_earnings": ("core earnings",), "net_income": ("net income attributed to shareholders",), "core_roe": ("core ROE",), "licat_ratio": ("LICAT ratio",), "total_client_assets": ("AUMA as at",)},
    "SLF": {"core_eps": ("underlying EPS", "underlying earnings per share"), "core_earnings": ("underlying net income",), "net_income": ("reported net income",), "core_roe": ("underlying ROE",), "licat_ratio": ("LICAT ratio",), "assets_under_management": ("assets under management",)},
    "GWO": {"core_eps": ("base EPS", "base earnings per common share", "base earnings per share"), "core_earnings": ("Lifeco base earnings", "base earnings"), "net_income": ("Lifeco net earnings - common shareholders", "net earnings"), "core_roe": ("consolidated base ROE", "base return on equity", "base ROE"), "licat_ratio": ("LICAT ratio",), "total_client_assets": ("total client assets", "total assets under administration (AUA)", "total assets under administration")},
    "IAG": {"core_eps": ("core EPS",), "core_earnings": ("core earnings",), "net_income": ("net income attributed to common shareholders",), "core_roe": ("core ROE",), "licat_ratio": ("solvency ratio", "LICAT ratio"), "assets_under_administration": ("assets under management and assets under administration", "assets under management and administration", "assets under administration")},
}
EXPECTED_METRICS = {company_id: frozenset(metrics) for company_id, metrics in ALIASES.items()}
NUMBER_PATTERN = r"\d{1,3}(?:[ ,]\d{3})+|\d+(?:[.,]\d+)?"
TABLE_NUMBER_PATTERN = r"\d{1,3}(?:,\d{3})+|\d+(?:[.,]\d+)?"
VALUE_PATTERN = re.compile(
    rf"(?:(?P<prefix_currency>\$)\s*(?P<prefix_number>{NUMBER_PATTERN})(?:\s*(?P<prefix_scale>trillion|billion|million))?|(?P<suffix_number>{NUMBER_PATTERN})\s*(?P<suffix_unit>trillion|billion|million|T\$|G\$|M\$|\$|%))",
    re.IGNORECASE,
)
# A value that follows another earnings label belongs to that label (``core earnings, with quarterly net income
# attributed to common shareholders of $248 million``): the history held net income as core earnings for MFC and IAG.
FOREIGN_LABELS = {
    "core_earnings": re.compile(r"net income|net earnings|reported earnings", re.IGNORECASE),
    "net_income": re.compile(r"core earnings|underlying|base earnings", re.IGNORECASE),
}
# Fourth-quarter releases lead with the full year (``Manulife reports 2022 net income of $7.3 billion``,
# ``Core earnings of $7.2 billion in 2024``); the quarter follows (``and $1.6 billion in 4Q24``).
ANNUAL_SENTENCE = re.compile(r"\breports?\s+(?:its\s+)?20\d{2}\b|\bfull[- ]year\b|\bannual\s*$", re.IGNORECASE)
ANNUAL_SUFFIX = re.compile(r"\s*in\s+(?:fiscal\s+)?20\d{2}\b(?!-)", re.IGNORECASE)
CHANGE_PREFIX = re.compile(r"\b(?:up|down|increased|decreased|higher|lower)\s*$", re.IGNORECASE)
# Manulife rounds these amounts in prose (``$1.1 billion``, ``$1.7 trillion``) and states them exactly in its tables:
# ``Net income attributed to shareholders1 $ 1,147 $ 485`` (millions) and ``Total assets under management and
# administration ($ billions)(3),(4) 1,705.3 1,704.4 1,603.1``. Some fonts split ``attrib uted``.
_REFERENCES = r"(?:\d|\(\d+\)|,)*"
MFC_TOTAL_AUMA_LABEL = "Total assets under management and administration"
_MFC_AUMA_ROW = MFC_TOTAL_AUMA_LABEL + r"\s*\(\$\s?billions\)" + _REFERENCES
MFC_TABLE_ROWS = {
    "net_income": (re.compile(
        r"net income(?: \(loss\))? attrib ?uted to shareholders" + _REFERENCES
        + r"(?: / Transitional)? \$ ?(?P<number>\d{1,3}(?:,\d{3})*)(?= \$)", re.IGNORECASE), "million"),
    "core_earnings": (re.compile(
        r"core earnings" + _REFERENCES + r" \$ ?(?P<number>\d{1,3}(?:,\d{3})*)(?= \$)", re.IGNORECASE), "million"),
    # A few reports are read column by column: the current quarter is still the first amount above 1,000 billion.
    "total_client_assets": (re.compile(
        _MFC_AUMA_ROW + r".{0,1500}?(?<![\d,.])(?P<number>\d,\d{3}\.\d)(?!\d)", re.IGNORECASE), "billion"),
}
_MFC_AUMA_COLUMNS = re.compile(
    _MFC_AUMA_ROW + r" (?P<current>[\d,]+\.\d) (?P<previous>[\d,]+\.\d) (?P<year_ago>[\d,]+\.\d)", re.IGNORECASE)
_QUARTER_HEADERS = re.compile(r"(?:\b[1-4]Q\d{2}\b ?){2,}")
# Metrics whose fourth quarter is published only in the next first-quarter report (Manulife's Q4 release has no total).
PRIOR_QUARTER_METRICS = {("MFC", "total_client_assets"): MFC_TOTAL_AUMA_LABEL}


def _sentence_before(text: str, position: int) -> str:
    """Text of the current sentence before ``position``, at most 100 characters (tables have no full stops)."""
    start = max(text.rfind(marker, 0, position) for marker in (". ", "\u2022", ": "))
    return text[max(start, 0, position - 100):position]


@dataclass(frozen=True)
class ExtractedMetric:
    metric_id: str
    value: float
    unit: str
    raw_value: str
    context: str


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"style", "script"}:
            self._hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "script"} and self._hidden:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _normalized_text(content: str) -> str:
    parser = _TextExtractor(); parser.feed(content)
    text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    # Some older PDF fonts split a three-digit percentage at the hundreds
    # position (for example ``1 29%``). Repair only this narrow OCR shape.
    text = re.sub(r"(?<!\d)1\s+([0-9]{2})\s*%", r"1\1%", text)
    # Some fonts space every character of a per-share amount (``$ 1 . 3 6``); rejoin only that shape.
    return re.sub(r"\$ ?(\d) \. (\d) (\d)(?![\d.,])", r"$\1.\2\3", text)


def _rounding_tolerance(metric: ExtractedMetric) -> float:
    """Half a unit of the last digit the prose states, in the metric's unit (``$1.1 billion`` -> 0.05)."""
    stated = list(VALUE_PATTERN.finditer(metric.raw_value))[-1]
    number = stated.group("prefix_number") or stated.group("suffix_number")
    unit = stated.group("prefix_scale") or stated.group("prefix_currency") or stated.group("suffix_unit")
    decimals = len(number.rpartition(".")[2]) if "." in number else 0
    return 0.5 * 10.0 ** -decimals * (_normalized_value("1", unit, metric.unit) or 0.0) + 1e-9


def _exact_table_metric(metric: ExtractedMetric, text: str) -> ExtractedMetric:
    """Replace a rounded prose amount by the exact table amount that rounds to it; otherwise keep the prose."""
    pattern, unit = MFC_TABLE_ROWS[metric.metric_id]
    tolerance = _rounding_tolerance(metric)
    for row in pattern.finditer(text):
        value = _normalized_value(row.group("number"), unit, metric.unit)
        if value is not None and abs(value - metric.value) <= tolerance:
            # The prose stays in the context: it carries the label checked before publication.
            context = f"{row.group(0)[:120]} … {row.group('number')} | {metric.context}"[:500]
            return ExtractedMetric(metric.metric_id, value, metric.unit, row.group(0), context)
    return metric


def extract_prior_quarter_metrics(
    company_id: str, content: str, contract: InsurerContract, reporting_period: str
) -> list[ExtractedMetric]:
    """Fourth-quarter values that only the following first-quarter report states (its second column)."""
    if (company_id, "total_client_assets") not in PRIOR_QUARTER_METRICS or not reporting_period.endswith("-Q1"):
        return []
    text = _normalized_text(content)
    row = _MFC_AUMA_COLUMNS.search(text)
    if row is None:
        return []
    year = int(reporting_period[2:4])
    headers = _QUARTER_HEADERS.findall(text[max(0, row.start() - 4000):row.start()])
    if not headers or headers[-1].split() != [f"1Q{year:02d}", f"4Q{year - 1:02d}", f"1Q{year - 1:02d}"]:
        return []
    unit = contract.metrics["total_client_assets"].unit
    value = _normalized_value(row.group("previous"), "billion", unit)
    return [] if value is None else [ExtractedMetric("total_client_assets", value, unit, row.group(0), row.group(0)[:500])]


def extract_finance_metrics(
    company_id: str, content: str, contract: InsurerContract, reporting_period: str | None = None
) -> list[ExtractedMetric]:
    """Deterministic KPI extraction; ``reporting_period`` ending in ``-Q4`` skips full-year values."""
    fourth_quarter = bool(reporting_period and reporting_period.endswith("-Q4"))
    if company_id not in ALIASES or company_id not in contract.companies:
        raise ValueError("company_id has no configured extractor")
    text = _normalized_text(content)
    extracted: list[ExtractedMetric] = []
    for metric_id, aliases in ALIASES[company_id].items():
        expected_unit = contract.metrics[metric_id].unit
        for alias in aliases:
            # PDF text extraction commonly renders reference markers inline
            # (for example ``Base EPS2 $1.42``). Consume those markers before
            # looking for the financial value so they cannot become the value.
            # Footnote references are attached to the label in extracted PDF
            # text (``Base EPS2``). Whitespace means the following number is a
            # value and must not be consumed as a reference.
            alias_with_reference = re.escape(alias) + r"(?:\d+(?:,\d+)*)?"
            table_pattern = re.compile(
                re.escape(alias)
                + rf".{{0,50}}?\((?:in\s+)?(?P<table_unit>\$|millions?|billions?|trillions?)\)"
                + rf"(?:\s*(?:\(\d+\)|[\u2020\u2021,*]+))*\s*(?:\d+(?:,\d+)*\s+(?=\$))?\$?\s*(?P<table_number>{TABLE_NUMBER_PATTERN})",
                re.IGNORECASE,
            )
            table_match = table_pattern.search(text)
            if table_match:
                table_unit = table_match.group("table_unit").lower().rstrip("s")
                table_value = _normalized_value(table_match.group("table_number"), table_unit, expected_unit)
                if table_value is not None:
                    raw_match = table_match.group(0)
                    if metric_id != "core_earnings" or not re.search(r"per share|adjustments?", raw_match, re.IGNORECASE):
                        extracted.append(ExtractedMetric(metric_id, table_value, expected_unit, raw_match, raw_match[:500]))
                        break
            # Great-West Lifeco's Q4 releases present AUA in a financial-statement
            # table whose heading omits both the currency symbol and scale. Those
            # reports state the table in millions, so normalize its first value
            # only for this source-specific KPI rather than guessing elsewhere.
            if company_id == "GWO" and metric_id == "total_client_assets":
                gwo_aua_table = re.compile(
                    re.escape(alias) + r"(?:\d+(?:,\d+)*)?\s+(?P<table_number>\d{1,3}(?:,\d{3})+)",
                    re.IGNORECASE,
                ).search(text)
                if gwo_aua_table:
                    raw_match = gwo_aua_table.group(0)
                    table_value = _normalized_value(gwo_aua_table.group("table_number"), "million", expected_unit)
                    if table_value is not None:
                        extracted.append(ExtractedMetric(metric_id, table_value, expected_unit, raw_match, raw_match[:500]))
                        break
            alias_pattern = re.compile(alias_with_reference, re.IGNORECASE)
            found = False
            for alias_match in alias_pattern.finditer(text):
                if fourth_quarter and ANNUAL_SENTENCE.search(_sentence_before(text, alias_match.start())):
                    continue
                window = text[alias_match.start():alias_match.end() + 180]
                alias_length = alias_match.end() - alias_match.start()
                for value_match in VALUE_PATTERN.finditer(window, alias_length):
                    raw_match = window[:value_match.end()]
                    foreign = FOREIGN_LABELS.get(metric_id)
                    if foreign and foreign.search(raw_match[alias_length:value_match.start()]):
                        break
                    if fourth_quarter and (
                        ANNUAL_SUFFIX.match(window, value_match.end())
                        or CHANGE_PREFIX.search(raw_match[:value_match.start()])
                    ):
                        continue
                    number = value_match.group("prefix_number") or value_match.group("suffix_number")
                    source_unit = value_match.group("prefix_scale") or value_match.group("prefix_currency") or value_match.group("suffix_unit")
                    numeric = float(number.replace(" ", "").replace(",", "")) if re.fullmatch(r"\d{1,3}(?:[ ,]\d{3})+", number) else float(number.replace(",", "."))
                    if metric_id == "core_earnings" and re.search(r"per share|adjustments?", raw_match, re.IGNORECASE):
                        break
                    if re.search(r"(?:increased|decreased|rose|fell|up|down)\s+(?:\w+\s+){0,3}by\s*$", raw_match[:value_match.start()], re.IGNORECASE):
                        continue
                    if (
                        expected_unit.startswith("CAD_")
                        and source_unit == "$"
                        and re.fullmatch(r"20\d{2}", number)
                        and re.search(r"year-to-date|quarter|20\d{2}", raw_match[:value_match.start()], re.IGNORECASE)
                    ):
                        continue
                    value = _normalized_value(number, source_unit, expected_unit)
                    if value is not None:
                        extracted.append(ExtractedMetric(metric_id, value, expected_unit, raw_match, raw_match[:500]))
                        found = True
                        break
                if found:
                    break
            if found:
                break
    if company_id == "MFC":
        return [_exact_table_metric(metric, text) if metric.metric_id in MFC_TABLE_ROWS else metric for metric in extracted]
    return extracted


def extract_document_text(content: bytes, content_type: str, *, max_pages: int = 120, max_characters: int = 500_000,
                          pdf_extraction_mode: str = "plain") -> str:
    """Extract bounded text; PDF parsing is deterministic and never invokes AI."""
    if content_type == "application/pdf":
        if pdf_extraction_mode not in {"plain", "layout"}:
            raise ValueError("unsupported_pdf_extraction_mode")
        reader = PdfReader(BytesIO(content))
        parts = [(page.extract_text(extraction_mode=pdf_extraction_mode) or "")
                 for page in reader.pages[:max_pages]]
        return " ".join(parts)[:max_characters]
    if content_type in {"text/html", "application/xhtml+xml"}:
        # Markup is dropped before the bound: an EDGAR exhibit is mostly tags and styles, so truncating the raw
        # HTML would cut the report after a few pages.
        parser = _TextExtractor(); parser.feed(content.decode("utf-8", errors="replace")); parser.close()
        return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()[:max_characters]
    raise ValueError("unsupported_document_content_type")


def infer_reporting_period(title: str) -> str | None:
    normalized = title.lower()
    compact_match = re.search(r"(?<!\d)(?:q([1-4])|(\d)q)(\d{2})(?!\d)", normalized)
    year_match = re.search(r"\b(20\d{2})\b", normalized)
    if compact_match:
        return f"20{compact_match.group(3)}-Q{compact_match.group(1) or compact_match.group(2)}"
    if not year_match:
        return None
    year = year_match.group(1)
    quarter_match = re.search(r"\b(?:q|t)([1-4])\b|\b([1-4])(st|nd|rd|th) quarter\b", normalized)
    if quarter_match:
        return f"{year}-Q{quarter_match.group(1) or quarter_match.group(2)}"
    for number, label in enumerate(("first", "second", "third", "fourth"), start=1):
        if f"{label} quarter" in normalized:
            return f"{year}-Q{number}"
    if re.search(r"\b(full year|annual|annuel)\b", normalized):
        return f"{year}-AN"
    return None


def _normalized_value(number: str, source_unit: str, expected_unit: str) -> float | None:
    compact = number.replace(" ", "")
    numeric = float(compact.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", compact)
                    else compact.replace(",", "."))
    unit = source_unit.lower()
    if expected_unit == "PERCENT" and unit == "%":
        return numeric
    if expected_unit == "CAD_PER_SHARE" and unit == "$":
        return numeric
    if expected_unit == "CAD_BILLION" and unit == "$" and numeric >= 100:
        return numeric * 0.001
    factors = {"million": 0.001, "m$": 0.001, "billion": 1.0, "g$": 1.0, "trillion": 1000.0, "t$": 1000.0}
    if expected_unit == "CAD_BILLION" and unit in factors:
        return numeric * factors[unit]
    if expected_unit == "CAD_MILLION" and unit in {"million", "m$"}:
        return numeric
    if expected_unit == "CAD_TRILLION":
        if unit in {"trillion", "t$"}:
            return numeric
        if unit in {"billion", "g$"}:
            return numeric * 0.001
        if unit in {"million", "m$"}:
            return numeric * 0.000001
        if unit == "$" and numeric >= 1_000_000:
            return numeric * 0.000001
    return None
