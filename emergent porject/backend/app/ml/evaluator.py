"""ML model testing & evaluation pipeline (holdout split, cross-validation, ROC-AUC, PR-AUC, confusion matrix)."""
import time
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, train_test_split

from backend.app.ml.features import extract_features_batch, parse_fraud_label
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
    isolation_forest,
    logistic_regression,
    random_forest,
)
from backend.app.ml.graph_detector import create_graph_risk_context
from backend.app.ml.scorer import compute_data_quality, score, score_batch

_DEFAULT_SCORE = score


def _compute_pr_auc(y_true: list[int], y_scores: list[float]) -> float:
    """Compute area under the precision-recall curve."""
    positives = sum(y_true)
    if not y_true or positives == 0:
        return 0.0
    if len(set(y_true)) == 2:
        try:
            return round(float(average_precision_score(y_true, y_scores)), 3)
        except Exception:
            pass
    paired = sorted(zip(y_scores, y_true), key=lambda item: item[0], reverse=True)
    tp = fp = 0
    prev_recall = auc = 0.0
    for _, label in paired:
        if label == 1:
            tp += 1
        else:
            fp += 1
        recall = tp / positives
        precision = tp / (tp + fp)
        auc += (recall - prev_recall) * precision
        prev_recall = recall
    return round(auc, 3)


def _compute_roc_auc(y_true: list[int], y_scores: list[float]) -> float:
    """Compute ROC-AUC when both classes are present."""
    if len(set(y_true)) < 2:
        return 0.0
    try:
        return round(float(roc_auc_score(y_true, y_scores)), 3)
    except Exception:
        return 0.0


def _classification_metrics(
    y_true: list[int],
    y_scores: list[float],
    threshold: float,
    latency_ms: float,
) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    for truth, prob in zip(y_true, y_scores):
        pred = 1 if prob >= threshold else 0
        if pred == 1 and truth == 1:
            tp += 1
        elif pred == 1 and truth == 0:
            fp += 1
        elif pred == 0 and truth == 0:
            tn += 1
        else:
            fn += 1

    total = len(y_true)
    accuracy = (tp + tn) / total if total else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    pr_auc = _compute_pr_auc(y_true, y_scores)
    roc_auc = _compute_roc_auc(y_true, y_scores)

    return {
        "accuracy": round(accuracy * 100, 1),
        "precision": round(precision * 100, 1),
        "recall": round(recall * 100, 1),
        "f1_score": round(f1 * 100, 1),
        "pr_auc": round(pr_auc * 100, 1),
        "roc_auc": round(roc_auc * 100, 1),
        "false_positive_rate": round(fpr * 100, 1),
        "latency_ms": round(latency_ms, 3),
        "flagged_count": tp + fp,
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
    }


def _signal_stats(scores: list[float], threshold: float) -> dict[str, float]:
    if not scores:
        return {"avg_score": 0.0, "flagged_rate": 0.0}
    avg = (sum(scores) / len(scores)) * 100.0
    flagged = (sum(1 for s in scores if s >= threshold) / len(scores)) * 100.0
    return {"avg_score": round(avg, 1), "flagged_rate": round(flagged, 1)}


def _score_dataset(
    rows: list[dict[str, Any]],
    anomaly_model: IsolationForestAnomalyDetector,
    fraud_model: RandomForestFraudClassifier,
    lr_model: LogisticRegressionFraudClassifier,
) -> dict[str, tuple[list[float], float]]:
    """Run all five detection models over a transaction list and record per-row latency."""
    if not rows:
        return {
            "lr": ([], 0.0),
            "rf": ([], 0.0),
            "if": ([], 0.0),
            "rule": ([], 0.0),
            "hybrid": ([], 0.0),
        }

    feature_matrix = extract_features_batch(rows)
    row_count = len(rows)

    # 1. Logistic Regression (real trained sklearn model)
    t0 = time.perf_counter()
    if lr_model.is_trained:
        if hasattr(lr_model, "predict_fraud_probabilities_batch"):
            lr_raw = lr_model.predict_fraud_probabilities_batch(rows, feature_matrix=feature_matrix)
        else:
            lr_raw = [lr_model.predict_fraud_probability(tx) for tx in rows]
        lr_scores = [(val or 0.0) / 100.0 for val in lr_raw]
    else:
        lr_raw = [None] * row_count
        lr_scores = [0.0] * row_count
    lr_ms = ((time.perf_counter() - t0) * 1000.0) / row_count

    # 2. Random Forest (real trained sklearn model)
    t0 = time.perf_counter()
    if fraud_model.is_trained:
        if hasattr(fraud_model, "predict_fraud_probabilities_batch"):
            rf_raw = fraud_model.predict_fraud_probabilities_batch(rows, feature_matrix=feature_matrix)
        else:
            rf_raw = [fraud_model.predict_fraud_probability(tx) for tx in rows]
        rf_scores = [(val or 0.0) / 100.0 for val in rf_raw]
    else:
        rf_raw = [None] * row_count
        rf_scores = [0.0] * row_count
    rf_ms = ((time.perf_counter() - t0) * 1000.0) / row_count

    # 3. Isolation Forest (real trained sklearn anomaly detector, fallback if untrained)
    t0 = time.perf_counter()
    if anomaly_model.is_trained:
        if hasattr(anomaly_model, "predict_anomaly_scores_batch"):
            if_raw = anomaly_model.predict_anomaly_scores_batch(rows, feature_matrix=feature_matrix)
        else:
            if_raw = [anomaly_model.predict_anomaly_score(tx) for tx in rows]
        if_scores = [(val or 0.0) / 100.0 for val in if_raw]
    else:
        if_raw = [None] * row_count
        if_scores = []
        for tx in rows:
            cached_anom = tx.get("anomaly_score")
            if cached_anom is not None:
                if_scores.append(float(cached_anom) / 100.0)
            else:
                amount = float(tx.get("amount") or 0)
                kind = str(tx.get("type", "")).upper()
                if_scores.append(min(1.0, amount / 180000 + (0.22 if kind in {"TRANSFER", "CASH_OUT"} else 0)))
    if_ms = ((time.perf_counter() - t0) * 1000.0) / row_count

    # 4. Rule-Based Detection (R1-R4)
    t0 = time.perf_counter()
    rule_scores = []
    for tx in rows:
        amount = float(tx.get("amount") or 0)
        kind = str(tx.get("type", "")).upper()
        old_orig = float(tx.get("oldbalanceOrg") or 0)
        new_orig = float(tx.get("newbalanceOrig") or 0)
        old_dest = float(tx.get("oldbalanceDest") or 0)
        new_dest = float(tx.get("newbalanceDest") or 0)
        hits = 0.0
        if amount > 100000:
            hits += 0.35
        if kind in {"TRANSFER", "CASH_OUT"}:
            hits += 0.25
        if old_orig > 0 and new_orig == 0:
            hits += 0.25
        if amount > 50000 and old_dest == 0 and new_dest == 0:
            hits += 0.15
        rule_scores.append(min(1.0, hits))
    rule_ms = ((time.perf_counter() - t0) * 1000.0) / row_count

    # 5. Hybrid Approach (active production ensemble)
    t0 = time.perf_counter()
    uncached_indices = [idx for idx, tx in enumerate(rows) if tx.get("risk_score") is None]
    hybrid_scores = [0.0] * row_count
    for idx, tx in enumerate(rows):
        if tx.get("risk_score") is not None:
            hybrid_scores[idx] = float(tx["risk_score"]) / 100.0

    if uncached_indices:
        graph_context = create_graph_risk_context(rows)
        if score is _DEFAULT_SCORE:
            uncached_rows = [rows[idx] for idx in uncached_indices]
            batch_scored = score_batch(
                uncached_rows,
                anomaly_model=anomaly_model,
                fraud_model=fraud_model,
                lr_model=lr_model,
                all_transactions=rows,
                graph_context=graph_context,
                include_shap=False,
                feature_matrix=feature_matrix[uncached_indices],
                precomputed_anomaly=[if_raw[idx] for idx in uncached_indices],
                precomputed_rf=[rf_raw[idx] for idx in uncached_indices],
                precomputed_lr=[lr_raw[idx] for idx in uncached_indices],
            )
            for idx, payload in zip(uncached_indices, batch_scored):
                hybrid_scores[idx] = float(payload["risk_score"]) / 100.0
        else:
            for idx in uncached_indices:
                risk_score = score(
                    rows[idx],
                    anomaly_model,
                    fraud_model,
                    lr_model,
                    rows,
                    graph_context,
                )["risk_score"]
                hybrid_scores[idx] = float(risk_score) / 100.0
    hybrid_ms = ((time.perf_counter() - t0) * 1000.0) / row_count

    return {
        "lr": (lr_scores, lr_ms),
        "rf": (rf_scores, rf_ms),
        "if": (if_scores, if_ms),
        "rule": (rule_scores, rule_ms),
        "hybrid": (hybrid_scores, hybrid_ms),
    }


def run_testing_pipeline(
    transactions: list[dict[str, Any]],
    test_size: float = 0.25,
) -> dict[str, Any]:
    """Run an end-to-end holdout train/test split and cross-validation testing pipeline."""
    labeled_rows = [
        tx for tx in transactions
        if not tx.get("source_document_id") and parse_fraud_label(tx) is not None
    ]
    y_all = [parse_fraud_label(tx) for tx in labeled_rows]
    positives = sum(1 for y in y_all if y == 1)
    negatives = len(y_all) - positives

    if len(labeled_rows) < 28 or positives < 5 or negatives < 5:
        return {
            "status": "insufficient_data",
            "message": "Holdout testing requires at least 28 labeled transactions with at least 5 fraud and 5 non-fraud samples.",
            "labeled_count": len(labeled_rows),
            "fraud_count": positives,
            "non_fraud_count": negatives,
        }

    indices = list(range(len(labeled_rows)))
    train_idx, test_idx = train_test_split(
        indices,
        test_size=test_size,
        stratify=y_all,
        random_state=42,
    )
    train_rows = [labeled_rows[i] for i in train_idx]
    test_rows = [labeled_rows[i] for i in test_idx]
    y_test = [y_all[i] for i in test_idx]

    eval_if = IsolationForestAnomalyDetector()
    eval_rf = RandomForestFraudClassifier()
    eval_lr = LogisticRegressionFraudClassifier()

    eval_if.fit(train_rows, "Holdout train split")
    eval_rf.fit(train_rows, "Holdout train split")
    eval_lr.fit(train_rows, "Holdout train split")

    scored = _score_dataset(test_rows, eval_if, eval_rf, eval_lr)

    # Cross-validation F1 for supervised models
    n_splits = min(5, positives, negatives)
    cv_rf_f1: list[float] = []
    cv_lr_f1: list[float] = []
    if n_splits >= 3:
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
        all_features = extract_features_batch(labeled_rows)
        for tr_i, va_i in skf.split(np.zeros(len(labeled_rows)), y_all):
            fold_train = [labeled_rows[i] for i in tr_i]
            fold_val = [labeled_rows[i] for i in va_i]
            fold_val_matrix = all_features[va_i]
            fold_y = [y_all[i] for i in va_i]
            f_rf = RandomForestFraudClassifier()
            f_lr = LogisticRegressionFraudClassifier()
            if f_rf.fit(fold_train, "CV"):
                p_rf = [
                    (val or 0.0) / 100.0
                    for val in f_rf.predict_fraud_probabilities_batch(fold_val, feature_matrix=fold_val_matrix)
                ]
                cv_rf_f1.append(_classification_metrics(fold_y, p_rf, 0.50, 0.0)["f1_score"])
            if f_lr.fit(fold_train, "CV"):
                p_lr = [
                    (val or 0.0) / 100.0
                    for val in f_lr.predict_fraud_probabilities_batch(fold_val, feature_matrix=fold_val_matrix)
                ]
                cv_lr_f1.append(_classification_metrics(fold_y, p_lr, 0.50, 0.0)["f1_score"])

    model_specs = [
        ("Logistic Regression", "Holdout-evaluated supervised linear classifier", False, "lr", 0.50, cv_lr_f1),
        ("Random Forest", "Holdout-evaluated supervised ensemble classifier", False, "rf", 0.50, cv_rf_f1),
        ("Isolation Forest", "Holdout-evaluated unsupervised anomaly detector", False, "if", 0.55, []),
        ("Rule-Based Detection", "Deterministic R1-R4 threshold rules", False, "rule", 0.50, []),
        ("Hybrid Approach", "Active ensemble (RF/LR + Isolation Forest + Graph)", True, "hybrid", 0.52, []),
    ]

    results = []
    for name, purpose, active, key, threshold, cv_scores in model_specs:
        scores, ms = scored[key]
        metrics = _classification_metrics(y_test, scores, threshold, ms)
        metrics["cv_f1_mean"] = round(sum(cv_scores) / len(cv_scores), 1) if cv_scores else None
        results.append({
            "name": name,
            "purpose": purpose,
            "active": active,
            **metrics,
            **_signal_stats(scores, threshold),
        })

    return {
        "status": "completed",
        "evaluation_mode": "holdout_split",
        "train_samples": len(train_rows),
        "test_samples": len(test_rows),
        "test_fraud": sum(y_test),
        "cv_folds": n_splits if n_splits >= 3 else 0,
        "models": results,
    }


def evaluate_models(
    transactions: list[dict[str, Any]],
    anomaly_model: IsolationForestAnomalyDetector | None = None,
    fraud_model: RandomForestFraudClassifier | None = None,
    lr_model: LogisticRegressionFraudClassifier | None = None,
) -> dict[str, Any]:
    """Build transaction summaries and evaluate all five detection approaches."""
    anomaly_model = anomaly_model or isolation_forest
    fraud_model = fraud_model or random_forest
    lr_model = lr_model or logistic_regression

    risk_counts = {level: 0 for level in ("Critical", "High", "Medium", "Low")}
    review_counts = {"Pending": 0, "Approved": 0, "Blocked": 0}
    total_volume = 0.0
    flagged_volume = 0.0

    for tx in transactions:
        level = tx.get("risk_level", "Low")
        risk_counts[level] = risk_counts.get(level, 0) + 1
        status = tx.get("review_status", "Pending")
        review_counts[status] = review_counts.get(status, 0) + 1
        amount = float(tx.get("amount") or 0)
        total_volume += amount
        if level in {"Critical", "High"}:
            flagged_volume += amount

    evaluation_indices = []
    y_true = []
    for index, transaction in enumerate(transactions):
        if transaction.get("source_document_id"):
            continue
        label = parse_fraud_label(transaction)
        if label is not None:
            evaluation_indices.append(index)
            y_true.append(label)
    labeled_fraud = sum(y_true)

    scored = _score_dataset(transactions, anomaly_model, fraud_model, lr_model)

    def labeled_scores(scores: list[float]) -> list[float]:
        return [scores[index] for index in evaluation_indices]

    lr_scores, lr_ms = scored["lr"]
    rf_scores, rf_ms = scored["rf"]
    if_scores, if_ms = scored["if"]
    rule_scores, rule_ms = scored["rule"]
    hybrid_scores, hybrid_ms = scored["hybrid"]

    models = [
        {
            "name": "Logistic Regression",
            "purpose": (
                "Trained supervised linear classifier"
                if lr_model.is_trained
                else "Requires at least 20 labeled rows containing both fraud classes"
            ),
            "active": False,
            **_classification_metrics(y_true, labeled_scores(lr_scores), 0.50, lr_ms),
            **_signal_stats(lr_scores, 0.50),
        },
        {
            "name": "Random Forest",
            "purpose": (
                "Trained supervised fraud classifier"
                if fraud_model.is_trained
                else "Requires at least 20 labeled rows containing both fraud classes"
            ),
            "active": False,
            **_classification_metrics(y_true, labeled_scores(rf_scores), 0.50, rf_ms),
            **_signal_stats(rf_scores, 0.50),
        },
        {
            "name": "Isolation Forest",
            "purpose": (
                "Trained unsupervised anomaly detector"
                if anomaly_model.is_trained
                else "Heuristic fallback; insufficient training history"
            ),
            "active": False,
            **_classification_metrics(y_true, labeled_scores(if_scores), 0.55, if_ms),
            **_signal_stats(if_scores, 0.55),
        },
        {
            "name": "Rule-Based Detection",
            "purpose": "Deterministic R1-R4 threshold rules",
            "active": False,
            **_classification_metrics(y_true, labeled_scores(rule_scores), 0.50, rule_ms),
            **_signal_stats(rule_scores, 0.50),
        },
        {
            "name": "Hybrid Approach",
            "purpose": "RF + Logistic Regression + Isolation Forest + Graph Network",
            "active": True,
            **_classification_metrics(y_true, labeled_scores(hybrid_scores), 0.52, hybrid_ms),
            **_signal_stats(hybrid_scores, 0.52),
        },
    ]
    benchmark_note = (
        "Live diagnostic metrics; use Run Test Pipeline for a stratified holdout test "
        "and cross-validation."
    )
    evaluation_mode = "diagnostic_in_sample"

    return {
        "summary": {
            "total_transactions": len(transactions),
            "labeled_transactions": len(y_true),
            "labeled_fraud": labeled_fraud,
            "flagged_transactions": risk_counts["Critical"] + risk_counts["High"],
            "total_volume": round(total_volume, 2),
            "flagged_volume": round(flagged_volume, 2),
            "data_quality": compute_data_quality(transactions),
            "risk_counts": risk_counts,
            "review_counts": review_counts,
        },
        "models": models,
        "evaluation_mode": evaluation_mode,
        "anomaly_model": anomaly_model.status(),
        "supervised_model": fraud_model.status(),
        "logistic_model": lr_model.status(),
        "benchmark_note": benchmark_note,
    }
