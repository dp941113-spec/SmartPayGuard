"""Regression coverage for Smartpayguard authentication, scoring, review, upload, and export APIs."""
import csv
import io
import os

import requests


BASE_URL = os.environ["SMARTPAYGUARD_URL"].rstrip("/")


def test_primary_api_flow():
    session = requests.Session()
    bad = session.post(f"{BASE_URL}/api/auth/login", json={"email": "bad@example.com", "password": "wrong"})
    assert bad.status_code == 401
    login = session.post(f"{BASE_URL}/api/auth/login", json={"email": "admin@smartpayguard.com", "password": "SmartPay@2025"})
    assert login.status_code == 200 and login.json()["user"]["email"] == "admin@smartpayguard.com"
    session.headers["Authorization"] = f"Bearer {login.json()['token']}"

    overview = session.get(f"{BASE_URL}/api/overview")
    assert overview.status_code == 200 and overview.json()["total"] >= 8
    rows = session.get(f"{BASE_URL}/api/transactions").json()
    assert rows and all("_id" not in row for row in rows)
    row = rows[0]
    detail = session.get(f"{BASE_URL}/api/transactions/{row['id']}")
    assert detail.status_code == 200 and {"risk_score", "confidence", "reasons", "pattern_score", "anomaly_score", "network_score"}.issubset(detail.json())

    created = session.post(f"{BASE_URL}/api/ingest", json={"transaction": {"type": "TRANSFER", "amount": 123456, "nameOrig": "TEST_API", "nameDest": "TEST_DEST", "oldbalanceOrg": 123456, "newbalanceOrig": 0}})
    assert created.status_code == 200 and created.json()["risk_level"] in {"Low", "Medium", "High", "Critical"}
    tx_id = created.json()["id"]
    review = session.patch(f"{BASE_URL}/api/transactions/{tx_id}/review", json={"status": "Approved", "note": "TEST_API review"})
    assert review.status_code == 200 and session.get(f"{BASE_URL}/api/transactions/{tx_id}").json()["review_status"] == "Approved"

    content = io.StringIO()
    writer = csv.DictWriter(content, fieldnames=["type", "amount", "nameOrig", "nameDest"])
    writer.writeheader()
    writer.writerow({"type": "PAYMENT", "amount": "99", "nameOrig": "TEST_CSV", "nameDest": "TEST_DEST"})
    upload = session.post(f"{BASE_URL}/api/upload", files={"file": ("sample_transactions.csv", content.getvalue(), "text/csv")})
    assert upload.status_code == 200 and upload.json()["count"] == 1 and "_id" not in upload.json()["preview"][0]

    exported = session.get(f"{BASE_URL}/api/export.csv")
    assert exported.status_code == 200 and "text/csv" in exported.headers.get("content-type", "") and "risk_score" in exported.text