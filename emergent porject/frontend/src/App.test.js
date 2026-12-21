import { act } from "react";
import { createRoot } from "react-dom/client";
import axios from "axios";
import App from "@/App";
import { Login } from "@/components/Login";
import { API, api, clearApiCache } from "@/lib/api";
import { formatDateTime, money, riskClass } from "@/lib/formatters";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("axios", () => ({
  get: jest.fn(),
  post: jest.fn(),
  patch: jest.fn(),
}));

jest.mock("recharts", () => {
  const React = require("react");
  const Box = ({ children }) => React.createElement("div", null, children);
  return {
    ResponsiveContainer: Box,
    AreaChart: Box,
    Area: () => null,
    BarChart: Box,
    Bar: () => null,
    Cell: () => null,
    ReferenceLine: () => null,
    CartesianGrid: () => null,
    XAxis: () => null,
    YAxis: () => null,
    Tooltip: () => null,
    Legend: () => null,
  };
});

const SAMPLE_OVERVIEW = {
  total: 8,
  fraud_rate: 37.5,
  pending: 6,
  high_risk: 3,
  data_quality: 98.5,
  counts: { Critical: 2, High: 1, Medium: 2, Low: 3 },
  trend: [{ label: "1", value: 3 }, { label: "2", value: 5 }],
};

const SAMPLE_TRANSACTIONS = [
  {
    id: "seed-0002",
    step: 2,
    recorded_at: "2026-12-07T12:30:00Z",
    transaction_date: "2026-12-01",
    type: "TRANSFER",
    amount: 125000,
    nameOrig: "C10002",
    oldbalanceOrg: 130000,
    newbalanceOrig: 5000,
    nameDest: "M20002",
    oldbalanceDest: 0,
    newbalanceDest: 0,
    risk_score: 79,
    risk_level: "Critical",
    confidence: 89,
    pattern_score: 84,
    anomaly_score: 91,
    anomaly_method: "Isolation Forest",
    network_score: 28,
    review_status: "Pending",
    analyst_note: "",
    ai_analysis: {
      recommendation: "Review",
      summary: "Review this transfer because of its high amount.",
      key_indicators: ["High transfer amount"],
      next_steps: ["Contact the bank using its official channel."],
      reporting_resources: [
        { label: "India cyber-fraud helpline", text: "1930", href: "tel:1930" },
        { label: "National Cyber Crime Reporting Portal", text: "cybercrime.gov.in", href: "https://cybercrime.gov.in" },
      ],
      model: "test-model",
    },
    reasons: ["Unusually high transaction amount", "Transfer pattern is commonly targeted"],
    shap_contributions: [
      { feature: "Transaction Amount", value: "₹1,25,000", contribution: 12.4 },
      { feature: "Channel Type", value: "TRANSFER", contribution: 22.0 },
    ],
    triggered_rules: [
      { id: "R1", name: "High-Value Threshold", severity: "High", triggered: true, detail: "Amount ₹1,25,000 exceeds ₹1,00,000 limit" },
    ],
    network_graph: {
      nodes: [
        { id: "C10002", label: "C10002", role: "origin", tx_count: 1, total_volume: 125000, is_high_risk: true },
        { id: "M20002", label: "M20002", role: "destination", tx_count: 1, total_volume: 125000, is_high_risk: true },
      ],
      edges: [
        { id: "seed-0002", source: "C10002", target: "M20002", amount: 125000, type: "TRANSFER", risk_level: "Critical", is_current: true },
      ],
      metrics: { connected_accounts: 2, related_transactions: 1, repeat_counterparty: 0 },
    },
  },
];

const SAMPLE_REPORT = {
  summary: {
    total_transactions: 8,
    labeled_transactions: 8,
    labeled_fraud: 3,
    flagged_transactions: 3,
    total_volume: 548430,
    flagged_volume: 433000,
    data_quality: 98.5,
    risk_counts: { Critical: 2, High: 1, Medium: 2, Low: 3 },
    review_counts: { Pending: 6, Approved: 1, Blocked: 1 },
  },
  models: [
    { name: "Logistic Formula Baseline", purpose: "Fixed formula", active: false, accuracy: 75, precision: 66.7, recall: 66.7, f1_score: 66.7, pr_auc: 70, false_positive_rate: 20, latency_ms: 0.02, flagged_count: 3 },
    { name: "Pattern Score Baseline", purpose: "Existing signal", active: false, accuracy: 87.5, precision: 75, recall: 100, f1_score: 85.7, pr_auc: 88, false_positive_rate: 20, latency_ms: 0.01, flagged_count: 4 },
    { name: "Isolation Forest", purpose: "Anomaly", active: false, accuracy: 75, precision: 66.7, recall: 66.7, f1_score: 66.7, pr_auc: 72, false_positive_rate: 20, latency_ms: 0.01, flagged_count: 3 },
    { name: "Rule-Based Detection", purpose: "Rules", active: false, accuracy: 87.5, precision: 100, recall: 66.7, f1_score: 80, pr_auc: 85, false_positive_rate: 0, latency_ms: 0.01, flagged_count: 2 },
    { name: "Hybrid Approach", purpose: "Combined", active: true, accuracy: 100, precision: 100, recall: 100, f1_score: 100, pr_auc: 100, false_positive_rate: 0, latency_ms: 0.01, flagged_count: 3 },
  ],
  recent_activity: [
    { id: "act-1", action: "LOGIN", detail: "admin@smartpayguard.com", created_at: "2026-12-06T10:00:00Z" },
  ],
  anomaly_model: {
    algorithm: "Isolation Forest",
    trained: true,
    training_samples: 28,
    minimum_training_samples: 20,
    training_source: "PDF statement transactions",
  },
  supervised_model: {
    algorithm: "Random Forest",
    trained: false,
    training_samples: 0,
    minimum_training_samples: 20,
    fraud_samples: 0,
    non_fraud_samples: 0,
    training_source: "",
  },
  benchmark_note: "Diagnostic metrics, not a held-out evaluation.",
};

function setupApiMocks() {
  axios.get.mockImplementation((url) => {
    if (url.endsWith("/overview")) return Promise.resolve({ data: SAMPLE_OVERVIEW });
    if (url.endsWith("/health")) {
      return Promise.resolve({
        data: { status: "ok", database: "connected", db_backend: "mongodb", groq_configured: false },
      });
    }
    if (url.endsWith("/transactions")) return Promise.resolve({ data: SAMPLE_TRANSACTIONS });
    if (url.endsWith("/uploads")) return Promise.resolve({ data: [] });
    if (url.includes("/transactions/seed-0002")) return Promise.resolve({ data: SAMPLE_TRANSACTIONS[0] });
    if (url.endsWith("/reports/monitoring")) return Promise.resolve({ data: SAMPLE_REPORT });
    return Promise.reject(new Error(`Unexpected GET ${url}`));
  });
}

let container;
let root;

beforeEach(() => {
  clearApiCache();
  localStorage.clear();
  jest.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => {
    root.unmount();
  });
  container.remove();
});

test("formatters format INR currency and lowercase risk classes", () => {
  expect(money(125000)).toBe("₹1,25,000");
  expect(riskClass("Critical")).toBe("risk-critical");
  expect(riskClass()).toBe("risk-low");
  expect(formatDateTime("2026-12-07T12:30:00Z")).toBe(new Date("2026-12-07T12:30:00Z").toLocaleString());
  expect(formatDateTime()).toBe("Unavailable");
});

test("API defaults to the IPv4 loopback address", () => {
  expect(API).toBe("http://127.0.0.1:8000/api");
});

test("API caches identical reads and clears cached data on demand", async () => {
  localStorage.setItem("spg_token", "cache-token");
  axios.get.mockResolvedValue({ data: [] });
  const params = { risk: "All", search: "", limit: 100, offset: 0 };

  await Promise.all([api.transactions(params), api.transactions(params)]);
  expect(axios.get).toHaveBeenCalledTimes(1);

  clearApiCache();
  await api.transactions(params);
  expect(axios.get).toHaveBeenCalledTimes(2);
});

test("Login switches to Sign Up with Investigator as the default role", async () => {
  await act(async () => {
    root.render(<App />);
  });

  const emailInput = container.querySelector('[data-testid="login-email-input"]');
  const passwordInput = container.querySelector('[data-testid="login-password-input"]');
  await act(async () => {
    const setInputValue = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    ).set;
    setInputValue.call(emailInput, "previous@smartpayguard.com");
    emailInput.dispatchEvent(new Event("input", { bubbles: true }));
    setInputValue.call(passwordInput, "PreviousPass123");
    passwordInput.dispatchEvent(new Event("input", { bubbles: true }));
  });

  const switchBtn = container.querySelector('[data-testid="show-signup-button"]');
  expect(switchBtn).not.toBeNull();

  await act(async () => {
    switchBtn.click();
  });

  expect(container.querySelector('[data-testid="signup-email-input"]').value).toBe("");
  expect(container.querySelector('[data-testid="signup-password-input"]').value).toBe("");

  expect(container.querySelector('[data-testid="signup-role-select"]').value).toBe("investigator");
});

test("signup signs the user in immediately without email verification", async () => {
  const onLogin = jest.fn();
  axios.post.mockImplementation((url) => {
    if (url.endsWith("/auth/register")) {
      return Promise.resolve({
        data: {
          token: "registered-token",
          user: { email: "alex@example.com", role: "investigator" },
        },
      });
    }
    return Promise.reject(new Error(`Unexpected POST ${url}`));
  });

  await act(async () => {
    root.render(<Login onLogin={onLogin} />);
  });
  await act(async () => {
    container.querySelector('[data-testid="show-signup-button"]').click();
  });

  const setInputValue = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value",
  ).set;
  const values = {
    "signup-name-input": "Alex Analyst",
    "signup-email-input": "alex@example.com",
    "signup-password-input": "correct-horse",
    "signup-confirm-password-input": "correct-horse",
  };
  await act(async () => {
    Object.entries(values).forEach(([testId, value]) => {
      const input = container.querySelector(`[data-testid="${testId}"]`);
      setInputValue.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
  await act(async () => {
    container.querySelector('[data-testid="signup-form"]').dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
  });

  expect(axios.post).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/auth\/register$/),
    {
      name: "Alex Analyst",
      email: "alex@example.com",
      password: "correct-horse",
      role: "investigator",
    },
  );
  expect(onLogin).toHaveBeenCalledWith({
    token: "registered-token",
    user: { email: "alex@example.com", role: "investigator" },
  });
  expect(container.querySelector('[data-testid="verification-code-input"]')).toBeNull();
});

test("Admin signup works without an invite code", async () => {
  const onLogin = jest.fn();
  axios.post.mockResolvedValue({
    data: { token: "admin-token", user: { email: "admin@example.com", role: "admin" } },
  });

  await act(async () => {
    root.render(<Login onLogin={onLogin} />);
  });
  await act(async () => {
    container.querySelector('[data-testid="show-signup-button"]').click();
  });

  const setInputValue = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value",
  ).set;
  const values = {
    "signup-name-input": "Admin User",
    "signup-email-input": "admin@example.com",
    "signup-password-input": "correct-horse",
    "signup-confirm-password-input": "correct-horse",
  };
  await act(async () => {
    Object.entries(values).forEach(([testId, value]) => {
      const input = container.querySelector(`[data-testid="${testId}"]`);
      setInputValue.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
  await act(async () => {
    const roleSelect = container.querySelector('[data-testid="signup-role-select"]');
    roleSelect.value = "admin";
    roleSelect.dispatchEvent(new Event("change", { bubbles: true }));
  });

  expect(container.querySelector('[data-testid="signup-admin-invite-code-input"]')).toBeNull();
  await act(async () => {
    container.querySelector('[data-testid="signup-form"]').dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
  });

  expect(axios.post).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/auth\/register$/),
    {
      name: "Admin User",
      email: "admin@example.com",
      password: "correct-horse",
      role: "admin",
    },
  );
  expect(onLogin).toHaveBeenCalledWith({
    token: "admin-token",
    user: { email: "admin@example.com", role: "admin" },
  });
});

test("Dashboard renders live data quality, Alert queue requests all Pending transactions, and Detail renders SHAP + Network Graph", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();

  await act(async () => {
    root.render(<App />);
  });

  expect(container.querySelector('[data-testid="user-role-badge"]').textContent).toBe("ADMIN");
  expect(container.querySelector('[data-testid="transaction-time-seed-0002"]').textContent).toBe(
    formatDateTime(SAMPLE_TRANSACTIONS[0].recorded_at),
  );
  expect(container.querySelector("h2").textContent).toMatch(/^Good (morning|afternoon|evening|night), Asmita Patel\.$/);
  expect(container.querySelector('[data-testid="stat-data-quality"]').textContent).toContain("98.5%");

  await act(async () => {
    container.querySelector('[data-testid="nav-alerts"]').click();
  });
  expect(axios.get).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/transactions$/),
    expect.objectContaining({
      params: expect.objectContaining({
        search: "",
        review_status: "Pending",
        limit: 100,
        offset: 0,
      }),
    }),
  );

  await act(async () => {
    container.querySelector('[data-testid="transaction-row-seed-0002"]').click();
  });
  expect(container.querySelector('[data-testid="shap-chart-panel"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="triggered-rules-panel"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="network-graph-panel"]')).not.toBeNull();
  expect(container.textContent).toContain("PATTERN HEURISTIC");
  expect(container.textContent).not.toContain("Isolation Forest");
  expect(container.textContent).not.toContain("Random Forest");
  expect(container.textContent).toContain("ANOMALY SIGNAL");
  expect(container.querySelector('[data-testid="detail-fields-grid"]').textContent).toContain("₹1,30,000");
  expect(container.querySelector('[data-testid="detail-fields-grid"]').textContent).not.toContain("DESTINATION BALANCE");
  expect(container.querySelector('[data-testid="detail-recorded-at"]').textContent).toContain(
    formatDateTime(SAMPLE_TRANSACTIONS[0].recorded_at),
  );
  expect(container.querySelector('[data-testid="detail-recorded-at"]').textContent).not.toContain(
    formatDateTime(SAMPLE_TRANSACTIONS[0].transaction_date),
  );
  expect(container.querySelector('[data-testid="ai-next-steps"]').textContent).toContain(
    "Contact the bank using its official channel.",
  );
  expect(container.querySelector('[data-testid="ai-reporting-resources"] a[href="tel:1930"]').textContent).toBe("1930");
  expect(container.querySelector('[data-testid="ai-reporting-resources"] a[href="https://cybercrime.gov.in"]')).not.toBeNull();

  await act(async () => {
    container.querySelector('[data-testid="close-detail-button"]').click();
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-reports"]').click();
  });
  expect(container.querySelector('[data-testid="reports-monitoring-view"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="model-comparison-table"]').textContent).toContain("Hybrid Approach");
  expect(container.querySelector('[data-testid="model-comparison-table"]').textContent).toContain("Logistic Formula Baseline");
  expect(container.querySelector('[data-testid="model-comparison-table"]').textContent).toContain("Isolation Forest");
  expect(container.querySelectorAll('[data-testid^="model-row-"]')).toHaveLength(5);
  expect(container.querySelector('[data-testid="train-models-button"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="test-pipeline-button"]')).not.toBeNull();
});

test("Reports explain unavailable model metrics when no verified labels are present", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();
  const defaultGet = axios.get.getMockImplementation();
  axios.get.mockImplementation((url, ...args) => {
    if (url.endsWith("/reports/monitoring")) {
      return Promise.resolve({
        data: {
          ...SAMPLE_REPORT,
          summary: { ...SAMPLE_REPORT.summary, labeled_transactions: 0, labeled_fraud: 0 },
        },
      });
    }
    return defaultGet(url, ...args);
  });

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-reports"]').click();
  });

  expect(container.querySelector('[data-testid="metrics-chart"]').textContent)
    .toContain("Statement transactions do not include verified fraud labels");
  expect(container.querySelector('[data-testid="model-comparison-table"]').textContent).toContain("—");
});

test("Reports show a retryable error when monitoring request times out", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();
  const defaultGet = axios.get.getMockImplementation();
  axios.get.mockImplementation((url, config) => {
    if (url.endsWith("/reports/monitoring")) {
      expect(config.timeout).toBe(15000);
      return Promise.reject(Object.assign(new Error("timeout"), { code: "ECONNABORTED" }));
    }
    return defaultGet(url, config);
  });

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-reports"]').click();
  });

  expect(container.querySelector('[data-testid="reports-error"]').textContent)
    .toContain("Model monitoring request timed out");
  expect(container.querySelector('[data-testid="reports-retry-button"]')).not.toBeNull();
});

test("overview actions open filtered fraud and pending transaction views", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();

  await act(async () => {
    root.render(<App />);
  });

  await act(async () => {
    container.querySelector('[data-testid="stat-action-fraud-rate"]').click();
  });
  expect(container.querySelector("h2").textContent).toContain("Fraud transactions.");
  expect(axios.get).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/transactions$/),
    expect.objectContaining({
      params: { risk: "All", search: "", fraud_only: true, limit: 100, offset: 0 },
    }),
  );

  await act(async () => {
    container.querySelector('[data-testid="nav-overview"]').click();
  });
  await act(async () => {
    container.querySelector('[data-testid="stat-action-needs-review"]').click();
  });
  expect(container.querySelector("h2").textContent).toContain("Needs review.");
  expect(axios.get).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/transactions$/),
    expect.objectContaining({
      params: { risk: "All", search: "", review_status: "Pending", limit: 100, offset: 0 },
    }),
  );
});

test("Approving a transaction refreshes its table status", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();

  let approved = false;
  const defaultGet = axios.get.getMockImplementation();
  axios.get.mockImplementation((url, config) => {
    if (url.endsWith("/transactions")) {
      return Promise.resolve({
        data: SAMPLE_TRANSACTIONS.map((transaction) =>
          transaction.id === "seed-0002" && approved
            ? { ...transaction, review_status: "Approved" }
            : transaction,
        ),
      });
    }
    return defaultGet(url, config);
  });
  axios.patch.mockImplementation(async (_url, body) => {
    approved = body.status === "Approved";
    return { data: { ...SAMPLE_TRANSACTIONS[0], review_status: body.status } };
  });

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="transaction-row-seed-0002"]').click();
  });
  await act(async () => {
    container.querySelector('[data-testid="approve-transaction-button"]').click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  expect(axios.patch).toHaveBeenCalled();
  expect(container.querySelector('[data-testid="transaction-row-seed-0002"]').textContent).toContain("Approved");
  expect(axios.patch).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/transactions\/seed-0002\/review$/),
    { status: "Approved", note: "" },
    expect.objectContaining({ headers: expect.any(Object) }),
  );
});

test.each(["Approved", "Blocked"])("shows %s transactions in their alert queue section", async (status) => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Asmita Patel", email: "asmita@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();

  let reviewStatus = "Pending";
  axios.get.mockImplementation((url, config) => {
    if (url.endsWith("/transactions")) {
      const requestedStatus = config?.params?.review_status;
      return Promise.resolve({
        data: SAMPLE_TRANSACTIONS
          .filter(() => requestedStatus !== "Pending" || reviewStatus === "Pending")
          .map((transaction) => ({ ...transaction, review_status: reviewStatus })),
      });
    }
    if (url.endsWith("/export.csv")) {
      return Promise.resolve({
        data: new Blob(["csv"]),
        headers: { "content-disposition": `attachment; filename=alerts-${status.toLowerCase()}.csv` },
      });
    }
    if (url.endsWith("/overview")) return Promise.resolve({ data: SAMPLE_OVERVIEW });
    if (url.endsWith("/health")) {
      return Promise.resolve({
        data: { status: "ok", database: "connected", db_backend: "mongodb", groq_configured: false },
      });
    }
    if (url.includes("/transactions/seed-0002")) return Promise.resolve({ data: SAMPLE_TRANSACTIONS[0] });
    return Promise.reject(new Error(`Unexpected GET ${url}`));
  });
  axios.patch.mockImplementation(async (_url, body) => {
    reviewStatus = body.status;
    return { data: { ...SAMPLE_TRANSACTIONS[0], review_status: body.status } };
  });

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-alerts"]').click();
  });
  expect(container.querySelector('[data-testid="alerts-pending-export-csv-button"]')).not.toBeNull();
  const originalCreateObjectURL = window.URL.createObjectURL;
  const originalRevokeObjectURL = window.URL.revokeObjectURL;
  window.URL.createObjectURL = jest.fn(() => "blob:test");
  window.URL.revokeObjectURL = jest.fn();
  const anchorClick = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  await act(async () => {
    container.querySelector('[data-testid="alerts-pending-export-csv-button"]').click();
  });
  expect(axios.get).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/export\.csv$/),
    expect.objectContaining({ params: { review_status: "Pending" }, responseType: "blob" }),
  );
  expect(container.querySelector('[data-testid="transaction-row-seed-0002"]')).not.toBeNull();

  await act(async () => {
    container.querySelector('[data-testid="transaction-row-seed-0002"]').click();
  });
  await act(async () => {
    container.querySelector(`[data-testid="${status === "Approved" ? "approve" : "block"}-transaction-button"]`).click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  await act(async () => {
    container.querySelector('[data-testid="close-detail-button"]').click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  expect(container.querySelector('[data-testid="transaction-row-seed-0002"]')).toBeNull();
  await act(async () => {
    container.querySelector(`[data-testid="alert-status-${status.toLowerCase()}"]`).click();
  });
  expect(container.querySelector('[data-testid="transaction-row-seed-0002"]').textContent).toContain(status);
  expect(container.querySelector(`[data-testid="alerts-${status.toLowerCase()}-export-csv-button"]`)).not.toBeNull();

  await act(async () => {
    container.querySelector(`[data-testid="alerts-${status.toLowerCase()}-export-csv-button"]`).click();
  });
  expect(axios.get).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/export\.csv$/),
    expect.objectContaining({ params: { review_status: status }, responseType: "blob" }),
  );
  anchorClick.mockRestore();
  window.URL.createObjectURL = originalCreateObjectURL;
  window.URL.revokeObjectURL = originalRevokeObjectURL;
});

test("RBAC restricts CSV upload for investigator role", async () => {
  localStorage.setItem("spg_token", "tok-inv");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Analyst User", email: "analyst@smartpayguard.com", role: "investigator" }),
  );
  setupApiMocks();

  await act(async () => {
    root.render(<App />);
  });

  expect(container.querySelector('[data-testid="user-role-badge"]').textContent).toBe("INVESTIGATOR");
  expect(container.querySelector('[data-testid="admin-chat-launcher"]')).toBeNull();

  await act(async () => {
    container.querySelector('[data-testid="nav-transactions"]').click();
  });

  expect(container.querySelector('[data-testid="upload-file-button"]')).toBeNull();
  expect(container.querySelector('[data-testid="upload-restricted-notice"]')).not.toBeNull();
});

test("Admin can use the AI assistant to ask a question", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Risk Admin", email: "admin@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();
  axios.post.mockResolvedValue({ data: { reply: "Review the alert and verify it with the bank." } });

  await act(async () => {
    root.render(<App />);
  });
  const launcher = container.querySelector('[data-testid="admin-chat-launcher"]');
  expect(launcher).not.toBeNull();

  await act(async () => {
    launcher.click();
  });
  const input = container.querySelector('[data-testid="admin-chat-input"]');
  const setInputValue = Object.getOwnPropertyDescriptor(
    window.HTMLTextAreaElement.prototype,
    "value",
  ).set;
  await act(async () => {
    setInputValue.call(input, "How should I review a high-risk transfer?");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => {
    container.querySelector('[data-testid="admin-chat-send"]').click();
    await Promise.resolve();
  });

  expect(axios.post).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/ai\/chat$/),
    { messages: [{ role: "user", content: "How should I review a high-risk transfer?" }] },
    expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer tok-admin" }) }),
  );
  expect(container.querySelector('[data-testid="admin-chat-messages"]').textContent).toContain(
    "Review the alert and verify it with the bank.",
  );
});

test("Reloading transaction signals refreshes the overview and transaction list", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Risk Admin", email: "admin@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-transactions"]').click();
  });

  const overviewCalls = axios.get.mock.calls.filter(([url]) => url.endsWith("/overview")).length;
  const transactionCalls = axios.get.mock.calls.filter(([url]) => url.endsWith("/transactions")).length;
  await act(async () => {
    container.querySelector('[data-testid="reload-transactions-button"]').click();
  });

  expect(axios.get.mock.calls.filter(([url]) => url.endsWith("/overview"))).toHaveLength(overviewCalls + 1);
  expect(axios.get.mock.calls.filter(([url]) => url.endsWith("/transactions"))).toHaveLength(transactionCalls + 1);
});

test("Transaction search is debounced before requesting filtered results", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Risk Admin", email: "admin@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();
  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-transactions"]').click();
  });

  const input = container.querySelector('[data-testid="transaction-search-input"]');
  const initialCalls = axios.get.mock.calls.filter(([url]) => url.endsWith("/transactions")).length;
  const setInputValue = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value",
  ).set;
  await act(async () => {
    setInputValue.call(input, "transfer");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
  expect(axios.get.mock.calls.filter(([url]) => url.endsWith("/transactions"))).toHaveLength(initialCalls);

  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 300));
  });
  expect(axios.get.mock.calls.filter(([url]) => url.endsWith("/transactions"))).toHaveLength(initialCalls + 1);
});

test("Admin uploads and analyzes transactions from a statement PDF", async () => {
  localStorage.setItem("spg_token", "tok-admin");
  localStorage.setItem(
    "spg_user",
    JSON.stringify({ name: "Risk Admin", email: "admin@smartpayguard.com", role: "admin" }),
  );
  setupApiMocks();
  const defaultGet = axios.get.getMockImplementation();
  axios.get.mockImplementation((url, ...args) => (
    url.endsWith("/uploads")
      ? Promise.resolve({
          data: [{
            id: "stored-pdf",
            filename: "report.pdf",
            content_type: "application/pdf",
            uploaded_at: "2026-12-15T08:00:00+00:00",
            transactions_imported: 2,
            size_bytes: 12,
            download_available: true,
          }],
        })
      : defaultGet(url, ...args)
  ));
  axios.post.mockResolvedValue({
    data: { filename: "report.pdf", size_bytes: 12, transactions_imported: 2 },
  });

  await act(async () => {
    root.render(<App />);
  });
  await act(async () => {
    container.querySelector('[data-testid="nav-transactions"]').click();
  });

  const input = container.querySelector('[data-testid="upload-file-button"] input');
  expect(input.accept).toContain(".csv");
  expect(input.accept).toContain(".pdf");
  const pdfFile = new File(["%PDF-1.7"], "report.pdf", { type: "application/pdf" });
  Object.defineProperty(input, "files", { configurable: true, value: [pdfFile] });
  await act(async () => {
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });

  expect(axios.post).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/upload\/pdf$/),
    expect.any(FormData),
    expect.any(Object),
  );
  expect(container.querySelector('[data-testid="upload-status"]').textContent).toBe(
    "Uploaded report.pdf: imported 2 transaction(s). The PDF is saved in upload history.",
  );
  expect(container.querySelector('[data-testid="uploaded-file-stored-pdf"]').textContent).toContain("report.pdf");
  expect(container.querySelector('[data-testid="download-upload-stored-pdf"]')).not.toBeNull();
});
