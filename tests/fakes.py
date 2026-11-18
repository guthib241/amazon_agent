"""Fake AI model for tests: answers by purpose, never touches the network, costs nothing real."""

from __future__ import annotations

import json
import re

from amazon_agent.llm.client import LLMResponse, _TransportNoAnswer, _TransportStatusError


def input_json(request: dict) -> dict:
    content = request["messages"][0]["content"]
    m = re.search(r"<input_json>\s*(.*?)\s*</input_json>", content, re.DOTALL)
    return json.loads(m.group(1)) if m else {}


class FakeTransport:
    def __init__(self, brand: str = "Trailo", crash_after: int | None = None, fail_kinds: list[str] | None = None):
        self.brand = brand
        self.calls: list[tuple[str, dict]] = []
        self.crash_after = crash_after
        self.fail_kinds = list(fail_kinds or [])

    def __call__(self, request: dict, purpose: str) -> LLMResponse:
        if self.crash_after is not None and len(self.calls) >= self.crash_after:
            raise SimulatedPowerCut()
        if self.fail_kinds:
            kind = self.fail_kinds.pop(0)
            if kind == "no_answer":
                raise _TransportNoAnswer("timeout")
            raise _TransportStatusError(kind, f"fake {kind}")
        self.calls.append((purpose, request))
        data = input_json(request)
        answer = getattr(self, "_" + purpose.split("_strong")[0].split("_main")[0])(data, request)
        return LLMResponse(text=json.dumps(answer), usage={"input_tokens": 1000, "output_tokens": 400},
                           stop_reason="end_turn", model=request["model"])

    # ---- half-price batch mode: answers after `batch_polls` checks
    batch_polls = 2

    def submit_batch(self, request: dict, custom_id: str) -> str:
        if self.crash_after is not None and len(self.calls) >= self.crash_after:
            raise SimulatedPowerCut()
        self.batches = getattr(self, "batches", {})
        bid = f"msgbatch_{len(self.batches) + 1}"
        self.batches[bid] = {"request": request, "polls": 0, "purpose": self._purpose_of(request)}
        return bid

    def poll_batch(self, batch_id: str, custom_id: str):
        b = self.batches[batch_id]
        b["polls"] += 1
        if b["polls"] < self.batch_polls:
            return None
        return "succeeded", self(b["request"], b["purpose"])

    @staticmethod
    def _purpose_of(request: dict) -> str:
        sysmsg = request["system"][0]["text"]
        for key, purpose in (("judge how well Amazon search terms", "judge_relevance"),
                             ("Group Amazon search terms", "cluster_intents"),
                             ("You are fixing one draft", "repair_listing_main"),
                             ("You write Amazon product listings", "write_listings"),
                             ("careful reviewer", "review_listings"), ("seed search terms", "propose_seeds"),
                             ("Reply with the word ok", "doctor_ping"), ("product card", "extract_card")):
            if key in sysmsg:
                return purpose
        return "doctor_ping"

    def count(self, purpose_prefix: str) -> int:
        return sum(1 for p, _ in self.calls if p.startswith(purpose_prefix))

    # ------------------------------------------------------------------
    def _doctor_ping(self, data, request):
        return {"answer": "ok"}

    def _extract_card(self, data, request):
        return {
            "what_it_is": "insulated stainless steel water bottle",
            "category": "Sports water bottles",
            "key_features": ["keeps drinks cold for 24 hours", "leak-proof lid", "fits most car cup holders"],
            "material": "18/8 stainless steel",
            "size_or_capacity": "750 ml",
            "colour_or_variants": ["black", "sage green"],
            "pack_count": "1",
            "whats_in_the_box": ["bottle", "sport lid"],
            "who_it_is_for": ["hikers", "commuters"],
            "used_for": ["hiking", "gym"],
            "used_where": ["office", "car"],
            "season_or_occasion": ["summer"],
            "works_with": [],
            "claims": ["BPA free"],
            "unclear": [],
        }

    def _propose_seeds(self, data, request):
        return {"seeds": [{"term": "insulated water bottle", "why": "product type"},
                          {"term": "steel water bottle", "why": "material"},
                          {"term": "hiking water bottle", "why": "use"}]}

    def _judge_relevance(self, data, request):
        items = []
        for t in data["terms"]:
            term = t["term"].lower()
            brand = ""
            if "hydroflask" in term:
                brand, label = "Hydroflask", "close"
            elif "glass" in term or "plastic" in term:
                label = "wrong_attribute"
            elif "bottle" in term:
                label = "exact"
            elif "flask" in term or "tumbler" in term:
                label = "close"
            else:
                label = "unrelated"
            items.append({"id": t["id"], "label": label, "brand": brand})
        return {"items": items}

    def _second_opinion(self, data, request):
        return self._judge_relevance(data, request)

    def _cluster_intents(self, data, request):
        ids = [t["id"] for t in data["terms"]]
        uses = [t["id"] for t in data["terms"] if any(w in t["term"] for w in ("hiking", "gym", "kids", "car"))]
        rest = [i for i in ids if i not in uses]
        groups = [{"name": "product type", "relation": "product_type", "ids": rest}]
        if uses:
            groups.append({"name": "uses", "relation": "used_for", "ids": uses})
        return {"groups": groups}

    def _variant(self, label: str, title: str) -> dict:
        return {
            "label": label,
            "title": title,
            "item_highlights": "Leak-proof lid, fits car cup holders, sage green or black",
            "bullets": [
                "COLD FOR HOURS: keeps drinks cold for 24 hours on hikes and at the gym",
                "LEAK-PROOF LID: the sport lid seals tight so bags stay dry",
                "FITS CUP HOLDERS: slim shape fits most car cup holders",
                "STAINLESS STEEL: made from 18/8 stainless steel",
                "IN THE BOX: one 750 ml bottle with sport lid",
            ],
            "description": "An insulated stainless steel water bottle for hikers and commuters.",
            "keywords_used": ["insulated water bottle"],
            "notes": f"variant {label}",
        }

    def _write_listings(self, data, request):
        b = self.brand
        return {"variants": [
            self._variant("A", f"{b} Insulated Water Bottle 750 ml Stainless Steel Leak-Proof Hiking"),
            self._variant("B", f"{b} Stainless Steel Water Bottle 750 ml, Insulated, Leak-Proof Lid"),
            # Breaks rules on purpose: promo word and over 75 characters -> must be repaired
            self._variant("C", f"{b} Best Insulated Water Bottle for Hiking Gym Office Car Commuters Summer Black Green"),
        ]}

    def _repair_listing(self, data, request):
        draft = dict(data["DRAFT"])
        draft["title"] = f"{self.brand} Insulated Water Bottle for Hiking, 750 ml Stainless Steel"
        return draft

    def _review_listings(self, data, request):
        return {"variants": [{"label": v["label"], "unsupported_statements": [], "readability_1_to_10": 8,
                              "keyword_stuffing": False, "issues": []} for v in data["VARIANTS"]],
                "recommended": "B", "reason": "Most natural to read."}


class SimulatedPowerCut(BaseException):
    """Stands in for the PC switching off in the middle of a call."""
