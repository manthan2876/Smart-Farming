# Changelog

## [1.1.0] - 2026-12-10

### Database & Security Hardening
- Added Alembic migration `0004_enable_rls` enabling PostgreSQL Row Level Security (RLS) across all `public` schema tables (with `service_role` full-access policies on Supabase and default-deny for `anon`/`authenticated` Data API roles), mirrored in `init_db.py` and `backend/scripts/setup_supabase_auth.sql`.
- Hardened `public.handle_new_user()` trigger security (`SET search_path = ''`, reading role strictly from `raw_app_meta_data`), clamped `DEBUG=False` in production/staging settings, enforced `sslmode=require` on remote PostgreSQL connections, and preserved `Secure; SameSite=None` refresh cookies in staging.
- Added `SECRET_KEY` to `render.yaml` and `JWT_SECRET_KEY` to `compose.staging.yaml`, and verified zero open CodeQL alerts (`py/unused-import`, `py/empty-except`) and zero `pip-audit`/`npm audit` vulnerabilities.

### AI Service & Hugging Face Space Stability
- Refactored Gradio UI formatting and ZeroGPU handlers into `ai_service/ui/gradio_handlers.py`, fixed CORS (`allow_credentials=False`), enabled `gr.mount_gradio_app(..., path="/", ssr_mode=False)`, added `HEAD /` and `HEAD /health`, fixed `/warmup` label paths, and deferred `torch`/`timm`/`albumentations`/`cv2` imports until inference.
- Fixed the Gradio `5.16.0` / `gradio_client 1.7.0` `500` schema `TypeError` by pinning `pydantic<=2.10.6` and guarding boolean JSON schemas in `ai_service/app.py`, while resolving the `huggingface_hub` / `datasets` dependency conflict and pinning Python `3.10.13` + `numpy<2.0` constraints.

### CI/CD, Mobile & Environment Alignment
- Scoped `ci.yml`, `codeql.yml`, `db_migration.yml`, and `deploy_ai_service.yml` workflows to trigger only when relevant code paths change, with per-job change detection.
- Aligned backend URLs (`https://smart-farming-backend-kkty.onrender.com`), bucket names (`smart-farming-data-dev`), Gujarat default coordinates (`21.7645, 72.1519`), `CSPIT, CHARUSAT University` branding, and Apache-2.0 license consistency across docs, env templates, and i18n catalogs.
- Synced mobile backend fallback configuration, Android network permissions, OpenAPI TypeScript/Dart contracts, and bumped mobile version to `1.1.0+2`.
- Updated Dependabot constraints across backend, frontend, AI service, Docker, and Docker Compose.

## [1.0.0] - 2026-10-27

### Security Hardening & Zero CodeQL Alerts
- Successfully eliminated **all 268+ GitHub Advanced Security CodeQL alerts** across 17 categories down to **0 open alerts**.
- **Log Injection (CWE-117)**: Sanitized user-controlled entity identifiers, request parameters, and input strings across all backend and AI service log entry points.
- **Clear-Text Storage (CWE-312 / CWE-359)**: Replaced clear-text sensitive data storage in web storage with in-memory module-level session caching and removed redundant token rewrites.
- **Polynomial ReDoS (CWE-1333)**: Refactored regular expression backtracking across translation and TTS normalizers with non-overlapping character boundaries.
- **Server-Side Request Forgery (SSRF - CWE-918)**: Hardened URL validation and path sanitizers across image fetching and proxying routes.
- **Stack Trace Exposure (CWE-209)**: Sanitized exception disclosures across internal cron, storage, and worker endpoints.
- **Path Injection (CWE-22 / CWE-73)**: Validated storage and cache file paths against directory traversal attacks.
- **Sensitive Data Logging (CWE-532)**: Cleaned auth and service logs to prevent sensitive credential and phone number leakage.
- **Code Quality**: Cleaned all unused imports, unused local/global variables, uninitialized variables, empty exception handlers, and unnecessary lambdas across backend, frontend, and AI service.


## 2026-10-24

### Frontend & GIS Mapping
- Replaced Google Maps (`@vis.gl/react-google-maps`) across the frontend with open-source **Leaflet** (`react-leaflet`, `leaflet`), OpenStreetMap, and Esri World Imagery (high-resolution satellite view).
- Removed Google Maps API key requirements (`VITE_GOOGLE_MAPS_API_KEY`, `VITE_GOOGLE_MAPS_MAP_ID`) and external Google billing dependencies.
- Added interactive polygon boundary vertex editing: draggable circular handles, edge click to insert new vertices, and double-click to remove vertices.
- Added in-place plot renaming and boundary updating via `PUT /farm/plots/{plot_id}`.
- Streamlined sidebar navigation: removed redundant top header bell icon in favor of the dedicated **Alerts** tab with live unread badge counter; relocated language selector and theme toggle to the sidebar footer.

### MLOps & Retraining Architecture
- Added interactive multi-tab MLOps dashboard in `/admin/metrics`:
  - **Candidate Summary Tab**: overview of vetted agricultural scans, pending reviews, per-crop breakdown with status badges, and privacy/leakage guarantees.
  - **Dataset Export Tab**: export controls with crop/status filters, OpenCV normalized (224x224) or raw images, PyTorch / YOLO / CSV / TFRecord formats, train/val/test split sliders, and replay ratio buffer mixing.
  - **Export History Tab**: audit table displaying historical export runs with candidate count, split distributions, timestamps, format, and direct download links.
- Implemented spatial deterministic splitting using SHA-256 partition hashing on `plot_id` to eliminate plant rescan data leakage across train, val, and test splits.
- Implemented automatic EXIF GPS coordinate scrubbing for farmer privacy.
- Added support for Supabase Object Storage signed URL exports and direct streamed ZIP archives, with automatic `uploads/` path prefix normalization.
- Injected model server gateway authentication secrets dynamically via environment variables (`MODEL_GATEWAY_SECRET` / `AI_SERVICE_GATEWAY_SECRET`).

## 2026-10-22

### Security
- Removed automatic creation of accounts with public, hardcoded passwords.
- Replaced public production media serving with authenticated media routes and expiring signed storage URLs.
- Added production CORS configuration requirements and disabled interactive API documentation in production.
- Made mobile secure-storage failures visible instead of silently dropping token operations.
- Updated vulnerable backend runtime dependencies and added a hash-enforced `pip-audit` CI check.
- Added full-history Gitleaks scanning to pull request and main-branch CI.

### Operations
- Added a non-root, multi-stage backend image and a non-root frontend image.
- Added a local Docker Compose stack for the backend and web frontend.
- Switched the Render service command to Gunicorn with Uvicorn workers.
- Standardized backend CI and migration checks on the locked `uv` environment.
- Added route-level frontend code splitting and a localized render error boundary.
- Added Ruff lint and focused MyPy checks, plus CPU-only disease-confidence tests.
- Introduced canonical `/api/v1` routes while retaining unversioned compatibility aliases.
- Added a checked-in OpenAPI snapshot and generated TypeScript API schema bindings with CI drift checks and an isolated, locked generator toolchain.
- Added a TypeScript contract client that checks API paths, methods, parameters, JSON bodies, and responses against OpenAPI; migrated web REST API modules.
- Expanded the generated Dart SDK and CI drift checks to cover mobile-consumed API operations, with generated-model serialization tests.
- Added explicit OpenAPI response schemas for prediction/history, weather, translation, TTS, and admin endpoints.
- Localized English, Hindi, and Gujarati copy in web authentication, shared language/theme/navigation controls, and mobile authentication, history, and weather surfaces.
- Localized the web account settings email/phone verification flow and mobile settings labels.
- Localized additional web account settings validation and verification feedback in English, Gujarati, and Hindi.
- Added mobile catalog completeness checks and a rendered Hindi history localization test.
- Completed EN/GU/HI localization for remaining web and mobile UI surfaces, including admin/farm-boundary/scan copy, accessibility labels, and unknown-domain fallback labels.
- Added a localization CI check for untranslated UI literals, mobile key references, web catalog parity, rendered language differences, and fallback behavior.
- Added Flutter tests for localized domain fallbacks and rendered language switching.
- Extracted alert query/update persistence into CRUD functions behind a service layer; database failures now return explicit service-unavailable responses instead of success-shaped empty results.
- Extracted expert review queue/leases/decision persistence into dedicated service and CRUD layers (`services/expert.py`, `crud/expert_review.py`) with full state-machine validation and error propagation.
- Extracted farmer feedback creation, updates, and expert review into dedicated service and CRUD layers (`services/feedback.py`, `crud/feedback.py`).
- Refactored farm and plot boundaries into dedicated service and CRUD layers (`services/farm.py`, `crud/farm.py`), converting blocking synchronous SQLAlchemy endpoints in `endpoints/farm.py` to threadpool handlers with background tasks to prevent event loop starvation.
- Added unit test suites `test_expert_service.py` and `test_feedback_service.py` to CI testing.
- Implemented Phase 4 worker queue health monitoring (`/queue-health`, `/metrics`), worker settings, dead-letter failure recording, and operational guide (`Docs/Worker_Architecture_Runbook.md`).
- Implemented Phase 5 staging orchestration (`compose.staging.yaml`, `.env.staging.example`), Sentry telemetry hooks in FastAPI and React ErrorBoundary, automated database backup and restore scripts with SHA-256 integrity verification (`scripts/backup_database.sh`, `scripts/restore_database.sh`), `test_backup_restore.py`, `Docs/Backup_Restore_Runbook.md`, and `Docs/Incident_Runbook.md`.
- Implemented Phase 6 mobile release workflow (`.github/workflows/mobile-release.yml`), obfuscated release script (`mobile/scripts/build_release.sh`), field workflow integration tests (`mobile/test/field_workflow_integration_test.dart`), Terms of Service (`Docs/Terms_of_Service.md`), Privacy Policy (`Docs/Privacy_Policy.md`), and University Publication Scope charter (`Docs/Publication_Scope.md`).
- Standardized repository Apache License 2.0 (`LICENSE`) and `NOTICE` citing Charotar University of Science and Technology (CHARUSAT), student authors, and faculty guide.
