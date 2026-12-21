import { useMemo } from "react";
import { ChevronRight, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { riskClass } from "@/lib/formatters";
import { Stat } from "@/components/Stat";
import { TransactionTable } from "@/components/TransactionTable";

function getTimeGreeting(hour = new Date().getHours()) {
  if (hour >= 5 && hour < 12) return "Good morning";
  if (hour >= 12 && hour < 17) return "Good afternoon";
  if (hour >= 17 && hour < 21) return "Good evening";
  return "Good night";
}

export function Dashboard({ data, health, userName = "operations", onSelect, onNavigate, refreshKey = 0 }) {
  const trendData = useMemo(() => (data.trend || []).slice(-60), [data.trend]);
  const riskLevels = useMemo(() => Object.entries(data.counts), [data.counts]);
  const greeting = getTimeGreeting();
  const statusLabel =
    health?.database === "connected" ? "MongoDB connected" : "Engine online";
  const groqLabel = health?.groq_configured ? `Groq ${health.groq_model || "AI"} ready` : "Groq key pending";
  const quality = data.data_quality ?? 100;
  const qualityDetail = quality === 100 ? "No missing fields detected" : "Records with complete fields";

  return (
    <>
      <section className="hero-row">
        <div>
          <div className="eyebrow">LIVE RISK MONITORING / MONGODB + GROQ AI</div>
          <h2>{greeting}, <em>{userName}.</em></h2>
          <p>Here’s the current pulse across your payment network.</p>
        </div>
        <div className="engine-status" data-testid="engine-status">
          <span className="pulse" /> {statusLabel} <small>{groqLabel}</small>
        </div>
      </section>
      <div className="stats-grid">
        <Stat label="Transactions screened" value={data.total.toLocaleString()} detail="Across the active window" />
        <Stat
          label="Fraud rate"
          value={`${data.fraud_rate}%`}
          detail="Labeled positive transactions"
          accent="warning"
          actionLabel="View fraud transactions"
          onAction={() => onNavigate?.("fraud")}
        />
        <Stat
          label="Needs review"
          value={data.pending}
          detail={`${data.high_risk} high-risk signals`}
          accent="danger"
          actionLabel="Review pending"
          onAction={() => onNavigate?.("needs-review")}
        />
        <Stat label="Data quality" value={`${quality}%`} detail={qualityDetail} accent="success" />
      </div>
      <div className="dashboard-grid">
        <section className="panel chart-panel">
          <div className="panel-head">
            <div><span className="section-kicker">SIGNAL VOLUME</span><h3>Transactions over time</h3></div>
            <span className="chart-legend"><i />Screened</span>
          </div>
          <ResponsiveContainer width="100%" height={245}>
            <AreaChart data={trendData}>
              <defs>
                <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#55d6be" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="#55d6be" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#203043" vertical={false} />
              <XAxis dataKey="label" stroke="#738398" tickLine={false} axisLine={false} />
              <YAxis stroke="#738398" tickLine={false} axisLine={false} />
              <Tooltip contentStyle={{ background: "#111b29", border: "1px solid #2b3d52", color: "#fff" }} />
              <Area type="monotone" dataKey="value" stroke="#55d6be" fill="url(#fill)" strokeWidth={3} />
            </AreaChart>
          </ResponsiveContainer>
        </section>
        <section className="panel risk-panel">
          <div className="panel-head">
            <div><span className="section-kicker">RISK DISTRIBUTION</span><h3>Current posture</h3></div>
            <SlidersHorizontal size={16} />
          </div>
          <div className="risk-bars">
            {riskLevels.map(([key, val]) => (
              <div className={`risk-line ${riskClass(key)}`} key={key}>
                <div><span>{key}</span><b>{val}</b></div>
                <div className="bar-track">
                  <div
                    className={`bar-fill ${riskClass(key)}`}
                    style={{ width: `${data.total ? Math.max(5, (val / data.total) * 100) : 0}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
          <div className="posture-note">
            <ShieldCheck size={18} />
            <span><b>{data.high_risk} signals</b> are ready for analyst review.</span>
          </div>
        </section>
      </div>
      <section className="panel table-panel">
        <div className="panel-head">
          <div><span className="section-kicker">PRIORITY QUEUE</span><h3>Highest risk transactions</h3></div>
          <button className="text-btn" data-testid="view-all-transactions" onClick={() => onSelect("transactions")}>
            View all <ChevronRight size={15} />
          </button>
        </div>
        <TransactionTable compact onSelect={onSelect} refreshKey={refreshKey} />
      </section>
    </>
  );
}
