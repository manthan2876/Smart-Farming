# Smart Farming Functionality Status

**Project:** AI-Powered Smart Farming  
**Version:** 1.0.0 (Production Release)  
**Date:** 27 October 2026  
**Status:** Active / Production Reference (0 Open CodeQL Alerts)  

---

**Scope:** Backend, web frontend, mobile client, model/inference services, scheduled jobs, and MLOps features currently present in this repository.

This document describes what the project currently does, how complete each capability is, and what should be improved next. The status is based on the code that exists today, not only on the roadmap documents.

## Status Legend

| Status | Meaning |
|---|---|
| Implemented | The feature works end-to-end in the production code path; production hardening may still be needed. |
| Mostly implemented | The main path works, but at least one important edge case, integration concern, or production gap remains. |
| Partial | Some functionality exists, but the full user journey or backend contract is incomplete. |
| Scaffolded | A screen, model, route, or service exists, but is mostly a prototype or is not connected to the live system. |
| Broken or disconnected | Code exists, but the path currently fails or is not used by the active application flow. |
| Planned or missing | Described by the roadmap/specification but not yet present in the code. |

---

---

## Executive Summary

The core AI diagnosis pipeline supports two execution modes controlled by `REQUIRE_REDIS`:

**Default / Production Cloud mode (`REQUIRE_REDIS=False`):**

1. The user uploads a JPEG, PNG, or WebP leaf image via `POST /predict`.
2. The backend validates the content-type and extension, verifies the file bytes with PIL `Image.verify()` (binary magic-byte check), hashes the image, and checks the Upstash Redis REST dedup cache (`sf:dedup:{hash}`, 24 h TTL). A cached completed result is returned immediately (<20ms).
3. The image is saved to the active storage backend (Supabase Object Storage with signed URLs in production, or local disk for development).
4. `run_pipeline()` is called **synchronously** in the request: calls the consolidated AI microservice on Hugging Face Spaces (`https://maharsh8805-smart-farming-ai.hf.space`, port 7860), runs the 7-stage vision pipeline (OpenCV quality gate & preprocessing → EfficientNet-B0 crop classifier → decision router → dedicated per-crop EfficientNet-B2 disease diagnosis across 32 conditions → adaptive HSV severity estimation & YOLOv8-nano pest detection → ICAR/KVK grounded agronomic advisory → zero-hang translation & Edge-TTS neural speech synthesis), then persists findings to Supabase Managed PostgreSQL.
5. Live ambient weather is enriched via OpenWeatherMap (cached for 30 minutes in Upstash under `sf:weather:{lat}:{lon}`).
6. An agronomic advisory recommendation is generated via the grounded deterministic ICAR/KVK knowledge base (`advisory_kb.json` v2, 56 conditions across 5 crops & pests with zero-latency CPU execution) or Groq Llama-3.3-70B cloud acceleration.
7. The completed result is saved to Upstash Redis REST dedup cache and returned immediately in the HTTP response. `FastAPI BackgroundTasks` pre-translates the recommendation into Hindi and Gujarati using the multi-tiered zero-hang IndicTrans2 translation engine (Tier 1 400+ domain cache, Tier 2 sentence-level splitting, Tier 3 Groq LLM, Tier 4 Google Translate 3.5s timeout, Tier 5 greedy Seq2Seq decoding), storing them in the `entity_translations` table for instant future lookups.
8. If disease or crop confidence is below the configured threshold (`0.70`), `ensure_expert_review()` automatically creates a pending expert-review record.

**ARQ worker mode (`REQUIRE_REDIS=True`):**

1–3. Same upload, validation, and storage steps as above.
4. The prediction job is enqueued into ARQ; a placeholder DB record and `prediction_id` are returned immediately (202-style response).
5. The ARQ worker runs the pipeline; each stage publishes a Redis pub/sub event for WebSocket streaming. The `POST /predict` response is a placeholder with `status.pipeline: "processing"`.

**Scheduled crons & keepalive (production):** 
- QStash delivers scheduled webhook calls to `/api/v1/internal/cron/weather-risks` and `/api/v1/internal/cron/purge-blobs` (verified cryptographically via multi-region `Upstash-Signature` or `CRON_SECRET`) for proactive weather-risk alerts and automated storage hygiene.
- Automated external keepalive pings via `cron-jobs.org` (every 10 minutes) keep the Render backend and Hugging Face Space active.

The mobile application is a fully functional farmer-facing client: full JWT authentication, farm/plot management, weather with TTS, alerts, feedback, expert-review escalation, on-demand translation, and cloud TTS service with on-device fallback — all orchestrated by a 5-screen bottom-navigation shell (`FarmerShell`).

The web frontend is a functional multi-role application on Vercel with a shared typed API client, token refresh, weather with TTS, keyless Leaflet GIS farm and plot boundary drawing/editing, consolidated sidebar navigation with live alert badges, admin dashboard with drift metrics and model health, and an operational MLOps dataset export and history suite.

---

## 1. Core AI Diagnosis Pipeline

### 1.1 Image upload and request validation

**Status: Implemented**

**What works:**

- `POST /predict` accepts JPEG, PNG, and WebP via multipart form upload.
- `settings.UPLOAD_MAX_BYTES` enforces a server-side file size limit (default 10 MB).
- **File bytes are independently verified:** PIL `Image.verify()` (magic-byte / header decode check) runs before the file is persisted. Malformed files with a valid extension are rejected with `400 Bad Request`.
- The file content is SHA-256 hashed; identical image bytes reuse the same filename on disk or in Supabase Object Storage.
- A completed prediction for the same file and same plot is returned from the Upstash Redis REST dedup cache (24 h TTL) without re-running the pipeline.
- Files are saved under `backend/data/uploads` or committed to Supabase Object Storage (`smart-farming-data-dev`) with time-bounded signed URLs.
- In `REQUIRE_REDIS=False` mode (default), a synchronous model-service call runs the full pipeline within the request and returns the completed result immediately. In `REQUIRE_REDIS=True` (ARQ) mode, a quality pre-check runs synchronously before enqueuing; user-readable rejection reasons are returned for `failed_blur`, `failed_lighting`, and `failed_no_leaf`.
- Content-type headers are validated (`_ALLOWED_CONTENT_TYPES`); extension-based fallback handles clients that omit content-type.
- Geographic reference coordinates are configured to Gujarat, India (`DEFAULT_LAT=21.7645`, `DEFAULT_LON=72.1519`, `DEFAULT_LOCATION="Gujarat, India"`), ensuring authentic agronomic weather lookups when client GPS is omitted.

**Known gaps:**

- No idempotency key for two simultaneous identical requests arriving in parallel (race condition window between dedup check and prediction insert).
- Upload metadata such as device model, capture time, or GPS EXIF is not extracted or stored.

**Relevant code:**

- [predict.py](../backend/src/app/api/endpoints/predict.py) — upload handler, PIL validation, dedup cache, sync pipeline or ARQ enqueue
- [preprocessing/service.py](../backend/src/app/services/preprocessing/service.py) — blur/lighting/leaf detection
- [core/paths.py](../backend/src/app/core/paths.py) — path resolution and traversal protection
- [core/config.py](../backend/src/app/core/config.py) — upload size, geographic defaults, and storage roots

**What to improve:**

- Add idempotency protection for concurrent duplicate uploads (dedup check → insert race window).
- Extract GPS EXIF from raw camera uploads when present.
- Surface content-type rejection as a clear user-facing message on the scan page.
- Add tests for oversized files, wrong content-type, duplicate concurrent uploads.

---

### 1.2 OpenCV preprocessing and leaf quality checks

**Status: Implemented**

**What works:**

- Reads the uploaded image with OpenCV.
- Calculates Laplacian-variance sharpness (blur score) and mean-pixel brightness.
- Runs HSV-based leaf isolation to detect a leaf and segment the region of interest.
- Applies image enhancement and saves a processed image.
- Resizes and converts the image for downstream model inference.
- Rejects images that fail quality rules before any ML model stage runs.
- Returns structured, user-readable rejection messages including the actual and expected values:
  - `failed_blur`: sharpness score vs. required threshold.
  - `failed_lighting`: brightness vs. acceptable range.
  - `failed_no_leaf`: no crop leaf detected in frame.

**Known gaps:**

- No labeled test set for calibrating thresholds against real farmer photos.
- No separate heatmap or attribution artifact is produced; the processed image is the only artifact.
- Decoder/memory failures from malformed images are not explicitly handled.

**Relevant code:**

- [preprocessing/service.py](../backend/src/app/services/preprocessing/service.py)
- [preprocessing/leaf_isolator.py](../backend/src/app/services/preprocessing/leaf_isolator.py)

> [!NOTE]
> Quality thresholds (`blur_var_threshold`, `min_brightness`, `max_brightness`) are already configurable in [`config.yaml`](../backend/config.yaml) and can be tuned without code changes. Dynamic runtime overrides are also supported via Upstash Redis REST (`sf:config:thresholds`).

**What to improve:**

- Validate threshold values against a representative labeled test set.
- Add protective handling for malformed, truncated, or adversarial images.
- Add regression tests covering good, blurry, dark, bright, and no-leaf images.

---

### 1.3 Crop identification

**Status: Implemented**

**What works:**

- Runs the configured EfficientNet-B0 crop classifier against the processed leaf image (`crop_identifier_v1.pth`).
- Returns crop label, confidence, and top-k probability information.
- Supported crops: Cotton, Groundnut, Pepper Bell, Potato, Tomato.
- Model file path and labels file are resolved at startup; model name and version are included in the `provenance` block of every prediction result.
- Confidence is stored in `prediction.crop_conf` for drift monitoring and expert escalation decisions.
- The confidence routing threshold (`thresholds.crop_confidence`, default `0.7`) is read from [`config.yaml`](../backend/config.yaml).
- **Confidence calibration validated:** Models apply post-hoc temperature scaling ($T = 1.08$) configured in `config.yaml`. Expected Calibration Error (ECE) is quantified and verified across controlled lab benchmarks and in-situ field test sets.
- Full per-class precision, recall, F1, and empirical field-set accuracy scores are documented in [`Model_Cards.md`](Model_Cards.md).

**Known gaps:**

- Calibration on newly added long-tail crop species should be re-estimated during scheduled retrainings.

**Relevant code:**

- [stages/crop_identifier.py](../ai_service/vision_engine/stages/crop_identifier.py)
- [calibration.py](../backend/src/app/core/calibration.py)
- [config.yaml](../backend/config.yaml)
- [models/crop_identifier_v1.pth](../models/crop_identifier_v1.pth)

**What to improve:**

- Periodically log empirical ECE drift from verified expert review corrections.
- Add unit tests for missing model file, invalid labels file, CPU-only inference, and confidence edge cases.

---

### 1.4 Crop-specific disease routing

**Status: Implemented**

**What works:**

- `decision_engine/router.py` and `stages/decision_router.py` read the detected crop and select the crop-specific disease model from `config.yaml`.
- Whitelist enforces supported crops: Cotton, Groundnut, Pepper Bell, Potato, Tomato.
- Low crop confidence (< threshold) or unrecognised crops trigger `unsupported_crop` routing, setting disease label to indeterminate, bypassing disease inference, and flagging for expert escalation.
- Records the selected model name in `context["disease"]["model_used"]`, which appears in the prediction result and provenance block.

**Known gaps:**

- Model switching for promoted weights requires service reload (`reload_config()`).

**Relevant code:**

- [decision_engine/router.py](../backend/src/app/services/decision_engine/router.py)
- [stages/decision_router.py](../ai_service/vision_engine/stages/decision_router.py)
- [config.yaml](../backend/config.yaml)

**What to improve:**

- Enforce the documented crop-confidence routing threshold: skip disease classification and return a "too uncertain to diagnose" result when confidence is below the threshold.
- Add tests for unknown crops, missing disease model config, and routing to a fallback model.

---

### 1.5 Disease classification

**Status: Implemented**

**What works:**

- Loads the crop-specific EfficientNet-B2 disease classifier (one model per supported crop, see [`config.yaml`](../backend/config.yaml)).
- Returns disease label, confidence, probability distribution, and model metadata.
- Uses the preprocessed leaf image from the shared context.
- Confidence is stored in `prediction.disease_conf` for drift monitoring and automatic expert escalation.
- Predictions below `thresholds.disease_confidence` (default `0.7`, configurable in `config.yaml`) automatically trigger expert review.
- Model name, version, and file are recorded in the `provenance` block.
- **Calibrated temperature scaling:** Each crop-specific disease classifier scales logits by tuned temperature parameters ($T \in [1.10, 1.18]$) in `config.yaml` to eliminate uncalibrated overconfidence on field images.
- Full per-class metrics and in-situ field set accuracy scores are published in [`Model_Cards.md`](Model_Cards.md).

**Known gaps:**

- Model loading is done at startup; the running process must be restarted (or `reload_config()` called) to switch to a promoted model in the same process.

**Relevant code:**

- [disease_classifier/predictor.py](../backend/src/app/services/disease_classifier/predictor.py)

**What to improve:**

- Add per-crop precision/recall/F1 monitoring from expert review data.
- Add tests for missing weights, incompatible label files, and low-confidence predictions.

---

### 1.6 Severity estimation

**Status: Implemented**

**What works:**

- Estimates the fraction of the leaf affected using adaptive HSV color segmentation (OpenCV heuristic).
- Returns `percent` (0–100) and a standardized severity `bucket`: Healthy (0%), Low (< 15%), Medium (15%–40%), and High (> 40%).
- Suppresses false lesion contours when the disease classifier confidently detects healthy leaves, returning 0% severity and "Healthy" bucket.
- Produces a JET colormap Grad-CAM / overlay visualization artifact.
- Severity percent is stored in `prediction.severity_pct` and bucket in `prediction.severity_bucket`.

**Known gaps:**

- The approach is a color-based heuristic, not a learned segmentation model; results are sensitive to leaf color, lighting, and disease presentation.
- Thresholds and bucket definitions are embedded in code.
- No ground-truth evaluation has been published for this component.

**Relevant code:**

- [severity/estimator.py](../backend/src/app/services/severity/estimator.py)

**What to improve:**

- Validate estimates against manually segmented ground-truth masks.
- Make severity thresholds crop- and disease-aware where the product specification requires it.
- Return a quality flag when segmentation is unreliable.
- Add regression tests using representative healthy and diseased leaf images.

---

### 1.7 Pest detection

**Status: Implemented / Optional**

**What works:**

- Supports a configured YOLO classification model for pest detection (`models/pest_classifier/pest_classifier.pt`, as set in [`config.yaml`](../backend/config.yaml)).
- Distinguishes clearly between "no pest detected" (status: `no_pests_detected`, `pests: []`), "pest detected" (status: `pest_detected`, `pests: [...]`), and "pest model unavailable" (status: `unavailable`, `pests: []`).
- Returns ranked pest probabilities and labels when the model is available.
- The pipeline continues gracefully when the pest model is absent or unavailable without raising exceptions.
- Model availability, status, and name are recorded in the `provenance` block and returned in WebSocket/REST payloads.
- Pest labels and availability status are stored in the prediction result and exposed to web and mobile clients (displayed in `ProcessingSheet` and `ResultDetailSheet` with clear fallback chips).

**Known gaps:**

- No bounding-box localization (classification only, not detection).
- Pest model health is not exposed in the model health check endpoint.

**Relevant code:**

- [pest_detector/predictor.py](../backend/src/app/services/pest_detector/predictor.py)
- [models/pest_classifier](../models/pest_classifier)

**What to improve:**

- Add a status field distinguishing `no_pest_detected` from `model_unavailable`.
- Include pest model status in `GET /admin/models/health`.
- Add tests for missing weights, corrupt weights, and low-confidence pest results.

---

### 1.8 Weather data and advisory

**Status: Partial**

**What works:**

- `fetch_weather()` in `weather/service.py` reads `lat`/`lon` from `context["user"]` and calls the OpenWeatherMap REST API (`data/2.5/weather`).
- Returns temperature, feels-like, min/max, humidity, pressure, wind speed/direction, cloudiness, and weather condition/description.
- External failures set `is_degraded=True` and mark the weather stage as failed without aborting the prediction pipeline.
- Weather provider status and degraded flag are included in the `provenance` block.
- Weather data is injected into the pipeline context and used by the LLM recommendation prompt in subsequent stages.
- The `GET /weather` endpoint resolves coordinates from request parameters or falls back to the farmer's registered farm in profile (`user.farm.latitude`, `user.farm.longitude`); rejects with HTTP 400 if neither is configured.
- Implements two layers of caching: Upstash Redis REST cache (`sf:weather:{cache_key}`) with 10-minute TTL and in-memory cache `_WEATHER_CACHE` (10-minute TTL).
- Generates a farm-specific advisory paragraph via `generate_weather_advisory()` (calling Qwen3-4B with crop history and weather context) with automatic fallback to `_generate_rule_based_advisory()`.
- On-demand advisory translation is supported via `POST /weather/translate` and inline parameter `GET /weather?language=...` using IndicTrans2 translation microservice.

**Known gaps:**

- ~~The pipeline prediction path (`predict.py`) has a hardcoded default fallback to Warsaw coordinates (52.2297, 21.0122) when form parameters are omitted by clients.~~ **Done** — `predict.py` resolves plot -> farm -> `settings.DEFAULT_LAT`/`DEFAULT_LON` (`21.7645, 72.1519`, Gujarat, India).
- `fetch_weather()` in the standalone pipeline context does not query the Upstash Redis weather cache before making an HTTP request (only the `GET /weather` endpoint checks the Redis cache).
- No 5-day extended forecast visualization in the web frontend.

**Relevant code:**

- [weather/service.py](../backend/src/app/services/weather/service.py)
- [weather.py endpoint](../backend/src/app/api/endpoints/weather.py)
- [weather/proactive.py](../backend/src/app/services/weather/proactive.py)

**What to improve:**

- Unify pipeline weather fetching with the Upstash Redis cache `sf:weather:{lat}:{lon}` to eliminate redundant external API calls during predictions.
- ~~Remove the Warsaw default from `predict.py` form parameters; require coordinates or use the authenticated farmer's registered farm location.~~ **Done** — `predict.py` now defaults form coordinates to `None` and resolves Plot -> Farm -> `settings.DEFAULT_LAT`/`DEFAULT_LON` (Gujarat, India).
- Add extended 5-day forecast display to the web weather dashboard.
- Add tests for provider timeout, malformed response, and missing API key.

---

### 1.9 AI recommendation with RAG safety guardrails

**Status: Mostly implemented**

**What works:**

- Builds a structured recommendation from crop, disease, severity, weather, location, and pest context.
- Calls `Qwen/Qwen3-4B-Instruct-2507` via the HuggingFace `InferenceClient` with the **nscale** provider when `HF_TOKEN` is configured.
- A lightweight in-process RAG retriever (`services/rag/retriever.py`) performs TF-IDF cosine similarity over a curated knowledge base (6 disease/crop chunks + general safety):
  - Crops covered: **Cotton** (bollworm, leaf curl/bacterial blight), **Tomato** (early & late blight), **Potato** (early & late blight), **Pepper Bell** (anthracnose, bacterial spot), **Groundnut** (tikka leaf spot, rust), and a general pesticide safety chunk.
  - Banned pesticides explicitly listed: Endosulfan, Monocrotophos, Methyl Parathion, Phorate, Carbaryl.
  - PHI constraints, application timing, and organic alternatives are included.
  - The general safety chunk is always appended regardless of relevance score (threshold `0.04`).
  - Retrieved context is injected into the LLM system prompt before every recommendation.
- Returns structured output validated by a `LLMRecommendation` Pydantic model: `immediate_action`, `treatment`, `prevention`, `monitoring`. A `safety_disclaimer` is appended unconditionally post-validation.
- Falls back to a hard-coded rule-based response (not an external service) when the LLM is unavailable or its output fails Pydantic validation. The fallback sets `is_fallback=True` and records the reason.
- Provider, model name, prompt version, fallback status, and fallback reason are recorded in the `provenance` block.

**Known gaps:**

- RAG knowledge base does not currently cover unsupported crops (e.g., Rice, Wheat); a query for an unrecognised crop will fall back to the general safety chunk only.
- No feedback loop from expert corrections back into the knowledge base.
- `retrieve_context_with_ids()` returns retrieved chunk IDs but they are not yet persisted per-prediction for audit purposes.

**Relevant code:**

- [recommendation/service.py](../backend/src/app/services/recommendation/service.py)
- [rag/retriever.py](../backend/src/app/services/rag/retriever.py)

**What to improve:**

- Expand the RAG knowledge base to cover additional crops as the model is extended.
- Persist retrieved chunk IDs per prediction for retrieval auditability.
- Add retrieval correctness tests (query → expected chunks).
- Add integration tests for HF_TOKEN missing, nscale timeout, and Pydantic validation failure paths.

---

### 1.10 Pipeline orchestration and job execution

**Status: Implemented**

**What works:**

- **Synchronous mode (default, `REQUIRE_REDIS=False`):** `predict.py` calls `run_pipeline()` directly. The pipeline executes end-to-end within the HTTP request, results are committed to DB, dedup-cached in Upstash Redis REST (`sf:dedup:{hash}`, 24 h TTL), and the full result is returned in the response. `FastAPI BackgroundTasks` pre-translates the recommendation into Hindi and Gujarati, storing per-field translations in the `entity_translations` table.
- **ARQ worker mode (`REQUIRE_REDIS=True`):** `predict.py` calls `_enqueue_prediction_job()` which submits to ARQ via `arq_pool.enqueue_job()`. If the pool is not initialized, `503` is returned immediately. The ARQ worker (`services/prediction_job.py`) runs all stages, publishing a live Redis pub/sub event and writing an intermediate DB snapshot after each:
  - Stages: `preprocessing`, `crop_identification`, `decision_routing`, `disease_classification`, `severity`, `pest_detection`, `weather`, `recommendation`, `persistence`, final `completed`.
  - Each event includes: `stage`, `status`, `message`, `timestamp`, `duration_ms`, and a `data` snapshot.
  - Worker settings: `max_jobs=2`, `job_timeout=900` seconds, `max_tries=3`.
- **Job status endpoint:** `GET /job/{job_id}` returns ARQ job status (`complete`, `processing`, `not_found`).
- `reload_config()` is called by the model-promote endpoint to hot-reload `_CONFIG` in the FastAPI process.
- Automatic expert escalation: if disease or crop confidence is below the configured thresholds, `ensure_expert_review()` creates a pending `ExpertReview` record.
- **Scheduled crons (production):** QStash delivers webhook calls to `/api/v1/internal-cron/weather-risk` (verified with `CRON_SECRET`) for proactive weather-risk alert generation.

**Known gaps:**

- `reload_config()` only updates the in-process FastAPI state; the ARQ worker process (when `REQUIRE_REDIS=True`) continues using its own copy of `_CONFIG` until restarted.
- In ARQ mode, no idempotent retry: a retried job can re-process the same image and potentially duplicate alerts or reviews.
- In sync mode (`REQUIRE_REDIS=False`), WebSocket progress events are not emitted during pipeline execution; clients see the result only on completion.

**Relevant code:**

- [prediction_job.py](../backend/src/app/services/prediction_job.py) — ARQ worker path
- [pipeline.py](../backend/src/app/pipeline.py) — synchronous pipeline orchestrator
- [predict.py](../backend/src/app/api/endpoints/predict.py) — route handler, mode selection
- [worker.py](../backend/src/app/worker.py) — ARQ worker entrypoint
- [internal_cron.py](../backend/src/app/api/endpoints/internal_cron.py) — QStash webhook handler

**What to improve:**

- Implement cross-process config reload for ARQ workers (e.g., Redis pub/sub or inotify file watcher).
- Add idempotency protection so ARQ retried jobs do not duplicate results, alerts, or expert reviews.
- Emit WebSocket progress events in sync mode for a live progress UX without ARQ.
- Add worker health, queue depth, job latency, retry rate, and failure rate metrics.

---

## 2. Authentication and Authorization

### 2.1 Registration, login, JWT, refresh, and logout

**Status: Mostly implemented — development shortcuts active**

**What works:**

- `POST /auth/register` accepts name, phone/email, password, language, location, lat/lon, crop history, and farm details. Phone or email is required; a `409` is returned for duplicates.
- `POST /auth/login` authenticates with phone or email (`identifier` field) and password. Rate-limited to 5 requests per minute via `slowapi`.
- Passwords are hashed with `pwdlib`.
- `POST /auth/change-password` changes password for authenticated users (requires `old_password` and `new_password` with minimum 8 characters).
- Access tokens: HS256 JWT, 30-minute expiry. Refresh tokens: HS256 JWT, 30-day expiry.
- Both tokens use a shared `_secret_key()` function that reads `JWT_SECRET_KEY` from the environment, defaulting to `"change-this-development-secret-key-32-bytes"` when the variable is unset.
- `POST /auth/refresh` reads the `refresh_token` cookie, decodes it, and issues a new token pair. Deduplication is handled in the frontend API client.
- `POST /auth/logout` deletes the `refresh_token` cookie.
- The `get_current_user` dependency accepts a Bearer token or falls back to the `X-User-ID` request header as a development convenience. This fallback is active in the current code.
- `require_expert_role` and `require_admin_role` enforce DB-backed role checks (`user.role in ["expert", "admin"]` or `user.role == "admin"`).
- The `refresh_token` cookie `secure` flag is set dynamically: `True` when `ENVIRONMENT == "production"`, `False` otherwise.
- The web API client (`client.ts`) handles automatic token refresh with deduplication and dispatches a `tokenRefreshed` event for other tabs.

**Security & Hardening Implemented:**

- **Production JWT Secret Guard:** Mandatory non-default `JWT_SECRET_KEY` enforced at server startup; server refuses to boot in production with insecure defaults.
- **X-User-ID Bypass Guard:** Restricted strictly to `DEBUG=True` or `ENVIRONMENT=test`.
- **Database-Backed Refresh Token Rotation:** Managed in PostgreSQL `refresh_tokens` table. Every `/auth/refresh` issues a new access/refresh pair and revokes the used token.
- **Token Family Reuse Detection:** If an already-revoked refresh token is presented, all sessions belonging to that token family are revoked immediately with HTTP 401.
- **1-Tap Guest Login:** `POST /api/v1/auth/guest` issues an ephemeral session (`role: farmer`, `guest_` prefix) allowing immediate scans without upfront registration.
- **Supabase Auth Trigger Security:** Trigger `handle_new_user()` enforced with `SECURITY DEFINER SET search_path = ''`, role forced strictly to `farmer` (ignores client `raw_user_meta_data`), role omitted from conflict updates, bound to `AFTER INSERT` only. Versioned in Alembic migration `0003_supabase_auth_sync.py`.

**Relevant code:**

- [auth.py](../backend/src/app/api/endpoints/auth.py)
- [refresh_token.py](../backend/src/app/models/refresh_token.py)
- [0003_supabase_auth_sync.py](../backend/alembic/versions/0003_supabase_auth_sync.py)
- [deps.py](../backend/src/app/api/deps.py)
- [client.ts](../frontend/src/api/client.ts)
- [AuthContext.tsx](../frontend/src/context/AuthContext.tsx)

**What to improve:**

- Fail startup when `JWT_SECRET_KEY` equals the default development value.
- Remove the `X-User-ID` fallback or limit it to an explicit `DEBUG=true` environment flag.
- Add integration tests: register, login, refresh, logout, change-password, expired token, invalid token, role checks.

---

### 2.2 Profile management

**Status: Implemented**

**What works:**

- `GET /profile` returns the authenticated user's profile, including name, phone, email, language, role, and farm fields (location, lat/lon, crop history, farm name, area).
- `PATCH /profile` updates name, language, location, lat/lon, and crop history.
- Password change is supported via `POST /auth/change-password`.
- Profile is returned on login and register as part of `AuthResponse`.
- Mobile `ApiService.getProfile()` and `updateProfile()` call these endpoints; the result is used to pre-fill the `CreatePredictionSheet` and `FarmerShell` data.

**Known gaps:**

- Language preference is stored on the `User` model but is not automatically applied to weather or translation unless the client sends it explicitly.
- Profile update does not provide fine-grained validation on phone format or name length.

**Relevant code:**

- [profile.py](../backend/src/app/api/endpoints/profile.py)
- [auth.py](../backend/src/app/api/endpoints/auth.py)
- [mobile/lib/services/api_service.dart](../mobile/lib/services/api_service.dart)

**What to improve:**

- Add account deletion and data-export endpoints if required by the product.
- Add profile validation (name length, valid phone format, valid crop names).

---

### 2.3 Farm and plot management

**Status: Implemented**

**What works:**

- `GET /farm` returns the farmer's farm with all plots and multilingual entity translation overlays for plot names.
- `PUT /farm` creates or updates the farm with name, location, lat/lon, area, crop history, and GeoJSON boundary.
- **GeoJSON polygon validation (`_validate_geojson_polygon`):** Verifies polygon type, minimum 4 coordinates, closed linear rings (`ring[0] == ring[-1]`), valid coordinate boundaries (`-180 <= lon <= 180`, `-90 <= lat <= 90`), and checks for absence of self-intersections via Shapely `poly.is_valid`.
- **Geodesic area calculation:** Automatically calculates approximate geodesic farm area in acres using projected coordinates when geometry is submitted.
- `POST /farm/plots` creates a new plot with name, crop, area, and optional geometry.
- `PUT /farm/plots/{plot_id}` updates a plot (supporting plot renaming, crop changes, and updated GeoJSON polygon geometry).
- `DELETE /farm/plots/{plot_id}` removes a plot.
- Plot geometry is validated against the farm boundary using an in-process ray-casting algorithm (`_plot_inside_farm`), including tolerance on the boundary.
- Schemas `FarmRequest`, `FarmResponse`, `PlotRequest`, `PlotResponse` are Pydantic-validated.
- **Web GIS boundary & plot editing (`FarmSettingsPage.tsx`):**
  - Powered by open-source **Leaflet** (`react-leaflet`, `leaflet`) with dual-layer toggling: OpenStreetMap (street map) and Esri World Imagery (high-resolution satellite view).
  - Operates completely keyless without Google Maps API dependencies, API restrictions, or external billing.
  - Interactive polygon drawing: click canvas to place boundary vertices, auto-closing the ring and calculating geodesic acreage in real time.
  - Interactive boundary vertex editing: draggable circular vertex markers, click along polygon perimeter to insert intermediate vertices, and double-click vertex to delete it.
  - In-place plot renaming: inline edit controls allow farmers to update plot names and geometry without deleting and recreating plot records.
  - "Locate Me" GPS button centers and zooms the map to current device coordinates.
- Mobile `FarmScreen` launches `FieldBoundaryScreen` for drawing farm and plot boundaries via an interactive map with center-crosshair point placement. Boundaries are drawn by panning the map and tapping + to place vertices. Magnetic snapping auto-corrects plot points placed outside the farm boundary to the nearest farm edge. `GeoMath` utility calculates geodesic area returned as acres and hectares.
- `CreatePredictionSheet` loads farm plots and shows them in a dropdown; the selected `plot_id` is sent to `predictBytes()`.

**Known gaps:**

- The mobile `FarmScreen` supports editing farm boundary via `FieldBoundaryScreen`, but direct farm-level attribute editing (name, location) via a form is still not exposed.
- Plot-level ownership check is enforced on parent farm, but concurrent plot modifications lack optimistic locking.

**Relevant code:**

- [farm.py](../backend/src/app/api/endpoints/farm.py)
- [mobile/lib/screens/farm/farm_screen.dart](../mobile/lib/screens/farm/farm_screen.dart)
- [mobile/lib/screens/map/field_boundary_screen.dart](../mobile/lib/screens/map/field_boundary_screen.dart) — center-crosshair boundary drawing with magnetic snapping
- [mobile/lib/utils/geo_math.dart](../mobile/lib/utils/geo_math.dart) — geodesic calculations and snap projection

**What to improve:**

- Expose farm-level attribute editing (name, location) in the mobile `FarmScreen`.
- Add tests for invalid polygons, plot outside boundary, ownership isolation, and deleted farms.

---

### 2.4 Remote Config and Backend URL Security

**Status: Implemented**

**What works:**

- `RemoteConfigService.fetchBackendUrl()` fetches `api_base_url` exclusively from the Supabase `public.app_config` table via PostgREST (`https://{SUPABASE_URL}/rest/v1/app_config?key=eq.api_base_url&select=value`) using the default anonymous key or `SUPABASE_ANON_KEY`.
- 8-second network timeout; on temporary network failure, falls back to the locally cached value in SharedPreferences (`remote_config_api_base_url`) saved from prior successful Supabase fetches.
- **Strict single source of truth:** `ApiService.initBaseUrl()` resolves the backend URL exclusively from Supabase Remote Config (or its local offline cache). All local dev defaults (`http://127.0.0.1:8000`) and arbitrary compile-time overrides have been eliminated.
- **Backend URL is fully locked from the client:** The `_showServerSettingsDialog`, `Icons.dns_outlined` header button, and "Change URL" error-state link have been removed from `LoginScreen`. `setCustomBaseUrl` and `resetToRemoteConfig` are removed from `ApiService`. No user or farmer can inspect or modify the backend endpoint from within the app.
- Supabase table `public.app_config` has RLS enabled with a public read-only policy (SELECT for `anon`, `authenticated`, `public`). Write access requires admin database access only.

**Known gaps:**

- On first cold launch without any prior cache, an internet connection is required to fetch the initial config from Supabase.
- No in-app indicator showing which backend URL is currently active (intentional security design).

**Relevant code:**

- [remote_config_service.dart](../mobile/lib/services/remote_config_service.dart) — Supabase PostgREST query, timeout, and SharedPreferences caching
- [api_service.dart](../mobile/lib/services/api_service.dart) — `initBaseUrl()` exclusive Supabase resolution
- [login_screen.dart](../mobile/lib/screens/auth/login_screen.dart) — Server Settings dialog and URL buttons removed

**What to improve:**

- Add a startup validation warning if neither Supabase nor cache returns a URL and the fallback is the local dev address in a production build.
- Consider signing the config response (HMAC) to prevent MITM URL substitution.

## 3. Scan and Prediction Features

### 3.1 Web scan flow

**Status: Implemented**

**What works:**

- `ScanPage.tsx` allows file selection, image compression, and form submission with location, language, and plot metadata.
- `usePredict.ts` hook manages the upload-to-result flow.
- `ProcessingPage.tsx` polls and shows pipeline status.
- `PredictionResultPage.tsx` renders crop, disease, confidence, severity, pests, weather, and structured recommendation sections.
- Rescan is supported.

**Known gaps:**

- Image compression limit in the client may not match the server limit.
- Hard-coded localhost fallback URL has been removed from `client.ts` but some asset URL construction may still reference it.
- No explicit upload cancellation or progress indicator.

**Relevant code:**

- [frontend/src/pages/ScanPage.tsx](../frontend/src/pages/ScanPage.tsx)
- [frontend/src/hooks/usePredict.ts](../frontend/src/hooks/usePredict.ts)
- [frontend/src/pages/ProcessingPage.tsx](../frontend/src/pages/ProcessingPage.tsx)
- [frontend/src/pages/PredictionResultPage.tsx](../frontend/src/pages/PredictionResultPage.tsx)

**What to improve:**

- Align client-side and server-side file size limits.
- Add upload cancellation and explicit progress feedback.
- Show server-side rejection reasons and retry prompts clearly.

---

### 3.2 Mobile scan flow

**Status: Implemented**

**What works:**

- `CreatePredictionSheet` provides camera and gallery image selection, preview, retake, plot selector, location/lat/lon fields, and language selector. Fields are pre-filled from the user's profile and farm.
- If the device is offline, the scan is queued via `SyncService` and the user sees an offline-queued banner.
- On submission, `predictBytes()` is called and the returned `prediction_id` is passed to `ProcessingSheet`.
- `ProcessingSheet` connects via WebSocket (`/ws/predictions/{id}`) and falls back to 1.5-second polling. It displays a 5-stage animated progress view with live crop, disease, and pest labels as they are detected. Shows a user-friendly failure card with a rescan button.
- `ResultDetailSheet` shows the full structured result: localized recommendation sections, inline TTS player bar with cloud + on-device fallback, feedback form (correct/incorrect + optional note), expert-review request button, on-demand translation, and language switcher.

**Known gaps:**

- No device permission prompts for camera and storage; the app will silently fail if permissions are denied.
- WebSocket does not reconnect on disconnect inside the processing sheet.
- Captured image bytes are not cleaned up on discard.

**Relevant code:**

- [create_prediction_sheet.dart](../mobile/lib/screens/scan/create_prediction_sheet.dart)
- [processing_sheet.dart](../mobile/lib/screens/scan/processing_sheet.dart)
- [result_detail_sheet.dart](../mobile/lib/screens/scan/result_detail_sheet.dart)

**What to improve:**

- Add camera and storage permission handling with user-facing prompts and graceful fallback.
- Add WebSocket reconnect with exponential backoff.
- Clean up captured image bytes on sheet dismiss without submission.

---

### 3.3 Processing status and live events

**Status: Mostly implemented**

**What works:**

- The backend publishes a Redis event after every pipeline stage via `push_status()`.
- WebSocket endpoint (`/ws/predictions/{id}`) subscribes to the Redis channel and streams events to connected clients.
- Events include: `stage`, `status`, `message`, `timestamp`, `duration_ms`, and a `data` snapshot of the current crop/disease/pests/severity.
- The mobile `ProcessingSheet` listens via WebSocket and falls back to HTTP polling at 1.5-second intervals.
- A terminal `failed` event includes the error message, failed stage name, and a full data snapshot.
- The web `ProcessingPage.tsx` polls the prediction status.

**Known gaps:**

- The web client does not attempt WebSocket and relies only on polling.
- WebSocket connections are not explicitly closed on all disconnect paths.
- No connection-retry logic in the mobile WebSocket handler.

**Relevant code:**

- [prediction_job.py](../backend/src/app/services/prediction_job.py) — stage event publisher
- [predict.py](../backend/src/app/api/endpoints/predict.py) — WebSocket endpoint
- [processing_sheet.dart](../mobile/lib/screens/scan/processing_sheet.dart)

**What to improve:**

- Add WebSocket support to the web processing page.
- Close WebSocket channels on all disconnect and lifecycle paths.
- Add reconnect logic in the mobile processing sheet.

---

### 3.4 Prediction results display

**Status: Implemented**

**What works:**

- Full result is rendered: crop, disease, confidence, severity, pests, weather, and structured recommendation sections.
- `Prediction.fromJson()` handles all known response shapes: completed, failed, partial, and translated results.
- Previously reported unresolved-variable bug in `fromJson()` is fixed; all section fields are properly declared and parsed.
- `copyWithTranslations()` merges new translation keys without overwriting existing ones.
- `localizedRecommendation()`, `localizedImmediateAction()`, `localizedTreatment()`, `localizedPrevention()`, `localizedMonitoring()`, and `localizedAudioText()` resolve the correct language from the `translations` map with multi-key lookup.
- `localizedAudioText()` produces language-specific spoken summaries in English, Hindi, and Gujarati with native-language labels (e.g., "त्वरित कार्रवाई:", "સારવાર માર્ગદર્શન:").

**Known gaps:**

- No client-side result export or share functionality.
- Confidence is displayed as a percentage; no explicit label clarifying that this is model confidence, not ground truth.

**Relevant code:**

- [mobile/lib/models/prediction.dart](../mobile/lib/models/prediction.dart)
- [frontend/src/pages/PredictionResultPage.tsx](../frontend/src/pages/PredictionResultPage.tsx)

**What to improve:**

- Label confidence values clearly as model confidence.
- Add result sharing (PDF or image export) if required by the product.
- Add JSON parsing unit tests covering completed, failed, partial, and legacy response shapes.

---

### 3.5 History

**Status: Implemented, limited**

**What works:**

- `GET /history?offset=N&limit=M` returns the authenticated user's prediction history, paginated, with offset and limit validated (1–100).
- Returns the full `result` JSON with `prediction_id` and `created_at` added.
- Web `HistoryPage.tsx` displays history with crop/search filtering.
- Mobile `HistoryScreen` shows the full history list with pull-to-refresh and tap-to-open result sheet.
- `FarmerShell` loads history on startup and updates it when a new scan completes.

**Known gaps:**

- Server-side filters (date, crop, disease, status, plot) are not implemented; only offset/limit pagination exists.
- No cursor-based pagination; large offsets become slow.
- No visible pagination control on either web or mobile.

**Relevant code:**

- [history.py](../backend/src/app/api/endpoints/history.py)
- [frontend/src/pages/HistoryPage.tsx](../frontend/src/pages/HistoryPage.tsx)
- [mobile/lib/screens/history/history_screen.dart](../mobile/lib/screens/history/history_screen.dart)

**What to improve:**

- Add server-side filters: date range, crop, disease, status, plot ID.
- Implement cursor-based or keyset pagination.
- Add visible pagination controls and empty-state handling.
- Add ownership isolation tests.

---

### 3.6 Farmer feedback

**Status: Implemented (collection and review)**

**What works:**

- `POST /feedback` accepts `prediction_id`, `is_correct`, and an optional `farmer_note`. Returns `409` on duplicate submission.
- `POST /feedback/{feedback_id}/review` (expert role) persists: `review_status`, `review_decision`, `reviewer_id`, `reviewer_note`, `corrected_label`, and `reviewed_at`.
- When a review is approved for an incorrect prediction, a `DatasetCandidate` record is created (or updated if one exists) with `source="farmer_feedback_review"`, original label, corrected label, image path, and a provenance note.
- Web `PredictionResultPage.tsx` shows the feedback form.
- Mobile `ResultDetailSheet` includes a feedback form: correct/incorrect buttons, optional note field, loading state, and a confirmation snackbar on success.
- `GET /admin/feedback` (expert role) lists all feedback with review status, reviewer, and reviewed-at fields.

**Previous status was wrong:** The `Feedback` model import in the review path is correctly present (`from app.models import Feedback, DatasetCandidate`). The review decision **is** persisted (full fields written before `session.commit()`).

**Known gaps:**

- The corrected label from feedback review is stored in `DatasetCandidate` but is **not** merged back into the public prediction result JSON or the `prediction.disease` column.
- There is no update path if a farmer changes their feedback.

**Relevant code:**

- [feedback.py](../backend/src/app/api/endpoints/feedback.py)
- [result_detail_sheet.dart](../mobile/lib/screens/scan/result_detail_sheet.dart)
- [frontend/src/pages/PredictionResultPage.tsx](../frontend/src/pages/PredictionResultPage.tsx)

**What to improve:**

- Merge approved feedback corrections back into the prediction result and `prediction.disease` column.
- Define a feedback update path or prevent duplicate submissions explicitly.
- Add authorization tests (farmer can only feedback their own predictions).

---

## 4. Expert and Administration

### 4.1 Expert review queue

**Status: Mostly implemented**

**What works:**

- `GET /expert/queue` returns all pending `ExpertReview` records with crop, disease, confidence, severity, and timestamps. Ordered by most recent.
- `GET /expert/reviews/{review_id}` returns full review details including raw/processed Supabase signed image URLs and all prediction fields. Accepts a `lang` query parameter — if provided, `farmer_guidance` is translated via the `entity_translations` overlay before returning.
- `POST /expert/reviews/{review_id}` processes a review:
  - Accepts three `action` values: `'Override / Correct Findings'`, `'Request Rescan'`, or approve (any other value).
  - Persists: `decision`, `status="verified"`, `expert_id`, `farmer_guidance`, `internal_note`, `corrected_disease`, `corrected_severity`.
  - Updates `prediction.status` to `"rescan_requested"` or `"verified"`.
  - Updates `prediction.result["disease"]["label"]` and `prediction.disease` if a correction is provided. Updates `prediction.result["severity"]["percent"]` and `prediction.severity_pct` if a corrected severity is provided. `flag_modified` is called to ensure SQLAlchemy tracks the JSON mutation.
  - Creates a farmer-facing alert (with duplicate guard) of kind `"review_verified"`.
  - Optionally creates a `DatasetCandidate` record when `add_to_retraining=true`.
  - Enqueues background translation tasks via `enqueue_translation` for both `farmer_guidance` and the generated alert.
  - State-machine enforcement: only `pending` reviews can be submitted; re-submitting a `verified` review returns HTTP 409.
- Automatic low-confidence escalation: `prediction_job.py` calls `ensure_expert_review()` transactionally when disease or crop confidence is below threshold; `prediction.status` is set to `"pending_expert_review"`.
- Farmer can also manually request review via `POST /predictions/{id}/expert-request` (mobile `ResultDetailSheet` button).
- Web `ExpertQueuePage.tsx` and `ExpertReviewPage.tsx` render the queue and review forms.

**Known gaps:**

- No reviewer assignment or duplicate-review protection (two experts can submit reviews for the same record simultaneously).
- No frontend locking to prevent stale updates if two experts open the same review queue item concurrently.

**Relevant code:**

- [expert.py](../backend/src/app/api/endpoints/expert.py)
- [crud/expert_review.py](../backend/src/app/crud/expert_review.py)
- [prediction_job.py — ensure_expert_review call](../backend/src/app/services/prediction_job.py)
- [frontend/src/pages/ExpertQueuePage.tsx](../frontend/src/pages/ExpertQueuePage.tsx)
- [frontend/src/pages/ExpertReviewPage.tsx](../frontend/src/pages/ExpertReviewPage.tsx)

**What to improve:**

- Add concurrent-submission protection (optimistic locking or a `reviewed_at IS NULL` guard).
- Add reviewer assignment (`claimed_by`) to prevent duplicate work across active agronomists.
- Add authorization tests: expert cannot review another expert's submitted review.

---

### 4.2 Alerts

**Status: Implemented**

**What works:**

- `GET /alerts` returns the authenticated user's last 20 alerts, ordered by creation date, including `id`, `prediction_id`, `kind`, `severity`, `title`, `body`, `is_read`, and `created_at`. Supports a `lang` query parameter and `Accept-Language` header — translations are applied via the `entity_translations` overlay.
- `POST /alerts/{alert_id}/read` marks an alert read (with ownership check).
- Alert kinds generated: `"review_verified"` (from expert review completion) and weather risk alerts (from the scheduled `POST /internal/cron/weather-risks` job). There is no separate "prediction low-confidence" alert kind.
- `GET /predictions/{id}` automatically marks any associated `review_verified` alert as read when the farmer views the prediction detail.
- Web `SideBar.tsx` exposes alert access/unread state; `AlertsPage.tsx` displays alerts.
- Mobile `AlertsScreen` shows all alerts with read/unread state, distinguishes expert alerts (shield icon) from weather/disease alerts (warning icon), and supports marking alerts read. Unread count is shown as a `Badge` on the bottom nav icon.
- `FarmerShell` loads alerts on startup and refreshes them on request.

**Known gaps:**

- Alerts are capped at 20; there is no pagination for older alerts.
- No alert pagination on either web or mobile.
- Duplicate alerts for the same `prediction_id` and `kind` are guarded in the expert review path but not in all alert-creation paths.

**Relevant code:**

- [alerts.py](../backend/src/app/api/endpoints/alerts.py)
- [mobile/lib/screens/alerts/alerts_screen.dart](../mobile/lib/screens/alerts/alerts_screen.dart)
- [frontend/src/pages/AlertsPage.tsx](../frontend/src/pages/AlertsPage.tsx)

**What to improve:**

- Add pagination to the alerts endpoint.
- Add a global duplicate-creation guard (unique constraint on `user_id + kind + prediction_id`).
- Add alert expiry and archival.

---

### 4.3 Admin metrics and monitoring

**Status: Implemented with drift monitoring**

**What works:**

- `GET /admin/metrics` returns:
  - `total_users`, `total_scans`, `completed_scans`, `queue_depth` (processing count).
  - `accuracy`: ratio of farmer-feedback marked correct (labeled as-is; not a validated model metric).
  - `failures`: `total_failed`, `failure_rate`.
  - `processing_duration`: `avg_ms`, `p95_ms`, `sample_count` (computed from stored `total_duration_ms` in result JSON).
  - `fallbacks`: recommendation fallback count and weather fallback count.
  - `expert_metrics`: total reviews, approved, overrides, pending, `validated_accuracy` (approve / decided).
  - `disease_distribution`: disease label → count.
  - `confidence_histogram`: High (≥75%), Medium (50–75%), Low (<50%) confidence bracket counts.
  - `drift`: rolling 7d/30d average disease confidence, 7-day low-confidence rate, pending retraining candidates count, expert correction rate.
- `AdminMetricsPage.tsx` queries this endpoint and renders charts (bar, pie via Recharts), model health panel, dataset summary, and MLOps export form.
- Model health is fetched from `GET /admin/models/health` and displayed in the admin page.
- Dataset summary from `GET /admin/dataset/summary` is rendered.

**Known gaps:**

- The `accuracy` field in the response mixes farmer-feedback accuracy with `validated_accuracy` from expert reviews; the `AdminMetrics` TypeScript type (`accuracy_rate_pct`) does not cleanly map to the backend response fields (`accuracy`, `expert_metrics.validated_accuracy`).
- P95 duration is computed by sorting all durations in Python; this does not scale.

**Relevant code:**

- [admin.py](../backend/src/app/api/endpoints/admin.py)
- [frontend/src/pages/AdminMetricsPage.tsx](../frontend/src/pages/AdminMetricsPage.tsx)
- [frontend/src/api/admin.ts](../frontend/src/api/admin.ts)

**What to improve:**

- Align TypeScript `AdminMetrics` type with the actual backend response shape.
- Use database-level aggregation (`percentile_cont`) for P95 instead of Python sorting.
- Add date/crop/model-version filters.
- Clearly label farmer-feedback accuracy vs. expert-validated accuracy in both API and UI.
- Add tests for empty data, missing result JSON, and database failures.

---

### 4.4 Admin configuration management

**Status: Mostly implemented**

**What works:**

- `GET /admin/config` reads `crop_routing_threshold` and `expert_escalation_cutoff` from `config.yaml` (mapped from `thresholds.crop_confidence` and `thresholds.disease_confidence`). Only these two threshold fields are exposed; other config fields are not surfaced through this endpoint.
- `PUT /admin/config` writes updated threshold values back to `config.yaml`, calls `pipeline.reload_config()` so the running FastAPI process picks up the change immediately, and publishes the updated thresholds to Upstash Redis REST under the key `sf:config:thresholds`.
- `AdminMetricsPage.tsx` does not currently expose a config edit form; the endpoints are available but no frontend UI renders them.

**Known limitation:**

- The ARQ worker process is always separate; it never picks up config changes from either path until restarted.

**Relevant code:**

- [admin.py — /admin/config](../backend/src/app/api/endpoints/admin.py)

**What to improve:**

- Implement a cross-process reload signal for the worker.
- Expose the config edit form in the admin UI.
- Add range validation and audit logging for threshold changes.

---

### 4.5 Model registry and promotion gates

**Status: Implemented**

**What works:**

- `GET /admin/models` lists all registered model versions from `model_registry.json`, including version history, metrics, active version, and promoted-by.
- `GET /admin/models/health` checks which configured models have their checkpoint and labels files present on disk. Returns `overall_status: "healthy"` or `"degraded"`, plus per-model status, file paths, active version, val/test accuracy, and training date.
- `POST /admin/models/promote` promotes a model version to active:
  - Enforces a minimum test-accuracy gate: rejects promotion if `test_acc < min_test_acc`.
  - Verifies that checkpoint and labels files exist on disk before writing.
  - Updates `model_registry.json` (marks all other versions as `"retired"`) and `config.yaml` atomically.
  - Calls `pipeline.reload_config()` to hot-reload the in-process FastAPI config.
  - Logs the promotion with `promoted_by` and timestamp.
- `POST /admin/models/rollback` rolls back the active model to a specified or most-recently-retired version:
  - Accepts `model_key` and an optional `target_version`; defaults to the most recently retired version if not specified.
  - Verifies the target checkpoint exists on disk before switching.
  - Updates `model_registry.json` and `config.yaml`, then calls `pipeline.reload_config()`.
- `AdminMetricsPage.tsx` queries `GET /admin/models/health` and renders a model health panel.

**Known gaps:**

- `reload_config()` only affects the FastAPI process; the ARQ worker needs a separate restart.
- No frontend form for triggering promotions or rollbacks; only the health panel is rendered.

**Relevant code:**

- [model_registry.py](../backend/src/app/api/endpoints/model_registry.py)
- [frontend/src/pages/AdminMetricsPage.tsx](../frontend/src/pages/AdminMetricsPage.tsx)

**What to improve:**

- Add a promotion form to the admin UI.
- Add cross-process worker reload.
- Add tests for promotion gating, missing files, and concurrent promotions.

---

### 4.6 MLOps dataset export & retraining lifecycle

**Status: Implemented (backend & frontend)**

**What works:**

- `GET /admin/dataset/summary` (and alias `/admin/mlops/summary`) returns total candidates, by-source counts (expert vs. farmer), by-status counts, and per-crop distribution.
- `POST /admin/dataset/export` (and alias `/admin/mlops/export`) builds, records, and provides exports:
  - Filters by source (expert, farmer), crop (case-insensitive), and candidate status with normalization (supporting `pending_review`, `approved`, `rejected`, `added_to_dataset`).
  - **Zero Data Leakage (Spatial Deterministic Split):** Candidates are split deterministically across `train`/`val`/`test` using SHA-256 partition hashing on `plot_id`. This guarantees plant rescans from the same field across multiple days never leak between training and evaluation sets.
  - **Replay Buffer Mixing:** Configurable `replay_ratio` (0.0 to 0.95, default 0.30) automatically mixes golden baseline archive samples with verified newly approved candidates to prevent catastrophic forgetting.
  - **Automatic EXIF Coordinate Scrubbing:** Anonymizes image metadata for farmer privacy.
  - Supports multiple archive formats: `PyTorch Folder` (`images/<split>/<class_label>/`), `JSON Manifest`, `YOLO`, `CSV`, and `TFRecord`.
  - Supports `raw` and `preprocessed` (224x224 normalized OpenCV) image targets.
  - Direct download options: delivers either a time-bounded Supabase Object Storage signed URL (`download_url`) or streams a direct ZIP file.
  - Provenance package: includes `metadata.json` (provenance block, split summary, export configuration, schema version) and a reproducibility `README.md`.
  - Supports Supabase storage paths and automatic `uploads/` prefix normalization to avoid missing asset paths.
- `GET /admin/dataset/exports` (and alias `/admin/mlops/exports`) returns full historical export runs tracked in the database, including timestamp, format, candidate count, split distribution, status, and download links.
- **Frontend Admin Metrics & MLOps UI (`AdminMetricsPage.tsx`):**
  - Interactive multi-tab layout:
    1. **Candidate Summary Tab**: overview cards showing total candidates, pending reviews, per-crop breakdown with status badges, and privacy/leakage architecture notes.
    2. **Dataset Export Tab**: filter controls for crop species, verification status, format, and image target; train/val/test split sliders with strict 100% sum validation; replay ratio slider; and one-click dataset export download.
    3. **Export History Tab**: audit table displaying previous export runs with date, candidate count, split summary, format, status badge, and direct download buttons.
  - All copy and labels are fully localized in English, Gujarati, and Hindi with localized error reporting.

**Known gaps:**

- Background asynchronous bundling for very large datasets (>5,000 images) can be offloaded to worker queues to avoid gateway timeout limits.

**Relevant code:**

- [mlops.py](../backend/src/app/api/endpoints/mlops.py)
- [frontend/src/api/admin.ts](../frontend/src/api/admin.ts)
- [frontend/src/pages/AdminMetricsPage.tsx](../frontend/src/pages/AdminMetricsPage.tsx)

**What to improve:**

- Validate `status` filter against the known `DatasetCandidate.status` enum.
- Surface missing image files as warnings in the export response metadata.
- Add training dataset size limits and authorization audit logging.
- Add tests for empty exports, missing files, invalid split totals, and unauthorized access.

---

### 4.7 Database purge and blob cleanup

**Status: Implemented — confirmation token and dry-run preview enabled**

**What works:**

- `DELETE /admin/purge` deletes all DatasetCandidate, ExpertReview, Recommendation, Feedback, Alert, Prediction, and Image records in transactional cascade order.
- Requires explicit confirmation token via body (`payload.confirmation`) or query parameter (`confirmation`): accepts `'DELETE'` or `'PURGE_ALL_DATA'`; rejects mismatch with HTTP 400.
- Supports `dry_run=true` query parameter: computes and returns record counts across all 7 target tables without deleting data.
- `DELETE /admin/blobs` removes unreferenced files from `data/uploads`, `data/processed`, and `data/audio`.
- Supports `dry_run=true` query parameter: returns orphaned file counts and size without unlinking files.
- Scheduled weekly cleanup (`purge_orphaned_blobs_cron`) runs every Sunday at 03:00 UTC via the ARQ worker. Files newer than 1 hour are preserved (grace period for in-flight predictions).
- All storage paths use `storage_relative_path()` for normalization, preventing double-slash or OS-separator mismatches.

**Known gaps:**

- No persistent audit log table recording who triggered purge/cleanup actions and when.

**Relevant code:**

- [admin.py — /admin/purge and /admin/blobs](../backend/src/app/api/endpoints/admin.py)
- [worker.py — purge_orphaned_blobs_cron](../backend/src/app/worker.py)

**What to improve:**

- Add an audit log table for admin data modifications and purges.
- Add tests using temporary directories for blob cleanup.

---

### 4.8 Admin user management and manual triggers

**Status: Implemented**

**What works:**

- `GET /admin/users` returns paginated list of registered users with search (name, email, phone) and role filtering (`farmer`, `expert`, `admin`). Returns total count, farm name/location, scan count, and registration date.
- `PATCH /admin/users/{target_user_id}/role` updates user role (`farmer`, `expert`, `admin`) with critical security guards:
  - **Self-demotion lockout prevention:** Administrators cannot demote their own account.
  - **Last-admin lockout prevention:** Rejects demoting the last active administrator on the platform.
- `POST /admin/weather-risk/trigger` manually invokes the proactive microclimate weather-risk evaluation task across all farms/plots for testing and verification without waiting for scheduled cron triggers.
- Frontend `AdminUsersPage.tsx` provides role management UI, user search, and role switching modal.

**Relevant code:**

- [admin.py — /admin/users, /admin/weather-risk/trigger](../backend/src/app/api/endpoints/admin.py)
- [frontend/src/pages/AdminUsersPage.tsx](../frontend/src/pages/AdminUsersPage.tsx)

---

## 5. Web Frontend

### 5.1 Routing, authentication, and role portals

**Status: Mostly implemented**

**What works:**

- Public routes: Landing (`/`), About (`/about`), Services (`/services`), Crops (`/crops`), Terms (`/terms`), Privacy (`/privacy`), Login (`/auth/login`), Register (`/auth/register`), Forgot Password (`/auth/forgot-password`), Reset Password (`/auth/reset-password`).
- Protected routes (wrapped in `AppShell` + `ProtectedRoute`): Dashboard, Scan, Processing, Result, History, Settings, Weather, Alerts, Farm Settings, Expert Queue, Expert Review, Admin Metrics, Admin Feedback, Admin Users.
- Current visual system uses Lucide React icons, sharp border radii (`rounded-sm`), border depth instead of drop shadows, an agricultural color palette, a diagnostic pipeline demo with Grad-CAM visualization, and skeleton loading states for asynchronous views.
- Terms of Service (`/terms`) and Privacy Policy (`/privacy`) pages fully integrated and linked in public footer.
- `ProtectedRoute` accepts two optional boolean props that gate routes by role:
  - `adminOnly` — allows `admin` **or** `expert` roles. Used for: `/admin/feedback`, `/admin/expert`, `/admin/expert/:id`.
  - `strictAdminOnly` — allows `admin` role only. Used for: `/admin/metrics`, `/admin/users`.
  - When neither prop is set, any authenticated user is admitted.
  - While auth state is loading, a skeleton loader is displayed instead of redirecting.
- `AuthContext` (`context/AuthContext.tsx`) provides the following to all consumers:
  - **State:** `user` (`Profile | null`), `token` (`string | null`), `isAuthenticated`, `isLoading`, `language`, `units`.
  - **Helpers:** `t(key)` translation function with compile-time type safety over 670+ keys, `setLanguage(lang)` (persists to localStorage and backend), `setUnits(units)` (localStorage only).
  - **Auth actions:** `signIn(identifier, password)`, `signUp(payload)`, `signOut()`, `refreshProfile()`.
  - The context does **not** expose `login()` or `logout()` — callers must use `signIn`/`signOut`.
- The sidebar (`Sidebar.tsx`) renders a role-aware navigation tree depending on role (`farmer`, `expert`, `admin`), embeds the compact `LanguageToggle` (Globe + 2-letter uppercase code) and `ThemeToggle`, and provides an in-sidebar notification panel for unread alerts.
- On 401, the shared API client automatically attempts a token refresh via the HttpOnly cookie. Deduplication prevents parallel refresh calls.

**Known gaps:**

- Farmer, expert, and admin experiences share most of the same shell; they are not distinct portals as described in the roadmap.
- Some pages render correctly for the wrong role if only URL-level protection is checked.

**Relevant code:**

- [frontend/src/App.tsx](../frontend/src/App.tsx)
- [frontend/src/components/ProtectedRoute.tsx](../frontend/src/components/ProtectedRoute.tsx)
- [frontend/src/context/AuthContext.tsx](../frontend/src/context/AuthContext.tsx)

**What to improve:**

- Define explicit role route maps.
- Add end-to-end authorization tests for all protected routes.
- Consider a dedicated expert shell to better separate the expert experience.

---

### 5.2 Web API client

**Status: Implemented**

**What works:**

- `client.ts` provides `request<T>()` and `requestBlob()` helpers.
- Base URL is resolved from `VITE_API_URL` env variable, defaulting to the current hostname on port 8000. localhost/127.0.0.1 in the configured URL are automatically replaced with the actual window hostname.
- All requests include `credentials: 'include'` for cookie-based refresh.
- Automatic token refresh on 401, with a deduplication promise and a `tokenRefreshed` browser event.
- `getWebSocketUrl()` constructs `ws://` or `wss://` URLs from the configured base URL.
- Typed API modules exist: `auth.ts`, `predictions.ts`, `farm.ts`, `expert.ts`, `alerts.ts`, `crops.ts`, `admin.ts`.
- Shared `types.ts` defines: `Prediction`, `Profile`, `Farm`, `Plot`, `WeatherData`, `AdminMetrics`, `FeedbackLog`.

**Known gaps:**

- `AdminMetrics` TypeScript type does not fully match the backend response (extra fields, missing `drift` block).
- No request timeout or network-level retry.

**Relevant code:**

- [frontend/src/api/client.ts](../frontend/src/api/client.ts)
- [frontend/src/api/types.ts](../frontend/src/api/types.ts)

**What to improve:**

- Add request timeout and retry configuration.
- Align `AdminMetrics` and other types with the actual backend response shapes.
- Consider generating types from an OpenAPI schema to keep them in sync.

---

### 5.3 Web weather page

**Status: Implemented**

**What works:**

- `WeatherPage.tsx` fetches weather data using the user's lat/lon from profile.
- Displays temperature, condition, humidity, and wind speed using the configured units. Pressure and cloudiness are **not** displayed.
- Shows the agricultural advisory text.
- Auto-translates the advisory when the user's language is Hindi or Gujarati, with an in-flight deduplication guard. Falls back to server-provided `translated_advisory` or `translations[lang]` before calling `POST /weather/translate`.
- TTS playback with pause/stop support. Fetches audio via `POST /tts`.
- Uses `translateWeather()` from `i18n/domain.ts` for condition labels.

**Known gaps:**

- No 5-day or extended forecast view.
- No explicit loading state between language switch and advisory translation.

**Relevant code:**

- [frontend/src/pages/WeatherPage.tsx](../frontend/src/pages/WeatherPage.tsx)

---

### 5.4 Internationalization

**Status: Implemented**

**What works:**

- English, Hindi (`hi`), and Gujarati (`gu`) catalogs (`i18n/en.ts`, `hi.ts`, `gu.ts`) are checked for key parity. Static UI localization remains incomplete because many page strings are inline.
- Strict compile-time key parity: `gu.ts` and `hi.ts` are typed as `Record<keyof typeof en, string>`, causing `tsc` to fail if any key is missing or mismatched.
- Redesigned `LanguageToggle` component supporting dropdown (Globe + 2-letter uppercase code `EN`/`GU`/`HI`), segmented pill, and icon-only variants with tooltips. Embedded in PublicNav, Sidebar, Footer, and all auth pages.
- Curated agricultural domain lexicon for crops, diseases, pests, severity levels, weather conditions, and alert titles (`i18n/domain.ts`) with runtime translation helpers (`translateCrop`, `translateDisease`, `translatePest`, `translateSeverityBucket`, `translateWeather`, `translateAlertTitle`).
- Language preference is persisted in `localStorage` and synced to the backend user profile via `updateProfile()` inside `AuthContext.setLanguage()`. On login, the language stored in the profile is loaded and applied.
- `t()` translation function and `language`/`units` state are provided via context.
- Backend translation service (`services/translation/service.py`) supports: `en`, `hi`, `gu`, `mr`, `te`, `ta` (Marathi, Telugu, Tamil) via `normalize_language_code`.
- Primary translation engine: IndicTrans2 dedicated microservice (`translate_batch_indictrans`) on GPU/Colab/HF Space.
- Fallback engine: HuggingFace Qwen LLM via nscale (`translate_batch_hf_fallback`) — used when IndicTrans2 server is unavailable.
- Both async (FastAPI) and sync (ARQ worker) variants are provided.
- Auto-translation at pipeline end for non-English requests: `translate_recommendation_sync()`.
- On-demand translation: `POST /predictions/{id}/translate?target_language=...` translates and caches in DB; returns from cache on subsequent calls.
- Weather advisory translation: on-demand via `POST /weather/translate` and inline via `GET /weather?language=...`.
- Mobile: `DomainTranslations` and `AppTranslations` provide full localized UI + domain labels in `en`/`hi`/`gu`.

**Relevant code:**

- [translation/service.py](../backend/src/app/services/translation/service.py)
- [translation.py endpoint](../backend/src/app/api/endpoints/translation.py)
- [frontend/src/i18n/](../frontend/src/i18n/)
- [mobile/lib/i18n/](../mobile/lib/i18n/)
- [mobile/lib/providers/locale_provider.dart](../mobile/lib/providers/locale_provider.dart)

**What to improve:**

- Expand mobile `DomainTranslations` vocabulary as new disease labels and pest names are added.
- Add coverage tests for translation service: batch, on-demand endpoint, HF fallback.
- Add error handling when both Google and HF translation fail for the same text.

---

### 5.5 Web Analytics & Telemetry (Vercel Web Analytics)

**Status: Implemented**

**What works:**

- `@vercel/analytics` integrated into the React SPA with `<Analytics />` mounted at root level inside `frontend/src/App.tsx`.
- Automatic edge tracking for page views, unique visitors, browser/device types, and client-side route transitions without cookies or third-party trackers.
- Dedicated type-safe telemetry module in `frontend/src/lib/analytics.ts`.
- Domain event instrumentation:
  - `scan_initiated` (leaf photo upload attempt, offline state, plot presence, language).
  - `offline_sync_completed` (count of offline scans uploaded).
  - `prediction_viewed` (crop, disease, confidence percentage).
  - `feedback_submitted` (farmer thumbs-up/down vote, crop, disease).
  - `expert_review_requested` (triage escalation to human experts).
  - `language_changed` (interface localization switches).
  - `auth_action` (login, register, logout).
- Strict zero-PII data privacy design (no passwords, emails, phones, or exact coordinates).

**Relevant code:**

- [frontend/src/App.tsx](../frontend/src/App.tsx)
- [frontend/src/lib/analytics.ts](../frontend/src/lib/analytics.ts)
- [frontend/src/pages/ScanPage.tsx](../frontend/src/pages/ScanPage.tsx)
- [frontend/src/pages/PredictionResultPage.tsx](../frontend/src/pages/PredictionResultPage.tsx)
- [frontend/src/context/AuthContext.tsx](../frontend/src/context/AuthContext.tsx)

---

## 6. Mobile Application

### 6.1 Entry point and authentication flow

**Status: Implemented**

**What works:**

- `main.dart` bootstraps `LocaleProvider` → `FieldnoteApp` → `AuthWrapper`.
- `AuthWrapper` reads `auth_token` from `SharedPreferences` on startup. If a token exists, it calls `getProfile()`; if the profile returns role `farmer`, `FarmerShell` is displayed. If role is anything else, the token is cleared and `LoginScreen` is shown with a "farmer access only" message.
- `LoginScreen` supports both login and registration in one screen:
  - Toggle between login/register modes.
  - Language selector (English, हिन्दी, ગુજરાતી) in the app bar.
  - Registration sends name, password, phone/email, location, language, and crop history.
  - A farmer-only badge explains why non-farmer roles are blocked.
- JWT access token is stored in `SharedPreferences` under `auth_token`.
- Logout clears the token from `SharedPreferences` and calls `widget.onLogout`.

**Known gaps:**

- `SharedPreferences` is not secure storage; token is stored in plaintext.
- Mobile does not implement token refresh; an expired token causes the user to be silently logged out on the next app launch.

**Relevant code:**

- [main.dart](../mobile/lib/main.dart)
- [auth_wrapper.dart](../mobile/lib/screens/auth/auth_wrapper.dart)
- [login_screen.dart](../mobile/lib/screens/auth/login_screen.dart)

**What to improve:**

- Migrate to `flutter_secure_storage` for token storage.
- Add refresh-token support so sessions survive the 30-minute access token expiry.
- Add registration field validation (name length, phone format, etc.).

---

### 6.2 Farmer shell and navigation

**Status: Implemented**

**What works:**

- `FarmerShell` provides a 5-tab `IndexedStack` + `NavigationBar` bottom navigation: Today, History, Weather, Farm, Alerts.
- On startup, loads history, profile, farm, weather, and alerts concurrently via `Future.wait()`.
- Locale changes (via `didChangeDependencies`) trigger an automatic weather reload.
- Connectivity listener (via `connectivity_plus`) drains the offline scan queue automatically when the device comes online; pending count is refreshed afterward.
- Modals are shown as `DraggableScrollableSheet` bottom sheets: `CreatePredictionSheet` → `ProcessingSheet` → `ResultDetailSheet`.
- Alerts tab shows a `Badge` with unread count on the navigation icon.
- All screens receive data from `FarmerShell` state; no screen fetches its own data independently.

**Relevant code:**

- [farmer_shell.dart](../mobile/lib/screens/shell/farmer_shell.dart)

---

### 6.3 Mobile API service

**Status: Implemented**

**What works:**

- `ApiService` is constructed with a platform-aware base URL:
  - `API_BASE_URL` environment variable if set.
  - `http://10.0.2.2:8000` for Android emulator.
  - `http://127.0.0.1:8000` otherwise.
- Authorization header (`Bearer <token>`) is sent on all authenticated calls.
- 15-second timeout on weather and TTS requests.
- Complete API coverage:
  - Auth: `login()`, `register()`.
  - Profile: `getProfile()`, `updateProfile()`.
  - Farm: `getFarm()`, `saveFarm()`, `createPlot()`.
  - Weather: `getWeather()`, `translateWeatherAdvisory()`.
  - Alerts: `getAlerts()`, `markAlertRead()`.
  - Predictions: `predictBytes()`, `getPrediction()`, `getPredictionRaw()`, `history()`.
  - Feedback: `submitFeedback()`, `requestExpertReview()`.
  - Translation: `translatePrediction()`.
  - TTS: `generateTTS()`.
  - WebSocket helper: `getWebSocketUrl()`.
- `predictBytes()` sends `plot_id`, `lat`, `lon`, `location`, and `language`.

**Known gaps:**

- No structured error parsing beyond throwing `Exception(message)`.
- No token refresh; an expired token causes all requests to fail with a 401.

**Relevant code:**

- [api_service.dart](../mobile/lib/services/api_service.dart)

**What to improve:**

- Add token refresh support.
- Add structured error types for network, authentication, and server errors.
- Add global request timeout (currently only applied to weather/TTS).

---

### 6.4 Text-to-speech service

**Status: Implemented**

**What works:**

- `TtsService` is a singleton `ChangeNotifier`.
- Primary: Microsoft Edge-TTS Neural voice engine (`gu-IN-DhwaniNeural`, `hi-IN-SwaraNeural`, `en-IN-NeerjaNeural`) via AI microservice `POST /tts` (with Google Cloud fallback). Returns studio audio decoded and played with `audioplayers`. Voice selection is handled server-side.
- Full 4-point advisory narration: narrates immediate action, recommended treatment with dilution dosage, long-term prevention, field monitoring, and safety disclaimer.
- Fallback: `flutter_tts` on-device engine. If `gu` locale is unavailable, tries `hi-IN`, then `en-US`.
- `cleanText()` strips markdown (bold, italic, headers, bullet syntax) before TTS.
- `DomainTranslations.normalizeLang()` maps language names/codes to normalized codes (`en`, `hi`, `gu`).
- Per-item play/loading state tracked by string ID (`isItemPlaying(id)`, `isItemLoading(id)`).
- `toggle(id, text, langCode, {api})` — play if not playing, stop if playing the same item, switch if playing different item. The optional `api` parameter is required to use the cloud path; omitting it forces on-device fallback.
- TTS is used in `ResultDetailSheet` (full recommendation) and `WeatherScreen` (advisory). Web `WeatherPage` also uses TTS via `POST /tts`.
- Backend `tts.py` caches audio by `sha256(lang_code + text)` in `data/audio/*.mp3` and mirrors to Supabase Object Storage. Cache hit returns the file immediately without re-synthesis.

**Relevant code:**

- [tts_service.dart](../mobile/lib/services/tts_service.dart)
- [tts.py](../backend/src/app/api/endpoints/tts.py)

**What to improve:**

- Add cache size and age management to `data/audio` (prevent unbounded growth).
- Add rate limiting on `POST /tts` to prevent abuse.
- Avoid generating duplicate audio for semantically identical but whitespace-different text.

---

### 6.5 Offline queue and synchronization

**Status: Mostly implemented**

**What works:**

- `SyncService` queues pending scans as `SyncQueueItem` JSON (base64 image bytes + filename + location + language + `plot_id` + lat + lon + timestamp + retry metadata) in `SharedPreferences` under key `pending_leaf_scans`.
- `pendingCount()` and `getPendingItems()` expose queue state.
- `drain()` iterates the queue, calls `predictBytes()` for each item, removes successfully uploaded items, and re-queues failed items with an incremented `retryCount` and `lastAttemptAt` timestamp.
- Exponential backoff is applied during `drain()`: delay = `min(300, 2^retryCount × 5)` seconds. Items still in their cooldown window are skipped until the next drain cycle.
- `FarmerShell` listens to `onConnectivityChanged` and calls `drain()` when a non-`none` connection appears.
- Pending count is shown in the Today tab stat card.

**Known gaps:**

- `SharedPreferences` is not a durable queue; storing large base64 images can cause serialization failures or storage exhaustion on low-memory devices.
- No visible per-item status (uploading, failed, retrying) in the UI.
- No maximum retry cap; a permanently failing item re-queues indefinitely (backoff reaches and stays at the 300-second ceiling).

**Relevant code:**

- [sync_service.dart](../mobile/lib/services/sync_service.dart)
- [models/sync_queue_item.dart](../mobile/lib/models/sync_queue_item.dart)

**What to improve:**

- Migrate to SQLite (`sqflite`) for queue persistence.
- Add a maximum retry attempt count after which the item is discarded or flagged.
- Show per-item upload status in the Today screen.

---

### 6.6 Today screen

**Status: Implemented**

**What works:**

- Displays live farmer name, current weather stats (temperature, condition, humidity), pending sync count, and the latest prediction result card.
- Provides navigation to scan, history, and weather.
- Logout button.

**Relevant code:**

- [today_screen.dart](../mobile/lib/screens/today/today_screen.dart)

---

### 6.7 Weather screen (mobile)

**Status: Implemented**

**What works:**

- Displays temperature, condition, humidity, and wind speed from the live backend weather response. `wind_speed_mps` (m/s) is converted to km/h (`× 3.6`) before display.
- Shows an agricultural advisory.
- Advisory translation: first checks `weather["translations"][langCode]`, then `_dynamicTranslatedAdvisory` (fetched via `POST /weather/translate`), then `weather["advisory"]` as final fallback.
- TTS play/stop for the advisory, using `TtsService`.
- Pull-to-refresh with `RefreshIndicator`.
- Locale-aware via `DomainTranslations` for condition labels.
- Shows a "Cached observation" indicator when `weather["cached"] == true`.

**Known gaps:**

- No explicit last-updated timestamp displayed for cached data beyond the "Cached observation" badge.

**Relevant code:**

- [weather_screen.dart](../mobile/lib/screens/weather/weather_screen.dart)

**What to improve:**

- Show the last-updated timestamp for cached weather data alongside the cached badge.

---

### 6.8 Mobile dependencies and build

**Status: Buildable**

**What works:**

- `pubspec.yaml` declares all required dependencies with compatible versions:
  - `flutter_tts: ^4.2.2`, `audioplayers: ^6.1.0`, `web_socket_channel: ^3.0.3`.
  - `connectivity_plus: ^6.1.4`, `image_picker: ^1.1.2`, `shared_preferences: ^2.5.3`.
  - `http: ^1.3.0`, `http_parser: ^4.1.2`.
- SDK constraint: `>=3.4.0 <4.0.0`.
- Flutter Material Design enabled.

**Known gaps:**

- No automated tests in the mobile project.
- `flutter analyze` has not been run as part of this assessment.

**What to improve:**

- Run `flutter analyze` and fix any lints.
- Add unit tests for `Prediction.fromJson()` covering all known response shapes.
- Add widget tests for key screens.

---

## 7. Scheduled Jobs and Infrastructure

### 7.1 Redis and ARQ worker

**Status: Implemented (dual-mode: synchronous default vs. ARQ task queue)**

**What works:**

- **Mode A: Synchronous / Production Cloud default (`REQUIRE_REDIS=False`):** Predictions execute synchronously via `run_pipeline()`, calling the unified AI microservice on Hugging Face Spaces (`https://maharsh8805-smart-farming-ai.hf.space`) directly. Caching and deduplication use Upstash Serverless Redis REST (`sf:dedup:{hash}`). No background polling worker is required, keeping memory usage minimal and avoiding persistent socket timeouts.
- **Mode B: Asynchronous ARQ task queue (`REQUIRE_REDIS=True`):**
  - FastAPI startup initializes an ARQ Redis pool (`core/arq.py`); stored in `app.state.arq_pool`.
  - `POST /predict` enqueues via `arq_pool.enqueue_job("process_prediction_job", ...)`. Returns `503` if pool is unavailable.
  - `worker.py` defines `WorkerSettings` with: `functions=[process_prediction_job]`, `max_jobs=2`, `job_timeout=900`, `max_tries=3`.
  - The `process_prediction_job` ARQ function runs `run_prediction_job()` in a thread executor to avoid blocking the async event loop.
  - Per-stage Redis pub/sub events are emitted and streamed over WebSocket.
- `GET /job/{job_id}` endpoint returns the ARQ job status (`complete`, `processing`, or `not_found`).
- Scheduled cron jobs in worker: `purge_orphaned_blobs_cron` (every Sunday at 03:00 UTC) and `evaluate_weather_risks` (06:00, 12:00, 18:00 UTC daily).

**Known gaps:**

- When running the ARQ worker process, it does not dynamically pick up `reload_config()` updates initiated from the FastAPI process without a worker restart.
- In ARQ mode, `max_tries=3` retries lack idempotency guards and may re-process an image, generating duplicate alerts or reviews.
- In synchronous mode (`REQUIRE_REDIS=False`), intermediate per-stage events are not published over WebSocket during execution.

**Relevant code:**

- [worker.py](../backend/src/app/worker.py)
- [core/arq.py](../backend/src/app/core/arq.py)
- [predict.py](../backend/src/app/api/endpoints/predict.py)

---

### 7.2 Storage and path management

**Status: Implemented**

**What works:**

- `core/paths.py` provides `ensure_storage_directories()`, `resolve_backend_path()`, `resolve_storage_path()` (with path traversal protection), and `storage_relative_path()`.
- Storage directories: `DATA_ROOT`, `UPLOAD_ROOT`, `PROCESSED_ROOT`, `AUDIO_ROOT` — all resolved from `settings`.
- Modular storage backend abstraction (`core/storage.py`):
  - `SupabaseStorageBackend`: Production default object storage client managing buckets on Supabase (`smart-farming-data-dev`) with time-bounded signed URLs (15-min expiry).
  - `LocalStorageBackend`: Local filesystem storage with direct file I/O and relative URL serving for offline development.
  - `S3StorageBackend`: Deprecated compatibility alias for `SupabaseStorageBackend`; it does not implement AWS S3.
  - `get_storage()` factory selects Supabase Object Storage (`"supabase"`; legacy alias `"s3"`) or local disk (`"local"`).
  - Presigned URL generation for secure client media access (`storage.get_url(...)` with configurable expiration).
  - Orphaned blob purge utility (`purge_orphaned_blobs`) supporting `dry_run` previews and configurable grace periods.

**Relevant code:**

- [core/paths.py](../backend/src/app/core/paths.py)
- [core/storage.py](../backend/src/app/core/storage.py)

---

### 7.3 Proactive weather risk alerts

**Status: Implemented**

**What works:**

- `weather/proactive.py` implements the proactive microclimate alert engine (`evaluate_weather_risks`).
- Iterates all registered farms and plots with valid coordinates, fetching 5-day / 3-hour forecasts from OpenWeatherMap (up to 40 periods).
- Evaluates 3 agronomic risk rules:
  - `weather_blight_risk`: High humidity (>75%) + warm temps (20–30°C) → Fungal blight prevention warning.
  - `weather_heat_stress`: Sustained ambient temperature >38°C for ≥3 periods → Irrigation and mulching warning.
  - `weather_flood_risk`: Cumulative rainfall >20mm within 24 hours → Drainage check warning.
- **24-hour unread deduplication (`_alert_exists`):** Suppresses creating duplicate unread alerts of the same kind for the same plot if one was generated within the previous 24 hours.
- **Multi-channel execution:**
  - ARQ cron: runs at 06:00, 12:00, 18:00 UTC daily in dedicated worker environments.
  - Serverless QStash webhook: `POST /api/v1/internal-cron/weather-risk` verified with `CRON_SECRET` for cloud production environments.
  - Manual admin trigger: `POST /admin/weather-risk/trigger` for on-demand evaluation and validation.

**Known gaps:**

- Risk rules use static thresholds; they are not tailored per specific crop variety or growth stage.
- OpenWeatherMap forecast API quota can be consumed rapidly on instances with hundreds of registered plots (no batch geocoding or spatial clustering).

**Relevant code:**

- [weather/proactive.py](../backend/src/app/services/weather/proactive.py)
- [internal_cron.py](../backend/src/app/api/endpoints/internal_cron.py)
- [admin.py — trigger_weather_risk_job](../backend/src/app/api/endpoints/admin.py)
- [worker.py](../backend/src/app/worker.py)

**What to improve:**

- Add spatial clustering to group nearby farm plots and avoid redundant forecast API calls for the same coordinates.
- Make risk rule thresholds crop- and phenology-aware (e.g. flowering vs. vegetative stages).
- Surface proactive alert metrics (total alerts triggered, plots scanned) in `GET /admin/metrics`.

---

## 8. Testing

**Status: Partial automated coverage**

**Existing tests (`backend/tests/`):**

| File | What it tests |
|---|---|
| `test_auth.py` | Auth utility functions: password hashing, token creation/decode, token type validation (access vs. refresh), invalid token rejection. |
| `test_api.py` | Health + crops endpoint; `_public_result` serialization (strips `_` keys and `leaf_crop`); predict requires auth; feedback schema validation; weather endpoint returns 200 with temperature; admin metrics returns expected shape. |
| `test_pipeline.py` | Full pipeline smoke test (skipped when test image is absent); also runnable as a standalone script to print detailed per-stage output. |
| `test_hf_recommendation.py` | HuggingFace recommendation service live integration (skipped when `HF_TOKEN` is absent; gracefully skips on 402 Payment Required). |
| `test_observability.py` | Context stage initialization; weather degraded-state handling; recommendation rule-based fallback tagging; confidence rating and uncertainty flags; pest detector unavailable tagging; pipeline provenance and schema-version assertions. |
| `test_storage.py` | Local storage save/read/URL/delete round-trip; Supabase storage client behavior; `get_storage()` factory. |
| `test_admin_users.py` | `GET /admin/users` list; `PATCH /admin/users/{id}/role` success, invalid role (422), self-demotion guard (400), last-admin demotion guard (400). |
| `test_media_auth.py` | `GET /predictions/{id}/media-url/raw` — owner allowed; stranger forbidden (403); expert allowed only when status is `pending_expert_review`; admin allowed for any scan. |
| `test_features_extended.py` | GeoJSON polygon validation: valid polygon, unclosed polygon rejected, out-of-bounds coordinates rejected; expert severity regex parsing for various string formats. |
| `test_batch2_features.py` | Unsupported crop gating, severity bucket calibration & healthy leaf suppression, pest status reliability & line 67 bug elimination, masked non-chemical advisory. |
| `test_rejection_cases.py` | Oversized files, invalid MIME/content-types, corrupted PIL decode bytes, quality rejection reasons (sharpness, lighting, no-leaf), near-tie diagnosis & expert review correction merge. |
| `test_password_management.py` | Change password, password reset full lifecycle with single-use token, anti-enumeration security. |

**Existing mobile tests (`mobile/test/`):**

| File | What it tests |
|---|---|
| `widget_test.dart` | App smoke test — builds `FieldnoteApp` and asserts `MaterialApp` is present. |
| `prediction_history_test.dart` | `Prediction.fromJson()` with full structured record; legacy flat-string crop/disease without `TypeError`; failed scan record parsed without crash. |
| `offline_queue_test.dart` | Offline scan SQLite queuing, FIFO draining via `SyncService`, and exponential retry backoff. |
| `remote_config_test.dart` | Supabase dynamic Remote Config fetching and `ApiService` runtime configuration. |

**Coverage gaps (no automated tests):**

- Image upload validation (oversized, wrong type, malformed bytes, duplicate concurrent).
- Preprocessing quality rejection paths.
- Expert review: authorization, state transitions, concurrent submission.
- Feedback review: persistence, duplicate guard, correction merge into prediction result.
- Farm/plot: ownership enforcement, geometry edge cases beyond polygon closure/bounds.
- Admin purge and blob cleanup.
- Admin config update: persistence and hot-reload.
- Model registry: promotion gate, missing files, concurrent promotion.
- RAG retriever: retrieval correctness, safety chunk always present, no-match path.
- Translation service: batch, on-demand endpoint, HF fallback path.
- MLOps export: empty dataset, missing image files, invalid split totals, format modes.
- History: ownership isolation, pagination boundaries.
- ARQ worker job: idempotency, retry behavior, event publishing.
- Mobile: `SyncService` drain logic, `TtsService` fallback.

**Recommended test order:**

1. Add endpoint tests for: prediction lifecycle, expert review, feedback review, alert endpoints.
2. Add service tests for: preprocessing rejection, RAG retrieval, recommendation fallback, translation batch/fallback.
3. Add model registry and MLOps export tests.
4. Add worker integration test (temporary Redis, mock pipeline stages).
5. Add mobile unit tests: `SyncService`, `TtsService`.
6. Add frontend TypeScript build and API contract smoke tests.
7. Add end-to-end test: upload → prediction complete → result readable.

---

## 9. Priority Improvement Plan

### Priority 1: Close security and reliability gaps

1. ~~Require a non-default `JWT_SECRET_KEY` at startup.~~ **Done** — `config.py` enforces production JWT key check on startup.
2. ~~Remove or guard the `X-User-ID` development fallback in `get_current_user`.~~ **Done** — restricted strictly to `DEBUG=True` / `ENVIRONMENT=test`.
3. ~~Set `secure=True` on the refresh-token cookie for HTTPS.~~ **Done** — `auth.py` sets `secure=True` when `ENVIRONMENT == "production"`.
4. ~~Database-backed refresh token rotation & reuse detection.~~ **Done** — `refresh_tokens` table with family revocation on reuse.
5. ~~Hardened Supabase Auth trigger.~~ **Done** — `handle_new_user()` with `search_path = ''`, force role 'farmer', no conflict escalation, in Alembic `0003_supabase_auth_sync.py`.
6. ~~Call `pipeline.reload_config()` from `PUT /admin/config`.~~ **Done** — `admin.py` calls `pipeline.reload_config()` on threshold updates and syncs to Upstash Redis REST (`sf:config:thresholds`).
7. ~~Eliminate all 268+ GitHub CodeQL Alerts down to 0~~ **Done** — zero alerts across 17 categories: sanitized logging (CWE-117), in-memory session caching (CWE-312/359), ReDoS fixes (CWE-1333), SSRF protections (CWE-918), stack trace suppression (CWE-209), path injection defenses (CWE-22/73), and code quality cleanup.

### Priority 2: Improve mobile & frontend robustness

1. ~~Replace `SharedPreferences` with SQLite for the offline scan queue to safely persist large raw image payloads.~~ **Done** — `OfflineQueueDb` SQLite storage with max 5-attempt exponential backoff.
2. ~~Preserve `plot_id`, lat, lon in queue items.~~ **Done** — `SyncQueueItem` persists `plot_id`, `lat`, and `lon`.
3. ~~Add bounded retry with exponential backoff in `SyncService.drain()`.~~ **Done** — exponential backoff with failure thresholds.
4. ~~Migrate JWT storage from `SharedPreferences` to `flutter_secure_storage`.~~ **Done** — secure mobile token storage with auto 401 refresh.
5. ~~1-Tap Guest Mode on mobile.~~ **Done** — `POST /api/v1/auth/guest` fast entry without mandatory signup.
6. ~~Remote Config via Supabase `app_config` table~~ **Done** — `RemoteConfigService` fetches `api_base_url` from Supabase and caches it locally.
7. ~~Keyless GIS field mapping via Leaflet~~ **Done** — replaced Google Maps with Leaflet and OpenStreetMap/Esri Satellite; added polygon vertex editing handles and in-place plot renaming.

### Priority 3: Expand test coverage & CI/CD Rigor

1. ~~Backend endpoint tests for: prediction lifecycle, expert review, feedback review, alert.~~ **Done** — 87+ core pytest tests.
2. ~~Automate QStash internal cron & signature verification tests.~~ **Done** — `test_internal_cron.py` covers 11 security scenarios.
3. ~~PostgreSQL service container in CI testing Alembic reversibility.~~ **Done** — `ci.yml` runs `alembic upgrade head -> downgrade base -> upgrade head`.
4. ~~Gate deployments on CI passing.~~ **Done** — `deploy_ai_service.yml` and `db_migration.yml` gated via `workflow_run`.
5. ~~Automated pre-migration `pg_dump` backup artifact.~~ **Done** — 7-day retention dump in `db_migration.yml`.
6. ~~Hardened MLOps weekly drift monitor.~~ **Done** — 90s Render warm-up curl, sample size $\ge 50$ gate, issue dedup via `label:mlops-drift`.

### Priority 4: Product and data quality

1. Expand the RAG knowledge base to cover all supported crops.
2. Merge approved feedback corrections into the public prediction result.
3. ~~Fix expert review severity parsing (accept numeric strings).~~ **Done** — regex extraction is tested and verified in `test_features_extended.py`.
4. Add server-side filters to `GET /history` (date range, crop, disease, status, plot).
5. ~~Remove hardcoded Warsaw default coordinates from `GET /weather` and `predict.py`.~~ **Done** — `weather.py` resolves coordinates from the user's farm profile or requires explicit `lat`/`lon`, and `predict.py` resolves Plot -> Farm -> `settings.DEFAULT_LAT`/`DEFAULT_LON` (`21.7645, 72.1519`).
6. Build the full MLOps retraining loop once dataset export is validated end-to-end.

---

## 10. Reference Documents

**Markdown documentation (`Docs/`):**

| Document | Description |
|---|---|
| [Architecture.md](Architecture.md) | System architecture overview — services, data flow, infrastructure. |
| [API_Specification.md](API_Specification.md) | Full REST API reference: endpoints, request/response schemas, auth. |
| [SRS.md](SRS.md) | Software Requirements Specification conforming to IEEE Std 830-1998. |
| [Design_Document.md](Design_Document.md) | System Design Document conforming to IEEE Std 1016-2009. |
| [Test_Plan.md](Test_Plan.md) | Verification plan and test execution matrix conforming to IEEE Std 829-2008. |
| [Auth_Roles.md](Auth_Roles.md) | Authentication flows and role-based access control rules. |
| [Config_Reference.md](Config_Reference.md) | Application configuration keys, defaults, and environment variables. |
| [DATASET.md](DATASET.md) | Dataset descriptions: crops, disease classes, image sources. |
| [Deployment_Guide.md](Deployment_Guide.md) | Deployment instructions for local, staging, and production environments. |
| [User_Manual.md](User_Manual.md) | Complete user and operator manual for Farmers, Experts, and Admins. |
| [Worker_Architecture_Runbook.md](Worker_Architecture_Runbook.md) | ARQ background worker architecture, Redis broker settings, and health monitoring. |
| [Backup_Restore_Runbook.md](Backup_Restore_Runbook.md) | Database disaster recovery runbook, automated backups, and SHA-256 verification. |
| [Incident_Runbook.md](Incident_Runbook.md) | Incident triage runbook, SEV classifications, and fast diagnosis checklists. |
| [mlops_training_guide.md](mlops_training_guide.md) | Model training workflow, evaluation criteria, and artifact management. |
| [MLOps_Retraining.md](MLOps_Retraining.md) | Automated retraining pipeline design and trigger conditions. |
| [Model_Cards.md](Model_Cards.md) | Model cards for crop, disease, and pest models (inputs, outputs, limits). |
| [Production_Readiness_Audit.md](Production_Readiness_Audit.md) | Security audits, CodeQL 0-alert verification, and hardening report. |
| [UI_UX_Spec.md](UI_UX_Spec.md) | Canonical UI/UX specification: screens, navigation flows, component guidelines. |
| [Supabase_Email_Templates.md](Supabase_Email_Templates.md) | Branded responsive email templates for signup, recovery, and invite flows. |
| [Terms_of_Service.md](Terms_of_Service.md) | User agreement, agronomic advisory disclaimers, and fair use terms. |
| [Privacy_Policy.md](Privacy_Policy.md) | Data privacy policy conforming to DPDP Act 2023 (India) and GDPR. |
| [Publication_Scope.md](Publication_Scope.md) | University publication scope charter and capstone project governance. |
| [report/README.md](report/README.md) | Academic IEEE report suite, LaTeX conference paper source, and screenshots. |
| [functionality-status.md](functionality-status.md) | This document — implementation status, gap analysis, and improvement plan. |

**Other files (`Docs/`):**

| File | Description |
|---|---|
| `report/main.pdf` | Compiled academic conference paper (IEEEtran format). |
| `report/main.tex` | Source LaTeX conference document with TikZ architecture figures. |

---

*AI-Powered Smart Farming — Functionality Status Reference*  
*Lead Developer & Model Architect: Manthan Kuvadiya*  
*Monorepo Repository: [github.com/manthan2876/Smart-Farming](https://github.com/manthan2876/Smart-Farming)*  
*Hugging Face Space: [Maharsh8805/smart-farming-ai](https://huggingface.co/spaces/Maharsh8805/smart-farming-ai)*  
*Last Updated: 27 October 2026*
