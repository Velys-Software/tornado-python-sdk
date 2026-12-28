"""
What the API documents must be readable through the SDK.

``documented_fields.json`` lists the fields of the public API reference.
"""

import json
from pathlib import Path

import httpx
import pytest
import respx

from tornado_sdk import BatchJob, CreationResponse, Job, JobStatus, TornadoClient

BASE_URL = "https://api.tornadoapi.io"
DOCUMENTED = json.loads(Path(__file__).with_name("documented_fields.json").read_text())
# Part of the page, not of a job: list_jobs() returns the total, the caller knows the rest.
PAGE_FIELDS = {"jobs", "total", "limit", "offset"}


def sample(field):
    return "Completed" if field == "status" else [f"value of {field}"]


@pytest.mark.parametrize(
    "model, fields",
    [
        (Job, DOCUMENTED["job"]),
        (Job, [f for f in DOCUMENTED["job_list"] if f not in PAGE_FIELDS]),
        # Documented outside the reference page of the job (clips, webhooks).
        (Job, ["id", "clip_files", "failure", "failure_kind", "webhook_attempts", "webhook_last_error"]),
        (BatchJob, DOCUMENTED["batch"]),
    ],
)
def test_every_documented_field_is_readable(model, fields):
    sent = {field: sample(field) for field in fields}
    read = model.from_dict(sent)
    assert {field: getattr(read, field) for field in fields} == sent


@pytest.mark.parametrize(
    "path, name, argument, kind",
    [
        ("/jobs", "create_job_full", "https://example.com/v", "create"),
        ("/jobs/bulk", "create_bulk_jobs", ["https://example.com/v"], "bulk"),
        ("/jobs/bulk", "sync_create_bulk_jobs", ["https://example.com/v"], "bulk"),
        ("/jobs/j1/retry", "retry_job", "j1", "retry"),
        ("/jobs/j1/retry", "sync_retry_job", "j1", "retry"),
    ],
)
@respx.mock
async def test_every_documented_creation_field_is_readable(path, name, argument, kind):
    sent = {field: sample(field) for field in DOCUMENTED[kind]}
    respx.post(f"{BASE_URL}{path}").mock(return_value=httpx.Response(201, json=sent))
    result = getattr(TornadoClient(api_key="k"), name)(argument)
    if not name.startswith("sync_"):
        result = await result
    assert result == sent
    assert {field: getattr(result, field) for field in sent} == sent


def test_absent_creation_fields_are_empty():
    created = CreationResponse(batch_id="b1")
    assert created.reencoding_notice is None
    assert created.rejected_jobs == []


def test_statuses_are_those_the_api_publishes():
    published = Path(__file__).parents[2] / "TornadoAPI" / "openapi-marketplace.json"
    if not published.is_file():
        pytest.skip("needs a TornadoAPI checkout next to this repository")
    schemas = json.loads(published.read_text())["components"]["schemas"]
    missing = set(schemas["JobStatus"]["enum"]) - {status.value for status in JobStatus}
    assert not missing
