"""Tests for Logistic Regression, real SHAP, NetworkX graph detection, ML training, and testing pipelines."""
from backend.app.ml.explainability import compute_shap_contributions, shap_method_name
from backend.app.ml.graph_detector import (
    build_transaction_network,
    compute_graph_risk,
    create_graph_risk_context,
)
from backend.app.ml.models import (
    IsolationForestAnomalyDetector,
    LogisticRegressionFraudClassifier,
    RandomForestFraudClassifier,
)
from backend.app.ml.trainer import generate_synthetic_paysim_dataset, train_models_pipeline
from backend.app.ml.evaluator import evaluate_models, run_testing_pipeline


def test_logistic_regression_trains_and_predicts_fraud_higher():
    dataset = generate_synthetic_paysim_dataset(120, seed=7)
    lr = LogisticRegressionFraudClassifier()

    assert lr.fit(dataset, "synthetic") is True
    assert lr.is_trained is True
    assert lr.status()["algorithm"] == "Logistic Regression"

    normal_tx = next(row for row in dataset if row["isFraud"] == 0)
    fraud_tx = next(row for row in dataset if row["isFraud"] == 1)

    p_norm = lr.predict_fraud_probability(normal_tx)
    p_fraud = lr.predict_fraud_probability(fraud_tx)
    assert p_norm is not None and p_fraud is not None
    assert p_fraud > p_norm
    assert len(lr.coefficients()) > 0


def test_real_shap_uses_tree_and_linear_explainers():
    dataset = generate_synthetic_paysim_dataset(100, seed=11)
    rf = RandomForestFraudClassifier()
    lr = LogisticRegressionFraudClassifier()
    iso = IsolationForestAnomalyDetector()
    rf.fit(dataset, "test")
    lr.fit(dataset, "test")
    iso.fit(dataset, "test")

    fraud_tx = next(row for row in dataset if row["isFraud"] == 1)

    assert shap_method_name(rf, lr, iso) == "SHAP TreeExplainer (Random Forest)"
    rf_shap = compute_shap_contributions(fraud_tx, fraud_model=rf)
    assert len(rf_shap) > 0
    assert all("feature" in item and "contribution" in item for item in rf_shap)

    untrained_rf = RandomForestFraudClassifier()
    assert shap_method_name(untrained_rf, lr, iso) == "SHAP LinearExplainer (Logistic Regression)"
    lr_shap = compute_shap_contributions(fraud_tx, fraud_model=untrained_rf, lr_model=lr)
    assert len(lr_shap) > 0


def test_graph_fraud_detection_detects_cycles_and_mule_hubs():
    # Create a circular money-laundering cycle A -> B -> C -> A and a mule hub
    history = [
        {"id": "t1", "nameOrig": "ACC_A", "nameDest": "ACC_B", "amount": 95000, "type": "TRANSFER", "risk_level": "High", "isFraud": 1},
        {"id": "t2", "nameOrig": "ACC_B", "nameDest": "ACC_C", "amount": 94000, "type": "TRANSFER", "risk_level": "High"},
        {"id": "t3", "nameOrig": "ACC_C", "nameDest": "ACC_A", "amount": 93000, "type": "TRANSFER", "risk_level": "Medium"},
        {"id": "t4", "nameOrig": "ACC_D", "nameDest": "ACC_B", "amount": 50000, "type": "TRANSFER", "risk_level": "Medium"},
        {"id": "t5", "nameOrig": "ACC_E", "nameDest": "ACC_B", "amount": 45000, "type": "TRANSFER", "risk_level": "Low"},
    ]
    tx = {"id": "t1", "nameOrig": "ACC_A", "nameDest": "ACC_B", "amount": 95000, "oldbalanceOrg": 95000, "newbalanceOrig": 0, "type": "TRANSFER"}

    signals = compute_graph_risk(tx, history)
    graph_context = create_graph_risk_context(history)
    assert graph_context.score(tx) == signals
    assert signals["cycle_detected"] is True
    assert signals["fan_in_degree"] >= 3
    assert signals["network_score"] > 0.5
    assert any("cycle" in p.lower() for p in signals["suspicious_patterns"])

    network = build_transaction_network(tx, history)
    assert network["metrics"]["cycle_detected"] is True
    assert network["metrics"]["connected_accounts"] >= 3


def test_graph_context_calculates_pagerank_once(monkeypatch):
    import backend.app.ml.graph_detector as graph_detector

    transactions = [
        {"id": "one", "nameOrig": "A", "nameDest": "B", "amount": 100},
        {"id": "two", "nameOrig": "B", "nameDest": "C", "amount": 200},
    ]
    calls = 0
    pagerank = graph_detector.nx.pagerank

    def count_pagerank(*args, **kwargs):
        nonlocal calls
        calls += 1
        return pagerank(*args, **kwargs)

    monkeypatch.setattr(graph_detector.nx, "pagerank", count_pagerank)
    graph_context = create_graph_risk_context(transactions)
    graph_context.score(transactions[0])
    graph_context.score(transactions[1])

    assert calls == 1


def test_report_uses_persisted_hybrid_scores(monkeypatch):
    import backend.app.ml.evaluator as evaluator

    class TrainedModel:
        is_trained = True

        def predict_fraud_probability(self, _transaction):
            return 60.0

        def predict_anomaly_score(self, _transaction):
            return 40.0

    def unexpected_rescore(*_args, **_kwargs):
        raise AssertionError("Persisted production score should be reused")

    monkeypatch.setattr(evaluator, "score", unexpected_rescore)
    rows = [
        {
            "id": "cached-score",
            "risk_score": 73,
            "anomaly_score": 40,
            "isFraud": 1,
        }
    ]

    scores = evaluator._score_dataset(
        rows,
        TrainedModel(),
        TrainedModel(),
        TrainedModel(),
    )

    assert scores["hybrid"][0] == [0.73]


def test_training_and_testing_pipeline_end_to_end(tmp_path, monkeypatch):
    from backend.app.ml import trainer

    monkeypatch.setattr(trainer, "MODELS_DIR", tmp_path)
    dataset = generate_synthetic_paysim_dataset(160, seed=99)

    train_res = train_models_pipeline(dataset, account_email="mltest@example.com", use_synthetic_fallback=False, persist=True)
    assert train_res["all_trained"] is True
    assert train_res["models"]["logistic_regression"]["trained"] is True
    assert train_res["models"]["random_forest"]["trained"] is True
    assert train_res["models"]["isolation_forest"]["trained"] is True

    loaded_if, loaded_rf, loaded_lr = trainer.load_account_models("mltest@example.com")
    assert loaded_if.is_trained and loaded_rf.is_trained and loaded_lr.is_trained

    test_res = run_testing_pipeline(dataset, test_size=0.25)
    assert test_res["status"] == "completed"
    assert test_res["evaluation_mode"] == "holdout_split"
    model_names = {m["name"] for m in test_res["models"]}
    assert {"Logistic Regression", "Random Forest", "Isolation Forest", "Rule-Based Detection", "Hybrid Approach"}.issubset(model_names)
    for model in test_res["models"]:
        assert "confusion_matrix" in model
        assert "roc_auc" in model

    eval_report = evaluate_models(dataset, loaded_if, loaded_rf, loaded_lr)
    assert eval_report["evaluation_mode"] == "diagnostic_in_sample"
    assert "Run Test Pipeline" in eval_report["benchmark_note"]
