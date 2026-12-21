import { useCallback, useEffect, useState } from "react";
import { Activity, Cpu, FlaskConical, RefreshCw } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, clearApiCache, getErrorDetail } from "@/lib/api";
import { money } from "@/lib/formatters";
import { Stat } from "@/components/Stat";
import { ExportActions } from "@/components/ExportActions";

export function ReportsMonitoring({ onUnauthorized, onExport, exporting, exportError }) {
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [training, setTraining] = useState(false);
  const [testing, setTesting] = useState(false);
  const [pipelineStatus, setPipelineStatus] = useState("");
  const [testResult, setTestResult] = useState(null);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api
      .reportsMonitoring()
      .then((r) => setReport(r.data))
      .catch((err) => {
        if (err?.response?.status === 401 && onUnauthorized) {
          onUnauthorized();
          return;
        }
        const fallback = ["ECONNABORTED", "ETIMEDOUT"].includes(err?.code)
          ? "Model monitoring request timed out. Check the API connection and retry."
          : "Unable to load model monitoring metrics.";
        setError(getErrorDetail(err, fallback));
      })
      .finally(() => setLoading(false));
  }, [onUnauthorized]);

  useEffect(() => {
    load();
  }, [load]);

  const handleTrainModels = async () => {
    setTraining(true);
    setPipelineStatus("");
    try {
      const res = await api.mlTrain({ use_synthetic_fallback: true });
      const models = res.data.models || {};
      const trainedList = Object.values(models)
        .filter((m) => m.trained)
        .map((m) => m.algorithm);
      setPipelineStatus(
        trainedList.length
          ? `Trained & persisted: ${trainedList.join(", ")}.`
          : "Training completed with insufficient samples.",
      );
      load();
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setPipelineStatus(getErrorDetail(err, "Model training failed."));
    } finally {
      setTraining(false);
    }
  };

  const handleRunTestingPipeline = async () => {
    setTesting(true);
    setPipelineStatus("");
    try {
      const res = await api.mlTest({ use_synthetic_fallback: true, test_size: 0.25 });
      setTestResult(res.data);
      setPipelineStatus(
        res.data.status === "completed"
          ? `Holdout test pipeline completed on ${res.data.test_samples} test rows (${res.data.cv_folds}-fold CV).`
          : res.data.message || "Testing pipeline completed.",
      );
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setPipelineStatus(getErrorDetail(err, "Model testing pipeline failed."));
    } finally {
      setTesting(false);
    }
  };

  const refresh = () => {
    clearApiCache();
    load();
  };

  if (loading) {
    return <div className="empty" data-testid="reports-loading">Loading model evaluation &amp; monitoring…</div>;
  }

  if (error) {
    return (
      <div className="empty error-state" data-testid="reports-error">
        <p>{error}</p>
        <button className="text-btn" data-testid="reports-retry-button" onClick={load}>
          Retry loading
        </button>
      </div>
    );
  }

  const {
    summary,
    models = [],
    recent_activity = [],
    benchmark_note: benchmarkNote,
  } = report;
  const visibleModels = models;
  const activeModel = visibleModels.find((m) => m.active) || visibleModels[visibleModels.length - 1];
  const labeledTransactions = summary.labeled_transactions ?? 0;
  const labeledFraud = summary.labeled_fraud ?? 0;
  const comparisonAvailable = labeledFraud > 0 && labeledTransactions > labeledFraud;
  const unavailableMessage = labeledTransactions === 0
    ? "Statement transactions do not include verified fraud labels. Upload a CSV with an isFraud column containing both 0 (non-fraud) and 1 (fraud) labels."
    : labeledFraud === 0
      ? "No positive fraud labels are available. Add verified fraud (1) and non-fraud (0) labels to compare these metrics."
      : "No verified non-fraud labels are available. Add both fraud (1) and non-fraud (0) labels to compare these metrics.";
  const displayMetric = (value) => comparisonAvailable ? `${value}%` : "—";
  const hasTransactions = (summary.total_transactions ?? 0) > 0;
  const chartData = visibleModels.map((m) => (
    comparisonAvailable
      ? {
          name: m.name.replace(" Detection", "").replace(" Approach", ""),
          Precision: m.precision,
          Recall: m.recall,
          "F1-Score": m.f1_score,
          "PR-AUC": m.pr_auc,
        }
      : {
          name: m.name.replace(" Detection", "").replace(" Approach", ""),
          "Avg Score (%)": m.avg_score ?? 0,
          "Flagged Rate (%)": m.flagged_rate ?? 0,
        }
  ));

  return (
    <div data-testid="reports-monitoring-view">
      <section className="hero-row">
        <div>
          <div className="eyebrow">MODULE 11 / REPORTS &amp; MODEL MONITORING</div>
          <h2>Evaluation &amp; <em>monitoring.</em></h2>
          <p>Compare detection models, inspect operational latency, and review transaction summaries.</p>
        </div>
        <div className="report-actions">
          <button
            className="upload-btn"
            data-testid="train-models-button"
            onClick={handleTrainModels}
            disabled={training}
          >
            <Cpu size={15} /> {training ? "Training…" : "Train ML Models"}
          </button>
          <button
            className="upload-btn"
            data-testid="test-pipeline-button"
            onClick={handleRunTestingPipeline}
            disabled={testing}
          >
            <FlaskConical size={15} /> {testing ? "Testing…" : "Run Test Pipeline"}
          </button>
          <button className="upload-btn" data-testid="refresh-reports-button" onClick={refresh}>
            <RefreshCw size={15} /> Refresh metrics
          </button>
          <ExportActions onExport={onExport} exporting={exporting} testIdPrefix="reports-export" />
        </div>
        {pipelineStatus && <div className="upload-status" data-testid="pipeline-status">{pipelineStatus}</div>}
        {exportError && <div className="error" role="alert">{exportError}</div>}
      </section>

      <div className="stats-grid">
        <Stat
          label="Flagged transactions"
          value={summary.flagged_transactions.toLocaleString()}
          detail={`${money(summary.flagged_volume)} total flagged volume`}
          accent="danger"
        />
        <Stat
          label="Hybrid F1-score"
          value={displayMetric(activeModel?.f1_score ?? 0)}
          detail={comparisonAvailable
            ? `PR-AUC ${activeModel?.pr_auc ?? 0}% · FPR ${activeModel?.false_positive_rate ?? 0}%`
            : "Requires labeled fraud and non-fraud transactions"}
          accent="success"
        />
        <Stat
          label="Prediction latency"
          value={`${activeModel?.latency_ms ?? 0} ms`}
          detail="Average per transaction"
        />
        <Stat
          label="Labeled fraud cases"
          value={labeledFraud.toLocaleString()}
          detail={`${labeledTransactions.toLocaleString()} labeled of ${summary.total_transactions.toLocaleString()} screened`}
          accent="warning"
        />
      </div>

      <div className="dashboard-grid">
        <section className="panel chart-panel">
          <div className="panel-head">
            <div>
              <span className="section-kicker">MODEL PERFORMANCE COMPARISON</span>
              <h3>{comparisonAvailable ? "Precision, Recall, F1 & PR-AUC (%)" : "Model Signal & Flagging Comparison (%)"}</h3>
            </div>
          </div>
          {comparisonAvailable ? (
            <div className="metrics-chart" data-testid="metrics-chart">
              <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={340}>
                <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 24, bottom: 8, left: 8 }}>
                  <CartesianGrid stroke="#203043" horizontal={false} />
                  <XAxis type="number" stroke="#738398" tickLine={false} axisLine={false} domain={[0, 100]} />
                  <YAxis type="category" dataKey="name" width={175} stroke="#738398" tickLine={false} axisLine={false} fontSize={11} />
                  <Tooltip contentStyle={{ background: "#111b29", border: "1px solid #2b3d52", color: "#fff" }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="Precision" fill="#55d6be" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="Recall" fill="#79a8ff" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="F1-Score" fill="#f0ae61" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="PR-AUC" fill="#f07575" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : hasTransactions ? (
            <div className="metrics-chart" data-testid="metrics-chart">
              <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={340}>
                <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 24, bottom: 8, left: 8 }}>
                  <CartesianGrid stroke="#203043" horizontal={false} />
                  <XAxis type="number" stroke="#738398" tickLine={false} axisLine={false} domain={[0, 100]} />
                  <YAxis type="category" dataKey="name" width={175} stroke="#738398" tickLine={false} axisLine={false} fontSize={11} />
                  <Tooltip contentStyle={{ background: "#111b29", border: "1px solid #2b3d52", color: "#fff" }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="Avg Score (%)" fill="#55d6be" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="Flagged Rate (%)" fill="#f0ae61" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
              <p className="benchmark-note" style={{ marginTop: 8 }}>{unavailableMessage}</p>
            </div>
          ) : (
            <div className="metrics-chart-empty" data-testid="metrics-chart-unavailable" role="status">
              <b>Performance comparison unavailable</b>
              <span>{unavailableMessage}</span>
            </div>
          )}
        </section>

        <section className="panel risk-panel">
          <div className="panel-head">
            <div>
              <span className="section-kicker">INVESTIGATION SUMMARY</span>
              <h3>Review &amp; volume posture</h3>
            </div>
            <Activity size={16} />
          </div>
          <div className="summary-metrics">
            <div><span>Total screened volume</span><b>{money(summary.total_volume)}</b></div>
            <div><span>Pending review</span><b>{summary.review_counts?.Pending ?? 0}</b></div>
            <div><span>Approved</span><b className="risk-low">{summary.review_counts?.Approved ?? 0}</b></div>
            <div><span>Blocked</span><b className="risk-critical">{summary.review_counts?.Blocked ?? 0}</b></div>
            <div><span>Data quality</span><b>{summary.data_quality}%</b></div>
          </div>
        </section>
      </div>

      <section className="panel table-panel" style={{ marginBottom: 17 }}>
        <div className="panel-head">
          <div>
            <span className="section-kicker">EVALUATION METRICS</span>
            <h3>Model benchmark comparison</h3>
          </div>
        </div>
        {benchmarkNote && <p className="benchmark-note">{benchmarkNote}</p>}
        <div className="table-wrap">
          <table data-testid="model-comparison-table">
            <thead>
              <tr>
                <th>Model</th>
                <th>Accuracy</th>
                <th>Precision</th>
                <th>Recall</th>
                <th>F1-Score</th>
                <th>PR-AUC</th>
                <th>FPR</th>
                <th>Latency</th>
                <th>Flagged</th>
              </tr>
            </thead>
            <tbody>
              {visibleModels.map((m) => (
                <tr key={m.name} data-testid={`model-row-${m.name.toLowerCase().replaceAll(" ", "-")}`}>
                  <td>
                    <strong className="mono">
                      {m.name} {m.active && <span className="active-model-tag">ACTIVE</span>}
                    </strong>
                    <small>
                      {m.name === "Pattern Score Baseline"
                        ? "Existing heuristic pattern score"
                        : m.name === "Hybrid Approach"
                          ? "Combined transaction risk signals"
                          : m.purpose}
                    </small>
                  </td>
                  <td className="mono">{displayMetric(m.accuracy)}</td>
                  <td className="mono">{displayMetric(m.precision)}</td>
                  <td className="mono">{displayMetric(m.recall)}</td>
                  <td className="mono">{displayMetric(m.f1_score)}</td>
                  <td className="mono">{displayMetric(m.pr_auc)}</td>
                  <td className="mono">{displayMetric(m.false_positive_rate)}</td>
                  <td className="mono">{m.latency_ms} ms</td>
                  <td className="mono">{m.flagged_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {testResult?.status === "completed" && (
        <section className="panel table-panel" style={{ marginBottom: 17 }} data-testid="holdout-test-results">
          <div className="panel-head">
            <div>
              <span className="section-kicker">ML TESTING PIPELINE ({testResult.dataset_source?.toUpperCase()})</span>
              <h3>Holdout split ({testResult.train_samples} train / {testResult.test_samples} test)</h3>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Accuracy</th>
                  <th>Precision</th>
                  <th>Recall</th>
                  <th>F1-Score</th>
                  <th>ROC-AUC</th>
                  <th>PR-AUC</th>
                  <th>CV F1</th>
                  <th>Confusion (TP/FP/TN/FN)</th>
                </tr>
              </thead>
              <tbody>
                {testResult.models?.map((m) => (
                  <tr key={`test-${m.name}`}>
                    <td><strong className="mono">{m.name}</strong></td>
                    <td className="mono">{m.accuracy}%</td>
                    <td className="mono">{m.precision}%</td>
                    <td className="mono">{m.recall}%</td>
                    <td className="mono">{m.f1_score}%</td>
                    <td className="mono">{m.roc_auc}%</td>
                    <td className="mono">{m.pr_auc}%</td>
                    <td className="mono">{m.cv_f1_mean !== null && m.cv_f1_mean !== undefined ? `${m.cv_f1_mean}%` : "—"}</td>
                    <td className="mono">
                      {m.confusion_matrix ? `${m.confusion_matrix.tp}/${m.confusion_matrix.fp}/${m.confusion_matrix.tn}/${m.confusion_matrix.fn}` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="panel">
        <div className="panel-head">
          <div>
            <span className="section-kicker">PREDICTION &amp; AUDIT LOG</span>
            <h3>Recent system activity</h3>
          </div>
        </div>
        {recent_activity.length ? (
          <div className="activity-list" data-testid="recent-activity-list">
            {recent_activity.map((entry) => (
              <div className="activity-item" key={entry.id}>
                <span className="mono activity-action">{entry.action}</span>
                <span className="activity-detail">{entry.detail}</span>
                <small className="mono">{new Date(entry.created_at).toLocaleString()}</small>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">No recent prediction or review activity recorded yet.</div>
        )}
      </section>
    </div>
  );
}
