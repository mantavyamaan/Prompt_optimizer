from __future__ import annotations

import asyncio
import hashlib
import json
import time

import httpx

ATTEMPTS = 4
# Time limit for one background attempt. Waiting for a chat message doesn't count.
ATTEMPT_TIMEOUT_SECONDS = 90
# Asking again can't change these answers: bad request, bad key, unknown model, ...
_FINAL_STATUSES = {400, 401, 403, 404, 413, 422}
# These say something about the service or the key, not about the prompt that was sent.
_SERVICE_STATUSES = {401, 403, 404, 408, 429}


class ModelUnavailable(RuntimeError):
    """The model service failed. It says nothing about the prompt, so nothing is scored."""


def _status(exc: BaseException) -> int | None:
    return exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None


def _is_service_problem(exc: BaseException) -> bool:
    status = _status(exc)
    if status is not None:
        return status in _SERVICE_STATUSES or status >= 500
    if isinstance(exc, httpx.TimeoutException):
        return isinstance(exc, (httpx.ConnectTimeout, httpx.PoolTimeout))
    return isinstance(exc, httpx.TransportError)


class MockLLM:
    """Deterministic backend for exercising the optimizer without an API key.

    Every prompt solves about 72% of the cases, whatever its wording, so a harmless edit is
    never truly better. Only the planted winner of the self-test is (99%).
    """

    model_tag = "mock-v1"

    def __init__(self, skill_overrides: dict[str, float] | None = None) -> None:
        self.skill_overrides = skill_overrides or {}

    async def generate(
        self, prompt: str, case_input: dict, expected: dict | None, gen_params,
        priority: int = 0, timing: dict | None = None,
    ) -> str:
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        skill = self.skill_overrides.get(digest[:16], 0.55 + (int(digest[:8], 16) % 35) / 100)
        if "PLANTED_WINNER" in prompt:
            skill = 0.99
        case_hash = hashlib.sha256(json.dumps(case_input, sort_keys=True).encode()).hexdigest()
        roll = ((int(case_hash[:8], 16) ^ int(digest[8:16], 16)) % 1000) / 1000
        await asyncio.sleep(0.001)
        if expected and "json" in expected and roll < skill:
            return json.dumps(expected["json"], sort_keys=True)
        if expected is None:
            return json.dumps({
                "mode": "demo",
                "input": case_input.get("text", ""),
                "message": "Connect an OpenAI-compatible provider to enable live model responses.",
            }, indent=2)
        return '{"error":"malformed"}'  # valid JSON without the requested keys, so it scores 0


class HTTPBackend:
    """OpenAI-compatible endpoint adapter (Ollama, vLLM, llama.cpp, etc.).

    A chat message (priority=1) goes first: it stops the background requests of the same
    backend, and they start again once the message is answered.
    """

    def __init__(self, base_url: str, model: str, api_key: str = "x") -> None:
        # Many providers give their address with /v1 at the end, so accept both forms.
        self.base_url = base_url.rstrip("/").removesuffix("/v1")
        self.model_tag = model
        self._ui_lock = asyncio.Lock()
        self._background: set[asyncio.Task] = set()
        self._client = httpx.AsyncClient(
            timeout=600.0,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    async def _do_post(self, prompt: str, gen_params) -> str:
        response = await self._client.post(
            f"{self.base_url}/v1/chat/completions",
            json={
                "model": self.model_tag,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": gen_params.temperature,
                "seed": gen_params.seed,
                "max_tokens": gen_params.max_tokens,
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"] or ""

    async def generate(
        self,
        prompt: str,
        case_input: dict,
        expected: dict | None,
        gen_params,
        priority: int = 0,
        timing: dict | None = None,
    ) -> str:
        """timing["ms"] receives the model's own time, without waiting, retries or interruptions."""
        timing = {} if timing is None else timing
        send = self._send_now if priority == 1 else self._send_in_background
        failures = 0
        while True:
            try:
                return await send(prompt, gen_params, timing)
            except Exception as exc:
                failures += 1
                if failures >= ATTEMPTS or _status(exc) in _FINAL_STATUSES:
                    if _is_service_problem(exc):
                        raise ModelUnavailable(f"{type(exc).__name__}: {exc}") from exc
                    raise
            await asyncio.sleep(2 ** (failures - 1))

    async def _send_now(self, prompt: str, gen_params, timing: dict) -> str:
        async with self._ui_lock:
            for request in list(self._background):
                request.cancel()
            started = time.perf_counter()
            output = await self._do_post(prompt, gen_params)
            timing["ms"] = int((time.perf_counter() - started) * 1000)
            return output

    async def _send_in_background(self, prompt: str, gen_params, timing: dict) -> str:
        while True:
            async with self._ui_lock:
                pass  # Wait until no chat message is being answered.
            started = time.perf_counter()
            request = asyncio.create_task(self._do_post(prompt, gen_params))
            self._background.add(request)
            try:
                # wait() leaves the request alone when this task itself is cancelled (shutdown),
                # so a cancelled request below can only mean that a chat message came first.
                done, _ = await asyncio.wait({request}, timeout=ATTEMPT_TIMEOUT_SECONDS)
            finally:
                self._background.discard(request)
                if not request.done():
                    request.cancel()
            if not done:
                raise TimeoutError(f"no answer within {ATTEMPT_TIMEOUT_SECONDS} seconds")
            if request.cancelled():
                continue
            output = request.result()
            timing["ms"] = int((time.perf_counter() - started) * 1000)
            return output

    async def close(self) -> None:
        await self._client.aclose()
