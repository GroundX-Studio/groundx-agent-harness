# GroundX Agent Harness Skill Routing

Use this file as the public installed-agent routing tree. Pick the first-entry skill
here, then open that skill's `SKILL.md` and follow its reference map.

Apply [`RESPONSE_STYLE.md`](./RESPONSE_STYLE.md) to everything you write to a person:
lead with the answer, keep it brief, use plain English, and omit internal harness
logistics unless they are the work. This holds for every surface, including chat,
tickets, PR notes, code review, install guides, and RFP responses.

For external Valantor and GroundX artifacts, add the external-writing section in
`RESPONSE_STYLE.md` on top of those base rules. When both Harness plugins are
available, defer to the Studio counterpart for overlapping product and master-brand
GTM work. This public Harness remains the owner when Studio is not installed.

A bare sales-artifact request such as a battlecard, one-pager, or intro deck
defaults to `product-brand-gtm`. Use `master-brand-gtm` only when the request
explicitly names Valantor company positioning, category work, an investor or
board audience, an analyst briefing, or Outcome Plug-in strategy.

## Debugging And Triage

When the harness itself is the problem, Start with `harness-feedback`. That covers
guidance contradicted by what you observe, a skill silent on a subject it claims,
a listed tool that is absent, and a user correcting a claim an agent made from a
reference. Reporting is the outcome; the harness is fixed elsewhere.

Start with the skill that owns the broken surface. Collect identifiers, current status,
error text, and the smallest evidence bundle before proposing a fix, rerun, repair, or
handoff.

| Symptom | Start with | Collect first |
| --- | --- | --- |
| Stuck document, ingest status, missing process progress, document lookup | `groundx-api` | process ID, document ID, bucket/group ID, callback or status response, visible errors |
| Empty search, bad citations, unexpected source page, RAG answer issue | `groundx-api` | bucket/group/search target, query, result IDs, source citation payload, response shape |
| Missing extract output, wrong field, X-Ray/raw extract mismatch | `groundx-extraction-workflows` | run directory, process ID, document ID, workflow ID, output JSON, X-Ray, expected answer |
| MCP auth failure, missing tool, scope mismatch, operation not exposed | `groundx-mcp` | client name, MCP URL, auth mode, visible tools, scope, exact error |
| SDK usage from another repo | `groundx-api` | SDK language, operation, request/response shape, auth path |
| SDK contribution inside `eyelevelai/groundx-python` | `groundx-python` | repo path, generated vs handwritten boundary, failing test, SDK version |
| GroundX backend pod, Helm, values.yaml, Kubernetes runtime failure | `groundx-on-prem` | deployment mode, values file, namespace, pod/log/status evidence, cluster constraints |
| Architecture-layer ambiguity or "where in the system is this failing?" | `groundx-architecture` | symptom, user-visible surface, known component/status IDs, deployment mode |
| Harness guidance that is wrong, missing, or misleading: a documented endpoint or field that does not behave as described, a listed tool that is absent, a skill silent on a subject it claims, or a user correcting a skill-derived claim | `harness-feedback` | which skill or reference said it, what you observed instead, and what you were trying to do |

When the next step requires hosted-service operator access, stop at a sanitized evidence
bundle and ask the user to involve GroundX operations. Do not invent private cloud
commands, database checks, queue repairs, or production repair steps from public docs.

## GroundX MCP Setup And Tools

Start with `groundx-mcp` for connecting an AI assistant or MCP client to the GroundX MCP
server: per-client setup (Claude Code CLI, Claude Desktop, Codex CLI, Codex Desktop,
Cursor, Replit), the default tool reference, advanced operation discovery, auth and scope
troubleshooting, migration from old tool names, and getting the Agent Harness plugin itself. It is standalone; use `groundx-api`
for REST endpoint semantics and SDK setup once MCP is connected.

## GroundX API Work

Start with `groundx-api` for customer-scoped GroundX API behavior: authentication,
document ingest, search, grounded answers, buckets, groups, workflows, status polling,
source retrieval, extraction retrieval, and SDK or REST fallback. For MCP client setup
and the MCP tool reference, see `groundx-mcp`.

## Structured Extraction Work

Start with `groundx-extraction-workflows` for schema-first extraction: drafting or
iterating extraction YAML, compiling workflow JSON, comparing output to ground truth,
debugging fields, selecting extractors by page or document type, carrying statement units
into later tables, or planning a serious extraction pilot. It delegates platform API
execution back to `groundx-api`.

## GroundX Deployment

Start with `groundx-on-prem` for deployment planning, values.yaml authoring, cluster
sizing, air-gapped operation, OpenShift, upgrades, monitoring, troubleshooting, OCR mode,
summary engine selection, and Kubernetes operational questions.

## Architecture Questions

Start with `groundx-architecture` for how GroundX works, pipeline shape, trust model,
data residency, observability, system components, and technical due diligence facts.
Use `groundx-on-prem` for deployment-specific runbooks and `groundx-api` for endpoint
behavior.

## Product And Company Messaging

Start with `product-brand-gtm` for GroundX product positioning, value propositions,
proof points, buyer framing, objections, and product-level copy. Start with
`master-brand-gtm` for Valantor company/category framing, Visual Intelligence,
AI-plus-humans accountability, and master-brand value props.
