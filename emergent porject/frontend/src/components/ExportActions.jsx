import { Download } from "lucide-react";

export function ExportActions({ onExport, exporting, testIdPrefix = "export" }) {
  return (
    <div className="export-actions">
      {["csv", "pdf"].map((format) => (
        <button
          key={format}
          className="export-btn"
          data-testid={`${testIdPrefix}-${format}-button`}
          disabled={Boolean(exporting)}
          onClick={() => onExport(format)}
        >
          <Download size={16} /> Export {format.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
