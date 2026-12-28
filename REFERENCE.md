# Tornado Python SDK reference

Describes the SDK as of December 26, 2026 (version 1.0.0, commit `8cb1f60`).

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
pip install git+https://github.com/Velys-Software/tornado-python-sdk.git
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
| `max_retries` | `3` | Extra attempts after the first one, see [Retries and timeouts](#retries-and-timeouts) |
| `auth_mode` | `"api_key"` | `"api_key"` sends `x-api-key`; `"bearer"` sends `Authorization: Bearer`. Any other value raises `ValueError` |

Use `"api_key"` with a key from the Tornado dashboard. The client works as an async context manager (`async with TornadoClient(...) as client:`); otherwise call `await client.close()`. `close()` is asynchronous only. It closes the connections of the current event loop, so you can use the same client in several `asyncio.run()` calls.

## Methods

All methods below are asynchronous.

| Method | Route | Returns |
|---|---|---|
| `create_job(url, *, ...)` | `POST /jobs` | `str`: the job ID, or the batch ID for a playlist, channel or show |
| `create_job_full(url, **kwargs)` | `POST /jobs` | `CreationResponse`: the whole response |
| `get_job(job_id)` | `GET /jobs/{id}` | `Job` |
| `list_jobs(*, limit=None, offset=None, status=None)` | `GET /jobs` | `tuple[list[Job], int]`: page and total |
| `cancel_job(job_id)` | `DELETE /jobs/{id}` | `dict` |
| `retry_job(job_id)` | `POST /jobs/{id}/retry` | `CreationResponse` with the new `job_id` |
| `delete_job_file(job_id)` | `DELETE /jobs/{id}/file` | `dict` |
| `wait_for_job(job_id, *, poll_interval=2.0, timeout=None)` | polls `GET /jobs/{id}` | `Job` |
| `create_bulk_jobs(jobs, *, ...)` | `POST /jobs/bulk` | `CreationResponse` with `batch_id`, `total_jobs`, `job_ids`, `rejected_jobs` |
| `get_batch(batch_id)` | `GET /batch/{id}` | `BatchJob` |
| `rename_batch_jobs(batch_id, renames)` | `PATCH /batch/{id}/jobs` | `dict` |
| `start_batch(batch_id)` | `POST /batch/{id}/start` | `dict` |
| `wait_for_batch(batch_id, *, poll_interval=5.0, timeout=None)` | polls `GET /batch/{id}` | `BatchJob` |
| `get_metadata(url)` | `POST /metadata` | `MetadataResponse` |
| `get_usage()` | `GET /usage` | `UsageResponse` |

`CreationResponse` is a `dict` whose documented keys are also typed attributes: `result["job_ids"]` and `result.job_ids` both work. As an attribute, a key that the API did not send reads as `None`, or as an empty list. `reencoding_notice` is set when the file will be delivered without the re-encoding you asked for.

### Account settings

These methods change the settings saved for the API key of the client, not those of your other keys. Each returns a `dict`.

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

The SDK has no method for these routes. Call them with your own HTTP client.

| Route | Role |
|---|---|
| `POST /is-short` | Tells whether a video is a Short |
| `GET /spotify/show/{id}/hasVideo` | Tells whether a show has video |
| `GET /user/s3` | Reads the saved S3 configuration |
| `POST` and `DELETE /user/gdrive` | Delivery to Google Drive |
| `GET` and `PUT /user/storage/failover` | Fallback storage |
| `GET /user/webhook-secret`, `POST /user/webhook-secret/rotate` | Webhook signing. The first call turns it on |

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
| `s3_key` | Object key of the main file. `list_jobs` gives it instead of the URL |
| `subtitle_url` | Delivery URL of the subtitles |
| `thumbnail_url` | Delivery URL of the thumbnail |
| `clip_files` | One entry per clip, when the job asked for several |
| `content_notice` | Set when the file does not start at the beginning of the video |
| `reencoding_notice` | Set when the file was delivered without the re-encoding asked for |
| `file_size` | Size of the delivered file, in bytes |
| `error` | Human-readable reason; the text can change |
| `raw_status` | Status exactly as the API sent it |
| `error_type` | `error` or `warning` |
| `failure_kind` | Reason code, for example `geo_blocked`, if known |
| `failure` | Details of that failure |
| `title` | Title of the source |
| `batch_id` | Parent batch, if any |
| `requested_quality` | Quality requested |
| `actual_quality` | Quality delivered |
| `created_at` | Creation time (Unix milliseconds) |
| `finished_at` | End time (Unix milliseconds) |
| `webhook_status` | State of the notification delivery |
| `webhook_attempts`, `webhook_last_error` | Deliveries attempted, and why the last one failed |

`Job` also carries timing measurements and the options sent at creation.

Properties: `is_completed`, `is_failed` (`Failed` only, not `Warning`), `is_cancelled` (both cancelled statuses), `is_terminal`.

## Waiting for completion

`wait_for_job` reads the job every `poll_interval` seconds until `job.is_terminal` is true. It raises the built-in `TimeoutError` after `timeout` seconds. Without `timeout`, or with 0, it has no limit, so pass one.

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

The method returns whatever the final status is: check `job.is_completed`.

`JobStatus` contains these values. It also keeps `DOWNLOADING`, `MUXING` and `UPLOADING`, which the API does not send: read `job.step` for the progress.

A status added to the API after your version of the SDK reads as `JobStatus.UNKNOWN`, with its text in `job.raw_status`. It may be a final one, so `is_terminal` is false and `wait_for_job` raises `UnknownStatusError` instead of waiting without end. In a polling loop of your own, stop on it too.

## Bulk requests and batches

A bulk request and a batch are different things:

- A **bulk request** submits 1 to 100 URLs that share the same options. Its `batch_id` groups the jobs, but it cannot be read with `GET /batch/{id}`: follow each returned job ID. The API can accept only part of the list: compare the returned total with the number of URLs you sent. `result.rejected_jobs` then gives the positions, from 0, of the items to send again.
- A **batch** is created by the API when the URL of a job is a playlist, a channel or a Spotify show. It has its own status and counters. A video link that also names a playlist (`watch?v=…&list=PL…`) counts as a playlist: every video is downloaded, and each one is billed.

| Batch status | Meaning |
|---|---|
| `paused` | Created with the paused option, not started |
| `processing` | Children are running |
| `completed` | Every child succeeded |
| `finished` | Every child is done, some failed or were skipped |

`create_bulk_jobs` accepts URL strings, `BulkJobItem(url, filename)` objects, or dictionaries with `url` and `filename`.

`BatchJob` exposes `id`, `show_url`, `status`, `folder`, `total_episodes`, `completed_episodes`, `failed_episodes`, `skipped_episodes`, `episode_jobs`, and the properties `is_completed` (every episode succeeded), `is_finished` (no episode is left to process) and `progress_percent`.

`wait_for_batch` returns when `batch.is_finished` is true, even if some episodes failed or were skipped. A paused batch stays `paused` until `start_batch`, so the wait does not end by itself: pass a `timeout`.

`rename_batch_jobs` takes a list of `{"job_id": ..., "filename": ...}` and works on a paused batch only.

## Errors

| Exception | Raised for |
|---|---|
| `TornadoError` | Base class |
| `TornadoAPIError` | Any other HTTP error, and network errors after the last attempt (`status_code` is 0) |
| `AuthenticationError` | 401 and 403 |
| `RateLimitError` | 429 |
| `ConflictError` | 409 |
| `NotFoundError` | 404 |
| `ValidationError` | 400 |
| `UnknownStatusError` | `wait_for_job` or `wait_for_batch` read a status that this version does not know. It has `status` |

`AuthenticationError`, `ConflictError`, `RateLimitError`, `NotFoundError` and `ValidationError` derive from `TornadoAPIError`, which has:

| Attribute | Meaning |
|---|---|
| `code`, `reason`, `field` | Error code and optional details supplied by the API |
| `status_code` | HTTP status, or 0 without a response |
| `message`, `response_body` | Text and JSON body of the error |
| `retry_after` | Seconds the API asks to wait, if it says so |
| `maybe_created` | True when the call creates jobs and the API may have created them |

All are exported by `tornado_sdk`. A wait that expires raises the built-in `TimeoutError`, not a `TornadoError`.

Branch on `status` and `failure_kind`. The text of `error` can change.

## Retries and timeouts

The [API error policy](https://docs.tornadoapi.io/api-reference/errors) takes precedence. A terminal code such as `monthly_job_limit_reached` or `job_creation_unavailable` stops the call immediately. The latter can leave `maybe_created` set. A job creation with an uncertain reply can be retried under **the same idempotency key**. Bulk creation and job retries have no such guarantee. Other POST requests require a known retryable code after a server error.

| Situation | `create_job`, `create_job_full` | `create_bulk_jobs`, `retry_job` | Other methods |
|---|---|---|---|
| 429 | retried | retried | retried |
| Connection never established | retried | retried | retried |
| 503 with an API delay and a retryable code or no code | retried | retried | retried |
| Other 5xx | same key | not retried | retried subject to the POST rule above |
| Timeout or connection lost after sending | retried | not retried | retried |
| Other 4xx | raised at once, except the 409 below | raised at once | raised at once except for `idempotency_key_in_progress` |

The client waits for the delay given by the API (`Retry-After` header in whole seconds, or the body), otherwise 1, 2, 4 seconds and so on. A delay above 60 seconds is not waited: the error is raised with `retry_after`.

**A retry never creates the same job twice.** `create_job` sends an idempotency key (`x-idempotency-key`), so the API returns the job of the first attempt instead of a second one. The other two calls have no such key, which is why they are not sent again once the API may have accepted them. The key covers one call of the method: if you call `create_job` again yourself, it is a new job.

**Large playlists, channels and shows.** The API lists every item before it answers, which can take minutes. After `timeout` seconds, the client sends the same request again. While the first one is still running, the API answers 409 with a delay, and the client keeps asking for up to 10 more minutes, outside the `max_retries` count. After that, the 409 is raised with `maybe_created` set. With `max_retries=0`, the client does not ask again. Beyond about 2 minutes, a gateway can answer 5xx while the batch is still being created.

**Before you submit again after an error, look at `maybe_created`.** When it is true, the job or batch may exist: look for it with `list_jobs()` first, because a second submission is downloaded and billed too. When it is false, nothing was created.

`cancel_job` can be refused with a 400 because an earlier attempt, whose answer was lost, had already cancelled the job. The client then reads the job, and succeeds if it is `Cancelled`. In the same case, `delete_job_file` raises the first error, not the misleading 400.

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

This SDK does not receive or verify webhooks. `JobCompletedWebhook` only describes the JSON of `job_completed` for your type checker. Compare the key yourself in constant time:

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
        print(job.s3_url if job.is_completed else job.failure_kind or job.error)

asyncio.run(main())
```

Submit several URLs, synchronously:

```python
from tornado_sdk import BulkJobItem, TornadoClient

client = TornadoClient(api_key="your-api-key")
items = ["https://www.youtube.com/watch?v=VIDEO_ID", BulkJobItem(url="https://www.youtube.com/watch?v=VIDEO_ID_2", filename="second")]
result = client.sync_create_bulk_jobs(items, folder="my-folder", format="mp4")
print(result.job_ids)
for position in result.rejected_jobs:
    print("send again:", items[position])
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
mypy tornado_sdk
```

The `dev` extra installs `mypy`, `pytest`, `pytest-asyncio` and `respx`. Tests are in `tests/` and never call the real API. GitHub Actions runs them on Python 3.10 and on the latest version.

| File | Content |
|---|---|
| `tornado_sdk/client.py` | `TornadoClient`, transport, retries, waits |
| `tornado_sdk/models.py` | Request and response data classes |
| `tornado_sdk/exceptions.py` | Exceptions |
| `tornado_sdk/__init__.py` | Public exports |
| `tests/test_retries.py` | What is sent again, and what is not |
| `tests/test_api_contract.py` | Compares the models with the fields of the API documentation (`documented_fields.json`) |

When you add a method, add its synchronous wrapper if it is useful in scripts, export new classes in `__init__.py`, and add a test.

## Publishing

The build uses `setuptools` and the version is set in `pyproject.toml`. The package is not published on PyPI and the repository has no version tag: installation goes through GitHub. The repository contains no release automation.
