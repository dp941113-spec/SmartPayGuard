"""ML model training pipeline, PaySim-style synthetic bootstrap, and joblib persistence."""
import hashlib
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.core.config import MODELS_DIR
from backend.app.ml.features import parse_fraud_label
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
)


def _account_dir(account_email: str) -> Path:
    digest = hashlib.sha256(account_email.strip().lower().encode("utf-8")).hexdigest()[:16]
    return MODELS_DIR / digest


def generate_synthetic_paysim_dataset(n_samples: int = 240, seed: int = 42) -> list[dict[str, Any]]:
    """Generate a realistic PaySim-format labeled dataset for model training & testing."""
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    fraud_target = max(20, int(n_samples * 0.25))
    normal_target = max(40, n_samples - fraud_target)

    for idx in range(normal_target):
        tx_type = rng.choice(["PAYMENT", "CASH_IN", "DEBIT", "CASH_OUT", "TRANSFER"])
        amount = round(rng.uniform(250.0, 48000.0), 2)
        old_orig = round(amount + rng.uniform(5000.0, 120000.0), 2)
        new_orig = round(old_orig - amount, 2) if tx_type != "CASH_IN" else round(old_orig + amount, 2)
        old_dest = round(rng.uniform(1000.0, 80000.0), 2)
        new_dest = round(old_dest + amount, 2) if tx_type in {"PAYMENT", "TRANSFER", "CASH_IN"} else round(max(0.0, old_dest), 2)
        rows.append({
            "step": (idx % 24) + 1,
            "type": tx_type,
            "amount": amount,
            "nameOrig": f"C_NORM_{1000 + idx}",
            "oldbalanceOrg": old_orig,
            "newbalanceOrig": new_orig,
            "nameDest": f"M_NORM_{2000 + (idx % 40)}",
            "oldbalanceDest": old_dest,
            "newbalanceDest": new_dest,
            "isFraud": 0,
        })

    for idx in range(fraud_target):
        tx_type = rng.choice(["TRANSFER", "CASH_OUT"])
        amount = round(rng.uniform(85000.0, 450000.0), 2)
        old_orig = amount if rng.random() < 0.75 else round(amount + rng.uniform(1000.0, 15000.0), 2)
        new_orig = 0.0 if rng.random() < 0.8 else round(old_orig - amount, 2)
        old_dest = 0.0 if rng.random() < 0.7 else round(rng.uniform(0.0, 10000.0), 2)
        new_dest = 0.0 if (tx_type == "TRANSFER" and old_dest == 0.0) else round(old_dest + amount, 2)
        rows.append({
            "step": (idx % 24) + 1,
            "type": tx_type,
            "amount": amount,
            "nameOrig": f"C_FRD_{5000 + idx}",
            "oldbalanceOrg": old_orig,
            "newbalanceOrig": new_orig,
            "nameDest": f"M_MULE_{6000 + (idx % 12)}",
            "oldbalanceDest": old_dest,
            "newbalanceDest": new_dest,
            "isFraud": 1,
        })

    rng.shuffle(rows)
    return rows


def save_account_models(
    account_email: str,
    anomaly_model: IsolationForestAnomalyDetector,
    fraud_model: RandomForestFraudClassifier,
    lr_model: LogisticRegressionFraudClassifier,
) -> None:
    """Persist trained models for an account to disk via joblib."""
    target_dir = _account_dir(account_email)
    target_dir.mkdir(parents=True, exist_ok=True)
    if anomaly_model.is_trained:
        anomaly_model.save(target_dir / "isolation_forest.joblib")
    if fraud_model.is_trained:
        fraud_model.save(target_dir / "random_forest.joblib")
    if lr_model.is_trained:
        lr_model.save(target_dir / "logistic_regression.joblib")


def load_account_models(
    account_email: str,
) -> tuple[
    IsolationForestAnomalyDetector,
    RandomForestFraudClassifier,
    LogisticRegressionFraudClassifier,
]:
    """Load persisted models if available, otherwise return fresh instances."""
    target_dir = _account_dir(account_email)
    anomaly_model = IsolationForestAnomalyDetector()
    fraud_model = RandomForestFraudClassifier()
    lr_model = LogisticRegressionFraudClassifier()

    if (target_dir / "isolation_forest.joblib").exists():
        try:
            anomaly_model = IsolationForestAnomalyDetector.load(target_dir / "isolation_forest.joblib")
        except Exception:
            pass
    if (target_dir / "random_forest.joblib").exists():
        try:
            fraud_model = RandomForestFraudClassifier.load(target_dir / "random_forest.joblib")
        except Exception:
            pass
    if (target_dir / "logistic_regression.joblib").exists():
        try:
            lr_model = LogisticRegressionFraudClassifier.load(target_dir / "logistic_regression.joblib")
        except Exception:
            pass
    return anomaly_model, fraud_model, lr_model


def train_models_pipeline(
    transactions: list[dict[str, Any]],
    account_email: str,
    use_synthetic_fallback: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    """Train Isolation Forest, Random Forest, and Logistic Regression models."""
    anomaly_model = IsolationForestAnomalyDetector()
    fraud_model = RandomForestFraudClassifier()
    lr_model = LogisticRegressionFraudClassifier()

    statement_rows = [tx for tx in transactions if tx.get("source_document_id")]
    labeled_rows = [
        tx for tx in transactions
        if not tx.get("source_document_id") and parse_fraud_label(tx) is not None
    ]
    labels = [parse_fraud_label(tx) for tx in labeled_rows]
    has_both_classes = set(labels) == {0, 1} and len(labeled_rows) >= 20

    training_source_unsupervised = "Account transactions"
    if statement_rows and len(statement_rows) >= 20:
        unsupervised_rows = statement_rows
        training_source_unsupervised = "PDF statement transactions"
    elif len(transactions) >= 20:
        unsupervised_rows = transactions
    elif use_synthetic_fallback:
        unsupervised_rows = generate_synthetic_paysim_dataset(240)
        training_source_unsupervised = "Synthetic PaySim bootstrap"
    else:
        unsupervised_rows = transactions

    if has_both_classes:
        supervised_rows = labeled_rows
        training_source_supervised = "Labeled account transactions"
    elif use_synthetic_fallback:
        supervised_rows = generate_synthetic_paysim_dataset(240)
        training_source_supervised = "Synthetic PaySim bootstrap"
    else:
        supervised_rows = labeled_rows
        training_source_supervised = "Labeled account transactions"

    if_trained = anomaly_model.fit(unsupervised_rows, training_source_unsupervised)
    rf_trained = fraud_model.fit(supervised_rows, training_source_supervised)
    lr_trained = lr_model.fit(supervised_rows, training_source_supervised)

    if persist and account_email:
        save_account_models(account_email, anomaly_model, fraud_model, lr_model)

    return {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "models": {
            "isolation_forest": anomaly_model.status(),
            "random_forest": fraud_model.status(),
            "logistic_regression": lr_model.status(),
        },
        "instances": (anomaly_model, fraud_model, lr_model),
        "all_trained": if_trained and rf_trained and lr_trained,
        "feature_importances": fraud_model.feature_importances(),
        "logistic_coefficients": lr_model.coefficients(),
    }
