# Coverage Checklist

Track operation-reference coverage, not deployment or release status. Normalized aliases
below identify operations; they are not all named tools. Use the default-tool list or
list/describe/call from `groundx-mcp`; multipart local ingest and customer key creation
are excluded. `13-file-access.md` covers policies, staging, sharing and expiry.

## 01-auth.md

_No individual operations — cross-cutting content._

| Done | Notes |
|---|---|
| ✓ | Written |

## 02-documents.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `document_cancelprocess` | `DELETE /v1/ingest/{processId}` |
| ✓ | `document_crawlwebsite` | `POST /v1/ingest/documents/website` |
| ✓ | `document_delete1` | `DELETE /v1/ingest/document/{documentId}` |
| ✓ | `document_get` | `GET /v1/ingest/document/{documentId}` |
| ✓ | `document_getextract` | `GET /v1/ingest/document/extract/{documentId}` |
| ✓ | `document_getprocesses` | `GET /v1/ingest` |
| ✓ | `document_getprocessingstatusbyid` | `GET /v1/ingest/{processId}` |
| ✓ | `document_getxray` | `GET /v1/ingest/document/xray/{documentId}` |
| ✓ | `document_ingestlocal` | `POST /v1/ingest/documents/local` |
| ✓ | `document_ingestremote` | `POST /v1/ingest/documents/remote` |
| ✓ | `document_list` | `GET /v1/ingest/documents` |
| ✓ | `document_lookup` | `GET /v1/ingest/documents/{id}` |
| ✓ | `document_update` | `PUT /v1/ingest/documents` |
| ✓ | `documents_copy` | `POST /v1/ingest/copy` |
| ✓ | `documents_delete` | `DELETE /v1/ingest/documents` |

| ✓ | `document_retryfailedstage` (discovery) | `POST /v1/ingest/document/{documentId}/retry` |
| ✓ | `documents_filelink` (discovery) | `POST /v1/ingest/document/{documentId}/file-link` |

## 03-search.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `search_content` | `POST /v1/search/{id}` |
| ✓ | `search_documents` | `POST /v1/search/documents` |

## 04-buckets.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `bucket_create` | `POST /v1/bucket` |
| ✓ | `bucket_delete` | `DELETE /v1/bucket/{bucketId}` |
| ✓ | `bucket_get` | `GET /v1/bucket/{bucketId}` |
| ✓ | `bucket_list` | `GET /v1/bucket` |
| ✓ | `bucket_update` | `PUT /v1/bucket/{bucketId}` |

| ✓ | `buckets_fileupload` (discovery) | `POST /v1/bucket/{bucketId}/file-upload` |

## 05-groups.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `group_addbucket` | `POST /v1/group/{groupId}/bucket/{bucketId}` |
| ✓ | `group_create` | `POST /v1/group` |
| ✓ | `group_delete` | `DELETE /v1/group/{groupId}` |
| ✓ | `group_get` | `GET /v1/group/{groupId}` |
| ✓ | `group_list` | `GET /v1/group` |
| ✓ | `group_removebucket` | `DELETE /v1/group/{groupId}/bucket/{bucketId}` |
| ✓ | `group_update` | `PUT /v1/group/{groupId}` |

## 06-workflows.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `workflow_add_to_account` | `POST /v1/workflow/relationship` |
| ✓ | `workflow_add_to_id` | `POST /v1/workflow/relationship/{id}` |
| ✓ | `workflow_create` | `POST /v1/workflow` |
| ✓ | `workflow_delete` | `DELETE /v1/workflow/{id}` |
| ✓ | `workflow_get` | `GET /v1/workflow/{id}` |
| ✓ | `workflow_get_account` | `GET /v1/workflow/relationship` |
| ✓ | `workflow_list` | `GET /v1/workflow` |
| ✓ | `workflow_remove_from_account` | `DELETE /v1/workflow/relationship` |
| ✓ | `workflow_remove_from_id` | `DELETE /v1/workflow/relationship/{id}` |
| ✓ | `workflow_update` | `PUT /v1/workflow/{id}` |
| ✓ | `workflow_validate` | `POST /v1/workflow/validate` |
| ✓ | REST/SDK only, excluded from customer MCP | `POST /v1/workflow/replay` |

For replay inputs and limits, see [Replay one custom step](../../groundx-extraction-workflows/references/prompt-improvement-loop.md#replay-one-custom-step).

## 07-customer-and-keys.md

| Done | MCP Tool | REST |
|---|---|---|
| ✓ | `apikey_create` (customer MCP excluded) | `POST /v1/apikey` |
| ✓ | `apikey_delete` | `DELETE /v1/apikey/{apiKey}` |
| ✓ | `apikey_list` | `GET /v1/apikey` |
| ✓ | `apikey_update` | `PUT /v1/apikey/{apiKey}` |
| ✓ | `customer_update` (discovery) | `PUT /v1/customer` |
| ✓ | `customer_get` | `GET /v1/customer` |
| ✓ | `customer_getusage` (discovery) | `GET /v1/customer/usage` |
| ✓ | `health_list` | `GET /v1/health` |
| ✓ | `health_get` | `GET /v1/health/{service}` |

## 08-errors-and-limits.md

_No individual operations — cross-cutting content._

| Done | Notes |
|---|---|
| ✓ | Written |
