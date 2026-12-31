# Documents

This reference covers the 14 document MCP operations: ingesting files from remote URLs
or websites; polling and cancelling ingest processes; listing and querying documents;
updating document metadata; copying and deleting documents; and retrieving extract and
X-Ray data. Local-file uploads are handled by a pre-signed URL pattern that feeds into
`document_ingestremote`. MCP clients have a dedicated tool for the presign step,
`document_uploadlocal` (see the `groundx-mcp` skill); REST and SDK callers follow the
same pattern manually. See §3.

## 1. Ingest overview

All ingest operations are **asynchronous**. Submitting an ingest request returns a
`processId` immediately — processing happens in the background. Poll
`document_getprocessingstatusbyid` (§5) until `status` is `complete` or `error` before
treating documents as searchable.

Public Python docs and customer-facing Python examples should use the SDK-level
`client.ingest()` method with `Document(...)`. Do not use
`client.documents.ingest_remote()` or `client.documents.ingest_local()` in public
Python docs. The `document_ingestremote` and REST sections below are operation
references for agents, MCP, and REST fallback.

### 1.1 Status lifecycle

```
queued → training → processing → complete
                               → error
                               → cancelled  (if document_cancelprocess is called)
```

`training` is the dominant in-flight state for typical documents — it covers the parser
and metadata-extraction phase. `processing` is brief and may be skipped entirely on
small documents. Treat `training`, `processing`, and `queued` all as "still in flight";
do not assume the document is searchable until `status` reaches `complete`.

### 1.2 processLevel

`document_ingestremote` accepts an optional `processLevel` field per document.
Website crawl (`document_crawlwebsite`) does **not** support `processLevel` — it is
absent from the `WebsiteSource` schema.

| Value | Behaviour |
|---|---|
| `full` | Text extraction/OCR + chunking + GroundX agentic reprocessing (default) |
| `none` | Text extraction/OCR + basic chunking only — no GroundX agentic reprocessing |

Use `full` for retrieval-augmented generation workloads. In `full`, GroundX performs the
agentic enrichment that makes chunks more useful for search and downstream LLMs:
semantic chunk shaping, document / section / chunk summaries, keywords, instructions,
and the other workflow-configurable reprocessing steps described in `06-workflows.md`.

Use `none` only when extracted text and basic chunks are sufficient and latency matters.
With `none`, files still go through OCR / text extraction so the source content can be
indexed, but they skip GroundX's agentic reprocessing. Do not use `none` for workflows
that depend on enriched chunks, X-Ray-style summaries, custom workflow steps, or
extraction output.

`processLevel` is not the switch that enables structured extraction. Structured
extraction is enabled by attaching an extract workflow to the account, bucket, group, or
document before ingest (§15 and `06-workflows.md`). `processLevel: full` provides the
agentic processing substrate that those workflows run on; it does not create extract
results by itself.

### 1.3 Supported file types

**Documents:** csv, docx, hwp, json, pdf, pptx, tsv, txt, xlsx

**Images:** bmp, gif (not animated), heif, ico, jpg, png, svg, tiff, webp

The values listed above are the **canonical** `file_type` values — they match the
SDK's `DocumentType` literal exactly. The server currently also accepts common spelling
variants (`heic`, `jpeg`, `tif`), but the SDK literal lists only the canonical names,
so passing the canonical form is the forward-compatible choice.

| Variant | Canonical (recommended) |
|---|---|
| `"heic"` (HEIC files) | `"heif"` |
| `"jpeg"` | `"jpg"` |
| `"tif"` | `"tiff"` |

### 1.4 Callbacks

Remote ingest, website crawl, and document update all accept two optional callback fields.

| Field | Description |
|---|---|
| `callbackUrl` | Endpoint that receives POST notifications as processing progresses |
| `callbackData` | Arbitrary string passed back unchanged in every notification |

Use callbacks in long-running workflows to avoid polling. Without a callback, poll §5.

### 1.5 searchData and filter

Both fields are optional key-value objects that travel with a document throughout its
lifetime.

- `searchData` — additional metadata fed into GroundX's ranking model at search time
- `filter` — key-value pairs used to pre-filter the candidate set before a search runs

`document_ingestremote` supports both fields. Website crawl (`document_crawlwebsite`)
supports `searchData` only — `filter` is absent from the `WebsiteSource` schema.

Both can be updated after ingest via `document_update` (§11).

GroundX does not automatically ingest or index EXIF metadata. If EXIF or other embedded
file metadata should affect filtering, ranking, or UI display, extract it before ingest
and pass the relevant fields explicitly as `filter` or `searchData`.

### 1.6 File name and generated keywords

`fileName` is human-readable document metadata and is returned on document records and
search results. It also participates in document keyword generation: the default
`doc-keys` step uses the file name as one of the contexts that influence generated
document keywords, which can affect search. Use meaningful file names when they carry
domain context; use `searchData` / `filter` for structured metadata that should be
explicitly available at search time.

### 1.7 File URLs and protected ingest

Source, text, X-Ray, extract, page and crop links follow effective file-access policy.
Public stable links can be read anonymously; protected stable links require current
API-key authentication. Search/presentation links may be temporary native grants.
Read [`13-file-access.md`](./13-file-access.md) for policy inheritance, initial per-file
`fileAccess`, private staging before bytes, sharing, expiry and browser alternatives.
Do not assume every URL is anonymous or remains usable until document deletion.


## 2. document_ingestremote / POST /v1/ingest/documents/remote

Ingest one or more documents from URLs the ingest service can fetch, including reserved private `hostedUrl` values. Each new document accepts optional initial `fileAccess`; omitted/null inherits. Choose private staging before bytes for protected files, including protected files in public buckets. See `13-file-access.md`.

**MCP discovery:** List operations and describe `Document_ingestRemote` first, then:
```json
{
  "operationId": "Document_ingestRemote",
  "args": {
    "documents": [
      {
        "bucketId": 1234,
        "sourceUrl": "https://example.com/report.pdf",
        "fileName": "report.pdf",
        "fileType": "pdf",
        "processLevel": "full"
      }
    ]
  }
}
```
Tool: `call_operation` → returns `ingest.processId`, `ingest.status`

**REST:**
```http
POST /v1/ingest/documents/remote
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "documents": [
    {
      "bucketId": 1234,
      "sourceUrl": "https://example.com/report.pdf",
      "fileName": "report.pdf",
      "fileType": "pdf"
    }
  ]
}
```

**Document object fields:**

| Field | Required | Description |
|---|---|---|
| `bucketId` | yes | Target bucket |
| `sourceUrl` | yes | Publicly accessible URL of the document |
| `fileName` | no | Display name; defaults to the URL filename |
| `fileType` | no | One of the supported types (§1.3); inferred from URL if omitted |
| `processLevel` | no | `full` or `none` (default `full`) — see §1.2 |
| `searchData` | no | Search-time metadata object — see §1.5 |
| `filter` | no | Pre-filter metadata object — see §1.5 |

The request body also accepts two optional top-level fields (outside the `documents` array)
that apply to the entire request: `callbackUrl` and `callbackData` — see §1.4.

**Response:**
```json
{
  "ingest": {
    "processId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
    "status": "queued"
  }
}
```

Save `processId` and poll §5 until `status` is `complete`.

**Errors:** 400 — invalid document type or source URL; 401 — unauthorized for that bucket.

## 3. Local files — SDK ingest, MCP tool, or pre-signed upload service

Prefer `client.ingest()` for local files or `client.ingest_directory()` for a
directory in Python. Both upload the bytes to a presigned URL and submit the
hosted URL for remote ingest (§2). Remote file and batch limits apply.

For small files, `POST /v1/ingest/documents/local` also accepts either format.

- **JSON** (`application/json`). Send an array with one object per file, even
  for a single file. Each object pairs a base64 `blob` with `metadata` containing
  `bucketId`, `fileName` and `fileType`. Python’s `client.documents.ingest_local()`
  encodes bytes automatically. Pass a base64 string to TypeScript’s
  `client.documents.ingestLocal()`.
- **Multipart** (`multipart/form-data`). Send a JSON `metadata` part and a binary
  `blob` file part.

Omit `metadata.sourceUrl` when sending bytes. A conflicting URL or invalid base64
returns HTTP 400. The request size limit applies to the entire encoded batch.
For HTTP 413, larger files or callbacks, use the presigned upload flow in
[Ingest patterns](../guides/02-ingest-patterns.md) §5.

MCP does not expose the inline endpoint. If the host can read the file and
issue an HTTP PUT, use `document_uploadlocal` to get the upload URL, PUT the
bytes, then call `document_ingestremote` with the hosted URL. See the
`groundx-mcp` skill's `references/02-default-tools.md` §2b and
`references/05-workflows.md` §4.1.

### Upload URL issuance

Use `POST /v1/bucket/{bucketId}/file-upload` for public and protected uploads.
Authenticate with the same customer API key, upload directly to the returned native
URL, then ingest the returned `hostedUrl`. The upload grant lasts at most 900 seconds;
complete PUT and ingest submission before expiry. Read protection need not be enabled.
Hosted and on-prem use their configured API and storage. See `13-file-access.md` for
exact fields, native headers and per-file policies.

The following anonymous shape remains for legacy clients only. It is an adapter to
the same issuer, not a separate signing implementation. Use the configured API base
and `/upload/file`; never select the hosted broker for an on-prem deployment.

This request does not require a GroundX API key.

**Request:**
```http
GET {configuredApiOrigin}/upload/file?name={fileName}&type={fileExtension}
```

`type` is the file extension without a leading dot (e.g. `pdf`, `docx`, `png`).

**Response** (fields verified live, 2026-08-27):
```json
{
  "URL": "https://eyelevel-upload.s3.us-west-2.amazonaws.com/...",
  "Method": "PUT",
  "Header": {
    "Gx-Hosted-Url": ["https://upload.eyelevel.ai/prod/file/ssp/....pdf"],
    "Host": ["eyelevel-upload.s3.us-west-2.amazonaws.com"]
  },
  "HostedURL": "https://upload.eyelevel.ai/prod/file/ssp/....pdf"
}
```

`Header` entries fall into three buckets — don't send them all indiscriminately:
- `Host` — the S3 upload host; HTTP clients normally set this automatically from
  `URL`, so no action is usually needed.
- `GX-HOSTED-URL` (if present) — the same value as `HostedURL` below, riding along in
  `Header` for callers that read response headers instead of the body. It's the value
  to use as `sourceUrl` later — **not** a header to send to S3.
- Any other entries — send them as request headers on the PUT.

**Upload:**
```http
PUT {URL}

<raw file bytes>
```

A `200` response indicates success.

The pre-signed `URL` above is valid for 60 minutes; complete the PUT before it expires,
or request a new one.

**Hosted URL** — use as `sourceUrl` in the subsequent `document_ingestremote` call:
- The `HostedURL` field in the response body, if present.
- Otherwise: the value of `GX-HOSTED-URL` in the pre-signed URL response headers.
- Otherwise: the upload `URL` with its query parameters stripped.

The hosted URL is unsigned and the issuing service sets no expiry on it, but do not
treat one from an earlier session as reusable: hosted URLs have been observed to stop
resolving after enough time passes. Re-run the request/upload steps for a fresh one
rather than reusing a stored URL.

**Python SDK shortcut.** `client.ingest()` handles these three steps automatically when
a local `file_path` is provided — it calls the pre-signed upload service, then submits
to `document_ingestremote` with the hosted URL. This needs a `GROUNDX_API_KEY` to
construct the client; an MCP session should use the `document_uploadlocal` tool
(`groundx-mcp` skill) instead of the raw REST steps above:

```python
client.ingest(
    documents=[
        Document(
            bucket_id=1234,
            file_name="report.pdf",
            file_path="/local/path/report.pdf",
            file_type="pdf",
        )
    ]
)
```

## 4. document_crawlwebsite / POST /v1/ingest/documents/website

Crawl a publicly accessible website, following links recursively up to a configured depth
and page cap. Not supported for on-premises deployments. The `sourceUrl` must include the
protocol (`http://` or `https://`).

**MCP discovery:** List operations and describe `Document_crawlWebsite` first, then:
```json
{
  "operationId": "Document_crawlWebsite",
  "args": {
    "websites": [
      {
        "bucketId": 1234,
        "sourceUrl": "https://docs.example.com",
        "depth": 3,
        "cap": 50
      }
    ]
  }
}
```
Tool: `call_operation`

**REST:**
```http
POST /v1/ingest/documents/website
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "websites": [
    {
      "bucketId": 1234,
      "sourceUrl": "https://docs.example.com",
      "depth": 3,
      "cap": 50
    }
  ]
}
```

**Website object fields:**

| Field | Required | Description |
|---|---|---|
| `bucketId` | yes | Target bucket |
| `sourceUrl` | yes | Starting URL for the crawl; must include protocol |
| `depth` | no | Maximum link-follow depth from `sourceUrl` |
| `cap` | no | Maximum total pages to crawl |
| `searchData` | no | Metadata applied to every page ingested — see §1.5 |

The request body also accepts two optional top-level fields (outside the `websites` array)
that apply to the entire request: `callbackUrl` and `callbackData` — see §1.4.

**Response:** Same `ingest.processId` / `ingest.status` shape as §2.

**Errors:** 400 — invalid source URL; 401 — unauthorized for that bucket.

## 5. document_getprocessingstatusbyid / GET /v1/ingest/{processId}

Check the current status of an ingest process. Call this after any ingest operation until
`status` reaches `complete` or `error`. A reasonable polling interval is 5 seconds.

**MCP discovery:** List operations and describe `Document_getProcessingStatusById` first, then:
```json
{
  "operationId": "Document_getProcessingStatusById",
  "args": {
    "processId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
X-API-Key: YOUR_API_KEY
```

**Response shape:**
```json
{
  "ingest": {
    "id": 0,
    "processId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
    "status": "complete",
    "statusMessage": "",
    "progress": {
      "queued":     { "total": 0, "documents": [] },
      "processing": { "total": 0, "documents": [] },
      "complete":   { "total": 2, "documents": [...] },
      "errors":     { "total": 0, "documents": [] },
      "cancelled":  { "total": 0, "documents": [] }
    }
  }
}
```

`ingest.statusMessage` carries a human-readable message when `status` is `error`. If a
callback URL was supplied on ingest, the status update is also pushed to that callback
URL. GroundX does not explicitly classify protected, encrypted, or unreadable documents
into separate user-facing categories; they surface as document errors with an error
status message.

The five `progress` buckets are populated in JSON, but each bucket may be `None` on the
typed Python SDK response — even when `status == "complete"`, `progress.complete`
itself is `Optional[IngestStatusProgressComplete]` and can come back as `None`.
**Always guard before indexing**:

```python
status = client.documents.get_processing_status_by_id(process_id=PID)
ingest = status.ingest

if ingest.status != "complete":
    raise RuntimeError(f"ingest is {ingest.status}, not complete")

complete_bucket = ingest.progress.complete if ingest.progress else None
documents = complete_bucket.documents if complete_bucket else []
for doc in documents:
    print(doc.document_id, doc.file_name)
```

The same pattern applies to `progress.errors`, `progress.processing`, `progress.queued`,
and `progress.cancelled`.

**Errors:** 400 — invalid process ID; 401 — unauthorized to access that process.

## 6. document_cancelprocess / DELETE /v1/ingest/{processId}

Cancel a running ingest process. Documents that have already completed processing are
not removed; only queued or in-progress documents are cancelled.

**MCP discovery:** List operations and describe `Document_cancelProcess` first, then:
```json
{
  "operationId": "Document_cancelProcess",
  "args": {
    "processId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
  }
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/ingest/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
X-API-Key: YOUR_API_KEY
```

**Response:** Same `ingest.processId` / `ingest.status` shape as §2; `status` will be
`cancelled`.

**Errors:** 400 — invalid process ID; 401 — unauthorized to access that process.

## 7. document_getprocesses / GET /v1/ingest

List recent ingest processes, sorted from most recent to least recent.

**MCP discovery:** List operations and describe `Document_getProcesses` first, then:
```json
{
  "operationId": "Document_getProcesses",
  "args": {
    "n": 20,
    "status": "complete"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest?n=20&status=complete
X-API-Key: YOUR_API_KEY
```

**Query parameters:**

| Parameter | Description |
|---|---|
| `n` | Maximum processes to return; accepts 1–100, default 20 |
| `status` | Filter by status: `queued`, `training`, `processing`, `complete`, `error`, `cancelled`, `active`, `inactive` |
| `startTime` | Return only processes created at or after this time (inclusive); RFC3339 date-time, applied to process creation time |
| `endTime` | Return only processes created before this time (exclusive); RFC3339 date-time, applied to process creation time |

**Response:** `{ "processes": [...] }` — each process object (`IngestStatusLight`) has `id`
(integer), `processId` (uuid), `status`, and `statusMessage`.

**Errors:** 400 — Invalid time range.

## 8. document_list / GET /v1/ingest/documents

List documents across buckets in the account.

**Known IDs.** Check that the deployed list operation supports `documentIds`.
Deduplicate IDs and skip empty selections. Send up to 100 UUIDs per request
with `n=100`. The API skips invalid IDs. If no valid IDs remain, the ID filter
does not apply. Match results by `documentId` and reject unrelated results.
Missing and inaccessible documents are omitted. Older deployments can ignore
unknown parameters.

```http
GET /v1/ingest/documents?documentIds=123e4567-e89b-12d3-a456-426614174000,9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49&n=100
```

Python and TypeScript added this filter in SDK 4.2.4. Pass a list of UUIDs
to either SDK. Use REST with older versions.

- Python: `client.documents.list(document_ids=ids, n=100)`
- TypeScript: `await client.documents.list({ documentIds: ids, n: 100 })`
- MCP: pass `documentIds` as an array to `document_list` when its schema includes the field.

**MCP discovery:** List operations and describe `Document_list` first, then:
```json
{
  "operationId": "Document_list",
  "args": {
    "n": 20,
    "filter": "report",
    "status": "complete"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/documents?n=20&filter=report&status=complete
X-API-Key: YOUR_API_KEY
```

**Query parameters:**

| Parameter | Description |
|---|---|
| `n` | Maximum documents to return; accepts 1–100, default 20 |
| `documentIds` | Optional list of 1 to 100 UUIDs. Use one comma-separated query parameter in REST. |
| `filter` | Return only documents whose name contains this string. **Not the same as the `filter` metadata object used at ingest time** — this is a simple substring match on `fileName`, not the access-control pre-filter. |
| `sort` | Attribute to sort by: `name` or `created` |
| `sortOrder` | `asc` or `desc` |
| `status` | Filter by processing status (`queued`, `training`, `processing`, `complete`, `error`, `cancelled`, `active`, `inactive`) |
| `startTime` | Return only documents created at or after this time (inclusive); RFC3339 date-time, applied to document creation time |
| `endTime` | Return only documents created before this time (exclusive); RFC3339 date-time, applied to document creation time |
| `nextToken` | Pagination token from a previous response |

**Response:** `{ "documents": [...], "nextToken": "..." }` — `nextToken` is omitted when
no further pages exist. Each document in `documents` is a full `DocumentDetail` object
(same fields as §10).

**Pagination:** When results are truncated, the response includes a `nextToken` value.
Pass it back in the next call to retrieve the next page. The page keeps the `startTime`
and `endTime` range of the first request. It also keeps the original document IDs.
Python SDK releases generated before these parameters have no `startTime` or `endTime`
argument on §7 to §9; pass them as
`request_options={"additional_query_parameters": {"startTime": ..., "endTime": ...}}`.

**Errors:** 400 — Invalid time range or more than 100 ID entries.

## 9. document_lookup / GET /v1/ingest/documents/{id}

Look up documents associated with a specific `processId`, `bucketId`, or `groupId`. The
`id` parameter accepts any of these integer identifiers.

**MCP discovery:** List operations and describe `Document_lookup` first, then:
```json
{
  "operationId": "Document_lookup",
  "args": {
    "id": 1234,
    "n": 20
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/documents/1234?n=20
X-API-Key: YOUR_API_KEY
```

Accepts the same `n`, `filter`, `sort`, `sortOrder`, `status`, `startTime`, `endTime`, and `nextToken` query
parameters as `document_list` (§8). Only the account list supports `documentIds`. The `status` parameter accepts 8 values: `queued`,
`training`, `processing`, `complete`, `error`, `cancelled`, `active`, `inactive`. The
`filter` parameter is a substring match on `fileName` — not the ingest-time `filter`
metadata object used for access control (§1.5).

**Response:** `{ "documents": [...], "count": N, "remaining": N, "total": N, "nextToken": "..." }`
— `count` is documents in this page, `total` is across all pages, `remaining` is
documents not yet returned (null when none remain). With `startTime` or `endTime`, both count
only documents in the range. Each document is a full `DocumentDetail` object (same fields as §10).

**Accumulating all documents (Python SDK):**

```python
docs = []
next_token = None

while True:
    kwargs = {"id": bucket_id, "n": 100}
    if next_token:
        kwargs["next_token"] = next_token

    response = client.documents.lookup(**kwargs)
    docs.extend(response.documents or [])

    next_token = response.next_token
    if not next_token or response.remaining == 0:
        break
```

Pass `n=100` to minimise round trips. Stop when `next_token` is absent or
`remaining` is `0`.

**Errors:** 400 — Invalid ID or time range; 401 — unauthorized to access that
resource.

## 10. document_get / GET /v1/ingest/document/{documentId}

Retrieve full metadata for a single document by its `documentId` (UUID).

**MCP discovery:** List operations and describe `Document_get` first, then:
```json
{
  "operationId": "Document_get",
  "args": {
    "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/document/9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "document": { ... } }` — full document object including `documentId`,
`fileName`, `fileType`, `fileSize`, `bucketId`, `processId`, `processLevel`, `status`,
`statusMessage`, `searchData`, `filter`, `sourceUrl`, `textUrl`, `xrayUrl`, and `llmUsage`
(LLM token usage for the latest processing run, see §10.2).

**X-Ray and extraction results**

| Result | JSON with the Python SDK | File URL | Parquet rows |
| --- | --- | --- | --- |
| X-Ray | `client.documents.get_xray(document_id)` | `xrayUrl` (Python `xray_url`) | One per top-level chunk |
| Extraction | `client.documents.get_extract(document_id)` | `textUrl` (Python `text_url`) | One per top-level object, with nested structs and lists |

Both operations return JSON by default. Python and TypeScript SDKs support
Parquet starting in 4.2.7.

| Result | Python (bytes) | TypeScript (binary response) |
| --- | --- | --- |
| X-Ray | `client.documents.get_xray(document_id, format="parquet")` | `await client.documents.getXray(documentId, { format: "parquet" })` |
| Extraction | `client.documents.get_extract(document_id, format="parquet")` | `await client.documents.getExtract(documentId, { format: "parquet" })` |

For REST, set `format=parquet` in the query. For MCP, add `"format": "parquet"`
to `args` to receive an embedded resource.

If the result is too large, get the file URL from `client.documents.get(document_id)`
or `Document_get`. Follow the [download instructions](13-file-access.md#read-share-and-refresh-saved-assets).

### Manual extraction routing

Document list, lookup and detail responses may include `manualExtraction`:

| Value | Meaning |
| --- | --- |
| `true` | GroundX selected manual extraction. |
| `false` | GroundX did not select manual extraction, including a current run without a routing record. |
| Omitted | The routing method is unavailable. Do not treat omission as false. |

Routing does not establish completion or delivery. Check `extractionReady`
for final extraction availability and `deliveryStatus` for delivery.

Older servers and ingest-progress responses may omit this field. Verify
support in the installed SDK before using a generated property.

### 10.1 Two `processId`s — what each one tracks

The name `processId` (Python: `process_id`) appears twice in the API surface and the
two values are **not** equal. They identify different things:

| Where it lives | What it identifies | Used for |
|---|---|---|
| **Ingest-job process ID** — returned by `client.ingest()` as `ingest.process_id` | The ingest batch (one or more documents submitted together) | Polling with `client.documents.get_processing_status_by_id(process_id=...)` and cancelling with `client.documents.cancel_process` |
| **Document/lineage process ID** — stored on each document record (`document.process_id` here in §10) and copied to every search-result chunk (`chunk.process_id`, see `03-search.md` §1.2) | The document's lineage through the ingest pipeline | Tracing a chunk back to its parent document, and constructing OCR-map / X-Ray URLs that need both `processId` and `documentId` |

Don't compare them — `client.ingest(...).ingest.process_id` is **not** equal to
`client.documents.get(document_id=...).document.process_id`, even when they refer to
the same underlying ingest batch + document. Asserts of the form
`assert doc.document.process_id == ingest.ingest.process_id` will always fail.

In prose elsewhere in the harness, the document/chunk one is sometimes called the
*lineage process ID* to disambiguate.

### 10.2 `llmUsage`: per-document LLM token usage

`document_get` returns an `llmUsage` object with the LLM tokens the document's latest
processing run used. To answer a per-document LLM cost question, read `llmUsage` here. The
document's own `fileTokens`, when present, is the file's billing token count, not LLM
tokens, so do not use it for LLM cost. It is also distinct from the account-level
`subscription.meters.fileTokens` (see `07-customer-and-keys.md`).

```json
{
  "llmUsage": {
    "stages": {
      "translation": { "status": "unavailable" },
      "summary": { "status": "unavailable" },
      "extraction": { "status": "measured" }
    },
    "models": [
      {
        "model": "example-model",
        "keySource": "platform",
        "calls": 3,
        "inputTokens": 1200,
        "outputTokens": 300,
        "cacheReadTokens": 0,
        "cacheWriteTokens": 0
      }
    ]
  }
}
```

- **Latest run only.** `llmUsage` covers the document's latest processing task. Earlier
  runs are not included.
- **Totals can be lower than real spend, never higher.** `models` sums only the stages
  that are `measured`. A stage that is `unavailable` adds nothing, so treat the totals as
  a lower bound, not a complete spend.
- **`keySource`** says whose key paid for the calls. `platform` is the deployment's own
  key: GroundX on SaaS, the operator on-prem. `workflow` is a key the customer supplied in
  their workflow. Each `(model, keySource)` pair is one entry in `models`.
- **`inputTokens` includes the cache subsets.** `cacheReadTokens` and `cacheWriteTokens`
  are part of `inputTokens`, so do not add them again.
- **A cache count of 0 can mean "not reported".** Cache counts read 0 when the model does
  not report them, which includes self-hosted models. Do not tell a customer there was no
  caching from a 0 cache count alone.
- **Per-stage `status`.** `measured` means the stage was counted. If it made no calls,
  that is a real zero. `unavailable` means the usage could not be measured, for any
  reason. `unavailable` is not zero: do not report it as no usage.
- **A stage stays `unavailable` until its writer reports.** Translation and summary can
  read `unavailable`, and extraction is measured only when the Extract service reported.
  Copies and cache hits also read `unavailable`.
- **Single document only.** The list endpoints (`document_list`, `document_lookup`) do not return `llmUsage`. Call `document_get` per document.

**Errors:** 400 — invalid document ID; 401 — unauthorized to access that document.

## 11. document_update / PUT /v1/ingest/documents

Update mutable attributes of one or more existing documents. Updatable fields are
`fileName`, `filter`, and `searchData`. The update is asynchronous; it returns a
`processId` that can be polled via §5.

**MCP discovery:** List operations and describe `Document_update` first, then:
```json
{
  "operationId": "Document_update",
  "args": {
    "documents": [
      {
        "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49",
        "fileName": "q1-report.pdf",
        "searchData": {
          "department": "finance"
        }
      }
    ]
  }
}
```
Tool: `call_operation`

**REST:**
```http
PUT /v1/ingest/documents
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "documents": [
    {
      "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49",
      "fileName": "q1-report.pdf",
      "searchData": { "department": "finance" }
    }
  ]
}
```

**Document update object fields:**

| Wire/REST key | Python SDK attr (`DocumentUpdate`) | Required | Description |
|---|---|---|---|
| `documentId` | `document_id` | yes | UUID of the document to update. |
| `fileName` | `file_name` | no | New display name. |
| `filter` | `filter` | no | Replacement filter object (replaces existing, not merged). |
| `searchData` | `search_data` | no | Replacement searchData object (replaces existing, not merged). |

The request body also accepts two optional top-level fields (outside the `documents` array)
that apply to the entire request: `callbackUrl` and `callbackData` — see §1.4.

**Python SDK form** — pass `DocumentUpdate` instances, not plain dicts:

```python
from groundx import DocumentUpdate

client.documents.update(documents=[
    DocumentUpdate(
        document_id="9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49",
        file_name="q1-report.pdf",
        search_data={"department": "finance"},
    ),
])
```

See `references/12-python-sdk-objects.md` §2 for the full `DocumentUpdate` reference.

**Response:** Same `ingest.processId` / `ingest.status` shape as §2. Poll §5 to confirm completion.

**Errors:** 400 — invalid request type; 401 — unauthorized for that document.

## 12. documents_copy / POST /v1/ingest/copy

Copy documents from one bucket to another. Either copy specific documents by `documentIds`
or copy all documents from a source bucket with `fromBucket`. At least one of `documentIds`
or `fromBucket` must be provided.

A copy keeps the source document's processing and extraction results: it does not rerun
extraction, and it does not run the destination bucket's post-processors (including callbacks
the destination bucket configures as post-processing steps) or extraction review. The copy is
searchable whenever its source is.

**MCP discovery:** List operations and describe `Documents_copy` first, then:
```json
{
  "operationId": "Documents_copy",
  "args": {
    "toBucket": 5678,
    "documentIds": [
      "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
    ]
  }
}
```
Tool: `call_operation`

To copy all documents from a bucket:
```json
{
  "toBucket": 5678,
  "fromBucket": 1234
}
```

**REST:**
```http
POST /v1/ingest/copy
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "toBucket": 5678,
  "documentIds": ["9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"]
}
```

**Request body fields:**

| Field | Required | Description |
|---|---|---|
| `toBucket` | yes | Destination bucket ID |
| `documentIds` | no | Array of document UUIDs to copy; omit to copy all documents from `fromBucket` |
| `fromBucket` | no | Source bucket ID; copies all its documents when `documentIds` is omitted |

**Response:** Same `ingest.processId` / `ingest.status` shape as §2. Poll §5 to confirm completion.

## 13. document_delete1 / DELETE /v1/ingest/document/{documentId}

Delete a single document by its `documentId`.

**MCP discovery:** List operations and describe `Document_delete1` first, then:
```json
{
  "operationId": "Document_delete1",
  "args": {
    "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
  }
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/ingest/document/9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

**Response:** Same `ingest.processId` / `ingest.status` shape as §2.

**Errors:** 400 — invalid document ID; 401 — unauthorized to delete that document.

## 14. documents_delete / DELETE /v1/ingest/documents

Delete multiple documents in a single request. Deletion is queued asynchronously; the
response returns a `processId`.

**MCP discovery:** List operations and describe `Documents_delete` first, then:
```json
{
  "operationId": "Documents_delete",
  "args": {
    "documentIds": [
      "123e4567-e89b-12d3-a456-426614174000",
      "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
    ]
  }
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/ingest/documents?documentIds=123e4567-e89b-12d3-a456-426614174000,9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

Pass `documentIds` as a comma-separated query parameter.

**Response:** Same `ingest.processId` / `ingest.status` shape as §2.

**Errors:** 400 — invalid document ID; 401 — unauthorized to delete those documents.

## 15. document_getextract / GET /v1/ingest/document/extract/{documentId}

Retrieve extract results for a document.

**Requires** an extract workflow attached to the document, bucket, or group via
`workflow_add_to_id` or `workflow_add_to_account` *before* the document is ingested.
Without an attached workflow, this endpoint returns 404 (`We could not find extractions
for the documentId you provided`) for every document, regardless of `processLevel`.
`processLevel: full` produces the X-Ray (§16) but **does not** produce extractions on
its own.

The default JSON response is an object or an array of objects. With X-Ray
`documentParts`, result `i` belongs to part `i` in original page order. A
shared cover contributes no extra result. Other workflows may return flat
rows. See [combined PDFs](06-workflows.md#combined-pdfs).

For Parquet or large extractions, see §10.

Use `groundx:ingest` for MCP. For JSON, check `outputSchema` and read
`structuredContent` when present. On older protocols parse an array from
the JSON text block once.

**MCP discovery:** List operations and describe `Document_getExtract` first, then:
```json
{
  "operationId": "Document_getExtract",
  "args": {
    "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/document/extract/9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

**Errors:** 400 — invalid document ID; 401 — unauthorized to access that document; 404
— no extract workflow has produced output for this document.

## 16. document_getxray / GET /v1/ingest/document/xray/{documentId}

Retrieve X-Ray data for a document. X-Ray is a detailed structural analysis produced
during ingest. The default response is a freeform JSON object. For Parquet or
large X-Rays, see §10.

For a classified PDF inspect `customDocumentOutputs["doc-classify"]._workflowResult.value.combined`.
Only `documentParts` confirms a split. Each entry has inclusive, one-based
`firstPage` and `lastPage`, plus zero-based `firstChunk` and `chunkCount`
in the parent `chunks` array. The document ID stays the same.

**MCP discovery:** List operations and describe `Document_getXray` first, then:
```json
{
  "operationId": "Document_getXray",
  "args": {
    "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"
  }
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/ingest/document/xray/9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

**Errors:** 400 — invalid document ID; 401 — unauthorized to access that document.

## Failed-stage retry and saved-asset links

`POST /v1/ingest/document/{documentId}/retry` (`Document_retryFailedStage`) accepts no
body and returns 202 `{ "documentId": "DOCUMENT_ID", "status": "processing" }`.
Poll/read back the existing document; 202 is not completion. A 409 means the stage is not
eligible for retry. Do not re-ingest by default. MCP requires `groundx:ingest` and discovery.

`POST /v1/ingest/document/{documentId}/file-link` (`Documents_fileLink`) issues a saved
asset link, not bytes. Read `13-file-access.md` for selectors, expiry and bearer limitations.
The same guide owns initial ingest/crawl/local-metadata policies, document
updates (preserve the `documents` envelope), raw X-Ray versus `view=links`, and failures.
