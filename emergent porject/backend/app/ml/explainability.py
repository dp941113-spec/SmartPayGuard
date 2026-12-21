"""Real SHAP explainability using shap.TreeExplainer and shap.LinearExplainer."""
import logging
import weakref
from typing import Any

import numpy as np
import shap

from backend.app.ml.features import (
    FEATURE_LABELS,
    FEATURE_NAMES,
    extract_features,
    extract_features_batch,
    feature_display_value,
    safe_number,
)
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
    isolation_forest,
    logistic_regression,
    random_forest,
)

logger = logging.getLogger(__name__)
_TREE_EXPLAINER_CACHE: weakref.WeakKeyDictionary[Any, shap.TreeExplainer] = weakref.WeakKeyDictionary()
_LINEAR_EXPLAINER_CACHE: weakref.WeakKeyDictionary[Any, shap.LinearExplainer] = weakref.WeakKeyDictionary()


def _get_tree_explainer(model: Any) -> shap.TreeExplainer:
    explainer = _TREE_EXPLAINER_CACHE.get(model)
    if explainer is None:
        explainer = shap.TreeExplainer(model)
        _TREE_EXPLAINER_CACHE[model] = explainer
    return explainer


def _get_linear_explainer(model: Any, background: np.ndarray) -> shap.LinearExplainer:
    explainer = _LINEAR_EXPLAINER_CACHE.get(model)
    if explainer is None:
        explainer = shap.LinearExplainer(model, background)
        _LINEAR_EXPLAINER_CACHE[model] = explainer
    return explainer


def _extract_rf_shap_matrix(raw_shap: Any, n_rows: int) -> np.ndarray:
    """Normalize SHAP binary classifier outputs across shap versions to shape (n_rows, n_features)."""
    if isinstance(raw_shap, list):
        return np.asarray(raw_shap[1], dtype=np.float64)
    arr = np.asarray(raw_shap, dtype=np.float64)
    if arr.ndim == 3:
        return arr[:, :, 1] if arr.shape[-1] == 2 else arr[1, :, :]
    if arr.ndim == 1 and n_rows == 1:
        return arr.reshape(1, -1)
    return arr


def _format_shap_entries(
    shap_values: np.ndarray,
    row: dict[str, Any],
    scale: float = 100.0,
    top_k: int = 6,
) -> list[dict[str, Any]]:
    """Convert raw Shapley vector into sorted UI-ready contribution items."""
    kind = str(row.get("type") or "PAYMENT").upper()
    active_type_feature = f"type_{kind}"

    entries: list[dict[str, Any]] = []
    for index, name in enumerate(FEATURE_NAMES):
        # Collapse one-hot channel features into the active channel to avoid clutter
        if name.startswith("type_") and name != active_type_feature:
            continue
        contrib = round(float(shap_values[index]) * scale, 1)
        entries.append(
            {
                "feature": FEATURE_LABELS.get(name, name),
                "feature_key": name,
                "value": feature_display_value(name, row),
                "contribution": contrib,
            }
        )

    entries.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    return entries[:top_k]


def _analytical_fallback(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback linear attribution when no ML model has been trained yet."""
    amount = safe_number(row, "amount")
    kind = str(row.get("type") or "PAYMENT").upper()
    old_orig = safe_number(row, "oldbalanceOrg")
    new_orig = safe_number(row, "newbalanceOrig")
    old_dest = safe_number(row, "oldbalanceDest")
    new_dest = safe_number(row, "newbalanceDest")

    amount_contrib = round(((amount - 45000.0) / 180000.0) * 28.0, 1)
    type_contrib = 22.0 if kind == "TRANSFER" else 12.5 if kind == "CASH_OUT" else -14.0
    depletion_contrib = 18.5 if (old_orig > 0 and new_orig == 0) else -6.5 if old_orig > 0 else 0.0
    orig_delta = old_orig - new_orig
    orig_delta_contrib = round(((orig_delta - 25000.0) / 150000.0) * 10.0, 1)
    dest_passthrough = (
        9.5 if (amount > 50000 and old_dest == 0 and new_dest == 0)
        else -4.0 if new_dest > old_dest
        else 0.0
    )

    contributions = [
        {"feature": "Transaction Amount", "feature_key": "log_amount", "value": f"₹{amount:,.0f}", "contribution": amount_contrib},
        {"feature": "Channel Type", "feature_key": f"type_{kind}", "value": kind, "contribution": type_contrib},
        {"feature": "Balance Depletion", "feature_key": "full_depletion_flag", "value": "Full" if (old_orig > 0 and new_orig == 0) else "Partial", "contribution": depletion_contrib},
        {"feature": "Origin Balance Delta", "feature_key": "origin_depletion_ratio", "value": f"₹{orig_delta:,.0f}", "contribution": orig_delta_contrib},
        {"feature": "Dest. Pass-Through", "feature_key": "zero_dest_passthrough", "value": "Zero-bal" if (old_dest == 0 and new_dest == 0) else "Active", "contribution": dest_passthrough},
    ]
    contributions.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    return contributions


def compute_shap_contributions_batch(
    rows: list[dict[str, Any]],
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    feature_matrix: np.ndarray | None = None,
) -> list[list[dict[str, Any]]]:
    """Compute SHAP feature contributions for a batch of transactions in one vectorized pass."""
    if not rows:
        return []

    fraud_model = fraud_model or random_forest
    lr_model = lr_model or logistic_regression
    anomaly_model = anomaly_model or isolation_forest

    vec = feature_matrix if feature_matrix is not None else extract_features_batch(rows)

    # 1. Primary: Random Forest TreeExplainer
    if fraud_model.is_trained and fraud_model.model is not None:
        try:
            explainer = _get_tree_explainer(fraud_model.model)
            raw_shap = explainer.shap_values(vec, check_additivity=False)
            matrix = _extract_rf_shap_matrix(raw_shap, len(rows))
            return [_format_shap_entries(matrix[i], rows[i], scale=100.0) for i in range(len(rows))]
        except Exception as exc:  # pragma: no cover - defensive fallback
            logger.warning("Random Forest batch SHAP failed, falling back: %s", exc)

    # 2. Secondary: Logistic Regression LinearExplainer
    if lr_model.is_trained and lr_model.model is not None and lr_model.scaler is not None:
        try:
            scaled_vec = lr_model.scaler.transform(vec)
            bg = lr_model.background if lr_model.background is not None else scaled_vec[:1]
            explainer = _get_linear_explainer(lr_model.model, bg)
            raw_shap = np.asarray(explainer.shap_values(scaled_vec), dtype=np.float64)
            return [_format_shap_entries(raw_shap[i], rows[i], scale=15.0) for i in range(len(rows))]
        except Exception as exc:  # pragma: no cover
            logger.warning("Logistic Regression batch SHAP failed, falling back: %s", exc)

    # 3. Tertiary: Isolation Forest TreeExplainer
    if anomaly_model.is_trained and anomaly_model.model is not None and anomaly_model.scaler is not None:
        try:
            scaled_vec = anomaly_model.scaler.transform(vec)
            explainer = _get_tree_explainer(anomaly_model.model)
            raw_shap = -np.asarray(explainer.shap_values(scaled_vec, check_additivity=False), dtype=np.float64)
            return [_format_shap_entries(raw_shap[i], rows[i], scale=100.0) for i in range(len(rows))]
        except Exception as exc:  # pragma: no cover
            logger.warning("Isolation Forest batch SHAP failed, falling back: %s", exc)

    # 4. Untrained analytical baseline
    return [_analytical_fallback(row) for row in rows]


def compute_shap_contributions(
    row: dict[str, Any],
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    anomaly_model: IsolationForestAnomalyDetector | None = None,
) -> list[dict[str, Any]]:
    """Compute real SHAP feature contributions using TreeExplainer or LinearExplainer."""
    return compute_shap_contributions_batch(
        [row],
        fraud_model=fraud_model,
        lr_model=lr_model,
        anomaly_model=anomaly_model,
    )[0]


def shap_method_name(
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
    anomaly_model: IsolationForestAnomalyDetector | None = None,
) -> str:
    """Return the active SHAP explainer method name."""
    fraud_model = fraud_model or random_forest
    lr_model = lr_model or logistic_regression
    anomaly_model = anomaly_model or isolation_forest

    if fraud_model.is_trained:
        return "SHAP TreeExplainer (Random Forest)"
    if lr_model.is_trained:
        return "SHAP LinearExplainer (Logistic Regression)"
    if anomaly_model.is_trained:
        return "SHAP TreeExplainer (Isolation Forest)"
    return "Analytical baseline (models untrained)"
