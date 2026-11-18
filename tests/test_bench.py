from amazon_agent import bench
from amazon_agent.llm import LLM
from amazon_agent.textutil import norm_keyword
from fakes import FakeTransport

GOLD = {norm_keyword(t["term"]): t for p in bench.PRODUCTS for t in p["terms"]}


class Oracle(FakeTransport):
    """Answers with the answer key: a perfect AI model."""

    def _judge_relevance(self, data, request):
        out = []
        for it in data["terms"]:
            g = GOLD[norm_keyword(it["term"])]
            out.append({"id": it["id"], "label": g["ok"][0], "brand": g["brand"]})
        return {"items": out}

    _second_opinion = _judge_relevance


class SaysExact(FakeTransport):
    """A careless AI model: every search is a perfect match and nothing is a brand."""

    def _judge_relevance(self, data, request):
        return {"items": [{"id": it["id"], "label": "exact", "brand": ""} for it in data["terms"]]}

    _second_opinion = _judge_relevance


def test_answer_key_is_consistent_with_the_guards(settings, ledger):
    # With perfect answers, nothing the agent adds on top (misleading-attribute guard, number check,
    # brand rules, compatible names) may turn a right answer into a wrong one.
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=Oracle()))
    assert report["mistakes"] == []
    assert report["score"] == 100.0
    assert report["label_accuracy"] == 100.0
    assert report["brand_detection"] == 100.0
    assert report["searches"] >= 100
    assert bench.latest(settings)["score"] == 100.0
    assert bench.history(settings)


def test_guards_catch_part_of_a_careless_model(settings, ledger):
    report = bench.run_bench(settings, ledger, LLM(settings, ledger, transport=SaysExact()))
    assert report["score"] > report["score_ai_alone"]          # the rule layer helps
    caught = {m["search"] for m in report["mistakes"]}
    for safe in ("glass water bottle", "pink water bottle", "kids water bottle", "water bottle 2 liter",
                 "yogamatte kork", "iphone 15 case"):
        assert safe not in caught, safe
    assert report["wrongly_used"] > 0                           # but it can't catch everything
