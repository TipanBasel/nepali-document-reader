"""The web API and the review page.

    uvicorn app.main:app        then open http://127.0.0.1:8000

There is no login, so it is made for one person on their own computer.
"""

import csv
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import cv2
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.checks import needs_review, run_checks, unsure_fields
from app.models import Bill, Check, Correction, Document, DocumentView, Summary
from app.ocr import OcrUnavailableError
from app.pipeline import BadImageError, read_document
from app.store import Store

MAX_BYTES = 10 * 1024 * 1024
STATIC = Path(__file__).parent / "static"
CSV_FIELDS = ["seller_name", "seller_pan", "buyer_name", "buyer_pan", "bill_number", "date_bs",
              "subtotal", "discount", "taxable", "vat", "total"]


def _view(document: Document) -> DocumentView:
    return DocumentView(**dict(document), checks=run_checks(document.bill),
                        unsure=unsure_fields(document.extraction.evidence))


def _safe_cell(value: object) -> str:
    """Stop Excel from running text such as '=cmd()' that somebody printed on a bill."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def create_app(folder: Path) -> FastAPI:
    app = FastAPI(title="Nepali Document Reader")
    store = Store(folder)

    @app.middleware("http")
    async def only_our_own_page(request: Request, call_next):
        """Other websites open in the same browser must not be able to change bills here."""
        origin = request.headers.get("origin")
        if (request.method not in {"GET", "HEAD"} and origin
                and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"detail": "Requests from other sites are not allowed."}, 403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def find(document_id: str) -> Document:
        document = store.get(document_id)
        if document is None:
            raise HTTPException(404, "This bill does not exist.")
        return document

    # These are plain `def` functions on purpose: FastAPI runs them in separate threads, so
    # a slow photo does not block the other requests.
    @app.post("/api/documents", status_code=201)
    def upload(file: UploadFile) -> DocumentView:
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "The photo is larger than 10 MB.")
        try:
            extraction, image = read_document(data)
        except BadImageError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OcrUnavailableError as exc:
            raise HTTPException(503, str(exc)) from exc
        flagged = needs_review(extraction.bill, run_checks(extraction.bill), extraction.evidence)
        jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
        name = (file.filename or "photo")[:200]
        return _view(store.add(name, "needs_review" if flagged else "looks_good",
                               extraction, jpeg))

    @app.get("/api/documents")
    def list_documents() -> list[Summary]:
        return store.summaries()

    @app.get("/api/documents/{document_id}")
    def get_document(document_id: str) -> DocumentView:
        return _view(find(document_id))

    @app.put("/api/documents/{document_id}")
    def save(document_id: str, correction: Correction) -> DocumentView:
        find(document_id)
        # Saved but not approved means that a person is still working on it.
        status = "approved" if correction.approve else "needs_review"
        document = store.update(document_id, correction.bill, status)
        if document is None:
            raise HTTPException(404, "This bill does not exist.")
        return _view(document)

    @app.delete("/api/documents/{document_id}", status_code=204)
    def delete(document_id: str) -> None:
        if not store.delete(document_id):
            raise HTTPException(404, "This bill does not exist.")

    @app.get("/api/documents/{document_id}/image")
    def image(document_id: str) -> FileResponse:
        return FileResponse(store.image_path(find(document_id).id), media_type="image/jpeg")

    @app.post("/api/check")
    def check(bill: Bill) -> list[Check]:
        """Check values while a person is typing. Nothing is saved."""
        return run_checks(bill)

    @app.get("/api/export.csv")
    def export() -> Response:
        """Approved bills only: one row for each bill."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["file", *CSV_FIELDS])
        for document in store.all():
            if document.status == "approved":
                values = [document.filename, *(getattr(document.bill, f) for f in CSV_FIELDS)]
                writer.writerow([_safe_cell(value) for value in values])
        # The first character tells Excel that the file is UTF-8, so Nepali shows correctly.
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="bills.csv"'})

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app


app = create_app(Path(os.environ.get("BILLS_FOLDER") or Path(__file__).parent.parent / "data"))
