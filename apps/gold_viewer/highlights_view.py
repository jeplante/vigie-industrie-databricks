"""The quarter's explanations under the comparison: one line per insurer, each cause with its quote and report."""
from __future__ import annotations

from html import escape
import json
from typing import Any, Iterable, Mapping

HIGHLIGHTS_CSS = """
<style>
.highlights { margin: .4rem 0 .8rem; padding: .7rem 1rem; background: #fff; border: 1px solid #d8e3e8; border-radius: 12px; }
.highlights h3 { margin: 0 0 .4rem; padding: 0; font-size: 1rem; }
.highlights .line { padding: .45rem 0; border-top: 1px solid #e8eff2; font-size: .9rem; line-height: 1.45; }
.highlights .none { color: #5b6b73; }
.highlights details { margin-top: .15rem; font-size: .8rem; color: #41525a; }
.highlights summary { cursor: pointer; }
.highlights q { font-style: italic; }
</style>
"""


def _quarter(period_id: str) -> str:
    kind = period_id[5:]  # Aviva Canada publishes half-years (H1) and years (FY)
    return f"{'T' + kind[1:] if kind.startswith('Q') else 'S1' if kind == 'H1' else 'année'} {period_id[:4]}"


def highlights_html(rows: Iterable[Mapping[str, Any]], universe: str, companies: Iterable[tuple[str, str]],
                    periods: Mapping[str, str | None], notes: Mapping[str, str] | None = None) -> str:
    """``periods`` is the quarter shown for each insurer: an explanation of another quarter is never shown."""
    found = {(row["company_id"], row["period_id"]): row for row in rows if row.get("universe") == universe}
    lines = []
    for company, name in companies:
        period = periods.get(company)
        row = found.get((company, period))
        sentences = json.loads(row["sentences_json"]) if row and row.get("status") == "published" else []
        label = f"<strong>{escape(name)}{f' · {_quarter(period)}' if period else ''}</strong>"
        if not sentences:
            lines.append(f"<div class='line'>{label} : <span class='none'>{escape((notes or {}).get(company, 'aucune explication vérifiée.'))}</span></div>")
            continue
        quotes = []
        for item in sentences:
            url = str(item.get("source_url") or "")
            link = f" <a href='{escape(url, quote=True)}' target='_blank' rel='noopener'>rapport officiel ↗</a>" if url.startswith("https://") else ""
            quotes.append(f"<div><q lang='en'>{escape(item['quote'])}</q>{link}</div>")
        origin = "texte relu" if row.get("origin") == "reviewed" else "texte automatique"
        lines.append(f"<div class='line'>{label} : {escape(' '.join(item['text'] for item in sentences))}"
                     f"<details><summary>Citations ({origin})</summary>{''.join(quotes)}</details></div>")
    return ("<section class='highlights'><h3>Faits saillants du trimestre</h3>" + "".join(lines) + "</section>")


def render_highlights(st: Any, *args, **kwargs) -> None:
    st.markdown(HIGHLIGHTS_CSS + highlights_html(*args, **kwargs), unsafe_allow_html=True)
