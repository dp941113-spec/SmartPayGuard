"""Live Payment Gateway integration (Razorpay, Stripe, and HMAC-SHA256 Sandbox) with real-time ML fraud screening."""
import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.app.core.config import (
    PAYMENT_GATEWAY_PROVIDER,
    RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET,
    SANDBOX_GATEWAY_SECRET,
    STRIPE_SECRET_KEY,
    STRIPE_WEBHOOK_SECRET,
)

logger = logging.getLogger(__name__)


def gateway_status() -> dict[str, Any]:
    """Return active payment gateway provider and configuration status."""
    razorpay_live = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)
    stripe_live = bool(STRIPE_SECRET_KEY)

    if PAYMENT_GATEWAY_PROVIDER == "razorpay" and razorpay_live:
        active = "razorpay"
        mode = "live"
    elif PAYMENT_GATEWAY_PROVIDER == "stripe" and stripe_live:
        active = "stripe"
        mode = "live"
    elif razorpay_live:
        active = "razorpay"
        mode = "live"
    elif stripe_live:
        active = "stripe"
        mode = "live"
    else:
        active = "sandbox"
        mode = "sandbox_hmac"

    return {
        "provider": active,
        "mode": mode,
        "razorpay_configured": razorpay_live,
        "stripe_configured": stripe_live,
        "webhook_signature_verification": True,
        "supported_methods": ["UPI", "CARD", "NETBANKING", "WALLET", "TRANSFER"],
    }


def _sign_hmac_sha256(payload: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def create_gateway_order(
    amount: float,
    currency: str,
    customer_id: str,
    merchant_id: str,
    channel: str = "PAYMENT",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a payment order/intent on the configured gateway (Razorpay, Stripe, or Sandbox)."""
    if amount <= 0:
        raise HTTPException(status_code=422, detail="Payment amount must be greater than zero")

    status = gateway_status()
    provider = status["provider"]
    amount_paise = int(round(amount * 100))
    receipt = f"spg_{uuid.uuid4().hex[:12]}"

    if provider == "razorpay":
        payload = json.dumps({
            "amount": amount_paise,
            "currency": currency.upper(),
            "receipt": receipt,
            "notes": {"customer_id": customer_id, "merchant_id": merchant_id, "channel": channel, **(metadata or {})},
        }).encode("utf-8")
        auth = base64.b64encode(f"{RAZORPAY_KEY_ID}:{RAZORPAY_KEY_SECRET}".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            "https://api.razorpay.com/v1/orders",
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/json",
                "User-Agent": "SmartPayGuard/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            logger.warning("Razorpay order creation failed: %s", exc)
            raise HTTPException(status_code=502, detail="Failed to create Razorpay order") from exc
        return {
            "provider": "razorpay",
            "mode": "live",
            "order_id": data["id"],
            "amount": amount,
            "currency": currency.upper(),
            "key_id": RAZORPAY_KEY_ID,
            "receipt": receipt,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    if provider == "stripe":
        form = urllib.parse.urlencode({
            "amount": amount_paise,
            "currency": currency.lower(),
            "metadata[customer_id]": customer_id,
            "metadata[merchant_id]": merchant_id,
            "metadata[channel]": channel,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.stripe.com/v1/payment_intents",
            data=form,
            method="POST",
            headers={
                "Authorization": f"Bearer {STRIPE_SECRET_KEY}",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "SmartPayGuard/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            logger.warning("Stripe PaymentIntent creation failed: %s", exc)
            raise HTTPException(status_code=502, detail="Failed to create Stripe PaymentIntent") from exc
        return {
            "provider": "stripe",
            "mode": "live",
            "order_id": data["id"],
            "client_secret": data.get("client_secret"),
            "amount": amount,
            "currency": currency.upper(),
            "receipt": receipt,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    # Signed Sandbox Gateway mode
    order_id = f"order_spg_{uuid.uuid4().hex[:14]}"
    sandbox_payment_id = f"pay_spg_{uuid.uuid4().hex[:14]}"
    expected_signature = _sign_hmac_sha256(f"{order_id}|{sandbox_payment_id}", SANDBOX_GATEWAY_SECRET)
    return {
        "provider": "sandbox",
        "mode": "sandbox_hmac",
        "order_id": order_id,
        "suggested_payment_id": sandbox_payment_id,
        "suggested_signature": expected_signature,
        "amount": amount,
        "currency": currency.upper(),
        "receipt": receipt,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def verify_payment_signature(
    order_id: str,
    payment_id: str,
    signature: str,
    provider: str | None = None,
) -> bool:
    """Verify HMAC-SHA256 payment signature for Razorpay or Sandbox orders."""
    active_provider = (provider or gateway_status()["provider"]).lower()
    if active_provider == "razorpay" and RAZORPAY_KEY_SECRET:
        secret = RAZORPAY_KEY_SECRET
    else:
        secret = SANDBOX_GATEWAY_SECRET

    expected = _sign_hmac_sha256(f"{order_id}|{payment_id}", secret)
    return hmac.compare_digest(expected, signature.strip())


def verify_webhook_signature(
    raw_body: bytes,
    signature_header: str,
    provider: str = "sandbox",
) -> bool:
    """Verify webhook HMAC-SHA256 signature for Razorpay, Stripe, or Sandbox webhooks."""
    if not signature_header:
        return False
    provider = provider.lower()
    if provider == "razorpay":
        secret = RAZORPAY_WEBHOOK_SECRET or RAZORPAY_KEY_SECRET
        if not secret:
            return False
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature_header.strip())

    if provider == "stripe":
        secret = STRIPE_WEBHOOK_SECRET
        if not secret:
            return False
        parts = dict(item.split("=", 1) for item in signature_header.split(",") if "=" in item)
        timestamp = parts.get("t", "")
        v1 = parts.get("v1", "")
        if not timestamp or not v1:
            return False
        signed_payload = f"{timestamp}.{raw_body.decode('utf-8', errors='ignore')}"
        expected = hmac.new(secret.encode("utf-8"), signed_payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1)

    expected = hmac.new(SANDBOX_GATEWAY_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def gateway_decision_for_score(risk_score: int | float) -> tuple[str, str]:
    """Map ML risk score to real-time payment gateway action and review status."""
    if risk_score >= 75:
        return "BLOCKED", "Blocked"
    if risk_score >= 52:
        return "CHALLENGE_REVIEW", "Pending"
    return "APPROVED", "Approved"
