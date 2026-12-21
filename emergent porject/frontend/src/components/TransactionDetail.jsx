import { useEffect, useState } from "react";
import { Download, Sparkles, X } from "lucide-react";
import { api, getErrorDetail } from "@/lib/api";
import { formatDateTime, money } from "@/lib/formatters";
import { Badge } from "@/components/Badge";
import { ShapChart } from "@/components/ShapChart";
import { NetworkGraph } from "@/components/NetworkGraph";

export function TransactionDetail({ id, onClose, onUnauthorized, onReviewUpdated }) {
  const [row, setRow] = useState(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    setRow(null);
    api
      .transactionDetail(id)
      .then((r) => {
        setRow(r.data);
        setNote(r.data.analyst_note || "");
      })
      .catch((err) => {
        if (err?.response?.status === 401 && onUnauthorized) {
          onUnauthorized();
          return;
        }
        setError(getErrorDetail(err, "Unable to load transaction detail."));
      });
  }, [id, onUnauthorized]);

  if (error && !row) {
    return (
      <div className="drawer-backdrop" onClick={onClose}>
        <aside className="drawer" onClick={(e) => e.stopPropagation()}>
          <button className="icon-btn close" data-testid="close-detail-button" onClick={onClose}><X /></button>
          <div className="empty error-state">{error}</div>
        </aside>
      </div>
    );
  }
  if (!row) {
    return (
      <div className="drawer-backdrop" onClick={onClose}>
        <aside className="drawer" onClick={(e) => e.stopPropagation()}>
          <button className="icon-btn close" data-testid="close-detail-button" onClick={onClose}><X /></button>
          <div className="empty">Loading investigation…</div>
        </aside>
      </div>
    );
  }

  const update = async (status) => {
    setSaving(true);
    setError("");
    try {
      const response = await api.reviewTransaction(id, { status, note });
      setRow((prev) => ({
        ...response.data,
        network_graph: response.data.network_graph || prev?.network_graph,
        shap_contributions: response.data.shap_contributions || prev?.shap_contributions,
        triggered_rules: response.data.triggered_rules || prev?.triggered_rules,
      }));
      onReviewUpdated?.();
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, "Unable to save review decision."));
    } finally {
      setSaving(false);
    }
  };

  const runAiAnalysis = async () => {
    setAnalyzing(true);
    setError("");
    try {
      const response = await api.aiAnalysis(id);
      setRow((prev) => ({
        ...response.data,
        network_graph: response.data.network_graph || prev?.network_graph,
        shap_contributions: response.data.shap_contributions || prev?.shap_contributions,
        triggered_rules: response.data.triggered_rules || prev?.triggered_rules,
      }));
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, "Groq AI analysis could not be completed."));
    } finally {
      setAnalyzing(false);
    }
  };

  const downloadPdf = async () => {
    setExportingPdf(true);
    setError("");
    try {
      const response = await api.exportTransactionPdf(id);
      const blob = response.data instanceof Blob
        ? response.data
        : new Blob([response.data], { type: "application/pdf" });
      const url = window.URL.createObjectURL(blob);
      const disposition = response.headers?.["content-disposition"];
      const headerFilename = typeof disposition === "string"
        ? disposition.match(/filename="?([^";]+)"?/i)?.[1]
        : null;
      const link = document.createElement("a");
      link.href = url;
      link.download = headerFilename || `transaction-${id.slice(0, 8)}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, "Unable to download transaction PDF."));
    } finally {
      setExportingPdf(false);
    }
  };

  const analysis = row.ai_analysis;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <button className="icon-btn close" data-testid="close-detail-button" onClick={onClose}><X /></button>
        <span className="section-kicker">INVESTIGATION / {row.id.slice(0, 8).toUpperCase()}</span>
        <div className="detail-title-row">
          <h2>Transaction detail</h2>
          <button
            type="button"
            className="detail-pdf-btn"
            data-testid="download-transaction-pdf-button"
            disabled={exportingPdf}
            onClick={downloadPdf}
          >
            <Download size={14} />
            {exportingPdf ? "Generating…" : "Download PDF"}
          </button>
        </div>
        <div className="detail-risk">
          <Badge>{row.risk_level}</Badge>
          <strong>{row.risk_score}<small>/100 risk score</small></strong>
          <span>{row.confidence}% confidence</span>
        </div>
        <div className="reason-list">
          <h4>Why this was flagged</h4>
          {row.reasons.map((x, i) => <div key={x}><span>0{i + 1}</span>{x}</div>)}
        </div>
        <div className="signal-grid">
          <div><small>PATTERN HEURISTIC</small><b>{row.pattern_score}%</b></div>
          <div><small>ANOMALY SIGNAL</small><b>{row.anomaly_score}%</b></div>
          <div><small>NETWORK SIGNAL</small><b>{row.network_score}%</b></div>
        </div>
        <div className="detail-fields" data-testid="detail-fields-grid">
          <div><small>AMOUNT</small><b>{money(row.amount)}</b></div>
          <div><small>METHOD</small><b>{row.type}</b></div>
          <div data-testid="detail-recorded-at">
            <small>RECORDED AT</small>
            <b>{formatDateTime(row.recorded_at)}</b>
          </div>
          <div><small>DATASET STEP</small><b>Step {row.step ?? "—"}</b></div>
          <div><small>REVIEW STATUS</small><b>{row.review_status}</b></div>
          <div><small>ORIGIN ACCOUNT</small><b>{row.nameOrig}</b></div>
          <div>
            <small>ORIGIN BALANCE</small>
            <b>{money(row.oldbalanceOrg)} → {money(row.newbalanceOrig)}</b>
          </div>
          <div><small>DESTINATION ACCOUNT</small><b>{row.nameDest}</b></div>
        </div>

        <ShapChart contributions={row.shap_contributions} method={row.shap_method} />

        {row.triggered_rules?.length > 0 && (
          <div className="explain-panel" data-testid="triggered-rules-panel">
            <div className="explain-head">
              <div>
                <span className="section-kicker">RULE ENGINE</span>
                <h4>Rule-based checks</h4>
              </div>
            </div>
            <div className="rules-list">
              {row.triggered_rules.map((rule) => (
                <div className="rule-item" key={rule.id}>
                  <span className={`rule-pill ${rule.triggered ? "fired" : "clear"}`}>
                    {rule.id} · {rule.triggered ? "TRIGGERED" : "CLEAR"}
                  </span>
                  <div>
                    <b>{rule.name}</b>
                    <small>{rule.detail}</small>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <NetworkGraph graph={row.network_graph} />

        <div className="ai-panel" data-testid="ai-analysis-panel">
          <div className="ai-panel-head">
            <div>
              <span className="section-kicker">GROQ FRAUD COPILOT</span>
              <h4>AI investigation brief</h4>
            </div>
            <button
              type="button"
              className="ai-btn"
              data-testid="ai-analyze-button"
              disabled={analyzing}
              onClick={runAiAnalysis}
            >
              <Sparkles size={14} />
              {analyzing ? "Analyzing…" : analysis ? "Refresh AI" : "Analyze with Groq"}
            </button>
          </div>
          {analysis ? (
            <div className="ai-body">
              <div className="ai-meta">
                <span>Recommendation: <b>{analysis.recommendation}</b></span>
                <small>{analysis.model}</small>
              </div>
              <p>{analysis.summary}</p>
              {analysis.key_indicators?.length > 0 && (
                <ul>
                  {analysis.key_indicators.map((item) => <li key={item}>{item}</li>)}
                </ul>
              )}
              {analysis.next_steps?.length > 0 && (
                <div className="ai-next-steps" data-testid="ai-next-steps">
                  <h5>Recommended steps if you suspect fraud</h5>
                  <ol>
                    {analysis.next_steps.map((step, index) => <li key={`${index}-${step}`}>{step}</li>)}
                  </ol>
                </div>
              )}
              {analysis.reporting_resources?.length > 0 && (
                <div className="ai-reporting-resources" data-testid="ai-reporting-resources">
                  <h5>Report cyber fraud in India</h5>
                  {analysis.reporting_resources.map((resource) => (
                    <p key={resource.href}>
                      <b>{resource.label}:</b>{" "}
                      <a
                        href={resource.href}
                        target={resource.href.startsWith("https://") ? "_blank" : undefined}
                        rel={resource.href.startsWith("https://") ? "noreferrer" : undefined}
                      >
                        {resource.text}
                      </a>
                    </p>
                  ))}
                  <small>Use official bank channels. Never share your OTP, PIN, or password.</small>
                </div>
              )}
            </div>
          ) : (
            <p className="ai-placeholder">Run Groq AI to generate an investigator brief and recommendation.</p>
          )}
        </div>
        {error && <div className="error" role="alert" style={{ marginBottom: 12 }}>{error}</div>}
        <label className="note-label">
          ANALYST NOTE
          <textarea
            data-testid="analyst-note-input"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Add investigation context…"
          />
        </label>
        <div className="review-actions">
          <button data-testid="approve-transaction-button" disabled={saving} onClick={() => update("Approved")}>
            Approve
          </button>
          <button data-testid="block-transaction-button" className="danger-btn" disabled={saving} onClick={() => update("Blocked")}>
            Block
          </button>
        </div>
      </aside>
    </div>
  );
}
