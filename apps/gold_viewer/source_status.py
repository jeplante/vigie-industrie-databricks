"""Per-source health rows for the sidebar: which source is fine, late or failing, and why."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from datetime import date, datetime, timezone
from html import escape
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

OK_ACQUISITION = {"fetched", "unchanged"}
# Finance runs daily, official news every six hours.
FINANCE_WARN_HOURS, FINANCE_ERROR_HOURS = 36, 96
NEWS_WARN_HOURS, NEWS_ERROR_HOURS = 18, 72
LEVEL_LABEL = {"ok": "OK", "warn": "À vérifier", "error": "Problème", "na": "N/A"}


@dataclass(frozen=True)
class SourceRow:
    name: str
    level: str  # "ok" | "warn" | "error" | "na" (no validated value; neither a failure nor a success)
    text: str


@dataclass(frozen=True)
class SidebarSection:
    """One block of the source sidebar, shared by the life and P&C universes."""
    label: str
    value: str | None
    caption: str | None
    rows: list


TORONTO = ZoneInfo("America/Toronto")


def format_time(value: Any) -> str:
    """Toronto time, minute precision; tolerant to strings, dates, datetimes (naive means UTC) and missing values."""
    if value in (None, "") or value != value:  # NaN and NaT differ from themselves
        return "—"
    if isinstance(value, date) and not isinstance(value, datetime) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
        return format_date(value)  # no time of day: nothing to shift
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return str(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(TORONTO).strftime("%Y-%m-%d %H:%M")


def format_date(value: Any) -> str:
    """A publication date as published: no time-zone shift (a midnight UTC date must not move to the day before)."""
    if value in (None, ""):
        return "—"
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else str(value)[:10]


def _age_hours(value: Any, now: datetime) -> float | None:
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (now - value).total_seconds() / 3600


def validation_row(audit: Mapping[str, Any] | None) -> SourceRow | None:
    """A Finance run that published nothing: which run, and what the page shows meanwhile."""
    if not audit or audit.get("quality_status") == "current":
        return None
    status = {"stale": "aucune nouvelle valeur publiée"}.get(str(audit.get("quality_status")), f"statut « {audit.get('quality_status') or 'inconnu'} »")
    return SourceRow("Validation", "warn", f"Run Finance du {format_time(audit.get('observed_at'))} : {status}. "
                                           "Les chiffres affichés sont ceux de la dernière publication validée.")


def audit_freshness_row(label: str, audit: Mapping[str, Any] | None, now: datetime, warn_hours: int, error_hours: int) -> SourceRow | None:
    """Flag a pipeline whose last recorded run is too old (a run may succeed yet persist nothing)."""
    if not audit:
        return SourceRow(label, "error", "Aucun run enregistré")
    age = _age_hours(audit.get("observed_at"), now)
    if age is None:
        return None
    stamp = format_time(audit.get('observed_at'))
    if age > error_hours:
        return SourceRow(label, "error", f"Dernier run enregistré il y a {age / 24:.0f} j ({stamp})")
    if age > warn_hours:
        return SourceRow(label, "warn", f"Dernier run enregistré il y a {age:.0f} h ({stamp})")
    return None


def finance_sources(
    companies: Iterable[str],
    latest_documents: Mapping[str, Mapping[str, Any] | None],
    latest_attempts: Mapping[str, Mapping[str, Any]],
    current_period: str | None,
) -> list[SourceRow]:
    rows = []
    for company in companies:
        document, attempt = latest_documents.get(company), latest_attempts.get(company)
        period = document.get("reporting_period") if document else None
        if attempt and attempt.get("acquisition_status") not in OK_ACQUISITION:
            reason = attempt.get("error_code") or attempt.get("acquisition_status") or "inconnu"
            last_good = f" · dernier document valide : {period}" if period else ""
            rows.append(SourceRow(company, "error", f"Échec de collecte ({reason}){last_good}"))
        elif not document:
            rows.append(SourceRow(company, "error", "Aucun document collecté"))
        elif current_period and period != current_period:
            rows.append(SourceRow(company, "warn", f"Période {period} · attendue {current_period}"))
        else:
            rows.append(SourceRow(company, "ok", f"{period} · à jour · collecté {format_time(document.get('fetched_at'))}"))
    return rows


def per_source_info(audit: Mapping[str, Any] | None) -> dict[str, Any]:
    """Per-source status recorded by the audit (empty for runs recorded before it existed)."""
    try:
        info = json.loads(audit.get("per_source_json") or "{}") if audit else {}
    except (TypeError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def news_sources(
    companies: Iterable[str],
    counts: Mapping[str, Mapping[str, Any]],
    audit: Mapping[str, Any] | None,
    total_sources: int = 4,
) -> list[SourceRow]:
    rows = []
    per_source = per_source_info(audit)
    succeeded = int(audit.get("sources_succeeded") or 0) if audit else None
    if succeeded is not None and succeeded < total_sources and not per_source:
        rows.append(SourceRow("Dernier run", "warn",
                              f"{succeeded}/{total_sources} sources ont répondu (la source en échec n'est pas détaillée par l'audit)"))
    for company in companies:
        entry = counts.get(company)
        number = int(entry.get("n") or 0) if entry else 0
        info = per_source.get(company)
        if info and info.get("status") != "ok":
            rows.append(SourceRow(company, "error", f"Source en échec : {info.get('error') or 'erreur inconnue'}"))
        elif number == 0:
            rows.append(SourceRow(company, "warn", "Aucun article enregistré"))
        else:
            plural = "s" if number > 1 else ""
            rows.append(SourceRow(company, "ok", f"{number} article{plural} · dernier ajout {format_time(entry.get('last_fetch'))}"))
    return rows


def pnc_sources(
    companies: Iterable[tuple[str, str]],
    published_rows: Iterable[Mapping[str, Any]],
    all_rows: Iterable[Mapping[str, Any]],
    current_period: str | None,
) -> list[SourceRow]:
    """P&C publication coverage per issuer, from the reviewed Gold rows the App can read.

    No value for the reference period is `N/A` rather than a failure: the App cannot tell a late
    report from a structural gap (for example Aviva Canada's missing quarterly segment), and it
    has no read access to the P&C acquisition audit.
    """
    published, history = list(published_rows), list(all_rows)
    rows = []
    for company, _name in companies:
        mine = [row for row in published if row.get("company_id") == company]
        if mine:
            ends = sorted({str(row.get("period_end")) for row in mine})
            basis = "Fiscal" if any(row.get("calendar_basis") == "fiscal" for row in mine) else "Civil"
            rows.append(SourceRow(company, "ok", f"{mine[0].get('period_id') or current_period} · {len(mine)} KPI · clôture {', '.join(ends)} · {basis}"))
            continue
        earlier = sorted({str(row.get("period_id")) for row in history if row.get("company_id") == company})
        if current_period is None:
            rows.append(SourceRow(company, "na", "Aucune donnée publiée"))
        elif earlier:
            rows.append(SourceRow(company, "na", f"Aucune valeur validée pour {current_period} (dernière publiée : {earlier[-1]})"))
        else:
            rows.append(SourceRow(company, "na", f"Aucune valeur validée pour {current_period}"))
    return rows


def pnc_acquisition_rows(
    companies: Iterable[str],
    attempts: Mapping[str, Mapping[str, Any]],
    audit: Mapping[str, Any] | None,
) -> list[SourceRow]:
    """P&C acquisition status per issuer from the latest attempt and run audit.

    A source the audit lists as missing is a known gap (N/A) unless the run itself reported an
    incomplete extraction, in which case it needs a look.
    """
    status = str(audit.get("status") or "") if audit else ""
    try:
        missing = set(json.loads(audit.get("missing_sources_json") or "[]")) if audit else set()
    except (TypeError, ValueError):
        missing = set()
    rows = []
    if audit:
        stamp = format_time(audit.get("observed_at"))
        text = f"{stamp} · {audit.get('candidate_count', 0)} candidats · {status or 'statut inconnu'}"
        level = "error" if status == "acquisition_failed" else "warn" if status == "extraction_incomplete" else "ok"
        rows.append(SourceRow("Dernier run", level, text))
    else:
        rows.append(SourceRow("Dernier run", "na", "Aucune acquisition enregistrée"))
    for company in companies:
        attempt = attempts.get(company)
        if attempt and attempt.get("acquisition_status") not in OK_ACQUISITION:
            reason = attempt.get("error_code") or attempt.get("acquisition_status") or "inconnu"
            rows.append(SourceRow(company, "error", f"Échec d'acquisition ({reason})"))
        elif company in missing:
            if status == "extraction_incomplete":
                rows.append(SourceRow(company, "warn", "Extraction incomplète : aucun KPI extrait"))
            else:
                rows.append(SourceRow(company, "na", "Aucun KPI trimestriel extractible : lacune déclarée"))
        elif attempt:
            rows.append(SourceRow(company, "ok", f"Document {attempt.get('reporting_period')} · {attempt.get('acquisition_status')} · {format_time(attempt.get('fetched_at'))}"))
        else:
            rows.append(SourceRow(company, "error", "Aucune acquisition enregistrée"))
    return rows


def pnc_news_rows(
    companies: Iterable[str],
    counts: Mapping[str, Mapping[str, Any]],
    audit: Mapping[str, Any] | None,
    now: datetime,
) -> list[SourceRow]:
    """Official newsroom status per P&C issuer; the audit records each source, so a failure is named."""
    rows = []
    if not audit:
        return [SourceRow("Actualités", "na", "Aucun run enregistré")]
    stale = audit_freshness_row("Actualités", audit, now, FINANCE_WARN_HOURS, FINANCE_ERROR_HOURS)
    if stale:
        rows.append(stale)
    per_source = per_source_info(audit)
    for company in companies:
        info, entry = per_source.get(company), counts.get(company)
        number = int(entry.get("n") or 0) if entry else 0
        if info and info.get("status") != "ok":
            rows.append(SourceRow(company, "error", f"Source en échec : {info.get('error') or 'erreur inconnue'}"))
        elif not info:
            rows.append(SourceRow(company, "warn", "Source absente du dernier run"))
        elif number == 0:
            rows.append(SourceRow(company, "na", "Aucun article récent"))
        else:
            plural = "s" if number > 1 else ""
            rows.append(SourceRow(company, "ok", f"{number} article{plural} · dernier {format_date(entry.get('latest'))}"))
    return rows


def alert_rows(alerts: Iterable[Mapping[str, Any]]) -> list[SourceRow]:
    """One row per distinct alert: a retried monitor run writes the same alert twice."""
    rows = [SourceRow(str(alert.get("entity") or "Exploitation"), "error", str(alert.get("message") or ""))
            for alert in alerts if alert.get("status") == "alert"]
    return list(dict.fromkeys(rows))


def render_sidebar(st: Any, sections: Iterable[SidebarSection], alerts: Iterable[SourceRow]) -> None:
    """Compact sidebar shared by both universes: one status per source, no sentences (details: render_source_status)."""
    with st.sidebar:
        st.caption("État des sources")
        for section in sections:
            if section.value is not None:
                st.metric(section.label, section.value)
            else:
                st.caption(section.label)
            if section.caption:
                st.caption(section.caption)
            st.markdown(source_badges_html(section.rows), unsafe_allow_html=True)
        alerts = list(alerts)
        if alerts:
            st.caption("Alertes d'exploitation")
            st.markdown(source_badges_html(alerts), unsafe_allow_html=True)


def render_source_status(st: Any, sections: Iterable[SidebarSection], alerts: Iterable[SourceRow]) -> None:
    """Full source health, with each source's reason and dates, in the main area (État des sources tab)."""
    for section in sections:
        if section.value is not None:
            st.metric(section.label, section.value)
        else:
            st.markdown(f"**{escape(section.label)}**")
        if section.caption:
            st.caption(section.caption)
        html = source_list_html(section.rows)
        if html:
            st.markdown(html, unsafe_allow_html=True)
    st.caption("Alertes d'exploitation")
    alerts = list(alerts)
    if alerts:
        st.markdown(source_list_html(alerts), unsafe_allow_html=True)
    else:
        st.success("Aucune alerte d'exploitation.")


def render_critical_alerts(st: Any, alerts: Iterable[SourceRow]) -> None:
    """Operations alerts stay on the first screen even with the sidebar collapsed."""
    for alert in alerts:
        st.error(f"{alert.name} : {alert.text}")


def render_movement_alerts(st: Any, alerts: Iterable[Mapping[str, Any]], universe: str) -> None:
    """Unusual year-over-year movements, two sentences per issuer; withheld values are critical alerts instead."""
    for alert in alerts:
        if alert.get("kind") == "ecart" and alert.get("universe") == universe:
            st.markdown(f"<div class='movement-alert' role='status'>{escape(str(alert['message']))}</div>", unsafe_allow_html=True)


def status_summary(rows: Iterable[SourceRow], alerts: Iterable[SourceRow]) -> tuple[str, str]:
    """One status for the header: critical alerts first, then sources to check."""
    alerts, rows = list(alerts), list(rows)
    if alerts:
        return "error", f"{len(alerts)} alerte(s) critique(s)"
    level = worst_level(rows)
    if level == "ok":
        return "ok", "Données à jour"
    flagged = sum(row.level in {"warn", "error"} for row in rows)
    return level, f"{flagged} source(s) à vérifier"


def source_badges_html(rows: Iterable[SourceRow]) -> str:
    """Compact list: the source name and its written status, without the explanation."""
    items = "".join(
        f"<li class='source-row source-{escape(row.level)}'>"
        f"<span class='source-state'>{escape(LEVEL_LABEL.get(row.level, row.level))}</span>"
        f"<strong>{escape(row.name)}</strong></li>"
        for row in rows
    )
    return f"<ul class='source-list source-compact'>{items}</ul>" if items else ""


def worst_level(rows: Iterable[SourceRow]) -> str:
    levels = {row.level for row in rows}
    return "error" if "error" in levels else "warn" if "warn" in levels else "ok"


def source_list_html(rows: Iterable[SourceRow]) -> str:
    """Accessible list: the status is written out, never carried by colour alone."""
    items = "".join(
        f"<li class='source-row source-{escape(row.level)}'>"
        f"<span class='source-state'>{escape(LEVEL_LABEL.get(row.level, row.level))}</span>"
        f"<strong>{escape(row.name)}</strong><span class='source-text'>{escape(row.text)}</span></li>"
        for row in rows
    )
    return f"<ul class='source-list'>{items}</ul>" if items else ""
