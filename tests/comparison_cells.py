"""Test helpers: read a comparison table as {company: {label: cell text}}, whatever its orientation."""
from __future__ import annotations

from html.parser import HTMLParser
import re

LIFE_NAMES = {"Manuvie": "MFC", "Sun Life": "SLF", "Great-West Lifeco": "GWO", "iA Groupe financier": "IAG"}
PNC_NAMES = {"Intact Financial": "IFC", "Aviva Canada": "AV", "TD Insurance": "TD", "Definity Financial": "DFY"}
NAMES = {**LIFE_NAMES, **PNC_NAMES}


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell, self._in = [], None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._in = [], True

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._in:
            self._row.append(re.sub(r"\s+", " ", " ".join(self._cell)).strip())
            self._in = False
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._in:
            self._cell.append(data)


def grid(html: str) -> list[list[str]]:
    parser = _Table()
    parser.feed(html)
    return parser.rows


def _company(text: str) -> str | None:
    return next((code for name, code in NAMES.items() if text.startswith(name)), None)


def parse_cells(html: str, orientation: str) -> dict[str, dict[str, str]]:
    """orientation "rows": one row per company (before 2026-12-20); "columns": one column per company."""
    rows = grid(html)
    header, body = rows[0], rows[1:]
    cells: dict[str, dict[str, str]] = {}
    if orientation == "rows":
        for row in body:
            company = _company(row[0])
            cells[company] = {label: value for label, value in zip(header[1:], row[1:])}
    else:
        companies = [_company(text) for text in header[1:]]
        for row in body:
            for company, value in zip(companies, row[1:]):
                cells.setdefault(company, {})[row[0]] = value
    return cells


def row_labels(html: str) -> list[str]:
    return [row[0] for row in grid(html)[1:]]
