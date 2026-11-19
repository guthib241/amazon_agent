"""Test bench fixes: searches the AI model left out are asked again and, if still unanswered, kept out of the score
(bench-1); every re-ask is a new question, so it is not answered from the saved copy, and nothing answered means
"not scored", never 0%; the bench honours Pause (bench-2); its run record never hides or consumes an interrupted
agent run (bench-4)."""

from dataclasses import replace

from amazon_agent import bench, cli
from amazon_agent.fsutil import atomic_write_json, atomic_write_text
from amazon_agent.llm import LLM
from amazon_agent.pipeline import run_all
from amazon_agent.textutil import norm_keyword
from fakes import FakeTransport, input_json

GOLD = {norm_keyword(t["term"]): t for p in bench.PRODUCTS for t in p["terms"]}


def _answer(it):
    g = GOLD[norm_keyword(it["term"])]
    return {"id": it["id"], "label": g["ok"][0], "brand": g["brand"]}


class Oracle(FakeTransport):
    def _judge_relevance(self, data, request):
        return {"items": [_answer(it) for it in data["terms"]]}

    _second_opinion = _judge_relevance


class ForgetsInLongLists(FakeTransport):
    """Perfect answers, but leaves out the first 3 searches of a long list (a shorter list is answered in full).
    By position, not by id: the agent numbers searches it asks again from a new start."""

    def _judge_relevance(self, data, request):
        long_list = len(data["terms"]) > 5
        return {"items": [_answer(it) for n, it in enumerate(data["terms"]) if not long_list or n >= 3]}

    _second_opinion = _judge_relevance


class AlwaysForgets(FakeTransport):
    """Perfect answers, but always leaves out the first 3 searches it is sent, however often it is asked
    (by position, not by id: the agent numbers searches it asks again from a new start)."""

    def _judge_relevance(self, data, request):
        return {"items": [_answer(it) for n, it in enumerate(data["terms"]) if n >= 3]}

    _second_opinion = _judge_relevance


class AnswersNothing(FakeTransport):
    """Returns a valid but empty answer, every time."""

    def _judge_relevance(self, data, request):
        return {"items": []}

    _second_opinion = _judge_relevance


class EmptyFirstTime(FakeTransport):
    """Answers nothing the first time it is asked about a set of searches, then answers in full when asked again."""

    def __init__(self):
        super().__init__()
        self.seen = set()

    def _judge_relevance(self, data, request):
        key = frozenset(it["term"] for it in data["terms"])
        if key not in self.seen:
            self.seen.add(key)
            return {"items": []}
        return {"items": [_answer(it) for it in data["terms"]]}

    def _second_opinion(self, data, request):
        return {"items": [_answer(it) for it in data["terms"]]}


YOGA = {t["term"] for t in bench.PRODUCTS[1]["terms"]}


def _relevance_calls(t):
    return [r for p, r in t.calls if p == "judge_relevance"]


def _terms(request):
    return [it["term"] for it in input_json(request)["terms"]]


def test_searches_the_model_left_out_are_asked_again(settings, ledger):
    t = ForgetsInLongLists()
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=t))
    assert report["not_answered"] == 0
    assert report["mistakes"] == []
    assert report["score"] == 100.0 and report["label_accuracy"] == 100.0
    # one long list per product, then one short re-ask per product with only the 3 missing searches
    calls = _relevance_calls(t)
    assert len(calls) == 2 * len(bench.PRODUCTS)


def test_searches_never_answered_are_reported_apart_and_not_scored(settings, ledger):
    t = AlwaysForgets()
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=t))
    n_terms = sum(len(p["terms"]) for p in bench.PRODUCTS)
    assert report["not_answered"] == 3 * len(bench.PRODUCTS)
    assert len(report["not_answered_searches"]) == report["not_answered"]
    assert report["searches"] == n_terms - report["not_answered"]
    # an unanswered search is neither a wrong skip, a right skip nor a label mistake
    assert report["wrongly_skipped"] == 0 and report["wrongly_used"] == 0
    assert report["mistakes"] == []
    assert report["score"] == 100.0 and report["score_ai_alone"] == 100.0
    assert report["label_accuracy"] == 100.0 and report["brand_detection"] == 100.0
    assert all(p["not_answered"] == 3 for p in report["products"])
    # asked again twice, each time really asked (the second re-ask sends the 3 searches in a new order)
    assert len(_relevance_calls(t)) == (1 + bench.REASK_ROUNDS) * len(bench.PRODUCTS)
    # a rerun gives the same result and costs nothing (saved answers)
    t2 = AlwaysForgets()
    again = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=t2))
    assert again["score"] == report["score"] and again["not_answered"] == report["not_answered"]
    assert t2.calls == []


def test_a_search_list_answered_with_nothing_is_really_asked_again(settings, ledger):
    # The re-ask of a list the model answered none of is the same searches in a new order: a new question, so
    # the model is asked (not the saved copy of its empty answer).
    settings = replace(settings, api_key="sk-ant-test")
    t = EmptyFirstTime()
    report = bench.run_job(settings, ledger, LLM(settings, ledger, transport=t))   # run_job: the feed is recorded
    assert report["not_answered"] == 0 and report["score"] == 100.0 and report["mistakes"] == []
    assert all(p["score"] == 100.0 and p["not_answered"] == 0 for p in report["products"])
    calls = _relevance_calls(t)
    assert len(calls) == 2 * len(bench.PRODUCTS)
    first, again = calls[0], calls[1]
    assert sorted(_terms(first)) == sorted(_terms(again)) and _terms(first) != _terms(again)
    feed = [r["text"] for r in ledger.activity_tail(300)]
    assert sum("asking again" in x for x in feed) == len(bench.PRODUCTS)
    # a rerun asks the same questions and gets the same saved answers, at no cost
    t2 = EmptyFirstTime()
    again_report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=t2))
    assert again_report["score"] == 100.0 and again_report["not_answered"] == 0
    assert t2.calls == []


def test_one_search_asked_alone_is_not_sent_again_as_the_same_question(settings, ledger):
    class NeverAnswersYogamatte(Oracle):
        def _judge_relevance(self, data, request):
            return {"items": [_answer(it) for it in data["terms"] if it["term"] != "yogamatte"]}

    t = NeverAnswersYogamatte()
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=t))
    yoga_calls = [r for r in _relevance_calls(t) if set(_terms(r)) <= YOGA]
    # the full list, then "yogamatte" on its own; a third round would be the same question, so it is not sent
    assert [len(_terms(r)) for r in yoga_calls] == [len(YOGA), 1]
    assert report["not_answered_searches"] == [{"product": "Yogamatte TPE (amazon.de)", "search": "yogamatte"}]
    assert report["score"] == 100.0


def test_a_product_with_no_answered_search_is_not_scored_as_zero(settings, ledger, monkeypatch, capsys):
    class NothingForYoga(Oracle):
        def _judge_relevance(self, data, request):
            if {it["term"] for it in data["terms"]} <= YOGA:
                return {"items": []}
            return Oracle._judge_relevance(self, data, request)

    settings = replace(settings, api_key="sk-ant-test")
    t = NothingForYoga()
    monkeypatch.setattr(cli, "_setup", lambda args: (settings, ledger, LLM(settings, ledger, transport=t)))
    assert cli.main(["bench", "--no-sandbox"]) == 0
    out = capsys.readouterr().out
    report = bench.latest(settings)
    yoga = report["products"][1]
    assert yoga["product"].startswith("Yogamatte") and yoga["score"] is None
    assert yoga["n"] == 0 and yoga["not_answered"] == len(YOGA)
    assert [p["score"] for i, p in enumerate(report["products"]) if i != 1] == [100.0, 100.0, 100.0]
    assert report["score"] == 100.0 and report["not_answered"] == len(YOGA)
    # three real questions for the product: the list, then the same searches in two other orders
    assert len([r for r in _relevance_calls(t) if set(_terms(r)) <= YOGA]) == 1 + bench.REASK_ROUNDS
    assert "Yogamatte TPE (amazon.de): not scored" in out and "None" not in out
    feed = [r["text"] for r in ledger.activity_tail(300)]
    assert any(x.startswith("Not scored: the AI model answered none of its") for x in feed)
    assert not any(x.startswith("0.0%") for x in feed)


def test_nothing_answered_at_all_is_not_scored_and_not_saved(settings, ledger, monkeypatch, capsys):
    settings = replace(settings, api_key="sk-ant-test")
    earlier = {"finished_at": "2026-11-01T10:00:00+00:00", "score": 97.3, "products": []}
    atomic_write_json(settings.reports_dir / "bench" / "latest.json", earlier)
    t = AnswersNothing()
    monkeypatch.setattr(cli, "_setup", lambda args: (settings, ledger, LLM(settings, ledger, transport=t)))
    assert cli.main(["bench", "--no-sandbox"]) == 0
    out = capsys.readouterr().out
    assert "Not scored" in out and "None" not in out and "0.0%" not in out
    assert len(_relevance_calls(t)) == (1 + bench.REASK_ROUNDS) * len(bench.PRODUCTS)   # all really asked
    assert bench.latest(settings) == earlier          # the last real score is kept
    assert bench.history(settings) == []              # no 0% (or empty) score in the earlier scores
    run = ledger.last_run()
    assert run["mode"] == "bench" and run["status"] == "ok" and "not scored" in run["summary"]
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=AnswersNothing()))
    assert report["score"] is None and report["score_ai_alone"] is None
    assert report["label_accuracy"] is None and report["brand_detection"] is None
    assert all(p["score"] is None for p in report["products"])
    assert report["not_answered"] == sum(len(p["terms"]) for p in bench.PRODUCTS)
    assert report["wrongly_used"] == report["wrongly_skipped"] == 0 and report["mistakes"] == []


def test_cli_bench_refuses_to_start_while_paused(settings, ledger, monkeypatch, capsys):
    settings = replace(settings, api_key="sk-ant-test")
    t = Oracle()
    monkeypatch.setattr(cli, "_setup", lambda args: (settings, ledger, LLM(settings, ledger, transport=t)))
    assert cli.main(["pause"]) == 0
    assert settings.stop_file.exists()
    assert cli.main(["bench", "--no-sandbox"]) == 1
    out = capsys.readouterr().out
    assert "paused" in out and "agent.bat resume" in out
    assert "python -m" not in out
    assert t.calls == []
    assert ledger.last_run() is None
    # after resume it runs
    assert cli.main(["resume"]) == 0
    assert cli.main(["bench", "--no-sandbox"]) == 0
    assert "Score: 100.0%" in capsys.readouterr().out
    assert ledger.last_run()["mode"] == "bench" and ledger.last_run()["status"] == "ok"


def test_run_job_refuses_while_paused(settings, ledger):
    settings = replace(settings, api_key="sk-ant-test")
    atomic_write_text(settings.stop_file, "paused\n")
    t = Oracle()
    try:
        bench.run_job(settings, ledger, LLM(settings, ledger, transport=t))
    except SystemExit as exc:
        assert "paused" in str(exc)
    else:
        raise AssertionError("the bench started while paused")
    assert t.calls == [] and ledger.last_run() is None


def test_pause_during_the_bench_stops_it(settings, ledger, monkeypatch, capsys):
    settings = replace(settings, api_key="sk-ant-test")

    class PausedAfterFirstAnswer(Oracle):
        def _judge_relevance(self, data, request):
            atomic_write_text(settings.stop_file, "paused\n")   # the seller presses Pause meanwhile
            return Oracle._judge_relevance(self, data, request)

    t = PausedAfterFirstAnswer()
    monkeypatch.setattr(cli, "_setup", lambda args: (settings, ledger, LLM(settings, ledger, transport=t)))
    assert cli.main(["bench", "--no-sandbox"]) == 0
    assert "Paused" in capsys.readouterr().out
    assert len(t.calls) == 1                         # no second opinion, no other products
    run = ledger.last_run()
    assert run["mode"] == "bench" and run["status"] == "paused" and run["finished_at"]
    assert bench.latest(settings) is None            # no half-finished score
    feed = [(r["kind"], r["text"]) for r in ledger.activity_tail(200)]
    assert ("run_end", "Test bench paused") in feed


def test_bench_keeps_an_interrupted_agent_run_for_the_next_agent_run(settings, ledger):
    settings = replace(settings, api_key="sk-ant-test")
    cut_off_run = ledger.start_run("scheduled")      # power cut during a nightly run
    cut_off_bench = ledger.start_run("bench")        # and an earlier bench that was cut off
    report = bench.run_job(settings, ledger, LLM(settings, ledger, transport=Oracle()))
    assert report["score"] == 100.0
    runs = {r["id"]: r for r in ledger.interrupted_runs()}
    assert cut_off_run in runs                       # left for the agent run, which tells the seller
    assert cut_off_bench not in runs                 # the bench closed its own leftover
    last = ledger.last_run()
    assert last["mode"] == "bench" and last["status"] == "ok"
    said = []
    run_all(settings, ledger, None, [], say=said.append)
    assert any("interrupted" in m for m in said)
    assert any(e["kind"] == "resume" for e in ledger.recent_events())
