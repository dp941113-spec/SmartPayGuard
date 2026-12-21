import { riskClass } from "@/lib/formatters";

export function Badge({ children }) {
  return (
    <span
      className={`badge ${riskClass(children)}`}
      data-testid={`risk-badge-${String(children).toLowerCase()}`}
    >
      {children}
    </span>
  );
}
