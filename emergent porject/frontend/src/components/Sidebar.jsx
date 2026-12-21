import { LogOut, ShieldCheck, Trash2, X } from "lucide-react";

export function Sidebar({ nav, page, data, health, mobileOpen, onSelectPage, onCloseMobile, onLogout, onDeleteAccount }) {
  return (
    <>
      {mobileOpen && <div className="sidebar-backdrop" onClick={onCloseMobile} />}
      <aside className={`sidebar ${mobileOpen ? "open" : ""}`}>
        <div className="sidebar-head">
          <div className="brand-mark">
            <ShieldCheck size={24} />
            <span>SMARTPAY<span>GUARD</span></span>
          </div>
          <button
            type="button"
            className="icon-btn mobile-close"
            aria-label="Close navigation"
            onClick={onCloseMobile}
          >
            <X size={18} />
          </button>
        </div>
        <div className="workspace-label">RISK WORKSPACE</div>
        <nav>
          {nav.map((n) => {
            const Icon = n.icon;
            return (
              <button
                key={n.id}
                className={page === n.id ? "active" : ""}
                data-testid={`nav-${n.id}`}
                onClick={() => {
                  onSelectPage(n.id);
                  onCloseMobile();
                }}
              >
                <Icon size={17} />
                {n.label}
                {n.id === "alerts" && data?.high_risk ? (
                  <i className="nav-count">{data.high_risk}</i>
                ) : null}
              </button>
            );
          })}
        </nav>
        <div className="sidebar-bottom">
          <div className="model-chip">
            <span className="pulse" />
            <div>
              <b>Hybrid engine</b>
              <small>
                {health?.database === "connected" ? "MongoDB · connected" : "v1.0 · operational"}
              </small>
            </div>
          </div>
          <button className="logout-btn" data-testid="logout-button" onClick={onLogout}>
            <LogOut size={16} />Sign out
          </button>
          {onDeleteAccount && (
            <button className="delete-account-btn" data-testid="delete-account-button" onClick={onDeleteAccount}>
              <Trash2 size={16} />Delete account
            </button>
          )}
        </div>
      </aside>
    </>
  );
}
