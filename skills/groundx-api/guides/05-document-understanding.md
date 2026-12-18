# Document Understanding (X-Ray)

Read `../references/13-file-access.md` before fetching protected source assets. Raw X-Ray/extract are immutable evidence; authenticated `?view=links` is a refreshed presentation copy. Stable protected URLs require header auth; browser views need an authenticated backend proxy or a bounded native share grant.


How to access X-Ray — GroundX's structural document analysis — and when to use it
instead of, or alongside, plain search.

X-Ray makes GroundX useful beyond RAG. You can ingest documents and consume X-Ray
output entirely without running a search query — for e-discovery pipelines, compliance
workflows, structured extraction workflows, or any application that needs a complete
structural parse of a document rather than ranked retrieval.

> **SDK version requirement:** X-Ray support requires Python SDK ≥ 1.3.19 or
> TypeScript SDK ≥ 1.3.24. Older SDK versions do not include X-Ray support.

## 1. What X-Ray is

Every document ingested by GroundX is automatically processed by the X-Ray parser.
X-Ray is not a text splitter. The pipeline works in four stages:

1. **Element detection** — a bespoke vision model identifies structural elements
   on each page: paragraphs, tables, figures, forms, headers, and footers.
2. **OCR and reformatting** — advanced OCR extracts text from each element and
   a repair pipeline converts tables, multi-column layouts, and forms into
   clean, LLM-readable text. Extraneous content (headers, footers, page numbers)
   is removed.
3. **Semantic chunking** — elements are grouped into chunks at natural idea
   boundaries, not at fixed character counts. Each chunk is a complete semantic
   unit — a paragraph, a table, a figure — rather than an arbitrary slice.
4. **Re-contextualization** — each chunk is enriched with a `sectionSummary`
   and the document-level `fileSummary` and `fileKeywords`, making every chunk
   self-contained for retrieval. A chunk returned by search carries its own
   context rather than depending on surrounding chunks.

X-Ray produces a detailed structural analysis of the document, including:

- A document-level summary and keyword list
- Per-page layout analysis with bounding boxes
- Semantic chunk extraction with content type classification (paragraph, table, figure)
- LLM-optimized rewrites of each chunk (`suggestedText`)
- JSON and narrative representations of tables and figures
- Section-level contextual summaries

X-Ray runs as part of the default `processLevel: full` ingest path — there is no
separate API call to trigger it. `processLevel: full` keeps GroundX agentic reprocessing
enabled: after OCR / text extraction and chunking, GroundX enriches the document with
the summaries, keywords, instructions, and workflow outputs that make X-Ray and search
useful. The result is available after the ingest `status` reaches `complete`.

If a document is ingested with `processLevel: none`, GroundX still performs OCR / text
extraction and basic chunking, but skips the agentic reprocessing that produces enriched
X-Ray-style summaries and workflow outputs.

## 1.1 Intermediate processing artifacts

X-Ray is the final, supported form of the document — it's what `document_getxray`
returns and what consumers should normally read. But the pipeline produces three
intermediate JSON files along the way that are exposed at well-known URLs on
EyeLevel-hosted storage. They are not part of the public API contract — schemas
can change without notice — but they are useful when an evaluator, debugger, or
auditor needs to inspect a specific stage of the processing pipeline.

| Artifact | Stage produced | What it contains |
|---|---|---|
| **MAP** | After layout detection + OCR (stages 1–2) | Per-page structural map: every detected element, its bounding box, and its raw OCR text. The first machine-readable form of the document. |
| **Enriched chunks** | After semantic chunking + re-contextualization (stages 3–4) | Chunks at semantic boundaries, each enriched with `sectionSummary`, document-level `fileSummary`, and `fileKeywords`. |
| **JSONL** | After reformatting for the search index | The final, line-delimited JSON form ingested into the vector and inverted indices — the format the search engine actually reads. |
| **X-Ray** | Aggregated final form | The structural payload returned by `document_getxray` — document-level summary, parsed pages and elements, semantic chunks, links to source, page images. The supported public surface. |

### URL templates

Substitute `{processId}`, `{documentId}`, and `{bucketId}` from any
ingest/search/lookup response:

```
MAP       https://upload.eyelevel.ai/layout/processed/{processId}/{documentId}-118-map.json
ENRICHED  https://upload.eyelevel.ai/layout/processed/{processId}/{documentId}-enriched.json
JSONL     https://upload.eyelevel.ai/gpt3/model/{bucketId}/{documentId}.answers.jsonl
```

`processId` is returned by every ingest operation (§2 / §3 in 02-documents.md).
`documentId` is on the document record (§10 in 02-documents.md) and on every
search result chunk (§1.2 in 03-search.md). `bucketId` is on the document record
and on search results.

### When to reach for each form

- **Use X-Ray for production document inspection.** It exposes semantic chunks
  and document-level context when available. Use `document_getxray` or the
  `xrayUrl` field on `document_get`.
- **Inspect MAP** when investigating layout-detection or OCR quality — wrong
  bounding boxes, dropped elements, garbled OCR. The MAP shows what the parser
  saw before any chunking or re-contextualization happened.
- **Inspect Enriched chunks** when investigating chunk boundaries, agentic
  enrichment, or section-summary quality. This is where chunk-shape decisions
  are made and where re-contextualization runs.
- **Inspect JSONL** when reproducing what the search engine actually has
  indexed — the same chunks reformatted for the index. Handy when search
  results disagree with what an evaluator expects from looking at X-Ray.
- **Use X-Ray (or its `xrayUrl`)** for everything else.

The intermediate URLs return raw JSON over HTTPS; auth is the same `X-API-Key`
header used elsewhere in the API.

## 2. Search vs. X-Ray — when to use each

| Need | Use |
|---|---|
| Answer a user's question from document content | `search_content` — it's faster and returns ranked, relevant chunks |
| Inspect the full structure of a specific document | `document_getxray` |
| Extract all tables or figures from a document | `document_getxray` — filter chunks by `contentType` |
| Build a document outline or chapter map | `document_getxray` — walk top-level `chunks[]` using `sectionSummary` and `pageNumbers` |
| Verify what was extracted from a specific page | `document_getxray` — filter top-level `chunks[]` by `pageNumbers` (or use `documentPages[n].chunks` for that page's bounding boxes) |
| Get document-level metadata (summary, keywords, page images) | `document_getxray` |

Use `search_content` for retrieval. Use `document_getxray` when you need the full
structural picture of a document, need to enumerate all elements of a specific type,
or need spatial/layout information.

## 3. Getting the documentId

`document_getxray` requires a `documentId` (UUID). Obtain it from:

- The ingest response `progress.complete.documents[n].documentId` after polling to
  `complete`
- `document_list` → `documents[n].documentId`
- `document_lookup` filtered by `bucketId`, `groupId`, or `processId`
- `document_get` by a known `documentId`

The `document_get` response can include `xrayUrl`. Follow the
[File access and sharing guide](https://docs.groundx.ai/documentation/fundamentals/file-access-and-sharing)
when fetching it. A protected `?view=links` URL returns X-Ray JSON with fresh
links to assets. For stored bytes, use the raw X-Ray download.

## 4. Calling document_getxray

**MCP:**
```json
{ "documentId": "9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49" }
```
Tool: `document_getxray`

**REST:**
```http
GET /v1/ingest/document/xray/9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49
X-API-Key: YOUR_API_KEY
```

See §16 in 02-documents.md for the operation reference.

**Errors:** 400 — invalid document ID format; 401 — API key lacks access to this
document.

## 5. X-Ray response

The REST endpoint returns a JSON object. Use top-level `chunks` to read each
semantic chunk once. Treat the fields below as optional when reading across
different formats and workflows. The
[Document Understanding guide](https://docs.groundx.ai/documentation/guides/x-ray-document-parsing)
shows an example.

| Location | Fields and use |
|---|---|
| Document | `fileName`, `fileType`, `language`, and `sourceUrl` identify the source. `fileSummary` and `fileKeywords` can provide document-level context. |
| `chunks[]` | `chunk` identifies the semantic chunk. `contentType` is an array of labels. `pageNumbers` describes its page coverage. Look for the label you need anywhere in `contentType`. |
| `chunks[].boundingBoxes[]` | Join each box to its displayed page via `pageNumber`. Use the four corner coordinates and the page's dimensions. `corrected` can indicate that GroundX adjusted the box. A chunk can have multiple boxes on a page and across pages. |
| `documentPages[]` | Use the one-based `pageNumber`, `pageUrl`, `height`, and `width` for page rendering. Page-level chunks can repeat a top-level chunk with only that page's boxes. |
| Custom workflow outputs | `customChunkOutputs` and `customSectionOutputs` live on chunks. `customDocumentOutputs` lives on the document. Each map is keyed by workflow step name. |

## 6. Reading text, tables, and figures

- **`text`** contains extracted text when available and may be empty. Table text
  can be flattened. **`suggestedText`** contains text prepared for model input when
  the workflow supplies it. **`sectionSummary`** can repeat across chunks in the
  same section.
- **`json`** is an optional array of objects. Paragraph chunks can include an
  object with a `contents` array of text blocks. Table and figure chunks can
  include descriptive metadata and data. Inspect each object's keys. Saved
  table output can contain data in the first object, and an enriched table
  may omit `json` entirely.
- **`narrative`** is optional prose split into strings. A table or figure can
  have a different number of narrative strings and JSON objects. Read the
  arrays independently.
- **`multimodalUrl`** is an optional image link for a chunk. Use it for
  image-based verification when present.

For structured workflow results downstream applications should consume, use
the extraction endpoint in §8.

## 7. File types and X-Ray availability

Formats such as CSV, TSV, XLSX, JSON, and TXT skip visual layout analysis.
Handle missing or empty page images and bounding boxes. Text and summaries
depend on the file and processing workflow. See §2 in
[Ingest patterns](02-ingest-patterns.md) for the file type list.

## 8. Extract results (document_getextract)

`document_getextract` returns structured extraction results produced by an attached
extract workflow. Extraction is separate from X-Ray: X-Ray is the structural document
understanding payload, while extract results are workflow-defined fields and values.

Attach the extract workflow to the account, bucket, group, or document before ingesting
the document. Without that workflow, `document_getextract` returns 404 even when the
document used the default `processLevel: full`. `processLevel: full` is still the right
processing depth for extraction because it keeps GroundX's agentic reprocessing enabled;
`processLevel: none` skips that reprocessing and should not be used for extraction
workflows.

With `groundx:ingest`, inspect `describe_operation` for `Document_getExtract`
and `Document_getXray`. Use `call_operation` for the extraction.

```json
{"operationId":"Document_getExtract","args":{"documentId":"9f7c11a6-24b8-4d52-a9f3-90a7e70a9e49"}}
```

REST, Python `client.documents.get_extract(document_id=...)`, TypeScript
`client.documents.getExtract(id)` and MCP return the same JSON value.
An ordinary invoice might return `{"invoice":{"number":"A"}}`. A shared
cover followed by two invoices on pages 2 to 3 and 4 to 6 returns
`[{"invoice":{"number":"A"}},{"invoice":{"number":"B"}}]`. Check
`documentParts` in X-Ray before treating an array as separate documents.
On MCP 2026-07-28 read `structuredContent`. Older clients receive arrays as
JSON text. Parse it once.

See §15 in 02-documents.md for the operation reference. Use `groundx-extraction-workflows` first
for schema-first extraction authoring, then return here for workflow registration,
document ingest, polling, and extraction retrieval semantics. See `guides/09-workflows.md`
for the workflow processing pipeline.
