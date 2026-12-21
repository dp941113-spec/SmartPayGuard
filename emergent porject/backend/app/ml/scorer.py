"""Hybrid risk scoring, transaction normalization, deterministic rules, and data quality."""
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.app.ml.explainability import (
    compute_shap_contributions,
    compute_shap_contributions_batch,
    shap_method_name,
)
from backend.app.ml.features import extract_features_batch
from backend.app.ml.graph_detector import GraphRiskContext, compute_graph_risk, create_graph_risk_context
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
    isolation_forest,
    logistic_regression,
    random_forest,
)

SEED = [
    {"step": 1, "type": "PAYMENT", "amount": 2450, "nameOrig": "C10001", "oldbalanceOrg": 12000, "newbalanceOrig": 9550, "nameDest": "M20001", "oldbalanceDest": 5000, "newbalanceDest": 7450, "isFraud": 0},
    {"step": 2, "type": "TRANSFER", "amount": 125000, "nameOrig": "C10002", "oldbalanceOrg": 130000, "newbalanceOrig": 5000, "nameDest": "M20002", "oldbalanceDest": 0, "newbalanceDest": 0, "isFraud": 1},
    {"step": 3, "type": "CASH_OUT", "amount": 65000, "nameOrig": "C10003", "oldbalanceOrg": 70000, "newbalanceOrig": 5000, "nameDest": "M20003", "oldbalanceDest": 15000, "newbalanceDest": 80000, "isFraud": 0},
    {"step": 4, "type": "TRANSFER", "amount": 210000, "nameOrig": "C10004", "oldbalanceOrg": 210000, "newbalanceOrig": 0, "nameDest": "M20004", "oldbalanceDest": 0, "newbalanceDest": 0, "isFraud": 1},
    {"step": 5, "type": "PAYMENT", "amount": 780, "nameOrig": "C10005", "oldbalanceOrg": 9000, "newbalanceOrig": 8220, "nameDest": "M20005", "oldbalanceDest": 1200, "newbalanceDest": 1980, "isFraud": 0},
    {"step": 6, "type": "CASH_OUT", "amount": 98000, "nameOrig": "C10006", "oldbalanceOrg": 100000, "newbalanceOrig": 2000, "nameDest": "M20006", "oldbalanceDest": 40000, "newbalanceDest": 138000, "isFraud": 1},
    {"step": 7, "type": "PAYMENT", "amount": 3200, "nameOrig": "C10007", "oldbalanceOrg": 16000, "newbalanceOrig": 12800, "nameDest": "M20007", "oldbalanceDest": 4000, "newbalanceDest": 7200, "isFraud": 0},
    {"step": 8, "type": "TRANSFER", "amount": 44000, "nameOrig": "C10008", "oldbalanceOrg": 60000, "newbalanceOrig": 16000, "nameDest": "M20008", "oldbalanceDest": 2000, "newbalanceDest": 46000, "isFraud": 0},
]

REQUIRED_TRANSACTION_FIELDS = ("type", "amount", "nameOrig", "nameDest")


def evaluate_rules(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate deterministic fraud rules and return structured rule-trigger details."""
    amount = float(row.get("amount") or 0)
    kind = str(row.get("type", "")).upper()
    old_orig = float(row.get("oldbalanceOrg") or 0)
    new_orig = float(row.get("newbalanceOrig") or 0)
    old_dest = float(row.get("oldbalanceDest") or 0)
    new_dest = float(row.get("newbalanceDest") or 0)

    return [
        {
            "id": "R1",
            "name": "High-Value Threshold",
            "severity": "High",
            "triggered": amount > 100000,
            "detail": f"Amount ₹{amount:,.0f} exceeds ₹100,000 limit" if amount > 100000 else f"Amount ₹{amount:,.0f} within ₹100,000 threshold",
        },
        {
            "id": "R2",
            "name": "High-Risk Channel",
            "severity": "Medium",
            "triggered": kind in {"TRANSFER", "CASH_OUT"},
            "detail": f"{kind} is a high-risk transfer channel" if kind in {"TRANSFER", "CASH_OUT"} else f"{kind} is a standard payment channel",
        },
        {
            "id": "R3",
            "name": "Origin Balance Depletion",
            "severity": "Critical",
            "triggered": old_orig > 0 and new_orig == 0,
            "detail": "Origin account balance dropped to ₹0" if (old_orig > 0 and new_orig == 0) else "Origin account retained remaining balance",
        },
        {
            "id": "R4",
            "name": "Zero-Balance Destination",
            "severity": "High",
            "triggered": amount > 50000 and old_dest == 0 and new_dest == 0,
            "detail": "Large transfer to destination with unchanged ₹0 balance" if (amount > 50000 and old_dest == 0 and new_dest == 0) else "Destination balance activity normal",
        },
    ]


def _build_score_payload(
    row: dict[str, Any],
    ml_anomaly_score: float | None,
    rf_prob: float | None,
    lr_prob: float | None,
    graph_signals: dict[str, Any],
    shap_method: str,
    shap_contributions: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    amount = float(row.get("amount") or 0)
    kind = str(row.get("type", "")).upper()
    old_balance = float(row.get("oldbalanceOrg") or 0)
    new_balance = float(row.get("newbalanceOrig") or 0)

    heuristic_anomaly = min(
        1.0,
        amount / 180000 + (0.22 if kind in {"TRANSFER", "CASH_OUT"} else 0),
    )
    anomaly = ml_anomaly_score / 100.0 if ml_anomaly_score is not None else heuristic_anomaly

    heuristic_pattern = min(
        1.0,
        (0.62 if kind == "TRANSFER" else 0.35 if kind == "CASH_OUT" else 0.08)
        + (0.22 if amount > 100000 else 0),
    )

    if rf_prob is not None and lr_prob is not None:
        pattern = min(1.0, (0.65 * rf_prob + 0.35 * lr_prob) / 100.0)
        pattern_method = "Random Forest + Logistic Regression"
    elif rf_prob is not None:
        pattern = min(1.0, rf_prob / 100.0)
        pattern_method = "Random Forest"
    elif lr_prob is not None:
        pattern = min(1.0, lr_prob / 100.0)
        pattern_method = "Logistic Regression"
    else:
        pattern = heuristic_pattern
        pattern_method = "Heuristic fallback"

    network = graph_signals["network_score"]

    risk_score = round(100 * (0.60 * pattern + 0.25 * anomaly + 0.15 * network))
    if risk_score >= 75:
        risk_level = "Critical"
    elif risk_score >= 52:
        risk_level = "High"
    elif risk_score >= 28:
        risk_level = "Medium"
    else:
        risk_level = "Low"

    reasons = []
    if amount > 100000:
        reasons.append("Unusually high transaction amount")
    if kind in {"TRANSFER", "CASH_OUT"}:
        reasons.append(f"{kind.replace('_', ' ').title()} pattern is commonly targeted")
    if old_balance > 0 and new_balance == 0:
        reasons.append("Origin balance was fully depleted")
    for pattern_msg in graph_signals.get("suspicious_patterns", []):
        if pattern_msg not in reasons:
            reasons.append(pattern_msg)
    if not reasons:
        reasons = ["Amount and account behaviour match the normal baseline"]

    result: dict[str, Any] = {
        "risk_score": risk_score,
        "risk_level": risk_level,
        "confidence": round(min(99, 64 + risk_score * 0.32)),
        "pattern_score": round(pattern * 100),
        "anomaly_score": round(anomaly * 100),
        "network_score": round(network * 100),
        "reasons": reasons,
        "anomaly_method": "Isolation Forest" if ml_anomaly_score is not None else "Heuristic fallback",
        "pattern_method": pattern_method,
        "shap_method": shap_method,
        "triggered_rules": evaluate_rules(row),
        "graph_signals": graph_signals,
    }
    if shap_contributions is not None:
        result["shap_contributions"] = shap_contributions
    return result


def score(
    row: dict[str, Any],
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    all_transactions: list[dict[str, Any]] | None = None,
    graph_context: GraphRiskContext | None = None,
    include_shap: bool = True,
) -> dict[str, Any]:
    """Compute hybrid risk score, risk level, confidence, SHAP, graph signals, and reasons."""
    anomaly_model = anomaly_model or isolation_forest
    fraud_model = fraud_model or random_forest
    lr_model = lr_model or logistic_regression

    ml_anomaly_score = anomaly_model.predict_anomaly_score(row)
    rf_prob = fraud_model.predict_fraud_probability(row)
    lr_prob = lr_model.predict_fraud_probability(row)
    graph_signals = compute_graph_risk(row, all_transactions, graph_context)
    method_name = shap_method_name(fraud_model, lr_model, anomaly_model)
    shap_values = (
        compute_shap_contributions(row, fraud_model, lr_model, anomaly_model)
        if include_shap
        else None
    )
    return _build_score_payload(
        row,
        ml_anomaly_score,
        rf_prob,
        lr_prob,
        graph_signals,
        method_name,
        shap_values,
    )


def score_batch(
    rows: list[dict[str, Any]],
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    all_transactions: list[dict[str, Any]] | None = None,
    graph_context: GraphRiskContext | None = None,
    include_shap: bool = True,
    feature_matrix: Any = None,
    precomputed_anomaly: list[float | None] | None = None,
    precomputed_rf: list[float | None] | None = None,
    precomputed_lr: list[float | None] | None = None,
) -> list[dict[str, Any]]:
    """Vectorized batch scoring for multiple transactions with shared feature extraction and SHAP."""
    if not rows:
        return []

    anomaly_model = anomaly_model or isolation_forest
    fraud_model = fraud_model or random_forest
    lr_model = lr_model or logistic_regression

    matrix = feature_matrix if feature_matrix is not None else extract_features_batch(rows)

    if precomputed_anomaly is not None:
        anomaly_scores = precomputed_anomaly
    elif hasattr(anomaly_model, "predict_anomaly_scores_batch"):
        anomaly_scores = anomaly_model.predict_anomaly_scores_batch(rows, feature_matrix=matrix)
    else:
        anomaly_scores = [anomaly_model.predict_anomaly_score(row) for row in rows]

    if precomputed_rf is not None:
        rf_probs = precomputed_rf
    elif hasattr(fraud_model, "predict_fraud_probabilities_batch"):
        rf_probs = fraud_model.predict_fraud_probabilities_batch(rows, feature_matrix=matrix)
    else:
        rf_probs = [fraud_model.predict_fraud_probability(row) for row in rows]

    if precomputed_lr is not None:
        lr_probs = precomputed_lr
    elif hasattr(lr_model, "predict_fraud_probabilities_batch"):
        lr_probs = lr_model.predict_fraud_probabilities_batch(rows, feature_matrix=matrix)
    else:
        lr_probs = [lr_model.predict_fraud_probability(row) for row in rows]

    if graph_context is None and all_transactions is not None:
        graph_context = create_graph_risk_context(all_transactions)

    method_name = shap_method_name(fraud_model, lr_model, anomaly_model)
    shap_list: list[list[dict[str, Any]] | None]
    if include_shap:
        shap_list = compute_shap_contributions_batch(
            rows,
            fraud_model=fraud_model,
            lr_model=lr_model,
            anomaly_model=anomaly_model,
            feature_matrix=matrix,
        )
    else:
        shap_list = [None] * len(rows)

    results: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        graph_signals = compute_graph_risk(row, all_transactions, graph_context)
        results.append(
            _build_score_payload(
                row,
                anomaly_scores[idx],
                rf_probs[idx],
                lr_probs[idx],
                graph_signals,
                method_name,
                shap_list[idx],
            )
        )
    return results


def _normalize_transaction(raw: dict[str, Any]) -> dict[str, Any]:
    transaction = dict(raw)
    for field in (
        "step",
        "amount",
        "oldbalanceOrg",
        "newbalanceOrig",
        "oldbalanceDest",
        "newbalanceDest",
        "isFraud",
    ):
        value = transaction.get(field)
        if value not in (None, ""):
            try:
                transaction[field] = float(value)
            except (TypeError, ValueError) as error:
                raise HTTPException(422, f"{field} must be a number") from error
    transaction["id"] = str(transaction.get("id") or uuid.uuid4())
    transaction["type"] = str(transaction.get("type") or "PAYMENT").upper()
    transaction["recorded_at"] = datetime.now(timezone.utc).isoformat()
    transaction["review_status"] = "Pending"
    transaction["analyst_note"] = ""
    return transaction


def prepare_transaction(
    raw: dict[str, Any],
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    all_transactions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate numeric fields, assign defaults, and attach hybrid risk scores."""
    transaction = _normalize_transaction(raw)
    transaction.update(score(transaction, anomaly_model, fraud_model, lr_model, all_transactions))
    return transaction


def prepare_transactions_batch(
    raw_rows: list[dict[str, Any]],
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    all_transactions: list[dict[str, Any]] | None = None,
    include_shap: bool = True,
) -> list[dict[str, Any]]:
    """Validate and batch-score a list of raw transaction rows."""
    transactions = [_normalize_transaction(raw) for raw in raw_rows]
    scored = score_batch(
        transactions,
        anomaly_model=anomaly_model,
        fraud_model=fraud_model,
        lr_model=lr_model,
        all_transactions=all_transactions,
        include_shap=include_shap,
    )
    for tx, payload in zip(transactions, scored):
        tx.update(payload)
    return transactions


def compute_data_quality(transactions: list[dict[str, Any]]) -> float:
    """Return the percentage of transactions that have all required fields populated."""
    if not transactions:
        return 100.0
    valid = 0
    for tx in transactions:
        if all(tx.get(field) not in (None, "") for field in REQUIRED_TRANSACTION_FIELDS):
            valid += 1
    return round((valid / len(transactions)) * 100, 1)
