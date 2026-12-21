"""Feature engineering for fraud detection models and SHAP explainability."""
import math
from typing import Any

TRANSACTION_TYPES = ("TRANSFER", "CASH_OUT", "PAYMENT", "CASH_IN", "DEBIT")

FEATURE_NAMES = [
    "log_amount",
    "log_old_origin",
    "log_new_origin",
    "log_old_dest",
    "log_new_dest",
    "amount_to_origin_ratio",
    "origin_depletion_ratio",
    "dest_absorption_ratio",
    "origin_balance_error",
    "full_depletion_flag",
    "zero_dest_passthrough",
    "type_TRANSFER",
    "type_CASH_OUT",
    "type_PAYMENT",
    "type_CASH_IN",
    "type_DEBIT",
]

FEATURE_LABELS = {
    "log_amount": "Transaction Amount",
    "log_old_origin": "Origin Old Balance",
    "log_new_origin": "Origin New Balance",
    "log_old_dest": "Dest. Old Balance",
    "log_new_dest": "Dest. New Balance",
    "amount_to_origin_ratio": "Amount / Origin Ratio",
    "origin_depletion_ratio": "Origin Depletion Ratio",
    "dest_absorption_ratio": "Dest. Absorption Ratio",
    "origin_balance_error": "Origin Balance Error",
    "full_depletion_flag": "Balance Depletion",
    "zero_dest_passthrough": "Dest. Pass-Through",
    "type_TRANSFER": "Channel: TRANSFER",
    "type_CASH_OUT": "Channel: CASH_OUT",
    "type_PAYMENT": "Channel: PAYMENT",
    "type_CASH_IN": "Channel: CASH_IN",
    "type_DEBIT": "Channel: DEBIT",
}


def safe_number(row: dict[str, Any], key: str) -> float:
    """Safely extract a finite float from a transaction dictionary."""
    try:
        value = float(row.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) else 0.0


def extract_features(row: dict[str, Any]) -> list[float]:
    """Extract the 16-dimensional feature vector for ML models."""
    amount = max(0.0, safe_number(row, "amount"))
    old_origin = max(0.0, safe_number(row, "oldbalanceOrg"))
    new_origin = max(0.0, safe_number(row, "newbalanceOrig"))
    old_destination = max(0.0, safe_number(row, "oldbalanceDest"))
    new_destination = max(0.0, safe_number(row, "newbalanceDest"))
    transaction_type = str(row.get("type") or "").upper()

    amount_to_origin = amount / max(old_origin, 1.0)
    origin_depletion = (old_origin - new_origin) / max(old_origin, 1.0)
    dest_absorption = (new_destination - old_destination) / max(amount, 1.0)
    origin_error = abs((old_origin - amount) - new_origin) / max(amount, 1.0)
    full_depletion = 1.0 if (old_origin > 0 and new_origin == 0) else 0.0
    zero_dest = 1.0 if (amount > 50000 and old_destination == 0 and new_destination == 0) else 0.0

    return [
        math.log1p(amount),
        math.log1p(old_origin),
        math.log1p(new_origin),
        math.log1p(old_destination),
        math.log1p(new_destination),
        amount_to_origin,
        origin_depletion,
        dest_absorption,
        origin_error,
        full_depletion,
        zero_dest,
        *[float(transaction_type == value) for value in TRANSACTION_TYPES],
    ]


def extract_features_batch(rows: list[dict[str, Any]]) -> Any:
    """Extract a 2D numpy float64 feature matrix for a batch of transactions."""
    import numpy as np

    if not rows:
        return np.empty((0, len(FEATURE_NAMES)), dtype=np.float64)
    return np.asarray([extract_features(row) for row in rows], dtype=np.float64)


def parse_fraud_label(transaction: dict[str, Any]) -> int | None:
    """Parse binary fraud label (0 or 1) from isFraud / is_fraud."""
    raw_label = transaction.get("isFraud")
    if raw_label is None:
        raw_label = transaction.get("is_fraud")
    if isinstance(raw_label, str):
        normalized = raw_label.strip().lower()
        if normalized not in {"0", "1", "true", "false"}:
            return None
        return 1 if normalized in {"1", "true"} else 0
    try:
        label = float(raw_label)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(label) or label not in (0.0, 1.0):
        return None
    return int(label)


def feature_display_value(feature_name: str, row: dict[str, Any]) -> str:
    """Human-readable display value for a given feature on a transaction."""
    amount = max(0.0, safe_number(row, "amount"))
    old_orig = max(0.0, safe_number(row, "oldbalanceOrg"))
    new_orig = max(0.0, safe_number(row, "newbalanceOrig"))
    old_dest = max(0.0, safe_number(row, "oldbalanceDest"))
    new_dest = max(0.0, safe_number(row, "newbalanceDest"))
    kind = str(row.get("type") or "PAYMENT").upper()

    if feature_name == "log_amount":
        return f"₹{amount:,.0f}"
    if feature_name == "log_old_origin":
        return f"₹{old_orig:,.0f}"
    if feature_name == "log_new_origin":
        return f"₹{new_orig:,.0f}"
    if feature_name == "log_old_dest":
        return f"₹{old_dest:,.0f}"
    if feature_name == "log_new_dest":
        return f"₹{new_dest:,.0f}"
    if feature_name == "amount_to_origin_ratio":
        ratio = amount / max(old_orig, 1.0)
        return f"{ratio:.2f}x"
    if feature_name == "origin_depletion_ratio":
        ratio = ((old_orig - new_orig) / max(old_orig, 1.0)) * 100
        return f"{ratio:.0f}%"
    if feature_name == "dest_absorption_ratio":
        ratio = ((new_dest - old_dest) / max(amount, 1.0)) * 100
        return f"{ratio:.0f}%"
    if feature_name == "origin_balance_error":
        err = abs((old_orig - amount) - new_orig)
        return f"₹{err:,.0f}"
    if feature_name == "full_depletion_flag":
        return "Full" if (old_orig > 0 and new_orig == 0) else "Partial"
    if feature_name == "zero_dest_passthrough":
        return "Zero-bal" if (old_dest == 0 and new_dest == 0) else "Active"
    if feature_name.startswith("type_"):
        return kind
    return str(row.get(feature_name, ""))
