import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export function ShapChart({ contributions = [], method }) {
  if (!contributions.length) return null;

  return (
    <div className="explain-panel shap-chart" data-testid="shap-chart-panel">
      <div className="explain-head">
        <div>
          <span className="section-kicker">EXPLAINABLE AI / {method ? method.toUpperCase() : "SHAP"}</span>
          <h4>Feature-level risk contributions</h4>
        </div>
        <span className="shap-legend">
          <i className="pos" /> Increases risk
          <i className="neg" /> Reduces risk
        </span>
      </div>
      <ResponsiveContainer width="100%" height={185}>
        <BarChart data={contributions} layout="vertical" margin={{ top: 4, right: 16, left: 6, bottom: 4 }}>
          <XAxis
            type="number"
            stroke="#738398"
            tick={{ fill: "#b9c8d6", fontSize: 10 }}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            type="category"
            dataKey="feature"
            width={145}
            stroke="#9fb0c2"
            tick={{ fill: "#edf4f8", fontSize: 11, fontWeight: 600 }}
            tickLine={false}
            axisLine={false}
          />
          <Tooltip
            contentStyle={{ background: "#111b29", border: "1px solid #2b3d52", color: "#fff", fontSize: 11 }}
            labelStyle={{ color: "#edf4f8" }}
            itemStyle={{ color: "#edf4f8" }}
            formatter={(val, _name, props) => [`${val > 0 ? "+" : ""}${val} pts (${props.payload.value})`, "SHAP impact"]}
          />
          <ReferenceLine x={0} stroke="#364b61" />
          <Bar dataKey="contribution" radius={[3, 3, 3, 3]}>
            {contributions.map((entry) => (
              <Cell key={entry.feature} fill={entry.contribution >= 0 ? "#f07575" : "#55d6be"} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
