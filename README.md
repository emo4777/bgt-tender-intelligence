# BGT Tender Intelligence

BGT Tender Intelligence is a production-oriented Streamlit application that
synchronizes active public tender notices from the official Tenders Electronic
Daily (TED) API, stores them in SQLite, and ranks each opportunity against BGT's
textile sourcing strengths using an explainable 0–10 fit score.

## Features

- Anonymous synchronization with the official TED Search API v3
- Publication-date range and active-notice controls for TED synchronization
- Sync feedback showing fetched, imported, duplicate, and duration totals
- Friendly TED outage handling with CSV import retained as a fallback
- CSV import with schema validation, row-level error reporting, and URL-based deduplication
- Persistent SQLite storage through SQLAlchemy
- Explainable keyword scoring tuned for BGT's product capabilities
- Full-text keyword search across title, buyer, description, and CPV code
- Country, CPV, minimum-score, and open-deadline filters
- Sorting by score, deadline, value, or publication date
- Statistics, country distribution, deadline visualization, and top-tender views
- 24 fictional sample tenders loaded automatically into an empty database
- Automated scoring tests with Pytest
- Offline summaries, textile entity extraction, risk analysis, and bid recommendations
- Pluggable intelligence provider contract for future LLM integration
- Local PDF text extraction with page-labelled technical specification analysis
- SHA-256 document caching that prevents duplicate OpenAI analysis costs

## Tender Intelligence

Open **Tender Intelligence** in Streamlit's page navigation to review every
tender as a decision-support brief. Each TED or CSV import is analyzed and stored
with:

- a concise purchase, opportunity, fabric, certification, delivery, deadline,
  and country summary;
- separate explanations of suitability, risks, and missing information;
- composition, fiber, weave, finish, printing, stretch, gsm, country, brand, and
  military-context entities;
- OEKO-TEX, GOTS, OCS, GRS, BCI, ISO, REACH, and RoHS detection;
- a deterministic **Bid**, **Consider**, or **Ignore** recommendation.

The default provider is fully offline and needs no API key or network access.
`OpenAIProvider` implements the same stable `IntelligenceProvider` contract using
the Responses API and validated structured output. TED, CSV, database, and
dashboard code do not depend on which provider is active.

### Select the intelligence provider

Offline rules remain the safe default:

```bash
export INTELLIGENCE_PROVIDER=rule_based
```

To enable OpenAI analysis:

```bash
export INTELLIGENCE_PROVIDER=openai
export OPENAI_API_KEY="your-api-key"
streamlit run app/main.py
```

The current default model is `gpt-5.6-sol`. Override it without changing code:

```bash
export OPENAI_MODEL="gpt-5.6-terra"
```

The provider sends tender facts and BGT's capability profile to the Responses
API, requests a strict Pydantic schema, and validates the parsed result before
saving it. The intelligence page reports the actual provider, model version,
response time, input/output/total tokens, and whether offline fallback was used.

OpenAI requests retry transient timeouts, connection failures, rate limits, and
server errors twice with exponential backoff. A missing key, exhausted retry,
invalid structured response, or other provider failure automatically runs the
existing offline analyzer so tender imports continue safely.

The one-to-one persisted intelligence record is also the cache. Reading or
reopening a tender never repeats an API call, and duplicate CSV/TED imports are
skipped before analysis. Existing cached analyses remain stable rather than being
silently regenerated when environment configuration changes.

## PDF technical specification analysis

The **Tender Intelligence** page accepts one or more PDF tender documents. PDF
processing has two deliberately separate stages:

1. On upload, `pypdf` extracts embedded text locally, labels it by page, computes
   a SHA-256 file hash, and stores document metadata and extracted text in SQLite.
   This stage does not call OpenAI.
2. **Analyze document with OpenAI** sends only the selected document's extracted,
   page-labelled text to the configured model. Uploading a file, reopening the
   page, or viewing a cached result never triggers a paid request.

Image-only or otherwise non-extractable PDFs show an explicit **OCR is required**
warning and cannot be analyzed until they contain usable text. OCR is not
performed automatically.

Document analysis extracts and displays page references for fabric composition,
fibers, weave, gsm/weight, width, color, finishing, printing, stretch,
certifications, testing standards, samples, quantities, delivery dates and
locations, payment, penalties, warranties, required documents, and submission
deadline. It also produces executive and technical summaries, commercial risks,
missing information, BGT suitability, and a Bid/Consider/Ignore recommendation.

The file hash is unique in SQLite. Uploading identical bytes under the same or a
different filename reuses the stored document and any existing analysis.
**Re-analyze document** is a separate confirmed action because it replaces the
cached result and may incur API cost. Each cached result includes provider, model,
latency, input/output/total tokens, estimated standard-tier cost, fallback
status, and cache status. API keys are read only from the environment and are
never stored in the document tables or rendered in the UI.

### BGT certification profile

The application does not assume BGT holds a certification. Confirmed
certifications can be configured explicitly:

```bash
export BGT_CERTIFICATIONS="OEKO-TEX,ISO,GOTS"
```

Detected requirements absent from that comma-separated profile appear as
missing/unconfirmed and influence the recommendation.

## Requirements

- Python 3.12

## Installation

```bash
cd /Users/emre/bgt-tender-intelligence
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Run the application

```bash
set -a
source .env
set +a
streamlit run app/main.py
```

Open `http://localhost:8501`. On its first start, the application creates
`data/bgt_tenders.db` and imports `data/sample_tenders.csv`.

Configuration is read from environment variables first and then from Streamlit
secrets. For local development, either copy `.env.example` to `.env` and source
it as shown above, or copy `.streamlit/secrets.toml.example` to
`.streamlit/secrets.toml`. Both real secret files are excluded from Git.

## Deploy to Streamlit Community Cloud

The repository is prepared for Community Cloud but is not deployed
automatically. `requirements.txt` contains all Python dependencies and
`.streamlit/config.toml` contains safe runtime settings.

### 1. Review the local Git boundary

Run these checks before the first commit:

```bash
git status --short
git check-ignore -v .env data/bgt_tenders.db .venv \
  .streamlit/secrets.toml uploads/example.pdf .pytest_cache
```

The command must show an ignore rule for every path. Never use `git add -f` for
any ignored secret, database, PDF, cache, or virtual-environment file.

### 2. Create the first local commit

```bash
git add .
git status --short
git commit -m "Prepare BGT Tender Intelligence for deployment"
```

Inspect `git status --short` before committing. `.env`,
`.streamlit/secrets.toml`, database files, uploaded PDFs, and virtual
environments must not appear.

### 3. Create an empty GitHub repository and push

Create a new repository in GitHub without adding a README, `.gitignore`, or
license, then run:

```bash
git branch -M main
git remote add origin https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY.git
git push -u origin main
```

For a private repository, authorize Streamlit Community Cloud to access that
repository during deployment.

### 4. Create the Community Cloud app

1. Sign in at [share.streamlit.io](https://share.streamlit.io).
2. Select **Create app** and **Yup, I have an app**.
3. Select the GitHub repository and the `main` branch.
4. Set the entrypoint file to `app/main.py`.
5. Open **Advanced settings** and select Python **3.12**.
6. In the Secrets field, enter the required values directly:

```toml
INTELLIGENCE_PROVIDER = "rule_based"
OPENAI_API_KEY = "YOUR_OPENAI_API_KEY"
OPENAI_MODEL = "YOUR_EXISTING_MODEL_SETTING"
BGT_CERTIFICATIONS = "OEKO-TEX,ISO"
```

Use the actual existing model and certification settings. Do not commit this
TOML block with real values and do not upload the local `.env` file. Leave
`INTELLIGENCE_PROVIDER` as `rule_based` so page loads remain free; manual tender
and PDF actions can still use OpenAI.

7. Select **Deploy** only when ready.

Community Cloud stores these values outside Git and exposes them through
`st.secrets`. The application gives environment variables precedence, so the
same build can also run on platforms that inject conventional environment
variables.

### Deployment storage limitation

The default SQLite database and locally extracted PDF records live on the
Community Cloud instance's ephemeral filesystem. They can be lost when the app
is rebooted, redeployed, or moved. This is acceptable for evaluation, but a
durable production deployment should set `BGT_DATABASE_URL` to a supported
persistent external database after the application is migrated and tested
against that database.

## Synchronize with TED

In the sidebar:

1. Select a publication-date range (the default is the previous seven days).
2. Leave **Fetch active notices only** enabled to use TED's official `ACTIVE`
   search scope and restrict results to notices with open submission deadlines.
3. Select **Sync TED**.

The application searches the official public endpoint at
`https://api.ted.europa.eu/v3/notices/search` for textile-related opportunities,
requests only the fields stored by BGT, imports new notices, and reports the number
fetched, imported, skipped as duplicates, and total duration. TED Search API v3 is
anonymous and requires no API key.

To keep an interactive sync bounded, one action retrieves at most four pages of
250 matching notices. Run additional, smaller publication-date ranges if a query
reaches that limit.

TED notices can contain multilingual fields and multiple lots. The importer
prefers English text when available, otherwise uses the notice's available
language, and retains the latest submission deadline across lots.

## Import your own CSV

Use **CSV fallback** in the sidebar when TED is unavailable or when importing
another source. The CSV must contain:

```text
title,buyer,country,publication_date,deadline,estimated_value,currency,cpv_code,description,source_url
```

Dates should be ISO-formatted (`YYYY-MM-DD`). `estimated_value` may be empty.
`source_url` is used as the stable unique identifier, so importing the same file
again safely skips existing rows.

## Scoring

All TED and CSV records pass through the same scoring engine. Each tender starts
at a neutral score of 5. BGT-aligned terms such as `shirting`,
`cotton`, `poplin`, `woven`, and `lining` add weighted points. Terms associated
with noncompetitive categories such as `wool`, `aramid`, `kevlar`, and
`ballistic` subtract points. Scores are constrained to 0–10.

The matched positive and negative terms are stored with every tender as a
plain-language explanation, making the ranking auditable in both the top-tender
cards and data table.

## Tests

```bash
pytest
```

## Configuration

Set `BGT_DATABASE_URL` to use a different SQLAlchemy database URL:

```bash
export BGT_DATABASE_URL=sqlite:////absolute/path/to/tenders.db
```

## Project layout

```text
app/         Streamlit interface
database/    Engine and session lifecycle
models/      SQLAlchemy models
services/    TED client, shared import pipeline, and tender retrieval
scoring/     Pure explainable scoring engine
intelligence/ Rule-based, tender OpenAI, and PDF OpenAI providers with strict schemas
data/        Sample CSV and generated SQLite database
tests/       Automated tests
docs/        Additional project documentation
```
