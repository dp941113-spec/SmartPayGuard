import asyncio
import json
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("motor")
pytest.importorskip("pymongo")

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "smartpayguard_test")

from backend import server as api_server


class FakeCollection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    async def find_one(self, query, projection=None):
        for doc in self.docs:
            if all(doc.get(k) == v for k, v in query.items()):
                result = dict(doc)
                if projection and projection.get("_id") == 0:
                    result.pop("_id", None)
                return result
        return None

    def find(self, query=None, projection=None):
        query = query or {}
        rows = [
            dict(doc)
            for doc in self.docs
            if all(doc.get(key) == value for key, value in query.items())
        ]
        if projection and projection.get("_id") == 0:
            for row in rows:
                row.pop("_id", None)
        return FakeCursor(rows)

    async def insert_one(self, doc):
        stored = dict(doc)
        self.docs.append(stored)
        doc["_id"] = "fake-object-id"

    async def update_one(self, query, update):
        matched = 0
        for doc in self.docs:
            if all(doc.get(k) == v for k, v in query.items()):
                matched += 1
                doc.update(update.get("$set", {}))
        return SimpleNamespace(matched_count=matched)

    async def bulk_write(self, operations, ordered=False):
        for operation in operations:
            for doc in self.docs:
                if all(
                    doc.get(key) == value
                    for key, value in operation._filter.items()
                ):
                    doc.update(operation._doc.get("$set", {}))


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length=None):
        return self.rows[:length] if length is not None else list(self.rows)


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def insert_one(self, entry):
        self.entries.append(entry)


def test_is_groq_configured_rejects_empty_and_placeholder(monkeypatch):
    monkeypatch.setattr(api_server, "GROQ_API_KEY", "")
    assert api_server.is_groq_configured() is False

    monkeypatch.setattr(api_server, "GROQ_API_KEY", "gsk_your_actual_groq_api_key_here")
    assert api_server.is_groq_configured() is False

    monkeypatch.setattr(api_server, "GROQ_API_KEY", "gsk_live_test_token")
    assert api_server.is_groq_configured() is True


def test_ai_analysis_requires_configured_key(monkeypatch):
    tx = {
        **api_server.prepare_transaction(api_server.SEED[1]),
        "id": "seed-0002",
        "uploaded_by": "admin@smartpayguard.com",
    }
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(
            transactions=FakeCollection([tx]),
            sessions=FakeCollection(),
            audit=FakeAudit(),
        ),
    )
    api_server.TOKENS.clear()
    api_server.TOKENS["tok-1"] = {"email": "admin@smartpayguard.com", "name": "Admin", "role": "admin"}
    monkeypatch.setattr(api_server, "GROQ_API_KEY", "")

    with pytest.raises(api_server.HTTPException) as exc:
        asyncio.run(api_server.ai_analysis("seed-0002", authorization="Bearer tok-1"))

    assert exc.value.status_code == 503


def test_ai_analysis_persists_groq_response(monkeypatch):
    tx = {
        **api_server.prepare_transaction(api_server.SEED[1]),
        "id": "seed-0002",
        "uploaded_by": "admin@smartpayguard.com",
    }
    tx_col = FakeCollection([tx])
    audit_col = FakeAudit()
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(
            transactions=tx_col,
            sessions=FakeCollection(),
            audit=audit_col,
        ),
    )
    api_server.TOKENS.clear()
    api_server.TOKENS["tok-1"] = {"email": "admin@smartpayguard.com", "name": "Admin", "role": "admin"}
    monkeypatch.setattr(api_server, "GROQ_API_KEY", "gsk_live_test_token")

    class FakeHttpResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "model": "llama-3.3-70b-versatile",
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "summary": "Large transfer drains origin balance to near zero.",
                                        "recommendation": "Block",
                                        "key_indicators": ["High transfer amount", "Balance depletion"],
                                        "next_steps": ["Freeze outbound transfer"],
                                    }
                                )
                            }
                        }
                    ],
                }
            ).encode("utf-8")

    from backend import groq_service

    monkeypatch.setattr(groq_service.urllib.request, "urlopen", lambda req, timeout=25: FakeHttpResponse())

    updated = asyncio.run(api_server.ai_analysis("seed-0002", authorization="Bearer tok-1"))
    assert updated["ai_analysis"]["recommendation"] == "Block"
    assert updated["ai_analysis"]["summary"] == "Large transfer drains origin balance to near zero."
    assert updated["ai_analysis"]["key_indicators"] == ["High transfer amount", "Balance depletion"]
    assert updated["ai_analysis"]["next_steps"] == ["Freeze outbound transfer"]
    assert updated["ai_analysis"]["reporting_resources"][0]["text"] == "1930"
    assert updated["ai_analysis"]["reporting_resources"][1]["href"] == "https://cybercrime.gov.in"
    assert audit_col.entries[-1]["action"] == "AI_ANALYSIS"


def test_ai_chat_is_admin_only_and_returns_reply(monkeypatch):
    audit_col = FakeAudit()
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(
            transactions=FakeCollection(),
            sessions=FakeCollection(),
            audit=audit_col,
        ),
    )
    api_server.TOKENS.clear()
    api_server.TOKENS["tok-admin"] = {"email": "admin@smartpayguard.com", "name": "Admin", "role": "admin"}
    api_server.TOKENS["tok-investigator"] = {
        "email": "analyst@smartpayguard.com",
        "name": "Analyst",
        "role": "investigator",
    }
    monkeypatch.setattr(api_server, "GROQ_API_KEY", "gsk_live_test_token")

    class FakeHttpResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {
                    "model": "llama-3.3-70b-versatile",
                    "choices": [{"message": {"content": "Review the alert and verify it with the bank."}}],
                }
            ).encode("utf-8")

    from backend import groq_service

    captured_request = {}

    def fake_urlopen(request, timeout=25):
        captured_request["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeHttpResponse()

    monkeypatch.setattr(groq_service.urllib.request, "urlopen", fake_urlopen)
    chat_input = api_server.ChatInput(
        messages=[{"role": "user", "content": "How should I review a high-risk transfer?"}]
    )
    with pytest.raises(api_server.HTTPException) as exc:
        asyncio.run(api_server.ai_chat(chat_input, authorization="Bearer tok-investigator"))
    assert exc.value.status_code == 403

    response = asyncio.run(api_server.ai_chat(chat_input, authorization="Bearer tok-admin"))
    assert response["reply"] == "Review the alert and verify it with the bank."
    assert response["model"] == "llama-3.3-70b-versatile"
    assert audit_col.entries[-1]["action"] == "AI_CHAT"
    assert audit_col.entries[-1]["detail"] == "Admin AI assistant"
    system_prompt = captured_request["payload"]["messages"][0]["content"]
    assert "risk score combines pattern (60%), anomaly (25%), and network (15%)" in system_prompt
    assert "A greeting or typo alone is not a sign of distress." in system_prompt
    assert "Never invent helpline numbers" in system_prompt


def test_ai_chat_greeting_gets_relevant_reply_without_calling_groq(monkeypatch):
    from backend import groq_service

    def unexpected_groq_call(*args, **kwargs):
        pytest.fail("A greeting should be answered without calling Groq")

    monkeypatch.setattr(groq_service.urllib.request, "urlopen", unexpected_groq_call)

    response = groq_service.call_groq_chat(
        [{"role": "user", "content": "hii"}],
        api_key="",
        model="unused-model",
    )

    assert response["model"] == "SmartPay Guard"
    assert response["reply"].startswith("Hi!")
    assert "fraud alerts" in response["reply"]
    assert "distress" not in response["reply"]


def test_session_lookup_survives_memory_reset_and_ingest_excludes_object_id(monkeypatch):
    tx_col = FakeCollection()
    sessions_col = FakeCollection([{"token": "persisted-tok", "email": "admin@smartpayguard.com"}])
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(
            transactions=tx_col,
            sessions=sessions_col,
            audit=FakeAudit(),
        ),
    )
    api_server.TOKENS.clear()

    created = asyncio.run(
        api_server.ingest(
            api_server.IngestInput(
                transaction={"type": "TRANSFER", "amount": 150000, "nameOrig": "C1", "nameDest": "M1"}
            ),
            authorization="Bearer persisted-tok",
        )
    )
    assert "_id" not in created
    assert "persisted-tok" in api_server.TOKENS
