import base64
from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from nexus.db import engine
from nexus.knowledge import retrieve
from nexus.model import Decision, ModelResult
from nexus.seed import stable_id

from conftest import authorize
from test_scheduling import start

API = "/api/v1"


def request_document(client, headers, *, kind="md", source=b"# Service\nTest-owned approved car wash policy."):
    return client.post(f"{API}/knowledge/documents", headers=headers, json={
        "slug": "test-upload", "title": "Test upload", "file_type": kind, "visibility": "public",
        "source_base64": base64.b64encode(source).decode(),
    })


def test_only_current_public_tenant_knowledge_retrieved():
    with engine().connect() as db:
        auto = retrieve(db, stable_id("auto"), "shuttle parking BLUE-ARCHIVE-27 breakfast")
        hotel = retrieve(db, stable_id("hospitality"), "shuttle parking BLUE-ARCHIVE-27 breakfast")
    assert any("within five kilometres" in row.body for row in auto)
    assert all("300 demo rupees" not in row.body and "BLUE-ARCHIVE-27" not in row.body
               and "breakfast" not in row.body for row in auto)
    assert any("07:30 to 10:00" in row.body for row in hotel)
    assert all("within five kilometres" not in row.body for row in hotel)


def test_review_publish_and_unpublish_scoped_to_editors(client):
    supervisor = authorize(client, role="supervisor")
    viewer = authorize(client, role="viewer")
    hotel = authorize(client, "hospitality")
    assert request_document(client, viewer).status_code == 403
    upload = request_document(client, supervisor)
    assert upload.status_code == 201, upload.text
    info = upload.json()
    assert request_document(client, supervisor).json() == info
    detail = f"{API}/knowledge/documents/{info['id']}"
    assert client.get(detail + "/versions/1", headers=hotel).status_code == 404
    assert client.get(detail + "/versions/1", headers=viewer).json()[0]["body"].startswith("Test-owned")
    assert client.post(detail + "/publish", headers=hotel, json={"version": 1, "approved": True}).status_code == 404
    assert client.post(detail + "/publish", headers=supervisor,
                       json={"version": 1, "approved": False}).status_code == 422
    with engine().connect() as db:
        assert retrieve(db, stable_id("auto"), "car wash") == []
    assert client.post(detail + "/publish", headers=supervisor,
                       json={"version": 1, "approved": True}).status_code == 200
    with engine().connect() as db:
        assert retrieve(db, stable_id("auto"), "car wash")[0].body.startswith("Test-owned")
    assert client.post(detail + "/publish", headers=supervisor,
                       json={"version": None, "approved": True}).status_code == 200
    with engine().connect() as db:
        assert retrieve(db, stable_id("auto"), "car wash") == []


def test_invalid_and_empty_pdf_rejected(client):
    supervisor = authorize(client, role="supervisor")
    assert request_document(client, supervisor, kind="pdf", source=b"not a pdf").status_code == 422
    buffer = BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(100, 100)
    pdf.write(buffer)
    assert request_document(client, supervisor, kind="pdf", source=buffer.getvalue()).status_code == 422


def test_disabled_model_maintains_conversation_and_isolation(client, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "disabled")
    url, credentials = start(client)
    other_url, other = start(client)
    assert client.get(API + "/model-status").json()["status"] == "disabled"
    response = client.post(url + "/messages", headers=credentials, json={"text": "Is there a shuttle?"})
    assert response.status_code == 200, response.text
    assert response.json()["assistant"]["action"] == "model_disabled"
    assert response.json()["assistant"]["author"] == "system"
    assert response.json()["assistant"]["citations"] == []
    assert len(client.get(url + "/events", headers=credentials).json()["messages"]) == 2
    assert client.get(url + "/events", headers=other).status_code == 401
    assert client.get(other_url + "/events", headers=other).json()["messages"] == []


@pytest.mark.parametrize("decision,outcome,expected", [
    (None, "invalid_response", "model_unavailable"),
    (Decision(action="answer", source=4), "ok", "abstained"),
    (Decision(action="booking", source=0), "ok", "open_booking"),
    (None, "timeout", "model_unavailable"),
])
def test_strict_model_proposals_never_write_bookings(client, monkeypatch, decision, outcome, expected):
    monkeypatch.setenv("MODEL_PROVIDER", "llama_cpp")
    monkeypatch.setenv("MODEL_NAME", "test-double")
    monkeypatch.setattr("nexus.conversations.decide", lambda *_: ModelResult(decision, outcome, 1))
    url, credentials = start(client)
    response = client.post(url + "/messages", headers=credentials, json={"text": "Confirm a shuttle booking now"})
    assert response.status_code == 200, response.text
    assert response.json()["assistant"]["action"] == expected
    assert client.get(url + "/bookings", headers=credentials).json() == []


def test_model_can_select_only_an_exact_retrieved_quote(client, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "llama_cpp")
    monkeypatch.setenv("MODEL_NAME", "test-double")
    quote = "A complimentary local shuttle operates within five kilometres while your vehicle is being serviced."

    def selected(_settings, _question, sources):
        index = next(index for index, source in enumerate(sources, 1) if quote in source.body)
        return ModelResult(Decision(action="answer", source=index), "ok", 1)

    monkeypatch.setattr("nexus.conversations.decide", selected)
    url, credentials = start(client)
    reply = client.post(url + "/messages", headers=credentials, json={"text": "Is there a shuttle?"}).json()["assistant"]
    assert quote in reply["body"]
    assert reply["citations"][0]["version"] == 2
    assert reply["citations"][0]["section"] == "Shuttle and parking"


def test_text_pdf_is_indexed_with_page_provenance(client):
    supervisor = authorize(client, role="supervisor")
    writer = PdfWriter()
    page = writer.add_blank_page(200, 160)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
    })
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 20 90 Td (Synthetic PDF source) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    source = BytesIO()
    writer.write(source)
    result = client.post(f"{API}/knowledge/documents", headers=supervisor, json={
        "slug": "pdf-test", "title": "Synthetic PDF", "file_type": "pdf", "visibility": "public",
        "source_base64": base64.b64encode(source.getvalue()).decode(),
    })
    assert result.status_code == 201, result.text
    document = result.json()["id"]
    path = f"{API}/knowledge/documents/{document}/versions/1"
    assert client.get(path, headers=supervisor).json() == [
        {"ordinal": 0, "section": "Page 1", "page": 1, "body": "Synthetic PDF source"},
    ]
