"""Compatibility facade re-exporting scoring, SHAP, graph detection, and evaluation helpers."""
from backend.app.ml.evaluator import (
    _classification_metrics,
    _compute_pr_auc,
    evaluate_models,
    run_testing_pipeline,
)
from backend.app.ml.explainability import compute_shap_contributions, shap_method_name
from backend.app.ml.features import parse_fraud_label as _fraud_label
from backend.app.ml.graph_detector import build_transaction_network, compute_graph_risk
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
    isolation_forest,
    logistic_regression,
    random_forest,
)
from backend.app.ml.scorer import (
    REQUIRED_TRANSACTION_FIELDS,
    SEED,
    compute_data_quality,
    evaluate_rules,
    prepare_transaction,
    score,
)

__all__ = [
    "REQUIRED_TRANSACTION_FIELDS",
    "SEED",
    "IsolationForestAnomalyDetector",
    "LogisticRegressionFraudClassifier",
    "RandomForestFraudClassifier",
    "_classification_metrics",
    "_compute_pr_auc",
    "_fraud_label",
    "build_transaction_network",
    "compute_data_quality",
    "compute_graph_risk",
    "compute_shap_contributions",
    "evaluate_models",
    "evaluate_rules",
    "isolation_forest",
    "logistic_regression",
    "prepare_transaction",
    "random_forest",
    "run_testing_pipeline",
    "score",
    "shap_method_name",
]
