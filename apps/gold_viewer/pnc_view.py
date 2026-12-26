"""P&C landing page backed exclusively by reviewed Gold observations.

Slice 18 brings the P&C universe onto the shared visual system (branded header,
brand-colour comparison table, period chips, tooltips, single value formatter)
while keeping every P&C domain guardrail: the Périmètre / Clôture / Calendrier
columns, the divergent-close warnings, the `N/A` semantics, and a year-over-year
delta only when a same-calendar, same-quarter prior-year value exists.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from comparison_table import QUARTER, YEAR_TO_DATE, ytd_label
from history_chart import history_spec
from highlights_view import render_highlights
from history_quality import flag_suspicious_history, year_to_date_values
from news_filter import filter_articles, news_facets
from pnc_yoy import favourability, kind_of as _kind, pnc_yoy, prior_year_period as _prior_year_period
from source_status import (SidebarSection, alert_rows, pnc_acquisition_rows, pnc_news_rows, pnc_sources, render_critical_alerts, render_movement_alerts,
                           render_sidebar, render_source_status, status_summary)

from shared_ui import (
    company_columns_table,
    delta_badge,
    empty_cell,
    format_value,
    header_cell,
    meta_cell,
    row_header_cell,
    row_open,
    table_shell,
    value_cell,
    compact_header_html,
)

COMPANIES = (
    ("IFC", "Intact Financial", "Groupe consolidé"),
    ("AV", "Aviva Canada", "Segment Canada"),
    ("TD", "TD Insurance", "Activités d’assurance"),
    ("DFY", "Definity Financial", "Groupe consolidé"),
)
AVIVA_HY26_URL = "https://www.aviva.ca/en/press-releases/2026/half-year-results-2026/"
METRICS = (("insurance_revenue", "Produits d’assurance"), ("combined_ratio", "Ratio combiné"),
           ("claims_ratio", "Ratio de sinistres"), ("expense_ratio", "Ratio de frais"),
           ("operating_income", "Résultat net opérationnel"), ("net_income", "Résultat net"))
HELP = {
    "Produits d’assurance": "Produits d’assurance publiés, en milliards de dollars canadiens.",
    "Ratio combiné": "Ratio combiné publié, en pourcentage. Un ratio plus bas est plus favorable.",
    "Ratio de sinistres": "Ratio de sinistres publié, en pourcentage.",
    "Ratio de frais": "Ratio de frais publié, en pourcentage.",
    "Résultat net opérationnel": "Mesure non-IFRS propre à chaque assureur; les ajustements peuvent différer.",
    "Résultat net": "Résultat net publié, en milliards de dollars canadiens.",
}
SCOPE = {company: scope for company, _, scope in COMPANIES}
NEWS_SOURCE_LABELS = {
    "intact_newsroom": "Intact Financial · salle de presse",
    "definity_newsroom": "Definity · salle de presse",
    "aviva_canada_press": "Aviva Canada · communiqués",
    "td_stories_insurance": "TD Stories · TD Insurance",
    "insurance_journal": "Insurance Journal",
    "insurance_canada": "Insurance-Canada.ca",
    "artemis": "Artemis",
    "reinsurance_news": "Reinsurance News",
}
# Flow metrics: they can be summed into a year-to-date total.
ADDITIVE_METRICS = {"insurance_revenue", "operating_income", "net_income"}
# Flows checked for an isolated annual-looking spike, as on the life page. P&C net income is left out: catastrophe
# losses and investment gains make it legitimately volatile, and the life rule would mask six reviewed quarters
# of it (measured 2026-10-07) while catching no mislabelled annual value.
SPIKE_CHECKED_METRICS = {"insurance_revenue", "operating_income"}


def _news_date(value: Any) -> str:
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else (str(value)[:10] if value else "Date non fournie")


def cumulative_label(period_id, calendar_basis, count):
    """'T1–T3 2026' for a calendar issuer; '9 mois à T4 2026' for TD, whose fiscal labels differ."""
    if calendar_basis == "fiscal":
        return f"{3 * count} mois à T{period_id[-1]} {period_id[:4]}"
    return ytd_label(period_id)


def pnc_company_table(current_rows, all_rows, period, months=None):
    """One issuer's indicators for the reference period, same columns as the life company table.

    ``months`` is the number of quarters summed when the rows are year to date, else None."""
    basis = next((row.get("calendar_basis") for row in current_rows), "calendar")
    period = next((row["period_id"] for row in current_rows), period)  # TD keeps its own fiscal quarter
    expected = _prior_year_period(period) if period else None
    table = []
    for metric, label in METRICS:
        row = next((candidate for candidate in current_rows if candidate["metric_id"] == metric), None)
        yoy = pnc_yoy(row, all_rows) if row else None
        table.append({
            "Indicateur": label,
            "Période": (cumulative_label(period, basis, months) if months and period else period) or "N/A",
            "Valeur": format_value(row.get("value"), _kind(row)) if row else "N/A",
            "Variation annuelle": f"{yoy[1]} {yoy[0]}" if yoy else "N/A",
            "Comparaison": f"vs {cumulative_label(expected, basis, months) if months else expected}" if expected else "N/A",
        })
    return table


def half_year_label(period_id: str) -> str:
    """'Premier semestre 2026' for 2026-H1, 'Année 2025' for 2025-FY."""
    return f"Premier semestre {period_id[:4]}" if period_id.endswith("H1") else f"Année {period_id[:4]}"


def half_year_table(half_years):
    """Aviva Canada's half-year and full-year ratios, newest first; never mixed with the quarters."""
    rows = sorted(half_years, key=lambda row: (row["period_id"][:4], row["period_id"].endswith("FY")), reverse=True)
    return [{"Période": half_year_label(row["period_id"]), "Ratio combiné": format_value(row["value"], "percent"),
             "Durée": "6 mois" if row["period_id"].endswith("H1") else "12 mois", "Clôture": str(row["period_end"]),
             "Communiqué officiel": row["source_url"]} for row in rows]


def _aviva_notice(st, half_years, key):
    """Why Aviva Canada is N/A in the quarterly table, with its latest half-year or annual ratio when published."""
    if half_years:
        latest = half_year_table(half_years)[0]
        st.info(f"Aviva Canada ne publie pas de trimestre canadien isolé : il reste N/A dans la comparaison trimestrielle. "
                f"Dernier ratio combiné publié : {latest['Ratio combiné']} ({latest['Période'].lower()}, {latest['Durée']}), "
                "non comparable à un trimestre.")
        st.link_button("Voir le communiqué officiel d’Aviva Canada", latest["Communiqué officiel"], key=key)
    else:
        st.info("Aviva Canada : un rapport HY 2026 est disponible, mais son ratio combiné couvre six mois. Il reste N/A dans la comparaison trimestrielle; aucun T2 canadien isolé n’a été validé.")
        st.link_button("Voir le rapport semestriel officiel d’Aviva Canada", AVIVA_HY26_URL, key=key)


def render_pnc_company(st, company, name, scope, current_rows, all_rows, period, news_articles=None, editorial=(), half_years=(), months=None, quarterly_rows=None):
    """The 'Par compagnie' panel: provenance, indicators, validated history and newsroom items."""
    st.subheader(name)
    st.caption(f"Périmètre : {scope}")
    if company == "AV" and half_years:
        st.markdown("#### Résultats semestriels et annuels")
        st.caption("Ratio combiné canadien (non actualisé) publié par Aviva Canada. Il couvre six ou douze mois : il n’est jamais comparé à un trimestre.")
        st.dataframe(half_year_table(half_years), hide_index=True, width="stretch",
                     column_config={"Communiqué officiel": st.column_config.LinkColumn("Communiqué officiel", display_text="Ouvrir")})
    if not current_rows:
        st.info(f"Aucun indicateur validé pour {period or 'la période de référence'}; les KPI sont indiqués N/A.")
        if company == "AV":
            _aviva_notice(st, half_years, "pnc-company-aviva-hy26")
    else:
        ends = sorted({str(row["period_end"]) for row in current_rows})
        basis = "Fiscal" if any(row.get("calendar_basis") == "fiscal" for row in current_rows) else "Civil"
        st.caption(f"Période : {current_rows[0]['period_id']} · Clôture : {', '.join(ends)} · Calendrier : {basis}")
        for index, url in enumerate(sorted({row["source_url"] for row in current_rows})):
            st.link_button("Consulter le rapport officiel ↗", url, key=f"pnc-report-{company}-{index}")
        parts = []
        for metric, label in (("combined_ratio", "Ratio combiné"), ("net_income", "Résultat net")):
            row = next((candidate for candidate in current_rows if candidate["metric_id"] == metric), None)
            if row:
                yoy = pnc_yoy(row, all_rows)
                variation = f"{yoy[1]} {yoy[0]} vs {yoy[2]}" if yoy else "variation annuelle N/A"
                parts.append(f"{label} : {format_value(row.get('value'), _kind(row))} ({variation}).")
        if parts:
            st.info(" ".join(parts))
    st.dataframe(pnc_company_table(current_rows, all_rows, period, months), hide_index=True, width="stretch")
    own_history = [row for row in (all_rows if quarterly_rows is None else quarterly_rows) if row.get("company_id") == company]
    if len({row["period_id"] for row in own_history}) > 1:
        st.markdown("#### Historique trimestriel validé")
        st.caption("Chaque ligne conserve sa clôture et son calendrier.")
        st.dataframe(
            pnc_history_table(own_history), hide_index=True, width="stretch",
            column_config={"Rapport officiel": st.column_config.LinkColumn("Rapport officiel", display_text="Ouvrir")},
        )
    if news_articles is not None:
        st.markdown("#### Actualités")
        render_pnc_news(st, news_articles, company=company, editorial=editorial)


def _issuers(article):
    """Official items name one issuer; a sector article can mention several."""
    return list(article.get("relevant_company_ids") or []) or [article.get("company_id")]


def render_pnc_news(st, articles, company=None, editorial=()):
    """Official newsroom items and sector media articles; context only, never a KPI. `company` narrows to one issuer."""
    if company is None:
        st.markdown("<p class='section-eyebrow'>Salles de presse et médias sectoriels</p>", unsafe_allow_html=True)
    st.caption("Communiqués officiels et articles de médias sectoriels pertinents. Les articles externes apportent du contexte et ne modifient jamais les KPI publiés.")
    names = {code: name for code, name, _ in COMPANIES}
    items = [dict(article, news_kind="Source officielle") for article in articles]
    items += [dict(article, news_kind="Média sectoriel") for article in editorial]
    items = [item for item in items if company is None or company in _issuers(item)]
    items.sort(key=lambda item: str(item.get("published_at") or ""), reverse=True)
    if not items:
        st.caption("Aucune actualité n’est encore disponible." if company is None
                   else "Aucune actualité pertinente n’est encore disponible pour cet assureur.")
        return
    suffix = company or "all"
    kind_options, source_options, category_options = news_facets(items, NEWS_SOURCE_LABELS)
    columns = st.columns(4 if company is None else 3)
    chosen_companies = []
    if company is None:
        chosen_companies = columns[0].multiselect(
            "Assureur", [name for code, name, _ in COMPANIES if any(code in _issuers(a) for a in items)], key="pnc-news-company")
    chosen_kinds = columns[-3].multiselect("Type", kind_options, key=f"pnc-news-kind-{suffix}")
    chosen_sources = columns[-2].multiselect("Source", source_options, key=f"pnc-news-source-{suffix}")
    chosen_categories = columns[-1].multiselect("Catégorie", category_options, key=f"pnc-news-category-{suffix}")
    if chosen_companies:
        wanted = {code for code, name in names.items() if name in chosen_companies}
        items = [item for item in items if wanted & set(_issuers(item))]
    items = filter_articles(items, NEWS_SOURCE_LABELS, chosen_kinds, chosen_sources, chosen_categories)
    if not items:
        st.caption("Aucune actualité ne correspond aux filtres choisis.")
    for article in items[:20]:
        metadata = [", ".join(names.get(code, code) for code in _issuers(article)),
                    NEWS_SOURCE_LABELS.get(article["source"], article["source"]), article["news_kind"]]
        metadata.extend(article.get("categories") or [])
        metadata.append(_news_date(article.get("published_at")))
        st.markdown(f"**{article['title']}**  " + chr(10) + f"{' · '.join(metadata)}")
        if article.get("summary"):
            st.write(article["summary"])
        st.link_button("Consulter la source ↗", article["source_url"], key=f"pnc-news-{suffix}-{article['news_kind']}-{article['article_id']}")


def pnc_delta(current_row: dict[str, Any], all_rows, months=None) -> str:
    """A year-over-year delta badge, only when the comparison is legitimate.

    Green when the change is favourable for that metric and red when it is not, as on the life page;
    a lower ratio is favourable, so a falling combined ratio shows ▼ in green.
    """
    yoy = pnc_yoy(current_row, all_rows)
    if yoy is None:
        return ""
    text, symbol, prior_period = yoy
    return delta_badge(f"{symbol} {text}", favourability(current_row.get("metric_id", ""), symbol),
                       f"vs {cumulative_label(prior_period, current_row.get('calendar_basis'), months) if months else prior_period}")


def pnc_column_notes(published_rows) -> dict[str, str]:
    """Scope, closing date and calendar of each issuer, shown under its name (N/A without a published value)."""
    notes = {}
    for company, _name, scope in COMPANIES:
        rows = [row for row in published_rows if row["company_id"] == company]
        ends = {str(row["period_end"]) for row in rows}
        if len(ends) > 1:
            raise ValueError("Conflicting published closing dates")
        calendar = ("Fiscal" if any(row.get("calendar_basis") == "fiscal" for row in rows) else "Civil") if rows else "N/A"
        notes[company] = f"{scope} · {next(iter(ends), 'N/A')} · {calendar}"
    return notes


def pnc_cells(period: str | None, published_rows, all_rows, months=None) -> dict[str, list[str]]:
    """Indicator label -> one rendered cell per issuer (IFC, AV, TD, DFY), N/A where nothing is published."""
    cells: dict[str, list[str]] = {label: [] for _metric, label in METRICS}
    for company, _name, _scope in COMPANIES:
        rows = [row for row in published_rows if row["company_id"] == company]
        for metric, label in METRICS:
            row = next((r for r in rows if r["metric_id"] == metric), None)
            cells[label].append(empty_cell() if row is None else value_cell(
                format_value(row.get("value"), _kind(row)), period=row["period_id"], delta_html=pnc_delta(row, all_rows, months)))
    return cells


def pnc_comparison_html(period: str | None, published_rows, all_rows, months=None) -> str:
    """Branded comparison for the reference period, one column per issuer; scope, closing and calendar under each name."""
    shown = {row["company_id"]: cumulative_label(row["period_id"], row.get("calendar_basis"), months) if months else row["period_id"]
             for row in published_rows}
    suffix = {company: f"{company}.{shown[company]}" if company in shown else company for company, _name, _scope in COMPANIES}
    notes = pnc_column_notes(published_rows)
    rows = [(label, HELP.get(label), row_cells) for label, row_cells in pnc_cells(period, published_rows, all_rows, months).items()]
    return company_columns_table([company for company, _name, _scope in COMPANIES], rows, suffix, notes)


def pnc_history_records(rows, metric, companies, cumulative=False):
    """Chart records for one metric and the chosen issuers, with the life page's display rules.

    Returns (records, number of masked points). An isolated annual-looking spike of a checked flow
    metric is masked from the chart, never from the data; a year-to-date total follows each issuer's own
    calendar (TD's fiscal year) and stops after a missing or masked quarter.
    """
    series = [dict(row) for row in rows if row.get("metric_id") == metric and row.get("company_id") in companies
              and row.get("value") is not None]
    reviewed = flag_suspicious_history(series, metric, SPIKE_CHECKED_METRICS)
    masked = sum(row["display_quality"] == "suspect_annual_like" for row in reviewed)
    reviewed.sort(key=lambda row: (row["company_id"], row["period_id"]))
    if cumulative and metric in ADDITIVE_METRICS:
        for row, total in zip(reviewed, year_to_date_values(reviewed)):
            row["display_value"] = total
    for row in reviewed:
        row["display_value"] = float(row["display_value"]) if row["display_value"] is not None else None
        row["closing"] = str(row.get("period_end"))
        row["calendar"] = "Fiscal" if row.get("calendar_basis") == "fiscal" else "Civil"
    return reviewed, masked


def render_pnc_history(st, all_rows, cumulative=False):
    """Évolution historique: the life page's chart over the reviewed P&C observations."""
    labels = dict(METRICS)
    metrics = [metric for metric, _label in METRICS if any(row.get("metric_id") == metric for row in all_rows)]
    st.markdown("<p class='section-eyebrow'>Comparaison multi-assureurs</p>", unsafe_allow_html=True)
    st.subheader("Évolution historique")
    if not metrics:
        st.info("Aucune série historique validée n'est encore disponible.")
        return
    default = "combined_ratio" if "combined_ratio" in metrics else metrics[0]
    metric = st.selectbox("Indicateur", metrics, index=metrics.index(default), format_func=labels.get, key="pnc-history-metric")
    metric = metric if metric in metrics else default
    additive = metric in ADDITIVE_METRICS
    # The same issuer list for every indicator, as on the life page: a selection then survives a change of
    # indicator, and an issuer without that indicator simply has no line.
    present = [company for company, _name, _scope in COMPANIES if any(row.get("company_id") == company for row in all_rows)]
    chosen = st.multiselect("Assureurs affichés", present, default=present, key="pnc-history-companies")
    chosen = present if chosen is None else chosen
    if not chosen:
        st.info("Sélectionnez au moins un assureur pour afficher l’évolution historique.")
        return
    records, masked = pnc_history_records(all_rows, metric, chosen, cumulative=cumulative)
    if masked:
        st.warning(f"{masked} point(s) historique(s) isolé(s) comme potentiellement annuels sont masqués du graphique en attendant validation. Les données sources ne sont pas modifiées.")
    if cumulative and additive:
        st.caption("Cumul annuel : somme des valeurs trimestrielles depuis le début de chaque exercice (novembre à octobre pour TD). Après un trimestre absent ou masqué, le cumul de l’année est indiqué comme manquant.")
    else:
        st.caption("Valeurs trimestrielles validées. Les ratios restent des valeurs du trimestre; les clôtures et calendriers figurent dans l’infobulle.")
    if any(row["calendar"] == "Fiscal" for row in records):
        st.caption("TD suit un exercice fiscal : son trimestre affiché sous la même étiquette se termine deux mois avant celui des autres assureurs.")
    st.vega_lite_chart(history_spec(records, (("closing", "Clôture"), ("calendar", "Calendrier"))), width="stretch")
    st.caption("Survolez un point pour voir son rapport officiel; cliquez sur un point pour l’ouvrir.")
    source_company = st.selectbox("Rapport source du graphique", chosen, key="pnc-history-source-company")
    latest = max((row for row in records if row["company_id"] == source_company and row.get("source_url")),
                 key=lambda row: row["period_id"], default=None)
    if latest:
        st.link_button("Voir le rapport officiel du dernier point affiché ↗", latest["source_url"], key="pnc-history-source")


def pnc_history_table(rows):
    """Expose reviewed observations with their true quarter and closing date."""
    companies = {company: (index, name) for index, (company, name, _) in enumerate(COMPANIES)}
    metrics = {metric: (index, label) for index, (metric, label) in enumerate(METRICS)}
    ordered = sorted(
        (row for row in rows if row.get("company_id") in companies and row.get("metric_id") in metrics),
        key=lambda row: (-int(row["period_id"][:4]), -int(row["period_id"][-1]),
                         companies[row["company_id"]][0], metrics[row["metric_id"]][0]),
    )
    return [{"Trimestre": row["period_id"], "Compagnie": companies[row["company_id"]][1],
             "Indicateur": metrics[row["metric_id"]][1],
             "Valeur": format_value(row["value"], "billion" if row["unit"] == "CAD_BILLION" else "percent"),
             "Clôture": str(row["period_end"]),
             "Calendrier": "Fiscal" if row["calendar_basis"] == "fiscal" else "Civil",
             "Rapport officiel": row["source_url"]} for row in ordered]


def render_pnc_chat(st, rows, news_articles, ask_fn=None):
    """Questionner la Vigie, dommages: P&C context only, its own conversation, same guardrails as the life chat."""
    import logging
    import pnc_chat

    st.caption("Les réponses sont limitées aux KPI P&C publiés, aux communiqués et aux documents officiels cités. Ce n'est pas un conseil financier.")
    examples = (
        "Compare les ratios combinés des assureurs pour le dernier trimestre",
        "Quel est le résultat net de Definity?",
        "Pourquoi Aviva Canada est-il N/A?",
    )
    selected_example = None
    for column, example in zip(st.columns(3), examples):
        if column.button(example, width="stretch", key=f"pnc-chat-example-{example[:12]}"):
            selected_example = example
    if "pnc_chat_messages" not in st.session_state:
        st.session_state["pnc_chat_messages"] = []
    messages = st.session_state["pnc_chat_messages"]
    for message in messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    question = selected_example or st.chat_input("Ex. Compare les ratios combinés des quatre assureurs.", key="pnc-chat-input")
    if not question:
        return
    messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)
    context = pnc_chat.compact_pnc_context(rows, news_articles)
    with st.chat_message("assistant"):
        with st.spinner("Analyse des données publiées..."):
            try:
                if ask_fn is None:
                    from chat_service import ask as ask_fn
                answer = pnc_chat.deterministic_answer(question, context) or ask_fn(
                    question, context, messages[:-1], system=pnc_chat.PNC_SYSTEM, allowed_kpis=pnc_chat.allowed_kpis(context),
                    reasoning_effort="low")
                st.write(answer["answer"])
                used = [f"{row.get('company_id')} {row.get('metric_id')} {row.get('period_id')}" for row in answer.get("used_kpis") or []]
                if used:
                    st.caption("KPI utilisés : " + "; ".join(used))
                for index, citation in enumerate(answer.get("citations") or []):
                    st.link_button(citation.get("label", "Source officielle ↗"), citation["url"], key=f"pnc-chat-{index}-{citation['url']}")
                if answer.get("caveat"):
                    st.caption(answer["caveat"])
                messages.append({"role": "assistant", "content": answer["answer"]})
            except Exception:
                logging.getLogger(__name__).exception("P&C chat query failed")
                answer = pnc_chat.fallback_answer(context)
                st.warning(answer["answer"])
                st.caption(answer["caveat"])
                for index, citation in enumerate(answer.get("citations") or []):
                    st.link_button(citation.get("label", "Source officielle ↗"), citation["url"], key=f"pnc-chat-fallback-{index}-{citation['url']}")
                messages.append({"role": "assistant", "content": answer["answer"]})


def render_pnc_page(st, published_rows=(), operations_alerts=(), acquisition=None, news=None, half_years=(), movements=(), basis=QUARTER, ratio_rows=(), highlights=()):
    """Dommages page on the shared template: compact header, critical alerts, comparison first, then tabs."""
    from pnc_data import current_pnc_rows, pnc_year_to_date
    all_rows = list(published_rows)
    period, published_rows = current_pnc_rows(all_rows)
    coverage = pnc_sources([(company, name) for company, name, _ in COMPANIES], published_rows, all_rows, period)
    sections = [SidebarSection("Assureurs de dommages", f"{sum(row.level == 'ok' for row in coverage)} / {len(COMPANIES)}",
                               f"Période de référence : {period}" if period else None, coverage)]
    status_rows = list(coverage)
    if acquisition is not None:
        attempts, audit = acquisition
        steps = pnc_acquisition_rows([company for company, _name, _scope in COMPANIES],
                                     {row["company_id"]: row for row in attempts}, audit)
        sections.append(SidebarSection("Acquisition", None, None, steps))
        status_rows += steps
    if news is not None:
        news_articles, news_counts, news_audit = news[:3]
        news_status = pnc_news_rows([company for company, _name, _scope in COMPANIES],
                                    {row["company_id"]: row for row in news_counts}, news_audit, datetime.now(UTC))
        sections.append(SidebarSection("Actualités officielles", f"{news_audit['sources_succeeded']} / {len(COMPANIES)}" if news_audit else None,
                                       None, news_status))
        status_rows += news_status
    alerts = alert_rows(operations_alerts)
    render_sidebar(st, sections, alerts)

    # First screen: one-line header, critical alerts, then the four issuers side by side.
    level, status_text = status_summary(status_rows, alerts)
    st.markdown(compact_header_html("Assurance de dommages", period, level, status_text), unsafe_allow_html=True)
    render_critical_alerts(st, alerts)
    render_movement_alerts(st, movements, "dommages")
    if not published_rows:
        st.info("Les données P&C sont en cours de validation. Aucun KPI n’est encore publié dans cette vue.")
    # Year to date: the same table over re-expressed rows; statuses, sources and alerts stay on the quarter.
    months = int(period[-1]) if basis == YEAR_TO_DATE and period else None
    shown_rows, compared_rows = published_rows, all_rows
    if months:
        shown_rows, compared_rows = pnc_year_to_date(period, published_rows, all_rows, ratio_rows)
    st.markdown(pnc_comparison_html(period, shown_rows, compared_rows, months), unsafe_allow_html=True)
    if months:
        st.caption(f"Cumul {ytd_label(period)} : montants additionnés trimestre par trimestre; ratios cumulés publiés par l’assureur "
                   "(N/A sinon). TD : somme de ses derniers trimestres, pour couvrir la même durée que les autres; TD ne publie pas "
                   "ce cumul.")
    if published_rows:
        shown_periods = {row["company_id"]: row["period_id"] for row in published_rows}
        if "AV" not in shown_periods and half_years:  # its latest statement: a half-year or a full year, never a quarter
            shown_periods["AV"] = max((row["period_id"] for row in half_years), key=lambda label: (label[:4], label.endswith("FY")))
        render_highlights(st, highlights, "dommages", [(company, name) for company, name, _ in COMPANIES], shown_periods,
                          {"AV": "publie ses résultats par semestre; aucune explication vérifiée."})
    if len({row["period_end"] for row in published_rows}) > 1:
        closes = [(name, sorted({str(row["period_end"]) for row in published_rows if row["company_id"] == company}))
                  for company, name, _ in COMPANIES]
        details = "; ".join(f"{name} : {', '.join(dates)}" for name, dates in closes if dates)
        st.caption(f"⚠ Clôtures différentes ({details}) : les trimestres fiscaux et civils ne couvrent pas les mêmes dates.")
    if published_rows and not any(row["company_id"] == "AV" for row in published_rows):
        _aviva_notice(st, half_years, "pnc-aviva-hy26-source")
    if period:
        st.caption(f"Période de référence : {period}. TD suit un exercice fiscal : le tableau montre son trimestre "
                   "publié dont la clôture est la plus proche, sous sa propre étiquette.")
    st.caption("N/A : aucune valeur validée publiée. Une variation annuelle n’est affichée que si le même trimestre de l’année "
               "précédente existe pour le même assureur et le même calendrier. Le résultat net opérationnel est une mesure "
               "non-IFRS propre à chaque assureur; vérifiez le rapport officiel avant une comparaison directe.")
    st.markdown(
        "<details class='vigie-details'><summary>Périmètres et périodes</summary>"
        "<p>Les résultats consolidés d’Intact et de Definity ne représentent pas le même périmètre que les segments "
        "Aviva Canada et TD Insurance.</p>"
        "<p>Les résultats semestriels, les cumuls annuels et les rendements sur douze mois seront distingués des résultats "
        "du trimestre.</p>"
        "<p>Les pertes catastrophiques ne sont pas affichées : seul TD en publie le montant trimestriel dans son rapport; "
        "Intact et Definity n’en donnent que des estimations préliminaires, dans des communiqués visibles dans les "
        "actualités. Le rendement des capitaux propres opérationnel n’est pas affiché non plus : il est calculé sur douze "
        "mois glissants, pas sur le trimestre.</p></details>",
        unsafe_allow_html=True,
    )

    history_tab, company_tab, news_tab, chat_tab, status_tab = st.tabs(
        ["Historique", "Par compagnie", "Actualités", "Questionner la Vigie", "État des sources"])
    with history_tab:
        render_pnc_history(st, all_rows, cumulative=basis == YEAR_TO_DATE)
    with company_tab:
        st.caption("Consultez tous les indicateurs, la provenance, l’historique validé et les communiqués pour chaque assureur.")
        for company, name, _ in COMPANIES:
            sources = sorted({row["source_url"] for row in published_rows if row["company_id"] == company})
            for index, url in enumerate(sources):
                st.link_button(f"Rapport officiel — {name}", url, key=f"pnc-source-{company}-{index}")
        panels = st.tabs([company for company, _name, _scope in COMPANIES])
        for (company, name, scope), panel in zip(COMPANIES, panels):
            with panel:
                render_pnc_company(
                    st, company, name, scope,
                    [row for row in shown_rows if row["company_id"] == company], compared_rows, period,
                    news[0] if news is not None else None,
                    news[3] if news is not None and len(news) > 3 else (),
                    half_years if company == "AV" else (), months, all_rows,
                )
    with news_tab:
        if news is not None:
            render_pnc_news(st, news[0], editorial=news[3] if len(news) > 3 else ())
        else:
            st.caption("Les actualités P&C sont temporairement indisponibles.")
    with chat_tab:
        render_pnc_chat(st, all_rows, news[0] if news is not None else [])
    with status_tab:
        render_source_status(st, sections, alerts)
