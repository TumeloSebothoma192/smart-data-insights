# Smart Data Insights Dashboard

**Case study:** [tumelosebothoma.vercel.app/projects/smart-data-insights](https://tumelosebothoma.vercel.app/projects/smart-data-insights) · **Portfolio:** [tumelosebothoma.vercel.app](https://tumelosebothoma.vercel.app)

**[Try the live demo](https://smart-data-insights.vercel.app/demo)**: one click, no sign-up. You get a private account with a sample student-results dataset, deleted after 24 hours.

![Smart Data Insights landing page](client/public/og-image.jpg)

## At a glance

| | |
|---|---|
| **Who it's for** | People with a spreadsheet and a question but no data scientist: a teacher with class marks, a small business with a sales export |
| **The problem** | Most dashboard tools chart your data, but none tell you when a model is fooling you with an ID column or a feature that already contains the answer |
| **What I built** | All of it, solo: React dashboard, Node API, Python analysis and ML service, deployment |
| **Result so far** | Live one-click demo that opens a finished report; ID and leakage checks keep scores honest; tests in CI |
| **Next** | Plain-language reasons for each prediction, cross-validated scores, an at-risk learner report |
| **60-second walkthrough** | _Coming soon: add the video link here_ |

A full-stack data science dashboard. Upload a CSV, Excel or JSON file and it:

- **Cleans and types** the columns (Python + Pandas)
- **Explores** it automatically: distributions, missing values, correlations
- **Trains a model** on the column you pick: random forest, decision tree, linear or logistic regression (scikit-learn)
- **Predicts** from new values with the model you just trained

Each user's datasets and models are private to their account. The API checks ownership on every request, and the Python service only accepts calls from the API.

## Stack

- React 18 + Vite + Tailwind CSS + Recharts
- Node.js + Express + Multer + JWT + PostgreSQL (pg)
- Python + FastAPI + Pandas + Scikit-learn + Joblib
- Docker Compose for local running and deployment preparation

## Quick Start with Docker

```bash
# A random secret for signing logins (required)
export JWT_SECRET=$(openssl rand -hex 32)
docker compose up --build
```

Open:

- Frontend: http://localhost:3000
- Node API: http://localhost:5000/api/health
- Python API: http://localhost:8000/health
- PostgreSQL: internal to compose (tables are created on first start)

## Run Without Docker

### Backend
```bash
cd server
npm install
cp .env.example .env
npm run dev
```

### Python service
```bash
cd python-service
python -m venv venv
# Windows: venv\Scripts\activate
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Frontend
```bash
cd client
npm install
cp .env.example .env
npm run dev
```

## Demo Workflow

The one-click demo analyses the sample for you and opens the report. To do it by hand:

1. Create an account.
2. Upload `database/sample_students.csv`: 400 synthetic learners, made by `database/make_sample.py` (no real people).
3. Open the dataset and click **Analyze & open report**.
4. View analytics charts.
5. Train an ML model using `passed` as the target column. The ML Lab leaves out `student_id` (an ID) and `final_score` (pass/fail is decided from it), and says why.
6. Make predictions from the trained model.

## Keeping results honest

Dashboards that report a near-perfect model are often fooled by their own data. This one checks for that:

- **ID columns** (one unique value per row) are kept out of correlations, charts and models.
- **Near-duplicate measures** (|r| ≥ 0.95) are reported as a risk, not as the main finding.
- **Target leakage**: a feature that gives the answer away (|r| ≥ 0.95 with a numeric target, or a single cut-off that predicts a category 99% of the time) is left out of training. If you pick it yourself it is kept, with a warning.

Tests: `cd python-service && pip install -r requirements.txt pytest httpx && python -m pytest`. CI runs them, plus the web build, on every push.

## Project Structure

```text
smart-data-insights/
├── client/          React dashboard
├── server/          Node.js API
├── python-service/  FastAPI processing and ML service
├── database/        Sample datasets
└── docker-compose.yml
```

## Portfolio Value

This project demonstrates full-stack development, API integration, file upload handling, data cleaning, exploratory data analysis, machine learning, model persistence, prediction APIs, dashboard UI, authentication, and Docker deployment readiness.

## New: Reporter Dashboard Upgrade

The Analytics page is now designed as a visual data reporter, not just a table viewer.
After processing a CSV, Excel, or JSON file, the Python service returns dashboard-ready JSON for:

- KPI cards with mini sparklines
- Main trend analyzer
- Category share donut chart
- Category breakdown bars
- Numeric distribution histogram
- Correlation finder
- Scatter relationship chart
- Data preview table
- Insight Reporter feedback: health score, main finding, risk, recommendation, best ML option, and next action

Run with:

```bash
# A random secret for signing logins (required)
export JWT_SECRET=$(openssl rand -hex 32)
docker compose up --build
```

Then open `http://localhost:3000`, upload `database/sample_students.csv`, analyze it, and open the Analytics page.

---

## Updated Reporter Workflow

The app now follows a stronger SDLC-aligned dashboard flow:

1. Upload a dataset.
2. Open the dataset.
3. Click **Analyze & open report**.
4. Python processes the file and creates chart-ready analytics.
5. The app automatically generates reporter feedback.
6. You are redirected to the **Insight Reporter** page.

The report includes:

- Dataset health score
- Executive summary
- Trend analyzer
- Data risks
- Machine learning recommendation
- Next action
- Exportable text report

See `docs/SDLC.md` for the project SDLC plan and testing checklist.
