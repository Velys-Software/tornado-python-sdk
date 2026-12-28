"""Both transports protect unkeyed job creation when the outcome is unknown."""

import httpx
import pytest
import respx

from tornado_sdk import TornadoClient
from tornado_sdk.exceptions import TornadoAPIError


@pytest.fixture(params=["sync", "async"])
def submit(request):
    async def run(method, arg):
        async with TornadoClient(api_key="test-key", max_retries=1, max_backoff=0) as client:
            if request.param == "sync":
                return getattr(client, f"sync_{method}")(arg)
            return await getattr(client, method)(arg)

    return run


@pytest.mark.parametrize(
    "path, method, arg",
    [
        ("/jobs/bulk", "create_bulk_jobs", ["https://example.com/v"]),
        ("/jobs/j1/retry", "retry_job", "j1"),
    ],
)
@pytest.mark.parametrize(
    "failure, status",
    [
        (httpx.ReadTimeout("response lost"), 0),
        (httpx.WriteError("partial request"), 0),
        (httpx.Response(502), 502),
        (httpx.Response(503), 503),
        (httpx.Response(503, headers={"Retry-After": "invalid"}), 503),
        (httpx.Response(503, headers={"Retry-After": "-1"}), 503),
    ],
)
@respx.mock
async def test_uncertain_job_creation_is_not_replayed(submit, path, method, arg, failure, status):
    route = respx.post(f"https://api.tornadoapi.io{path}").mock(
        side_effect=[failure, httpx.Response(201, json={"job_id": "duplicate"})]
    )
    with pytest.raises(TornadoAPIError) as raised:
        await submit(method, arg)
    assert raised.value.status_code == status
    if status == 0:
        assert isinstance(raised.value.__cause__, type(failure))
    assert route.call_count == 1


@pytest.mark.parametrize(
    "refusal",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("connection not established"),
        httpx.PoolTimeout("no connection"),
        httpx.Response(429),
        httpx.Response(503, headers={"Retry-After": "0"}),
    ],
)
@respx.mock
async def test_bulk_can_retry_before_acceptance(submit, refusal):
    route = respx.post("https://api.tornadoapi.io/jobs/bulk").mock(
        side_effect=[refusal, httpx.Response(201, json={"job_ids": ["j1"]})]
    )
    result = await submit("create_bulk_jobs", ["https://example.com/v"])
    assert result == {"job_ids": ["j1"]}
    assert route.call_count == 2


@respx.mock
async def test_keyed_job_still_retries_with_same_key(submit):
    route = respx.post("https://api.tornadoapi.io/jobs").mock(
        side_effect=[httpx.ReadTimeout("lost"), httpx.Response(201, json={"job_id": "j1"})]
    )
    await submit("create_job", "https://example.com/v")
    assert route.call_count == 2
    assert len({call.request.headers["x-idempotency-key"] for call in route.calls}) == 1
