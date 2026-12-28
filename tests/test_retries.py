"""
Retries, waits and unusual responses, on the async and sync transports.

No test sleeps: ``waits`` replaces both sleep functions and records the durations.
"""

import asyncio
import http.server
import json
import threading
import uuid

import httpx
import pytest
import respx

from tornado_sdk import TornadoClient
from tornado_sdk.exceptions import (
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    TornadoAPIError,
    UnknownStatusError,
    ValidationError,
)
from tornado_sdk.models import BatchJob, Job, JobStatus

BASE_URL = "https://api.tornadoapi.io"
CREATED = httpx.Response(201, json={"job_id": "j1"})
CREATIONS = [
    ("/jobs", "create_job", "https://example.com/v"),
    ("/jobs/bulk", "create_bulk_jobs", ["https://example.com/v"]),
    ("/jobs/j1/retry", "retry_job", "j1"),
]


class CutBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A body that fails after the status line has been received."""

    def __init__(self, error):
        self.error = error

    def __iter__(self):
        raise self.error

    async def __aiter__(self):
        raise self.error
        yield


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
    assert waits == [1, 2, 2]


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


# A 503 without a wait: the job may exist but the API could not note its answer.
@pytest.mark.parametrize(
    "lost", [httpx.ReadTimeout("lost"), httpx.Response(502), httpx.Response(503)]
)
@pytest.mark.parametrize(
    "refusal",
    [
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(503, headers={"Retry-After": "0"}),
        httpx.ConnectError("refused"),
    ],
)
@respx.mock
def test_refusal_after_a_lost_reply_keeps_the_key(call, waits, lost, refusal):
    # The lost request may have created the job: only its key finds it again.
    route = respx.post(f"{BASE_URL}/jobs").mock(side_effect=[lost, refusal, CREATED])
    assert call("create_job", "https://example.com/v") == "j1"
    assert len(set(keys(route))) == 1


@respx.mock
def test_creation_still_running_is_waited_for(call, waits):
    # Listing the episodes of a show can take the API minutes.
    running = httpx.Response(409, json={"error": "not yet available", "retry_after": 2})
    route = respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[httpx.ReadTimeout("slow")]
        + [running] * 60
        + [httpx.Response(201, json={"batch_id": "b1", "cached": True})]
    )
    assert call("create_job", "https://open.spotify.com/show/x") == "b1"
    assert len(set(keys(route))) == 1
    assert waits == [1] + [2] * 60


@respx.mock
def test_creation_that_never_answers_is_given_up(call, waits):
    respx.post(f"{BASE_URL}/jobs").mock(
        return_value=httpx.Response(409, json={"error": "not yet available", "retry_after": 2})
    )
    with pytest.raises(TornadoAPIError) as raised:
        call("create_job", "https://open.spotify.com/show/x")
    assert raised.value.status_code == 409
    assert raised.value.maybe_created
    assert 600 <= sum(waits) <= 610


@respx.mock
def test_two_creations_use_two_keys(call, waits):
    route = respx.post(f"{BASE_URL}/jobs").mock(return_value=CREATED)
    call("create_job", "https://example.com/v")
    call("create_job", "https://example.com/v")
    assert len(set(keys(route))) == 2


@pytest.mark.parametrize("path, name, argument", CREATIONS[1:])
@pytest.mark.parametrize(
    "lost", [httpx.ReadTimeout("lost"), httpx.Response(500), httpx.Response(503)]
)
@respx.mock
def test_creation_without_key_is_not_sent_twice(call, waits, path, name, argument, lost):
    route = respx.post(f"{BASE_URL}{path}").mock(side_effect=[lost, CREATED])
    with pytest.raises(TornadoAPIError) as raised:
        call(name, argument)
    assert raised.value.maybe_created
    assert route.call_count == 1
    assert waits == []


CUTS = [httpx.ReadError("cut"), httpx.ReadTimeout("slow")]


@pytest.mark.parametrize("cut", CUTS)
@respx.mock
def test_confirmed_creation_is_asked_again_with_its_key(call, waits, cut):
    route = respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[httpx.Response(201, stream=CutBody(cut)), CREATED]
    )
    assert call("create_job", "https://example.com/v") == "j1"
    assert len(set(keys(route))) == 1


@respx.mock
def test_confirmed_creation_whose_id_stays_lost_is_reported(call, waits):
    respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[httpx.Response(201, stream=CutBody(CUTS[0]))] + [httpx.Response(429)] * 3
    )
    with pytest.raises(TornadoAPIError, match="created but its ID was lost") as raised:
        call("create_job", "https://example.com/v")
    assert raised.value.status_code == 201
    assert raised.value.maybe_created


@pytest.mark.parametrize("path, name, argument", CREATIONS[1:])
@pytest.mark.parametrize("cut", CUTS)
@respx.mock
def test_confirmed_creation_without_key_is_never_sent_again(call, waits, path, name, argument, cut):
    route = respx.post(f"{BASE_URL}{path}").mock(
        side_effect=[httpx.Response(201, stream=CutBody(cut)), CREATED]
    )
    with pytest.raises(TornadoAPIError, match="created but its ID was lost") as raised:
        call(name, argument)
    assert raised.value.status_code == 201
    assert raised.value.maybe_created
    assert raised.value.__cause__ is cut
    assert route.call_count == 1


@respx.mock
def test_cut_answer_to_a_read_is_asked_again(call, waits):
    cut = httpx.Response(200, stream=CutBody(httpx.ReadError("cut")))
    respx.get(f"{BASE_URL}/usage").mock(
        side_effect=[cut, httpx.Response(200, json={"usage_count": 7})]
    )
    assert call("get_usage").usage_count == 7


@pytest.mark.parametrize(
    "answers, maybe",
    [
        ([httpx.ReadTimeout("lost")] * 4, True),
        ([httpx.Response(503)] * 4, True),
        ([httpx.ReadTimeout("lost")] + [httpx.ConnectError("down")] * 3, True),
        ([httpx.ReadTimeout("lost"), httpx.Response(401)], True),
        ([httpx.ConnectError("down")] * 4, False),
        ([httpx.Response(429)] * 4, False),
        ([httpx.Response(503, headers={"Retry-After": "1"})] * 4, False),
        ([httpx.Response(400)], False),
    ],
)
@respx.mock
def test_error_says_if_a_job_may_exist(call, waits, answers, maybe):
    respx.post(f"{BASE_URL}/jobs").mock(side_effect=answers)
    with pytest.raises(TornadoAPIError) as raised:
        call("create_job", "https://example.com/v")
    assert raised.value.maybe_created is maybe


@respx.mock
def test_only_creations_may_have_created(call, waits):
    respx.get(f"{BASE_URL}/usage").mock(side_effect=httpx.ReadTimeout("lost"))
    with pytest.raises(TornadoAPIError) as raised:
        call("get_usage")
    assert not raised.value.maybe_created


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


# --- Cancellations and deletions whose reply was lost ---------------------------

LOST = [httpx.ReadTimeout("lost"), httpx.Response(500), httpx.Response(503)]


@pytest.mark.parametrize("lost", LOST)
@respx.mock
def test_cancellation_done_by_a_lost_attempt_is_a_success(call, waits, lost):
    respx.delete(f"{BASE_URL}/jobs/j1").mock(
        side_effect=[lost, httpx.Response(429), httpx.Response(400)]
    )
    read = respx.get(f"{BASE_URL}/jobs/j1").mock(
        return_value=httpx.Response(200, json={"id": "j1", "status": "Cancelled"})
    )
    result = call("cancel_job", "j1")
    assert (result["job_id"], result["status"]) == ("j1", "cancelled")
    assert read.call_count == 1


@pytest.mark.parametrize(
    "read",
    [
        httpx.Response(200, json={"id": "j1", "status": "Completed"}),
        httpx.Response(200, json={"id": "j1", "status": "CancelledByAdmin"}),
        httpx.Response(404),
    ],
)
@respx.mock
def test_refused_cancellation_of_another_final_job_is_raised(call, waits, read):
    respx.delete(f"{BASE_URL}/jobs/j1").mock(
        side_effect=[httpx.ReadTimeout("lost"), httpx.Response(400, json={"error": "finished"})]
    )
    respx.get(f"{BASE_URL}/jobs/j1").mock(return_value=read)
    with pytest.raises(ValidationError, match="finished"):
        call("cancel_job", "j1")


@pytest.mark.parametrize("before", [[], [httpx.ConnectError("down")], [httpx.Response(429)]])
@respx.mock
def test_plain_cancellation_refusal_reads_nothing(call, waits, before):
    respx.delete(f"{BASE_URL}/jobs/j1").mock(side_effect=[*before, httpx.Response(400)])
    read = respx.get(f"{BASE_URL}/jobs/j1")
    with pytest.raises(ValidationError):
        call("cancel_job", "j1")
    assert not read.called


@pytest.mark.parametrize("lost, status", list(zip(LOST, (0, 500, 503))))
@respx.mock
def test_deletion_after_a_lost_attempt_reports_that_attempt(call, waits, lost, status):
    respx.delete(f"{BASE_URL}/jobs/j1/file").mock(
        side_effect=[lost, httpx.Response(400, json={"error": "Job has no file to delete"})]
    )
    with pytest.raises(TornadoAPIError) as raised:
        call("delete_job_file", "j1")
    assert raised.value.status_code == status


@respx.mock
def test_plain_deletion_refusal_is_raised(call, waits):
    respx.delete(f"{BASE_URL}/jobs/j1/file").mock(return_value=httpx.Response(400))
    with pytest.raises(ValidationError):
        call("delete_job_file", "j1")


@respx.mock
def test_error_after_a_lost_attempt_has_it_as_its_cause(call, waits):
    respx.post(f"{BASE_URL}/jobs").mock(
        side_effect=[httpx.ReadTimeout("lost"), httpx.Response(401)]
    )
    with pytest.raises(AuthenticationError) as raised:
        call("create_job", "https://example.com/v")
    assert "lost" in str(raised.value.__cause__)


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


@respx.mock
def test_every_retry_asked_for_is_made(call, waits):
    route = respx.get(f"{BASE_URL}/usage").mock(return_value=httpx.Response(500))
    with pytest.raises(TornadoAPIError):
        call("get_usage", max_retries=9)
    assert route.call_count == 10
    assert waits == [1, 2, 4, 8, 16, 32, 60, 60, 60]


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


@pytest.mark.parametrize("timeout", [None, 60])
@respx.mock
def test_wait_for_job_stops_on_an_unknown_status(call, waits, timeout):
    running = httpx.Response(200, json={"id": "j1", "status": "Processing"})
    new = httpx.Response(200, json={"id": "j1", "status": "Archived"})
    done = httpx.Response(200, json={"id": "j1", "status": "Completed"})
    respx.get(f"{BASE_URL}/jobs/j1").mock(side_effect=[running, new, done])
    with pytest.raises(UnknownStatusError, match="Job j1.*'Archived'") as raised:
        call("wait_for_job", "j1", timeout=timeout)
    assert raised.value.status == "Archived"


@respx.mock
def test_wait_for_batch_stops_on_an_unknown_status(waits):
    batch = {"id": "b1", "status": "archived", "total_episodes": 2, "completed_episodes": 1}
    route = respx.get(f"{BASE_URL}/batch/b1")
    route.mock(
        side_effect=[httpx.Response(200, json=batch), httpx.Response(200, json={**batch, "status": "finished"})]
    )
    client = TornadoClient(api_key="k")
    with pytest.raises(UnknownStatusError, match="Batch b1.*'archived'"):
        asyncio.run(client.wait_for_batch("b1"))

    # The counters say that nothing is left, whatever the status means.
    route.mock(return_value=httpx.Response(200, json={**batch, "completed_episodes": 2}))
    assert asyncio.run(client.wait_for_batch("b1")).is_finished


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


@pytest.mark.parametrize("job_id", [".", ".."])
@respx.mock
def test_id_that_would_change_the_route_is_refused(call, job_id):
    route = respx.route().mock(return_value=httpx.Response(200, json={"id": "x"}))
    with pytest.raises(ValueError):
        call("get_job", job_id)
    assert not route.called


@respx.mock
def test_id_can_be_a_uuid(call):
    job_id = uuid.uuid4()
    route = respx.get(f"{BASE_URL}/jobs/{job_id}").mock(
        return_value=httpx.Response(200, json={"id": str(job_id)})
    )
    assert call("get_job", job_id).id == str(job_id)
    assert route.called


@pytest.mark.parametrize("status", ["Completed", JobStatus.COMPLETED])
@respx.mock
def test_status_filter_accepts_the_enum(call, status):
    route = respx.get(f"{BASE_URL}/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": [], "total": 0})
    )
    call("list_jobs", status=status)
    assert route.calls.last.request.url.params["status"] == "Completed"


@pytest.mark.parametrize("body", ["null", "[]", "", "<html>"])
@respx.mock
def test_success_without_a_json_object_is_an_api_error(call, waits, body):
    route = respx.post(f"{BASE_URL}/jobs").mock(return_value=httpx.Response(200, text=body))
    with pytest.raises(TornadoAPIError) as raised:
        call("create_job", "https://example.com/v")
    assert raised.value.status_code == 200
    assert route.call_count == 1


@respx.mock
def test_network_error_without_a_message_is_named(call):
    respx.get(f"{BASE_URL}/usage").mock(side_effect=httpx.ReadTimeout(""))
    with pytest.raises(TornadoAPIError, match="ReadTimeout"):
        call("get_usage", max_retries=0)


def test_two_loops_in_two_threads_never_share_connections(monkeypatch):
    client = TornadoClient(api_key="k")
    other = asyncio.new_event_loop()
    made = []
    real = httpx.AsyncClient

    def get_from_other_thread():
        got = []
        thread = threading.Thread(
            target=lambda: got.append(other.run_until_complete(client._get_async_client()))
        )
        thread.start()
        thread.join()
        return got[0]

    def create(**kwargs):
        made.append(None)
        if len(made) == 1:  # the other thread gets its client during this creation
            get_from_other_thread()
        return real(**kwargs)

    monkeypatch.setattr("tornado_sdk.client.httpx.AsyncClient", create)
    try:
        mine = asyncio.run(client._get_async_client())
        assert get_from_other_thread() is not mine
    finally:
        other.close()


def test_each_running_loop_keeps_its_client(monkeypatch):
    client = TornadoClient(api_key="k")
    made = []
    real = httpx.AsyncClient

    def create(**kwargs):
        made.append(real(**kwargs))
        return made[-1]

    monkeypatch.setattr("tornado_sdk.client.httpx.AsyncClient", create)
    turn = threading.Barrier(2, timeout=10)

    async def several_calls():
        for _ in range(5):
            turn.wait()
            await client._get_async_client()
        turn.wait()  # both loops stay open until the last call
        await client.close()

    threads = [threading.Thread(target=asyncio.run, args=(several_calls(),)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(made) == 2
    assert all(each.is_closed for each in made)


def test_clients_of_closed_loops_are_dropped():
    client = TornadoClient(api_key="k")
    for _ in range(5):
        asyncio.run(client._get_async_client())
    assert len(client._async_clients) == 1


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


@pytest.mark.parametrize("status, code, possible", [
    (503, "job_creation_unavailable", True),
    (429, "monthly_job_limit_reached", False),
    (409, "idempotency_key_reused", False),
])
@respx.mock
def test_terminal_code_stops_even_with_retry_advice(call, waits, status, code, possible):
    route = respx.post(f"{BASE_URL}/jobs").mock(
        return_value=httpx.Response(status, json={"error": code, "retry_after": 2})
    )
    with pytest.raises(TornadoAPIError) as raised:
        call("create_job", "https://example.com/v")
    assert raised.value.code == code
    assert raised.value.maybe_created is possible
    assert route.call_count == 1
    assert waits == []


@respx.mock
def test_pending_code_uses_same_key_and_header_wait(call, waits):
    route = respx.post(f"{BASE_URL}/jobs").mock(side_effect=[
        httpx.Response(409, headers={"Retry-After": "3"},
                       json={"error": "idempotency_key_in_progress", "retry_after": 1}),
        CREATED,
    ])
    assert call("create_job", "https://example.com/v") == "j1"
    assert len(set(keys(route))) == 1
    assert waits == [3]


@pytest.mark.parametrize("code, attempts", [("metadata_timeout", 2), ("unlisted", 1)])
@respx.mock
def test_metadata_requires_a_known_retryable_code(call, waits, code, attempts):
    route = respx.post(f"{BASE_URL}/metadata").mock(
        return_value=httpx.Response(503, json={"error": code, "retry_after": 2})
    )
    with pytest.raises(TornadoAPIError) as raised:
        call("get_metadata", "https://example.com/v", max_retries=1)
    assert raised.value.code == code
    assert route.call_count == attempts
    assert waits == [2] * (attempts - 1)


@respx.mock
def test_unknown_server_code_with_delay_cannot_replay_bulk_creation(call, waits):
    route = respx.post(f"{BASE_URL}/jobs/bulk").mock(
        return_value=httpx.Response(503, json={"error": "unlisted", "retry_after": 1})
    )
    with pytest.raises(TornadoAPIError) as raised:
        call("create_bulk_jobs", ["https://example.com/v"])
    assert raised.value.maybe_created
    assert route.call_count == 1
    assert waits == []
