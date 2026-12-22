"""DLQ-21: streamed failures count toward model health, and every ending feeds the model scorecard.

DLQ-34: a reply the node ends without its final line is a failure of its own kind, ``ended_early``.
"""

import sqlite3

import httpx
import respx

from conftest import TEST_NODE_URL
from davellm_scorecard import record_outcome, scorecard
from test_api_contracts import AUTH, MODEL_ID, chat_body, mock_inventory
from test_stream_persistence import line


def ndjson(*lines):
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=b"".join(lines))


def test_scorecard_rates_failures_and_averages_completed_replies_only(tmp_path):
    db = tmp_path / "performance.db"
    assert record_outcome(db, model_id="a", node_id="n", outcome="ok", latency_ms=1000, stats={"ttft_s": 0.5, "gen_tps": 40.0})
    assert record_outcome(db, model_id="a", node_id="n", outcome="ok", latency_ms=3000, stats={"ttft_s": 1.5, "gen_tps": 20.0})
    assert record_outcome(db, model_id="a", node_id="n", outcome="timeout", latency_ms=600000)
    assert record_outcome(db, model_id="b", node_id="n", outcome="connect_error")
    assert not record_outcome(db, model_id="b", node_id="n", outcome="stopped")
    rows = {row["model"]: row for row in scorecard(db)}
    assert rows["a"]["replies"] == 3 and rows["a"]["failures"] == 1 and rows["a"]["error_rate"] == 0.333
    assert rows["a"]["ttft_ms"] == 1000 and rows["a"]["gen_tps"] == 30.0 and rows["a"]["latency_ms"] == 2000
    assert rows["b"] == {**rows["b"], "replies": 1, "failures": 1, "error_rate": 1.0, "ttft_ms": None, "gen_tps": None}
    assert [row["model"] for row in scorecard(db)] == ["a", "b"]


def test_scorecard_never_raises_on_a_bad_database(tmp_path):
    bad = tmp_path / "missing" / "performance.db"
    assert record_outcome(bad, model_id="a", node_id="n", outcome="ok") is False
    assert scorecard(bad) == []


def test_old_rows_leave_the_window(tmp_path):
    db = tmp_path / "performance.db"
    record_outcome(db, model_id="a", node_id="n", outcome="ok")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE reply_outcomes SET created_at = datetime('now', '-30 days')")
    assert scorecard(db, days=7) == []


def test_stream_failures_count_toward_model_health_and_the_scorecard(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        route = mock.post(f"{TEST_NODE_URL}/api/chat")
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=httpx.Response(200, json={"models": []}))
        for kind, failure in (("timeout", httpx.ReadTimeout("slow")), ("connect_error", httpx.ConnectError("refused"))):
            route.mock(side_effect=failure)
            client.post("/chat/stream", headers=AUTH, json=chat_body(f"s-{kind}"))
        route.mock(side_effect=None, return_value=httpx.Response(503, text="busy"))
        client.post("/chat/stream", headers=AUTH, json=chat_body("s-503"))
        route.mock(return_value=ndjson(line("Hi"), line("", done=True)))
        assert client.post("/chat/stream", headers=AUTH, json=chat_body("s-ok")).status_code == 200
    assert router.MODEL_HEALTH[MODEL_ID] == {"failures": 3, "last_error": "http_error"}
    card = client.get("/monitoring/models", headers=AUTH).json()
    assert card["days"] == 7
    [row] = card["models"]
    assert row["model"] == MODEL_ID and row["replies"] == 4 and row["failures"] == 3 and row["error_rate"] == 0.75
    assert client.get("/monitoring/models").status_code in (401, 403)


def test_plain_chat_records_its_outcomes(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        route = mock.post(f"{TEST_NODE_URL}/api/chat")
        route.mock(return_value=httpx.Response(200, json={"model": MODEL_ID, "message": {"role": "assistant", "content": "ok"}, "done": True, "eval_count": 10, "eval_duration": 500_000_000}))
        assert client.post("/chat", headers=AUTH, json=chat_body("c-ok")).status_code == 200
        route.mock(side_effect=httpx.ConnectError("refused"))
        assert client.post("/chat", headers=AUTH, json=chat_body("c-down")).status_code == 503
    [row] = scorecard(router.PERFORMANCE_DB)
    assert row["replies"] == 2 and row["failures"] == 1 and row["gen_tps"] == 20.0


def test_a_reply_the_node_ends_early_is_its_own_kind_of_failure(router_factory, tmp_path):
    assert record_outcome(tmp_path / "performance.db", model_id="a", node_id="n", outcome="ended_early", latency_ms=1200)
    [row] = scorecard(tmp_path / "performance.db")
    assert row["replies"] == 1 and row["failures"] == 1

    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        route = mock.post(f"{TEST_NODE_URL}/api/chat")
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=httpx.Response(200, json={"models": []}))
        route.mock(return_value=ndjson(line("Half an answer")))  # no final line
        assert client.post("/chat/stream", headers=AUTH, json=chat_body("s-cut")).status_code == 200
        route.mock(return_value=ndjson(line("Hi"), line("", done=True)))
        assert client.post("/chat/stream", headers=AUTH, json=chat_body("s-ok")).status_code == 200
    assert router.MODEL_HEALTH[MODEL_ID] == {"failures": 1, "last_error": "ended_early"}
    with sqlite3.connect(router.PERFORMANCE_DB) as conn:
        outcomes = conn.execute("SELECT outcome, ttft_ms, gen_tps FROM reply_outcomes ORDER BY id").fetchall()
    assert [kind for kind, _, _ in outcomes] == ["ended_early", "ok"]
    assert outcomes[0][1:] == (None, None)  # timings come from completed replies only
    [row] = client.get("/monitoring/models", headers=AUTH).json()["models"]
    assert row["model"] == MODEL_ID and row["replies"] == 2 and row["failures"] == 1 and row["error_rate"] == 0.5
