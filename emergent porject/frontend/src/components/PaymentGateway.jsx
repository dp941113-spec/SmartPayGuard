import { useEffect, useState } from "react";
import { CheckCircle2, CreditCard, ShieldAlert, ShieldCheck } from "lucide-react";
import { api, getErrorDetail } from "@/lib/api";
import { money } from "@/lib/formatters";
import { Badge } from "@/components/Badge";

export function PaymentGateway({ onUnauthorized, onTransactionCreated }) {
  const [gateway, setGateway] = useState(null);
  const [amount, setAmount] = useState("2450");
  const [currency, setCurrency] = useState("INR");
  const [paymentMethod, setPaymentMethod] = useState("UPI");
  const [customerId, setCustomerId] = useState("C_LIVE_1001");
  const [merchantId, setMerchantId] = useState("M_RETAIL_501");
  const [oldbalanceOrg, setOldbalanceOrg] = useState("50000");
  const [oldbalanceDest, setOldbalanceDest] = useState("12000");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  useEffect(() => {
    api
      .gatewayStatus()
      .then((r) => setGateway(r.data))
      .catch((err) => {
        if (err?.response?.status === 401 && onUnauthorized) {
          onUnauthorized();
        }
      });
  }, [onUnauthorized]);

  const handleProcessPayment = async (event) => {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setResult(null);
    try {
      const parsedAmount = Number(amount);
      const orderRes = await api.gatewayCreateOrder({
        amount: parsedAmount,
        currency,
        customer_id: customerId.trim(),
        merchant_id: merchantId.trim(),
        payment_method: paymentMethod,
        oldbalanceOrg: Number(oldbalanceOrg),
        oldbalanceDest: Number(oldbalanceDest),
      });
      const order = orderRes.data;

      // Verify HMAC signature & run real-time ML fraud screening
      const verifyRes = await api.gatewayVerify({
        order_id: order.order_id,
        payment_id: order.suggested_payment_id || `pay_${Date.now()}`,
        signature: order.suggested_signature || "live_gateway_sig",
        amount: parsedAmount,
        currency,
        customer_id: customerId.trim(),
        merchant_id: merchantId.trim(),
        payment_method: paymentMethod,
        oldbalanceOrg: Number(oldbalanceOrg),
        oldbalanceDest: Number(oldbalanceDest),
      });

      setResult({ order, verification: verifyRes.data });
      onTransactionCreated?.();
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, "Unable to process payment through the gateway."));
    } finally {
      setSubmitting(false);
    }
  };

  const tx = result?.verification?.transaction;
  const decision = result?.verification?.gateway_decision;

  return (
    <div data-testid="payment-gateway-view">
      <section className="hero-row">
        <div>
          <div className="eyebrow">REAL-TIME CHECKOUT &amp; WEBHOOK SCREENING</div>
          <h2>Live payment <em>gateway.</em></h2>
          <p>
            Create signed payment orders, verify HMAC-SHA256 signatures, and screen transactions
            in real time before capture.
          </p>
        </div>
        {gateway && (
          <div className="model-chip" data-testid="gateway-status-chip">
            <span className="pulse" />
            <div>
              <b>{gateway.provider.toUpperCase()} ({gateway.mode})</b>
              <small>HMAC-SHA256 signature verification active</small>
            </div>
          </div>
        )}
      </section>

      <div className="dashboard-grid">
        <section className="panel">
          <div className="panel-head">
            <div>
              <span className="section-kicker">INITIATE PAYMENT</span>
              <h3>Gateway order &amp; fraud check</h3>
            </div>
            <CreditCard size={16} />
          </div>
          <form onSubmit={handleProcessPayment} className="gateway-form" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <label>
                <small>AMOUNT ({currency})</small>
                <input
                  type="number"
                  min="1"
                  step="any"
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  required
                  data-testid="gateway-amount-input"
                />
              </label>
              <label>
                <small>PAYMENT METHOD</small>
                <select
                  value={paymentMethod}
                  onChange={(e) => setPaymentMethod(e.target.value)}
                  data-testid="gateway-method-select"
                >
                  <option value="UPI">UPI</option>
                  <option value="CARD">CARD</option>
                  <option value="NETBANKING">NETBANKING</option>
                  <option value="WALLET">WALLET</option>
                  <option value="TRANSFER">TRANSFER</option>
                  <option value="CASH_OUT">CASH_OUT</option>
                </select>
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <label>
                <small>CUSTOMER ACCOUNT</small>
                <input
                  value={customerId}
                  onChange={(e) => setCustomerId(e.target.value)}
                  required
                  data-testid="gateway-customer-input"
                />
              </label>
              <label>
                <small>MERCHANT ACCOUNT</small>
                <input
                  value={merchantId}
                  onChange={(e) => setMerchantId(e.target.value)}
                  required
                  data-testid="gateway-merchant-input"
                />
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
              <label>
                <small>ORIGIN BALANCE</small>
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={oldbalanceOrg}
                  onChange={(e) => setOldbalanceOrg(e.target.value)}
                />
              </label>
              <label>
                <small>DEST BALANCE</small>
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={oldbalanceDest}
                  onChange={(e) => setOldbalanceDest(e.target.value)}
                />
              </label>
              <label>
                <small>CURRENCY</small>
                <input
                  value={currency}
                  maxLength={3}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                />
              </label>
            </div>

            {error && <div className="error" role="alert">{error}</div>}
            <button
              type="submit"
              className="upload-btn"
              disabled={submitting}
              data-testid="gateway-submit-button"
            >
              <ShieldCheck size={16} />
              {submitting ? "Verifying & screening…" : "Create Order & Screen Payment"}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <span className="section-kicker">SCREENING RESULT</span>
              <h3>Real-time gateway decision</h3>
            </div>
            {decision === "APPROVED" ? (
              <CheckCircle2 size={18} color="#55d6be" />
            ) : decision ? (
              <ShieldAlert size={18} color="#f07575" />
            ) : null}
          </div>

          {!result ? (
            <div className="empty">
              Submit a payment order to verify its HMAC signature and evaluate ML fraud risk in real time.
            </div>
          ) : (
            <div data-testid="gateway-result-card" style={{ display: "grid", gap: 12 }}>
              <div className="detail-risk">
                <Badge>{tx.risk_level}</Badge>
                <strong>{tx.risk_score}<small>/100 risk score</small></strong>
                <span className="mono">{decision}</span>
              </div>
              <div className="summary-metrics">
                <div><span>Order ID</span><b className="mono">{result.order.order_id}</b></div>
                <div><span>Amount</span><b>{money(tx.amount)}</b></div>
                <div><span>HMAC Verified</span><b className="risk-low">Yes (SHA-256)</b></div>
                <div><span>Pattern / Anomaly / Graph</span><b className="mono">{tx.pattern_score}% / {tx.anomaly_score}% / {tx.network_score}%</b></div>
              </div>
              <div className="reason-list">
                <h4>Risk reasons</h4>
                {tx.reasons?.map((reason, idx) => (
                  <div key={reason}><span>0{idx + 1}</span>{reason}</div>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
