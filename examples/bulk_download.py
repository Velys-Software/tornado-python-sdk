"""
Bulk download example — download multiple videos in a single API call.

The bulk endpoint accepts up to 100 URLs per request. All jobs share
the same encoding settings but can have individual filenames.
"""

import asyncio

from tornado_sdk import TornadoClient, BulkJobItem


async def main():
    client = TornadoClient(api_key="your-api-key-here")

    # Create bulk jobs with mixed input types:
    # - Plain URL strings (filename auto-detected from video title)
    # - BulkJobItem objects (with custom filename)
    items = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=9bZkp7q19f0",
        BulkJobItem(url="https://www.youtube.com/watch?v=kJQP7kiw5Fk", filename="despacito"),
    ]
    options = {
        "folder": "my-playlist",  # All files stored under this S3 prefix
        "max_resolution": "1080",
        "format": "mp4",
    }
    result = await client.create_bulk_jobs(items, **options)

    print(f"Batch ID: {result.batch_id}")
    print(f"Created {result.total_jobs} jobs")
    job_ids = result.job_ids

    # Items that could not be queued: send only those again
    if result.rejected_jobs:
        again = await client.create_bulk_jobs([items[i] for i in result.rejected_jobs], **options)
        job_ids += again.job_ids

    # Wait for each job individually and report results
    for job_id in job_ids:
        job = await client.wait_for_job(job_id, timeout=600)
        status = "OK" if job.is_completed else f"FAIL: {job.error}"
        print(f"  {job_id}: {status}")

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
