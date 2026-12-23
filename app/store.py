"""Save bills in one SQLite file. The cleaned photos are kept as files beside it."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.models import Bill, Document, Extraction, Summary

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id         TEXT PRIMARY KEY,
    filename   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status     TEXT NOT NULL,
    extraction TEXT NOT NULL,  -- what the program read; never changed afterwards
    bill       TEXT NOT NULL   -- the current values, including a person's corrections
)
"""


class Store:
    def __init__(self, folder: Path) -> None:
        self.images = folder / "images"
        self.images.mkdir(parents=True, exist_ok=True)
        self._file = folder / "bills.db"
        with self._connect() as db:
            db.execute(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open, commit (or roll back after an error), and always close."""
        db = sqlite3.connect(self._file)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def image_path(self, document_id: str) -> Path:
        return self.images / f"{document_id}.jpg"

    def add(self, filename: str, status: str, extraction: Extraction, image: bytes) -> Document:
        document_id = uuid4().hex  # our own name, so an uploaded file name is never a path
        document = Document(id=document_id, filename=filename, status=status,
                            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
                            extraction=extraction, bill=extraction.bill)
        self.image_path(document_id).write_bytes(image)
        with self._connect() as db:
            db.execute(
                "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
                (document_id, filename, document.created_at, status,
                 extraction.model_dump_json(), document.bill.model_dump_json()),
            )
        return document

    def get(self, document_id: str) -> Document | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        return self._document(row) if row else None

    def all(self) -> list[Document]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM documents ORDER BY created_at DESC, rowid DESC")
            return [self._document(row) for row in rows]

    def summaries(self) -> list[Summary]:
        return [Summary(id=d.id, filename=d.filename, created_at=d.created_at, status=d.status,
                        seller_name=d.bill.seller_name, total=d.bill.total) for d in self.all()]

    def update(self, document_id: str, bill: Bill, status: str) -> Document | None:
        with self._connect() as db:
            db.execute("UPDATE documents SET bill = ?, status = ? WHERE id = ?",
                       (bill.model_dump_json(), status, document_id))
        return self.get(document_id)

    def delete(self, document_id: str) -> bool:
        with self._connect() as db:
            found = db.execute("DELETE FROM documents WHERE id = ?", (document_id,)).rowcount > 0
        if found:
            self.image_path(document_id).unlink(missing_ok=True)
        return found

    @staticmethod
    def _document(row: sqlite3.Row) -> Document:
        return Document(id=row["id"], filename=row["filename"], created_at=row["created_at"],
                        status=row["status"], bill=Bill.model_validate_json(row["bill"]),
                        extraction=Extraction.model_validate_json(row["extraction"]))
