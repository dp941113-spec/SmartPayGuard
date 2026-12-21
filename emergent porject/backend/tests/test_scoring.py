from backend.ml_model import IsolationForestAnomalyDetector, RandomForestFraudClassifier
from backend.scoring import evaluate_models


def _transaction(label=None, risk_score=50, **extra):
    row = {
        "type": "TRANSFER",
        "amount": 200000,
        "oldbalanceOrg": 200000,
        "newbalanceOrig": 0,
        "oldbalanceDest": 0,
        "newbalanceDest": 0,
        "risk_score": risk_score,
        "pattern_score": risk_score,
        "anomaly_score": risk_score,
        "risk_level": "High" if risk_score >= 50 else "Low",
        "review_status": "Pending",
    }
    if label is not None:
        row["isFraud"] = label
    row.update(extra)
    return row


def test_model_metrics_use_explicit_labels_and_ignore_statement_labels():
    transactions = [
        _transaction(label=1, risk_score=90),
        _transaction(label=0, risk_score=10),
        _transaction(label=0, risk_score=100, source_document_id="legacy-statement"),
    ]

    report = evaluate_models(
        transactions,
        IsolationForestAnomalyDetector(),
        RandomForestFraudClassifier(),
    )
    hybrid = next(model for model in report["models"] if model["name"] == "Hybrid Approach")

    assert report["summary"]["labeled_transactions"] == 2
    assert report["summary"]["labeled_fraud"] == 1
    assert hybrid["precision"] == 100
    assert hybrid["recall"] == 100
    assert hybrid["f1_score"] == 100
