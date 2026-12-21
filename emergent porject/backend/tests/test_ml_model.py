from backend.ml_model import (
    MIN_TRAINING_SAMPLES,
    IsolationForestAnomalyDetector,
    RandomForestFraudClassifier,
)
from backend.scoring import score


def _normal_transactions(count):
    return [
        {
            "type": "PAYMENT",
            "amount": 100 + index * 10,
            "oldbalanceOrg": 10000 + index * 20,
            "newbalanceOrig": 9900 + index * 10,
            "oldbalanceDest": 2000 + index * 10,
            "newbalanceDest": 2100 + index * 20,
        }
        for index in range(count)
    ]


def test_isolation_forest_needs_minimum_unique_training_rows():
    detector = IsolationForestAnomalyDetector()

    trained = detector.fit(_normal_transactions(MIN_TRAINING_SAMPLES - 1), "test")

    assert trained is False
    assert detector.is_trained is False
    assert detector.predict_anomaly_score(_normal_transactions(1)[0]) is None
    assert detector.status()["training_samples"] == MIN_TRAINING_SAMPLES - 1


def test_isolation_forest_failed_refit_clears_old_training_state():
    detector = IsolationForestAnomalyDetector()
    normal_rows = _normal_transactions(40)

    assert detector.fit(normal_rows, "trained data") is True
    assert detector.fit(normal_rows[:5], "insufficient data") is False
    assert detector.is_trained is False
    assert detector.status()["training_samples"] == 5
    assert detector.predict_anomaly_score(normal_rows[0]) is None


def test_isolation_forest_fits_and_scores_unusual_transactions_higher():
    detector = IsolationForestAnomalyDetector()
    normal_rows = _normal_transactions(40)
    unusual_row = {
        "type": "TRANSFER",
        "amount": 5000000,
        "oldbalanceOrg": 5000000,
        "newbalanceOrig": 0,
        "oldbalanceDest": 0,
        "newbalanceDest": 0,
    }

    assert detector.fit(normal_rows, "PDF statement transactions") is True
    typical_score = detector.predict_anomaly_score(normal_rows[10])
    unusual_score = detector.predict_anomaly_score(unusual_row)

    assert detector.status() == {
        "algorithm": "Isolation Forest",
        "trained": True,
        "training_samples": 40,
        "minimum_training_samples": MIN_TRAINING_SAMPLES,
        "training_source": "PDF statement transactions",
    }
    assert typical_score is not None
    assert unusual_score is not None
    assert 0 <= typical_score <= 100
    assert unusual_score > typical_score


def test_hybrid_scoring_uses_isolation_forest_anomaly_score(monkeypatch):
    from backend import scoring

    monkeypatch.setattr(
        scoring.isolation_forest,
        "predict_anomaly_score",
        lambda _transaction: 92.0,
    )

    result = score(
        {
            "type": "TRANSFER",
            "amount": 50000,
            "oldbalanceOrg": 60000,
            "newbalanceOrig": 10000,
            "oldbalanceDest": 0,
            "newbalanceDest": 0,
        }
    )

    assert result["anomaly_score"] == 92
    assert result["anomaly_method"] == "Isolation Forest"


def test_random_forest_requires_both_fraud_classes():
    detector = RandomForestFraudClassifier()
    unlabeled_normal = _normal_transactions(MIN_TRAINING_SAMPLES)

    assert detector.fit(unlabeled_normal, "test") is False
    assert detector.is_trained is False
    assert detector.predict_fraud_probability(unlabeled_normal[0]) is None
    assert detector.status()["training_samples"] == 0

    non_fraud_rows = [{**row, "isFraud": 0} for row in unlabeled_normal]
    assert detector.fit(non_fraud_rows, "test") is False
    assert detector.status()["training_samples"] == MIN_TRAINING_SAMPLES
    assert detector.status()["fraud_samples"] == 0
    assert detector.status()["non_fraud_samples"] == MIN_TRAINING_SAMPLES


def test_random_forest_learns_fraud_labels_and_scores_higher():
    detector = RandomForestFraudClassifier()
    normal = _normal_transactions(30)
    fraud = [
        {
            "type": "TRANSFER",
            "amount": 500000,
            "oldbalanceOrg": 500000,
            "newbalanceOrig": 0,
            "oldbalanceDest": 0,
            "newbalanceDest": 0,
            "isFraud": 1,
        }
        for _ in range(10)
    ]
    normal = [{**row, "isFraud": 0} for row in normal]
    training_rows = normal + fraud

    assert detector.fit(training_rows, "labeled test data") is True
    normal_probability = detector.predict_fraud_probability(normal[0])
    fraud_probability = detector.predict_fraud_probability(fraud[0])

    assert detector.status()["algorithm"] == "Random Forest"
    assert detector.status()["trained"] is True
    assert detector.status()["fraud_samples"] == 10
    assert detector.status()["non_fraud_samples"] == 30
    assert normal_probability is not None
    assert fraud_probability is not None
    assert fraud_probability > normal_probability


def test_random_forest_rejects_non_binary_labels_and_clears_previous_fit():
    detector = RandomForestFraudClassifier()
    normal = [{**row, "isFraud": 0} for row in _normal_transactions(20)]
    fraud = [
        {
            "type": "TRANSFER",
            "amount": 500000 + index,
            "oldbalanceOrg": 500000 + index,
            "newbalanceOrig": 0,
            "oldbalanceDest": 0,
            "newbalanceDest": 0,
            "isFraud": 1,
        }
        for index in range(5)
    ]

    assert detector.fit(normal + fraud, "valid labels") is True
    invalid_rows = [{**row, "isFraud": 2} for row in _normal_transactions(25)]

    assert detector.fit(invalid_rows, "invalid labels") is False
    assert detector.is_trained is False
    assert detector.status()["training_samples"] == 0
    assert detector.status()["training_source"] == ""
