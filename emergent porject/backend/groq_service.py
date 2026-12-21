"""Groq AI fraud copilot integration."""
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

DEFAULT_NEXT_STEPS = [
    "Contact your bank or payment provider through its official channel and ask them to secure the affected account, card, or UPI access and raise a dispute.",
    "For suspected financial cyber fraud in India, call 1930 promptly and file a complaint at https://cybercrime.gov.in.",
    "Keep the transaction or UTR ID, bank alerts, screenshots, and related messages as evidence.",
    "From a trusted device, secure compromised accounts and revoke unknown sessions. Never share an OTP, PIN, or password.",
]

REPORTING_RESOURCES = [
    {
        "label": "India cyber-fraud helpline",
        "text": "1930",
        "href": "tel:1930",
    },
    {
        "label": "National Cyber Crime Reporting Portal",
        "text": "cybercrime.gov.in",
        "href": "https://cybercrime.gov.in",
    },
]

SMARTPAY_GUARD_CHAT_CONTEXT = (
    "Authoritative SmartPay Guard facts:\n"
    "- This is a payment-fraud monitoring and investigation prototype. Transaction details show risk score, "
    "risk level, confidence, reasons, rule checks, feature contributions, and related-account network data.\n"
    "- The risk score combines pattern (60%), anomaly (25%), and network (15%) signals. Bands are Low 0-27, "
    "Medium 28-51, High 52-74, and Critical 75-100. A risk score is a review signal, not proof of fraud.\n"
    "- Admins can upload CSVs and statement PDFs. Scanned PDFs require local Tesseract OCR on the backend server.\n"
    "- 'Recorded at' means when the app stored the transaction; it is not the date printed on a statement.\n"
    "- Transaction AI analysis provides a summary, recommendation, indicators, and response steps. The chat "
    "does not automatically see live transactions, uploaded files, or account records; do not claim that it does.\n"
    "- For suspected financial cyber fraud in India, the application's fixed reporting options are helpline "
    "1930 and https://cybercrime.gov.in. Do not invent local cyber-cell numbers or other helplines."
)


def _request_completion(payload: bytes, api_key: str) -> dict[str, Any]:
    request = urllib.request.Request(
        GROQ_API_URL,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "SmartPayGuard/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw_detail = error.read().decode("utf-8", errors="ignore")
        logger.warning("Groq API HTTP error %s: %s", error.code, raw_detail)
        raise HTTPException(status_code=502, detail=f"Groq API error ({error.code}).") from error
    except (urllib.error.URLError, TimeoutError) as error:
        logger.warning("Groq API connection error: %s", error)
        raise HTTPException(status_code=502, detail="Unable to reach Groq API.") from error


def is_groq_configured(api_key: str) -> bool:
    """Return True when a non-placeholder Groq API key is configured."""
    return bool(api_key) and not api_key.startswith("gsk_your_")


def call_groq_analysis(
    transaction: dict[str, Any],
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Request a structured fraud investigation brief from the Groq chat API."""
    if not is_groq_configured(api_key):
        raise HTTPException(status_code=503, detail="GROQ_API_KEY is not configured in backend/.env")

    prompt = {
        "id": transaction.get("id"),
        "type": transaction.get("type"),
        "currency": "INR",
        "amount": transaction.get("amount"),
        "origin": transaction.get("nameOrig"),
        "origin_old_balance": transaction.get("oldbalanceOrg"),
        "origin_new_balance": transaction.get("newbalanceOrig"),
        "destination": transaction.get("nameDest"),
        "destination_old_balance": transaction.get("oldbalanceDest"),
        "destination_new_balance": transaction.get("newbalanceDest"),
        "risk_score": transaction.get("risk_score"),
        "risk_level": transaction.get("risk_level"),
        "confidence": transaction.get("confidence"),
        "pattern_score": transaction.get("pattern_score"),
        "anomaly_score": transaction.get("anomaly_score"),
        "network_score": transaction.get("network_score"),
        "reasons": transaction.get("reasons", []),
        "review_status": transaction.get("review_status"),
    }
    payload = json.dumps({
        "model": model,
        "temperature": 0.2,
        "max_tokens": 700,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a senior payment fraud operations analyst. "
                    "All monetary amounts are in Indian Rupees (INR, ₹); always use the ₹ symbol (never $) when citing amounts. "
                    "Analyze the transaction telemetry and respond ONLY with a JSON object "
                    "containing keys: summary (string), recommendation (Approve, Review, or Block), "
                    "key_indicators (array), and next_steps (array). Give 3-5 concise, ordered actions "
                    "for a suspected fraud: contact the bank through an official channel, report promptly "
                    "to India's 1930 cyber-fraud helpline and cybercrime.gov.in, preserve evidence, and "
                    "secure affected accounts. Never invent phone numbers or links, promise recovery, or "
                    "ask the user to share OTPs, PINs, or passwords."
                ),
            },
            {"role": "user", "content": f"Analyze this payment transaction:\n{json.dumps(prompt)}"},
        ],
    }).encode("utf-8")
    body = _request_completion(payload, api_key)
    content = body.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        parsed = {
            "summary": content or "Analysis generated without structured summary.",
            "recommendation": "Review",
            "key_indicators": transaction.get("reasons", []),
            "next_steps": DEFAULT_NEXT_STEPS,
        }
    recommendation = str(parsed.get("recommendation", "Review")).strip().title()
    if recommendation not in {"Approve", "Review", "Block"}:
        recommendation = "Review"
    key_indicators = parsed.get("key_indicators", [])
    if not isinstance(key_indicators, list):
        key_indicators = []
    next_steps = parsed.get("next_steps", [])
    if not isinstance(next_steps, list):
        next_steps = []
    next_steps = [str(item).strip() for item in next_steps if item][:5]
    return {
        "summary": str(parsed.get("summary") or "No summary returned.").strip(),
        "recommendation": recommendation,
        "key_indicators": [str(item) for item in key_indicators if item][:4],
        "next_steps": next_steps or DEFAULT_NEXT_STEPS,
        "reporting_resources": REPORTING_RESOURCES,
        "model": body.get("model") or model,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def call_groq_chat(
    messages: list[dict[str, str]],
    api_key: str,
    model: str,
) -> dict[str, str]:
    """Answer an admin question without saving the conversation."""
    latest_user_message = next(
        (message.get("content", "") for message in reversed(messages) if message.get("role") == "user"),
        "",
    )
    normalized_greeting = re.sub(r"[^\w\s]", "", latest_user_message.casefold())
    normalized_greeting = " ".join(normalized_greeting.split())
    if normalized_greeting in {
        "hi",
        "hii",
        "hiii",
        "hello",
        "helloo",
        "hey",
        "hey there",
        "good morning",
        "good afternoon",
        "good evening",
    }:
        return {
            "reply": (
                "Hi! I'm the SmartPay Guard assistant. I can help explain fraud alerts, risk signals, "
                "transaction reviews, statement uploads, and safe next steps. What would you like to know?"
            ),
            "model": "SmartPay Guard",
        }

    if not is_groq_configured(api_key):
        raise HTTPException(status_code=503, detail="GROQ_API_KEY is not configured in backend/.env")

    payload = json.dumps({
        "model": model,
        "temperature": 0.3,
        "max_tokens": 450,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are SmartPay Guard's practical assistant for administrators. Answer questions about this "
                    "application, fraud alerts, risk signals, investigations, and safe fraud-response steps. "
                    "Use the authoritative application facts below; never make up product capabilities, live "
                    "transaction data, policies, or contact details. If the answer depends on a transaction or "
                    "file that is not included in the conversation, say you cannot see it and explain where the "
                    "admin can open or analyze it.\n"
                    "A greeting or typo alone is not a sign of distress. Do not add mental-health or emergency "
                    "advice unless the user clearly asks for it or directly describes an immediate safety crisis. "
                    "Never invent helpline numbers, links, or service hours. For suspected financial cyber fraud "
                    "in India, use only the bank's official support channel, helpline 1930, and "
                    "https://cybercrime.gov.in. Never ask for an OTP, PIN, password, or full account credentials; "
                    "do not guarantee recovery.\n"
                    "Reply in the user's language. Be direct and brief: normally 1-3 short sentences, and use "
                    "numbered plain-text steps only when useful. Do not use Markdown headings, bold markers, "
                    "tables, or unrelated disclaimers. If a question is outside the product's scope, say so "
                    "briefly and invite a SmartPay Guard or fraud-related question.\n\n"
                    f"{SMARTPAY_GUARD_CHAT_CONTEXT}"
                ),
            },
            *messages,
        ],
    }).encode("utf-8")
    body = _request_completion(payload, api_key)
    choices = body.get("choices") or []
    message = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise HTTPException(status_code=502, detail="Groq returned an empty chat response.")
    return {"reply": content.strip(), "model": str(body.get("model") or model)}
