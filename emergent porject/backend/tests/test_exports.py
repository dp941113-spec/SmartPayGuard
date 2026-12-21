from io import BytesIO
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from backend import server as api_server


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, key, direction):
        self.rows = sorted(self.rows, key=lambda row: row.get(key, 0), reverse=direction < 0)
        return self

    async def to_list(self, length=None):
        return list(self.rows)


class FakeTransactions:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query=None, projection=None):
        return FakeCursor(self.rows)

    async def find_one(self, query=None):
        return next((row for row in self.rows if row.get("id") == query.get("id")), None)


@pytest.mark.asyncio
async def test_csv_export_returns_utf8_download(monkeypatch):
    rows = [
        {
            "id": "tx-csv-1",
            "step": 1,
            "type": "PAYMENT",
            "amount": 25000,
            "nameOrig": "Dhruv",
        }
    ]
    monkeypatch.setattr(api_server, "db", SimpleNamespace(transactions=FakeTransactions(rows)))

    async def fake_require_auth(token):
        return token

    monkeypatch.setattr(api_server, "require_auth", fake_require_auth)

    response = await api_server.export_csv(
        authorization="Bearer export-token",
    )
    content = b"".join([chunk async for chunk in response.body_iterator])

    assert response.media_type == "text/csv; charset=utf-8"
    assert "smartpayguard-transactions.csv" in response.headers["Content-Disposition"]
    assert content.startswith(b"\xef\xbb\xbf")
    assert b"tx-csv-1" in content
    assert b"nameOrig" in content


@pytest.mark.asyncio
async def test_csv_and_pdf_exports_can_be_scoped_to_review_status(monkeypatch):
    rows = [
        {
            "id": "tx-approved",
            "step": 1,
            "recorded_at": "2026-12-07T10:00:00Z",
            "type": "TRANSFER",
            "amount": 1250,
            "nameOrig": "ACCOUNT-APPROVED",
            "nameDest": "DEST-APPROVED",
            "risk_level": "High",
            "risk_score": 65,
            "review_status": "Approved",
        },
        {
            "id": "tx-blocked",
            "step": 2,
            "recorded_at": "2026-12-07T11:00:00Z",
            "type": "TRANSFER",
            "amount": 2250,
            "nameOrig": "ACCOUNT-BLOCKED",
            "nameDest": "DEST-BLOCKED",
            "risk_level": "Critical",
            "risk_score": 85,
            "review_status": "Blocked",
        },
    ]
    monkeypatch.setattr(api_server, "db", SimpleNamespace(transactions=FakeTransactions(rows)))

    async def fake_require_auth(_token):
        return "authenticated"

    monkeypatch.setattr(api_server, "require_auth", fake_require_auth)

    csv_response = await api_server.export_csv(
        authorization="Bearer export-token",
        review_status="Approved",
    )
    csv_content = b"".join([chunk async for chunk in csv_response.body_iterator]).decode("utf-8-sig")
    assert "tx-approved" in csv_content
    assert "tx-blocked" not in csv_content
    assert "smartpayguard-transactions-approved.csv" in csv_response.headers["Content-Disposition"]

    pdf_response = await api_server.export_pdf(
        authorization="Bearer export-token",
        review_status="Blocked",
    )
    pdf_content = b"".join([chunk async for chunk in pdf_response.body_iterator])
    pdf_text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf_content)).pages)
    assert "tx-blocked" in pdf_text
    assert "tx-approved" not in pdf_text
    assert "smartpayguard-transactions-blocked.pdf" in pdf_response.headers["Content-Disposition"]


@pytest.mark.asyncio
async def test_pdf_export_returns_authenticated_downloadable_report(monkeypatch):
    rows = [
        {
            "id": "tx-export-1",
            "step": 1,
            "recorded_at": "2026-12-07T10:00:00Z",
            "type": "TRANSFER",
            "amount": 1250,
            "nameOrig": "ACCOUNT-1",
            "nameDest": "ACCOUNT-2",
            "risk_level": "High",
            "risk_score": 65,
            "review_status": "Approved",
        }
    ]
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(transactions=FakeTransactions(rows)),
    )
    authorized_tokens = []

    async def fake_require_auth(token):
        authorized_tokens.append(token)

    monkeypatch.setattr(api_server, "require_auth", fake_require_auth)

    response = await api_server.export_pdf(authorization="Bearer export-token")
    content = b"".join([chunk async for chunk in response.body_iterator])
    extracted_text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)

    assert response.media_type == "application/pdf"
    assert "smartpayguard-transactions.pdf" in response.headers["Content-Disposition"]
    assert authorized_tokens == ["Bearer export-token"]
    assert "SmartPay Guard Transaction Report" in extracted_text
    assert "tx-export-1" in extracted_text
    assert "ACCOUNT-2" in extracted_text
    assert "Approved" in extracted_text


@pytest.mark.asyncio
async def test_transaction_detail_pdf_is_authenticated_and_downloadable(monkeypatch):
    rows = [
        {
            "id": "tx-personal-1",
            "step": 3,
            "recorded_at": "2026-12-09T10:30:00Z",
            "type": "TRANSFER",
            "amount": 4750,
            "nameOrig": "PERSONAL-ORIGIN",
            "nameDest": "PERSONAL-DESTINATION",
            "oldbalanceOrg": 10000,
            "newbalanceOrig": 5250,
            "oldbalanceDest": 200,
            "newbalanceDest": 4950,
            "risk_level": "High",
            "risk_score": 72,
            "confidence": 91,
            "review_status": "Pending",
            "reasons": ["Large amount", "Unusual destination"],
            "analyst_note": "Needs verification",
            "shap_contributions": [
                {"feature": "Transaction Amount", "value": "INR 4,750", "contribution": 12.5}
            ],
            "triggered_rules": [
                {"id": "R1", "name": "High-Value Threshold", "triggered": True, "detail": "Test rule details"}
            ],
            "ai_analysis": {
                "recommendation": "Review",
                "summary": "Potentially unusual transfer",
                "key_indicators": ["Unusual destination"],
                "next_steps": ["Contact account owner"],
                "reporting_resources": [
                    {"label": "Help", "text": "Support", "href": "https://example.com"}
                ],
            },
            "uploaded_by": "owner@example.com",
        }
    ]
    monkeypatch.setattr(api_server, "db", SimpleNamespace(transactions=FakeTransactions(rows)))

    async def fake_require_user(token):
        assert token == "Bearer personal-token"
        return {"token": "personal-token", "email": "owner@example.com", "role": "investigator"}

    monkeypatch.setattr(api_server, "require_user", fake_require_user)

    response = await api_server.export_transaction_detail_pdf(
        transaction_id="tx-personal-1",
        authorization="Bearer personal-token",
    )
    content = b"".join([chunk async for chunk in response.body_iterator])
    extracted_text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)

    assert response.media_type == "application/pdf"
    assert "transaction-tx-personal-1.pdf" in response.headers["Content-Disposition"]
    assert "Transaction Detail" in extracted_text
    assert "tx-personal-1" in extracted_text
    assert "PERSONAL-ORIGIN" in extracted_text
    assert "Needs verification" in extracted_text
    assert "Feature-level risk contributions" in extracted_text
    assert "Transaction Amount" in extracted_text
    assert "Rule-based checks" in extracted_text
    assert "Transaction relationship graph" in extracted_text
    assert "PERSONAL-DESTINATION" in extracted_text
    assert "Destination balance" not in extracted_text
    assert "Potentially unusual transfer" in extracted_text
    assert "Contact account owner" in extracted_text
