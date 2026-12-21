import axios from "axios";

export const API = `${(process.env.REACT_APP_BACKEND_URL || "http://127.0.0.1:8000").replace(/\/+$/, "")}/api`;

export const authHeaders = () => ({
  Authorization: `Bearer ${localStorage.getItem("spg_token")}`,
});

export const getErrorDetail = (err, fallback) => {
  const detail = err?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  return fallback;
};

const responseCache = new Map();
const pendingGets = new Map();
let cacheEpoch = 0;
const CACHE_TTL_MS = 5000;

export function clearApiCache() {
  cacheEpoch += 1;
  responseCache.clear();
  pendingGets.clear();
}

function getCached(url, config = {}, ttl = CACHE_TTL_MS) {
  const params = config.params || {};
  const normalizedParams = Object.keys(params)
    .sort()
    .map((key) => [key, params[key]]);
  const token = config.headers?.Authorization || "";
  const key = JSON.stringify([url, token, normalizedParams]);
  const cached = responseCache.get(key);
  if (cached && Date.now() - cached.createdAt < ttl) {
    return Promise.resolve(cached.response);
  }
  if (pendingGets.has(key)) return pendingGets.get(key);

  const requestEpoch = cacheEpoch;
  let request;
  request = axios
    .get(url, config)
    .then((response) => {
      if (requestEpoch === cacheEpoch) {
        responseCache.set(key, { createdAt: Date.now(), response });
        if (responseCache.size > 100) {
          const oldestKey = responseCache.keys().next().value;
          responseCache.delete(oldestKey);
        }
      }
      return response;
    })
    .finally(() => {
      if (pendingGets.get(key) === request) pendingGets.delete(key);
    });
  pendingGets.set(key, request);
  return request;
}

function mutate(request) {
  clearApiCache();
  return request.then((response) => {
    clearApiCache();
    return response;
  });
}

export const api = {
  health: () => getCached(`${API}/health`, {}, 3000),
  login: (body) => mutate(axios.post(`${API}/auth/login`, body)),
  register: (body) => mutate(axios.post(`${API}/auth/register`, body)),
  deleteAccount: () =>
    mutate(axios.delete(`${API}/auth/account`, { headers: authHeaders() })),
  overview: () => getCached(`${API}/overview`, { headers: authHeaders() }),
  transactions: (params) =>
    getCached(`${API}/transactions`, { headers: authHeaders(), params }),
  transactionDetail: (id) =>
    getCached(`${API}/transactions/${id}`, { headers: authHeaders() }),
  reviewTransaction: (id, body) =>
    mutate(axios.patch(`${API}/transactions/${id}/review`, body, { headers: authHeaders() })),
  uploadCsv: (formData) =>
    mutate(axios.post(`${API}/upload`, formData, { headers: authHeaders() })),
  uploadPdf: (formData) =>
    mutate(axios.post(`${API}/upload/pdf`, formData, { headers: authHeaders() })),
  aiAnalysis: (id) =>
    mutate(axios.post(`${API}/transactions/${id}/ai-analysis`, {}, { headers: authHeaders() })),
  aiChat: (messages) =>
    mutate(axios.post(`${API}/ai/chat`, { messages }, { headers: authHeaders() })),
  reportsMonitoring: () =>
    getCached(`${API}/reports/monitoring`, {
      headers: authHeaders(),
      timeout: 15000,
    }),
  uploadHistory: () =>
    getCached(`${API}/uploads`, { headers: authHeaders() }),
  downloadUpload: (id) =>
    getCached(`${API}/uploads/${encodeURIComponent(id)}/download`, {
      headers: authHeaders(),
      responseType: "blob",
    }, 0),
  mlStatus: () =>
    getCached(`${API}/ml/status`, { headers: authHeaders() }),
  mlTrain: (body = { use_synthetic_fallback: true }) =>
    mutate(axios.post(`${API}/ml/train`, body, { headers: authHeaders() })),
  mlTest: (body = { use_synthetic_fallback: true, test_size: 0.25 }) =>
    mutate(axios.post(`${API}/ml/test`, body, { headers: authHeaders() })),
  gatewayStatus: () =>
    getCached(`${API}/payments/gateway/status`, { headers: authHeaders() }),
  gatewayCreateOrder: (body) =>
    mutate(axios.post(`${API}/payments/gateway/create-order`, body, { headers: authHeaders() })),
  gatewayVerify: (body) =>
    mutate(axios.post(`${API}/payments/gateway/verify`, body, { headers: authHeaders() })),
  exportCsv: (reviewStatus) =>
    axios.get(`${API}/export.csv`, {
      headers: authHeaders(),
      responseType: "blob",
      ...(reviewStatus ? { params: { review_status: reviewStatus } } : {}),
    }),
  exportPdf: (reviewStatus) =>
    axios.get(`${API}/export.pdf`, {
      headers: authHeaders(),
      responseType: "blob",
      ...(reviewStatus ? { params: { review_status: reviewStatus } } : {}),
    }),
  exportTransactionPdf: (id) =>
    axios.get(`${API}/transactions/${encodeURIComponent(id)}/export.pdf`, {
      headers: authHeaders(),
      responseType: "blob",
    }),
};
