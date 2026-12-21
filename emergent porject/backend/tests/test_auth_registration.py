import asyncio
import os
from types import SimpleNamespace

import bcrypt
import pytest
from pydantic import ValidationError

pytest.importorskip("motor")
pytest.importorskip("pymongo")

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "smartpayguard_test")

from backend import server as api_server


class FakeUsers:
    def __init__(self):
        self.accounts = {}

    async def find_one(self, query):
        return self.accounts.get(query["email"])

    async def insert_one(self, account):
        if account["email"] in self.accounts:
            raise api_server.DuplicateKeyError("duplicate email")
        self.accounts[account["email"]] = account

    async def delete_one(self, query):
        self.accounts.pop(query["email"], None)


class FakeAudit:
    async def insert_one(self, _entry):
        pass


@pytest.fixture
def auth_api(monkeypatch):
    users = FakeUsers()
    monkeypatch.setattr(
        api_server,
        "db",
        SimpleNamespace(users=users, audit=FakeAudit()),
    )
    api_server.TOKENS.clear()
    return users


def test_registration_creates_investigator_and_signs_in_immediately(auth_api):
    registration = asyncio.run(
        api_server.register(
            api_server.RegisterInput(
                name="  Alex Analyst  ",
                email="Alex@Example.com",
                password="correct-horse",
            )
        )
    )

    stored = auth_api.accounts["alex@example.com"]
    assert registration["user"] == {
        "email": "alex@example.com",
        "name": "Alex Analyst",
        "role": "investigator",
    }
    assert registration["token"] in api_server.TOKENS
    assert stored["role"] == "investigator"
    assert "email_verification" not in stored
    assert "email_verified" not in stored
    assert bcrypt.checkpw(b"correct-horse", stored["password_hash"])
    assert "password" not in registration["user"]
    assert "password_hash" not in registration["user"]

    signed_in = asyncio.run(
        api_server.login(
            api_server.LoginInput(
                email="ALEX@example.com",
                password="correct-horse",
            )
        )
    )
    assert signed_in["user"] == registration["user"]

    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(api_server.require_admin(f"Bearer {registration['token']}"))
    assert error.value.status_code == 403


def test_registration_rejects_duplicate_email(auth_api):
    body = api_server.RegisterInput(
        name="Alex Analyst",
        email="alex@example.com",
        password="correct-horse",
    )
    asyncio.run(api_server.register(body))

    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(api_server.register(body))

    assert error.value.status_code == 409


def test_account_owner_can_delete_account(auth_api):
    registration = asyncio.run(
        api_server.register(
            api_server.RegisterInput(
                name="Delete Me",
                email="delete@example.com",
                password="correct-horse",
            )
        )
    )

    result = asyncio.run(
        api_server.delete_account(f"Bearer {registration['token']}")
    )

    assert result == {"deleted": True, "email": "delete@example.com"}
    assert "delete@example.com" not in auth_api.accounts
    assert registration["token"] not in api_server.TOKENS


def test_login_rejects_incorrect_password(auth_api):
    asyncio.run(
        api_server.register(
            api_server.RegisterInput(
                name="Alex Analyst",
                email="alex@example.com",
                password="correct-horse",
            )
        )
    )

    with pytest.raises(api_server.HTTPException) as error:
        asyncio.run(
            api_server.login(
                api_server.LoginInput(
                    email="alex@example.com",
                    password="incorrect-password",
                )
            )
        )

    assert error.value.status_code == 401


def test_registration_requires_eight_character_password():
    with pytest.raises(ValidationError):
        api_server.RegisterInput(
            name="Alex Analyst",
            email="alex@example.com",
            password="short",
        )


def test_admin_registration_succeeds_without_invite_code(auth_api):
    body = api_server.RegisterInput(
        name="Admin User",
        email="admin@example.com",
        password="correct-horse",
        role="admin",
    )

    registration = asyncio.run(api_server.register(body))
    assert registration["user"]["role"] == "admin"
    assert auth_api.accounts["admin@example.com"]["role"] == "admin"
    assert asyncio.run(
        api_server.require_admin(f"Bearer {registration['token']}")
    )["email"] == "admin@example.com"


def test_registration_rejects_unsupported_roles():
    with pytest.raises(ValidationError):
        api_server.RegisterInput(
            name="Admin User",
            email="admin@example.com",
            password="correct-horse",
            role="superuser",
        )
