# Architecture

The MVP uses a small layered architecture:

1. `models` defines the persistent tender entity.
2. `database` owns engine creation, sessions, and schema initialization.
3. `scoring` is a pure, independently testable domain module.
4. `services` integrates with TED Search API v3, normalizes multilingual notice
   data, validates and imports both TED and CSV records, and exposes dashboard-ready data.
5. `app` renders Streamlit controls and Plotly visualizations.

The `intelligence` package defines a provider-neutral `TenderInput` /
`IntelligenceResult` contract. `RuleBasedIntelligenceProvider` uses transparent
offline extraction and recommendation rules. `OpenAIProvider` uses the Responses
API with a strict Pydantic output model. `services.intelligence` is the
orchestration and persistence adapter; it selects the configured provider,
captures timing and token metadata, and applies offline fallback without coupling
ingestion or presentation to either implementation.

Intelligence records use a one-to-one table rather than adding derived columns to
the source tender. That keeps imported facts separate from regenerable analysis,
supports provider versioning, and allows existing databases to gain Phase 3
without a destructive schema migration.

The persisted one-to-one record is the cache boundary. Duplicate imports never
reach analysis, backfill selects only tenders without intelligence, and dashboard
reads never invoke a provider. Phase 4 adds only nullable/defaulted metadata
columns through an additive SQLite migration.

SQLite is appropriate for the single-process MVP and keeps local installation
simple. The `BGT_DATABASE_URL` boundary allows migration to a server database
without changing the scoring, service, or user-interface layers.

TED and CSV inputs converge on `import_tender_records`, ensuring identical
validation, scoring, transaction, and URL-based deduplication behavior. The TED
HTTP client is injectable, so network behavior is tested deterministically without
depending on the availability of the external service.
