"""Last fixes after the v0.5 merge: a keyword the AI model left out is really asked again on the next run, and
brand or model names from works_with typed into the backend search terms are refused like any other brand."""

from conftest import CARD
from fakes import FakeTransport

from amazon_agent.keywords import brain
from amazon_agent.listing.rules import check_listing
from amazon_agent.llm import LLM
from amazon_agent.stores import find_store
from amazon_agent.textutil import norm_keyword


class SkipsFirstAnswer(FakeTransport):
    """Answers the first relevance request with no items at all (the schema allows it), then normally."""

    def __init__(self):
        super().__init__()
        self.relevance_calls = 0

    def _judge_relevance(self, data, request):
        self.relevance_calls += 1
        if self.relevance_calls == 1:
            return {"items": []}
        return super()._judge_relevance(data, request)


def _keywords(*terms):
    return [{"norm": norm_keyword(t), "term": t} for t in terms]


def test_a_keyword_the_model_left_out_is_asked_again_for_real(settings, ledger, tmp_path):
    fake = SkipsFirstAnswer()
    llm = LLM(settings, ledger, transport=fake)
    kws = _keywords("insulated water bottle", "steel water bottle", "kids water bottle")
    store = tmp_path / "relevance.json"
    args = dict(llm=llm, card=CARD, keywords=kws, store_path=store, use_ai=True, product="p", should_stop=lambda: False)

    first = brain.run_relevance(**args)
    assert first == {}                       # nothing answered the first time
    assert fake.relevance_calls == 1

    second = brain.run_relevance(**args)     # before the fix: the saved empty answer came back from the cache
    assert fake.relevance_calls == 2         # the model was really asked again
    assert set(second) == {k["norm"] for k in kws}

    third = brain.run_relevance(**args)      # everything answered: no more calls
    assert fake.relevance_calls == 2
    assert set(third) == set(second)


def _backend_errors(card, backend):
    listing = {"title": f"{card['brand']} Clear Phone Case", "bullets": ["Fits closely."], "backend": backend}
    rep = check_listing(listing, card, find_store(card["store"]), [])
    return [e for e in rep.errors if e.field == "backend" and e.code == "brand_in_backend"]


def test_works_with_names_typed_into_the_backend_are_refused():
    card = dict(CARD, brand="Lumo", what_it_is="clear phone case", works_with=["Samsung Galaxy S24"])
    errs = _backend_errors(card, "galaxy shockproof bumper")
    assert errs and "galaxy" in errs[0].message
    assert _backend_errors(card, "s24 shockproof bumper")
    assert _backend_errors(card, "samsung cover")


def test_plain_words_in_the_backend_are_still_fine():
    card = dict(CARD, brand="Lumo", what_it_is="clear phone case", works_with=["Samsung Galaxy S24", "car cup holders"])
    assert _backend_errors(card, "shockproof bumper transparent cover") == []
    assert _backend_errors(card, "cup holder friendly slim") == []      # plain words from works_with are not names
