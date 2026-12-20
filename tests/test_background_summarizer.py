"""DLQ-04: the hourly summarizer must not block the event loop or trip over live edits."""

import asyncio
import json
import threading
import time

import pytest


def long_conversation(count=24):
    return {
        "messages": [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"}
            for i in range(count)
        ]
    }


@pytest.mark.asyncio
async def test_summary_pass_keeps_the_event_loop_responsive(router_factory, monkeypatch):
    router, _, _ = router_factory()
    router.CONVERSATIONS.clear()
    router.CONVERSATIONS["slow"] = long_conversation()

    def slow_summary(older):
        time.sleep(0.6)  # a node that takes its time, as a real summary call can for 10 s
        return "summary"

    monkeypatch.setattr(router, "generate_conversation_summary", slow_summary)

    ticks = []

    async def heartbeat():
        start = time.monotonic()
        while time.monotonic() - start < 0.5:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)

    await asyncio.gather(router.summarize_stale_conversations(), heartbeat())

    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    assert len(ticks) > 10 and max(gaps) < 0.3, "the summary call blocked the event loop"
    assert router.CONVERSATIONS["slow"]["summary"] == "summary"
    saved = json.loads(router.DATA_FILE.read_text())
    assert saved["slow"]["summary"] == "summary"


@pytest.mark.asyncio
async def test_summary_pass_tolerates_conversations_changing_during_the_pass(router_factory, monkeypatch):
    router, _, _ = router_factory()
    router.CONVERSATIONS.clear()
    router.CONVERSATIONS["a"] = long_conversation()
    router.CONVERSATIONS["b"] = long_conversation()
    started = threading.Event()

    def summary_that_races(older):
        started.set()
        time.sleep(0.2)
        return "summary"

    monkeypatch.setattr(router, "generate_conversation_summary", summary_that_races)

    async def edit_while_summarizing():
        while not started.is_set():
            await asyncio.sleep(0.01)
        del router.CONVERSATIONS["b"]  # cleared by the user mid pass
        router.CONVERSATIONS["c"] = {"messages": []}  # a new chat mid pass

    await asyncio.gather(router.summarize_stale_conversations(), edit_while_summarizing())

    assert "b" not in router.CONVERSATIONS, "a cleared conversation came back"
    assert router.CONVERSATIONS["a"]["summary"] == "summary"
    assert "summary" not in router.CONVERSATIONS["c"]


@pytest.mark.asyncio
async def test_summary_pass_skips_short_conversations_and_writes_nothing(router_factory, monkeypatch):
    router, _, _ = router_factory()
    router.CONVERSATIONS.clear()
    router.CONVERSATIONS["short"] = long_conversation(4)
    calls = []
    monkeypatch.setattr(router, "generate_conversation_summary", lambda older: calls.append(older) or "x")

    await router.summarize_stale_conversations()

    assert calls == []
    assert not router.DATA_FILE.exists()
