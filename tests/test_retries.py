"""
Retries, waits and unusual responses, on the async and sync transports.

No test sleeps: ``waits`` replaces both sleep functions and records the durations.
"""

import asyncio
import http.server
import json
import threading

import httpx
import pytest
import respx

from tornado_sdk import TornadoClient
from tornado_sdk.exceptions import NotFoundError, RateLimitError, TornadoAPIError
from tornado_sdk.models import BatchJob, Job, JobStatus

BASE_URL = "https://api.tornadoapi.io"
CREATED = httpx.Response(201, json={"job_id": "j1"})


@pytest.fixture
def waits(monkeypatch):
    """Durations slept; time.monotonic() advances by the same amount."""
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr("tornado_sdk.client.asyncio.sleep", sleep)
    monkeypatch.setattr("tornado_sdk.client.time.sleep", slept.append)
    monkeypatch.setattr("tornado_sdk.client.time.monotonic", lambda: float(sum(slept)))
    return slept


@pytest.fixture(params=["async", "sync"])
def call(request):
    """Runs a client method by name through the async or the sync transport."""

    def run(name, *args, max_retries=3, **kwargs):
        client = TornadoClient(api_key="test-key", max_retries=max_retries)
        if request.param == "sync":
            return getattr(client, f"sync_{name}")(*args, **kwargs)
        return asyncio.run(getattr(client, name)(*args, **kwargs))

    return run


def keys(route):
    return [c.request.headers["x-idempotency-key"] for c in route.calls]


# --- Job creation is never doubled --------------------------------------------


@respx.mock
def test_lost_creation_reply_is_sent_again_with_the_same_key(call, waits):
    route = respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[
            httpx.ReadTimeout("lost"),
            httpx.Response(409, json={"error": "not yet available", "retry_after": 2}),
            httpx.Response(502, text="bad gateway"),
            CREATED,
        ]
    )
    assert call("create_job", "https://example.com/v") == "j1"
    assert len(set(keys(route))) == 1
    assert waits == [1, 2, 4]


@respx.mock
def test_refused_creation_gets_a_new_key(call, waits):
    # The API replays the answer of a key, a refusal included.
    route = respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(503, headers={"Retry-After": "5"}),
            CREATED,
        ]
    )
    assert call("create_job", "https://example.com/v") == "j1"
    assert len(set(keys(route))) == 3
    assert waits == [0, 5]


@respx.mock
def test_two_creations_use_two_keys(call, waits):
    route = respx.post(f"{BASE_URL}/jobs").mock(return_value=CREATED)
    call("create_job", "https://example.com/v")
    call("create_job", "https://example.com/v")
    assert len(set(keys(route))) == 2


@pytest.mark.parametrize(
    "path, name, argument",
    [
        ("/jobs/bulk", "create_bulk_jobs", ["https://example.com/v"]),
        ("/jobs/j1/retry", "retry_job", "j1"),
    ],
)
@pytest.mark.parametrize("lost", [httpx.ReadTimeout("lost"), httpx.Response(500)])
@respx.mock
def test_creation_without_key_is_not_sent_twice(call, waits, path, name, argument, lost):
    route = respx.post(f"{BASE_URL}{path}").mock(side_effect=[lost, CREATED])
    with pytest.raises(TornadoAPIError):
        call(name, argument)
    assert route.call_count == 1
    assert waits == []


@pytest.mark.parametrize(
    "refusal",
    [
        httpx.ConnectError("refused"),
        httpx.Response(429),
        httpx.Response(503, headers={"Retry-After": "1"}),
    ],
)
@respx.mock
def test_creation_that_never_started_is_sent_again(call, waits, refusal):
    respx.post(f"{BASE_URL}/jobs/bulk").mock(side_effect=[refusal, CREATED])
    assert call("create_bulk_jobs", ["https://example.com/v"]) == {"job_id": "j1"}
    assert waits == [1]


# --- Waits --------------------------------------------------------------------


@respx.mock
def test_last_attempt_raises_without_waiting(call, waits):
    respx.get(f"{BASE_URL}/usage").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "30"})
    )
    with pytest.raises(RateLimitError) as raised:
        call("get_usage", max_retries=1)
    assert raised.value.retry_after == 30
    assert waits == [30]


@pytest.mark.parametrize("field", ["retry_after", "retry_after_secs"])
@respx.mock
def test_long_wait_is_left_to_the_caller(call, waits, field):
    route = respx.post(f"{BASE_URL}/jobs").mock(
        return_value=httpx.Response(429, json={"error": "refused", field: 3000})
    )
    with pytest.raises(RateLimitError) as raised:
        call("create_job", "https://example.com/v")
    assert raised.value.retry_after == 3000
    assert route.call_count == 1
    assert waits == []


@respx.mock
def test_wait_for_job_stops_at_its_timeout(call, waits):
    respx.get(f"{BASE_URL}/jobs/j1").mock(
        return_value=httpx.Response(200, json={"id": "j1", "status": "Processing"})
    )
    with pytest.raises(TimeoutError):
        call("wait_for_job", "j1", poll_interval=2, timeout=5)
    assert waits == [2, 2, 1]


@respx.mock
def test_wait_for_job_without_a_limit_waits_for_the_end(call, waits):
    running = httpx.Response(200, json={"id": "j1", "status": "Processing"})
    done = httpx.Response(200, json={"id": "j1", "status": "Completed"})
    for timeout in (None, 0):
        respx.get(f"{BASE_URL}/jobs/j1").mock(side_effect=[running, done])
        assert call("wait_for_job", "j1", timeout=timeout).is_completed


# --- Final states -------------------------------------------------------------


@pytest.mark.parametrize(
    "status, final",
    [
        ("Pending", False),
        ("Processing", False),
        ("Completed", True),
        ("Failed", True),
        ("Warning", True),
        ("Skipped", True),
        ("Cancelled", True),
        ("CancelledByAdmin", True),
    ],
)
def test_every_api_status_is_known(status, final):
    job = Job.from_dict({"id": "j1", "status": status})
    assert job.status == JobStatus(status)
    assert job.is_terminal is final


@pytest.mark.parametrize(
    "fields, finished, percent",
    [
        ({"status": "processing", "completed_episodes": 1}, False, 25),
        ({"status": "finished", "completed_episodes": 3, "failed_episodes": 1}, True, 100),
        ({"status": "processing", "completed_episodes": 1, "skipped_episodes": 3}, True, 100),
        ({"status": "paused"}, False, 0),
    ],
)
def test_batch_end_and_progress(fields, finished, percent):
    batch = BatchJob.from_dict({"id": "b1", "total_episodes": 4, **fields})
    assert batch.is_finished is finished
    assert batch.progress_percent == percent


@respx.mock
def test_wait_for_batch_returns_a_partly_failed_batch(waits):
    respx.get(f"{BASE_URL}/batch/b1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "b1",
                "status": "finished",
                "total_episodes": 2,
                "completed_episodes": 1,
                "skipped_episodes": 1,
            },
        )
    )
    batch = asyncio.run(TornadoClient(api_key="k").wait_for_batch("b1", timeout=10))
    assert batch.skipped_episodes == 1
    assert waits == []


# --- Unusual responses --------------------------------------------------------


@pytest.mark.parametrize("body", ["null", "[]", '"text"', "", "<html>"])
@respx.mock
def test_unknown_job_is_not_found(call, body):
    respx.get(f"{BASE_URL}/jobs/missing").mock(return_value=httpx.Response(404, text=body))
    with pytest.raises(NotFoundError):
        call("get_job", "missing")


@respx.mock
def test_id_stays_one_path_segment(call):
    route = respx.route().mock(return_value=httpx.Response(200, json={"id": "x"}))
    call("get_job", "a/b?c")
    assert route.calls.last.request.url.raw_path == b"/jobs/a%2Fb%3Fc"


def test_client_survives_several_event_loops():
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            body = json.dumps({"usage_count": 1}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = TornadoClient(
            "k", base_url=f"http://127.0.0.1:{server.server_port}", max_retries=0
        )
        for _ in range(3):
            assert asyncio.run(client.get_usage()).usage_count == 1
        asyncio.run(client.close())
    finally:
        server.shutdown()
        server.server_close()
