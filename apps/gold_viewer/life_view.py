"""Life page blocks moved out of app.py for the 2026-12-20 redesign: universe memory, cards, news, chat."""
from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from comparison_table import METRICS, QUARTER, YEAR_TO_DATE, YEAR_TO_DATE_SUMMED, _delta, expected_yoy_period, ytd_label
from display import display_number, display_value
from news_filter import filter_articles, news_facets

LIFE, PNC = "Assurance vie", "Assurance de dommages"
NEWS_SOURCE_LABELS = {
    "insurance_journal": "Insurance Journal",
    "insurance_canada": "Insurance-Canada.ca",
    "naifa_advisor_today": "Advisor Today (NAIFA)",
    "artemis": "Artemis",
}
CHAT_EXAMPLES = (
    "Compare les bénéfices de base des quatre assureurs pour T2 2026",
    "Quel est le résultat net de iA?",
    "Compare les ratios LICAT au dernier trimestre",
)


def universe_from_query(params: Mapping[str, str]) -> str:
    """The universe of the last visit, kept in the URL (?univers=dommages); life otherwise."""
    return PNC if params.get("univers") == "dommages" else LIFE


def chosen_universe(selected: str | None, previous: str | None) -> str:
    """Clicking the selected universe again deselects it in Streamlit: stay on the previous one."""
    return selected or previous or LIFE


def basis_from_query(params: Mapping[str, str]) -> str:
    """Quarter or year to date, kept in the URL (?base=cumul); quarter otherwise."""
    return YEAR_TO_DATE if params.get("base") == "cumul" else QUARTER


def chosen_basis(selected: str | None, previous: str | None) -> str:
    """Same rule as the universe: a second click on the selected basis keeps it."""
    return selected or previous or QUARTER


def company_cards(st: Any, rows: list[dict[str, Any]], period: str | None) -> None:
    """One card per indicator, with the same year-over-year delta as the comparison (pp for ratios), or none."""
    for column, (selector, label, kind) in zip(st.columns(len(METRICS)), METRICS):
        metric_ids = (selector,) if isinstance(selector, str) else selector
        row = next((candidate for metric_id in metric_ids for candidate in rows if candidate.get("metric_id") == metric_id), None)
        delta = _delta(row, kind)[0] if row else "N/A"
        column.metric(label, display_number(row.get("current_value")) if row else "N/A",
                      None if delta == "N/A" else delta.split(" ", 1)[1])  # Streamlit draws its own arrow


def company_table(rows: list[dict[str, Any]], period: str | None, basis: str = QUARTER) -> list[dict[str, str]]:
    """One line per indicator for the company tab, with the comparison's delta and, year to date, its period."""
    previous = expected_yoy_period(period)
    lines = []
    for selector, label, kind in METRICS:
        metric_ids = (selector,) if isinstance(selector, str) else selector
        row = next((candidate for metric_id in metric_ids for candidate in rows if candidate.get("metric_id") == metric_id), None)
        summed = basis == YEAR_TO_DATE and bool(row) and row.get("metric_id") in YEAR_TO_DATE_SUMMED
        delta = _delta(row, kind)[0] if row else "N/A"
        lines.append({
            "Indicateur": label,
            "Période": ytd_label(period) if summed else str(period or "N/A"),
            "Valeur": display_number(row.get("current_value")) if row else "N/A",
            "Variation annuelle": "N/A" if delta == "N/A" else delta.split(" ", 1)[1],
            "Comparaison": (f"vs {ytd_label(previous)}" if summed else f"vs {previous}") if previous else "N/A",
        })
    return lines


def render_life_news(st: Any, articles: list[dict[str, Any]], key_prefix: str) -> None:
    """Official releases and sector media, newest first, with the type / source / category filters."""
    st.caption("Communiqués officiels et articles de médias sectoriels pertinents. Les articles externes apportent du "
               "contexte et ne modifient jamais les KPI publiés.")
    articles = sorted(articles, key=lambda article: str(article.get("published_at") or ""), reverse=True)
    if not articles:
        st.caption("Aucune actualité pertinente n’est encore disponible.")
        return
    kind_options, source_options, category_options = news_facets(articles, NEWS_SOURCE_LABELS)
    kind_column, source_column, category_column = st.columns(3)
    chosen_kinds = kind_column.multiselect("Type", kind_options, key=f"news-kind-{key_prefix}")
    chosen_sources = source_column.multiselect("Source", source_options, key=f"news-source-{key_prefix}")
    chosen_categories = category_column.multiselect("Catégorie", category_options, key=f"news-category-{key_prefix}")
    articles = filter_articles(articles, NEWS_SOURCE_LABELS, chosen_kinds, chosen_sources, chosen_categories)
    if not articles:
        st.caption("Aucune actualité ne correspond aux filtres choisis.")
    for article in articles[:20]:
        source = NEWS_SOURCE_LABELS.get(article["source"], article["source"])
        metadata = [source, article["news_kind"]]
        metadata.extend(article.get("categories") or [])
        metadata.append(display_value(article["published_at"], "Date non fournie"))
        st.markdown(f"**{article['title']}**  \n{' · '.join(metadata)}")
        if article["summary"]:
            st.write(article["summary"])
        st.link_button("Consulter la source ↗", article["source_url"],
                       key=f"news-{key_prefix}-{article['news_kind']}-{article['article_id']}")


def render_life_chat(st: Any, context_builder: Callable[[], dict[str, Any]], ask_fn: Callable,
                     deterministic_fn: Callable, fallback_fn: Callable) -> None:
    """Questionner la Vigie (life): unchanged behaviour, now inside its own tab."""
    st.caption("Les réponses sont limitées aux KPI publiés et aux documents officiels cités. Ce n'est pas un conseil financier.")
    selected_example = None
    for column, example in zip(st.columns(3), CHAT_EXAMPLES):
        if column.button(example, width="stretch"):
            selected_example = example
    if "chat_messages" not in st.session_state:
        st.session_state.chat_messages = []
    for message in st.session_state.chat_messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    question = selected_example or st.chat_input("Ex. Compare les bénéfices de base des quatre assureurs.")
    if not question:
        return
    st.session_state.chat_messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)
    context = context_builder()
    with st.chat_message("assistant"):
        with st.spinner("Analyse des données publiées..."):
            try:
                answer = deterministic_fn(question, context) or ask_fn(
                    question, context, st.session_state.chat_messages[:-1], reasoning_effort="low")
                st.write(answer["answer"])
                used_kpis = [f"{row.get('company_id')} {row.get('metric_id')} {row.get('period_id')}" for row in answer.get("used_kpis") or []]
                if used_kpis:
                    st.caption("KPI utilisés : " + "; ".join(used_kpis))
                for index, citation in enumerate(answer.get("citations") or []):
                    st.link_button(citation.get("label", "Source officielle ↗"), citation["url"], key=f"chat-{index}-{citation['url']}")
                if answer.get("caveat"):
                    st.caption(answer["caveat"])
                st.session_state.chat_messages.append({"role": "assistant", "content": answer["answer"]})
            except Exception:
                logging.getLogger(__name__).exception("Chat query failed")
                answer = fallback_fn(context)
                st.warning(answer["answer"])
                st.caption(answer["caveat"])
                for index, citation in enumerate(answer.get("citations") or []):
                    st.link_button(citation.get("label", "Source officielle ↗"), citation["url"], key=f"chat-fallback-{index}-{citation['url']}")
                st.session_state.chat_messages.append({"role": "assistant", "content": answer["answer"]})
