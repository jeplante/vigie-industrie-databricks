from datetime import UTC, datetime
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "gold_viewer"))

from highlights_view import highlights_html  # noqa: E402
from vigie_databricks.highlight_storage import highlight_rows  # noqa: E402
from vigie_databricks.highlights import Document, aviva_subject, is_current, load_reviewed, passages, sentence_problem, subjects, write_highlight  # noqa: E402

DFY = ("Overview of results. Net loss attributable to common shareholders was $32.4 million in Q3 2026 compared to net income of $193.1 million in Q3 2025, "
       "driven by investment valuation losses on bonds in a rising interest rate environment, partially offset by an increase in net investment income. "
       "Year to date, net income was $183.9 million, driven by lower gains.")
QUOTE = "driven by investment valuation losses on bonds in a rising interest rate environment"
TEXT = "Le résultat net recule en raison de pertes de valeur sur obligations."
TD = ("Insurance net income of $139 million, a decrease of $3 million, compared with the fourth quarter last year. " + "The annualized ROE was stable. " * 25
      + "Insurance service expenses were $1,630 million, an increase of $28 million, mainly driven by higher estimated losses from catastrophe claims.")
NOW = datetime(2026, 12, 27, tzinfo=UTC)
FACTS = {"net_income": -0.0324}


def document(text=DFY, content_hash="h1"):
    return Document(text, "https://e/report", content_hash)


def answer(content):
    return {"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}]}


def model(phrases, faithful=True):
    calls = []

    def call(payload):
        calls.append(payload)
        reviewing = "Tu vérifies" in payload["messages"][0]["content"]
        return answer({"fidele": faithful, "probleme": ""} if reviewing else {"phrases": phrases})
    call.calls = calls
    return call


def write(call, text=DFY):
    return write_highlight("dommages", "DFY", "2026-Q3", FACTS, {"net_income": 0.1931}, [document(text)], call)


def test_a_passage_must_state_the_published_figure():
    assert passages("DFY", FACTS, [document()])
    assert passages("DFY", {"net_income": 0.111}, [document()]) == []


def test_without_a_passage_the_model_is_not_called():
    call = model([])
    assert write(call, "Nothing to read here.")[0] == [] and call.calls == []


def test_a_verified_sentence_is_kept_with_its_report():
    sentences, _ = write(model([{"texte": TEXT, "extrait": 0, "citation": QUOTE}]))
    assert sentences == [{"text": TEXT, "quote": QUOTE, "source_url": "https://e/report"}]


def test_a_sentence_refused_by_the_second_reading_is_not_kept():
    assert write(model([{"texte": TEXT, "extrait": 0, "citation": QUOTE}], faithful=False))[0] == []


@pytest.mark.parametrize("text, quote, passage, problem", [
    (TEXT, "driven by lower investment gains on common stocks", DFY, "introuvable"),
    (TEXT, "in Q3 2026 compared to net income", DFY, "aucune cause"),
    (TEXT, "Year to date, net income was $183.9 million, driven by lower gains", DFY, "autre période"),
    ("The result fell because of losses on bonds.", QUOTE, DFY, "français"),
    ("Le résultat net recule de 75 M$ en raison des obligations.", QUOTE, DFY, "absent"),
    ("Le résultat net atteint 193,1 G$ en raison des obligations.", QUOTE, DFY, "absent"),
    ("Le résultat net recule de 32,4 M$ en raison des obligations.", QUOTE, DFY, "niveau publié"),
    ("Le recul est compensé par des obligations.", QUOTE, DFY, "compense"),
    ("Le résultat net recule en raison des catastrophes.", "mainly driven by higher estimated losses from catastrophe claims", TD, "résultat net"),
    ("Le résultat de base recule en raison des catastrophes.", "mainly driven by higher estimated losses from catastrophe claims", TD, "résultat de base"),
])
def test_what_the_quote_does_not_support_is_refused(text, quote, passage, problem):
    assert problem in sentence_problem(text, quote, passage, "2026-Q3", "résultat net −32,4 M$")


def test_naming_the_line_the_quote_explains_is_accepted():
    assert sentence_problem("Les charges d’assurance augmentent de 28 M$ en raison des catastrophes.",
                            "mainly driven by higher estimated losses from catastrophe claims", TD, "2026-Q4") is None


def test_the_latest_quarter_is_explained_and_aviva_is_left_out():
    rows = [dict(company_id=company, metric_id="net_income", period_id=period, value=1.0)
            for company, period in (("DFY", "2026-Q3"), ("DFY", "2025-Q3"), ("AV", "2024-Q4"))]
    assert subjects("dommages", rows) == {"DFY": ("2026-Q3", {"net_income": 1.0}, {"net_income": 1.0})}


ROWS = [dict(company_id="DFY", metric_id="net_income", period_id="2026-Q3", value=-0.0324)]
DOCUMENTS = [dict(company_id="DFY", reporting_period="2026-Q3", raw_content_path="p", content_hash="h1", source_url="https://e/report")]


def rows(stored=None, documents=DOCUMENTS, call=None, reviewed=None):
    return highlight_rows("dommages", ROWS, documents, stored or {}, NOW, read=lambda row: document(content_hash=row["content_hash"]),
                          call=call or model([{"texte": TEXT, "extrait": 0, "citation": QUOTE}]), reviewed=reviewed or {})


def test_a_text_is_written_once_per_report():
    [row], errors = rows()
    assert row["highlight_id"] == "DFY-2026-Q3" and row["status"] == "published" and errors == {}
    assert rows({"DFY-2026-Q3": row}) == ([], {})


def test_a_failed_search_is_repeated_only_with_a_new_report():
    [row], _ = rows(call=model([]))
    assert row["status"] == "no_verified_cause"
    assert is_current(row, "h1", None) and not is_current(row, "h1,h2", None)


def test_a_reviewed_text_replaces_the_models_once():
    [stored], _ = rows()
    reviewed = {("DFY", "2026-Q3"): [{"text": "Corrigé.", "quote": QUOTE}]}
    [row], _ = rows({"DFY-2026-Q3": stored}, reviewed=reviewed)
    assert row["origin"] == "reviewed" and json.loads(row["sentences_json"])[0]["text"] == "Corrigé."
    assert rows({"DFY-2026-Q3": row}, reviewed=reviewed) == ([], {})


def test_a_failure_keeps_the_previous_row_and_is_reported():
    def fail(payload):
        raise RuntimeError("endpoint")
    assert rows(call=fail) == ([], {"DFY": "RuntimeError: endpoint"})
    assert "DFY" in rows(reviewed={("DFY", "2026-Q3"): [{"text": "x", "quote": "not in the report at all"}]})[1]


def test_the_shipped_reviewed_texts_are_complete():
    reviewed = load_reviewed()
    assert {company for company, _ in reviewed} == {"MFC", "SLF", "GWO", "IAG", "IFC", "DFY", "TD", "AV"}
    assert all(1 <= len(sentences) <= 2 and all(item["text"] and item["quote"] for item in sentences) for sentences in reviewed.values())


def test_the_page_shows_one_line_per_insurer_with_its_quote():
    [row], _ = rows()
    row["sentences_json"] = json.dumps([{"text": "a < b", "quote": "c & d", "source_url": "javascript:x"}])
    page = highlights_html([row], "dommages", [("DFY", "Definity"), ("AV", "Aviva")], {"DFY": "2026-Q3"}, {"AV": "semestriel."})
    assert "Definity · T3 2026" in page and "a &lt; b" in page and "c &amp; d" in page and "javascript" not in page
    assert "texte automatique" in page and "semestriel." in page


def test_an_explanation_of_another_quarter_or_universe_is_not_shown():
    [row], _ = rows()
    assert "aucune explication vérifiée" in highlights_html([row], "dommages", [("DFY", "Definity")], {"DFY": "2026-Q4"})
    assert "aucune explication vérifiée" in highlights_html([row], "vie", [("DFY", "Definity")], {"DFY": "2026-Q3"})


AVIVA = "Our FY25 Combined Operating Ratio (COR*) of 95.6% was driven mainly by strong underlying results in personal lines benefiting from rate actions."


def test_avivas_latest_statement_is_explained_beside_the_same_one_a_year_earlier():
    rows = [dict(period_id="2025-H1", value=94.7), dict(period_id="2025-FY", value=95.6), dict(period_id="2026-H1", value=93.0)]
    assert aviva_subject(rows) == {"AV": ("2026-H1", {"combined_ratio": 93.0}, {"combined_ratio": 94.7})}
    assert aviva_subject(rows[:2]) == {"AV": ("2025-FY", {"combined_ratio": 95.6}, {})}
    assert aviva_subject([]) == {}


def test_the_quotes_own_subject_wins_over_a_measure_named_nearby():
    passage = ("Aviva Canada achieved a HY26 Combined Operating Ratio of 93.0% and Gross Written Premium growth of 3.0%. "
               "Growth was primarily driven by rate action in personal lines.")
    quote = "Growth was primarily driven by rate action in personal lines"
    assert "autre ligne" in sentence_problem("Le ratio combiné s’améliore grâce aux hausses tarifaires.", quote, passage, "2026-H1")
    assert sentence_problem("La croissance des primes vient surtout des hausses tarifaires.", quote, passage, "2026-H1") is None


def test_a_direction_of_the_rates_must_be_written():
    quote = "Unfavourable market experience, primarily from interest rates"
    text = "Le résultat net recule, notamment sous l’effet de la hausse des taux d’intérêt."
    assert "sens" in sentence_problem(text, quote, f"Net earnings decreased: {quote}.", "2026-Q3")
    assert sentence_problem(text, QUOTE, DFY, "2026-Q3") is None  # "in a rising interest rate environment"


def test_a_statement_is_quoted_like_a_report_and_shown_under_its_own_label():
    sentence = {"texte": "Le ratio combiné de 95,6 % en 2025 vient surtout de solides résultats en assurance des particuliers.", "extrait": 0,
                "citation": "was driven mainly by strong underlying results in personal lines benefiting from rate actions"}
    page = dict(company_id="AV", reporting_period="2025-FY", raw_content_path="u", content_hash="h", source_url="https://e/av")
    [row], errors = highlight_rows("dommages", (), [page], {}, NOW, read=lambda item: document(AVIVA), call=model([sentence]), reviewed={},
                                   targets=aviva_subject([dict(period_id="2025-FY", value=95.6)]))
    assert errors == {} and row["highlight_id"] == "AV-2025-FY" and row["status"] == "published"
    assert "Aviva · année 2025" in highlights_html([row], "dommages", [("AV", "Aviva")], {"AV": "2025-FY"})
    assert "Aviva · S1 2026" in highlights_html([row], "dommages", [("AV", "Aviva")], {"AV": "2026-H1"})
