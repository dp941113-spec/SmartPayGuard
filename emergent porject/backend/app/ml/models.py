"""Scikit-learn fraud detection models: Isolation Forest, Random Forest, and Logistic Regression."""
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import RobustScaler, StandardScaler

from backend.app.ml.features import (
    FEATURE_NAMES,
    extract_features,
    extract_features_batch,
    parse_fraud_label,
)

MIN_TRAINING_SAMPLES = 20


def _collect_labeled_samples(
    transactions: list[dict[str, Any]],
) -> tuple[list[list[float]], list[int]]:
    labeled: list[list[float]] = []
    labels: list[int] = []
    for transaction in transactions:
        label = parse_fraud_label(transaction)
        if label is None:
            continue
        labeled.append(extract_features(transaction))
        labels.append(label)
    return labeled, labels


class IsolationForestAnomalyDetector:
    """Fits an Isolation Forest to transaction history and calibrates scores to 0-100."""

    def __init__(self) -> None:
        self._model: IsolationForest | None = None
        self._scaler: RobustScaler | None = None
        self._background: np.ndarray | None = None
        self._low_score = 0.0
        self._high_score = 1.0
        self._training_samples = 0
        self._training_source = ""

    @property
    def is_trained(self) -> bool:
        return self._model is not None and self._scaler is not None

    @property
    def model(self) -> IsolationForest | None:
        return self._model

    @property
    def scaler(self) -> RobustScaler | None:
        return self._scaler

    @property
    def background(self) -> np.ndarray | None:
        return self._background

    def fit(self, transactions: list[dict[str, Any]], source: str) -> bool:
        self._model = None
        self._scaler = None
        self._background = None
        self._low_score = 0.0
        self._high_score = 1.0
        self._training_samples = 0
        self._training_source = ""
        features = np.asarray([extract_features(row) for row in transactions], dtype=np.float64)
        if features.size == 0:
            return False
        features = np.unique(features, axis=0)
        self._training_samples = len(features)
        self._training_source = source
        if len(features) < MIN_TRAINING_SAMPLES:
            return False

        scaler = RobustScaler()
        scaled_features = scaler.fit_transform(features)
        model = IsolationForest(
            n_estimators=200,
            contamination="auto",
            random_state=42,
            n_jobs=1,
        )
        model.fit(scaled_features)
        training_anomaly_scores = -model.decision_function(scaled_features)
        low_score, high_score = np.percentile(training_anomaly_scores, [5, 95])

        self._scaler = scaler
        self._model = model
        self._background = features[: min(100, len(features))]
        self._low_score = float(low_score)
        self._high_score = max(float(high_score), float(low_score) + 1e-9)
        return True

    def predict_anomaly_score(self, transaction: dict[str, Any]) -> float | None:
        model = self._model
        scaler = self._scaler
        if model is None or scaler is None:
            return None

        features = np.asarray([extract_features(transaction)], dtype=np.float64)
        scaled_features = scaler.transform(features)
        anomaly_score = -float(model.decision_function(scaled_features)[0])
        normalized_score = (anomaly_score - self._low_score) / (self._high_score - self._low_score)
        return round(float(np.clip(normalized_score, 0.0, 1.0)) * 100, 1)

    def predict_anomaly_scores_batch(
        self,
        transactions: list[dict[str, Any]],
        feature_matrix: np.ndarray | None = None,
    ) -> list[float | None]:
        model = self._model
        scaler = self._scaler
        if model is None or scaler is None:
            return [None] * len(transactions)
        if not transactions and (feature_matrix is None or len(feature_matrix) == 0):
            return []

        features = feature_matrix if feature_matrix is not None else extract_features_batch(transactions)
        scaled_features = scaler.transform(features)
        anomaly_scores = -model.decision_function(scaled_features)
        normalized = np.clip((anomaly_scores - self._low_score) / (self._high_score - self._low_score), 0.0, 1.0) * 100.0
        return [round(float(val), 1) for val in normalized]

    def status(self) -> dict[str, Any]:
        return {
            "algorithm": "Isolation Forest",
            "trained": self.is_trained,
            "training_samples": self._training_samples,
            "minimum_training_samples": MIN_TRAINING_SAMPLES,
            "training_source": self._training_source,
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> "IsolationForestAnomalyDetector":
        instance = joblib.load(path)
        if getattr(instance, "_model", None) is not None and hasattr(instance._model, "n_jobs"):
            instance._model.n_jobs = 1
        return instance


class RandomForestFraudClassifier:
    """Supervised Random Forest fraud classifier trained from stored isFraud labels."""

    def __init__(self) -> None:
        self._model: RandomForestClassifier | None = None
        self._background: np.ndarray | None = None
        self._training_samples = 0
        self._training_source = ""
        self._fraud_samples = 0
        self._non_fraud_samples = 0

    @property
    def is_trained(self) -> bool:
        return self._model is not None

    @property
    def model(self) -> RandomForestClassifier | None:
        return self._model

    @property
    def background(self) -> np.ndarray | None:
        return self._background

    def fit(self, transactions: list[dict[str, Any]], source: str) -> bool:
        self._model = None
        self._background = None
        self._training_samples = 0
        self._training_source = ""
        self._fraud_samples = 0
        self._non_fraud_samples = 0

        labeled, labels = _collect_labeled_samples(transactions)
        self._training_samples = len(labeled)
        self._training_source = source if labeled else ""
        self._fraud_samples = sum(labels)
        self._non_fraud_samples = len(labels) - self._fraud_samples
        if len(labeled) < MIN_TRAINING_SAMPLES or set(labels) != {0, 1}:
            return False

        features = np.asarray(labeled, dtype=np.float64)
        targets = np.asarray(labels, dtype=np.int64)
        model = RandomForestClassifier(
            n_estimators=200,
            max_depth=12,
            min_samples_leaf=1,
            class_weight="balanced",
            random_state=42,
            n_jobs=1,
        )
        model.fit(features, targets)
        self._model = model
        self._background = features[: min(100, len(features))]
        return True

    def predict_fraud_probability(self, transaction: dict[str, Any]) -> float | None:
        if self._model is None:
            return None
        features = np.asarray([extract_features(transaction)], dtype=np.float64)
        probability = float(self._model.predict_proba(features)[0][1])
        return round(min(1.0, max(0.0, probability)) * 100, 1)

    def predict_fraud_probabilities_batch(
        self,
        transactions: list[dict[str, Any]],
        feature_matrix: np.ndarray | None = None,
    ) -> list[float | None]:
        if self._model is None:
            return [None] * len(transactions)
        if not transactions and (feature_matrix is None or len(feature_matrix) == 0):
            return []
        features = feature_matrix if feature_matrix is not None else extract_features_batch(transactions)
        probabilities = np.clip(self._model.predict_proba(features)[:, 1], 0.0, 1.0) * 100.0
        return [round(float(val), 1) for val in probabilities]

    def feature_importances(self) -> dict[str, float]:
        if self._model is None:
            return {}
        return {
            name: round(float(imp), 4)
            for name, imp in zip(FEATURE_NAMES, self._model.feature_importances_)
        }

    def status(self) -> dict[str, Any]:
        return {
            "algorithm": "Random Forest",
            "trained": self.is_trained,
            "training_samples": self._training_samples,
            "minimum_training_samples": MIN_TRAINING_SAMPLES,
            "fraud_samples": self._fraud_samples,
            "non_fraud_samples": self._non_fraud_samples,
            "training_source": self._training_source,
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> "RandomForestFraudClassifier":
        instance = joblib.load(path)
        if getattr(instance, "_model", None) is not None and hasattr(instance._model, "n_jobs"):
            instance._model.n_jobs = 1
        return instance


class LogisticRegressionFraudClassifier:
    """Supervised Logistic Regression fraud classifier with StandardScaler."""

    def __init__(self) -> None:
        self._model: LogisticRegression | None = None
        self._scaler: StandardScaler | None = None
        self._background: np.ndarray | None = None
        self._training_samples = 0
        self._training_source = ""
        self._fraud_samples = 0
        self._non_fraud_samples = 0

    @property
    def is_trained(self) -> bool:
        return self._model is not None and self._scaler is not None

    @property
    def model(self) -> LogisticRegression | None:
        return self._model

    @property
    def scaler(self) -> StandardScaler | None:
        return self._scaler

    @property
    def background(self) -> np.ndarray | None:
        return self._background

    def fit(self, transactions: list[dict[str, Any]], source: str) -> bool:
        self._model = None
        self._scaler = None
        self._background = None
        self._training_samples = 0
        self._training_source = ""
        self._fraud_samples = 0
        self._non_fraud_samples = 0

        labeled, labels = _collect_labeled_samples(transactions)
        self._training_samples = len(labeled)
        self._training_source = source if labeled else ""
        self._fraud_samples = sum(labels)
        self._non_fraud_samples = len(labels) - self._fraud_samples
        if len(labeled) < MIN_TRAINING_SAMPLES or set(labels) != {0, 1}:
            return False

        features = np.asarray(labeled, dtype=np.float64)
        targets = np.asarray(labels, dtype=np.int64)
        scaler = StandardScaler()
        scaled = scaler.fit_transform(features)
        model = LogisticRegression(
            max_iter=1000,
            class_weight="balanced",
            random_state=42,
            C=1.0,
        )
        model.fit(scaled, targets)
        self._scaler = scaler
        self._model = model
        self._background = scaled[: min(100, len(scaled))]
        return True

    def predict_fraud_probability(self, transaction: dict[str, Any]) -> float | None:
        if self._model is None or self._scaler is None:
            return None
        features = np.asarray([extract_features(transaction)], dtype=np.float64)
        scaled = self._scaler.transform(features)
        probability = float(self._model.predict_proba(scaled)[0][1])
        return round(min(1.0, max(0.0, probability)) * 100, 1)

    def predict_fraud_probabilities_batch(
        self,
        transactions: list[dict[str, Any]],
        feature_matrix: np.ndarray | None = None,
    ) -> list[float | None]:
        if self._model is None or self._scaler is None:
            return [None] * len(transactions)
        if not transactions and (feature_matrix is None or len(feature_matrix) == 0):
            return []
        features = feature_matrix if feature_matrix is not None else extract_features_batch(transactions)
        scaled = self._scaler.transform(features)
        probabilities = np.clip(self._model.predict_proba(scaled)[:, 1], 0.0, 1.0) * 100.0
        return [round(float(val), 1) for val in probabilities]

    def coefficients(self) -> dict[str, float]:
        if self._model is None:
            return {}
        return {
            name: round(float(coef), 4)
            for name, coef in zip(FEATURE_NAMES, self._model.coef_[0])
        }

    def status(self) -> dict[str, Any]:
        return {
            "algorithm": "Logistic Regression",
            "trained": self.is_trained,
            "training_samples": self._training_samples,
            "minimum_training_samples": MIN_TRAINING_SAMPLES,
            "fraud_samples": self._fraud_samples,
            "non_fraud_samples": self._non_fraud_samples,
            "training_source": self._training_source,
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> "LogisticRegressionFraudClassifier":
        return joblib.load(path)


isolation_forest = IsolationForestAnomalyDetector()
random_forest = RandomForestFraudClassifier()
logistic_regression = LogisticRegressionFraudClassifier()
