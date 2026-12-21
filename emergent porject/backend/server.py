import asyncio
import csv
import copy
import io
import json
import logging
import os
import re
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

ROOT_DIR = Path(__file__).parent
if str(ROOT_DIR.parent) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR.parent))

import bcrypt
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from gridfs.errors import NoFile
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket
from pypdf.errors import PdfReadError
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError, PyMongoError

try:
    import certifi
except ImportError:
    certifi = None

try:
    from groq_service import (
        GROQ_API_URL,
        call_groq_analysis as _call_groq_analysis,
        call_groq_chat as _call_groq_chat,
        is_groq_configured as _is_groq_configured,
    )
    from pdf_export import generate_transaction_detail_pdf, generate_transactions_pdf
    from statement_parser import StatementOCRError, parse_statement_pdf
except ImportError:
    from backend.groq_service import (
        GROQ_API_URL,
        call_groq_analysis as _call_groq_analysis,
        call_groq_chat as _call_groq_chat,
        is_groq_configured as _is_groq_configured,
    )
    from backend.pdf_export import generate_transaction_detail_pdf, generate_transactions_pdf
    from backend.statement_parser import StatementOCRError, parse_statement_pdf

from backend.app.ml.models import (
    MIN_TRAINING_SAMPLES,
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
)
from backend.app.ml.trainer import (
    generate_synthetic_paysim_dataset,
    load_account_models,
    save_account_models,
    train_models_pipeline,
)
from backend.app.ml.evaluator import (
    evaluate_models,
    run_testing_pipeline,
)
from backend.app.ml.graph_detector import (
    build_transaction_network,
    create_graph_risk_context,
)
from backend.app.ml.explainability import compute_shap_contributions
from backend.app.ml.scorer import (
    SEED,
    compute_data_quality,
    evaluate_rules,
    prepare_transaction,
    prepare_transactions_batch,
    score,
    score_batch,
)
from backend.app.schemas.requests import (
    ChatInput,
    IngestInput,
    LoginInput,
    PaymentOrderInput,
    PaymentVerifyInput,
    RegisterInput,
    ReviewInput,
    TestPipelineInput,
    TrainModelsInput,
)
from backend.app.services.payment_gateway import (
    create_gateway_order,
    gateway_decision_for_score,
    gateway_status,
    verify_payment_signature,
    verify_webhook_signature,
)

load_dotenv(ROOT_DIR / ".env", override=True)
MONGO_URL = os.environ.get("MONGO_URL", "").strip()
DB_NAME = os.environ.get("DB_NAME", "").strip()
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
if not MONGO_URL or not DB_NAME:
    raise RuntimeError("Set MONGO_URL and DB_NAME in backend/.env before starting the API.")

client_kwargs: dict[str, Any] = {"serverSelectionTimeoutMS": 3000}
if certifi is not None and (
    MONGO_URL.startswith("mongodb+srv://")
    or "tls=true" in MONGO_URL.lower()
    or "ssl=true" in MONGO_URL.lower()
):
    client_kwargs["tlsCAFile"] = certifi.where()
client = AsyncIOMotorClient(MONGO_URL, **client_kwargs)
db = client[DB_NAME]
db_backend = "mongodb"
logger = logging.getLogger(__name__)
api = APIRouter(prefix="/api")
TOKENS: dict[str, dict[str, str]] = {}
ACCOUNT_MODELS: dict[
    str,
    tuple[
        IsolationForestAnomalyDetector,
        RandomForestFraudClassifier,
        LogisticRegressionFraudClassifier,
    ],
] = {}
ACCOUNT_DATA_VERSION: dict[str, int] = {}
OVERVIEW_CACHE: dict[tuple[int, str, int, int, int, int], dict[str, Any]] = {}
REPORTS_CACHE: dict[tuple[int, str, int, int, int, int], dict[str, Any]] = {}

OVERVIEW_PROJECTION = {
    "_id": 0,
    "uploaded_by": 1,
    "risk_level": 1,
    "isFraud": 1,
    "is_fraud": 1,
    "review_status": 1,
    "step": 1,
    "type": 1,
    "amount": 1,
    "nameOrig": 1,
    "nameDest": 1,
}
TRANSACTION_SUMMARY_PROJECTION = {
    "_id": 0,
    "id": 1,
    "uploaded_by": 1,
    "nameOrig": 1,
    "nameDest": 1,
    "recorded_at": 1,
    "type": 1,
    "amount": 1,
    "risk_level": 1,
    "risk_score": 1,
    "confidence": 1,
    "review_status": 1,
    "isFraud": 1,
    "is_fraud": 1,
    "step": 1,
}
REPORT_PROJECTION = {
    "_id": 0,
    "id": 1,
    "uploaded_by": 1,
    "risk_level": 1,
    "review_status": 1,
    "amount": 1,
    "risk_score": 1,
    "anomaly_score": 1,
    "isFraud": 1,
    "is_fraud": 1,
    "source_document_id": 1,
    "type": 1,
    "nameOrig": 1,
    "nameDest": 1,
    "oldbalanceOrg": 1,
    "newbalanceOrig": 1,
    "oldbalanceDest": 1,
    "newbalanceDest": 1,
}
GRAPH_CONTEXT_PROJECTION = {
    "_id": 0,
    "id": 1,
    "uploaded_by": 1,
    "nameOrig": 1,
    "nameDest": 1,
    "amount": 1,
    "type": 1,
    "risk_level": 1,
    "isFraud": 1,
    "is_fraud": 1,
    "oldbalanceOrg": 1,
    "newbalanceOrig": 1,
}
ML_PIPELINE_PROJECTION = {
    "_id": 0,
    "id": 1,
    "uploaded_by": 1,
    "source_document_id": 1,
    "isFraud": 1,
    "is_fraud": 1,
    "type": 1,
    "amount": 1,
    "nameOrig": 1,
    "nameDest": 1,
    "oldbalanceOrg": 1,
    "newbalanceOrig": 1,
    "oldbalanceDest": 1,
    "newbalanceDest": 1,
    "risk_level": 1,
}
DEMO_EMAIL = "admin@smartpayguard.com"
DEMO_PASSWORD = "SmartPay@2025"
MAX_PDF_SIZE = 10 * 1024 * 1024


def extract_token(token: Optional[str]) -> Optional[str]:
    if token and token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token or None


def account_models_for(
    email: str,
) -> tuple[
    IsolationForestAnomalyDetector,
    RandomForestFraudClassifier,
    LogisticRegressionFraudClassifier,
]:
    account_email = email.strip().lower()
    if account_email not in ACCOUNT_MODELS:
        ACCOUNT_MODELS[account_email] = load_account_models(account_email)
    return ACCOUNT_MODELS[account_email]


def _bump_account_version(email: Optional[str]) -> None:
    if not email:
        return
    normalized = email.strip().lower()
    ACCOUNT_DATA_VERSION[normalized] = ACCOUNT_DATA_VERSION.get(normalized, 0) + 1
    for cache in (OVERVIEW_CACHE, REPORTS_CACHE):
        for key in [key for key in cache if key[1] == normalized]:
            cache.pop(key, None)


def _account_cache_key(
    email: str,
    models: tuple[
        IsolationForestAnomalyDetector,
        RandomForestFraudClassifier,
        LogisticRegressionFraudClassifier,
    ],
) -> tuple[int, str, int, int, int, int]:
    normalized = email.strip().lower()
    return (
        id(getattr(db, "transactions", db)),
        normalized,
        ACCOUNT_DATA_VERSION.get(normalized, 0),
        id(models[0]),
        id(models[1]),
        id(models[2]),
    )


async def require_auth(token: Optional[str]) -> str:
    user = await require_user(token)
    return user["token"]


async def require_user(token: Optional[str]) -> dict[str, str]:
    parsed = extract_token(token)
    if not parsed:
        raise HTTPException(status_code=401, detail="Session expired")
    if parsed in TOKENS:
        return {"token": parsed, **TOKENS[parsed]}
    sessions = getattr(db, "sessions", None)
    if sessions is not None:
        session = await sessions.find_one({"token": parsed})
        if session:
            role = session.get("role") or ("admin" if session.get("email") == DEMO_EMAIL else "investigator")
            info = {
                "email": session.get("email", ""),
                "name": session.get("name", ""),
                "role": role,
            }
            TOKENS[parsed] = info
            return {"token": parsed, **info}
    raise HTTPException(status_code=401, detail="Session expired")


async def require_admin(token: Optional[str]) -> dict[str, str]:
    user = await require_user(token)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin role required for this action")
    return user


async def issue_token(user: dict[str, str]) -> str:
    token = uuid.uuid4().hex
    role = user.get("role") or "investigator"
    TOKENS[token] = {"email": user["email"], "name": user["name"], "role": role}
    sessions = getattr(db, "sessions", None)
    if sessions is not None:
        await sessions.insert_one({
            "token": token,
            "email": user["email"],
            "name": user["name"],
            "role": role,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    return token


def is_groq_configured() -> bool:
    return _is_groq_configured(GROQ_API_KEY)


def call_groq_analysis(transaction: dict[str, Any]) -> dict[str, Any]:
    return _call_groq_analysis(transaction, api_key=GROQ_API_KEY, model=GROQ_MODEL)


def call_groq_chat(messages: list[dict[str, str]]) -> dict[str, str]:
    return _call_groq_chat(messages, api_key=GROQ_API_KEY, model=GROQ_MODEL)


async def get_current_user_optional(token: Optional[str]) -> Optional[dict[str, str]]:
    parsed = extract_token(token)
    if not parsed:
        return None
    if parsed in TOKENS:
        return {"token": parsed, **TOKENS[parsed]}
    sessions = getattr(db, "sessions", None)
    if sessions is not None:
        session = await sessions.find_one({"token": parsed})
        if session:
            role = session.get("role") or ("admin" if session.get("email") == DEMO_EMAIL else "investigator")
            info = {
                "email": session.get("email", ""),
                "name": session.get("name", ""),
                "role": role,
            }
            TOKENS[parsed] = info
            return {"token": parsed, **info}
    return None


def _owner_visibility_filter(field: str, email: Optional[str]) -> dict[str, Any]:
    if not email:
        return {}
    return {
        "$or": [
            {field: {"$exists": False}},
            {field: None},
            {field: email},
        ]
    }


def transaction_visibility_filter(user: Optional[dict[str, str]]) -> dict[str, Any]:
    if not user or not user.get("email"):
        return {"uploaded_by": {"$exists": False}}
    return {"uploaded_by": str(user["email"]).strip().lower()}


def is_transaction_visible(transaction: dict[str, Any], user: Optional[dict[str, str]]) -> bool:
    uploaded_by = transaction.get("uploaded_by")
    if not uploaded_by or not user or not user.get("email"):
        return False
    return str(uploaded_by).strip().lower() == str(user["email"]).strip().lower()


def audit_visibility_filter(user: Optional[dict[str, str]]) -> dict[str, Any]:
    if not user or not user.get("email"):
        return {"actor_email": {"$exists": False}}
    return {"actor_email": str(user["email"]).strip().lower()}


def is_audit_visible(entry: dict[str, Any], user: Optional[dict[str, str]]) -> bool:
    actor_email = entry.get("actor_email")
    if not actor_email or not user or not user.get("email"):
        return False
    return str(actor_email).strip().lower() == str(user["email"]).strip().lower()


async def audit(action: str, detail: str, actor_email: Optional[str] = None) -> None:
    entry: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "action": action,
        "detail": detail,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if actor_email:
        entry["actor_email"] = actor_email
    await db.audit.insert_one(entry)


async def refresh_account_models(
    account_email: str,
) -> tuple[
    IsolationForestAnomalyDetector,
    RandomForestFraudClassifier,
    LogisticRegressionFraudClassifier,
]:
    """Train models from one account's transactions, persist them, and update scores."""
    email = account_email.strip().lower()
    account_user = {"email": email}
    raw_transactions = await db.transactions.find(
        {"uploaded_by": email}, ML_PIPELINE_PROJECTION
    ).to_list(length=None)
    transactions = [
        tx for tx in raw_transactions if is_transaction_visible(tx, account_user)
    ]

    trained = await asyncio.to_thread(
        train_models_pipeline,
        transactions,
        account_email=email,
        use_synthetic_fallback=False,
        persist=True,
    )
    anomaly_model, fraud_model, lr_model = trained["instances"]
    # If account has no trained models yet, preserve any previously persisted models
    if not (anomaly_model.is_trained or fraud_model.is_trained or lr_model.is_trained):
        loaded_if, loaded_rf, loaded_lr = await asyncio.to_thread(load_account_models, email)
        if loaded_if.is_trained:
            anomaly_model = loaded_if
        if loaded_rf.is_trained:
            fraud_model = loaded_rf
        if loaded_lr.is_trained:
            lr_model = loaded_lr

    ACCOUNT_MODELS[email] = (anomaly_model, fraud_model, lr_model)

    if not anomaly_model.is_trained:
        logger.info(
            "Isolation Forest for %s not trained: need at least %s distinct transactions.",
            email,
            MIN_TRAINING_SAMPLES,
        )

    def _compute_batch_scores() -> list[dict[str, Any]]:
        graph_context = create_graph_risk_context(transactions)
        return score_batch(
            transactions,
            anomaly_model,
            fraud_model,
            lr_model,
            transactions,
            graph_context,
            include_shap=True,
        )

    scored_payloads = await asyncio.to_thread(_compute_batch_scores) if transactions else []
    score_updates = [
        UpdateOne(
            {"id": transaction["id"], "uploaded_by": email},
            {"$set": payload},
        )
        for transaction, payload in zip(transactions, scored_payloads)
        if transaction.get("id")
    ]
    for start in range(0, len(score_updates), 500):
        await db.transactions.bulk_write(score_updates[start : start + 500], ordered=False)
    _bump_account_version(email)
    return anomaly_model, fraud_model, lr_model


async def refresh_all_account_models() -> None:
    """Restore per-account model state from each owner's saved transactions."""
    ACCOUNT_MODELS.clear()
    account_emails = await db.transactions.distinct("uploaded_by")
    for email in sorted(
        {
            str(value).strip().lower()
            for value in account_emails
            if isinstance(value, str) and value.strip()
        }
    ):
        await refresh_account_models(email)


def serialize_transaction(transaction: dict[str, Any]) -> dict[str, Any]:
    if not transaction.get("recorded_at"):
        generation_time = getattr(transaction.get("_id"), "generation_time", None)
        if generation_time is not None:
            transaction["recorded_at"] = generation_time.isoformat()
    transaction.pop("_id", None)
    return transaction


async def backfill_upload_owners() -> None:
    """Backfill uploaded_by on PDF transactions from their GridFS file metadata."""
    files_collection = db["documents.files"]
    cursor = files_collection.find(
        {"metadata.uploaded_by": {"$exists": True, "$ne": ""}},
        {"_id": 1, "metadata.uploaded_by": 1, "filename": 1},
    )
    async for file_doc in cursor:
        uploaded_by = (file_doc.get("metadata") or {}).get("uploaded_by")
        if not uploaded_by:
            continue
        update_fields: dict[str, Any] = {"uploaded_by": uploaded_by}
        if file_doc.get("filename"):
            update_fields["source_filename"] = file_doc["filename"]
        await db.transactions.update_many(
            {
                "source_document_id": str(file_doc["_id"]),
                "$or": [{"uploaded_by": {"$exists": False}}, {"uploaded_by": None}],
            },
            {"$set": update_fields},
        )


async def remove_demo_transactions():
    demo_ids = [f"seed-{index:04d}" for index in range(1, len(SEED) + 1)]
    removed = await db.transactions.delete_many({"id": {"$in": demo_ids}})
    if removed.deleted_count:
        logger.info("Removed %d seeded demo transactions", removed.deleted_count)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global db, db_backend
    try:
        await client.admin.command("ping")
        db = client[DB_NAME]
        db_backend = "mongodb"
    except PyMongoError as error:
        logger.error("MongoDB connection failed: %s", error)
        raise RuntimeError(f"MongoDB connection failed: {error}") from error
    await db.users.create_index("email", unique=True)
    await db.transactions.create_index("id", unique=True)
    await db.transactions.create_index([("uploaded_by", 1), ("risk_score", -1)])
    await db.transactions.create_index([("uploaded_by", 1), ("step", 1)])
    await db.sessions.create_index("token", unique=True)
    await db.uploads.create_index([("uploaded_by", 1), ("uploaded_at", -1)])
    await db.audit.create_index([("actor_email", 1), ("created_at", -1)])
    await remove_demo_transactions()
    await backfill_upload_owners()
    yield
    client.close()


app = FastAPI(title="SmartPayGuard API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\]|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@api.get("/health")
async def health():
    try:
        await client.admin.command("ping")
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail=f"Database connection failed: {error}") from error
    return {
        "status": "ok",
        "database": "connected",
        "db_backend": "mongodb",
        "db_name": DB_NAME,
        "groq_configured": is_groq_configured(),
        "groq_model": GROQ_MODEL,
    }


@api.post("/auth/register")
async def register(body: RegisterInput):
    email = str(body.email).strip().lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    account = {
        "email": email,
        "name": body.name.strip(),
        "role": body.role,
        "password_hash": bcrypt.hashpw(
            body.password.encode("utf-8"), bcrypt.gensalt()
        ),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        await db.users.insert_one(account)
    except DuplicateKeyError as error:
        raise HTTPException(status_code=409, detail="An account with this email already exists") from error

    user = {"email": email, "name": account["name"], "role": account["role"]}
    token = await issue_token(user)
    await audit("REGISTER", email)
    return {"token": token, "user": user}


@api.post("/auth/login")
async def login(body: LoginInput):
    email = str(body.email).strip().lower()
    if email == DEMO_EMAIL and body.password == DEMO_PASSWORD:
        user = {"email": DEMO_EMAIL, "name": "Risk operations admin", "role": "admin"}
    else:
        account = await db.users.find_one({"email": email})
        if not account or not bcrypt.checkpw(
            body.password.encode("utf-8"), account["password_hash"]
        ):
            raise HTTPException(status_code=401, detail="Invalid admin credentials")
        user = {
            "email": account["email"],
            "name": account["name"],
            "role": account.get("role") or "investigator",
        }

    token = await issue_token(user)
    await audit("LOGIN", email)
    return {"token": token, "user": user}


@api.delete("/auth/account")
async def delete_account(authorization: Optional[str] = Header(default=None)):
    user = await require_user(authorization)
    email = str(user.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Session expired")
    if email == DEMO_EMAIL:
        raise HTTPException(status_code=400, detail="The demo account cannot be deleted")

    account = await db.users.find_one({"email": email})
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    await db.users.delete_one({"email": email})
    sessions = getattr(db, "sessions", None)
    if sessions is not None:
        await sessions.delete_many({"email": email})
    transactions = getattr(db, "transactions", None)
    owned_document_ids = []
    if transactions is not None:
        owned_rows = await transactions.find(
            {"uploaded_by": email},
            {"_id": 0, "source_document_id": 1},
        ).to_list(length=None)
        owned_document_ids = [
            str(row["source_document_id"])
            for row in owned_rows
            if row.get("source_document_id")
        ]
        await transactions.delete_many({"uploaded_by": email})
    if owned_document_ids:
        bucket = AsyncIOMotorGridFSBucket(db, bucket_name="documents")
        for document_id in owned_document_ids:
            try:
                await bucket.delete(ObjectId(document_id))
            except (InvalidId, TypeError, ValueError):
                continue
    uploads = getattr(db, "uploads", None)
    if uploads is not None:
        await uploads.delete_many({"uploaded_by": email})
    ACCOUNT_MODELS.pop(email, None)
    _bump_account_version(email)
    for token, token_user in list(TOKENS.items()):
        if str(token_user.get("email") or "").strip().lower() == email:
            TOKENS.pop(token, None)

    await audit("DELETE_ACCOUNT", email)
    return {"deleted": True, "email": email}


@api.get("/overview")
async def overview(authorization: Optional[str] = Header(default=None)):
    user = await require_user(authorization)
    models = account_models_for(user["email"])
    anomaly_model, fraud_model, lr_model = models
    cache_key = _account_cache_key(user["email"], models)
    cached = OVERVIEW_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    rows = await db.transactions.find(
        transaction_visibility_filter(user),
        OVERVIEW_PROJECTION,
    ).to_list(length=None)
    transactions = [row for row in rows if is_transaction_visible(row, user)]
    def build_overview() -> dict[str, Any]:
        counts = {level: 0 for level in ("Critical", "High", "Medium", "Low")}
        trend: dict[str, int] = {}
        fraud_count = 0
        pending = 0
        for transaction in transactions:
            level = transaction.get("risk_level", "Low")
            counts[level] = counts.get(level, 0) + 1
            fraud_count += int(
                transaction.get("isFraud") or transaction.get("is_fraud") or 0
            )
            pending += transaction.get("review_status", "Pending") == "Pending"
            label = str(transaction.get("step") or "1")
            trend[label] = trend.get(label, 0) + 1
        total = len(transactions)
        return {
            "total": total,
            "fraud_rate": round((fraud_count / total) * 100, 1) if total else 0,
            "pending": pending,
            "high_risk": counts["Critical"] + counts["High"],
            "data_quality": compute_data_quality(transactions),
            "counts": counts,
            "trend": [
                {"label": label, "value": value}
                for label, value in sorted(
                    trend.items(), key=lambda item: float(item[0])
                )[-60:]
            ],
        }

    result = await asyncio.to_thread(build_overview)
    result.update({
        "anomaly_model": anomaly_model.status(),
        "supervised_model": fraud_model.status(),
        "logistic_model": lr_model.status(),
    })
    OVERVIEW_CACHE[cache_key] = result
    return copy.deepcopy(result)


@api.get("/transactions")
async def transactions(
    risk: str = "All",
    search: str = "",
    review_status: str = "All",
    fraud_only: bool = False,
    limit: int = 100,
    offset: int = 0,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    clauses: list[dict[str, Any]] = []
    visibility = transaction_visibility_filter(user)
    if visibility:
        clauses.append(visibility)
    if risk != "All":
        levels = [level.strip() for level in risk.split(",") if level.strip()]
        clauses.append({"risk_level": {"$in": levels} if len(levels) > 1 else levels[0]})
    if review_status != "All":
        clauses.append({"review_status": review_status})
    if fraud_only:
        clauses.append({"isFraud": {"$in": [1, True]}})
    if search:
        expression = re.escape(search)
        clauses.append({
            "$or": [
                {"id": {"$regex": expression, "$options": "i"}},
                {"nameOrig": {"$regex": expression, "$options": "i"}},
                {"nameDest": {"$regex": expression, "$options": "i"}},
                {"type": {"$regex": expression, "$options": "i"}},
            ]
        })
    query = {"$and": clauses} if len(clauses) > 1 else (clauses[0] if clauses else {})
    cursor = db.transactions.find(query, TRANSACTION_SUMMARY_PROJECTION).sort(
        "risk_score", -1
    )
    if offset:
        cursor = cursor.skip(offset)
    rows = await cursor.to_list(length=limit)
    return [serialize_transaction(row) for row in rows if is_transaction_visible(row, user)]


@api.get("/transactions/{transaction_id}")
async def transaction_detail(
    transaction_id: str,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    transaction = await db.transactions.find_one({"id": transaction_id})
    if not transaction or not is_transaction_visible(transaction, user):
        raise HTTPException(status_code=404, detail="Transaction not found")
    transaction = serialize_transaction(transaction)
    if "shap_contributions" not in transaction:
        transaction["shap_contributions"] = compute_shap_contributions(transaction)
    if "triggered_rules" not in transaction:
        transaction["triggered_rules"] = evaluate_rules(transaction)
    all_tx = (
        [
            row
            for row in await db.transactions.find(
                transaction_visibility_filter(user), {"_id": 0}
            ).to_list(length=None)
            if is_transaction_visible(row, user)
        ]
        if hasattr(db.transactions, "find")
        else [transaction]
    )
    transaction["network_graph"] = build_transaction_network(transaction, all_tx)
    return transaction


@api.post("/ingest")
async def ingest(
    body: IngestInput,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    anomaly_model, fraud_model, lr_model = account_models_for(user["email"])
    existing_rows = await db.transactions.find(
        transaction_visibility_filter(user), {"_id": 0}
    ).to_list(length=None)
    transaction = prepare_transaction(body.transaction, anomaly_model, fraud_model, lr_model, existing_rows)
    transaction["uploaded_by"] = user["email"]
    stored_transaction = dict(transaction)
    await db.transactions.insert_one(stored_transaction)
    await refresh_account_models(user["email"])
    updated_transaction = await db.transactions.find_one(
        {"id": transaction["id"], "uploaded_by": user["email"]}
    )
    if updated_transaction:
        transaction = serialize_transaction(updated_transaction)
    await audit("INGEST", transaction["id"])
    return transaction


@api.patch("/transactions/{transaction_id}/review")
async def review_transaction(
    transaction_id: str,
    body: ReviewInput,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    existing = await db.transactions.find_one({"id": transaction_id})
    if not existing or not is_transaction_visible(existing, user):
        raise HTTPException(status_code=404, detail="Transaction not found")
    result = await db.transactions.update_one(
        {"id": transaction_id},
        {"$set": {"review_status": body.status, "analyst_note": body.note}},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Transaction not found")
    _bump_account_version(user["email"])
    await audit("REVIEW", f"{transaction_id}:{body.status}", actor_email=user["email"])
    transaction = await db.transactions.find_one({"id": transaction_id})
    return serialize_transaction(transaction)


@api.post("/upload")
async def upload_csv(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    user = await require_admin(authorization)
    content = await file.read()
    try:
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error) as error:
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid UTF-8 CSV") from error
    if not rows:
        raise HTTPException(status_code=400, detail="The CSV file contains no transactions")

    filename = Path(file.filename).name if file.filename else "upload.csv"
    anomaly_model, fraud_model, lr_model = account_models_for(user["email"])
    inserted = []
    for row in rows:
        transaction = prepare_transaction(row, anomaly_model, fraud_model, lr_model)
        transaction["uploaded_by"] = user["email"]
        transaction["source_filename"] = filename
        inserted.append(transaction)
    await db.transactions.insert_many(inserted)
    uploaded_at = datetime.now(timezone.utc).isoformat()
    upload_record = {
        "id": uuid.uuid4().hex,
        "filename": filename,
        "content_type": "text/csv",
        "uploaded_by": user["email"],
        "uploaded_at": uploaded_at,
        "transactions_imported": len(inserted),
        "size_bytes": len(content),
    }
    await db.uploads.insert_one(upload_record)
    await refresh_account_models(user["email"])
    await audit("UPLOAD", f"{filename}:{len(inserted)} transactions", actor_email=user["email"])
    return {
        "count": len(inserted),
        "filename": filename,
        "uploaded_at": uploaded_at,
        "size_bytes": len(content),
        "preview": inserted[:5],
    }


@api.post("/upload/pdf")
async def upload_pdf(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    user = await require_admin(authorization)
    if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Choose a PDF file")

    content = await file.read(MAX_PDF_SIZE + 1)
    if len(content) > MAX_PDF_SIZE:
        raise HTTPException(status_code=413, detail="PDF files must be 10 MB or smaller")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF")

    statement_account = f"statement-{uuid.uuid4().hex[:8]}"
    try:
        rows = parse_statement_pdf(content, statement_account)
    except StatementOCRError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (PdfReadError, ValueError) as error:
        raise HTTPException(status_code=400, detail="The PDF could not be read") from error
    if not rows:
        raise HTTPException(
            status_code=422,
            detail=(
                "No transaction rows could be extracted from this PDF. For scanned statements, "
                "install the Tesseract OCR engine on the backend server and ensure the statement "
                "contains a supported transaction table."
            ),
        )

    anomaly_model, fraud_model, lr_model = account_models_for(user["email"])
    transactions = [
        prepare_transaction(row, anomaly_model, fraud_model, lr_model)
        for row in rows
    ]
    filename = Path(file.filename).name
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name="documents")
    uploaded_at = datetime.now(timezone.utc).isoformat()
    file_id = await bucket.upload_from_stream(
        filename,
        io.BytesIO(content),
        metadata={
            "content_type": "application/pdf",
            "uploaded_by": user["email"],
            "uploaded_at": uploaded_at,
        },
    )
    for transaction in transactions:
        transaction["source_document_id"] = str(file_id)
        transaction["uploaded_by"] = user["email"]
        transaction["source_filename"] = filename
    await db.transactions.insert_many(transactions)
    await db.uploads.insert_one(
        {
            "id": uuid.uuid4().hex,
            "filename": filename,
            "content_type": "application/pdf",
            "uploaded_by": user["email"],
            "uploaded_at": uploaded_at,
            "transactions_imported": len(transactions),
            "size_bytes": len(content),
            "file_id": str(file_id),
        }
    )
    await refresh_account_models(user["email"])
    await audit("PDF_UPLOAD", f"{filename}:{len(transactions)} transactions", actor_email=user["email"])
    return {
        "id": str(file_id),
        "filename": filename,
        "size_bytes": len(content),
        "transactions_imported": len(transactions),
    }


@api.get("/uploads")
async def upload_history(authorization: Optional[str] = Header(default=None)):
    user = await require_user(authorization)
    records = await db.uploads.find(
        {"uploaded_by": user["email"].strip().lower()},
        {"_id": 0, "uploaded_by": 0, "file_id": 0},
    ).sort("uploaded_at", -1).to_list(length=100)
    for record in records:
        record["download_available"] = record.get("content_type") == "application/pdf"
    return records


@api.get("/uploads/{upload_id}/download")
async def download_uploaded_pdf(
    upload_id: str,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    record = await db.uploads.find_one(
        {"id": upload_id, "uploaded_by": user["email"].strip().lower()}
    )
    if (
        not record
        or record.get("content_type") != "application/pdf"
        or not record.get("file_id")
    ):
        raise HTTPException(status_code=404, detail="Uploaded PDF not found")
    try:
        file_id = ObjectId(record["file_id"])
    except (InvalidId, TypeError, ValueError) as error:
        raise HTTPException(status_code=404, detail="Uploaded PDF not found") from error

    bucket = AsyncIOMotorGridFSBucket(db, bucket_name="documents")
    try:
        stream = await bucket.open_download_stream(file_id)
    except NoFile as error:
        raise HTTPException(status_code=404, detail="Uploaded PDF not found") from error

    async def file_chunks():
        while True:
            chunk = await stream.read(256 * 1024)
            if not chunk:
                break
            yield chunk

    filename = Path(record["filename"]).name
    return StreamingResponse(
        file_chunks(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )


@api.get("/export.csv")
async def export_csv(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = None,
    review_status: str = "All",
):
    if review_status not in {"All", "Pending", "Approved", "Blocked"}:
        raise HTTPException(status_code=422, detail="Invalid review status")
    await require_auth(authorization or token)
    user = await get_current_user_optional(authorization or token)
    rows = await db.transactions.find(transaction_visibility_filter(user), {"_id": 0}).sort("step", 1).to_list(length=None)
    rows = [row for row in rows if is_transaction_visible(row, user)]
    if review_status != "All":
        rows = [row for row in rows if row.get("review_status", "Pending") == review_status]
    fieldnames = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)

    output = io.StringIO(newline="")
    if fieldnames:
        writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (value if not isinstance(value, (dict, list)) else str(value))
                for key, value in row.items()
            })

    content = "\ufeff" + output.getvalue()
    status_suffix = f"-{review_status.lower()}" if review_status != "All" else ""
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=smartpayguard-transactions{status_suffix}.csv"},
    )


@api.get("/export.pdf")
async def export_pdf(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = None,
    review_status: str = "All",
):
    if review_status not in {"All", "Pending", "Approved", "Blocked"}:
        raise HTTPException(status_code=422, detail="Invalid review status")
    await require_auth(authorization or token)
    user = await get_current_user_optional(authorization or token)
    rows = await db.transactions.find(transaction_visibility_filter(user), {"_id": 0}).sort("step", 1).to_list(length=None)
    rows = [row for row in rows if is_transaction_visible(row, user)]
    if review_status != "All":
        rows = [row for row in rows if row.get("review_status", "Pending") == review_status]
    content = generate_transactions_pdf(rows)
    status_suffix = f"-{review_status.lower()}" if review_status != "All" else ""
    return StreamingResponse(
        iter([content]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=smartpayguard-transactions{status_suffix}.pdf"},
    )


@api.get("/transactions/{transaction_id}/export.pdf")
async def export_transaction_detail_pdf(
    transaction_id: str,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    transaction = await db.transactions.find_one({"id": transaction_id})
    if not transaction or not is_transaction_visible(transaction, user):
        raise HTTPException(status_code=404, detail="Transaction not found")
    transaction = serialize_transaction(transaction)
    if "shap_contributions" not in transaction:
        transaction["shap_contributions"] = compute_shap_contributions(transaction)
    if "triggered_rules" not in transaction:
        transaction["triggered_rules"] = evaluate_rules(transaction)
    all_transactions = [
        row
        for row in await db.transactions.find(
            transaction_visibility_filter(user), {"_id": 0}
        ).to_list(length=None)
        if is_transaction_visible(row, user)
    ]
    transaction["network_graph"] = build_transaction_network(transaction, all_transactions)
    content = generate_transaction_detail_pdf(transaction)
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "-", str(transaction_id)).strip("-") or "transaction"
    return StreamingResponse(
        iter([content]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=transaction-{safe_id}.pdf"},
    )


@api.post("/transactions/{transaction_id}/ai-analysis")
async def ai_analysis(
    transaction_id: str,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    transaction = await db.transactions.find_one({"id": transaction_id})
    if not transaction or not is_transaction_visible(transaction, user):
        raise HTTPException(status_code=404, detail="Transaction not found")
    transaction = serialize_transaction(transaction)
    analysis = call_groq_analysis(transaction)
    await db.transactions.update_one(
        {"id": transaction_id},
        {"$set": {"ai_analysis": analysis}},
    )
    await audit("AI_ANALYSIS", transaction_id, actor_email=user["email"])
    updated = await db.transactions.find_one({"id": transaction_id})
    return serialize_transaction(updated)


@api.post("/ai/chat")
async def ai_chat(
    chat_input: ChatInput,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_admin(authorization)
    messages = [
        {"role": message.role, "content": message.content}
        for message in chat_input.messages
    ]
    response = call_groq_chat(messages)
    await audit("AI_CHAT", "Admin AI assistant", actor_email=user["email"])
    return response


@api.get("/reports/monitoring")
async def reports_monitoring(authorization: Optional[str] = Header(default=None)):
    user = await require_user(authorization)
    account_email = user["email"].strip().lower()
    models = account_models_for(account_email)
    anomaly_model, fraud_model, lr_model = models
    cache_key = _account_cache_key(account_email, models)
    report = REPORTS_CACHE.get(cache_key)
    if report is None:
        raw_transactions = await db.transactions.find(
            transaction_visibility_filter(user), REPORT_PROJECTION
        ).to_list(length=None)
        transactions = [
            row for row in raw_transactions if is_transaction_visible(row, user)
        ]
        report = await asyncio.to_thread(
            evaluate_models,
            transactions,
            anomaly_model,
            fraud_model,
            lr_model,
        )
        report["anomaly_model"] = anomaly_model.status()
        report["supervised_model"] = fraud_model.status()
        report["logistic_model"] = lr_model.status()
        REPORTS_CACHE[cache_key] = report

    raw_audit_logs = await db.audit.find(
        audit_visibility_filter(user), {"_id": 0}
    ).sort("created_at", -1).to_list(length=12)
    audit_logs = [entry for entry in raw_audit_logs if is_audit_visible(entry, user)]
    response = copy.deepcopy(report)
    response["recent_activity"] = audit_logs
    return response


@api.get("/ml/status")
async def ml_status(authorization: Optional[str] = Header(default=None)):
    user = await require_user(authorization)
    anomaly_model, fraud_model, lr_model = account_models_for(user["email"])
    return {
        "isolation_forest": anomaly_model.status(),
        "random_forest": fraud_model.status(),
        "logistic_regression": lr_model.status(),
        "feature_importances": fraud_model.feature_importances(),
        "logistic_coefficients": lr_model.coefficients(),
    }


@api.post("/ml/train")
async def ml_train(
    body: TrainModelsInput = TrainModelsInput(),
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    email = user["email"].strip().lower()
    raw_transactions = await db.transactions.find(
        transaction_visibility_filter(user), ML_PIPELINE_PROJECTION
    ).to_list(length=None)
    transactions = [row for row in raw_transactions if is_transaction_visible(row, user)]

    result = await asyncio.to_thread(
        train_models_pipeline,
        transactions,
        email,
        body.use_synthetic_fallback,
        True,
    )
    anomaly_model, fraud_model, lr_model = result["instances"]
    ACCOUNT_MODELS[email] = (anomaly_model, fraud_model, lr_model)

    def score_training_rows() -> list[dict[str, Any]]:
        return score_batch(
            transactions,
            anomaly_model,
            fraud_model,
            lr_model,
            transactions,
            create_graph_risk_context(transactions),
            include_shap=True,
        )

    scored_payloads = (
        await asyncio.to_thread(score_training_rows) if transactions else []
    )
    score_updates = [
        UpdateOne(
            {"id": transaction["id"], "uploaded_by": email},
            {"$set": payload},
        )
        for transaction, payload in zip(transactions, scored_payloads)
        if transaction.get("id")
    ]
    for start in range(0, len(score_updates), 500):
        await db.transactions.bulk_write(
            score_updates[start : start + 500],
            ordered=False,
        )
    _bump_account_version(email)

    await audit(
        "ML_TRAIN",
        f"Trained ML models (synthetic_fallback={body.use_synthetic_fallback})",
        actor_email=email,
    )
    return {
        "trained_at": result["trained_at"],
        "all_trained": result["all_trained"],
        "models": result["models"],
        "feature_importances": result["feature_importances"],
        "logistic_coefficients": result["logistic_coefficients"],
    }


@api.post("/ml/test")
async def ml_test(
    body: TestPipelineInput = TestPipelineInput(),
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    email = user["email"].strip().lower()
    raw_transactions = await db.transactions.find(
        transaction_visibility_filter(user), ML_PIPELINE_PROJECTION
    ).to_list(length=None)
    transactions = [row for row in raw_transactions if is_transaction_visible(row, user)]

    report = await asyncio.to_thread(run_testing_pipeline, transactions, body.test_size)
    dataset_source = "account_transactions"
    if report.get("status") == "insufficient_data" and body.use_synthetic_fallback:
        synthetic_rows = await asyncio.to_thread(generate_synthetic_paysim_dataset, 240)
        report = await asyncio.to_thread(
            run_testing_pipeline,
            synthetic_rows,
            body.test_size,
        )
        dataset_source = "synthetic_paysim_benchmark"

    await audit("ML_TEST", f"Ran ML testing pipeline ({dataset_source})", actor_email=email)
    return {
        "dataset_source": dataset_source,
        **report,
    }


@api.get("/payments/gateway/status")
async def payment_gateway_status(authorization: Optional[str] = Header(default=None)):
    await require_user(authorization)
    return gateway_status()


@api.post("/payments/gateway/create-order")
async def payment_gateway_create_order(
    body: PaymentOrderInput,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    order = create_gateway_order(
        amount=body.amount,
        currency=body.currency,
        customer_id=body.customer_id,
        merchant_id=body.merchant_id,
        channel=body.payment_method,
    )
    await audit("GATEWAY_ORDER", f"{order['order_id']} ({body.currency} {body.amount})", actor_email=user["email"])
    return order


@api.post("/payments/gateway/verify")
async def payment_gateway_verify(
    body: PaymentVerifyInput,
    authorization: Optional[str] = Header(default=None),
):
    user = await require_user(authorization)
    if not verify_payment_signature(body.order_id, body.payment_id, body.signature):
        raise HTTPException(status_code=400, detail="Invalid payment gateway HMAC signature")

    anomaly_model, fraud_model, lr_model = account_models_for(user["email"])
    existing_rows = await db.transactions.find(
        transaction_visibility_filter(user), ML_PIPELINE_PROJECTION
    ).to_list(length=None)

    tx_type = body.payment_method.upper()
    if tx_type not in {"TRANSFER", "CASH_OUT", "PAYMENT", "CASH_IN", "DEBIT"}:
        tx_type = "PAYMENT"

    new_orig = max(0.0, body.oldbalanceOrg - body.amount)
    new_dest = body.oldbalanceDest + body.amount
    raw_tx = {
        "step": len(existing_rows) + 1,
        "type": tx_type,
        "amount": body.amount,
        "nameOrig": body.customer_id,
        "oldbalanceOrg": body.oldbalanceOrg,
        "newbalanceOrig": new_orig,
        "nameDest": body.merchant_id,
        "oldbalanceDest": body.oldbalanceDest,
        "newbalanceDest": new_dest,
        "gateway_order_id": body.order_id,
        "gateway_payment_id": body.payment_id,
        "gateway_provider": gateway_status()["provider"],
        "payment_method": body.payment_method,
        "currency": body.currency.upper(),
    }
    transaction = prepare_transaction(raw_tx, anomaly_model, fraud_model, lr_model, existing_rows)
    decision, review_status = gateway_decision_for_score(transaction["risk_score"])
    transaction["gateway_decision"] = decision
    transaction["review_status"] = review_status
    transaction["uploaded_by"] = user["email"]
    transaction["source_filename"] = "live_payment_gateway"

    await db.transactions.insert_one(dict(transaction))
    _bump_account_version(user["email"])
    await audit(
        "GATEWAY_VERIFY",
        f"{body.payment_id} -> {decision} (risk {transaction['risk_score']})",
        actor_email=user["email"],
    )
    return {
        "verified": True,
        "gateway_decision": decision,
        "transaction": serialize_transaction(transaction),
    }


@api.post("/payments/gateway/webhook")
async def payment_gateway_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None),
    stripe_signature: Optional[str] = Header(default=None),
    x_spg_signature: Optional[str] = Header(default=None),
):
    raw_body = await request.body()
    if x_razorpay_signature:
        provider = "razorpay"
        sig = x_razorpay_signature
    elif stripe_signature:
        provider = "stripe"
        sig = stripe_signature
    else:
        provider = "sandbox"
        sig = x_spg_signature or ""

    if not verify_webhook_signature(raw_body, sig, provider=provider):
        raise HTTPException(status_code=401, detail="Invalid webhook HMAC signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook payload") from exc

    event_type = payload.get("event") or payload.get("type") or "payment.captured"
    payment_data = payload.get("payload", {}).get("payment", {}).get("entity") or payload.get("data", {}).get("object") or payload
    amount_raw = float(payment_data.get("amount") or 0)
    # Razorpay/Stripe webhooks send amount in smallest currency unit (paise/cents)
    amount = round(amount_raw / 100.0, 2) if payment_data.get("amount_in_subunit", True) and amount_raw >= 100 else amount_raw

    owner_email = str(payment_data.get("owner_email") or DEMO_EMAIL).strip().lower()
    anomaly_model, fraud_model, lr_model = account_models_for(owner_email)
    raw_tx = {
        "step": 1,
        "type": str(payment_data.get("method") or "PAYMENT").upper(),
        "amount": amount,
        "nameOrig": str(payment_data.get("customer_id") or payment_data.get("email") or "GW_CUSTOMER"),
        "oldbalanceOrg": float(payment_data.get("oldbalanceOrg") or amount),
        "newbalanceOrig": float(payment_data.get("newbalanceOrig") or 0.0),
        "nameDest": str(payment_data.get("merchant_id") or "MERCHANT_PRIMARY"),
        "oldbalanceDest": float(payment_data.get("oldbalanceDest") or 0.0),
        "newbalanceDest": float(payment_data.get("newbalanceDest") or amount),
        "gateway_provider": provider,
        "gateway_event": event_type,
        "gateway_payment_id": str(payment_data.get("id") or f"wh_{uuid.uuid4().hex[:10]}"),
    }
    transaction = prepare_transaction(raw_tx, anomaly_model, fraud_model, lr_model)
    decision, review_status = gateway_decision_for_score(transaction["risk_score"])
    transaction["gateway_decision"] = decision
    transaction["review_status"] = review_status
    transaction["uploaded_by"] = owner_email
    transaction["source_filename"] = f"webhook_{provider}"

    await db.transactions.insert_one(dict(transaction))
    _bump_account_version(owner_email)
    await audit("GATEWAY_WEBHOOK", f"{provider}:{event_type} -> {decision}", actor_email=owner_email)
    return {"received": True, "provider": provider, "event": event_type, "gateway_decision": decision, "transaction_id": transaction["id"]}


app.include_router(api)