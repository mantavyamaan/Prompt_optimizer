"""The model adapter: who goes first, what a time limit does, and whose fault a failure is."""
import asyncio

import httpx
import pytest

from optimizer import backends
from optimizer.backends import HTTPBackend, ModelUnavailable
from optimizer.runner import find_completed_run, load_cases, load_prompt, open_manifest, per_case_scores, run_benchmark


class Scripted(HTTPBackend):
    """HTTPBackend without the network: answers come from a function."""

    def __init__(self, answer):
        super().__init__("http://model.test", "scripted")
        self.answer, self.sent = answer, 0

    async def _do_post(self, prompt, gen_params):
        self.sent += 1
        return await self.answer(prompt, self.sent)


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda seconds, result=None: real(0 if seconds >= 1 else seconds, result))


def refused(status):
    request = httpx.Request("POST", "http://model.test")
    return httpx.HTTPStatusError("refused", request=request, response=httpx.Response(status, request=request))


def test_a_slow_background_request_is_stopped_at_the_time_limit(monkeypatch):
    monkeypatch.setattr(backends, "ATTEMPT_TIMEOUT_SECONDS", 0.05)

    async def never(prompt, sent):
        await asyncio.Event().wait()

    backend = Scripted(never)
    with pytest.raises(TimeoutError):
        asyncio.run(asyncio.wait_for(backend.generate("p", {}, None, None), 5))
    assert backend.sent == backends.ATTEMPTS


def test_a_chat_message_goes_first_and_the_background_request_starts_again(monkeypatch):
    monkeypatch.setattr(backends, "ATTEMPT_TIMEOUT_SECONDS", 0.3)
    order = []

    async def answer(prompt, sent):
        await asyncio.sleep(0.2 if prompt == "background" else 0.4)
        order.append(prompt)
        return prompt

    async def main():
        backend, timing = Scripted(answer), {}
        background = asyncio.create_task(backend.generate("background", {}, None, None, timing=timing))
        await asyncio.sleep(0.05)
        assert await backend.generate("chat", {}, None, None, priority=1) == "chat"
        assert await background == "background"
        return backend, timing

    backend, timing = asyncio.run(main())
    assert order == ["chat", "background"]
    assert backend.sent == 3  # The interruption wasn't counted as a failed attempt.
    assert timing["ms"] < 300  # The model's own time, without the wait for the chat message.


def test_shutdown_stops_a_background_request():
    async def never(prompt, sent):
        await asyncio.Event().wait()

    async def main():
        backend = Scripted(never)
        task = asyncio.create_task(backend.generate("background", {}, None, None))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        assert not backend._background

    asyncio.run(main())


@pytest.mark.parametrize("status,tries,error", [
    (401, 1, ModelUnavailable), (404, 1, ModelUnavailable), (400, 1, httpx.HTTPStatusError),
    (429, backends.ATTEMPTS, ModelUnavailable), (503, backends.ATTEMPTS, ModelUnavailable),
])
def test_only_failures_that_can_pass_are_tried_again(status, tries, error):
    async def fail(prompt, sent):
        raise refused(status)

    backend = Scripted(fail)
    with pytest.raises(error):
        asyncio.run(backend.generate("p", {}, None, None, priority=1))
    assert backend.sent == tries


def test_the_address_may_end_in_v1():
    assert HTTPBackend("https://api.test/v1/", "m").base_url == "https://api.test"
    assert HTTPBackend("https://api.test", "m").base_url == "https://api.test"


def test_an_outage_is_not_a_bad_score(champion_of):
    champion = load_prompt(champion_of("extraction"))
    cases = load_cases("extraction", "holdout")

    async def breaks_down(prompt, sent):
        if sent > 10:
            raise httpx.ConnectError("connection refused")
        return "{}"

    backend = Scripted(breaks_down)
    manifest = open_manifest(backend.model_tag, "extraction", "holdout")
    with pytest.raises(ModelUnavailable):
        asyncio.run(run_benchmark(backend, manifest.run_id, champion, cases))
    assert len(per_case_scores(manifest.run_id, champion.prompt_id)) == 10
    assert find_completed_run(champion.prompt_id, backend.model_tag, "extraction", "holdout") is None

    # Once the service is back, the same run only asks for what is missing.
    healthy = Scripted(lambda prompt, sent: asyncio.sleep(0, "{}"))
    asyncio.run(run_benchmark(healthy, manifest.run_id, champion, cases))
    assert healthy.sent == len(cases) - 10
    assert find_completed_run(champion.prompt_id, backend.model_tag, "extraction", "holdout") == manifest.run_id


def test_scores_from_older_scoring_code_are_not_reused(champion_of, monkeypatch):
    from optimizer import runner
    champion = load_prompt(champion_of("extraction"))
    cases = load_cases("extraction", "holdout")
    backend = Scripted(lambda prompt, sent: asyncio.sleep(0, "{}"))
    manifest = open_manifest(backend.model_tag, "extraction", "holdout")
    asyncio.run(run_benchmark(backend, manifest.run_id, champion, cases[:5]))
    assert find_completed_run(champion.prompt_id, backend.model_tag, "extraction", "holdout") is None
    asyncio.run(run_benchmark(backend, manifest.run_id, champion, cases))
    assert find_completed_run(champion.prompt_id, backend.model_tag, "extraction", "holdout") == manifest.run_id
    monkeypatch.setattr(runner, "scoring_sha", lambda: "changed")
    assert find_completed_run(champion.prompt_id, backend.model_tag, "extraction", "holdout") is None
