"""Tests for Live Payment Gateway integration, HMAC signature verification, and webhook screening."""
import asyncio
import hashlib
import hmac
import json
import os
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

pytest.importorskip("motor")
pytest.importorskip("pymongo")

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "smartpayguard_test")

from backend import server as api_server
from backend.app.core.config import SANDBOX_GATEWAY_SECRET
from backend.app.schemas.requests import PaymentOrderInput, PaymentVerifyInput
from backend.app.services.payment_gateway import (
    create_gateway_order,
    gateway_decision_for_score,
    gateway_status,
    verify_payment_signature,
    verify_webhook_signature,
)


def test_sandbox_order_and_hmac_signature_verification():
    status = gateway_status()
    assert status["webhook_signature_verification"] is True
    assert "UPI" in status["supported_methods"]

    order = create_gateway_order(
        amount=4500.0,
        currency="INR",
        customer_id="CUST_101",
        merchant_id="MERCH_202",
        channel="UPI",
    )
    assert order["order_id"].startswith("order_spg_")
    assert verify_payment_signature(
        order["order_id"],
        order["suggested_payment_id"],
        order["suggested_signature"],
    ) is True
    assert verify_payment_signature(
        order["order_id"],
        order["suggested_payment_id"],
        "tampered_signature",
    ) is False


def test_gateway_decision_thresholds():
    assert gateway_decision_for_score(82) == ("BLOCKED", "Blocked")
    assert gateway_decision_for_score(60) == ("CHALLENGE_REVIEW", "Pending")
    assert gateway_decision_for_score(20) == ("APPROVED", "Approved")


def test_gateway_verify_and_webhook_endpoints(monkeypatch):
    stored_docs = []

    class FakeTransactions:
        def find(self, _query=None, _projection=None):
            class _Cursor:
                async def to_list(self, length=None):
                    return list(stored_docs)
            return _Cursor()

        async def insert_one(self, doc):
            stored_docs.append(dict(doc))

    class FakeAudit:
        async def insert_one(self, _entry):
            pass

    monkeypatch.setattr(api_server, "db", SimpleNamespace(transactions=FakeTransactions(), audit=FakeAudit()))
    api_server.TOKENS["gw-token"] = {"email": "gw@example.com", "name": "GW Admin", "role": "admin"}

    order = asyncio.run(
        api_server.payment_gateway_create_order(
            PaymentOrderInput(
                amount=150000.0,
                currency="INR",
                customer_id="CUST_RISK",
                merchant_id="MERCH_MULE",
                payment_method="TRANSFER",
                oldbalanceOrg=150000.0,
                oldbalanceDest=0.0,
            ),
            authorization="Bearer gw-token",
        )
    )

    verified = asyncio.run(
        api_server.payment_gateway_verify(
            PaymentVerifyInput(
                order_id=order["order_id"],
                payment_id=order["suggested_payment_id"],
                signature=order["suggested_signature"],
                amount=150000.0,
                currency="INR",
                customer_id="CUST_RISK",
                merchant_id="MERCH_MULE",
                payment_method="TRANSFER",
                oldbalanceOrg=150000.0,
                oldbalanceDest=0.0,
            ),
            authorization="Bearer gw-token",
        )
    )
    assert verified["verified"] is True
    assert verified["gateway_decision"] in {"BLOCKED", "CHALLENGE_REVIEW"}
    assert len(stored_docs) == 1

    # Invalid signature must be rejected
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            api_server.payment_gateway_verify(
                PaymentVerifyInput(
                    order_id=order["order_id"],
                    payment_id=order["suggested_payment_id"],
                    signature="bad_sig",
                    amount=500.0,
                    currency="INR",
                    customer_id="C1",
                    merchant_id="M1",
                    payment_method="UPI",
                ),
                authorization="Bearer gw-token",
            )
        )
    assert exc.value.status_code == 400

    # Webhook signature verification
    payload_bytes = json.dumps({
        "event": "payment.captured",
        "id": "pay_wh_001",
        "amount": 250000,
        "method": "PAYMENT",
        "customer_id": "CUST_WH",
        "merchant_id": "MERCH_WH",
        "owner_email": "gw@example.com",
    }).encode("utf-8")
    sig = hmac.new(SANDBOX_GATEWAY_SECRET.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    assert verify_webhook_signature(payload_bytes, sig, provider="sandbox") is True
    assert verify_webhook_signature(payload_bytes, "wrong", provider="sandbox") is False
