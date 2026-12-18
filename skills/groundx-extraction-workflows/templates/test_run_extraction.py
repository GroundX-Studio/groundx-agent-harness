"""Tests for the live extraction runner helpers.

These tests use fake SDK clients so they stay offline. They guard the runner
contracts that matter for user-facing live runs: failed document progress must
not be reported as success, and raw GroundX extract artifacts must stay separate
from local X-Ray diagnostics.
"""

import os
import sys
import types
import json
import importlib
import gzip

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

groundx_module = None
try:
    import groundx as groundx_module  # noqa: F401
    import groundx.extract  # noqa: F401
except Exception:
    groundx_stub = types.ModuleType("groundx")
    groundx_stub.Document = object
    groundx_stub.GroundX = object
    sys.modules["groundx"] = groundx_stub
else:
    groundx_module.Document = getattr(groundx_module, "Document", object)
    groundx_module.GroundX = getattr(groundx_module, "GroundX", object)

import run_extraction  # noqa: E402


class RecordingLog:
    def __init__(self):
        self.events = []

    def event(self, name, **kwargs):
        self.events.append({"event": name, **kwargs})


def ns(**kwargs):
    return types.SimpleNamespace(**kwargs)


def source_snapshot(*args, **kwargs):
    return {
        "workflow": {"custom_steps": []},
    }, "workflow:\n  custom_steps: []\n"


class ExplodingWorkflows:
    def create(self, **kwargs):
        raise AssertionError("resume must not create workflows")

    def add_to_id(self, **kwargs):
        raise AssertionError("resume must not attach workflows")

    def add_to_account(self, **kwargs):
        raise AssertionError("resume must not mutate account defaults")


class ExplodingBuckets:
    def create(self, **kwargs):
        raise AssertionError("resume must not create buckets")


class ResumeGroundX:
    def __init__(self, **kwargs):
        self.workflows = ExplodingWorkflows()
        self.buckets = ExplodingBuckets()
        self.documents = ns(
            get_processing_status_by_id=self.get_processing_status_by_id,
            get_xray=lambda document_id: {"chunks": []},
            get_extract=lambda document_id: {"statement": {"account_number": "A-1"}},
        )

    def ingest(self, **kwargs):
        raise AssertionError("resume must not ingest documents")

    def get_processing_status_by_id(self, process_id):
        assert process_id == "process-1"
        return ns(
            ingest=ns(
                status="complete",
                progress=ns(
                    complete=ns(documents=[ns(document_id="doc-1")]),
                    processing=ns(documents=[]),
                    errors=ns(total=0, documents=[]),
                ),
            )
        )


class ResumeNoRawGroundX(ResumeGroundX):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.documents.get_extract = lambda document_id: {}
        self.documents.get_xray = lambda document_id: {
            "chunks": [
                {
                    "customChunkOutputs": {
                        "statement_fields": {"account_number": "A-1"}
                    }
                }
            ]
        }


class ResumeNoRawChargesGroundX(ResumeGroundX):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.documents.get_extract = lambda document_id: {}
        self.documents.get_xray = lambda document_id: {
            "chunks": [
                {
                    "customChunkOutputs": {
                        "charge_fields": [
                            {"description": "Service fee", "amount": "10.00"},
                            {"description": "Service fee", "amount": "10.00"},
                        ]
                    }
                }
            ]
        }


class ResumeErrorGroundX(ResumeGroundX):
    def get_processing_status_by_id(self, process_id):
        assert process_id == "process-1"
        return ns(
            ingest=ns(
                status="complete",
                progress=ns(
                    complete=ns(documents=[]),
                    processing=ns(documents=[]),
                    errors=ns(
                        documents=[
                            ns(
                                document_id="doc-1",
                                status_message="file too large for this subscription",
                            )
                        ]
                    ),
                ),
            )
        )


class FreshNoRawGroundX(ResumeNoRawGroundX):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.workflows = ns(add_to_id=lambda **kwargs: ns(ok=True))
        self.buckets = ns(create=lambda **kwargs: ns(bucket=ns(bucket_id=101)))

    def ingest(self, **kwargs):
        return ns(ingest=ns(process_id="process-1"))


class DelegatedGroundX:
    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.calls = []
        self.workflows = ns(
            create=self._workflow_create,
            add_to_account=self._workflow_add_to_account,
            add_to_id=self._workflow_add_to_id,
            delete=self._workflow_delete,
        )
        self.buckets = ns(create=self._bucket_create)
        self.documents = ns(
            get_processing_status_by_id=self._status,
            get_xray=self._xray,
            get_extract=self._extract,
        )
        self.customer = ns(get=self._customer_get)

    def _record(self, op, **kwargs):
        self.calls.append((op, kwargs))

    def _workflow_create(self, **kwargs):
        self._record("workflow_create", **kwargs)
        return ns(workflow=ns(workflow_id="workflow-1"))

    def _workflow_add_to_account(self, **kwargs):
        self._record("workflow_add_to_account", **kwargs)
        return ns(ok=True)

    def _workflow_add_to_id(self, **kwargs):
        self._record("workflow_add_to_id", **kwargs)
        return ns(ok=True)

    def _workflow_delete(self, **kwargs):
        self._record("workflow_delete", **kwargs)
        return ns(ok=True)

    def _bucket_create(self, **kwargs):
        self._record("bucket_create", **kwargs)
        return ns(bucket=ns(bucket_id=101))

    def ingest(self, **kwargs):
        self._record("ingest", **kwargs)
        return ns(ingest=ns(process_id="process-1"))

    def _status(self, **kwargs):
        self._record("status", **kwargs)
        return ns(
            ingest=ns(
                status="complete",
                progress=ns(
                    complete=ns(documents=[ns(document_id="doc-1")]),
                    processing=ns(documents=[]),
                    errors=ns(total=0, documents=[]),
                ),
            )
        )

    def _xray(self, **kwargs):
        self._record("xray", **kwargs)
        return {"chunks": []}

    def _extract(self, **kwargs):
        self._record("extract", **kwargs)
        return {"statement": {"account_number": "A-1"}}

    def _customer_get(self, **kwargs):
        self._record("customer_get", **kwargs)
        return ns(customer=ns(subscription=ns(meters=None)))


def test_delegated_run_reuses_one_customer_request_options_for_every_sdk_call(tmp_path, monkeypatch):
    created_clients = []

    class CapturingGroundX(DelegatedGroundX):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            created_clients.append(self)

    monkeypatch.delenv("GROUNDX_API_KEY", raising=False)
    monkeypatch.setenv("PARTNER_API_KEY", "partner-key")
    monkeypatch.setenv("CUSTOMER_USERNAME", "customer-b")
    monkeypatch.setattr(run_extraction, "GroundX", CapturingGroundX)
    monkeypatch.setattr(run_extraction, "Document", lambda **kwargs: kwargs)
    monkeypatch.setattr(run_extraction, "count_pdf_pages", lambda path: 1)
    monkeypatch.setattr(run_extraction, "_source_snapshot", source_snapshot)
    monkeypatch.setattr(run_extraction, "_validate", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--yaml",
            "prompt.yaml",
            "--pdf",
            "sample.pdf",
            "--out",
            str(tmp_path),
            "--bucket-name",
            "bucket",
            "--add-to-account",
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    assert run_extraction.main() == 0

    gx = created_clients[0]
    expected = {"additional_headers": {"X-Customer-Key": "customer-b"}}
    assert gx.init_kwargs["api_key"] == "partner-key"
    assert [name for name, _ in gx.calls] == [
        "customer_get",
        "workflow_create",
        "workflow_add_to_account",
        "bucket_create",
        "workflow_add_to_id",
        "ingest",
        "status",
        "xray",
        "extract",
        "customer_get",
    ]
    assert all(kwargs.get("request_options") == expected for _, kwargs in gx.calls)


@pytest.mark.parametrize("upload_api", [None, "https://api.eyelevel.ai/upload/file"])
def test_real_sdk_ingest_keeps_customer_selector_off_object_store_upload(tmp_path, monkeypatch, upload_api):
    if groundx_module is None or getattr(groundx_module, "GroundX", object) is object:
        pytest.skip("groundx SDK is not installed")

    import httpx
    import inspect

    sdk_ingest = importlib.import_module("groundx.ingest")
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\nfixture\n")
    presign_calls = []
    upload_calls = []
    ingest_calls = []

    class FakeResponse:
        def __init__(self, *, payload=None, status_code=200, headers=None):
            self._payload = payload
            self.status_code = status_code
            self.headers = headers or {}
            self.text = ""

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def fake_presign_get(url, params=None, **kwargs):
        presign_calls.append({"url": url, "params": params, **kwargs})
        return FakeResponse(
            payload={
                "URL": "https://objects.example.test/sample.pdf?signature=test",
                "Header": {"Content-Type": "application/pdf"},
            }
        )

    def fake_object_store_put(url, *, data, headers, timeout, **kwargs):
        assert kwargs.get("allow_redirects", False) is False
        upload_calls.append(
            {"url": url, "data": data, "headers": headers, "timeout": timeout}
        )
        return FakeResponse()

    issuance_calls = []

    def issue_upload(request):
        issuance_calls.append(request)
        assert request.headers["X-API-Key"] == "partner-key"
        assert request.headers["X-Customer-Key"] == "customer-b"
        if request.method == "GET":
            assert upload_api is not None
            assert request.url == "https://api.example.test/v1/bucket/101"
            return httpx.Response(200, json={"bucket": {"bucketId": 101, "name": "public", "effectiveFileAccess": {"mode": "public", "urlTtlSeconds": 300}}})
        assert request.url == "https://api.example.test/v1/bucket/101/file-upload"
        assert request.method == "POST"
        body = json.loads(request.content)
        assert body["fileName"] == "sample.pdf"
        assert body["fileType"] == "pdf"
        assert body.get("fileAccess") is None
        return httpx.Response(201, json={
            "uploadId": "upload-1",
            "uploadUrl": "https://objects.example.test/sample.pdf?signature=test",
            "hostedUrl": "https://objects.example.test/sample.pdf",
            "method": "PUT",
            "headers": {"Content-Type": "application/pdf"},
            "expiresAt": "2099-01-01T00:00:00Z",
            "effectiveFileAccess": {"mode": "public", "urlTtlSeconds": 300},
        })

    transport = httpx.Client(transport=httpx.MockTransport(issue_upload))
    client = groundx_module.GroundX(api_key="partner-key", base_url="https://api.example.test", httpx_client=transport)
    default_upload_api = inspect.signature(client.ingest).parameters["upload_api"].default
    uses_bucket_issuer = upload_api is None and default_upload_api is None

    def fake_ingest_remote(**kwargs):
        ingest_calls.append(kwargs)
        return ns(ingest=ns(process_id="process-1"))

    monkeypatch.setattr(sdk_ingest.requests, "get", fake_presign_get)
    monkeypatch.setattr(sdk_ingest.requests, "put", fake_object_store_put)
    monkeypatch.setattr(client.documents, "ingest_remote", fake_ingest_remote)

    request_options = {
        "additional_headers": {"X-Customer-Key": "customer-b"}
    }
    result = client.ingest(
        documents=[
            groundx_module.Document(
                bucket_id=101,
                file_name="sample.pdf",
                file_path=str(pdf_path),
                file_type="pdf",
                process_level="full",
            )
        ],
        request_options=request_options,
        **({"upload_api": upload_api} if upload_api else {}),
    )
    transport.close()

    assert result.ingest.process_id == "process-1"
    if uses_bucket_issuer:
        assert len(issuance_calls) == 1
        assert presign_calls == []
    else:
        assert all(request.method == "GET" for request in issuance_calls)
        assert presign_calls == [
            {
                "url": "https://api.eyelevel.ai/upload/file",
                "params": {"name": "sample.pdf", "type": "pdf"},
            }
        ]
    assert upload_calls[0]["url"].startswith("https://objects.example.test/")
    assert upload_calls[0]["data"] == b"%PDF-1.4\nfixture\n"
    assert upload_calls[0]["headers"] == {"Content-Type": "application/pdf"}
    assert all(
        name.lower() != "x-customer-key"
        for name in upload_calls[0]["headers"]
    )
    assert ingest_calls[0]["request_options"] is request_options


def test_cross_owner_attachment_records_the_http_400_and_does_not_ingest(tmp_path, monkeypatch):
    message = (
        "Workflow and bucket must belong to the same customer. "
        "Create the workflow in the bucket customer's context before attaching it."
    )
    created_clients = []

    class AttachmentRejectedGroundX(DelegatedGroundX):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.workflows.add_to_id = self._reject_attachment
            created_clients.append(self)

        def _reject_attachment(self, **kwargs):
            self._record("workflow_add_to_id", **kwargs)
            raise RuntimeError(f"HTTP 400: {message}")

    monkeypatch.delenv("GROUNDX_API_KEY", raising=False)
    monkeypatch.setenv("PARTNER_API_KEY", "partner-key")
    monkeypatch.setenv("CUSTOMER_USERNAME", "customer-b")
    monkeypatch.setattr(run_extraction, "GroundX", AttachmentRejectedGroundX)
    monkeypatch.setattr(run_extraction, "Document", lambda **kwargs: kwargs)
    monkeypatch.setattr(run_extraction, "count_pdf_pages", lambda path: 1)
    monkeypatch.setattr(run_extraction, "_source_snapshot", source_snapshot)
    monkeypatch.setattr(run_extraction, "_validate", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--yaml",
            "prompt.yaml",
            "--pdf",
            "sample.pdf",
            "--out",
            str(tmp_path),
            "--bucket-name",
            "bucket",
        ],
    )

    with pytest.raises(RuntimeError, match="HTTP 400"):
        run_extraction.main()

    events = [json.loads(line) for line in (tmp_path / "run.log").read_text().splitlines()]
    assert any(
        event["event"] == "workflow.add_to_bucket.failed" and event["error"] == f"HTTP 400: {message}"
        for event in events
    )
    assert "ingest" not in [name for name, _ in created_clients[0].calls]
    assert next(
        kwargs for name, kwargs in created_clients[0].calls if name == "workflow_delete"
    )["request_options"] == {"additional_headers": {"X-Customer-Key": "customer-b"}}


def test_poll_fails_when_progress_errors_exist_even_if_status_is_complete():
    rl = RecordingLog()
    status = ns(
        ingest=ns(
            status="complete",
            progress=ns(
                complete=ns(documents=[]),
                processing=ns(documents=[]),
                errors=ns(
                    documents=[
                        ns(
                            document_id="doc-1",
                            status_message="file is too large to process for this subscription level",
                        )
                    ]
                ),
            ),
        )
    )
    gx = ns(
        documents=ns(
            get_processing_status_by_id=lambda process_id: status,
        )
    )

    with pytest.raises(SystemExit, match="document errors"):
        run_extraction._poll(gx, "process-1", interval=0, max_polls=1, rl=rl)

    assert any(event["event"] == "ingest.failed" for event in rl.events)


def test_poll_fails_when_progress_errors_total_is_nonzero_without_documents():
    rl = RecordingLog()
    status = ns(
        ingest=ns(
            status="complete",
            progress=ns(
                complete=ns(documents=[ns(document_id="doc-1")]),
                processing=ns(documents=[]),
                errors=ns(total=1, documents=[]),
            ),
        )
    )
    gx = ns(
        documents=ns(
            get_processing_status_by_id=lambda process_id: status,
        )
    )

    with pytest.raises(SystemExit, match="1 document error"):
        run_extraction._poll(gx, "process-1", interval=0, max_polls=1, rl=rl)

    assert any(event["event"] == "ingest.failed" for event in rl.events)


def test_poll_fails_when_complete_status_has_no_document_id():
    rl = RecordingLog()
    status = ns(
        ingest=ns(
            status="complete",
            progress=ns(
                complete=ns(documents=[]),
                processing=ns(documents=[]),
                errors=ns(documents=[]),
            ),
        )
    )
    gx = ns(
        documents=ns(
            get_processing_status_by_id=lambda process_id: status,
        )
    )

    with pytest.raises(SystemExit, match="no completed document ID"):
        run_extraction._poll(gx, "process-1", interval=0, max_polls=1, rl=rl)

    assert any(event["event"] == "ingest.failed" for event in rl.events)


def test_poll_retries_transient_status_errors_before_terminal_status():
    rl = RecordingLog()
    calls = {"count": 0}

    def status_after_timeout(process_id):
        assert process_id == "process-1"
        calls["count"] += 1
        if calls["count"] == 1:
            raise TimeoutError("temporary status timeout")
        return ns(
            ingest=ns(
                status="complete",
                progress=ns(
                    complete=ns(documents=[ns(document_id="doc-1")]),
                    processing=ns(documents=[]),
                    errors=ns(total=0, documents=[]),
                ),
            )
        )

    gx = ns(documents=ns(get_processing_status_by_id=status_after_timeout))

    document_id = run_extraction._poll(
        gx,
        "process-1",
        interval=0,
        max_polls=2,
        rl=rl,
    )

    assert document_id == "doc-1"
    assert calls["count"] == 2
    poll_errors = [event for event in rl.events if event["event"] == "ingest.poll_error"]
    assert poll_errors == [
        {
            "event": "ingest.poll_error",
            "poll": 1,
            "error_type": "TimeoutError",
            "error": "temporary status timeout",
        }
    ]


def test_poll_timeout_writes_actionable_summary_and_bounded_history(tmp_path):
    rl = RecordingLog()
    history_path = tmp_path / "timeout_history.json"
    history_path.write_text(json.dumps([{"attempt": i} for i in range(12)]))
    (tmp_path / "output.json").write_text('{"old": true}')
    (tmp_path / "output_provenance.json").write_text(
        json.dumps({"process_id": "old-process", "document_id": "old-doc", "artifact": "output.json"})
    )
    status = ns(
        ingest=ns(
            status="processing",
            progress=ns(
                complete=ns(total=0, documents=[]),
                processing=ns(total=1, documents=[ns(document_id="doc-1")]),
                errors=ns(total=0, documents=[]),
            ),
        )
    )
    gx = ns(documents=ns(get_processing_status_by_id=lambda process_id: status))

    with pytest.raises(SystemExit) as excinfo:
        run_extraction._poll(
            gx,
            "process-1",
            interval=0,
            max_polls=1,
            rl=rl,
            out_dir=str(tmp_path),
            workflow_id="workflow-1",
            bucket_id=101,
            started_at=1000.0,
            now_fn=lambda: 1012.5,
        )

    message = str(excinfo.value)
    assert "platform process may still be running" in message
    assert "resume polling the same process" in message

    summary = json.loads((tmp_path / "timeout_summary.json").read_text())
    history = json.loads(history_path.read_text())
    assert summary["process_id"] == "process-1"
    assert summary["workflow_id"] == "workflow-1"
    assert summary["bucket_id"] == 101
    assert summary["elapsed_seconds"] == 12.5
    assert summary["poll_count"] == 1
    assert summary["last_status"] == "processing"
    assert summary["progress_counts"] == {"complete": 0, "processing": 1, "errors": 0}
    assert summary["output_json_exists"] is True
    assert summary["scoreable"] is False
    assert summary["scoreability_reason"] == "raw output provenance does not match this process"
    assert summary["resume_command"].endswith(f"--resume --out {tmp_path}")
    assert len(history) == 10
    assert history[-1] == summary
    assert any(event["event"] == "ingest.timeout" for event in rl.events)


def test_resume_requires_saved_process_id(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(sys, "argv", ["run_extraction.py", "--resume", "--out", str(tmp_path)])

    rc = run_extraction.main()

    captured = capsys.readouterr()
    assert rc == 2
    assert "process_id.txt" in captured.err
    assert "standalone process ID" in captured.err


def test_resume_does_not_compile_deploy_attach_or_ingest(tmp_path, monkeypatch):
    (tmp_path / "process_id.txt").write_text("process-1")
    (tmp_path / "workflow_id.txt").write_text("workflow-1")
    (tmp_path / "bucket_id.txt").write_text("101")
    def forbidden(*args, **kwargs):
        raise AssertionError("resume must not run setup helpers")

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", ResumeGroundX)
    monkeypatch.setattr(run_extraction, "_source_snapshot", forbidden)
    monkeypatch.setattr(run_extraction, "_validate", forbidden)
    monkeypatch.setattr(run_extraction, "_create_workflow", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--resume",
            "--out",
            str(tmp_path),
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0
    assert (tmp_path / "document_id.txt").read_text() == "doc-1"
    assert json.loads((tmp_path / "output.json").read_text()) == {
        "statement": {"account_number": "A-1"}
    }
    provenance = json.loads((tmp_path / "output_provenance.json").read_text())
    assert provenance["process_id"] == "process-1"
    assert provenance["document_id"] == "doc-1"
    run_events = [
        json.loads(line)
        for line in (tmp_path / "run.log").read_text().splitlines()
    ]
    resume_start = next(event for event in run_events if event["event"] == "run.resume_start")
    assert resume_start["process_id"] == "process-1"
    assert resume_start["workflow_id"] == "workflow-1"
    assert resume_start["bucket_id"] == 101


def test_delegated_resume_reuses_customer_request_options_for_status_xray_and_extract(
    tmp_path, monkeypatch
):
    (tmp_path / "process_id.txt").write_text("process-1")
    (tmp_path / "workflow_id.txt").write_text("workflow-1")
    (tmp_path / "bucket_id.txt").write_text("101")
    created_clients = []

    class CapturingResumeGroundX(DelegatedGroundX):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.workflows = ExplodingWorkflows()
            self.buckets = ExplodingBuckets()
            created_clients.append(self)

        def ingest(self, **kwargs):
            raise AssertionError("resume must not ingest documents")

    def forbidden(*args, **kwargs):
        raise AssertionError("resume must not run setup helpers")

    monkeypatch.delenv("GROUNDX_API_KEY", raising=False)
    monkeypatch.setenv("PARTNER_API_KEY", "partner-key")
    monkeypatch.setenv("CUSTOMER_USERNAME", "customer-b")
    monkeypatch.setattr(run_extraction, "GroundX", CapturingResumeGroundX)
    monkeypatch.setattr(run_extraction, "_source_snapshot", forbidden)
    monkeypatch.setattr(run_extraction, "_validate", forbidden)
    monkeypatch.setattr(run_extraction, "_create_workflow", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--resume",
            "--out",
            str(tmp_path),
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    assert run_extraction.main() == 0

    gx = created_clients[0]
    assert gx.init_kwargs["api_key"] == "partner-key"
    expected = {"additional_headers": {"X-Customer-Key": "customer-b"}}
    customer_calls = [
        (name, kwargs.get("request_options"))
        for name, kwargs in gx.calls
        if name in ("status", "xray", "extract")
    ]
    assert customer_calls == [
        ("status", expected),
        ("xray", expected),
        ("extract", expected),
    ]
    assert len({id(options) for _, options in customer_calls}) == 1


def test_resume_rejects_mixed_credentials_before_sdk_initialization(
    tmp_path, monkeypatch, capsys
):
    (tmp_path / "process_id.txt").write_text("process-1")

    def forbidden_client(**kwargs):
        raise AssertionError("mixed credentials must fail before SDK initialization")

    monkeypatch.setenv("GROUNDX_API_KEY", "customer-key")
    monkeypatch.setenv("PARTNER_API_KEY", "partner-key")
    monkeypatch.setenv("CUSTOMER_USERNAME", "customer-b")
    monkeypatch.setattr(run_extraction, "GroundX", forbidden_client)
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_extraction.py", "--resume", "--out", str(tmp_path)],
    )

    assert run_extraction.main() == 2
    assert "cannot be combined" in capsys.readouterr().err


def test_fresh_run_ingests_with_process_level_full(tmp_path, monkeypatch):
    captured = {}

    class CapturingGroundX(FreshNoRawGroundX):
        def ingest(self, **kwargs):
            captured.update(kwargs)
            return ns(ingest=ns(process_id="process-1"))

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", CapturingGroundX)
    monkeypatch.setattr(run_extraction, "Document", lambda **kwargs: kwargs)
    monkeypatch.setattr(run_extraction, "count_pdf_pages", lambda path: 1)
    monkeypatch.setattr(run_extraction, "_source_snapshot", source_snapshot)
    monkeypatch.setattr(run_extraction, "_validate", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        run_extraction,
        "_create_workflow",
        lambda *args, **kwargs: ns(workflow=ns(workflow_id="workflow-1")),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--yaml",
            "prompt.yaml",
            "--pdf",
            "sample.pdf",
            "--out",
            str(tmp_path),
            "--bucket-name",
            "bucket",
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0
    assert captured["documents"][0]["process_level"] == "full"


def test_fresh_run_accepts_reuse_bucket_without_bucket_name(tmp_path, monkeypatch):
    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", FreshNoRawGroundX)
    monkeypatch.setattr(run_extraction, "Document", lambda **kwargs: kwargs)
    monkeypatch.setattr(run_extraction, "count_pdf_pages", lambda path: 1)
    monkeypatch.setattr(run_extraction, "_source_snapshot", source_snapshot)
    monkeypatch.setattr(run_extraction, "_validate", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        run_extraction,
        "_create_workflow",
        lambda *args, **kwargs: ns(workflow=ns(workflow_id="workflow-1")),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--yaml",
            "prompt.yaml",
            "--pdf",
            "sample.pdf",
            "--out",
            str(tmp_path),
            "--reuse-bucket",
            "101",
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0


def test_reuse_workflow_estimates_fanout_from_authored_source_without_readback(tmp_path, monkeypatch):
    workflow_source = {
        "workflow": {
            "custom_steps": [{"name": "extract", "level": "document", "kind": "instruct"}]
        }
    }
    captured = {}

    def fake_request_estimate(rl, out_dir, workflow, pdf_paths, *, allow_high_request_estimate):
        captured["workflow"] = workflow
        return True

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", FreshNoRawGroundX)
    monkeypatch.setattr(run_extraction, "Document", lambda **kwargs: kwargs)
    monkeypatch.setattr(
        run_extraction,
        "_source_snapshot",
        lambda *args: (workflow_source, "workflow:\n  custom_steps: []\n"),
    )
    monkeypatch.setattr(run_extraction, "_request_estimate_preflight", fake_request_estimate)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--yaml",
            "prompt.yaml",
            "--pdf",
            "sample.pdf",
            "--out",
            str(tmp_path),
            "--reuse-workflow",
            "workflow-platform-1",
            "--bucket-name",
            "bucket",
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0
    assert captured["workflow"] == workflow_source
    assert (tmp_path / "workflow_id.txt").read_text() == "workflow-platform-1"


def test_resume_captures_xray_without_local_reassembly_when_raw_extract_is_unavailable(
    tmp_path, monkeypatch
):
    (tmp_path / "process_id.txt").write_text("process-1")
    (tmp_path / "workflow_id.txt").write_text("workflow-1")
    (tmp_path / "bucket_id.txt").write_text("101")

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", ResumeNoRawGroundX)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--resume",
            "--out",
            str(tmp_path),
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0
    assert (tmp_path / "document_id.txt").read_text() == "doc-1"
    assert (tmp_path / "xray.json").exists()
    assert not (tmp_path / "output.json").exists()
    assert not (tmp_path / "xray_diagnostic.json").exists()
    assert not (tmp_path / "xray_reassembly_diagnostic.json").exists()
    assert not (tmp_path / "final_output.json").exists()


def test_resume_ignores_legacy_business_logic_sidecar_without_server_extract(tmp_path, monkeypatch):
    (tmp_path / "process_id.txt").write_text("process-1")
    (tmp_path / "workflow_id.txt").write_text("workflow-1")
    (tmp_path / "bucket_id.txt").write_text("101")
    (tmp_path / "business_logic_metadata.json").write_text(
        json.dumps({"charges": {"unique_attrs": ["description"]}})
    )

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", ResumeNoRawChargesGroundX)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--resume",
            "--out",
            str(tmp_path),
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    rc = run_extraction.main()

    assert rc == 0
    assert (tmp_path / "xray.json").exists()
    assert not (tmp_path / "output.json").exists()
    assert not (tmp_path / "xray_diagnostic.json").exists()
    assert not (tmp_path / "final_output.json").exists()


def test_resume_nested_progress_errors_fail_before_scoring(tmp_path, monkeypatch):
    (tmp_path / "process_id.txt").write_text("process-1")

    monkeypatch.setenv("GROUNDX_API_KEY", "test-key")
    monkeypatch.setattr(run_extraction, "GroundX", ResumeErrorGroundX)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extraction.py",
            "--resume",
            "--out",
            str(tmp_path),
            "--poll-interval",
            "0",
            "--max-polls",
            "1",
        ],
    )

    with pytest.raises(SystemExit, match="document errors"):
        run_extraction.main()

    assert not (tmp_path / "output.json").exists()
    assert not (tmp_path / "xray_diagnostic.json").exists()
    run_events = [
        json.loads(line)
        for line in (tmp_path / "run.log").read_text().splitlines()
    ]
    assert any(event["event"] == "ingest.failed" for event in run_events)


def test_extract_artifacts_trusts_section_shaped_get_extract_output():
    rl = RecordingLog()
    raw_extract = {
        "plan_information": {
            "plan_name": "401k plan",
            "plan_number": "123",
        }
    }
    gx = ns(
        documents=ns(
            get_xray=lambda document_id: {"chunks": []},
            get_extract=lambda document_id: raw_extract,
        )
    )

    artifacts = run_extraction.derive_extraction_artifacts(gx, "doc-1", rl=rl)

    assert artifacts["raw_extract"] == raw_extract
    assert "final_output" not in artifacts
    assert artifacts["source"] == "get_extract"


def test_raw_xray_capture_decodes_gzip_and_never_fetches_nested_asset_urls():
    if groundx_module is None:
        pytest.skip("real SDK transport requires the extraction dependencies")
    import httpx
    from groundx import GroundX

    requests = []
    assets = {
        "protected": "https://files.example.test/layout/processed/task/doc/1.jpg",
        "native": "https://storage.example.test/page.jpg?X-Amz-Signature=exact%2Bquery&X-Amz-Expires=60",
        "external": "https://customer.example.test/source.pdf",
    }
    raw_extract = {"statement": {"account_number": "A-1"}}

    def serve(request):
        requests.append(request)
        assert request.url.host == "api.example.test"
        assert request.headers["X-API-Key"] == "test-api-key"
        assert request.url.query == b""
        if request.url.path.endswith("/xray/doc-1"):
            body = {"chunks": [], "assetUrls": assets, "captureSequence": len(requests)}
        else:
            assert request.url.path.endswith("/extract/doc-1")
            body = raw_extract
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip", "Content-Type": "application/json"},
            content=gzip.compress(json.dumps(body).encode()),
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as transport:
        gx = GroundX(api_key="test-api-key", base_url="https://api.example.test/api", httpx_client=transport)
        first = run_extraction.derive_extraction_artifacts(gx, "doc-1")
        second = run_extraction.derive_extraction_artifacts(gx, "doc-1")

    assert first["xray"]["assetUrls"] == second["xray"]["assetUrls"] == assets
    assert first["xray"]["captureSequence"] == 1
    assert second["xray"]["captureSequence"] == 3
    assert first["raw_extract"] == second["raw_extract"] == raw_extract
    assert len(requests) == 4


def test_row_array_without_document_parts_stays_one_document():
    gx = ResumeGroundX()
    rows = [{"code": "A"}, {"code": "A"}]
    gx.documents.get_extract = lambda **kwargs: rows
    artifacts = run_extraction.derive_extraction_artifacts(gx, "doc-1")
    assert artifacts["raw_extract"] == rows
    assert run_extraction._extract_group_counts(rows, artifacts["xray"]) == {"rows": 2}


def test_extract_artifacts_treats_empty_get_extract_dict_as_raw_unavailable():
    rl = RecordingLog()
    gx = ns(
        documents=ns(
            get_xray=lambda document_id: {"chunks": [{"sectionSummary": '{"fallback": "value"}'}]},
            get_extract=lambda document_id: {},
        )
    )

    artifacts = run_extraction.derive_extraction_artifacts(gx, "doc-1", rl=rl)

    assert artifacts["raw_extract"] is None
    assert "final_output" not in artifacts
    assert artifacts["source"] == "get_extract_unavailable"
    assert any(event["event"] == "extract.get_extract_empty" for event in rl.events)


def test_extract_artifacts_keeps_non_empty_raw_extract_even_when_values_are_empty():
    rl = RecordingLog()
    raw_extract = {
        "statement": {"optional_note": ""},
        "charges": [],
    }
    gx = ns(
        documents=ns(
            get_xray=lambda document_id: {"chunks": [{"sectionSummary": '{"fallback": "value"}'}]},
            get_extract=lambda document_id: raw_extract,
        )
    )

    artifacts = run_extraction.derive_extraction_artifacts(gx, "doc-1", rl=rl)

    assert artifacts["raw_extract"] == raw_extract
    assert "final_output" not in artifacts
    assert artifacts["source"] == "get_extract"
    assert not any(event["event"] == "extract.get_extract_empty" for event in rl.events)


def test_extract_artifacts_keep_xray_without_synthesizing_output_when_raw_extract_404s():
    rl = RecordingLog()
    xray = {
        "chunks": [
            {
                "sectionSummary": '{"account_number": "A-1"}',
            }
        ]
    }
    gx = ns(
        documents=ns(
            get_xray=lambda document_id: xray,
            get_extract=lambda document_id: (_ for _ in ()).throw(RuntimeError("404 not found")),
        )
    )

    artifacts = run_extraction.derive_extraction_artifacts(gx, "doc-1", rl=rl)

    assert artifacts["raw_extract"] is None
    assert artifacts["xray"] == xray
    assert "final_output" not in artifacts
    assert artifacts["source"] == "get_extract_unavailable"
    assert any(event["event"] == "extract.get_extract_unavailable" for event in rl.events)


def test_completion_message_states_local_reassembly_is_not_used_when_raw_missing():
    message = run_extraction._completion_message(
        out_dir="run",
        document_id="doc-1",
        group_counts={"account_number": 1},
        source="get_extract_unavailable",
        has_raw_extract=False,
    )

    assert "raw get_extract unavailable" in message
    assert "without local reassembly" in message
