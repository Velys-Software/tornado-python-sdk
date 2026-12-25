# Tornado Python SDK reference

Describes version 1.0.0 of the SDK.

This page lists the main types and methods of the SDK. For a guided introduction, read the [README](README.md). For the meaning of every API field, read the [API documentation](https://docs.tornadoapi.io).

## Contents

- [Installation](#installation)
- [Client and options](#client-and-options)
- [Methods](#methods)
- [Job options](#job-options)
- [Job fields](#job-fields)
- [Waiting for completion](#waiting-for-completion)
- [Bulk requests and batches](#bulk-requests-and-batches)
- [Errors](#errors)
- [Retries and timeouts](#retries-and-timeouts)
- [Webhooks](#webhooks)
- [Examples](#examples)
- [Development and tests](#development-and-tests)
- [Publishing](#publishing)

## Installation

```bash
pip install git+https://github.com/Velys-Software/tornado-python-sdk
```

The SDK is not published on PyPI. Do not run `pip install tornado-sdk`: that name does not belong to this project today.

- Package name `tornado-sdk`, import name `tornado_sdk`, version 1.0.0.
- Python 3.10 or later. The only runtime dependency is `httpx` (0.25.0 or later).
- The package ships type hints (`py.typed`).

## Client and options

```python
from tornado_sdk import TornadoClient

client = TornadoClient(api_key="your-api-key")
```

| Parameter | Default | Meaning |
|---|---|---|
| `api_key` | required | Your API key. No environment variable is read by the SDK |
| `base_url` | `https://api.tornadoapi.io` | API base URL |
| `timeout` | `30.0` | Timeout of one HTTP attempt, in seconds |
| `max_retries` | `3` | Extra attempts after the first one |
| `auth_mode` | `"api_key"` | `"api_key"` sends `x-api-key`; `"bearer"` sends `Authorization: Bearer`. Any other value raises `ValueError` |

Use `"api_key"` with a key from the Tornado dashboard. The client works as an async context manager (`async with TornadoClient(...) as client:`); otherwise call `await client.close()`. `close()` is asynchronous only.

## Methods

All methods below are asynchronous.

| Method | Route | Returns |
|---|---|---|
| `create_job(url, *, ...)` | `POST /jobs` | `str`: the job ID, or the batch ID for a playlist, channel or show |
| `create_job_full(url, **kwargs)` | `POST /jobs` | `dict`: the whole response |
| `get_job(job_id)` | `GET /jobs/{id}` | `Job` |
| `list_jobs(*, limit=None, offset=None, status=None)` | `GET /jobs` | `tuple[list[Job], int]`: page and total |
| `cancel_job(job_id)` | `DELETE /jobs/{id}` | `dict` |
| `retry_job(job_id)` | `POST /jobs/{id}/retry` | `dict` with the new `job_id` |
| `delete_job_file(job_id)` | `DELETE /jobs/{id}/file` | `dict` |
| `wait_for_job(job_id, *, poll_interval=2.0, timeout=None)` | polls `GET /jobs/{id}` | `Job` |
| `create_bulk_jobs(jobs, *, ...)` | `POST /jobs/bulk` | `dict` with `batch_id`, `total_jobs`, `job_ids` |
| `get_batch(batch_id)` | `GET /batch/{id}` | `BatchJob` |
| `rename_batch_jobs(batch_id, renames)` | `PATCH /batch/{id}/jobs` | `dict` |
| `start_batch(batch_id)` | `POST /batch/{id}/start` | `dict` |
| `wait_for_batch(batch_id, *, poll_interval=5.0, timeout=None)` | polls `GET /batch/{id}` | `BatchJob` |
| `get_metadata(url)` | `POST /metadata` | `MetadataResponse` |
| `get_usage()` | `GET /usage` | `UsageResponse` |

### Account settings

These methods change the settings saved on your account. Each returns a `dict`.

| Method | Route |
|---|---|
| `configure_s3(config: S3StorageConfig)` / `delete_s3()` | `POST` / `DELETE /user/s3` |
| `configure_blob(config: BlobStorageConfig)` / `delete_blob()` | `POST` / `DELETE /user/blob` |
| `configure_gcs(config: GcsStorageConfig)` / `delete_gcs()` | `POST` / `DELETE /user/gcs` |
| `configure_oss(config: OssStorageConfig)` / `delete_oss()` | `POST` / `DELETE /user/oss` |
| `configure_slack(config: SlackWebhookConfig)` / `delete_slack()` | `POST` / `DELETE /user/slack` |
| `configure_bucket(endpoint, bucket, region, access_key, secret_key)` | `POST /user/s3`, deprecated: use `configure_s3` |
| `delete_bucket()` | `DELETE /user/s3`, deprecated: use `delete_s3` |

### Synchronous methods

They take the same arguments as their asynchronous counterparts and block the thread: `sync_create_job`, `sync_get_job`, `sync_list_jobs`, `sync_cancel_job`, `sync_retry_job`, `sync_delete_job_file`, `sync_get_metadata`, `sync_get_usage`, `sync_get_batch`, `sync_create_bulk_jobs`, `sync_wait_for_job`.

There is no synchronous version of `create_job_full`, `wait_for_batch`, `rename_batch_jobs`, `start_batch`, or the account settings.

### Not covered

The SDK has no method for `POST /is-short` and `GET /spotify/show/{id}/hasVideo`. Call these routes with your own HTTP client.

## Job options

Pass these as keyword arguments of `create_job`, or of `create_bulk_jobs` when the Bulk column says yes. `CreateJobRequest`, `CreateBulkRequest` and `BulkJobItem` are the matching data classes.

| Option | API field | Bulk | Meaning |
|---|---|---|---|
| `format` | `format` | yes | Output container: `mp4`, `mkv`, `webm`, `mov`, `m4a`, `mp3`, `ogg`, `opus` |
| `video_codec` | `video_codec` | yes | `copy`, `h264`, `h265`, `hevc`, `vp9`, `vp8` |
| `audio_codec` | `audio_codec` | yes | `copy`, `aac`, `opus`, `mp3`, `vorbis` |
| `audio_bitrate` | `audio_bitrate` | yes | Audio bitrate, for example `192k` |
| `video_quality` | `video_quality` | yes | CRF value, 0 to 51 (lower is better); used only when the video codec is not `copy` |
| `quality_preset` | `quality_preset` | yes | `highest`, `high`, `medium`, `low`, `lowest` |
| `max_resolution` | `max_resolution` | yes | `best`, `2160`, `1440`, `1080`, `720`, `480`, `360`, `240`, `144`, `lowest` |
| `filename` | `filename` | per item | Output file name; for bulk, set it on each item |
| `folder` | `folder` | yes | Folder prefix of the delivered file |
| `audio_only` | `audio_only` | yes | Deliver audio only; set the format explicitly |
| `download_subtitles` | `download_subtitles` | yes | Also deliver subtitles |
| `download_thumbnail` | `download_thumbnail` | yes | Also deliver the thumbnail. Do not rely on it for YouTube: the job can complete without one |
| `clip_start` | `clip_start` | yes | Start of a single clip, for example `00:01:30` |
| `clip_end` | `clip_end` | yes | End of a single clip |
| `live_recording` | `live_recording` | yes | Record a live stream |
| `live_from_start` | `live_from_start` | yes | Record the live stream from its beginning |
| `max_duration` | `max_duration` | yes | Maximum recording time of a live stream, in seconds. On-demand videos are delivered, and billed, in full |
| `wait_for_video` | `wait_for_video` | yes | Wait for a scheduled stream |
| `webhook_url` | `webhook_url` | no | URL that receives the job notifications |
| `enable_progress_webhook` | `enable_progress_webhook` | no | Also send `progress` notifications |
| `storage` | `storage` | no | Destination credentials for this job only |
| `paused` | `paused` | no | Create a Spotify show batch without starting it |

`clips`, `storage_provider` and `cookies` exist in the API but have no parameter in this version. `create_bulk_jobs` has no `webhook_url` parameter.

Inline storage is built with `InlineStorageConfig`:

- `InlineStorageConfig.s3(endpoint, bucket, region, access_key, secret_key, ...)`
- `InlineStorageConfig.blob(account_name, container, account_key=None, sas_token=None, ...)`
- `InlineStorageConfig.gcs(project_id, bucket, service_account_json, ...)`
- `InlineStorageConfig.oss(endpoint, bucket, access_key_id, access_key_secret, ...)`

Each also accepts `folder_prefix` and `base_folder`.

## Job fields

`Job` is a data class. Its main fields are:

| Field | Meaning |
|---|---|
| `id` | Job ID |
| `status` | Current status, see [Waiting for completion](#waiting-for-completion) |
| `step` | Processing step while the job runs |
| `s3_url` | Delivery URL of the main file; use it unchanged, query string included. Filled by `get_job` and `wait_for_job`, empty in `list_jobs` |
| `subtitle_url` | Delivery URL of the subtitles |
| `file_size` | Size of the delivered file, in bytes |
| `error` | Human-readable reason; the text can change |
| `error_type` | `error` or `warning` |
| `title` | Title of the source |
| `batch_id` | Parent batch, if any |
| `requested_quality` | Quality requested |
| `actual_quality` | Quality delivered |
| `created_at` | Creation time (Unix milliseconds) |
| `finished_at` | End time (Unix milliseconds) |
| `webhook_status` | State of the notification delivery |

`Job` also carries timing measurements and the options sent at creation. The fields `s3_key`, `thumbnail_url`, `clip_files`, `failure_kind` and `failure` of the API response are not exposed in this version.

Properties: `is_completed`, `is_failed`, `is_cancelled`, `is_terminal`.

## Waiting for completion

`wait_for_job` reads the job every `poll_interval` seconds until `job.is_terminal` is true. It raises the built-in `TimeoutError` after `timeout` seconds. Without `timeout`, it has no limit.

The API uses these statuses:

| Status | Final | Meaning |
|---|---|---|
| `Pending` | no | Queued |
| `Processing` | no | In progress |
| `Completed` | yes | The file was delivered |
| `Failed` | yes | Technical failure, destination refusal or account refusal |
| `Warning` | yes | The content cannot be delivered (private, geo-blocked, and so on) |
| `Skipped` | yes | The job was skipped |
| `Cancelled` | yes | Cancelled through the API |
| `CancelledByAdmin` | yes | Cancelled by Tornado |

**Always pass a `timeout`.** The `JobStatus` enum of this version contains `Pending`, `Downloading`, `Muxing`, `Uploading`, `Completed`, `Failed` and `Cancelled`. Any other value is read as `JobStatus.PENDING`. As a result:

- `Processing` is shown as `PENDING`; read `job.step` for the progress.
- `Warning`, `Skipped` and `CancelledByAdmin` are final for the API, but `wait_for_job` does not recognize them and continues until the timeout. After a `TimeoutError`, read the job once more with `get_job` and look at `job.finished_at`, `job.error_type` and `job.error`.

## Bulk requests and batches

A bulk request and a batch are different things:

- A **bulk request** submits 1 to 100 URLs that share the same options. Its `batch_id` groups the jobs, but it cannot be read with `GET /batch/{id}`: follow each returned job ID. The API can accept only part of the list: compare the returned total with the number of URLs you sent. `rejected_jobs` in the response then gives the refused positions, from 0. Read it with `result.get("rejected_jobs")`.
- A **batch** is created by the API when the URL of a job is a playlist, a channel or a Spotify show. It has its own status and counters. A video link that also names a playlist (`watch?v=…&list=PL…`) counts as a playlist: every video is downloaded, and each one is billed.

| Batch status | Meaning |
|---|---|
| `paused` | Created with the paused option, not started |
| `processing` | Children are running |
| `completed` | Every child succeeded |
| `finished` | Every child is done, some failed or were skipped |

`create_bulk_jobs` accepts URL strings, `BulkJobItem(url, filename)` objects, or dictionaries with `url` and `filename`.

`BatchJob` exposes `id`, `show_url`, `status`, `folder`, `total_episodes`, `completed_episodes`, `failed_episodes`, `episode_jobs`, and the properties `is_completed` and `progress_percent`.

`wait_for_batch` returns when the status is `completed`, or when completed plus failed episodes reach the total. It does not test the `finished` status and does not count skipped episodes: a batch with skipped episodes can end with `finished` while the method continues. Pass a `timeout`, or poll `get_batch` and test `batch.status in ("completed", "finished")`.

`rename_batch_jobs` takes a list of `{"job_id": ..., "filename": ...}` and works on a paused batch only.

## Errors

| Exception | Raised for |
|---|---|
| `TornadoError` | Base class |
| `TornadoAPIError` | Any other HTTP error, and network errors after the last attempt (`status_code` is 0) |
| `AuthenticationError` | 401 and 403 |
| `RateLimitError` | 429, with `retry_after` |
| `NotFoundError` | 404 |
| `ValidationError` | 400 |

The four specific classes derive from `TornadoAPIError`, which has `status_code`, `response_body` and `message`. All are exported by `tornado_sdk`. A wait that expires raises the built-in `TimeoutError`, not a `TornadoError`.

Branch on `status` and `error_type`. The text of `error` can change. The stable reason code of the API (`failure_kind`) is not exposed by this version.

## Retries and timeouts

| Situation | Behavior |
|---|---|
| 429 | Retried, after `Retry-After` when it is a whole number of seconds, otherwise 1, 2, 4 seconds |
| 5xx | Retried after 1, 2, 4 seconds |
| Network error or timeout | Retried after 1, 2, 4 seconds |
| Other 4xx | Raised at once |

There is no random jitter and no upper limit on `Retry-After`. After a 429 on the last attempt, the client also waits before it raises.

These rules apply to every method, including `create_job`, `create_bulk_jobs` and `retry_job`. A server error or a timeout can hide a job that was created, so a retry can create a second one, and both are billed. This version sends no idempotency key. For creation, use a client with `max_retries=0`, and after an error look at `list_jobs` before you submit again.

**Before you submit again after an error:** an error without a response does not prove that nothing was created. The API can keep creating jobs, for example for a long channel, after the client gave up. Look at `list_jobs` first, because a second submission is downloaded and billed too.

The end of a wait does not stop the job: it continues on the server. [Cancelling a job](https://docs.tornadoapi.io/api-reference/jobs/cancel) while it downloads is billed for the data already downloaded.

## Webhooks

Tornado has two families of notifications. Endpoints created for an organization in the dashboard use one of two modes, chosen there: a shared key in the `X-Tornado-Webhook-Key` header, or an HMAC signature in `X-Tornado-Signature`. In signature mode the shared key is not sent, so check the mode of your endpoint first. Notifications sent to the `webhook_url` of a job can carry an `X-Tornado-Signature` header of the form `t=<unix-seconds>,v1=<hex-hmac>` when signing is enabled for your key.

| Family | Event | Sent when |
|---|---|---|
| Job (`type`) | `job_processing` | The job started |
| Job | `job_completed` | The file was delivered |
| Job | `job_failed` | The job ended as `Failed` |
| Job | `job_warning` | The job ended as `Warning` |
| Job | `job_skipped` | The job ended as `Skipped` |
| Job | `progress` | The stage changed, only with the progress option |
| Job | `batch_completed` | Every child of a batch is done |
| Organization (`event`) | `job.completed` | A job completed |
| Organization | `job.failed` | A job failed or ended with a warning |

This SDK has no webhook helper. Compare the key yourself in constant time:

```python
import hmac

def is_valid(received: str | None, expected: str) -> bool:
    if not received or not expected:
        return False
    return hmac.compare_digest(received.encode(), expected.encode())
```

Deliveries can be repeated. Deduplicate job events by event type and job ID (batch ID for `batch_completed`), and organization events by `delivery_id`. Answer with a 2xx status quickly and do long work in the background.

## Examples

Create a job and wait for it:

```python
import asyncio
from tornado_sdk import TornadoClient

async def main() -> None:
    async with TornadoClient(api_key="your-api-key") as client:
        job_id = await client.create_job("https://www.youtube.com/watch?v=VIDEO_ID", format="mp4", max_resolution="1080")
        job = await client.wait_for_job(job_id, timeout=900)
        print(job.s3_url if job.is_completed else job.error)

asyncio.run(main())
```

Submit several URLs, synchronously:

```python
from tornado_sdk import BulkJobItem, TornadoClient

client = TornadoClient(api_key="your-api-key")
result = client.sync_create_bulk_jobs(
    ["https://www.youtube.com/watch?v=VIDEO_ID", BulkJobItem(url="https://www.youtube.com/watch?v=VIDEO_ID_2", filename="second")],
    folder="my-folder",
    format="mp4",
)
print(result["job_ids"])
for refused in result.get("rejected_jobs") or []:
    print("refused:", refused)
```

Handle errors:

```python
from tornado_sdk import RateLimitError, TornadoAPIError

try:
    usage = client.sync_get_usage()
except RateLimitError as error:
    print("retry after", error.retry_after)
except TornadoAPIError as error:
    print(error.status_code, error.message)
```

More complete scripts are in [`examples/`](examples).

## Development and tests

```bash
pip install -e ".[dev]"
pytest
```

The `dev` extra installs `pytest`, `pytest-asyncio` and `respx`. Tests are in `tests/test_client.py` and `tests/test_models.py`; HTTP calls are simulated with `respx`.

| File | Content |
|---|---|
| `tornado_sdk/client.py` | `TornadoClient`, transport, retries, waits |
| `tornado_sdk/models.py` | Request and response data classes |
| `tornado_sdk/exceptions.py` | Exceptions |
| `tornado_sdk/__init__.py` | Public exports |

When you add a method, add its synchronous wrapper if it is useful in scripts, export new classes in `__init__.py`, and add a test.

## Publishing

The build uses `setuptools` and the version is set in `pyproject.toml`. The package is not published on PyPI and the repository has no version tag: installation goes through GitHub. The repository contains no release automation.
