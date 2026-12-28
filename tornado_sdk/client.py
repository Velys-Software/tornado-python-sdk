"""
Tornado API client — high-performance async/sync Python SDK.

This module provides ``TornadoClient``, the main entry point for interacting
with the Tornado Video Downloader API. It supports:

- **Async methods** (default): ``create_job``, ``get_job``, ``wait_for_job``, etc.
- **Sync wrappers**: ``sync_create_job``, ``sync_get_job``, ``sync_wait_for_job``, etc.
- **Auto-retry**: Shared error policy and job-creation safeguards in ``_Attempts``.
- **Connection pooling**: Reuses HTTP connections via httpx for performance.

Usage:
    # Async (recommended for high throughput)
    async with TornadoClient(api_key="...") as client:
        job_id = await client.create_job("https://youtube.com/watch?v=...")
        job = await client.wait_for_job(job_id)

    # Sync (simpler, for scripts)
    client = TornadoClient(api_key="...")
    job_id = client.sync_create_job("https://youtube.com/watch?v=...")
    job = client.sync_wait_for_job(job_id)
"""

from __future__ import annotations

import asyncio
import time
import uuid
import warnings
from typing import Any, Optional, Union
from urllib.parse import quote

import httpx

from tornado_sdk.exceptions import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    RateLimitError,
    TornadoAPIError,
    UnknownStatusError,
    ValidationError,
)
from tornado_sdk.models import (
    BATCH_STATUSES,
    BatchJob,
    BlobStorageConfig,
    BulkJobItem,
    CreateBulkRequest,
    CreateJobRequest,
    CreationResponse,
    GcsStorageConfig,
    InlineStorageConfig,
    Job,
    JobStatus,
    MetadataResponse,
    OssStorageConfig,
    S3StorageConfig,
    SlackWebhookConfig,
    UsageResponse,
)

# Longest wait slept through before a retry. The API can ask for up to an hour
# (hourly download cap): beyond this the error is raised at once.
_MAX_RETRY_WAIT = 60.0

# Longest total wait for a creation the API is still working on: a show or a
# channel can take it several minutes (up to 20,000 videos, 20 ms each).
_MAX_PENDING_WAIT = 600.0

# The connection was never established: the API has not seen the request.
_NEVER_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _as_api_error(error: Union[TornadoAPIError, httpx.HTTPError]) -> TornadoAPIError:
    if isinstance(error, TornadoAPIError):
        return error
    wrapped = TornadoAPIError(str(error) or type(error).__name__, 0)
    wrapped.__cause__ = error
    return wrapped


# Retry policy by error code, copied from the API's error_retry_policy.json
# (vendored in tests/fixtures/; test_retry_policy.py checks each set against it).
# Never retried, whatever the status: e.g. job_creation_unavailable (the job may
# exist: check GET /jobs) or monthly_job_limit_reached (lasts until the reset).
_NEVER_RETRIED_CODES = frozenset(
    {
        "batch_data_missing",
        "cancel_loop_detected",
        "file_ownership_unverifiable",
        "job_creation_unavailable",
        "monthly_job_limit_reached",
    }
)
# Retriable server errors on POSTs without the job-creation protocol.
# _Attempts gives precedence to the replay guarantees of each endpoint.
_RETRIED_5XX_CODES = frozenset(
    {
        "batch_partially_started",
        "billing_status_unavailable",
        "credential_encryption_unavailable",
        "internal_error",
        "marketplace_unavailable",
        "metadata_timeout",
        "quota_unavailable",
        "rate_limiter_unavailable",
        "service_busy",
        "service_unavailable",
        "source_timeout",
        "source_unavailable",
        "storage_delete_failed",
        "storage_destination_unavailable",
        "storage_timeout",
    }
)

# The 4xx the API asks to send again after its wait: the same request, with the
# same idempotency key, gets the earlier request's answer once it is ready.
_RETRIED_4XX_CODES = frozenset({"idempotency_key_in_progress"})


class _Attempts:
    """Says, for one request, whether and when it can be sent again.

    Shared by the async and sync transports. A request that creates jobs is sent
    again only if that cannot create them twice: ``POST /jobs`` carries an
    idempotency key; the API has none for ``/jobs/bulk`` and ``/jobs/{id}/retry``,
    so those two stop once the API may have accepted them.
    """

    def __init__(self, method: str, path: str, max_retries: int) -> None:
        self._post = method == "POST"
        self._max_retries = max_retries
        self._done = 0
        self._pending_wait = 0.0
        # First failure after which the API may still have done what was asked.
        self._lost: Optional[TornadoAPIError] = None
        self._created: Optional[int] = None
        self._keyed = method == "POST" and path == "/jobs"
        self._sent_once = method == "POST" and (
            path == "/jobs/bulk" or path.endswith("/retry")
        )
        self._deletes_file = method == "DELETE" and path.endswith("/file")
        self.headers: dict[str, str] = {}
        self._renew_key()

    @property
    def _creates(self) -> bool:
        return self._keyed or self._sent_once

    def _renew_key(self) -> None:
        if self._keyed:
            self.headers["x-idempotency-key"] = uuid.uuid4().hex

    def answered(self, response: httpx.Response) -> None:
        """Take note of the status line, before the body is read: it can still be cut."""
        if self._creates and response.is_success:
            self._created = response.status_code

    def wait_after(self, error: Union[TornadoAPIError, httpx.HTTPError]) -> float:
        """Seconds to wait before sending again; raises if it must not be."""
        wait = self._next_wait(error)
        if wait is None:
            raise self._failure(error)
        return wait

    def _next_wait(self, error: Union[TornadoAPIError, httpx.HTTPError]) -> Optional[float]:
        if self._created is not None and not self._keyed:
            return None

        advice = error.retry_after if isinstance(error, TornadoAPIError) else None
        # 409 with a wait: the first request with this key is still running. Giving up
        # would lose the ID of what it creates, so this does not count as a retry.
        running = (
            isinstance(error, TornadoAPIError)
            and self._keyed
            and error.status_code == 409
            and error.code in (None, "not yet available", "idempotency_key_in_progress")
            and advice is not None
        )
        if isinstance(error, httpx.HTTPError):
            refused = isinstance(error, _NEVER_SENT)
            transient = True
        else:
            # The API turns a creation away with one of these before creating anything.
            refused = error.status_code == 429 or (
                self._creates and error.status_code == 503 and advice is not None
                and (error.code is None or error.code in _RETRIED_5XX_CODES)
            )
            transient = error.status_code >= 500 or (
                error.status_code == 409 and error.code in _RETRIED_4XX_CODES
            )
        if self._lost is None and (running or (transient and not refused)):
            self._lost = _as_api_error(error)

        if (
            running
            and advice is not None
            and self._max_retries > 0
            and self._pending_wait < _MAX_PENDING_WAIT
        ):
            self._pending_wait += max(advice, 1)
            return min(advice, _MAX_RETRY_WAIT)

        if isinstance(error, TornadoAPIError):
            if error.code in _NEVER_RETRIED_CODES:
                return None
            if (self._post and not self._creates and error.status_code >= 500
                    and error.code not in _RETRIED_5XX_CODES):
                return None

        attempt = self._done
        self._done += 1
        if attempt >= self._max_retries:
            return None
        if not refused and (self._sent_once or not transient):
            return None
        if advice is not None and advice > _MAX_RETRY_WAIT:
            return None
        if refused and self._lost is None:
            # The API replays the answer of a key for 24 h, refusals included.
            self._renew_key()
        return advice if advice is not None else min(2.0 ** min(attempt, 6), _MAX_RETRY_WAIT)

    def _failure(self, error: Union[TornadoAPIError, httpx.HTTPError]) -> TornadoAPIError:
        """The exception for the caller; its cause is the attempt that got lost, if any."""
        failure = _as_api_error(error)
        if self._created is not None:
            failure = TornadoAPIError(
                "The job was created but its ID was lost: the reply was cut or unreadable. "
                "Look for it with list_jobs() before sending it again",
                self._created,
            )
            failure.__cause__ = error
        elif self._lost is not None and failure is not self._lost:
            if self._deletes_file and failure.status_code == 400:
                # "No file to delete": the lost attempt may be the one that deleted it.
                failure = self._lost
            elif failure.__cause__ is None:
                failure.__cause__ = self._lost
        failure.maybe_created = self._creates and (
            self._created is not None or self._lost is not None
        )
        return failure


def _retry_after(response: httpx.Response, body: dict[str, Any]) -> Optional[int]:
    """Seconds the API asks to wait: ``Retry-After`` header, else the body."""
    for value in (
        response.headers.get("Retry-After"),
        body.get("retry_after"),
        body.get("retry_after_secs"),
    ):
        if isinstance(value, bool):
            continue
        try:
            return max(0, int(value))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
    return None


def _path_id(value: str) -> str:
    """Encode an ID so that it stays one segment of the URL path."""
    if str(value) in (".", ".."):
        # Encoding leaves dots as they are: the URL would lead to another route.
        raise ValueError("Invalid ID")
    return quote(str(value), safe="")


def _cancelled_or_raise(job: Job, refusal: ValidationError) -> dict[str, Any]:
    """Outcome of a cancellation refused after an attempt whose reply was lost."""
    if job.status is not JobStatus.CANCELLED:
        raise refusal
    return {
        "message": "Job cancelled by an earlier attempt",
        "job_id": job.id,
        "status": "cancelled",
    }


class _Polling:
    """When to read a job or a batch again, and when to stop waiting for it."""

    def __init__(self, what: str, poll_interval: float, timeout: Optional[float]) -> None:
        self._what = what
        self._poll_interval = poll_interval
        self._timeout = timeout
        # No limit if ``timeout`` is None or 0.
        self._deadline = time.monotonic() + timeout if timeout else float("inf")

    def pause(self, status: str, known: bool) -> float:
        """Seconds to sleep before the next read of something not finished yet."""
        if not known:
            # It may be a final one: waiting could never end.
            raise UnknownStatusError(self._what, status)
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"{self._what} did not complete within {self._timeout}s (status: {status})"
            )
        return min(self._poll_interval, remaining)

    def pause_job(self, job: Job) -> float:
        known = job.status is not JobStatus.UNKNOWN
        return self.pause(job.status.value if known else str(job.raw_status), known)


class TornadoClient:
    """Client for the Tornado Video Downloader API.

    Manages HTTP connections, authentication, retries, and response parsing.
    Supports both async and synchronous usage patterns.

    Authentication modes:
        - ``"api_key"`` (default): Sends ``x-api-key`` header. Used by direct API users.
        - ``"bearer"``: Sends ``Authorization: Bearer <token>`` header.
          Used by marketplace users (Apify, RapidAPI, Zyla).

    Args:
        api_key: Your API key or Bearer token (depending on auth_mode).
        base_url: API base URL. Default: ``https://api.tornadoapi.io``.
        timeout: HTTP request timeout in seconds. Default: 30.
        max_retries: Maximum retries for errors allowed by the API policy.
            Uses the wait the API asks for, else exponential backoff. ``create_bulk_jobs`` and ``retry_job`` are not sent again
            when the API may already have accepted them. A creation still
            running after ``timeout`` (large show or channel) is followed for
            up to 10 more minutes, outside this count. Default: 3.
        auth_mode: Authentication method: ``"api_key"`` or ``"bearer"``.
            Default: ``"api_key"``.

    Example (direct API):
        >>> client = TornadoClient(api_key="tk_abc123")

    Example (Apify marketplace):
        >>> client = TornadoClient(api_key="apify_api_xxx", auth_mode="bearer")
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.tornadoapi.io",
        timeout: float = 30.0,
        max_retries: int = 3,
        auth_mode: str = "api_key",
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        # "api_key" sends x-api-key header; "bearer" sends Authorization: Bearer
        if auth_mode not in ("api_key", "bearer"):
            raise ValueError(f"auth_mode must be 'api_key' or 'bearer', got '{auth_mode}'")
        self.auth_mode = auth_mode
        # Lazy-initialized HTTP clients (one per event loop, one for sync)
        self._async_clients: dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}
        self._sync_client: Optional[httpx.Client] = None

    def _headers(self) -> dict[str, str]:
        """Build default request headers with the configured authentication method."""
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.auth_mode == "bearer":
            # Bearer token auth — used by Apify, RapidAPI, and Zyla marketplace users
            headers["Authorization"] = f"Bearer {self.api_key}"
        else:
            # Direct API key auth — default for direct API users
            headers["x-api-key"] = self.api_key
        return headers

    # =========================================================================
    # HTTP Transport Layer
    # =========================================================================

    async def _get_async_client(self) -> httpx.AsyncClient:
        """Get or create the async HTTP client (lazy initialization).

        The client is reused across requests for connection pooling, within one
        event loop: its connections die with the loop that opened them, so a
        second ``asyncio.run()`` gets a new client.
        """
        loop = asyncio.get_running_loop()
        client = self._async_clients.get(loop)
        if client is None:
            client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=self._headers(),
                timeout=self.timeout,
            )
            for other in list(self._async_clients):
                if other.is_closed():
                    self._async_clients.pop(other, None)
            self._async_clients[loop] = client
        return client

    def _get_sync_client(self) -> httpx.Client:
        """Get or create the synchronous HTTP client (lazy initialization)."""
        if self._sync_client is None or self._sync_client.is_closed:
            self._sync_client = httpx.Client(
                base_url=self.base_url,
                headers=self._headers(),
                timeout=self.timeout,
            )
        return self._sync_client

    async def _request(
        self,
        method: str,
        path: str,
        json: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Execute an async HTTP request with automatic retry on transient errors.

        What is sent again, and after how long, is ``_Attempts``'s call. Other
        errors (400, 401, 403, 404) are raised immediately.
        """
        client = await self._get_async_client()
        attempts = _Attempts(method, path, self.max_retries)
        while True:
            try:
                async with client.stream(
                    method, path, json=json, params=params, headers=attempts.headers
                ) as response:
                    attempts.answered(response)
                    await response.aread()
                return self._handle_response(response)
            except (TornadoAPIError, httpx.HTTPError) as e:
                wait = attempts.wait_after(e)
            await asyncio.sleep(wait)

    def _request_sync(
        self,
        method: str,
        path: str,
        json: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Execute a synchronous HTTP request with automatic retry.

        Same retry logic as ``_request()`` but uses time.sleep instead of asyncio.sleep.
        """
        client = self._get_sync_client()
        attempts = _Attempts(method, path, self.max_retries)
        while True:
            try:
                with client.stream(
                    method, path, json=json, params=params, headers=attempts.headers
                ) as response:
                    attempts.answered(response)
                    response.read()
                return self._handle_response(response)
            except (TornadoAPIError, httpx.HTTPError) as e:
                wait = attempts.wait_after(e)
            time.sleep(wait)

    @staticmethod
    def _handle_response(response: httpx.Response) -> dict[str, Any]:
        """Parse API response and raise typed exceptions for error status codes.

        Success (2xx): Returns parsed JSON body.
        Errors: Raises the appropriate TornadoAPIError subclass.
        """
        # Success responses
        if response.is_success:
            try:
                data = response.json()
            except ValueError:
                data = None
            if not isinstance(data, dict):
                raise TornadoAPIError("Response is not a JSON object", response.status_code)
            return data

        # Most errors are {"error": ...}; an unknown job or batch is a bare `null`,
        # and a proxy in front of the API may answer with plain text.
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}

        error_msg = (
            body.get("message") or body.get("error")
            or response.text.strip() or f"HTTP {response.status_code}"
        )
        retry_after = _retry_after(response, body)

        # Map HTTP status codes to specific exception types
        if response.status_code in (401, 403):
            raise AuthenticationError(error_msg, response.status_code, body)
        elif response.status_code == 404:
            raise NotFoundError(error_msg, response.status_code, body)
        elif response.status_code == 409:
            raise ConflictError(error_msg, 409, body, retry_after)
        elif response.status_code == 429:
            raise RateLimitError(error_msg, 429, body, retry_after)
        elif response.status_code == 400:
            raise ValidationError(error_msg, 400, body)
        else:
            raise TornadoAPIError(error_msg, response.status_code, body, retry_after)

    # =========================================================================
    # Connection Lifecycle
    # =========================================================================

    async def close(self) -> None:
        """Close the HTTP clients of this event loop and of the sync methods.

        Should be called when you're done using the client, or use
        the async context manager instead (``async with TornadoClient(...) as client:``).
        If you use the client in several running event loops, call it in each one.
        """
        async_client = self._async_clients.pop(asyncio.get_running_loop(), None)
        if async_client:
            await async_client.aclose()
        if self._sync_client and not self._sync_client.is_closed:
            self._sync_client.close()

    async def __aenter__(self) -> TornadoClient:
        """Enter async context manager."""
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Exit async context manager — closes HTTP clients."""
        await self.close()

    # =========================================================================
    # Jobs — Single Video Downloads
    # =========================================================================

    async def create_job(
        self,
        url: str,
        *,
        webhook_url: Optional[str] = None,
        format: Optional[str] = None,
        video_codec: Optional[str] = None,
        audio_codec: Optional[str] = None,
        audio_bitrate: Optional[str] = None,
        video_quality: Optional[int] = None,
        filename: Optional[str] = None,
        folder: Optional[str] = None,
        audio_only: bool = False,
        download_subtitles: bool = False,
        download_thumbnail: bool = False,
        quality_preset: Optional[str] = None,
        max_resolution: Optional[str] = None,
        clip_start: Optional[str] = None,
        clip_end: Optional[str] = None,
        live_recording: bool = False,
        live_from_start: bool = False,
        max_duration: Optional[int] = None,
        wait_for_video: bool = False,
        enable_progress_webhook: bool = False,
        storage: Optional[InlineStorageConfig] = None,
        paused: bool = False,
    ) -> str:
        """Create a new download job.

        Submits a video URL to the Tornado API for download, processing,
        and upload to your configured cloud storage.

        For Spotify show URLs (/show/), the API automatically extracts all
        episodes and returns a batch_id instead of a job_id.

        Listing a large playlist, channel or show can take the API minutes. After
        ``timeout`` seconds (see ``TornadoClient``) the client asks again for the
        result of the same creation, for up to 10 more minutes. Beyond about 2
        minutes a gateway may answer 5xx while the batch is still being created.

        Args:
            url: Video URL to download.
            **kwargs: See CreateJobRequest for all available parameters.

        Returns:
            Job ID (str) for single videos, or batch ID for Spotify shows.

        Raises:
            TornadoAPIError: If ``maybe_created`` is True, the job or batch may
                exist: look for it with ``list_jobs()`` before calling again,
                which would create a second one.
        """
        req = CreateJobRequest(
            url=url,
            webhook_url=webhook_url,
            format=format,
            video_codec=video_codec,
            audio_codec=audio_codec,
            audio_bitrate=audio_bitrate,
            video_quality=video_quality,
            filename=filename,
            folder=folder,
            audio_only=audio_only,
            download_subtitles=download_subtitles,
            download_thumbnail=download_thumbnail,
            quality_preset=quality_preset,
            max_resolution=max_resolution,
            clip_start=clip_start,
            clip_end=clip_end,
            live_recording=live_recording,
            live_from_start=live_from_start,
            max_duration=max_duration,
            wait_for_video=wait_for_video,
            enable_progress_webhook=enable_progress_webhook,
            storage=storage,
            paused=paused,
        )
        data = await self._request("POST", "/jobs", json=req.to_dict())
        # API returns {"job_id": "..."} for single jobs,
        # or {"batch_id": "...", "total_episodes": N, ...} for Spotify shows
        return data.get("job_id") or data.get("batch_id", "")

    async def create_job_full(
        self,
        url: str,
        **kwargs: Any,
    ) -> CreationResponse:
        """Create a download job and return the full raw API response.

        Unlike ``create_job()`` which returns just the ID, this returns the
        complete response dict. Useful for Spotify shows where you need
        the episode list and batch metadata.

        Returns:
            Raw API response dict (job_id or batch_id + metadata), whose
            documented keys can also be read as typed attributes.

        Raises:
            TornadoAPIError: See ``create_job()`` about ``maybe_created``.
        """
        req = CreateJobRequest(url=url, **kwargs)
        return CreationResponse(await self._request("POST", "/jobs", json=req.to_dict()))

    async def get_job(self, job_id: str) -> Job:
        """Get the current status and details of a download job.

        Args:
            job_id: The UUID returned by create_job().

        Returns:
            Job object with status, output URL, metrics, etc.

        Raises:
            NotFoundError: If the job ID doesn't exist or has expired (24h TTL).
        """
        data = await self._request("GET", f"/jobs/{_path_id(job_id)}")
        return Job.from_dict(data)

    async def list_jobs(
        self,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        status: Optional[str] = None,
    ) -> tuple[list[Job], int]:
        """List your jobs with optional pagination and status filtering.

        Args:
            limit: Maximum number of jobs to return.
            offset: Number of jobs to skip (for pagination).
            status: Filter by status (e.g., "Completed", "Failed", "Pending").

        Returns:
            Tuple of (list of Job objects, total count).
        """
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if status is not None:
            params["status"] = status.value if isinstance(status, JobStatus) else status

        data = await self._request("GET", "/jobs", params=params)
        jobs = [Job.from_dict(j) for j in data.get("jobs", [])]
        return jobs, data.get("total", len(jobs))

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Cancel a pending or in-progress job.

        Jobs that are already completed or failed cannot be cancelled.

        Args:
            job_id: The UUID of the job to cancel.

        Returns:
            API response dict with cancellation status.
        """
        try:
            return await self._request("DELETE", f"/jobs/{_path_id(job_id)}")
        except ValidationError as refusal:
            # A cause means that an earlier attempt got lost: it may have cancelled the job.
            if refusal.__cause__ is None:
                raise
            try:
                job = await self.get_job(job_id)
            except TornadoAPIError:
                raise refusal
            return _cancelled_or_raise(job, refusal)

    async def retry_job(self, job_id: str) -> CreationResponse:
        """Retry a failed job with the same parameters.

        Creates a new job using the original parameters and returns a new job ID.
        Not sent again once the API may have accepted it.

        Args:
            job_id: The UUID of the failed job to retry.

        Returns:
            API response dict with the new job ID.

        Raises:
            TornadoAPIError: If ``maybe_created`` is True, the new job may exist:
                look for it with ``list_jobs()`` before calling again.
        """
        return CreationResponse(await self._request("POST", f"/jobs/{_path_id(job_id)}/retry"))

    async def delete_job_file(self, job_id: str) -> dict[str, Any]:
        """Delete the output file of a completed job from cloud storage.

        Frees up storage space. The job record remains but s3_url becomes invalid.

        Args:
            job_id: The UUID of the completed job whose file to delete.

        Returns:
            API response dict confirming deletion.
        """
        return await self._request("DELETE", f"/jobs/{_path_id(job_id)}/file")

    async def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 2.0,
        timeout: Optional[float] = None,
    ) -> Job:
        """Poll a job until it reaches a terminal state (see ``Job.is_terminal``).

        This is a convenience method that repeatedly calls get_job() until
        the job finishes. Use this instead of writing your own polling loop.

        Args:
            job_id: The UUID of the job to wait for.
            poll_interval: Seconds between status checks. Default: 2.0.
            timeout: Maximum seconds to wait. None means wait indefinitely.

        Returns:
            The final Job object in its terminal state.

        Raises:
            TimeoutError: If the timeout is reached before the job completes.
            UnknownStatusError: If the API sends a status this version does not
                know. It may be a final one, so waiting could never end.
        """
        polling = _Polling(f"Job {job_id}", poll_interval, timeout)
        while True:
            job = await self.get_job(job_id)
            if job.is_terminal:
                return job
            await asyncio.sleep(polling.pause_job(job))

    # =========================================================================
    # Bulk Jobs — Multiple Videos at Once
    # =========================================================================

    async def create_bulk_jobs(
        self,
        jobs: list[Union[str, BulkJobItem, dict[str, Any]]],
        *,
        folder: Optional[str] = None,
        format: Optional[str] = None,
        video_codec: Optional[str] = None,
        audio_codec: Optional[str] = None,
        audio_bitrate: Optional[str] = None,
        video_quality: Optional[int] = None,
        audio_only: bool = False,
        download_subtitles: bool = False,
        download_thumbnail: bool = False,
        quality_preset: Optional[str] = None,
        max_resolution: Optional[str] = None,
        clip_start: Optional[str] = None,
        clip_end: Optional[str] = None,
        live_recording: bool = False,
        live_from_start: bool = False,
        max_duration: Optional[int] = None,
        wait_for_video: bool = False,
    ) -> CreationResponse:
        """Create multiple download jobs at once (max 100 per request).

        All jobs share the same encoding options but can have individual filenames.
        Accepts a flexible list of URLs, BulkJobItem objects, or dicts.
        Not sent again once the API may have accepted it.

        Args:
            jobs: List of video URLs. Each item can be:
                - A plain URL string
                - A BulkJobItem(url=..., filename=...)
                - A dict with "url" and optional "filename" keys
            **kwargs: Shared encoding options (see CreateBulkRequest).

        Returns:
            Dict with ``batch_id``, ``total_jobs``, and ``job_ids`` list, plus
            ``rejected_jobs``: the positions in ``jobs`` of the items to send again.

        Raises:
            ValidationError: If more than 100 jobs or invalid URLs are provided.
            TornadoAPIError: If ``maybe_created`` is True, the jobs may exist: look
                for them with ``list_jobs()`` before sending the list again.
        """
        # Normalize heterogeneous input into BulkJobItem list
        items: list[BulkJobItem] = []
        for j in jobs:
            if isinstance(j, str):
                items.append(BulkJobItem(url=j))
            elif isinstance(j, BulkJobItem):
                items.append(j)
            elif isinstance(j, dict):
                items.append(BulkJobItem(url=j["url"], filename=j.get("filename")))
            else:
                raise ValueError(f"Invalid job item type: {type(j)}")

        req = CreateBulkRequest(
            jobs=items,
            folder=folder,
            format=format,
            video_codec=video_codec,
            audio_codec=audio_codec,
            audio_bitrate=audio_bitrate,
            video_quality=video_quality,
            audio_only=audio_only,
            download_subtitles=download_subtitles,
            download_thumbnail=download_thumbnail,
            quality_preset=quality_preset,
            max_resolution=max_resolution,
            clip_start=clip_start,
            clip_end=clip_end,
            live_recording=live_recording,
            live_from_start=live_from_start,
            max_duration=max_duration,
            wait_for_video=wait_for_video,
        )
        return CreationResponse(await self._request("POST", "/jobs/bulk", json=req.to_dict()))

    # =========================================================================
    # Batch Operations — Spotify Shows
    # =========================================================================

    async def get_batch(self, batch_id: str) -> BatchJob:
        """Get the status and progress of a batch (Spotify show) download.

        Args:
            batch_id: The batch UUID returned by create_job() for Spotify show URLs.

        Returns:
            BatchJob with episode counts and progress info.
        """
        data = await self._request("GET", f"/batch/{_path_id(batch_id)}")
        return BatchJob.from_dict(data)

    async def rename_batch_jobs(
        self, batch_id: str, renames: list[dict[str, str]]
    ) -> dict[str, Any]:
        """Rename episode filenames in a paused batch before starting downloads.

        The batch must be in "paused" status (created with paused=True).

        Args:
            batch_id: The batch UUID.
            renames: List of rename operations, each a dict with:
                - "job_id": UUID of the episode job
                - "filename": New filename (without extension)

        Returns:
            Dict with ``updated`` count and ``errors`` list.
        """
        return await self._request(
            "PATCH", f"/batch/{_path_id(batch_id)}/jobs", json={"renames": renames}
        )

    async def start_batch(self, batch_id: str) -> dict[str, Any]:
        """Start a paused batch, enqueueing all episode jobs for processing.

        The batch must be in "paused" status. After starting, jobs are
        processed according to available worker capacity.

        Args:
            batch_id: The batch UUID.

        Returns:
            Dict with ``batch_id``, ``started_jobs`` count, and ``status``.
        """
        return await self._request("POST", f"/batch/{_path_id(batch_id)}/start")

    async def wait_for_batch(
        self,
        batch_id: str,
        *,
        poll_interval: float = 5.0,
        timeout: Optional[float] = None,
    ) -> BatchJob:
        """Poll a batch until all episodes are done (completed, failed or skipped).

        Args:
            batch_id: The batch UUID.
            poll_interval: Seconds between status checks. Default: 5.0.
            timeout: Maximum seconds to wait. None means wait indefinitely.

        Returns:
            The final BatchJob object with episode completion counts.

        Raises:
            TimeoutError: If timeout is reached before the batch finishes.
            UnknownStatusError: If the API sends a status this version does not
                know while episodes are left to process.
        """
        polling = _Polling(f"Batch {batch_id}", poll_interval, timeout)
        while True:
            batch = await self.get_batch(batch_id)
            if batch.is_finished:
                return batch
            await asyncio.sleep(polling.pause(batch.status, batch.status in BATCH_STATUSES))

    # =========================================================================
    # Metadata — Video Info Without Downloading
    # =========================================================================

    async def get_metadata(self, url: str) -> MetadataResponse:
        """Extract video metadata without downloading the video.

        Useful for preview UIs, URL validation, or checking video properties
        before submitting a download job.

        Args:
            url: Video URL to extract metadata from.

        Returns:
            MetadataResponse with title, duration, resolution, thumbnail, etc.
        """
        data = await self._request("POST", "/metadata", json={"url": url})
        return MetadataResponse.from_dict(data)

    # =========================================================================
    # Usage — Account Statistics
    # =========================================================================

    async def get_usage(self) -> UsageResponse:
        """Get your API usage statistics and storage consumption.

        Returns:
            UsageResponse with job count, storage usage, billing info, and limits.
        """
        data = await self._request("GET", "/usage")
        return UsageResponse.from_dict(data)

    # =========================================================================
    # Storage Configuration — Multi-Cloud Setup
    # =========================================================================

    async def configure_s3(self, config: S3StorageConfig) -> dict[str, Any]:
        """Configure S3-compatible storage for your account.

        Works with AWS S3, Cloudflare R2, MinIO, DigitalOcean Spaces, etc.
        Credentials are validated before saving.

        Args:
            config: S3 storage configuration with endpoint, bucket, and credentials.

        Returns:
            Confirmation dict with provider and bucket info.
        """
        return await self._request("POST", "/user/s3", json=config.to_dict())

    async def delete_s3(self) -> dict[str, Any]:
        """Remove your S3 storage configuration. Falls back to server default storage."""
        return await self._request("DELETE", "/user/s3")

    async def configure_blob(self, config: BlobStorageConfig) -> dict[str, Any]:
        """Configure Azure Blob Storage for your account.

        Args:
            config: Azure Blob config with account name, container, and credentials.

        Returns:
            Confirmation dict with provider and container info.
        """
        return await self._request("POST", "/user/blob", json=config.to_dict())

    async def delete_blob(self) -> dict[str, Any]:
        """Remove your Azure Blob storage configuration."""
        return await self._request("DELETE", "/user/blob")

    async def configure_gcs(self, config: GcsStorageConfig) -> dict[str, Any]:
        """Configure Google Cloud Storage for your account.

        Args:
            config: GCS config with project ID, bucket, and service account JSON.

        Returns:
            Confirmation dict with provider and bucket info.
        """
        return await self._request("POST", "/user/gcs", json=config.to_dict())

    async def delete_gcs(self) -> dict[str, Any]:
        """Remove your Google Cloud Storage configuration."""
        return await self._request("DELETE", "/user/gcs")

    async def configure_oss(self, config: OssStorageConfig) -> dict[str, Any]:
        """Configure Alibaba Cloud OSS for your account.

        Args:
            config: OSS config with endpoint, bucket, and credentials.

        Returns:
            Confirmation dict with provider and bucket info.
        """
        return await self._request("POST", "/user/oss", json=config.to_dict())

    async def delete_oss(self) -> dict[str, Any]:
        """Remove your Alibaba Cloud OSS configuration."""
        return await self._request("DELETE", "/user/oss")

    async def configure_bucket(
        self,
        endpoint: str,
        bucket: str,
        region: str,
        access_key: str,
        secret_key: str,
    ) -> dict[str, Any]:
        """Configure an S3 bucket (deprecated alias of ``configure_s3``).

        The legacy ``/user/bucket`` route no longer exists on the API. This
        method now sends the same payload to ``POST /user/s3``. Prefer
        ``configure_s3()``, which also supports folder_prefix and base_folder.
        """
        warnings.warn(
            "configure_bucket() is deprecated, use configure_s3() instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self._request(
            "POST",
            "/user/s3",
            json={
                "endpoint": endpoint,
                "bucket": bucket,
                "region": region,
                "access_key": access_key,
                "secret_key": secret_key,
            },
        )

    async def delete_bucket(self) -> dict[str, Any]:
        """Remove the S3 configuration (deprecated alias of ``delete_s3``).

        Sends ``DELETE /user/s3``, which also clears a legacy bucket config.
        """
        warnings.warn(
            "delete_bucket() is deprecated, use delete_s3() instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self._request("DELETE", "/user/s3")

    # =========================================================================
    # Slack Notifications
    # =========================================================================

    async def configure_slack(self, config: SlackWebhookConfig) -> dict[str, Any]:
        """Configure Slack webhook notifications for job failure events.

        Sends alerts to your Slack channel when jobs fail or encounter
        warnings (private videos, bot detection, etc.).

        Args:
            config: Slack webhook config with URL and notification level.

        Returns:
            Confirmation dict.
        """
        return await self._request("POST", "/user/slack", json=config.to_dict())

    async def delete_slack(self) -> dict[str, Any]:
        """Remove Slack webhook notification configuration."""
        return await self._request("DELETE", "/user/slack")

    # =========================================================================
    # Synchronous Wrappers
    # =========================================================================
    # These methods mirror the async API but use synchronous HTTP calls.
    # Ideal for scripts, CLI tools, and environments without an event loop.

    def sync_create_job(self, url: str, **kwargs: Any) -> str:
        """Synchronous version of ``create_job()``. Returns job_id or batch_id.

        Raises:
            TornadoAPIError: See ``create_job()`` about ``maybe_created``.
        """
        req = CreateJobRequest(url=url, **kwargs)
        data = self._request_sync("POST", "/jobs", json=req.to_dict())
        return data.get("job_id") or data.get("batch_id", "")

    def sync_get_job(self, job_id: str) -> Job:
        """Synchronous version of ``get_job()``. Returns Job object."""
        data = self._request_sync("GET", f"/jobs/{_path_id(job_id)}")
        return Job.from_dict(data)

    def sync_list_jobs(
        self,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        status: Optional[str] = None,
    ) -> tuple[list[Job], int]:
        """Synchronous version of ``list_jobs()``. Returns (jobs, total)."""
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if status is not None:
            params["status"] = status.value if isinstance(status, JobStatus) else status
        data = self._request_sync("GET", "/jobs", params=params)
        jobs = [Job.from_dict(j) for j in data.get("jobs", [])]
        return jobs, data.get("total", len(jobs))

    def sync_cancel_job(self, job_id: str) -> dict[str, Any]:
        """Synchronous version of ``cancel_job()``."""
        try:
            return self._request_sync("DELETE", f"/jobs/{_path_id(job_id)}")
        except ValidationError as refusal:
            if refusal.__cause__ is None:
                raise
            try:
                job = self.sync_get_job(job_id)
            except TornadoAPIError:
                raise refusal
            return _cancelled_or_raise(job, refusal)

    def sync_retry_job(self, job_id: str) -> CreationResponse:
        """Synchronous version of ``retry_job()``."""
        return CreationResponse(self._request_sync("POST", f"/jobs/{_path_id(job_id)}/retry"))

    def sync_delete_job_file(self, job_id: str) -> dict[str, Any]:
        """Synchronous version of ``delete_job_file()``."""
        return self._request_sync("DELETE", f"/jobs/{_path_id(job_id)}/file")

    def sync_get_metadata(self, url: str) -> MetadataResponse:
        """Synchronous version of ``get_metadata()``. Returns MetadataResponse."""
        data = self._request_sync("POST", "/metadata", json={"url": url})
        return MetadataResponse.from_dict(data)

    def sync_get_usage(self) -> UsageResponse:
        """Synchronous version of ``get_usage()``. Returns UsageResponse."""
        data = self._request_sync("GET", "/usage")
        return UsageResponse.from_dict(data)

    def sync_get_batch(self, batch_id: str) -> BatchJob:
        """Synchronous version of ``get_batch()``. Returns BatchJob."""
        data = self._request_sync("GET", f"/batch/{_path_id(batch_id)}")
        return BatchJob.from_dict(data)

    def sync_create_bulk_jobs(
        self,
        jobs: list[Union[str, BulkJobItem, dict[str, Any]]],
        **kwargs: Any,
    ) -> CreationResponse:
        """Synchronous version of ``create_bulk_jobs()``."""
        # Normalize input to BulkJobItem list
        items: list[BulkJobItem] = []
        for j in jobs:
            if isinstance(j, str):
                items.append(BulkJobItem(url=j))
            elif isinstance(j, BulkJobItem):
                items.append(j)
            elif isinstance(j, dict):
                items.append(BulkJobItem(url=j["url"], filename=j.get("filename")))
            else:
                raise ValueError(f"Invalid job item type: {type(j)}")
        req = CreateBulkRequest(jobs=items, **kwargs)
        return CreationResponse(self._request_sync("POST", "/jobs/bulk", json=req.to_dict()))

    def sync_wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 2.0,
        timeout: Optional[float] = None,
    ) -> Job:
        """Synchronous version of ``wait_for_job()``.

        Blocks the current thread until the job reaches a terminal state.
        """
        polling = _Polling(f"Job {job_id}", poll_interval, timeout)
        while True:
            job = self.sync_get_job(job_id)
            if job.is_terminal:
                return job
            time.sleep(polling.pause_job(job))
