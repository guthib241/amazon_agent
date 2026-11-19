"""AI model client with a hard spending cap.

Rules built in:
- Only Haiku, Sonnet and Opus models (config.check_model_allowed). Fable and Mythos are refused.
- Before every call the worst-case cost is reserved in the ledger. If total spending (or today's)
  would pass the limit, the call is not sent. The limit can never be set above $100.
- Every answer is saved in a disk cache. After a restart, a repeated call costs nothing.
- Retries are done here (one reservation per attempt), so a retried call is always counted.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .. import activity
from ..config import Settings, check_model_allowed
from ..fsutil import atomic_write_json, read_json, sha256_obj
from ..ledger import BudgetExceeded, Ledger
from ..logs import get_logger
from . import pricing
from .schema import SchemaError, check

log = get_logger("llm")

TIERS = ("fast", "main", "strong")


class LLMError(Exception):
    """Base class for AI model problems."""


class LLMUnavailable(LLMError):
    """No API key set (option B needs one in .env)."""


class LLMTemporaryError(LLMError):
    """Network trouble, rate limit or overload. Try again later."""


class LLMFatalError(LLMError):
    """The key was refused, credit ran out, or the request is invalid. Needs the seller."""


class LLMBadOutput(LLMError):
    """The answer was cut off, refused or not valid JSON."""


@dataclass
class LLMResponse:
    text: str
    usage: dict
    stop_reason: str
    model: str


class Transport(Protocol):
    def __call__(self, request: dict, purpose: str) -> LLMResponse: ...


class _TransportStatusError(Exception):
    """Raised by transports: the API answered with an error (no charge for the call)."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind            # temporary | fatal | out_of_credit | bad_request | format_unsupported | gone
        self.retry_after = retry_after


class _TransportNoAnswer(Exception):
    """No answer came back (timeout, connection lost). The call may or may not have been charged."""


# A gateway in front of the AI service gave up waiting (504; 524 is Cloudflare's "a timeout occurred"). The request
# had reached the AI service, which may still have answered it and charged for it, so these count like "no answer".
_GATEWAY_TIMEOUTS = (504, 524)


def _no_answer_from_gateway(exc) -> _TransportNoAnswer | None:
    status = getattr(exc, "status_code", 0) or 0
    if status in _GATEWAY_TIMEOUTS:
        msg = str(getattr(exc, "message", "") or exc)
        return _TransportNoAnswer(f"the connection timed out on the way (HTTP {status}): {msg}")
    return None


class AnthropicTransport:
    """Real calls through the official anthropic Python SDK. SDK retries are off; the client retries."""

    def __init__(self, api_key: str, timeout_s: float):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=timeout_s)

    def __call__(self, request: dict, purpose: str) -> LLMResponse:
        a = self._anthropic
        try:
            resp = self._client.messages.create(**request)
        except (a.APITimeoutError, a.APIConnectionError) as exc:
            raise _TransportNoAnswer(str(exc)) from exc
        except a.APIStatusError as exc:
            raise (_no_answer_from_gateway(exc) or _classify_status_error(a, exc)) from exc
        return _to_response(resp)

    # ---- half-price batch requests (Message Batches API)
    def submit_batch(self, request: dict, custom_id: str) -> str:
        a = self._anthropic
        try:
            batch = self._client.messages.batches.create(requests=[{"custom_id": custom_id, "params": request}])
        except (a.APITimeoutError, a.APIConnectionError) as exc:
            raise _TransportNoAnswer(str(exc)) from exc
        except a.APIStatusError as exc:
            raise (_no_answer_from_gateway(exc) or _classify_status_error(a, exc)) from exc
        return batch.id

    def poll_batch(self, batch_id: str, custom_id: str):
        """None while processing; otherwise (kind, LLMResponse | message)."""
        a = self._anthropic
        try:
            batch = self._client.messages.batches.retrieve(batch_id)
            if batch.processing_status != "ended":
                return None
            for item in self._client.messages.batches.results(batch_id):
                if item.custom_id != custom_id:
                    continue
                res = item.result
                if res.type == "succeeded":
                    return "succeeded", _to_response(res.message)
                return res.type, str(getattr(res, "error", "") or res.type)
            return "missing", "no result for this request"
        except (a.APITimeoutError, a.APIConnectionError) as exc:
            raise _TransportNoAnswer(str(exc)) from exc
        except a.APIStatusError as exc:
            if getattr(exc, "status_code", 0) in (404, 410):
                # The batch doesn't exist any more (expired or deleted): it can never be collected.
                raise _TransportStatusError("gone", str(getattr(exc, "message", "") or exc)) from exc
            raise _classify_status_error(a, exc) from exc


def _to_response(resp) -> LLMResponse:
    text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
    usage = resp.usage.model_dump() if hasattr(resp.usage, "model_dump") else dict(resp.usage)
    return LLMResponse(text=text, usage=usage, stop_reason=str(resp.stop_reason), model=str(resp.model))


def _classify_status_error(a, exc) -> _TransportStatusError:
    msg = str(getattr(exc, "message", "") or exc)
    status = getattr(exc, "status_code", 0) or 0
    retry_after = None
    try:
        ra = exc.response.headers.get("retry-after")
        retry_after = float(ra) if ra else None
    except Exception:
        retry_after = None
    low = msg.lower()
    if "credit balance" in low or "spend limit" in low or status == 402:
        return _TransportStatusError("out_of_credit", msg)
    if status in (401, 403):
        return _TransportStatusError("fatal", msg)
    if status in (408, 409, 429) or status >= 500:
        # Every 5xx is a passing server or gateway problem (e.g. Cloudflare's 520-524), not a bad request.
        return _TransportStatusError("temporary", msg, retry_after)
    if status == 400 and ("output_config" in low or "json_schema" in low or "format" in low or "schema" in low):
        return _TransportStatusError("format_unsupported", msg)
    return _TransportStatusError("bad_request", msg)


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def parse_json_text(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = _JSON_BLOCK.search(text)
        if not m:
            raise
        return json.loads(m.group(0))


class LLM:
    def __init__(
        self,
        settings: Settings,
        ledger: Ledger,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.settings = settings
        self.ledger = ledger
        self._transport = transport
        self._sleep = sleep
        self._structured_ok: dict[str, bool] = {}
        self._warned_80 = False
        self.blocked_reason = ""   # set after a fatal error (bad key, no credit): no more calls this run
        self.use_batch = False     # half-price batch requests (set by the runner for overnight runs)
        self._batch_ok = True
        self.batch_poll_s = 20.0
        self.cache_dir = Path(settings.cache_dir) / "llm"
        for m in (settings.model_fast, settings.model_main, settings.model_strong):
            if m:
                check_model_allowed(m)
                pricing.price_for(m, 0)  # refuse models with no known price

    @property
    def available(self) -> bool:
        return self._transport is not None or self.settings.llm_enabled

    def _get_transport(self) -> Transport:
        if self._transport is None:
            if not self.settings.llm_enabled:
                raise LLMUnavailable("No AI model key: add your Anthropic API key in Settings.")
            self._transport = AnthropicTransport(self.settings.api_key, self.settings.request_timeout_s)
        return self._transport

    def model_for(self, tier: str) -> str:
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier!r}")
        if tier == "fast":
            return self.settings.model_fast
        if tier == "strong" and self.settings.model_strong:
            return self.settings.model_strong
        return self.settings.model_main

    def has_strong(self) -> bool:
        return bool(self.settings.model_strong)

    # ------------------------------------------------------------------
    def json(
        self,
        *,
        tier: str,
        purpose: str,
        system: str,
        user: str,
        schema: dict,
        max_tokens: int = 8000,
        effort: str = "low",
        product: str | None = None,
        step: str | None = None,
    ) -> dict:
        """Ask for a JSON answer that matches `schema`. Cached; budget-guarded; retried."""
        if self.blocked_reason:
            raise LLMFatalError(self.blocked_reason)
        model = check_model_allowed(self.model_for(tier))
        last_error: Exception | None = None
        for parse_try in range(2):
            key_material = {
                "v": 1, "model": model, "system": system, "user": user, "schema": schema,
                "max_tokens": max_tokens, "effort": effort, "parse_try": parse_try,
            }
            cache_key = sha256_obj(key_material)
            cached = self._cache_get(cache_key)
            if cached is not None:
                try:
                    data = parse_json_text(cached["text"])
                    check(data, schema)
                    self.ledger.record_cache_hit(model=model, product=product, step=step, purpose=purpose, cache_key=cache_key)
                    activity.current().emit("ai_done", f"Used a saved answer to {activity.purpose_text(purpose)} (no cost)",
                                            cost_usd=0.0)
                    return data
                except (json.JSONDecodeError, SchemaError) as exc:
                    last_error = exc
                    continue
            resp = self._call_with_retries(
                model=model, system=system, user=user, schema=schema, max_tokens=max_tokens,
                effort=effort, purpose=purpose, product=product, step=step, cache_key=cache_key,
            )
            if resp.stop_reason == "max_tokens":
                raise LLMBadOutput(f"{purpose}: answer was cut off (max_tokens={max_tokens}).")
            if resp.stop_reason == "refusal":
                raise LLMBadOutput(f"{purpose}: the model declined to answer.")
            self._cache_put(cache_key, model, purpose, resp)
            try:
                data = parse_json_text(resp.text)
                check(data, schema)
                return data
            except (json.JSONDecodeError, SchemaError) as exc:
                log.warning("%s: answer did not match the expected format (%s); asking once more", purpose, exc)
                last_error = exc
        raise LLMBadOutput(f"{purpose}: no valid JSON after 2 tries ({last_error}).")

    # ------------------------------------------------------------------
    def _build_request(self, model, system, user, schema, max_tokens, effort, structured: bool) -> dict:
        if not structured:
            user = (
                user
                + "\n\nReply with one JSON object only, no other text. It must match this JSON schema:\n"
                + json.dumps(schema, ensure_ascii=False)
            )
        request = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
        }
        output_config: dict = {"effort": effort}
        if structured:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        request["output_config"] = output_config
        return request

    def _call_with_retries(self, *, model, system, user, schema, max_tokens, effort, purpose, product, step, cache_key) -> LLMResponse:
        transport = self._get_transport()
        # A half-price request sent earlier (e.g. overnight) for this same call is always collected, whatever
        # mode this run is in: sending it again normally would pay for it twice.
        sent_earlier = self._pending_path(cache_key).exists() and hasattr(transport, "poll_batch")
        if sent_earlier or (self.use_batch and self._batch_ok and hasattr(transport, "submit_batch")):
            resp = self._call_batch(transport=transport, model=model, system=system, user=user, schema=schema,
                                    max_tokens=max_tokens, effort=effort, purpose=purpose, product=product,
                                    step=step, cache_key=cache_key)
            if resp is not None:
                return resp
        delays = [5, 30, 120]
        attempt = 0
        while True:
            structured = self._structured_ok.get(model, True)
            request = self._build_request(model, system, user, schema, max_tokens, effort, structured)
            prompt_est = pricing.estimate_prompt_tokens(system, request["messages"][0]["content"], json.dumps(schema))
            worst = pricing.worst_case_cost(model, prompt_est, max_tokens)
            call_id = self.ledger.reserve_llm(
                model=model, worst_usd=worst,
                budget_total=self.settings.budget_total_usd, budget_daily=self.settings.budget_daily_usd,
                product=product, step=step, purpose=purpose, cache_key=cache_key,
            )
            act = activity.current()
            act.emit("ai_start", f"Asked {activity.model_name(model)} to {activity.purpose_text(purpose)}",
                     detail=f"{model}; at most ${worst:.4f} for this call")
            started = time.monotonic()
            try:
                resp = transport(request, purpose)
            except _TransportNoAnswer as exc:
                self.ledger.settle_llm(call_id, status="unknown_charge", cost_usd=worst, note=f"no answer: {exc}")
                err: Exception = LLMTemporaryError(f"{purpose}: no answer from the AI service ({exc}).")
                retry_after = None
            except _TransportStatusError as exc:
                self.ledger.settle_llm(call_id, status="failed_no_charge", cost_usd=0.0, note=f"{exc.kind}: {exc}")
                if exc.kind == "format_unsupported" and structured:
                    log.warning("%s: structured output not accepted for %s; using plain JSON instructions", purpose, model)
                    self._structured_ok[model] = False
                    continue
                if exc.kind == "out_of_credit":
                    self.blocked_reason = f"AI account is out of credit or at its spend limit: {exc}"
                    act.error("Your Anthropic account is out of credit or at its spend limit.", str(exc))
                    raise LLMFatalError(self.blocked_reason) from exc
                if exc.kind == "fatal":
                    self.blocked_reason = f"AI key refused (check the API key in Settings): {exc}"
                    act.error("The AI service refused the API key. Check it in Settings.", str(exc))
                    raise LLMFatalError(self.blocked_reason) from exc
                if exc.kind in ("bad_request", "format_unsupported"):
                    raise LLMFatalError(f"{purpose}: request rejected: {exc}") from exc
                err = LLMTemporaryError(f"{purpose}: AI service busy ({exc}).")
                retry_after = exc.retry_after
            else:
                cost = pricing.actual_cost(model, resp.usage)
                self.ledger.settle_llm(call_id, status="done", cost_usd=cost, usage=resp.usage)
                u = resp.usage
                act.emit("ai_done", f"{activity.model_name(model)} answered in {time.monotonic() - started:.1f} s",
                         detail=f"{int(u.get('input_tokens') or 0) + int(u.get('cache_read_input_tokens') or 0) + int(u.get('cache_creation_input_tokens') or 0):,} tokens in, "
                                f"{int(u.get('output_tokens') or 0):,} out",
                         cost_usd=cost)
                log.info("AI call %s model=%s cost=$%.5f in=%s out=%s", purpose, model, cost,
                         resp.usage.get("input_tokens"), resp.usage.get("output_tokens"))
                self._maybe_warn_budget()
                return resp
            if attempt >= len(delays):
                act.error("Could not reach the AI service after several tries. The next run will try again.", str(err))
                raise err
            wait = max(delays[attempt], retry_after or 0)
            attempt += 1
            act.warn(f"Can't reach the AI service right now. Trying again in {int(wait)} s "
                     f"(try {attempt + 1} of {len(delays) + 1})", str(err))
            log.warning("%s; retry %d in %ss", err, attempt, wait)
            self._sleep(wait)

    def _call_batch(self, *, transport, model, system, user, schema, max_tokens, effort, purpose, product, step,
                    cache_key) -> LLMResponse | None:
        """Half price, slower. The request id is saved before waiting, so after a restart the same answer is
        collected instead of paying twice. Returns None to fall back to a normal request.
        A new half-price request is sent only when this run uses half-price mode (use_batch). A request sent
        earlier is always collected; outside half-price mode it is checked once, without a long wait."""
        act = activity.current()
        pend_path = self._pending_path(cache_key)
        custom_id = cache_key[:64]
        pend = read_json(pend_path, None)
        wait = self.use_batch
        if pend is None:
            if not (self.use_batch and self._batch_ok and hasattr(transport, "submit_batch")):
                return None
            structured = self._structured_ok.get(model, True)
            request = self._build_request(model, system, user, schema, max_tokens, effort, structured)
            prompt_est = pricing.estimate_prompt_tokens(system, request["messages"][0]["content"], json.dumps(schema))
            worst = pricing.worst_case_cost(model, prompt_est, max_tokens) * pricing.BATCH_DISCOUNT
            call_id = self.ledger.reserve_llm(
                model=model, worst_usd=worst, budget_total=self.settings.budget_total_usd,
                budget_daily=self.settings.budget_daily_usd, product=product, step=step,
                purpose=purpose, cache_key=cache_key)
            try:
                batch_id = transport.submit_batch(request, custom_id)
            except _TransportNoAnswer as exc:
                self.ledger.settle_llm(call_id, status="unknown_charge", cost_usd=worst, note=f"batch submit: {exc}")
                raise LLMTemporaryError(f"{purpose}: couldn't reach the AI service ({exc}).") from exc
            except _TransportStatusError as exc:
                self.ledger.settle_llm(call_id, status="failed_no_charge", note=f"batch {exc.kind}: {exc}")
                if exc.kind in ("fatal", "out_of_credit"):
                    self.blocked_reason = f"AI service refused the request: {exc}"
                    raise LLMFatalError(self.blocked_reason) from exc
                if exc.kind == "temporary":
                    raise LLMTemporaryError(f"{purpose}: AI service busy ({exc}).") from exc
                self._batch_ok = False
                act.warn("Half-price mode isn't available for this request, so it was sent normally", str(exc))
                return None
            pend = {"batch_id": batch_id, "call_id": call_id, "model": model, "worst": worst}
            atomic_write_json(pend_path, pend)
            act.emit("ai_start", f"Sent {activity.model_name(model)} a half-price request to "
                                 f"{activity.purpose_text(purpose)}",
                     detail="Half-price answers can take from minutes to hours. Progress is saved.")
        else:
            act.info(f"Checking on a half-price request sent earlier ({activity.purpose_text(purpose)})")
        deadline = time.monotonic() + (60 * self.settings.batch_max_wait_min if wait else 0)
        while True:
            try:
                res = transport.poll_batch(pend["batch_id"], custom_id)
            except _TransportNoAnswer:
                res = None
            except _TransportStatusError as exc:
                if exc.kind in ("fatal", "out_of_credit"):
                    raise LLMFatalError(f"AI service refused the request: {exc}") from exc
                if exc.kind == "gone":
                    # The request doesn't exist any more (it expired or was deleted). We can't know whether
                    # it was charged, so its worst case stays counted. Any other error (a passing server or
                    # gateway problem) is not a reason to give up: the request may still be answered and billed.
                    self.ledger.settle_llm(pend["call_id"], status="unknown_charge",
                                           cost_usd=float(pend.get("worst") or 0.0),
                                           note=f"batch can't be checked any more ({exc.kind}): {exc}")
                    pend_path.unlink(missing_ok=True)
                    act.warn("A half-price request sent earlier can't be checked any more, so it was sent normally. "
                             "Its highest possible cost stays counted in your AI spending.", str(exc))
                    return None
                res = None
            if res is None:
                if time.monotonic() >= deadline:
                    if not wait:
                        raise LLMTemporaryError(
                            f"{purpose}: waiting for the half-price answer sent earlier (still being processed). "
                            "The next run collects it at no extra cost.")
                    raise LLMTemporaryError(f"{purpose}: the half-price request is still being processed. "
                                            "The next run collects the answer at no extra cost.")
                self._sleep(self.batch_poll_s)
                continue
            kind, payload = res
            if kind == "succeeded":
                cost = pricing.actual_cost(model, payload.usage) * pricing.BATCH_DISCOUNT
                self.ledger.settle_llm(pend["call_id"], status="done", cost_usd=cost, usage=payload.usage,
                                       note="batch (half price)")
                pend_path.unlink(missing_ok=True)
                act.emit("ai_done", f"{activity.model_name(model)} answered the half-price request",
                         detail=f"{int(payload.usage.get('output_tokens') or 0):,} tokens out", cost_usd=cost)
                self._maybe_warn_budget()
                return payload
            self.ledger.settle_llm(pend["call_id"], status="failed_no_charge", note=f"batch {kind}: {payload}")
            pend_path.unlink(missing_ok=True)
            act.warn(f"A half-price request ended without an answer ({kind}), so it was sent normally", str(payload))
            return None

    def _pending_path(self, cache_key: str) -> Path:
        return self.cache_dir / "pending" / f"{cache_key}.json"

    def _maybe_warn_budget(self) -> None:
        spent = self.ledger.committed_total()
        if not self._warned_80 and spent >= 0.8 * self.settings.budget_total_usd:
            self._warned_80 = True
            msg = f"AI spending is ${spent:.2f} of the ${self.settings.budget_total_usd:.2f} limit (80%+)."
            log.warning(msg)
            self.ledger.event("budget_warning", msg)

    # ------------------------------------------------------------------
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / key[:2] / f"{key}.json"

    def _cache_get(self, key: str) -> dict | None:
        try:
            return read_json(self._cache_path(key))
        except (OSError, json.JSONDecodeError):
            return None

    def _cache_put(self, key: str, model: str, purpose: str, resp: LLMResponse) -> None:
        atomic_write_json(
            self._cache_path(key),
            {"model": model, "purpose": purpose, "text": resp.text, "usage": resp.usage, "stop_reason": resp.stop_reason},
        )


__all__ = [
    "LLM", "LLMResponse", "LLMError", "LLMUnavailable", "LLMTemporaryError", "LLMFatalError", "LLMBadOutput",
    "BudgetExceeded", "AnthropicTransport", "parse_json_text",
]
