# file-upload-container

A reusable file upload/download tool for the registry. FastAPI service that
mediates access to a file store — Postgres holds metadata, an
object-storage provider (S3 by default, swappable) holds bytes. Identity
comes from elsewhere in the registry (the auth-container); this service
never authenticates anyone itself.

## Why it's shaped this way

The one rule this design enforces: **file bytes never pass through this
server.** Every request this service handles is small (JSON in, JSON out)
regardless of how large the underlying file is, because uploads and
downloads happen directly between the client and storage using short-lived
presigned URLs.

```
                 ┌──────────────┐
   1. metadata   │              │  3. verify (HEAD)
   ┌────────────▶│    Server    │◀──────────────┐
   │             │  (FastAPI)   │                │
   │             └──────┬───────┘                │
   │                    │                        │
   │             2. presigned URL          4. metadata row
   │                    │                        │
┌──┴───┐                ▼                  ┌─────┴─────┐
│ User │         ┌──────────────┐          │ PostgreSQL │
└──┬───┘         │   (returned  │          │ file_meta  │
   │             │   to client) │          │ user_id,   │
   │  5. PUT/GET bytes directly │          │ key, status│
   └────────────▶│  S3 / other  │◀─────────┘
                  │   provider   │
                  └──────────────┘
```

### Upload

1. Client calls `POST /files/upload-request` with `{filename, content_type,
   size_bytes}` and its identity (`X-User-Id` header, or a bearer token —
   see **Auth** below). No file bytes in this call.
2. Server checks the content-type/size against the configured allowlist,
   writes a `pending` row to Postgres, asks the storage provider for a
   presigned upload credential scoped to one object key, returns it.
3. **Client uploads the bytes straight to S3** using that credential.
   Server is not involved in this step at all.
4. Client calls `POST /files/{file_id}/complete`. Server does **not**
   trust this at face value — it `HEAD`s the object in storage and only
   marks the row `uploaded` if the actual size/content-type match what was
   promised in step 1. If they don't, the file is marked `failed`.

### Download

1. Client calls `GET /files/{file_id}`.
2. Server checks the row belongs to the calling `user_id` (a file owned by
   someone else 404s, not 403s — no confirmation that the ID even exists).
3. Server mints a fresh presigned `GET` URL and returns it alongside the
   metadata.
4. **Client downloads directly from S3** using that URL.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/files/upload-request` | Get a presigned upload URL for a new file |
| `POST` | `/files/{file_id}/complete` | Confirm + verify an upload against storage |
| `GET` | `/files` | List the caller's files |
| `GET` | `/files/{file_id}` | Get metadata + a fresh presigned download URL |
| `DELETE` | `/files/{file_id}` | Delete (storage object + soft-delete the row) |
| `GET` | `/health` | Liveness check |

Full request/response shapes are in `app/schemas.py`, and served live at
`/docs` once the app is running.

## Reconfiguring the storage provider

Everything storage-related goes through the `StorageProvider` interface in
`app/storage/base.py` — routes never call boto3 (or anything else)
directly. `app/storage/s3.py` is the only implementation shipped, but it
already covers more than "AWS S3": setting `S3_ENDPOINT_URL` points the
same code at MinIO, DigitalOcean Spaces, Cloudflare R2, or Backblaze B2
with no code changes, since they all speak the S3 API.

To add a genuinely different backend (Google Cloud Storage, Azure Blob):

1. Implement `StorageProvider` in a new file under `app/storage/`.
2. Register it in `_PROVIDERS` in `app/storage/factory.py`.
3. Set `STORAGE_PROVIDER=<name>` in the environment.

Nothing in `app/routers/files.py` changes.

## Auth: identity comes from outside this service

This tool deliberately does not know how to authenticate anyone — that's
the auth-container's job elsewhere in the registry. `app/dependencies.py`
resolves a `CurrentUser` two ways, picked by `AUTH_MODE`:

- **`header`** (default, local dev): trusts an `X-User-Id` header. Fast to
  test with `curl`, no network calls.
- **`introspect`** (production): takes the caller's `Authorization: Bearer
  <token>` and asks the auth-container's `/introspect` endpoint who it
  belongs to.

Every route depends on `get_current_user` and only ever sees a
`CurrentUser(user_id=...)` — which strategy resolved it is invisible to
route and business logic.

## Validation: what S3 gives you for free vs. what you have to build

**S3 does not scan uploaded files for malware or malicious content by
default.** What it gives you natively:

- **Presigned POST policy conditions** — the presigned credential this
  service issues includes `content-length-range` and an exact
  `Content-Type` condition. S3 enforces these itself and rejects the
  upload outright if the client lies, before anything is stored. This is
  free (no server-side check needed) and implemented in
  `S3StorageProvider.generate_upload_url`.
- **Checksums** (SHA-256/CRC32) — catch corruption/tampering in transit,
  not malicious content.
- **Encryption at rest, bucket policies, object lock** — access and
  durability controls, not content inspection.
- **Amazon GuardDuty Malware Protection for S3** — the one AWS-native
  malware scanner. It's opt-in per bucket, asynchronous, and billed
  separately — not something that's on by default.

This service implements the layers S3 doesn't, and leaves a seam for the
one it optionally does:

| Layer | Implemented where | Catches |
|---|---|---|
| 1. Upload policy | S3 presigned POST conditions (`s3.py`) | Wrong type / oversized file, rejected before storage |
| 2. Post-upload verify | `POST /files/{file_id}/complete` (`files.py`) | Client lied about type/size in step 1 |
| 3. Content scan | `app/validation.py` — `ContentScanner` interface, `NoOpScanner` by default | Malware — wire in GuardDuty findings, a Lambda+ClamAV trigger, or a third-party scanning API here |

Layer 3 is intentionally a no-op today. Before storing files from
untrusted users in production, replace `NoOpScanner` with a real
implementation — the interface is already there so nothing else in the app
needs to change when you do.

## Running it

```bash
cp .env.example .env   # fill in real DB + S3 credentials
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Visit `http://localhost:8000/docs` for interactive API docs.

## Testing

```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

Tests run against a fake in-memory `StorageProvider` and sqlite — no AWS
or Postgres required — and cover the full upload → verify → download →
delete flow, rejection of disallowed content-types, verification failure
on a size mismatch, and cross-user access being blocked.
