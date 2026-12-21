export function Stat({ label, value, detail, accent, actionLabel, onAction }) {
  return (
    <div
      className={`stat ${accent || ""}`}
      data-testid={`stat-${label.toLowerCase().replaceAll(" ", "-")}`}
    >
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-detail">{detail}</div>
      {actionLabel && onAction && (
        <button
          type="button"
          className="stat-action"
          data-testid={`stat-action-${label.toLowerCase().replaceAll(" ", "-")}`}
          onClick={onAction}
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}
