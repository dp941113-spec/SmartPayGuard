"""Tests for admin CSV and PDF upload handling."""
import asyncio
import io
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from bson import ObjectId
from fastapi import UploadFile

pytest.importorskip("motor")
pytest.importorskip("pymongo")

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "smartpayguard_test")

from backend import server as api_server
from backend.statement_parser import _parse_hsbc_ocr_data, parse_statement_pages


class FakeGridFSBucket:
    uploaded = None

    def __init__(self, _db, bucket_name):
        assert bucket_name == "documents"

    async def upload_from_stream(self, filename, content, metadata):
        self.__class__.uploaded = {
            "filename": filename,
            "content": content.read(),
            "metadata": metadata,
        }
        return "stored-file-id"

    async def open_download_stream(self, _file_id):
        return FakeGridFSDownload(self.__class__.uploaded["content"])


class FakeGridFSDownload:
    def __init__(self, content):
        self.content = content

    async def read(self, size):
        chunk, self.content = self.content[:size], self.content[size:]
        return chunk


class FakeUploads:
    def __init__(self):
        self.records = []

    async def insert_one(self, record):
        self.records.append(dict(record))

    def find(self, query=None, projection=None):
        query = query or {}
        records = [
            record
            for record in self.records
            if all(record.get(key) == value for key, value in query.items())
        ]
        if projection:
            excluded = {key for key, value in projection.items() if value == 0}
            records = [
                {key: value for key, value in record.items() if key not in excluded}
                for record in records
            ]
        return FakeCursor(records)

    async def find_one(self, query):
        return next(
            (
                dict(record)
                for record in self.records
                if all(record.get(key) == value for key, value in query.items())
            ),
            None,
        )

    async def delete_many(self, query):
        original_count = len(self.records)
        self.records = [
            record
            for record in self.records
            if not all(record.get(key) == value for key, value in query.items())
        ]
        return SimpleNamespace(deleted_count=original_count - len(self.records))


class FakeAudit:
    def __init__(self):
        self.entries = []
        self.entry = None

    async def insert_one(self, entry):
        self.entry = entry
        self.entries.append(entry)

    def find(self, query=None, projection=None):
        return FakeCursor(self.entries)


class FakeTransactions:
    def __init__(self):
        self.inserted = []

    def find(self, query=None, projection=None):
        return FakeCursor(self.inserted)

    async def find_one(self, query, projection=None):
        for row in self.inserted:
            if all(row.get(k) == v for k, v in query.items()):
                return dict(row)
        return None

    async def insert_one(self, transaction):
        self.inserted.append(dict(transaction))

    async def insert_many(self, transactions):
        self.inserted.extend(transactions)

    async def delete_many(self, query):
        ids = query["id"]["$in"]
        original_count = len(self.inserted)
        self.inserted = [row for row in self.inserted if row.get("id") not in ids]
        return SimpleNamespace(deleted_count=original_count - len(self.inserted))

    async def update_one(self, query, update):
        matched = 0
        for row in self.inserted:
            if all(row.get(k) == v for k, v in query.items()):
                matched += 1
                row.update(update.get("$set", {}))
        return SimpleNamespace(matched_count=matched)

    async def bulk_write(self, operations, ordered=False):
        for operation in operations:
            for row in self.inserted:
                if all(row.get(key) == value for key, value in operation._filter.items()):
                    row.update(operation._doc.get("$set", {}))


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction):
        self.rows = sorted(
            self.rows,
            key=lambda row: row.get(key) or 0,
            reverse=direction < 0,
        )
        return self

    def skip(self, count):
        self.rows = self.rows[count:]
        return self

    async def to_list(self, length=None):
        rows = list(self.rows)
        return rows[:length] if length is not None else rows


@pytest.fixture
def pdf_upload(monkeypatch):
    audit = FakeAudit()
    transactions = FakeTransactions()
    uploads = FakeUploads()
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(audit=audit, transactions=transactions, uploads=uploads),
    )
    monkeypatch.setattr(api_server, "AsyncIOMotorGridFSBucket", FakeGridFSBucket)
    monkeypatch.setattr(
        api_server,
        "TOKENS",
        {"admin-token": {"email": "admin@example.com", "name": "Admin", "role": "admin"}},
    )
    FakeGridFSBucket.uploaded = None
    return SimpleNamespace(audit=audit, transactions=transactions, uploads=uploads)


def test_model_training_is_scoped_to_account_transactions(pdf_upload):
    rows = []
    for email, count, fraud_start in (
        ("alice@example.com", 5, 5),
        ("bob@example.com", 25, 20),
    ):
        for index in range(count):
            rows.append(
                {
                    "id": f"{email}-{index}",
                    "uploaded_by": email,
                    "type": "TRANSFER" if index % 2 else "PAYMENT",
                    "amount": 100 + index * 17,
                    "oldbalanceOrg": 1000 + index * 31,
                    "newbalanceOrig": 900 + index * 13,
                    "oldbalanceDest": 200 + index * 19,
                    "newbalanceDest": 300 + index * 23,
                    "isFraud": int(index >= fraud_start),
                }
            )
    pdf_upload.transactions.inserted.extend(rows)

    alice_anomaly, alice_fraud, alice_lr = asyncio.run(
        api_server.refresh_account_models("alice@example.com")
    )
    bob_anomaly, bob_fraud, bob_lr = asyncio.run(
        api_server.refresh_account_models("bob@example.com")
    )

    assert alice_anomaly.status()["trained"] is False
    assert alice_anomaly.status()["training_samples"] == 5
    assert alice_fraud.status()["trained"] is False
    assert alice_fraud.status()["training_samples"] == 5
    assert bob_anomaly.status()["trained"] is True
    assert bob_anomaly.status()["training_samples"] == 25
    assert bob_fraud.status()["trained"] is True
    assert bob_fraud.status()["fraud_samples"] == 5
    assert bob_fraud.status()["non_fraud_samples"] == 20
    assert api_server.account_models_for("alice@example.com")[0].status()["trained"] is False
    assert all("risk_score" in row for row in rows if row["uploaded_by"] == "alice@example.com")
    assert all("risk_score" in row for row in rows if row["uploaded_by"] == "bob@example.com")


def test_prepared_transaction_records_utc_time():
    transaction = api_server.prepare_transaction(
        {"step": 1, "type": "PAYMENT", "amount": 100, "nameOrig": "A", "nameDest": "B"}
    )

    recorded_at = datetime.fromisoformat(transaction["recorded_at"])
    assert recorded_at.tzinfo == timezone.utc


def test_legacy_transaction_uses_mongodb_insert_time():
    inserted_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    transaction = api_server.serialize_transaction(
        {"_id": ObjectId.from_datetime(inserted_at), "id": "legacy-transaction"}
    )

    assert transaction["recorded_at"] == inserted_at.isoformat()
    assert "_id" not in transaction


def test_fraud_only_transaction_filter_targets_labeled_fraud(monkeypatch):
    class QueryCapture:
        query = None

        def find(self, query, projection=None):
            self.query = query
            return FakeCursor([])

    transactions = QueryCapture()
    monkeypatch.setattr(api_server, "db", SimpleNamespace(transactions=transactions))
    monkeypatch.setattr(
        api_server,
        "TOKENS",
        {"admin-token": {"email": "admin@example.com", "name": "Admin", "role": "admin"}},
    )

    result = asyncio.run(
        api_server.transactions(fraud_only=True, authorization="Bearer admin-token")
    )

    assert result == []
    assert transactions.query == {
        "$and": [
            {"uploaded_by": "admin@example.com"},
            {"isFraud": {"$in": [1, True]}},
        ]
    }


def test_removes_seeded_demo_transactions_without_touching_uploaded_rows(pdf_upload):
    pdf_upload.transactions.inserted.extend(
        [
            {"id": "seed-0001"},
            {"id": "seed-0008"},
            {"id": "uploaded-transaction"},
        ]
    )

    asyncio.run(api_server.remove_demo_transactions())

    assert [row["id"] for row in pdf_upload.transactions.inserted] == ["uploaded-transaction"]


def test_statement_parser_extracts_dated_transactions_and_balances():
    rows = parse_statement_pages(
        [
            "Account Transactions\n"
            "Date Description Withdrawal Deposit Balance\n"
            "Opening Balance 1,000.00\n"
            "1 01-Dec-2026 UPI transfer\n"
            "Reference details\n"
            "100.00 900.00\n"
            "2 02-Dec-2026 Salary credit\n"
            "50.00 950.00",
            "Summary date and balance details",
        ],
        "statement-test",
    )

    assert len(rows) == 2
    assert rows[0]["transaction_date"] == "2026-12-01"
    assert rows[0]["amount"] == 100
    assert rows[0]["oldbalanceOrg"] == 1000
    assert rows[0]["newbalanceOrig"] == 900
    assert rows[0]["type"] == "TRANSFER"
    assert "isFraud" not in rows[0]
    assert rows[1]["transaction_date"] == "2026-12-02"
    assert rows[1]["type"] == "PAYMENT"


def test_statement_parser_handles_hdfc_style_debit_credit_columns():
    rows = parse_statement_pages(
        [
            "Date Narration Chq/Ref No Value Date Withdrawal Amt Deposit Amt Closing Balance\n"
            "01/12/2026 UPI TO SHOPPING 123456 01/12/2026 250.00 0.00 750.00\n"
            "02/12/2026 SALARY CREDIT 789012 02/12/2026 0.00 1250.00 2000.00",
        ],
        "statement-test",
    )

    assert len(rows) == 2
    assert rows[0]["amount"] == 250
    assert rows[0]["newbalanceOrig"] == 750
    assert rows[0]["type"] == "TRANSFER"
    assert rows[1]["amount"] == 1250
    assert rows[1]["newbalanceOrig"] == 2000
    assert rows[1]["type"] == "PAYMENT"


def test_statement_parser_handles_headerless_amount_and_balance_rows():
    rows = parse_statement_pages(
        [
            "01-Dec-2026 UPI payment 100.00 900.00\n"
            "02-Dec-2026 salary credit 50.00 950.00",
        ],
        "statement-test",
    )

    assert len(rows) == 2
    assert rows[0]["amount"] == 100
    assert rows[0]["newbalanceOrig"] == 900
    assert rows[1]["amount"] == 50
    assert rows[1]["newbalanceOrig"] == 950


def test_statement_parser_handles_short_and_dot_date_formats():
    rows = parse_statement_pages(
        [
            "Date Narration Amount Balance\n"
            "11/12/26 UPI shopping 100.00 900.00\n"
            "12.12.2026 Salary credit 50.00 950.00",
        ],
        "statement-test",
    )

    assert len(rows) == 2
    assert rows[0]["transaction_date"] == "2026-12-11"
    assert rows[1]["transaction_date"] == "2026-12-12"


def test_hsbc_ocr_parser_reads_transactions_across_separate_statement_lines():
    words = [
        ("Balance", 250, 10, 1),
        ("Brought", 300, 10, 1),
        ("Forward", 370, 10, 1),
        ("440,594.09", 1160, 10, 1),
        ("01Jan2026", 80, 40, 2),
        ("UPI20260101000001508", 230, 70, 3),
        ("Nimee", 230, 110, 4),
        ("Luxe", 290, 110, 4),
        ("1,196.00", 920, 110, 4),
        ("439,398.09", 1160, 110, 4),
        ("CREDIT", 230, 160, 5),
        ("INTEREST", 290, 160, 5),
        ("1,938.55", 760, 160, 5),
        ("441,336.64", 1160, 160, 5),
    ]
    data = {
        "text": [word for word, _left, _top, _line in words],
        "left": [left for _word, left, _top, _line in words],
        "top": [top for _word, _left, top, _line in words],
        "width": [max(10, len(word) * 8) for word, _left, _top, _line in words],
        "height": [12] * len(words),
        "block_num": [1] * len(words),
        "par_num": [1] * len(words),
        "line_num": [line for _word, _left, _top, line in words],
    }

    transactions, _balance, _current_date = _parse_hsbc_ocr_data(
        data,
        1324,
        "statement-test",
    )

    assert len(transactions) == 2
    assert transactions[0]["transaction_date"] == "2026-01-01"
    assert transactions[0]["description"] == "UPI20260101000001508 Nimee Luxe"
    assert transactions[0]["amount"] == 1196
    assert transactions[0]["oldbalanceOrg"] == 440594.09
    assert transactions[0]["newbalanceOrig"] == 439398.09
    assert transactions[0]["type"] == "TRANSFER"
    assert "isFraud" not in transactions[0]
    assert transactions[1]["amount"] == 1938.55
    assert transactions[1]["type"] == "PAYMENT"


def test_hsbc_ocr_parser_carries_date_and_balance_across_pages():
    def page_data(words):
        return {
            "text": [word for word, _left, _top, _line in words],
            "left": [left for _word, left, _top, _line in words],
            "top": [top for _word, _left, top, _line in words],
            "width": [max(10, len(word) * 8) for word, _left, _top, _line in words],
            "height": [12] * len(words),
            "block_num": [1] * len(words),
            "par_num": [1] * len(words),
            "line_num": [line for _word, _left, _top, line in words],
        }

    first_page = page_data([
        ("01Jan2026", 80, 20, 1),
        ("UPI", 230, 30, 2),
        ("1,196.00", 920, 40, 3),
        ("439,398.09", 1160, 40, 3),
    ])
    second_page = page_data([
        ("CREDIT", 230, 20, 1),
        ("INTEREST", 290, 20, 1),
        ("1,938.55", 760, 20, 1),
        ("441,336.64", 1160, 20, 1),
    ])

    first_rows, balance, current_date = _parse_hsbc_ocr_data(
        first_page,
        1324,
        "statement-test",
    )
    second_rows, _balance, _current_date = _parse_hsbc_ocr_data(
        second_page,
        1324,
        "statement-test",
        balance,
        current_date,
    )

    assert len(first_rows) == len(second_rows) == 1
    assert second_rows[0]["transaction_date"] == "2026-01-01"
    assert second_rows[0]["oldbalanceOrg"] == 439398.09
    assert second_rows[0]["newbalanceOrig"] == 441336.64


def test_pdf_upload_extracts_and_stores_transactions(pdf_upload, monkeypatch):
    monkeypatch.setattr(
        api_server,
        "parse_statement_pdf",
        lambda _content, _account: [
            {
                "step": 1,
                "transaction_date": "2026-12-01",
                "description": "UPI transfer",
                "type": "TRANSFER",
                "amount": 100,
                "nameOrig": "statement-test",
                "nameDest": "UPI transfer",
                "oldbalanceOrg": 1000,
                "newbalanceOrig": 900,
                "oldbalanceDest": 0,
                "newbalanceDest": 0,
            }
        ],
    )
    result = asyncio.run(
        api_server.upload_pdf(
            file=UploadFile(filename="report.pdf", file=io.BytesIO(b"%PDF-1.7 document")),
            authorization="Bearer admin-token",
        )
    )

    assert result == {
        "id": "stored-file-id",
        "filename": "report.pdf",
        "size_bytes": len(b"%PDF-1.7 document"),
        "transactions_imported": 1,
    }
    assert FakeGridFSBucket.uploaded["content"] == b"%PDF-1.7 document"
    assert FakeGridFSBucket.uploaded["metadata"]["content_type"] == "application/pdf"
    assert len(pdf_upload.transactions.inserted) == 1
    assert pdf_upload.transactions.inserted[0]["recorded_at"]
    assert pdf_upload.transactions.inserted[0]["source_document_id"] == "stored-file-id"
    assert pdf_upload.transactions.inserted[0]["uploaded_by"] == "admin@example.com"
    assert pdf_upload.transactions.inserted[0]["source_filename"] == "report.pdf"
    assert pdf_upload.uploads.records[0]["filename"] == "report.pdf"
    assert pdf_upload.uploads.records[0]["transactions_imported"] == 1
    assert pdf_upload.uploads.records[0]["file_id"] == "stored-file-id"
    assert pdf_upload.audit.entry["action"] == "PDF_UPLOAD"
    assert pdf_upload.audit.entry["actor_email"] == "admin@example.com"


def test_pdf_upload_rejects_statement_without_extractable_transactions(pdf_upload, monkeypatch):
    monkeypatch.setattr(api_server, "parse_statement_pdf", lambda _content, _account: [])

    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(
            api_server.upload_pdf(
                file=UploadFile(filename="statement.pdf", file=io.BytesIO(b"%PDF-1.7 document")),
                authorization="Bearer admin-token",
            )
        )

    assert error.value.status_code == 422
    assert FakeGridFSBucket.uploaded is None
    assert pdf_upload.transactions.inserted == []


def test_uploaded_pdf_can_be_downloaded_by_its_owner(pdf_upload):
    file_id = ObjectId()
    FakeGridFSBucket.uploaded = {"content": b"%PDF-1.7 document"}
    pdf_upload.uploads.records.append(
        {
            "id": "pdf-history-id",
            "filename": "statement.pdf",
            "content_type": "application/pdf",
            "uploaded_by": "admin@example.com",
            "file_id": str(file_id),
        }
    )

    response = asyncio.run(
        api_server.download_uploaded_pdf("pdf-history-id", "Bearer admin-token")
    )

    async def read_body():
        return b"".join([chunk async for chunk in response.body_iterator])

    assert response.media_type == "application/pdf"
    assert asyncio.run(read_body()) == b"%PDF-1.7 document"


@pytest.mark.parametrize(
    ("filename", "content_kind", "status_code"),
    [
        ("report.csv", "pdf_content", 400),
        ("report.pdf", "invalid_pdf", 400),
        ("report.pdf", "oversized_pdf", 413),
    ],
)
def test_pdf_upload_rejects_invalid_file(pdf_upload, filename, content_kind, status_code):
    content = {
        "pdf_content": b"%PDF-1.7",
        "invalid_pdf": b"not a pdf",
        "oversized_pdf": b"%PDF-" + b"x" * api_server.MAX_PDF_SIZE,
    }[content_kind]
    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(
            api_server.upload_pdf(
                file=UploadFile(filename=filename, file=io.BytesIO(content)),
                authorization="Bearer admin-token",
            )
        )

    assert error.value.status_code == status_code
    assert FakeGridFSBucket.uploaded is None


def test_pdf_upload_requires_admin_role(pdf_upload):
    api_server.TOKENS["investigator-token"] = {
        "email": "investigator@example.com",
        "name": "Investigator",
        "role": "investigator",
    }

    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(
            api_server.upload_pdf(
                file=UploadFile(filename="report.pdf", file=io.BytesIO(b"%PDF-1.7")),
                authorization="Bearer investigator-token",
            )
        )

    assert error.value.status_code == 403


def test_admin_uploads_are_isolated_by_account(pdf_upload, monkeypatch):
    api_server.TOKENS["admin-two-token"] = {
        "email": "admin2@example.com",
        "name": "Admin Two",
        "role": "admin",
    }
    api_server.TOKENS["investigator-token"] = {
        "email": "investigator@example.com",
        "name": "Investigator",
        "role": "investigator",
    }
    pdf_upload.transactions.inserted.append(
        {
            **api_server.prepare_transaction(api_server.SEED[0]),
            "id": "seed-0001",
        }
    )

    csv_content = (
        "type,amount,nameOrig,nameDest,oldbalanceOrg,newbalanceOrig\n"
        "TRANSFER,250000,ADMIN1_CSV_ORIG,ADMIN1_CSV_DEST,250000,0\n"
    ).encode("utf-8")
    asyncio.run(
        api_server.upload_csv(
            file=UploadFile(filename="admin1.csv", file=io.BytesIO(csv_content)),
            authorization="Bearer admin-token",
        )
    )

    monkeypatch.setattr(
        api_server,
        "parse_statement_pdf",
        lambda _content, _account: [
            {
                "step": 2,
                "transaction_date": "2026-12-02",
                "description": "Secret PDF wire",
                "type": "TRANSFER",
                "amount": 90000,
                "nameOrig": "ADMIN1_PDF_ORIG",
                "nameDest": "ADMIN1_PDF_DEST",
                "oldbalanceOrg": 100000,
                "newbalanceOrig": 10000,
                "oldbalanceDest": 0,
                "newbalanceDest": 0,
            }
        ],
    )
    asyncio.run(
        api_server.upload_pdf(
            file=UploadFile(filename="admin1-statement.pdf", file=io.BytesIO(b"%PDF-1.7 doc")),
            authorization="Bearer admin-token",
        )
    )

    admin1_rows = asyncio.run(api_server.transactions(authorization="Bearer admin-token"))
    admin2_rows = asyncio.run(api_server.transactions(authorization="Bearer admin-two-token"))
    investigator_rows = asyncio.run(api_server.transactions(authorization="Bearer investigator-token"))

    assert len(admin1_rows) == 2
    assert admin2_rows == []
    assert investigator_rows == []

    admin1_overview = asyncio.run(api_server.overview(authorization="Bearer admin-token"))
    admin2_overview = asyncio.run(api_server.overview(authorization="Bearer admin-two-token"))
    investigator_overview = asyncio.run(api_server.overview(authorization="Bearer investigator-token"))
    assert admin1_overview["total"] == 2
    assert admin2_overview["total"] == 0
    assert investigator_overview["total"] == 0

    history = asyncio.run(api_server.upload_history("Bearer admin-token"))
    assert {item["filename"] for item in history} == {"admin1.csv", "admin1-statement.pdf"}
    assert asyncio.run(api_server.upload_history("Bearer admin-two-token")) == []

    page_rows = asyncio.run(
        api_server.transactions(
            limit=1,
            offset=1,
            authorization="Bearer admin-token",
        )
    )
    assert len(page_rows) == 1

    admin1_report = asyncio.run(api_server.reports_monitoring(authorization="Bearer admin-token"))
    admin2_report = asyncio.run(api_server.reports_monitoring(authorization="Bearer admin-two-token"))
    investigator_report = asyncio.run(api_server.reports_monitoring(authorization="Bearer investigator-token"))
    assert admin1_report["summary"]["total_transactions"] == 2
    assert admin2_report["summary"]["total_transactions"] == 0
    assert investigator_report["summary"]["total_transactions"] == 0
    assert any("admin1-statement.pdf" in entry["detail"] for entry in admin1_report["recent_activity"])
    assert admin2_report["recent_activity"] == []
    assert investigator_report["recent_activity"] == []

    private_tx_id = admin1_rows[0]["id"]
    with pytest.raises(api_server.HTTPException) as admin_two_detail_error:
        asyncio.run(
            api_server.transaction_detail(private_tx_id, authorization="Bearer admin-two-token")
        )
    assert admin_two_detail_error.value.status_code == 404
    with pytest.raises(api_server.HTTPException) as investigator_detail_error:
        asyncio.run(api_server.transaction_detail(private_tx_id, authorization="Bearer investigator-token"))
    assert investigator_detail_error.value.status_code == 404

    async def collect_csv(auth_header):
        response = await api_server.export_csv(authorization=auth_header)
        return b"".join([chunk async for chunk in response.body_iterator]).decode("utf-8")

    admin1_csv = asyncio.run(collect_csv("Bearer admin-token"))
    admin2_csv = asyncio.run(collect_csv("Bearer admin-two-token"))
    investigator_csv = asyncio.run(collect_csv("Bearer investigator-token"))
    assert "ADMIN1_CSV_ORIG" in admin1_csv
    assert "ADMIN1_PDF_ORIG" in admin1_csv
    assert "ADMIN1_CSV_ORIG" not in admin2_csv
    assert "ADMIN1_PDF_ORIG" not in admin2_csv
    assert "ADMIN1_CSV_ORIG" not in investigator_csv
    assert "ADMIN1_PDF_ORIG" not in investigator_csv


def test_reports_cache_reuses_metrics_until_account_changes(pdf_upload, monkeypatch):
    models = (
        api_server.IsolationForestAnomalyDetector(),
        api_server.RandomForestFraudClassifier(),
        api_server.LogisticRegressionFraudClassifier(),
    )
    monkeypatch.setitem(api_server.ACCOUNT_MODELS, "admin@example.com", models)
    api_server.REPORTS_CACHE.clear()
    calls = []

    def fake_evaluate(*_args):
        calls.append(True)
        return {"summary": {"total_transactions": 0}, "models": []}

    monkeypatch.setattr(api_server, "evaluate_models", fake_evaluate)

    first = asyncio.run(api_server.reports_monitoring("Bearer admin-token"))
    second = asyncio.run(api_server.reports_monitoring("Bearer admin-token"))
    assert len(calls) == 1
    assert first["summary"] == second["summary"]

    api_server._bump_account_version("admin@example.com")
    asyncio.run(api_server.reports_monitoring("Bearer admin-token"))
    assert len(calls) == 2
