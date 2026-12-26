from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import logging
import os
import pandas as pd
import streamlit as st
from display import display_value
from chat_service import ask, compact_context, deterministic_answer, fallback_answer
from comparison_table import QUARTER, YEAR_TO_DATE, comparison_html, metric_label, latest_quarter_period, rows_for_period, withheld_rows, year_to_date_rows, ytd_label
from history_chart import history_spec
from history_quality import flag_suspicious_history, year_to_date_values, source_report_period
from shared_ui import BRAND, compact_header_html
from life_view import LIFE, PNC, basis_from_query, chosen_basis, chosen_universe, company_cards, company_table, render_life_chat, render_life_news, universe_from_query
from source_status import (FINANCE_ERROR_HOURS, FINANCE_WARN_HOURS, NEWS_ERROR_HOURS, NEWS_WARN_HOURS, SidebarSection, SourceRow,
                           alert_rows, audit_freshness_row, finance_sources, format_time, news_sources, render_critical_alerts, render_movement_alerts,
                           render_sidebar, render_source_status, status_summary)
from highlights_view import render_highlights
from pnc_data import fetch_pnc_acquisition, fetch_pnc_half_years, fetch_pnc_news, fetch_pnc_published, fetch_pnc_year_to_date
from gold_data import GoldConfig, connect_to_warehouse, fetch_comparison_all, fetch_recent_history_all, fetch_editorial_news_all, fetch_latest_finance_provenance_all, fetch_news_all, fetch_finance_document_periods, fetch_finance_provenance, fetch_latest_finance_attempts, fetch_latest_finance_audit, fetch_latest_finance_provenance, fetch_latest_operations_alerts, fetch_metric_history, fetch_official_news_audit, fetch_official_news_counts, fetch_vigie_alerts, fetch_vigie_highlights

SOURCE_COMPANIES = ("MFC", "SLF", "GWO", "IAG")
ADDITIVE_METRICS = {"core_earnings", "net_income", "new_business_value", "ape_sales"}

st.set_page_config(page_title="Vigie de l'industrie", page_icon="📊", layout="wide", initial_sidebar_state="collapsed")
st.markdown(f"<style>{Path(__file__).with_name('style.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

# Published data changes once or twice a day (Finance at 06:15, news every 6 hours), while every cache miss
# wakes the SQL warehouse for its 10-minute auto-stop window, the largest compute item of a Free Edition day.
CACHE_TTL_SECONDS = 3600


@st.cache_resource(show_spinner=False)
def connection():
    # Development only: replay or record the SQL statements instead of (or while) using the warehouse.
    if os.environ.get("VIGIE_OFFLINE_SNAPSHOT"):
        from snapshot import ReplayConnection
        return ReplayConnection(os.environ["VIGIE_OFFLINE_SNAPSHOT"])
    if os.environ.get("VIGIE_RECORD_SNAPSHOT"):
        from snapshot import RecordingConnection
        return RecordingConnection(connect_to_warehouse(), os.environ["VIGIE_RECORD_SNAPSHOT"])
    return connect_to_warehouse()


if os.environ.get("VIGIE_OFFLINE_SNAPSHOT"):  # offline: the chat shows its fallback instead of calling the model
    import chat_service

    def _offline_ask(*args, **kwargs):
        raise RuntimeError("offline snapshot: the chat model is not called")
    ask = chat_service.ask = _offline_ask
# One statement per kind of data for all four companies: the first load is dominated by the number of
# statements, not by their size, so these replace what used to be four statements each.
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def comparison_all(config): return fetch_comparison_all(connection(), config, SOURCE_COMPANIES)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def documents_all(config): return fetch_latest_finance_provenance_all(connection(), config, SOURCE_COMPANIES)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def news_all(config): return fetch_news_all(connection(), config, SOURCE_COMPANIES)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def editorial_news_all(config): return fetch_editorial_news_all(connection(), config, SOURCE_COMPANIES)
def companies(config): return sorted(company for company, rows in comparison_all(config).items() if rows)
def company_rows(config, company): return comparison_all(config).get(company, [])
def company_news(config, company): return news_all(config).get(company, [])
def company_editorial_news(config, company): return editorial_news_all(config).get(company, [])
def company_document(config, company): return documents_all(config).get(company)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def history(config, metric): return fetch_metric_history(connection(), config, metric)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def chat_history(config): return fetch_recent_history_all(connection(), config, SOURCE_COMPANIES)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def document_periods(config): return fetch_finance_document_periods(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def finance_provenance(config, company, period): return fetch_finance_provenance(connection(), config, company, period)
# Previously re-queried on every rerun (about 3 s per interaction on the life landing page).
# Errors are not cached by Streamlit, so the existing try/except fallbacks still apply.
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def finance_audit_status(config): return fetch_latest_finance_audit(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def news_audit_status(config): return fetch_official_news_audit(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def operations_alerts_status(config): return fetch_latest_operations_alerts(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def vigie_alerts_status(config): return fetch_vigie_alerts(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def finance_attempts(config): return fetch_latest_finance_attempts(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def official_news_counts(config): return fetch_official_news_counts(connection(), config)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def pnc_acquisition(catalog, schema): return fetch_pnc_acquisition(connection(), catalog, schema)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def pnc_news(catalog, schema): return fetch_pnc_news(connection(), catalog, schema)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def pnc_published(catalog, schema): return fetch_pnc_published(connection(), catalog, schema)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def pnc_half_years(catalog, schema): return fetch_pnc_half_years(connection(), catalog, schema)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def pnc_year_to_date_ratios(catalog, schema): return fetch_pnc_year_to_date(connection(), catalog, schema)
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def vigie_highlights(_config): return fetch_vigie_highlights(connection(), _config)

def _safe(call, default):
    try:
        return call()
    except Exception:
        return default


# Two universes of equal standing; each page reads only its own published tables. The last one viewed is kept
# in the URL, so reopening the App lands on it.
universe_column, basis_column = st.columns([3, 2])
with universe_column:
    universe = chosen_universe(
        st.segmented_control("Univers", [LIFE, PNC], default=universe_from_query(st.query_params),
                             key="industry_universe", label_visibility="collapsed"),
        st.session_state.get("last_universe") or universe_from_query(st.query_params))
st.session_state["last_universe"] = universe
st.query_params["univers"] = "dommages" if universe == PNC else "vie"
# Quarter or year to date, on the same row as the universe; kept in the URL like the universe.
with basis_column:
    basis = chosen_basis(
        st.segmented_control("Base", [QUARTER, YEAR_TO_DATE], default=basis_from_query(st.query_params),
                             key="industry_basis", label_visibility="collapsed"),
        st.session_state.get("last_basis") or basis_from_query(st.query_params))
st.session_state["last_basis"] = basis
st.query_params["base"] = "cumul" if basis == YEAR_TO_DATE else "trimestre"

if universe == PNC:
    from pnc_view import render_pnc_page
    try:
        pnc_config = GoldConfig.from_environment()
        pnc_rows = pnc_published(pnc_config.catalog, pnc_config.schema)
    except Exception:
        logging.getLogger(__name__).exception("P&C publication unavailable")
        st.warning("Les données P&C publiées sont temporairement indisponibles.")
        pnc_rows = []
    render_pnc_page(st, pnc_rows, _safe(lambda: operations_alerts_status(pnc_config), []),
                    _safe(lambda: pnc_acquisition(pnc_config.catalog, pnc_config.schema), None),
                    _safe(lambda: pnc_news(pnc_config.catalog, pnc_config.schema), None),
                    _safe(lambda: pnc_half_years(pnc_config.catalog, pnc_config.schema), []),
                    movements=_safe(lambda: vigie_alerts_status(pnc_config), []), basis=basis,
                    ratio_rows=_safe(lambda: pnc_year_to_date_ratios(pnc_config.catalog, pnc_config.schema), []) if basis == YEAR_TO_DATE else [],
                    highlights=_safe(lambda: vigie_highlights(pnc_config), []))
    st.stop()

try:
    config = GoldConfig.from_environment()
    available_companies = companies(config)
except Exception as exc:
    st.error(f"Les données sont indisponibles : {exc}")
    st.stop()
if not available_companies:
    st.info("Aucune compagnie n'est disponible dans les données publiées.")
    st.stop()

all_rows = {company: company_rows(config, company) for company in available_companies}
metrics = sorted({r["metric_id"] for rows in all_rows.values() for r in rows if r.get("metric_id")})
latest_documents = {company: company_document(config, company) for company in available_companies}
available_document_periods = document_periods(config)
current_period = latest_quarter_period(
    all_rows,
    [str(document.get("reporting_period")) for document in available_document_periods],
)
current_rows = rows_for_period(all_rows, current_period)
now = datetime.now(UTC)
finance_audit = _safe(lambda: finance_audit_status(config), None)
news_audit = _safe(lambda: news_audit_status(config), None)
attempts = {row["company_id"]: row for row in _safe(lambda: finance_attempts(config), [])}
news_counts = {row["company_id"]: row for row in _safe(lambda: official_news_counts(config), [])}
operations_alerts = _safe(lambda: operations_alerts_status(config), [])
finance_rows = [row for row in (audit_freshness_row("Finance", finance_audit, now, FINANCE_WARN_HOURS, FINANCE_ERROR_HOURS),) if row]
if finance_audit and finance_audit.get("quality_status") != "current":
    finance_rows.append(SourceRow("Validation", "warn", "La dernière validation n'est pas `current`; la dernière publication fiable reste affichée."))
finance_rows += finance_sources(SOURCE_COMPANIES, latest_documents, attempts, current_period)
news_rows = [row for row in (audit_freshness_row("Actualités", news_audit, now, NEWS_WARN_HOURS, NEWS_ERROR_HOURS),) if row]
news_rows += news_sources(SOURCE_COMPANIES, news_counts, news_audit)
sections = [
    SidebarSection("Finance", f"{finance_audit['sources_succeeded']} / 4" if finance_audit else None,
                   f"Vérifié : {format_time(finance_audit['observed_at'])}" if finance_audit else None, finance_rows),
    SidebarSection("Actualités officielles", f"{news_audit['sources_succeeded']} / 4" if news_audit else None, None, news_rows),
]
alerts = alert_rows(operations_alerts)
render_sidebar(st, sections, alerts)

# First screen: one-line header, critical alerts, then the four competitors side by side.
level, status_text = status_summary(finance_rows + news_rows, alerts)
st.markdown(compact_header_html(LIFE, current_period, level, status_text), unsafe_allow_html=True)
render_critical_alerts(st, alerts)
vigie_alerts = _safe(lambda: vigie_alerts_status(config), [])
render_movement_alerts(st, vigie_alerts, "vie")
if basis == YEAR_TO_DATE:
    ytd_history = {metric: _safe(lambda metric=metric: history(config, metric), []) for metric in ("core_earnings", "net_income")}
    shown_rows = year_to_date_rows(current_rows, ytd_history, current_period)
    st.markdown(comparison_html(shown_rows, basis=YEAR_TO_DATE), unsafe_allow_html=True)
    st.caption(f"Cumul {display_value(ytd_label(current_period), 'indisponible')} : résultats additionnés trimestre par trimestre, "
               "N/A s’il manque un trimestre. BPA et ROE ne s’additionnent pas (N/A); LICAT et actifs en fin de période.")
else:
    shown_rows = current_rows
    st.markdown(comparison_html(current_rows, withheld=withheld_rows(all_rows, vigie_alerts, current_period)), unsafe_allow_html=True)
    st.caption(f"Trimestre affiché : {display_value(current_period, 'indisponible')}, sans substitut d’un trimestre antérieur. "
               "N/A : aucune valeur validée. Une variation n’est affichée que si le même trimestre de l’année précédente est disponible.")
render_highlights(st, _safe(lambda: vigie_highlights(config), []), "vie", [(company, BRAND[company][0]) for company in SOURCE_COMPANIES if company in available_companies],
                  {company: current_period for company in available_companies})

history_tab, company_tab, news_tab, chat_tab, status_tab = st.tabs(
    ["Historique", "Par compagnie", "Actualités", "Questionner la Vigie", "État des sources"])
with history_tab:
    if metrics:
        default_metric = "core_earnings" if "core_earnings" in metrics else metrics[0]
        metric_options = sorted(metrics, key=metric_label)
        selected_metric = st.selectbox(
            "Indicateur", metric_options, index=metric_options.index(default_metric), key="history_metric", format_func=metric_label
        )
        additive = selected_metric in ADDITIVE_METRICS
        try: rows = history(config, selected_metric)
        except Exception: rows = []
        if rows:
            selected_companies = st.multiselect("Assureurs affichés", available_companies, default=available_companies, key="history_companies")
            reviewed_rows = flag_suspicious_history(rows, selected_metric)
            suspect_count = sum(row["display_quality"] == "suspect_annual_like" for row in reviewed_rows)
            if suspect_count:
                st.warning(f"{suspect_count} point(s) historique(s) isolé(s) comme potentiellement annuels sont masqués du graphique en attendant validation. Les données sources ne sont pas modifiées.")
            if not selected_companies:
                st.info("Sélectionnez au moins un assureur pour afficher l’évolution historique.")
            else:
                frame = pd.DataFrame([row for row in reviewed_rows if row["company_id"] in selected_companies]).sort_values(["company_id", "period_id"])
                if basis == YEAR_TO_DATE and additive:
                    frame["display_value"] = year_to_date_values(frame.to_dict("records"))
                    st.caption("Cumul annuel : somme des valeurs trimestrielles depuis le début de chaque année. Après un trimestre absent ou masqué, le cumul de l’année est indiqué comme manquant.")
                else: st.caption("Valeurs trimestrielles validées. Les ratios et actifs restent des valeurs de fin de trimestre.")
                source_urls = {(document["company_id"], document["reporting_period"]): document["source_url"] for document in available_document_periods}
                frame["source_url"] = [source_urls.get((row.company_id, source_report_period(row.company_id, selected_metric, row.period_id))) for row in frame.itertuples()]
                documented = {(document["company_id"], document["reporting_period"]) for document in available_document_periods}
                observed = {(row.company_id, row.period_id) for row in frame.itertuples() if pd.notna(row.display_value)}
                pending = documented - observed
                st.caption(f"Ruptures : {len(pending)} période(s) avec rapport officiel mais KPI en attente de validation; les autres absences correspondent à une source non collectée ou non publiée.")
                st.vega_lite_chart(history_spec(frame.to_dict("records")), width="stretch")
                st.caption("Survolez un point pour voir son rapport officiel; cliquez sur un point lorsqu’un lien est disponible.")
                source_company = st.selectbox("Rapport source du graphique", selected_companies, key="history_source_company")
                source_period = frame.loc[frame["company_id"] == source_company, "period_id"].max()
                try:
                    source_document = finance_provenance(config, source_company, source_period) if pd.notna(source_period) else None
                except Exception:
                    logging.getLogger(__name__).exception("Finance provenance unavailable")
                    source_document = None
                if source_document:
                    st.link_button("Voir le rapport officiel du dernier point affiché ↗", source_document["source_url"], key="history-source")
        else: st.info("Aucune série historique validée n'est encore disponible pour cet indicateur.")

with company_tab:
    st.caption("Consultez tous les indicateurs, la provenance et les communiqués pour chaque assureur.")
    panels = st.tabs(available_companies)
    for company, panel in zip(available_companies, panels):
        with panel:
            rows = shown_rows[company]
            st.subheader(company)
            if not rows:
                st.info(f"Aucun indicateur validé pour {display_value(current_period)}; les KPI sont indiqués N/A.")
            document = latest_documents.get(company)
            if document:
                st.caption(f"Période : {document['reporting_period']} · Vérifié le {format_time(document['fetched_at'])}")
                st.link_button("Consulter le rapport officiel ↗", document["source_url"], key=f"report-{company}")
            company_cards(st, rows, current_period)
            table = company_table(rows, current_period, basis)
            st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
            try: official_articles = company_news(config, company)
            except Exception: official_articles = []
            try: editorial_articles = company_editorial_news(config, company)
            except Exception: editorial_articles = []
            st.markdown("#### Actualités")
            render_life_news(st, [dict(a, news_kind="Source officielle") for a in official_articles]
                             + [dict(a, news_kind="Média sectoriel") for a in editorial_articles], company)

with news_tab:
    articles = []
    for company in available_companies:
        articles += [dict(a, news_kind="Source officielle") for a in _safe(lambda: company_news(config, company), [])]
        articles += [dict(a, news_kind="Média sectoriel") for a in _safe(lambda: company_editorial_news(config, company), [])]
    unique = {(article["news_kind"], article["article_id"]): article for article in articles}
    render_life_news(st, list(unique.values()), "all")

with chat_tab:
    def _chat_context():
        chat_news = []
        for company in available_companies:
            chat_news.extend(_safe(lambda: company_news(config, company), []))
        return compact_context(
            [row for rows in current_rows.values() for row in rows], chat_news,
            [document for document in latest_documents.values() if document],
            _safe(lambda: chat_history(config), []),  # read only when a question is asked
        )
    render_life_chat(st, _chat_context, ask, deterministic_answer, fallback_answer)

with status_tab:
    render_source_status(st, sections, alerts)

st.caption("Données issues de sources publiques. Vérifiez toujours les documents officiels avant une décision financière.")
