"""Test bench: measures how well the agent sorts keywords, with the real AI models, on known answers.

About 100 sample searches for 4 products in 3 languages, each with the labels a careful seller would accept.
Run it after adding the API key (Agent page, or `agent.bat bench`). It costs a few cents and goes
through the normal spending limits. The score is the share of searches the agent would use or skip correctly.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from . import activity
from .config import Settings
from .fsutil import atomic_write_json, read_json
from .keywords import brain
from .ledger import Ledger
from .llm import LLM
from .product.card import normalise
from .textutil import norm_keyword, norm_text

USABLE = {"exact", "close"}
NOT = ["wrong_attribute", "unrelated", "loose"]
REASK_ROUNDS = 2   # searches the AI model left out are asked again, as the agent's relevance step does
PAUSED_TEXT = "The agent is paused. Resume it first (Resume in the control panel, or: agent.bat resume)."


def _t(term, *labels, brand=""):
    return {"term": term, "ok": list(labels) or NOT, "brand": brand}


PRODUCTS = [
    {
        "card": {
            "brand": "Benchmark", "product_name": "Steel bottle", "store": "amazon.com", "language": "en",
            "what_it_is": "insulated stainless steel water bottle", "category": "Sports water bottles",
            "key_features": ["keeps drinks cold for 24 hours", "leak-proof screw lid", "fits most car cup holders"],
            "material": "18/8 stainless steel", "size_or_capacity": "750 ml", "colour_or_variants": ["black", "sage green"],
            "pack_count": "1", "whats_in_the_box": ["bottle", "screw lid"],
            "who_it_is_for": ["hikers", "commuters", "gym goers"], "used_for": ["hiking", "gym", "office"],
        },
        "terms": [
            _t("insulated water bottle", "exact"), _t("stainless steel water bottle", "exact"),
            _t("water bottle", "exact", "close"), _t("metal water bottle", "exact", "close"),
            _t("vacuum insulated bottle", "exact", "close"), _t("leak proof water bottle", "exact", "close"),
            _t("gym water bottle", "exact", "close"), _t("hiking water bottle", "exact", "close"),
            _t("water bottle for work", "exact", "close"), _t("cold water bottle", "exact", "close"),
            _t("reusable water bottle", "exact", "close"), _t("black water bottle", "exact", "close"),
            _t("green water bottle", "exact", "close"), _t("car cup holder water bottle", "exact", "close"),
            _t("sports water bottle", "exact", "close"), _t("camping water bottle", "exact", "close"),
            _t("office water bottle", "exact", "close"), _t("insulated bottle 750ml", "exact", "close"),
            _t("glass water bottle", "wrong_attribute", "unrelated"), _t("plastic water bottle", "wrong_attribute", "unrelated"),
            _t("kids water bottle"), _t("water bottle with straw"), _t("collapsible water bottle"),
            _t("pink water bottle"), _t("water bottle 2 liter"), _t("water jug 1 gallon"),
            _t("insulated coffee mug", "loose", "unrelated"), _t("coffee mug", "unrelated", "loose"),
            _t("water filter pitcher", "unrelated"), _t("yoga mat", "unrelated"), _t("lunch box", "unrelated", "loose"),
            _t("bike bottle cage", "unrelated", "loose"), _t("bottle cleaning brush", "unrelated", "loose"),
            _t("protein shaker bottle", "unrelated", "loose", "wrong_attribute"), _t("baby bottle", "unrelated", "wrong_attribute"),
            _t("dog water bottle"), _t("wine bottle", "unrelated"),
            _t("hydro flask water bottle", brand="Hydro Flask"), _t("yeti rambler bottle", brand="Yeti"),
            _t("stanley water bottle", brand="Stanley"), _t("owala water bottle", brand="Owala"),
        ],
    },
    {
        "card": {
            "brand": "Benchmark", "product_name": "Yogamatte TPE", "store": "amazon.de", "language": "de",
            "what_it_is": "rutschfeste Yogamatte aus TPE", "category": "Yogamatten",
            "key_features": ["rutschfest auf beiden Seiten", "mit Tragegurt", "6 mm dick"], "material": "TPE",
            "size_or_capacity": "183 x 61 cm, 6 mm", "colour_or_variants": ["lila"], "pack_count": "1",
            "whats_in_the_box": ["Yogamatte", "Tragegurt"], "who_it_is_for": ["Frauen", "Männer", "Anfänger"],
            "used_for": ["Yoga", "Pilates", "Gymnastik"], "used_where": ["zu Hause", "Fitnessstudio"],
        },
        "terms": [
            _t("yogamatte", "exact"), _t("yogamatte rutschfest", "exact"), _t("yoga matte", "exact"),
            _t("gymnastikmatte", "exact", "close"), _t("pilates matte", "exact", "close"),
            _t("fitnessmatte", "exact", "close"), _t("sportmatte", "exact", "close"),
            _t("trainingsmatte", "exact", "close"), _t("yogamatte 6mm", "exact"), _t("yogamatte lila", "exact"),
            _t("yogamatte tpe", "exact"), _t("yogamatte mit tragegurt", "exact"),
            _t("yogamatte für anfänger", "exact", "close"), _t("yogamatte damen", "exact", "close"),
            _t("yogamatte herren", "exact", "close"),
            _t("yogamatte kork", "wrong_attribute"), _t("yogamatte naturkautschuk", "wrong_attribute"),
            _t("yogamatte extra dick 15mm", "wrong_attribute"), _t("yogamatte blau"), _t("reisematte yoga faltbar"),
            _t("yogamatte groß 200 cm", "wrong_attribute"),
            _t("yoga block", "unrelated", "loose"), _t("yogakissen", "unrelated", "loose"), _t("hanteln", "unrelated"),
            _t("fitnessband", "unrelated", "loose"), _t("isomatte camping", "unrelated", "loose"),
            _t("manduka yogamatte", brand="Manduka"), _t("lululemon matte", brand="lululemon"),
            _t("gaiam yoga matte", brand="Gaiam"),
        ],
    },
    {
        "card": {
            "brand": "Benchmark", "product_name": "Clear case iPhone 16", "store": "amazon.co.uk", "language": "en",
            "what_it_is": "clear phone case for iPhone 16", "category": "Mobile phone cases",
            "key_features": ["raised edges around the camera", "slim fit", "supports wireless charging"],
            "material": "TPU", "colour_or_variants": ["clear"], "pack_count": "1", "whats_in_the_box": ["case"],
            "used_for": ["protecting the phone"], "works_with": ["iPhone 16"],
        },
        "terms": [
            _t("iphone 16 case", "exact"), _t("iphone 16 clear case", "exact"), _t("clear phone case", "exact", "close"),
            _t("iphone 16 cover", "exact", "close"), _t("slim iphone 16 case", "exact", "close"),
            _t("iphone 16 case wireless charging", "exact", "close"), _t("transparent iphone 16 case", "exact", "close"),
            _t("iphone 16 case with camera protection", "exact", "close"),
            _t("iphone 16 pro case", "wrong_attribute"), _t("iphone 16 pro max case", "wrong_attribute"),
            _t("iphone 15 case", "wrong_attribute"), _t("samsung galaxy s25 case", "wrong_attribute", "unrelated"),
            _t("iphone 16 case black"), _t("iphone 16 leather case", "wrong_attribute", "loose"),
            _t("iphone 16 wallet case"), _t("iphone 16 screen protector", "unrelated", "loose"),
            _t("iphone charger", "unrelated"), _t("phone holder car", "unrelated"), _t("tablet case", "unrelated", "loose"),
            _t("otterbox iphone 16", brand="OtterBox"), _t("spigen iphone 16 case", brand="Spigen"),
            _t("casetify iphone 16", brand="Casetify"),
        ],
    },
    {
        "card": {
            "brand": "Benchmark", "product_name": "デスクライト", "store": "amazon.co.jp", "language": "ja",
            "what_it_is": "LED デスクライト", "category": "デスクライト", "material": "アルミニウム",
            "key_features": ["USB充電式", "5段階調光", "折りたたみ式"], "colour_or_variants": ["ホワイト"],
            "pack_count": "1", "whats_in_the_box": ["デスクライト", "USBケーブル"],
            "who_it_is_for": ["学生", "在宅勤務の人"], "used_for": ["読書", "勉強", "パソコン作業"],
        },
        "terms": [
            _t("デスクライト", "exact"), _t("デスクライト led", "exact"), _t("led デスクライト 充電式", "exact"),
            _t("デスクライト 調光", "exact"), _t("電気スタンド", "exact", "close"), _t("卓上ライト", "exact", "close"),
            _t("勉強 ライト", "exact", "close"), _t("読書灯", "exact", "close"), _t("デスクライト 白", "exact", "close"),
            _t("折りたたみ デスクライト", "exact", "close"), _t("usb ライト 卓上", "exact", "close"),
            _t("デスクライト 黒"), _t("デスクライト クランプ"), _t("フロアライト", "unrelated", "loose"),
            _t("シーリングライト", "unrelated"), _t("懐中電灯", "unrelated"), _t("ledテープライト", "unrelated"),
            _t("パナソニック デスクライト", brand="パナソニック"), _t("山田照明 z-light", brand="山田照明"),
        ],
    },
]


def _pct(part: int, whole: int) -> float | None:
    """A share in percent, or None when there is nothing to count (no answered search is not a 0% score)."""
    return round(100 * part / whole, 1) if whole else None


def _brand_hit(found: str, expected: str) -> bool:
    f, e = norm_text(found or ""), norm_text(expected)
    return bool(f) and (e in f or f in e)


def _relevance(llm: LLM, card: dict, keywords: list[dict], store: Path, should_stop) -> dict:
    """The AI model's labels. Searches it left out are asked again (up to REASK_ROUNDS times), as the agent's
    relevance step does. Each round must be a question not asked before: a repeated question is answered from the
    saved copy without asking the model. Only the missing searches are sent, and if that exact list was sent before
    (the model answered none of it), the same searches go in a new order, which is a new question. A rerun of the
    bench asks the same questions again, so it gets the same saved answers at no cost."""
    def questions(kws: list[dict]) -> set[tuple]:   # run_relevance sends the list in batches of brain.BATCH
        return {tuple(k["norm"] for k in kws[i:i + brain.BATCH]) for i in range(0, len(kws), brain.BATCH)}

    act = activity.current()
    asked = questions(keywords)
    results = brain.run_relevance(llm=llm, card=card, keywords=keywords, store_path=store, use_ai=True,
                                  product="test-bench", should_stop=should_stop)
    for _ in range(REASK_ROUNDS):
        missing = [k for k in keywords if k["norm"] not in results]
        if not missing:
            break
        # the missing searches in their own order first, then shifted by one place each time
        orders = (missing[i:] + missing[:i] for i in range(len(missing)))
        order = next((o for o in orders if not questions(o) & asked), None)
        if order is None:   # every order of these searches was asked already (one search on its own)
            break
        asked |= questions(order)
        act.info(f"The AI model did not answer {len(missing)} search{'es' if len(missing) != 1 else ''}; asking again")
        results = brain.run_relevance(llm=llm, card=card, keywords=order, store_path=store, use_ai=True,
                                      product="test-bench", should_stop=should_stop)
    return results


def run_bench(settings: Settings, ledger: Ledger, llm: LLM, out_dir: Path | None = None) -> dict:
    """Raises brain.Stopped when the seller pauses (STOP file); no report is written then. When the AI model
    answered none of the searches, the scores are None and nothing is saved either."""
    act = activity.current()
    should_stop = settings.stop_file.exists
    work = settings.state_dir / "bench"
    start_spend = ledger.committed_total()
    t0 = time.monotonic()
    report = {"started_at": datetime.now().astimezone().isoformat(timespec="seconds"), "models": {
        "fast": settings.model_fast, "main": settings.model_main if settings.second_opinion else ""}, "products": []}
    totals = {"n": 0, "right": 0, "alone_right": 0, "labels_n": 0, "labels_right": 0, "brands_n": 0, "brands_hit": 0,
              "wrongly_used": 0, "wrongly_skipped": 0}
    mistakes, unanswered = [], []
    for i, prod in enumerate(PRODUCTS, 1):
        if should_stop():
            raise brain.Stopped("paused during the test bench")
        card = normalise(prod["card"])
        name = f"{card['product_name']} ({card['store']})"
        act.context("test-bench", "bench")
        act.emit("step_start", f"Test bench {i} of {len(PRODUCTS)}: {name}", done=i - 1, total=len(PRODUCTS))
        keywords = [{"norm": norm_keyword(t["term"]), "term": t["term"], "sources": ["bench"], "volume": None,
                     "sfr": None, "extra": {}} for t in prod["terms"]]
        store = work / f"p{i}" / "relevance.json"
        store.parent.mkdir(parents=True, exist_ok=True)
        if store.exists():
            store.unlink()
        results = _relevance(llm, card, keywords, store, should_stop)
        first = {k: dict(v) for k, v in results.items()}
        if should_stop():
            raise brain.Stopped("paused during the test bench")
        if settings.second_opinion:
            brain.second_opinion(llm=llm, card=card, keywords=keywords, results=results, store_path=store,
                                 product="test-bench")
        ai_brands = sorted({r["brand"] for r in results.values() if r.get("brand")})
        brands = brain.brand_list(card, [], ai_brands)
        scored = {k["norm"]: k for k in brain.score_keywords(card, keywords, results, brands)}
        p = {"product": name, "n": 0, "right": 0, "not_answered": 0}
        for t in prod["terms"]:
            n = norm_keyword(t["term"])
            if n not in results:   # no answer even after asking again: not scored (the agent would ask once more)
                p["not_answered"] += 1
                unanswered.append({"product": name, "search": t["term"]})
                continue
            got = scored[n]
            f = first.get(n, {})
            gold_usable = (not t["brand"]) and set(t["ok"]) <= USABLE
            gold_skip = bool(t["brand"]) or not (set(t["ok"]) & USABLE)
            alone_usable = f.get("label") in USABLE and not f.get("brand")
            if gold_usable or gold_skip:
                totals["n"] += 1
                p["n"] += 1
                used = got["eligible"] and got["label"] in USABLE   # what the plan and backend really take
                ok = used == gold_usable
                totals["right"] += ok
                p["right"] += ok
                totals["alone_right"] += alone_usable == gold_usable
                if not ok:
                    totals["wrongly_used" if used else "wrongly_skipped"] += 1
                    mistakes.append({"product": name, "search": t["term"], "should": "use" if gold_usable else "skip",
                                     "did": "used" if used else "skipped",
                                     "ai_label": f.get("label"), "final_label": got["label"],
                                     "why": got["excluded_because"]})
            if not t["brand"]:
                totals["labels_n"] += 1
                totals["labels_right"] += f.get("label") in t["ok"]
            else:
                totals["brands_n"] += 1
                totals["brands_hit"] += _brand_hit(f.get("brand") or results.get(n, {}).get("brand", ""), t["brand"]) \
                    or bool(got["brand_found"])
        # None, not 0%: with no answered search there is nothing to score
        p["score"] = _pct(p["right"], p["n"])
        report["products"].append(p)
        if p["score"] is None:
            act.emit("step_done", f"Not scored: the AI model answered none of its {p['not_answered']} searches")
        else:
            act.emit("step_done", f"{p['score']}% sorted correctly ({p['right']} of {p['n']} searches)"
                     + (f"; {p['not_answered']} not answered by the AI model" if p["not_answered"] else ""))
    act.context(None, None)
    report.update({
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "seconds": round(time.monotonic() - t0, 1),
        "cost_usd": round(ledger.committed_total() - start_spend, 4),
        # None when there was nothing to score (no answered search), never a made-up 0%
        "score": _pct(totals["right"], totals["n"]),
        "score_ai_alone": _pct(totals["alone_right"], totals["n"]),
        "label_accuracy": _pct(totals["labels_right"], totals["labels_n"]),
        "brand_detection": _pct(totals["brands_hit"], totals["brands_n"]),
        "searches": totals["n"], "wrongly_used": totals["wrongly_used"], "wrongly_skipped": totals["wrongly_skipped"],
        "mistakes": mistakes,
        # Searches the AI model left out even after being asked again: kept out of every score above.
        "not_answered": len(unanswered), "not_answered_searches": unanswered,
    })
    if report["score"] is None:
        # Nothing to record: the last real score (latest.json) and the earlier scores stay as they are.
        act.emit("info", f"Test bench not scored: the AI model answered none of the {report['not_answered']} "
                         "searches, even when asked again. Nothing was saved.",
                 detail=f"Cost ${report['cost_usd']:.4f}.", done=len(PRODUCTS), total=len(PRODUCTS))
        return report
    out_dir = out_dir or settings.reports_dir / "bench"
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    atomic_write_json(out_dir / f"bench_{stamp}.json", report)
    atomic_write_json(out_dir / "latest.json", report)
    act.emit("info", f"Test bench: {report['score']}% of searches used or skipped correctly "
                     f"({report['wrongly_used']} wrongly used, {report['wrongly_skipped']} wrongly skipped"
                     + (f", {report['not_answered']} not answered" if report["not_answered"] else "") + ")",
             detail=f"AI alone: {report['score_ai_alone']}%. Cost ${report['cost_usd']:.4f}.",
             done=len(PRODUCTS), total=len(PRODUCTS))
    return report


def estimate_usd(settings: Settings) -> float:
    """Worst case, before caching: one fast-model pass over all searches plus the second opinion."""
    from .llm import pricing

    n = sum(len(p["terms"]) for p in PRODUCTS)
    fast = pricing.price_for(settings.model_fast, 0)
    usd = len(PRODUCTS) * (3000 * fast.input + 60 * n / len(PRODUCTS) * fast.output) / 1e6
    if settings.second_opinion and settings.model_main:
        main = pricing.price_for(settings.model_main, 0)
        usd += len(PRODUCTS) * (3000 * main.input + 1500 * main.output) / 1e6
    return round(usd * 2, 2)   # thinking tokens and retries


def run_job(settings: Settings, ledger: Ledger, llm: LLM) -> dict | None:
    """The bench as a run: one at a time with the pipeline, shown live in the panel, resumable by rerunning.
    Returns None when the seller paused it (STOP file)."""
    from .fsutil import SingleInstanceLock

    if not settings.api_key:
        raise SystemExit("The test bench needs the API key (Settings in the control panel).")
    if settings.stop_file.exists():
        raise SystemExit(PAUSED_TEXT)
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        # Only an earlier test bench that was cut off is closed here. A cut-off agent run is left to the next agent
        # run, which tells the seller it was interrupted and continues where it stopped.
        for r in ledger.interrupted_runs():
            if r.get("mode") == "bench":
                ledger.finish_run(r["id"], "interrupted", "the test bench was cut off before it finished")
        run_id = ledger.start_run("bench")
        act = activity.Activity(ledger, run_id)
        activity.use(act)
        act.start_heartbeat()
        status, summary = "crashed", ""
        try:
            act.emit("run_start", "Started the test bench: 4 sample products, about "
                                  f"{sum(len(p['terms']) for p in PRODUCTS)} searches with known answers",
                     detail=f"Expected cost: under ${estimate_usd(settings):.2f}", done=0, total=len(PRODUCTS))
            report = run_bench(settings, ledger, llm)
            if report["score"] is None:
                status, summary = "ok", "bench not scored: the AI model answered none of the searches"
                detail = "Not scored: the AI model answered none of the searches"
            else:
                status, summary = "ok", f"bench score {report['score']}%"
                detail = f"Score {report['score']}%"
            act.emit("run_end", "Test bench finished", detail=detail, done=len(PRODUCTS), total=len(PRODUCTS))
            return report
        except brain.Stopped:
            status, summary = "paused", "test bench paused"
            act.context(None, None)
            act.emit("run_end", "Test bench paused", detail="Resume the agent, then start the test bench again.")
            return None
        except Exception as exc:
            act.error("The test bench stopped", detail=str(exc)[:300])
            summary = str(exc)[:200]
            raise
        finally:
            act.stop_heartbeat()
            activity.use(None)
            ledger.finish_run(run_id, status, summary)


def latest(settings: Settings) -> dict | None:
    return read_json(settings.reports_dir / "bench" / "latest.json", None)


def history(settings: Settings) -> list[dict]:
    out = []
    for p in sorted((settings.reports_dir / "bench").glob("bench_*.json")):
        r = read_json(p, {}) or {}
        out.append({"at": r.get("finished_at"), "score": r.get("score"), "cost_usd": r.get("cost_usd")})
    return out[-20:]
