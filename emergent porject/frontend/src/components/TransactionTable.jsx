import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { api } from "@/lib/api";
import { formatDateTime, money } from "@/lib/formatters";
import { Badge } from "@/components/Badge";

const PAGE_SIZE = 100;

export function TransactionTable({ compact, onSelect, filters = {}, refreshKey = 0, onUnauthorized }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const riskFilter = filters.risk || "All";
  const searchFilter = filters.search || "";
  const reviewStatusFilter = filters.review_status || "All";
  const fraudOnlyFilter = filters.fraud_only || false;
  const [debouncedSearch, setDebouncedSearch] = useState(searchFilter);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const requestId = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(searchFilter), 250);
    return () => window.clearTimeout(timer);
  }, [searchFilter]);

  const load = useCallback((pageOffset = 0, append = false) => {
    const currentRequestId = ++requestId.current;
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError("");
    const params = {
      risk: riskFilter,
      search: debouncedSearch,
      limit: PAGE_SIZE,
      offset: pageOffset,
    };
    if (reviewStatusFilter !== "All") params.review_status = reviewStatusFilter;
    if (fraudOnlyFilter) params.fraud_only = true;
    api
      .transactions(params)
      .then((r) => {
        if (currentRequestId !== requestId.current) return;
        setRows((current) => append ? [...current, ...r.data] : r.data);
        setHasMore(!compact && r.data.length === PAGE_SIZE);
      })
      .catch((err) => {
        if (currentRequestId !== requestId.current) return;
        if (err?.response?.status === 401 && onUnauthorized) {
          onUnauthorized();
          return;
        }
        setError("Transaction signals are temporarily unavailable. Please retry.");
      })
      .finally(() => {
        if (currentRequestId === requestId.current) {
          setLoading(false);
          setLoadingMore(false);
        }
      });
  }, [riskFilter, debouncedSearch, reviewStatusFilter, fraudOnlyFilter, compact, onUnauthorized]);

  useEffect(() => {
    setOffset(0);
    setRows([]);
    setHasMore(false);
    load(0, false);
  }, [load, refreshKey]);

  if (loading) {
    return <div className="empty" data-testid="transactions-loading">Loading transaction signals…</div>;
  }
  if (error) {
    return (
      <div className="empty error-state" data-testid="transactions-error">
        <p>{error}</p>
        <button className="text-btn" data-testid="transactions-retry-button" onClick={load}>
          Retry loading
        </button>
      </div>
    );
  }

  const shown = compact ? [...rows].slice(0, 5) : rows;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Transaction</th>
            <th>Recorded at</th>
            <th>Type</th>
            <th>Amount</th>
            <th>Risk</th>
            <th>Confidence</th>
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {shown.map((r) => (
            <tr
              key={r.id}
              onClick={() => onSelect(r.id)}
              className={`severity-row risk-${String(r.risk_level || "low").toLowerCase()}`}
              data-testid={`transaction-row-${r.id}`}
            >
              <td>
                <strong className="mono">{r.id.slice(0, 8).toUpperCase()}</strong>
                <small>{r.nameOrig} → {r.nameDest}</small>
              </td>
              <td data-testid={`transaction-time-${r.id}`}>
                {formatDateTime(r.recorded_at)}
              </td>
              <td>{String(r.type).replace("_", " ")}</td>
              <td className="money">{money(r.amount)}</td>
              <td>
                <Badge>{r.risk_level}</Badge>
                <small>{r.risk_score}/100 score</small>
              </td>
              <td>{r.confidence}%</td>
              <td>
                <span className="status-dot">
                  <i className={r.review_status.toLowerCase()} />
                  {r.review_status}
                </span>
              </td>
              <td><ChevronRight size={16} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {!shown.length && (
        <div className="empty" data-testid="transactions-empty">
          No transactions match these filters.
        </div>
      )}
      {!compact && hasMore && (
        <div className="table-load-more">
          <button
            type="button"
            className="text-btn"
            data-testid="load-more-transactions"
            onClick={() => {
              const nextOffset = offset + PAGE_SIZE;
              setOffset(nextOffset);
              load(nextOffset, true);
            }}
            disabled={loadingMore}
          >
            {loadingMore ? "Loading…" : "Load more transactions"}
          </button>
        </div>
      )}
    </div>
  );
}
