"""One short French explanation of the quarter per insurer, each cause backed by a word-for-word quote.

A model writes the sentences, but only from passages of the official report that contain a figure already published
in the Vigie, and nothing is kept unless code confirms it: the quote is in the passage, states a cause, covers the
quarter (not the year to date), the measure named in French is the one the quote is about, and every number of the
French sentence is in the passage or published. A second call then rereads the sentence against its quote (on eight
known cases it caught three of the four wrong sentences and refused no right one: a net, not a proof). Otherwise the
insurer has no explanation, which the App says. A text corrected by a person (``highlights_reviewed.yaml``, in this
package) replaces the model's; its quote is checked too.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Callable, Iterable, Mapping

import yaml

from vigie_databricks.movement_alerts import COMPANY_NAMES, METRICS, RATIOS, _amount, _change, _quarter, _yearly_change

MODEL = "databricks-gpt-oss-120b"
REVIEWED_FILE = Path(__file__).with_name("highlights_reviewed.yaml")
SCHEMA = ("highlight_id string,universe string,company_id string,period_id string,status string,sentences_json string,"
          "document_hashes string,origin string,generated_at timestamp")
PUBLISHED, NO_CAUSE = "published", "no_verified_cause"
MAX_SENTENCES, MAX_WORDS, ATTEMPTS = 2, 40, 3
FACTS = {"vie": ("net_income", "core_earnings"), "dommages": ("net_income", "operating_income", "combined_ratio")}
# The figure alone is not enough: the measure has to be named just before it.
NAMES = {"net_income": r"net\s+(?:\(?loss\)?|income|earnings)", "core_earnings": r"core earnings|underlying net income|base earnings",
         "operating_income": r"operating (?:net )?income|net operating income", "combined_ratio": r"combined (?:operating )?ratio"}
CAUSE = re.compile(r"driven by|driv(?:en|ers?)|reflect|due to|primarily|mainly|impact|attributable to|offset|result(?:ed|ing) (?:in|from|of)|because|explained by"
                   r"|contribut|supported by|benefit|included \d", re.IGNORECASE)
OTHER_PERIOD = re.compile(r"year[- ]to[- ]date|\bYTD\b|(?:six|nine|twelve)[- ]months?|prior quarter|previous quarter|full[- ]year", re.IGNORECASE)
ENGLISH = re.compile(r"\b(?:the|of|and|by|from|with|losses|higher|lower|which)\b", re.IGNORECASE)
# A measure named in French must be named in the report just before the quote, or in it.
SUBJECTS = (
    (re.compile(r"résultat net(?! (?:sous-jacent|opérationnel))|perte nette|bénéfice net", re.IGNORECASE), re.compile(r"net (?:loss|income|earnings)"), "le résultat net"),
    (re.compile(r"résultat de base|résultat net sous-jacent", re.IGNORECASE), re.compile(r"(?:core|base) earnings|underlying net income"), "le résultat de base"),
    (re.compile(r"résultat (?:net )?opérationnel", re.IGNORECASE), re.compile(r"operating (?:net )?income"), "le résultat opérationnel"),
    (re.compile(r"ratio combiné", re.IGNORECASE), re.compile(r"combined (?:operating )?ratio"), "le ratio combiné"),
)
# "recule de 32 M$" where 32 M$ is the published level, not the change.
MOVEMENT = re.compile(r"(?:recul|diminu|baiss|chut|augment|progress|hauss|cro[iî]|gagn|perd)\w*\s+(?:nette?\s+)?de\s+$", re.IGNORECASE)
# How far before a quote the net result may be named for the quote to be about it (a cause list follows its measure).
SUBJECT_REACH = 600
PASSAGE_LENGTH = {"TD": 2600}
PROMPT = """Tu rédiges les faits saillants de {name} pour un CPA en FP&A, période {period}. Chiffres publiés (variation sur un an) : {facts}.
Utilise UNIQUEMENT les extraits numérotés du rapport officiel. Réponds par ce JSON seulement :
{{"phrases": [{{"texte": "...", "extrait": 0, "citation": "passage exact copié de l'extrait"}}]}}
Au plus deux phrases, 30 mots au plus chacune : d'abord la cause principale du mouvement du résultat net, puis ce qui explique le résultat de base, le résultat opérationnel ou le ratio combiné.
Si aucun extrait n'explique le résultat net, n'écris que sur ces autres mesures ou, à défaut, sur la ligne que l'extrait explique (par exemple les charges d'assurance).
Règles :
- « texte » est en FRANÇAIS; seule « citation » reste en anglais. Phrase complète avec un verbe, qui nomme ce qui a bougé et pourquoi.
- Ton d'un rapport de gestion. Exemple : « Le résultat net recule de 0,2 G$, surtout sous l'effet de pertes de crédit attendues plus élevées. »
- Ignore les appels de note (chiffres collés à un nom) et les chiffres d'un secteur ou d'un pays, sauf si l'extrait en fait la cause du total.
- La citation est copiée mot pour mot, d'un seul tenant, 6 à 45 mots, et contient la cause elle-même (« driven by », « due to », « reflecting », « primarily », « included 4 points of »...).
- Explique le mouvement par rapport au même trimestre de l'année précédente; jamais un cumul ni le trimestre précédent.
- Si la cause écrite explique une autre ligne (produits, sinistres, charges), nomme cette ligne; ne l'attribue pas au résultat net.
- Ne répète pas les chiffres publiés, déjà affichés au-dessus; dis le sens du mouvement et sa cause. N'écris aucun nombre absent de l'extrait. Millions : « M$ »; billions : « G$ »; virgule décimale.
- Aucune opinion, aucune cause déduite. Sans cause écrite, renvoie {{"phrases": []}}.
- Français professionnel du Québec : core/base earnings = résultat de base; underlying net income = résultat net sous-jacent;
  market experience = résultats de marché; charge from operations = charge liée aux activités; combined ratio = ratio combiné; catastrophe losses = sinistres liés aux catastrophes; prior year claims development = évolution des sinistres des
  années antérieures; market-related impacts = effets de marché; assumption changes and management actions = changements d'hypothèses et mesures
  de la direction; expected credit loss (ECL) = pertes de crédit attendues; insurance service expenses = charges afférentes aux activités d'assurance;
  underwriting = souscription; insurance experience = résultats techniques; fee income = honoraires; favourable = favorable."""


@dataclass(frozen=True)
class Document:
    text: str
    source_url: str
    content_hash: str


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.lower()))


def _figures(metric_id: str, value: float) -> str:
    """The ways a report writes a published value: $1,139 or $1.4 billion or 94.0%."""
    if metric_id in RATIOS:
        return rf"{abs(value):.1f}".replace(".", r"\.") + r"\s?%"
    millions = abs(value) * 1000
    forms = [rf"{millions:,.0f}(?:\.\d)?", rf"{abs(value):.1f} billion"]
    if abs(millions - round(millions)) > 0.049:
        forms = [f"{millions:,.1f}"]
    return r"\$\s?(?:" + "|".join(form.replace("(?:\\.\\d)?", "").replace(".", r"\.") for form in forms) + r")(?![\d,.]*\d)"


def passages(company_id: str, facts: Mapping[str, float], documents: Iterable[Document]) -> list[tuple[str, Document]]:
    """Extracts that state a published figure and give causes, the richest in causes first for each figure."""
    length, found, seen = PASSAGE_LENGTH.get(company_id, 1300), [], set()
    for metric, value in facts.items():
        name = r"insurance net income" if company_id == "TD" and metric == "net_income" else NAMES[metric]
        pattern = re.compile(rf"(?:{name})[^.;•]{{0,160}}?{_figures(metric, value)}|{_figures(metric, value)}[^.;•]{{0,60}}?(?:{name})", re.IGNORECASE)
        candidates = []
        for document in documents:
            text = " ".join(document.text.split())
            for match in pattern.finditer(text):
                start = max((text.rfind(mark, 0, match.start()) + 2 for mark in (". ", "• ")), default=0)
                start = max(start, match.start() - 400)
                passage = text[start:start + length]
                if company_id == "TD":  # one paragraph per comparison; only the one with last year is relevant
                    passage = re.split(r"Quarterly comparison", passage[60:], maxsplit=1)[0] if "Quarterly comparison" in passage[60:] else passage
                    if "fourth quarter last year" not in passage and "quarter last year" not in passage:
                        continue
                near = len(CAUSE.findall(passage[:700]))
                if near and not OTHER_PERIOD.search(match.group(0)):
                    candidates.append((near, passage, document))
        for _near, passage, document in sorted(candidates, key=lambda item: -item[0]):
            key = _plain(passage)[:160]
            if key not in seen and sum(item[2] == metric for item in found) < 3:
                seen.add(key)
                found.append((passage, document, metric))
    return [(passage, document) for passage, document, _metric in found]


def _number(text: str) -> float:
    """English (1,139 or 1.4) as written in the reports."""
    return float(text.replace(",", ""))


def _french_number(text: str) -> float:
    return float(re.sub(r"[\s\u00a0\u202f]", "", text).replace(",", "."))


def _amounts_in(passage: str) -> set[float]:
    """Dollar amounts of an extract, in millions."""
    found = re.findall(r"\$\s*\(?(\d[\d,]*(?:\.\d+)?)\)?\s*(million|billion)?", passage, re.IGNORECASE)
    return {round(_number(number) * (1000 if unit.lower() == "billion" else 1), 1) for number, unit in found}


def sentence_problem(text: str, quote: str, passage: str, period_id: str, facts: str = "") -> str | None:
    """Why this sentence cannot be shown, else None."""
    words = _plain(quote)
    if len(words.split()) < 5 or words not in _plain(passage):
        return "citation introuvable mot pour mot dans l'extrait"
    if not CAUSE.search(quote):
        return "la citation ne contient aucune cause"
    if OTHER_PERIOD.search(quote):
        return "la citation porte sur une autre période"
    if len(ENGLISH.findall(text)) > 1:
        return "le texte n'est pas en français"
    plain = _plain(passage)
    start = plain.index(words)
    # The quote's own subject, before its verb: "Growth was primarily driven by ..." is not about the combined ratio.
    lead = re.split(r"\b(?:driven|due to|reflect\w*|attributable)\b", words, maxsplit=1)
    other_subject = len(lead) > 1 and re.search(r"\b(?:growth|premiums?|revenues?|expenses|sales|claims)\b", lead[0])
    for french, english, label in SUBJECTS:
        if french.search(text) and other_subject and not english.search(lead[0]):
            return f"la citation explique une autre ligne que {label} : la nommer"
        if french.search(text) and not english.search(plain[max(0, start - SUBJECT_REACH):start + len(words)]):
            return f"la citation n'explique pas {label} : nommer la ligne qu'elle explique"
    # Seen on Great-West Lifeco 2026-Q3: "primarily from interest rates" told as a rise of the rates.
    if (re.search(r"(?:hausse|remontée|augmentation|baisse|recul|repli) des taux", text, re.IGNORECASE)
            and not re.search(r"(?:rising|higher|increas\w*|lower|declin\w*|falling)\b[^.;]{0,25}\brates?\b|\brates?\b[^.;]{0,15}(?:increas|declin|rose|fell)", quote, re.IGNORECASE)):
        return "la citation ne dit pas dans quel sens les taux ont bougé"
    # Seen on Sun Life 2026-Q3: "a prior year gain" listed among the causes of the drop, told as what offset it.
    if re.search(r"compens|attén", text, re.IGNORECASE) and not re.search(r"offset|temper|mitigat", quote, re.IGNORECASE):
        return "la citation ne dit pas que ce facteur compense le mouvement"
    if not text.strip() or len(text.split()) > MAX_WORDS:
        return f"phrase vide ou de plus de {MAX_WORDS} mots"
    # Amounts are compared with their unit (321 M$ is not 321 G$), other numbers as written.
    digits = r"\d[\d\s\u00a0\u202f]*(?:,\d+)?"
    amount = rf"({digits})\s*(G|M)\$"
    in_millions = lambda source: {round(_french_number(number) * (1000 if unit == "G" else 1), 1) for number, unit in re.findall(amount, source)}
    unknown = in_millions(text) - _amounts_in(passage) - in_millions(facts)
    numbers = {_french_number(number) for number in re.findall(digits, re.sub(amount, "", text))}
    allowed = {_number(number) for number in re.findall(r"\d[\d,]*(?:\.\d+)?", passage)}
    allowed |= {_french_number(number) for number in re.findall(digits, re.sub(amount, "", facts))}
    year = int(period_id[:4])
    unknown |= numbers - allowed - {float(year), float(year - 1), *map(float, re.findall(r"\d", period_id[4:]))}
    for match in re.finditer(amount, text):
        if MOVEMENT.search(text[:match.start()]) and in_millions(match.group(0)) <= in_millions(facts):
            return f"{match.group(0)} est un niveau publié, pas une variation"
    if unknown:
        return f"nombre ou unité absent de l'extrait : {', '.join(f'{number:g}' for number in sorted(unknown))}"
    return None


def period_label(period_id: str) -> str:
    """T3 2026, S1 2026 (half-year) or année 2025."""
    kind = period_id[5:]
    return _quarter(period_id) if kind.startswith("Q") else f"{'S1' if kind == 'H1' else 'année'} {period_id[:4]}"


def facts_text(universe: str, current: Mapping[str, float], previous: Mapping[str, float]) -> str:
    parts = []
    for metric in FACTS[universe]:
        if metric in current:
            change = _yearly_change(metric, current[metric], previous.get(metric))
            before = "" if metric not in previous else f", {_amount(metric, previous[metric])} un an plus tôt"
            parts.append(f"{METRICS[metric]} {_amount(metric, current[metric])}{before}{f' ({_change(metric, change)})' if change is not None else ''}")
    return "; ".join(parts)


def _json(response: Mapping[str, Any]) -> dict[str, Any]:
    content = response["choices"][0]["message"]["content"]
    if not isinstance(content, str):  # reasoning models return typed parts
        content = "".join(part.get("text", "") for part in content if part.get("type") == "text")
    return json.loads(content[content.index("{"):content.rindex("}") + 1])


REVIEW_PROMPT = """Tu vérifies une phrase française contre une citation anglaise tirée d'un rapport financier. Chaque affirmation de la phrase (cause, sens de variation, mesure visée, facteur) doit être écrite dans la citation, dans son contexte ou dans les chiffres publiés. Une omission, une traduction libre ou un résumé fidèle est acceptable. Un détail ajouté, un sens (hausse, baisse) non écrit, un mauvais facteur ou une mauvaise mesure ne l'est pas. Réponds par ce JSON seulement : {"fidele": true ou false, "probleme": "10 mots au plus, vide si fidèle"}"""


def unfaithful(text: str, quote: str, passage: str, facts: str, call: Callable[[dict[str, Any]], Mapping[str, Any]]) -> str | None:
    """The second reading; an unreadable answer is a refusal."""
    response = call({"messages": [{"role": "system", "content": REVIEW_PROMPT}, {"role": "user", "content":
                     f"Phrase : {text}\nCitation : {quote}\nContexte : {passage}\nChiffres publiés : {facts}"}], "max_tokens": 1500, "temperature": 0})
    try:
        verdict = _json(response)
        return None if verdict["fidele"] is True else f"relecture : {verdict.get('probleme') or 'non fidèle'}"
    except (KeyError, ValueError, TypeError):
        return "relecture illisible"


def write_highlight(universe: str, company_id: str, period_id: str, current: Mapping[str, float], previous: Mapping[str, float],
                    documents: Iterable[Document], call: Callable[[dict[str, Any]], Mapping[str, Any]]) -> tuple[list[dict[str, str]], list[str]]:
    """(verified sentences, reasons of the refusals). An endpoint failure is raised: it is not an absence of cause."""
    extracts = passages(company_id, {metric: current[metric] for metric in FACTS[universe] if metric in current}, list(documents))
    if not extracts:
        return [], ["aucun extrait ne donne à la fois un chiffre publié et une cause"]
    facts = facts_text(universe, current, previous)
    messages = [
        {"role": "system", "content": PROMPT.format(name=COMPANY_NAMES[company_id], period=period_label(period_id), facts=facts)},
        {"role": "user", "content": "\n\n".join(f"[{number}] {passage}" for number, (passage, _document) in enumerate(extracts))},
    ]
    best, refusals = [], []
    for _attempt in range(ATTEMPTS):
        response = call({"messages": messages, "max_tokens": 3000, "temperature": 0, "reasoning_effort": "medium"})
        kept, problems, answer = [], [], []
        try:
            answer = _json(response)["phrases"]
            for item in answer[:MAX_SENTENCES]:
                passage, document = extracts[int(item["extrait"])]
                problem = sentence_problem(str(item["texte"]), str(item["citation"]), passage, period_id, facts)
                problem = problem or unfaithful(str(item["texte"]), str(item["citation"]), passage, facts, call)
                if problem:
                    problems.append(problem)
                else:
                    kept.append({"text": str(item["texte"]).strip(), "quote": str(item["citation"]).strip(), "source_url": document.source_url})
        except (KeyError, ValueError, IndexError, TypeError) as error:
            problems.append(f"réponse illisible ({type(error).__name__})")
        if len(kept) > len(best):
            best = kept
        refusals += problems
        if not problems:
            break
        messages = messages[:2] + [
            {"role": "assistant", "content": json.dumps({"phrases": answer}, ensure_ascii=False)},
            {"role": "user", "content": f"Refusé : {'; '.join(problems)}. Corrige et renvoie le JSON complet, ou retire la phrase fautive."}]
    return best, refusals


def load_reviewed(path: Path = REVIEWED_FILE) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Texts written or corrected by a person: (company, period) -> sentences with their quote."""
    entries = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("highlights") or []
    return {(entry["company_id"], entry["period_id"]): [{"text": item["text"], "quote": item["quote"]} for item in entry["sentences"]]
            for entry in entries}


def reviewed_sentences(sentences: Iterable[Mapping[str, str]], documents: Iterable[Document]) -> list[dict[str, str]]:
    """The reviewed sentences with the report each quote comes from; a quote found in none is an error to fix."""
    documents, result = list(documents), []
    for sentence in sentences:
        document = next((item for item in documents if _plain(sentence["quote"]) in _plain(item.text)), None)
        if document is None:
            raise ValueError(f"{REVIEWED_FILE.name}: quote not found in the report: {sentence['quote'][:80]}")
        result.append({**sentence, "source_url": document.source_url})
    return result


def subjects(universe: str, rows: Iterable[Mapping[str, Any]]) -> dict[str, tuple[str, dict[str, float], dict[str, float]]]:
    """company -> (latest quarter, its published results, the same a year earlier). Aviva only reports half-years."""
    values: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        if (row.get("metric_id") in FACTS[universe] and row.get("value") is not None and row.get("company_id") != "AV"
                and re.fullmatch(r"20\d{2}-Q[1-4]", str(row.get("period_id")))):
            values.setdefault(row["company_id"], {}).setdefault(row["period_id"], {})[row["metric_id"]] = float(row["value"])
    return {company: (max(periods), periods[max(periods)], periods.get(f"{int(max(periods)[:4]) - 1}{max(periods)[4:]}", {}))
            for company, periods in values.items()}


def aviva_subject(rows: Iterable[Mapping[str, Any]]) -> dict[str, tuple[str, dict[str, float], dict[str, float]]]:
    """Aviva Canada only publishes half-years and years: its latest statement, compared with the same one a year earlier."""
    ratios = {row["period_id"]: float(row["value"]) for row in rows}
    if not ratios:
        return {}
    latest = max(ratios, key=lambda period: (period[:4], period.endswith("FY")))
    before = f"{int(latest[:4]) - 1}{latest[4:]}"
    return {"AV": (latest, {"combined_ratio": ratios[latest]}, {"combined_ratio": ratios[before]} if before in ratios else {})}


def is_current(stored: Mapping[str, Any] | None, document_hashes: str, reviewed: list[dict[str, str]] | None) -> bool:
    """One text per report: written again only for a new correction, or a new report after a failed search."""
    if stored is None:
        return False
    if reviewed is not None:
        shown = [{"text": item["text"], "quote": item["quote"]} for item in json.loads(stored["sentences_json"])]
        return shown == reviewed
    return stored["status"] == PUBLISHED or stored["document_hashes"] == document_hashes
