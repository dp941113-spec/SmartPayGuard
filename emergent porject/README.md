# SmartPay Guard — Explainable Hybrid AI Digital Payment Fraud Detection System

**SmartPay Guard** is an academic MCA Capstone prototype for monitoring digital payment transactions, detecting suspicious activity using a hybrid risk-scoring pipeline, explaining predictions with SHAP-style feature attributions, visualizing account relationship networks, and supporting analyst investigations with a Groq-powered AI Fraud Copilot.

---

## Project Team

| Team Member      | Responsibilities                                                                                                      |
| ---------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Dhruv**        | Backend Development, MongoDB Database Design, Hybrid Scoring & Evaluation Logic, Groq AI Integration, API Development |
| **Asmita Patel** | Frontend Development, UI/UX Design, Dashboard & Visualization Components, RBAC UI, Frontend Integration & Testing     |

---

## Technology Stack

- **Frontend:** React 19, CRACO, Axios, Recharts, Lucide React
- **Backend:** Python 3.13, FastAPI, Uvicorn, Pydantic, bcrypt
- **Database:** MongoDB (`motor` async driver + `pymongo`)
- **AI / Explainability:** Groq Chat Completions API (`openai/gpt-oss-120b`), analytical SHAP-style feature attribution, rule engine, and account-network graph builder
- **Testing:** `pytest` (backend unit & integration tests), Jest + CRACO (`frontend/src/App.test.js`)

---

## Repository Structure

```text
emergent porject/
├── .venv/                         # Python 3.13 virtual environment (local dependencies)
├── .vscode/
│   └── tasks.json                 # VS Code build/run tasks for frontend and backend
├── docs/
│   ├── mca_capstone.md            # Full MCA Capstone synopsis & specifications
│   └── Mca capstone.docx          # Capstone synopsis document
├── backend/
│   ├── __init__.py
│   ├── .env                       # Local environment variables (MONGO_URL, DB_NAME, GROQ_API_KEY, GROQ_MODEL)
│   ├── .env.example               # Template for backend environment variables
│   ├── requirements.txt           # Python backend dependencies
│   ├── server.py                  # FastAPI app, MongoDB lifespan, auth/RBAC, and API routes
│   ├── schemas.py                 # Pydantic request/validation models
│   ├── scoring.py                 # Hybrid risk scoring, SHAP attributions, rules, network graph, model evaluation
│   ├── groq_service.py            # Groq API client for AI investigation briefs
│   └── tests/
│       ├── __init__.py
│       ├── test_auth_registration.py  # Auth, password validation, and RBAC unit tests
│       ├── test_groq_integration.py   # Groq AI & session persistence unit tests
│       └── test_smartpayguard_api.py  # Live-server end-to-end API flow test
└── frontend/
    ├── package.json               # Frontend dependencies and npm scripts
    ├── craco.config.js            # CRACO webpack + Jest `@/` path alias configuration
    ├── jsconfig.json              # Editor path mapping for `@/*` -> `src/*`
    ├── public/
    │   └── index.html             # HTML shell
    └── src/
        ├── index.js               # React 19 root mount
        ├── index.css              # Base body styles
        ├── App.js                 # Main application shell, routing state, RBAC gating, upload/export
        ├── App.css                # Application theme, layout, drawer, chart, and responsive styles
        ├── Auth.css               # Login/Sign-Up screen styles
        ├── App.test.js            # Jest unit and component test suite
        ├── lib/
        │   ├── api.js             # Axios API client and auth header helpers
        │   └── formatters.js      # INR (`₹`) currency formatter (`en-IN`) and risk CSS class helper
        └── components/
            ├── Badge.jsx          # Color-coded risk level badge (Low, Medium, High, Critical)
            ├── Dashboard.jsx      # Overview KPIs, time-based greeting, trend AreaChart, risk bars, Priority Queue
            ├── Login.jsx          # Sign-In / Sign-Up screen with RBAC role selector
            ├── NetworkGraph.jsx   # SVG account-relationship node-link graph
            ├── ReportsMonitoring.jsx  # Module 11: 5-model benchmark comparison, metrics, and audit activity log
            ├── ShapChart.jsx      # Recharts horizontal bar chart for SHAP feature contributions
            ├── Sidebar.jsx        # Navigation sidebar, mobile drawer, MongoDB status chip, Sign out
            ├── Stat.jsx           # Reusable KPI stat card
            ├── TransactionDetail.jsx  # Slide-over investigation drawer (balances, SHAP, rules, network, Groq AI, review)
            └── TransactionTable.jsx   # Searchable/filterable transaction table with loading/error/empty states
```

---

## Component-Wise Breakdown

### Frontend (`frontend/src/`)

- **`App.js`**: Coordinates authentication state (`localStorage` token & user), active page (`overview`, `transactions`, `alerts`, `reports`), mobile navigation drawer toggle, CSV upload (restricted to `admin`), CSV export, and the `TransactionDetail` drawer.
- **`components/Login.jsx`**: Supports sign-in and account creation with Investigator/Admin role selection.
- **`components/Sidebar.jsx`**: Renders navigation tabs (`Overview`, `Transactions`, `Alert queue` with `high_risk` count badge, `Reports & Models`), responsive mobile backdrop/close button, MongoDB connection status, and Sign out.
- **`components/Dashboard.jsx`**: Displays a time-based personalized greeting (`Good morning` / `Good afternoon` / `Good evening` / `Good night` + user name), 4 KPI cards (`Transactions screened`, `Fraud rate`, `Needs review`, `Data quality`), a Recharts `AreaChart` of transaction volume over time, risk distribution bars, and the top 5 Priority Queue.
- **`components/TransactionTable.jsx`**: Fetches `/api/transactions` with `risk` and `search` parameters; displays transaction ID, origin → destination accounts, type, INR amount, risk badge & `/100` score, confidence %, and review status (`Pending`, `Approved`, `Blocked`).
- **`components/TransactionDetail.jsx`**: Slide-over drawer for deep investigation:
  - Full PaySim telemetry (`step` timestamp, `amount` in `₹`, `oldbalanceOrg` → `newbalanceOrig`, `oldbalanceDest` → `newbalanceDest`, review status).
  - Signal breakdown (`Supervised Pattern`, `Anomaly Signal`, `Network Signal`).
  - **`ShapChart.jsx`**: Horizontal Recharts bar chart showing positive (risk-increasing) and negative (risk-reducing) feature contributions.
  - **Rule-Based Checks**: Displays `R1`–`R4` rule results (`TRIGGERED` vs `CLEAR`).
  - **`NetworkGraph.jsx`**: SVG directed graph showing Origin, Destination, and Peer accounts with transaction links.
  - **Groq Fraud Copilot**: Calls `POST /api/transactions/{id}/ai-analysis` to generate a structured AI summary, recommendation (`Approve`, `Review`, or `Block`), key indicators, and post-fraud response steps. The brief includes India's cyber-fraud helpline (1930) and the official [National Cyber Crime Reporting Portal](https://cybercrime.gov.in); the contact details are fixed application data, not AI-generated.
  - **Admin AI assistant**: Admins can open the chat widget to ask about fraud signals, transaction reviews, and response steps. Answers are grounded in the app's documented scoring and upload behavior; simple greetings receive a brief local reply. The API requires the admin role; chat history is limited to the current browser session and is not stored in MongoDB. This is prompt-grounding, not model fine-tuning.
  - **Analyst Review**: Allows saving an analyst note and marking a transaction `Approved` or `Blocked`.
- **`components/ReportsMonitoring.jsx`** _(Module 11)_: Fetches `/api/reports/monitoring` and renders flagged transaction/volume KPIs, Hybrid F1-score, prediction latency, labeled fraud counts, a Recharts `BarChart` comparing Precision/Recall/F1/PR-AUC, a 5-model benchmark table, review posture summary, and recent audit activity.

### Backend (`backend/`)

- **`server.py`**: Initializes FastAPI, `CORSMiddleware`, and MongoDB (`AsyncIOMotorClient`). On startup (`lifespan`), it pings MongoDB, creates unique indexes on `users.email`, `transactions.id`, and `sessions.token`, and removes the 8 sample PaySim-format transactions (`seed-0001` to `seed-0008`) generated by older versions. It does not seed demo transactions. Registration creates a session immediately.
- **`schemas.py`**: Pydantic models (`LoginInput`, `RegisterInput`, `IngestInput`, `ReviewInput`) validate and normalize email addresses, enforce 8–72 byte passwords, and validate review statuses (`Pending` | `Approved` | `Blocked`). Registration accepts only the `investigator` and `admin` roles.
- **`scoring.py`**: Houses the detection, explainability, graph, and evaluation logic.
- **`groq_service.py`**: Calls `https://api.groq.com/openai/v1/chat/completions` with `response_format: {"type": "json_object"}` and enforces INR (`₹`) currency formatting in the LLM prompt.

---

## How the AI/ML, Backend, and Frontend Work Together

1. **Hybrid Risk Scoring (`backend/scoring.py` -> `score()`):**
   - Computes three normalized sub-scores (`pattern`, `anomaly`, `network`), using trained Random Forest and Isolation Forest outputs when available and heuristic fallbacks otherwise.
   - Combines them using the synopsis formula:
     $$\text{Risk Score} = \text{round}\big(100 \times (0.60 \times \text{pattern} + 0.25 \times \text{anomaly} + 0.15 \times \text{network})\big)$$
   - Assigns risk categories: **Critical** (`>= 75`), **High** (`>= 52`), **Medium** (`>= 28`), and **Low** (`< 28`).
2. **Explainability & Rules (`compute_shap_contributions()`, `evaluate_rules()`):**
   - Calculates signed per-feature contributions (`Transaction Amount`, `Channel Type`, `Balance Depletion`, `Origin Balance Delta`, `Dest. Pass-Through`) for the SHAP chart.
   - Evaluates 4 deterministic rules: `R1` High-Value Threshold (`> ₹1,00,000`), `R2` High-Risk Channel (`TRANSFER` / `CASH_OUT`), `R3` Origin Balance Depletion (`₹0`), and `R4` Zero-Balance Destination pass-through.
   - _(Note: Scoring and SHAP attributions currently use analytical/heuristic formulas in `scoring.py` over live MongoDB records rather than offline-trained `scikit-learn` `.pkl` files.)_
3. **Account Network Analysis (`build_transaction_network()`):**
   - Queries related transactions sharing `nameOrig` or `nameDest` in MongoDB and builds the `nodes`, `edges`, and connectivity metrics rendered by `NetworkGraph.jsx`.
4. **Model Comparison & Monitoring (`evaluate_models()`):**
   - Trains separate **Random Forest** and **Isolation Forest** models per account using only that account's transactions. They remain internal scoring signals and are hidden as standalone entries in the website.
   - Isolation Forest needs at least 20 distinct transaction patterns; Random Forest needs at least 20 verified binary labels, with both fraud (`1`) and non-fraud (`0`) examples. Missing fraud labels are never invented.
   - The website compares fixed logistic-formula and pattern-score baselines, deterministic rules, and the hybrid score. Accuracy, Precision, Recall, F1-Score, PR-AUC, and false-positive rate are diagnostics against stored labels, not a held-out evaluation.
5. **Groq AI Fraud Copilot (`groq_service.py`):**
   - Sends transaction telemetry (in INR) and risk signals to Groq (`openai/gpt-oss-120b`) and stores the resulting summary, recommendation, indicators, and recommended next steps back in MongoDB on the transaction document. India-specific reporting resources are supplied by the application. Admin Q&A uses the same Groq configuration and does not persist conversation content.
6. **Role-Based Access Control (RBAC):**
   - `admin` and `investigator` roles can view dashboards, alerts, transaction details, reports, and submit Approve/Block reviews.
   - Admins share visibility of transaction data and upload activity across admin accounts. Investigators retain uploader-scoped visibility for uploaded data.
   - Only `admin` users can upload CSV transaction datasets (`POST /api/upload`) or account statement PDFs (`POST /api/upload/pdf`). Searchable PDF text is extracted directly; image-only statements use local Tesseract OCR and the original PDF is retained in GridFS. Install the Tesseract OCR engine on the backend host for scanned PDFs.

---

## Backend API Endpoints

| Method  | Endpoint                             | Auth / Role    | Description                                                                               |
| ------- | ------------------------------------ | -------------- | ----------------------------------------------------------------------------------------- |
| `GET`   | `/api/health`                        | Public         | Checks MongoDB ping and Groq configuration status                                         |
| `POST`  | `/api/auth/register`                 | Public         | Creates an account and returns a bearer token                                             |
| `POST`  | `/api/auth/login`                    | Public         | Authenticates a user or seeded demo admin and returns token + user profile               |
| `GET`   | `/api/overview`                      | Authenticated  | Returns KPI totals, fraud rate, data quality %, risk counts, and trend series             |
| `GET`   | `/api/transactions`                  | Authenticated  | Lists transactions sorted by `risk_score`, supporting `risk` (comma-separated) & `search` |
| `GET`   | `/api/transactions/{id}`             | Authenticated  | Returns full transaction detail, SHAP contributions, rules, and network graph             |
| `POST`  | `/api/ingest`                        | Authenticated  | Scores and inserts a single transaction into MongoDB                                      |
| `PATCH` | `/api/transactions/{id}/review`      | Authenticated  | Updates `review_status` (`Pending`/`Approved`/`Blocked`) and `analyst_note`               |
| `POST`  | `/api/upload`                        | **Admin only** | Imports and scores a PaySim-format UTF-8 CSV into MongoDB                                 |
| `POST`  | `/api/upload/pdf`                    | **Admin only** | Extracts and scores statement transactions from a text-based PDF (up to 10 MB), stores the PDF in GridFS |
| `GET`   | `/api/export.csv`                    | Authenticated  | Exports all stored transactions as `smartpayguard-transactions.csv`                       |
| `POST`  | `/api/transactions/{id}/ai-analysis` | Authenticated  | Generates and persists a Groq AI investigation brief                                      |
| `GET`   | `/api/reports/monitoring`            | Authenticated  | Returns transaction summaries, 5-model evaluation metrics, and audit logs                 |

---

## Setup & Running Locally

### Prerequisites

- **Node.js** (v18+ recommended) and **npm**
- **Python 3.13**
- **MongoDB** running locally on `mongodb://localhost:27017` (or a MongoDB Atlas URI)

### 1. Configure Backend Environment

Copy `backend/.env.example` to `backend/.env` (if not already present) and set:

```env
MONGO_URL=mongodb://localhost:27017
DB_NAME=smartpayguard
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b
```

Sign-up uses email and password without an email-verification step. Investigator is the default role, and users can also register as `admin`.

### 2. Install & Start the Backend

From the project root:

```powershell
# Create virtual environment (first time only)
python -m venv .venv

# Install dependencies
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# Start FastAPI server on port 8000
.venv\Scripts\python.exe -m uvicorn backend.server:app --reload --port 8000
```

Scanned/image-only PDF statements also need the Tesseract OCR engine installed on the backend host and available on `PATH`. On Windows, install it with `winget install --id UB-Mannheim.TesseractOCR -e`, then restart the backend.

Verify health at `http://127.0.0.1:8000/api/health`. The frontend defaults to the IPv4 loopback address because some Windows setups resolve `localhost` to IPv6 while the development server binds to IPv4.

### 3. Install & Start the Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm start
```

The UI opens at `http://localhost:3000`.

### Demo Credentials

- **Admin Login:** `admin@smartpayguard.com` / `SmartPay@2025`
- Or click **Create account** on the login screen to register an investigator account and verify its email.

---

## Running Tests & Production Build

### Backend Unit Tests

```powershell
.venv\Scripts\python.exe -m pytest backend\tests\test_auth_registration.py backend\tests\test_groq_integration.py -v
```

_(To also run `backend/tests/test_smartpayguard_api.py`, start the backend + MongoDB and set `$env:SMARTPAYGUARD_URL="http://127.0.0.1:8000"`.)_

### Frontend Unit Tests & Build

```powershell
cd frontend
$env:CI="true"; npx craco test --watchAll=false
npm run build
```
