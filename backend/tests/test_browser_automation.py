import asyncio
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from docx import Document

from app.automation.browser_manager import BrowserSessionManager
from app.automation.form_filler import fill_approved_fields
from app.automation.page_inspector import inspect_visible_page
from app.automation.security_guard import require_safe_page
from app.automation.upload_manager import upload_approved_file

_PORTAL = """<!doctype html>
<html><head><title>Mock procurement portal</title></head>
<body>
  <h1>Technical bid details</h1>
  <p>GEM-MOCK-123</p>
  <label for="bidder">Bidder name</label>
  <input id="bidder" type="text" required>
  <label for="category">Seller category</label>
  <select id="category">
    <option value="">Choose category</option>
    <option value="supplier">Supplier</option>
    <option value="service">Service provider</option>
  </select>
  <label for="sme">Micro enterprise</label>
  <input id="sme" type="checkbox">
  <label for="secret">Portal password</label>
  <input id="secret" type="password" style="display:none">
  <fieldset data-attachment-slot="Supporting annexure">
    <legend>Supporting annexure</legend>
    <label for="annexure">Supporting annexure</label>
    <input id="annexure" type="file">
    <ul id="attachments"></ul>
  </fieldset>
  <p id="filename"></p>
  <p id="status"></p>
  <label for="declaration">Declaration</label>
  <input id="declaration" type="text" value="MOCK TEST DECLARATION">
  <button id="save-draft" type="button">Save Draft</button>
  <button id="submit" type="button">Submit Bid</button>
  <script>
    if (!localStorage.getItem("session-marker")) {
      localStorage.setItem("session-marker", "persistent");
    }
    const savedDraft = JSON.parse(localStorage.getItem("mock-draft") || "{}");
    if (savedDraft.bidder) document.querySelector("#bidder").value = savedDraft.bidder;
    if (savedDraft.category) document.querySelector("#category").value = savedDraft.category;
    if (savedDraft.sme !== undefined) document.querySelector("#sme").checked = savedDraft.sme;
    document.querySelector("#save-draft").addEventListener("click", () => {
      localStorage.setItem("mock-draft", JSON.stringify({
        bidder: document.querySelector("#bidder").value,
        category: document.querySelector("#category").value,
        sme: document.querySelector("#sme").checked
      }));
      document.querySelector("#status").textContent = "Draft saved";
    });
    document.querySelector("#annexure").addEventListener("change", event => {
      document.querySelector("#filename").textContent =
        event.target.files[0]?.name || "";
      document.querySelector("#status").textContent = "Upload complete";
      const entry = document.createElement("li");
      entry.dataset.attachment = "true";
      entry.textContent = event.target.files[0]?.name || "";
      document.querySelector("#attachments").appendChild(entry);
    });
    document.querySelector("#submit").addEventListener("click", () => {
      document.querySelector("#status").textContent =
        "Bid submitted successfully. Acknowledgement No: GEM123456";
    });
  </script>
</body></html>"""

_CHALLENGE = """<!doctype html><html><body>
<h1>Security check</h1><p>Enter one-time password to continue</p>
<input type="password" aria-label="One-time password">
</body></html>"""


class MockPortalHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = _CHALLENGE if self.path == "/challenge" else _PORTAL
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, _format, *_args):
        return


@pytest.fixture
def mock_portal_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockPortalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_persistent_mock_portal_form_fill_upload_and_security(
    tmp_path,
    mock_portal_url,
    monkeypatch,
):
    async def workflow():
        profile = tmp_path / "browser-profile"
        manager = BrowserSessionManager(
            profile,
            headless=True,
            allow_localhost=True,
        )
        try:
            page = await manager.navigate(f"{mock_portal_url}?session-marker=private")
            inspection = await inspect_visible_page(page)
            initial_review_hash = inspection["review_state_sha256"]
            assert inspection["current_url"] == f"{mock_portal_url}/"
            assert (await manager.state())["current_url"] == f"{mock_portal_url}/"
            assert len(str(initial_review_hash)) == 64
            controls = inspection["visible_field_metadata"]
            labels = {field["label"]: field["type"] for field in controls}
            assert labels["Bidder name"] == "text"
            assert labels["Seller category"] == "select"
            assert labels["Micro enterprise"] == "checkbox"
            assert labels["Supporting annexure"] == "file"
            assert "Portal password" not in labels
            declaration = next(
                field for field in controls if field["label"] == "Declaration"
            )
            assert declaration["review_only"] is True
            assert declaration["value"] == "MOCK TEST DECLARATION"
            assert inspection["visible_final_action_buttons"] == ["Submit Bid"]

            await page.get_by_label("Bidder name", exact=True).fill("Existing seller")
            conflict = await fill_approved_fields(
                page,
                [{
                    "label": "Bidder name",
                    "field_type": "text",
                    "value": "Verified seller",
                    "source_fact_id": "mock-fact-1",
                }],
                allow_localhost=True,
            )
            assert conflict[0]["status"] == "HUMAN_APPROVAL_REQUIRED"
            assert (
                await page.get_by_label("Bidder name", exact=True).input_value()
                == "Existing seller"
            )
            await page.get_by_label("Bidder name", exact=True).fill("")

            results = await fill_approved_fields(
                page,
                [
                    {
                        "label": "Bidder name",
                        "field_type": "text",
                        "value": "Verified seller",
                        "source_fact_id": "mock-fact-1",
                    },
                    {
                        "label": "Seller category",
                        "field_type": "select",
                        "value": "Supplier",
                        "source_fact_id": "mock-fact-2",
                    },
                    {
                        "label": "Micro enterprise",
                        "field_type": "checkbox",
                        "value": True,
                        "source_fact_id": "mock-fact-3",
                    },
                    {
                        "label": "Declaration",
                        "field_type": "text",
                        "value": "I agree",
                        "source_fact_id": "mock-fact-4",
                    },
                ],
                allow_localhost=True,
            )
            assert [item["status"] for item in results] == [
                "VERIFIED",
                "VERIFIED",
                "VERIFIED",
                "FAILED",
            ]
            assert (
                await page.get_by_label("Bidder name", exact=True).input_value()
                == "Verified seller"
            )
            assert (
                await page.get_by_label("Seller category", exact=True)
                .locator("option:checked")
                .inner_text()
                == "Supplier"
            )
            assert await page.get_by_label("Micro enterprise", exact=True).is_checked()
            updated_inspection = await inspect_visible_page(page)
            assert updated_inspection["review_state_sha256"] != initial_review_hash

            approved_root = tmp_path / "approved-package"
            approved_root.mkdir()
            docx_path = approved_root / "approved-annexure.docx"
            document = Document()
            document.add_paragraph("Approved mock company evidence")
            document.save(docx_path)
            file_hash = hashlib.sha256(docx_path.read_bytes()).hexdigest()
            upload = await upload_approved_file(
                page,
                docx_path,
                target_label="Supporting annexure",
                expected_sha256=file_hash,
                approved_root=approved_root,
                allow_localhost=True,
            )
            assert upload["status"] == "PORTAL_SLOT_VERIFIED"
            assert upload["actual_slot"] == "Supporting annexure"
            assert upload["portal_attachment_entry_verified"] is True
            duplicate = await upload_approved_file(
                page,
                docx_path,
                target_label="Supporting annexure",
                expected_sha256=file_hash,
                approved_root=approved_root,
                allow_localhost=True,
            )
            assert duplicate["status"] == "UPLOAD_ACCEPTED_UNVERIFIED"

            await page.evaluate(
                """() => {
                  const fieldset = document.createElement("fieldset");
                  fieldset.dataset.attachmentSlot = "No record slot";
                  fieldset.innerHTML =
                    "<legend>No record slot</legend>" +
                    "<label for='no-record'>No record slot</label>" +
                    "<input id='no-record' type='file'>";
                  document.body.appendChild(fieldset);
                }"""
            )
            uncertain_upload = await upload_approved_file(
                page,
                docx_path,
                target_label="No record slot",
                expected_sha256=file_hash,
                approved_root=approved_root,
                allow_localhost=True,
            )
            assert uncertain_upload["status"] == "UPLOAD_ACCEPTED_UNVERIFIED"
            assert uncertain_upload["portal_attachment_entry_verified"] is False

            expected_draft_fields = [
                {
                    "label": "Bidder name",
                    "value_sha256": hashlib.sha256(b"Verified seller").hexdigest(),
                },
                {
                    "label": "Seller category",
                    "value_sha256": hashlib.sha256(b"supplier").hexdigest(),
                },
                {
                    "label": "Micro enterprise",
                    "value_sha256": hashlib.sha256(b"True").hexdigest(),
                },
            ]
            from app.local_agent import _execute_job

            draft_job = {
                "id": "mock-draft-job",
                "kind": "save_and_verify_draft",
                "payload": {
                    "action": "save_and_verify_draft",
                    "tender_id": "mock-tender-id",
                    "tender_title": "Mock test tender",
                    "tender_external_id": "GEM-MOCK-123",
                    "expected_fields": expected_draft_fields,
                },
            }
            draft_result, _ = await _execute_job(
                draft_job,
                manager,
                "ws://localhost:8000/api/v1/agent/connect",
                "mock-device-token",
                {
                    "id": "mock-tender-id",
                    "title": "Mock test tender",
                    "external_id": "GEM-MOCK-123",
                },
            )
            assert draft_result["draft_save_status"] == "UNVERIFIED"
            assert draft_result["draft_readback"]["status"] == "VERIFIED"
            assert draft_result["draft_readback"]["blocking_mismatches"] == 0
            await page.get_by_label("Bidder name", exact=True).fill("Different seller")
            mismatch_result, _ = await _execute_job(
                {**draft_job, "id": "mock-draft-mismatch-job"},
                manager,
                "ws://localhost:8000/api/v1/agent/connect",
                "mock-device-token",
                {
                    "id": "mock-tender-id",
                    "title": "Mock test tender",
                    "external_id": "GEM-MOCK-123",
                },
            )
            assert mismatch_result["draft_readback"]["status"] == "FAILED"
            assert mismatch_result["draft_readback"]["blocking_mismatches"] == 1

            async def mock_preflight(
                endpoint,
                transfer_token,
                job_id,
                resource,
                *,
                method,
                payload,
            ):
                del endpoint, transfer_token, job_id
                assert resource == "submission-preflight"
                assert method == "POST"
                assert payload["package_sha256"] == "a" * 64
                state = await inspect_visible_page(page)
                assert payload["review_state_sha256"] == state["review_state_sha256"]
                return {
                    "package_sha256": "a" * 64,
                    "bid_version": "sha256:" + "a" * 64,
                    "submit_button_label": "Submit Bid",
                    "submission_attempt_started": True,
                    "inspection_state_sha256": state["review_state_sha256"],
                    "inspection_url": state["current_url"],
                }

            monkeypatch.setattr("app.local_agent._fetch_agent_json", mock_preflight)
            final_result, _ = await _execute_job(
                {
                    "id": "mock-submit-job",
                    "kind": "submit_authorized_bid",
                    "transfer_token": "x" * 48,
                    "payload": {
                        "action": "submit_authorized_bid",
                        "tender_id": "mock-tender-id",
                        "tender_title": "Mock test tender",
                        "tender_external_id": "GEM-MOCK-123",
                        "package_sha256": "a" * 64,
                        "bid_version": "sha256:" + "a" * 64,
                        "inspection_job_id": "mock-inspection-id",
                        "submit_button_label": "Submit Bid",
                    },
                },
                manager,
                "ws://localhost:8000/api/v1/agent/connect",
                "mock-device-token",
                None,
            )
            assert final_result["submission_status"] == "SUBMITTED_AND_VERIFIED"
            assert final_result["submission_reference"] == "GEM123456"
            assert final_result["form_submitted"] is True

            screenshot_path, screenshot_hash = await manager.capture_screenshot("mock-checkpoint")
            assert screenshot_path.is_file()
            assert len(screenshot_hash) == 64
            assert await page.evaluate("localStorage.getItem('session-marker')") == "persistent"
        finally:
            await manager.close()

        restarted = BrowserSessionManager(
            profile,
            headless=True,
            allow_localhost=True,
        )
        try:
            page = await restarted.navigate(mock_portal_url)
            assert await page.evaluate("localStorage.getItem('session-marker')") == "persistent"
            await restarted.navigate(f"{mock_portal_url}/challenge")
            with pytest.raises(ValueError, match="security challenge"):
                await require_safe_page(await restarted.active_page(), allow_localhost=True)
            waiting_result, _ = await _execute_job(
                {
                    "id": "mock-auth-wait-job",
                    "kind": "submit_authorized_bid",
                    "transfer_token": "y" * 48,
                    "payload": {
                        "action": "submit_authorized_bid",
                        "tender_id": "mock-tender-id",
                        "tender_title": "Mock test tender",
                        "tender_external_id": "GEM-MOCK-123",
                        "package_sha256": "a" * 64,
                        "bid_version": "sha256:" + "a" * 64,
                        "inspection_job_id": "mock-inspection-id",
                        "submit_button_label": "Submit Bid",
                    },
                },
                restarted,
                "ws://localhost:8000/api/v1/agent/connect",
                "mock-device-token",
                None,
            )
            assert waiting_result["submission_status"] == "WAITING_FOR_USER_AUTHENTICATION"
            assert waiting_result["form_submitted"] is False
        finally:
            await restarted.close()

    asyncio.run(workflow())
