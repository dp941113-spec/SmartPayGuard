import { money } from "@/lib/formatters";

export function NetworkGraph({ graph }) {
  if (!graph?.nodes?.length) return null;

  const { nodes, edges = [], metrics = {} } = graph;
  const width = 440;
  const height = 190;
  const cx = width / 2;
  const cy = height / 2;

  const positioned = {};
  const peers = nodes.filter((n) => n.role === "peer");
  nodes.forEach((node) => {
    if (node.role === "origin") {
      positioned[node.id] = { ...node, x: 90, y: cy };
    } else if (node.role === "destination") {
      positioned[node.id] = { ...node, x: width - 90, y: cy };
    }
  });
  peers.forEach((peer, index) => {
    const angle = ((index + 1) / (peers.length + 1)) * Math.PI - Math.PI / 2;
    positioned[peer.id] = {
      ...peer,
      x: cx + Math.sin(angle) * 95,
      y: index % 2 === 0 ? 36 : height - 36,
    };
  });

  return (
    <div className="explain-panel" data-testid="network-graph-panel">
      <div className="explain-head">
        <div>
          <span className="section-kicker">MODULE 7 / ACCOUNT NETWORK</span>
          <h4>Transaction relationship graph</h4>
        </div>
        <div className="network-stats mono">
          <span>{metrics.connected_accounts ?? nodes.length} accounts</span>
          <span>{metrics.related_transactions ?? edges.length} links</span>
          {metrics.cycle_detected && <span className="risk-critical">CYCLE DETECTED</span>}
          {typeof metrics.network_risk_score === "number" && (
            <span>Net risk {metrics.network_risk_score}%</span>
          )}
        </div>
      </div>
      <svg className="network-svg" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Transaction network graph">
        <defs>
          <marker id="arrow-active" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
            <polygon points="0 0, 7 3.5, 0 7" fill="#f07575" />
          </marker>
          <marker id="arrow-muted" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
            <polygon points="0 0, 7 3.5, 0 7" fill="#55d6be" />
          </marker>
        </defs>
        {edges.map((edge) => {
          const src = positioned[edge.source];
          const dst = positioned[edge.target];
          if (!src || !dst) return null;
          const dx = dst.x - src.x;
          const dy = dst.y - src.y;
          const len = Math.hypot(dx, dy) || 1;
          const x1 = src.x + (dx / len) * 20;
          const y1 = src.y + (dy / len) * 20;
          const x2 = dst.x - (dx / len) * 22;
          const y2 = dst.y - (dy / len) * 22;
          return (
            <g key={edge.id}>
              <line
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke={edge.is_current ? "#f07575" : "#446582"}
                strokeWidth={edge.is_current ? 2.4 : 1.3}
                strokeDasharray={edge.is_current ? undefined : "4 3"}
                markerEnd={edge.is_current ? "url(#arrow-active)" : "url(#arrow-muted)"}
              />
              {edge.is_current && (
                <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 8} textAnchor="middle" className="edge-label">
                  {edge.type} · {money(edge.amount)}
                </text>
              )}
            </g>
          );
        })}
        {Object.values(positioned).map((node) => {
          const fill =
            node.role === "origin"
              ? "#193c47"
              : node.role === "destination"
                ? "#332230"
                : "#1b2938";
          const stroke = node.is_high_risk ? "#f07575" : "#55d6be";
          return (
            <g key={node.id} transform={`translate(${node.x}, ${node.y})`}>
              <circle r={18} fill={fill} stroke={stroke} strokeWidth={2} />
              <text y={3} textAnchor="middle" className="node-role">
                {node.role === "origin" ? "ORIG" : node.role === "destination" ? "DEST" : "PEER"}
              </text>
              <text y={31} textAnchor="middle" className="node-label">
                {node.label}
              </text>
            </g>
          );
        })}
      </svg>
      {metrics.suspicious_patterns?.length > 0 && (
        <div className="benchmark-note" style={{ marginTop: 8 }}>
          Graph signals: {metrics.suspicious_patterns.join(" · ")}
        </div>
      )}
    </div>
  );
}
