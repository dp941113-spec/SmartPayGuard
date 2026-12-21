import { useCallback, useEffect, useState } from "react";
import { BarChart3, Bell, ChevronRight, CreditCard, LayoutDashboard, Menu, RefreshCw, Search, SlidersHorizontal, Upload } from "lucide-react";
import { API, api, clearApiCache, getErrorDetail } from "@/lib/api";
import { Login } from "@/components/Login";
import { Sidebar } from "@/components/Sidebar";
import { Dashboard } from "@/components/Dashboard";
import { TransactionTable } from "@/components/TransactionTable";
import { TransactionDetail } from "@/components/TransactionDetail";
import { ExportActions } from "@/components/ExportActions";
import { ReportsMonitoring } from "@/components/ReportsMonitoring";
import { PaymentGateway } from "@/components/PaymentGateway";
import { AdminChat } from "@/components/AdminChat";
import { UploadedFiles } from "@/components/UploadedFiles";
import "@/App.css";
import "@/Auth.css";

function App() {
  const [user, setUser] = useState(() =>
    localStorage.getItem("spg_user") ? JSON.parse(localStorage.getItem("spg_user")) : null,
  );
  const [page, setPage] = useState("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [data, setData] = useState(null);
  const [health, setHealth] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [isReloading, setIsReloading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadsRefreshKey, setUploadsRefreshKey] = useState(0);
  const [exporting, setExporting] = useState("");
  const [exportError, setExportError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [detail, setDetail] = useState(null);
  const [risk, setRisk] = useState("All");
  const [search, setSearch] = useState("");
  const [alertStatus, setAlertStatus] = useState("Pending");

  const logout = useCallback(() => {
    clearApiCache();
    localStorage.clear();
    setUser(null);
    setData(null);
    setDetail(null);
    setMobileNavOpen(false);
  }, []);

  const deleteAccount = useCallback(async () => {
    const confirmed = window.confirm(
      "Delete your account permanently? This removes your account and sessions.",
    );
    if (!confirmed) return;
    try {
      await api.deleteAccount();
      logout();
    } catch (err) {
      if (err?.response?.status === 401) {
        logout();
        return;
      }
      window.alert(getErrorDetail(err, "Unable to delete your account."));
    }
  }, [logout]);

  const load = useCallback(() => {
    clearApiCache();
    setLoadError("");
    setIsReloading(true);
    api
      .overview()
      .then((r) => {
        setData(r.data);
        setRefreshKey((k) => k + 1);
      })
      .catch((err) => {
        if (err?.response?.status === 401) {
          logout();
          return;
        }
        setLoadError(getErrorDetail(err, `Unable to reach the SmartPayGuard API at ${API}.`));
      })
      .finally(() => setIsReloading(false));
    api
      .health()
      .then((r) => setHealth(r.data))
      .catch(() => setHealth(null));
  }, [logout]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user) {
    return (
      <Login
        onLogin={(r) => {
          localStorage.setItem("spg_token", r.token);
          localStorage.setItem("spg_user", JSON.stringify(r.user));
          setUser(r.user);
        }}
      />
    );
  }

  const handleUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploadStatus("");
    const extension = file.name.toLowerCase().split(".").pop();
    if (extension !== "csv" && extension !== "pdf") {
      setUploadStatus("Choose a CSV or PDF file.");
      event.target.value = "";
      return;
    }

    const formData = new FormData();
    formData.append("file", file);
    setUploading(true);
    setUploadStatus(`Uploading ${file.name}…`);
    try {
      if (extension === "pdf") {
        const response = await api.uploadPdf(formData);
        setUploadStatus(
          `Uploaded ${response.data.filename}: imported ${response.data.transactions_imported} transaction(s). The PDF is saved in upload history.`,
        );
      } else {
        const response = await api.uploadCsv(formData);
        setUploadStatus(
          `Uploaded ${response.data.filename || file.name}: imported ${response.data.count} transaction(s).`,
        );
      }
      setUploadsRefreshKey((key) => key + 1);
      load();
    } catch (err) {
      if (err?.response?.status === 401) {
        logout();
        return;
      }
      setUploadStatus(getErrorDetail(err, "File upload failed. Check the file format and backend connection."));
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  };

  const handleExport = async (format, reviewStatus) => {
    setExporting(reviewStatus ? `${reviewStatus}-${format}` : format);
    setExportError("");
    try {
      const response = format === "pdf"
        ? await api.exportPdf(reviewStatus)
        : await api.exportCsv(reviewStatus);
      const contentType = format === "pdf"
        ? "application/pdf"
        : "text/csv;charset=utf-8";
      const blob = response.data instanceof Blob
        ? response.data
        : new Blob([response.data], { type: contentType });
      const url = window.URL.createObjectURL(blob);
      const disposition = response.headers?.["content-disposition"];
      const headerFilename = typeof disposition === "string"
        ? disposition.match(/filename="?([^";]+)"?/i)?.[1]
        : null;
      const link = document.createElement("a");
      link.href = url;
      link.download = headerFilename || `smartpayguard-transactions.${format}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL?.revokeObjectURL?.(url), 1000);
    } catch (err) {
      if (err?.response?.status === 401) {
        logout();
        return;
      }
      let errorDetail = getErrorDetail(err, "");
      if (!errorDetail && err?.response?.data instanceof Blob) {
        try {
          const errorBody = await err.response.data.text();
          const parsed = JSON.parse(errorBody);
          errorDetail = parsed.detail;
        } catch (_error) {
          errorDetail = "";
        }
      }
      setExportError(errorDetail || "Unable to export transactions. Please try again.");
    } finally {
      setExporting("");
    }
  };

  const userRole = (user.role || "admin").toLowerCase();
  const isAdmin = userRole === "admin";
  const isTransactionPage = ["transactions", "fraud", "needs-review"].includes(page);
  const sidebarPage = isTransactionPage ? "transactions" : page;

  const initials =
    (user.name || "Risk Admin")
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0].toUpperCase())
      .join("") || "RA";

  const nav = [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    { id: "transactions", label: "Transactions", icon: SlidersHorizontal },
    { id: "alerts", label: "Alert queue", icon: Bell },
    { id: "gateway", label: "Live Gateway", icon: CreditCard },
    { id: "reports", label: "Reports & Models", icon: BarChart3 },
  ];

  return (
    <div className="app-shell">
      <Sidebar
        nav={nav}
        page={sidebarPage}
        data={data}
        health={health}
        mobileOpen={mobileNavOpen}
        onSelectPage={setPage}
        onCloseMobile={() => setMobileNavOpen(false)}
        onLogout={logout}
        onDeleteAccount={deleteAccount}
      />
      <main className="main-content">
        <header className="topbar">
          <button
            type="button"
            className="mobile-menu"
            data-testid="mobile-menu-button"
            aria-label="Open navigation"
            onClick={() => setMobileNavOpen((prev) => !prev)}
          >
            <Menu />
          </button>
          <div className="crumb">
            Smartpayguard <ChevronRight size={14} />
            <b>
              {page === "overview"
                ? "Overview"
                : page === "transactions"
                  ? "Transactions"
                  : page === "fraud"
                    ? "Fraud transactions"
                    : page === "needs-review"
                      ? "Needs review"
                  : page === "alerts"
                    ? "Alert queue"
                    : page === "gateway"
                      ? "Live Payment Gateway"
                      : "Reports & Models"}
            </b>
          </div>
          <div className="top-actions">
            <button className="icon-btn" data-testid="notification-button" onClick={() => setPage("alerts")}>
              <Bell size={18} />
              {data?.high_risk > 0 && <i />}
            </button>
            <div className="avatar" data-testid="admin-avatar">{initials}</div>
            <span className="admin-name">{user.name || "Risk Admin"}</span>
            <span className={`role-badge ${userRole}`} data-testid="user-role-badge">
              {userRole.toUpperCase()}
            </span>
          </div>
        </header>
        <div className="content-inner">
          {loadError ? (
            <div className="empty error-state" data-testid="workspace-error">
              <p>{loadError}</p>
              <button className="text-btn" onClick={load}>Retry connection</button>
            </div>
          ) : !data ? (
            <div className="empty">Loading workspace…</div>
          ) : page === "overview" ? (
            <Dashboard
              data={data}
              health={health}
              userName={user.name || "Risk Admin"}
              refreshKey={refreshKey}
              onNavigate={(view) => {
                setRisk("All");
                setSearch("");
                setPage(view);
              }}
              onSelect={(x) => (x === "transactions" ? setPage(x) : setDetail(x))}
            />
          ) : isTransactionPage ? (
            <>
              <section className="hero-row">
                <div>
                  <div className="eyebrow">
                    {page === "fraud" ? "LABELED FRAUD ACTIVITY" : page === "needs-review" ? "PENDING REVIEW" : "INVESTIGATION WORKSPACE"}
                  </div>
                  <h2>
                    {page === "fraud"
                      ? <>Fraud <em>transactions.</em></>
                      : page === "needs-review"
                        ? <>Needs <em>review.</em></>
                        : <>Transaction <em>signals.</em></>}
                  </h2>
                  <p>
                    {page === "fraud"
                      ? "Transactions labeled as confirmed fraud."
                      : page === "needs-review"
                        ? "Transactions awaiting analyst review."
                        : "Review every model recommendation before action."}
                  </p>
                </div>
                <ExportActions onExport={handleExport} exporting={exporting} />
              </section>
              {exportError && <div className="error" role="alert">{exportError}</div>}
              <div className="filter-bar">
                <div className="search-box">
                  <Search size={16} />
                  <input
                    data-testid="transaction-search-input"
                    placeholder="Search ID, account or method"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </div>
                <select data-testid="risk-filter-select" value={risk} onChange={(e) => setRisk(e.target.value)}>
                  <option>All</option>
                  <option>Critical</option>
                  <option>High</option>
                  <option>Medium</option>
                  <option>Low</option>
                </select>
                {isAdmin ? (
                  <button className="upload-btn" data-testid="upload-file-button" disabled={uploading}>
                    <Upload size={16} /> {uploading ? "Uploading…" : "Upload CSV/PDF"}
                    <input
                      type="file"
                      accept=".csv,.pdf, text/csv, application/pdf"
                      onChange={handleUpload}
                      disabled={uploading}
                    />
                  </button>
                ) : (
                  <span className="upload-restricted" data-testid="upload-restricted-notice">
                    Admin role required to upload files
                  </span>
                )}
                <button
                  type="button"
                  className="reload-btn"
                  data-testid="reload-transactions-button"
                  onClick={load}
                  disabled={isReloading}
                >
                  <RefreshCw size={15} /> {isReloading ? "Reloading…" : "Reload signals"}
                </button>
              </div>
              {uploadStatus && <div className="upload-status" data-testid="upload-status">{uploadStatus}</div>}
              <UploadedFiles refreshKey={uploadsRefreshKey} onUnauthorized={logout} />
              <section className="panel table-panel full-table">
                <TransactionTable
                  onSelect={setDetail}
                  filters={{
                    risk,
                    search,
                    ...(page === "fraud" ? { fraud_only: true } : {}),
                    ...(page === "needs-review" ? { review_status: "Pending" } : {}),
                  }}
                  refreshKey={refreshKey}
                  onUnauthorized={logout}
                />
              </section>
            </>
          ) : page === "alerts" ? (
            <>
              <section className="hero-row">
                <div>
                  <div className="eyebrow">ACTIVE DETECTIONS / ACTION REQUIRED</div>
                  <h2>Alert <em>queue.</em></h2>
                  <p>High-risk alerts grouped by review status.</p>
                </div>
              </section>
              <div className="alert-status-tabs" role="tablist" aria-label="Alert review status">
                {["Pending", "Approved", "Blocked"].map((status) => (
                  <button
                    key={status}
                    type="button"
                    role="tab"
                    aria-selected={alertStatus === status}
                    className={alertStatus === status ? "active" : ""}
                    data-testid={`alert-status-${status.toLowerCase()}`}
                    onClick={() => setAlertStatus(status)}
                  >
                    {status} alerts
                  </button>
                ))}
              </div>
              <div className="alert-export-actions">
                <ExportActions
                  onExport={(format) => handleExport(format, alertStatus)}
                  exporting={exporting}
                  testIdPrefix={`alerts-${alertStatus.toLowerCase()}-export`}
                />
              </div>
              {exportError && <div className="error" role="alert">{exportError}</div>}
              <section
                className="panel table-panel full-table"
                role="tabpanel"
                aria-label={`${alertStatus} alerts`}
              >
                <TransactionTable
                  onSelect={setDetail}
                  filters={{
                    ...(alertStatus === "Pending" ? {} : { risk: "Critical,High" }),
                    review_status: alertStatus,
                  }}
                  refreshKey={refreshKey}
                  onUnauthorized={logout}
                />
              </section>
            </>
          ) : page === "gateway" ? (
            <PaymentGateway onUnauthorized={logout} onTransactionCreated={load} />
          ) : (
            <ReportsMonitoring
              onUnauthorized={logout}
              onExport={handleExport}
              exporting={exporting}
              exportError={exportError}
            />
          )}
        </div>
      </main>
      {detail && (
        <TransactionDetail
          id={detail}
          onUnauthorized={logout}
          onReviewUpdated={load}
          onClose={() => {
            setDetail(null);
            load();
          }}
        />
      )}
      {isAdmin && <AdminChat onUnauthorized={logout} />}
    </div>
  );
}

export default App;
