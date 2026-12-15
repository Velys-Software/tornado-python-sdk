# Changelog

## 1.1.0 (unreleased)

- Added `sync_configure_s3(config)` and `sync_delete_s3()`.
- The deprecated `configure_bucket` and `delete_bucket` methods and their
  new `sync_` equivalents delegate to the S3 methods. They use `/user/s3`
  and issue a `DeprecationWarning`. Existing async callers can keep their
  five arguments. For new code, pass `S3StorageConfig` to `configure_s3`.
