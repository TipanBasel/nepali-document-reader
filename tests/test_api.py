import csv
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.ocr import OcrUnavailableError
from tests.helpers import make_bill, make_extraction

PHOTO = {"file": ("bill.jpg", b"photo", "image/jpeg")}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The real API with a fake text reader, so these tests are fast."""
    monkeypatch.setattr(
        main, "read_document",
        lambda data: (make_extraction(), np.full((300, 200), 255, np.uint8)))
    return TestClient(main.create_app(tmp_path), base_url="http://127.0.0.1:8000")


def upload(client):
    response = client.post("/api/documents", files=PHOTO)
    assert response.status_code == 201
    return response.json()


def test_upload_correct_approve_and_delete(client, tmp_path):
    document = upload(client)
    url = f"/api/documents/{document['id']}"
    assert document["status"] == "looks_good"
    assert client.get(url + "/image").headers["content-type"] == "image/jpeg"

    bill = {**document["bill"], "seller_name": "नयाँ नाम"}
    assert client.put(url, json={"bill": bill}).json()["status"] == "needs_review"
    saved = client.put(url, json={"bill": bill, "approve": True}).json()
    assert (saved["status"], saved["bill"]["seller_name"]) == ("approved", "नयाँ नाम")
    # What the program read first is kept, so its mistakes can be studied later.
    assert saved["extraction"]["bill"]["seller_name"] == "नमुना ट्रेडर्स"
    assert client.get("/api/documents").json()[0]["seller_name"] == "नयाँ नाम"

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert list((tmp_path / "images").iterdir()) == []


def test_unknown_ids_give_404(client):
    body = {"bill": make_bill().model_dump(mode="json")}
    assert client.get("/api/documents/x").status_code == 404
    assert client.get("/api/documents/x/image").status_code == 404
    assert client.put("/api/documents/x", json=body).status_code == 404
    assert client.delete("/api/documents/x").status_code == 404


def test_bad_uploads(client, monkeypatch):
    monkeypatch.undo()  # use the real reader
    text = {"file": ("bill.jpg", b"not a photo", "image/jpeg")}
    assert client.post("/api/documents", files=text).status_code == 422
    big = {"file": ("bill.jpg", b"0" * (main.MAX_BYTES + 1), "image/jpeg")}
    assert client.post("/api/documents", files=big).status_code == 413
    assert client.get("/api/documents").json() == []


def test_missing_tesseract_is_explained(client, monkeypatch):
    def fail(data):
        raise OcrUnavailableError("Tesseract is not installed.")

    monkeypatch.setattr(main, "read_document", fail)
    response = client.post("/api/documents", files=PHOTO)
    assert response.status_code == 503 and "Tesseract" in response.json()["detail"]


def test_bad_values_are_refused(client):
    url = f"/api/documents/{upload(client)['id']}"
    for change in ({"total": "abc"}, {"total": "-5"}, {"unknown": 1}, {"total": "NaN"}):
        bill = {**make_bill().model_dump(mode="json"), **change}
        assert client.put(url, json={"bill": bill}).status_code == 422


def test_live_check(client):
    bill = {**make_bill().model_dump(mode="json"), "total": "1"}
    checks = client.post("/api/check", json=bill).json()
    assert [c["name"] for c in checks if c["status"] == "fail"] == ["Total"]


def test_csv_has_approved_bills_only_and_no_formulas(client):
    upload(client)
    url = f"/api/documents/{upload(client)['id']}"
    bill = {**make_bill().model_dump(mode="json"), "seller_name": "=HYPERLINK(1)"}
    client.put(url, json={"bill": bill, "approve": True})
    text = client.get("/api/export.csv").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 1
    assert rows[0]["seller_name"] == "'=HYPERLINK(1)" and rows[0]["buyer_name"] == "राम थापा"


def test_other_websites_cannot_use_the_api(client):
    evil = {"origin": "http://evil.example"}
    assert client.post("/api/documents", files=PHOTO, headers=evil).status_code == 403
    assert client.get("/api/documents", headers={"host": "evil.example"}).status_code == 400
    ours = {"origin": "http://127.0.0.1:8000"}
    assert client.post("/api/documents", files=PHOTO, headers=ours).status_code == 201
