# Andaaz Se

**Preserving the stories, memories, and traditions behind every family recipe.**

Andaaz Se is a multimodal, AI-assisted family recipe preservation platform. It helps people turn informal cooking knowledge — an elder's recording, a short demonstration video, handwritten notes, photographs, or a written memory — into an editable, evidence-linked recipe.

Many family recipes are never written in standard cookbook form. Measurements may be expressed as “a little,” “as required,” “until golden,” “one handful,” or “according to taste.” Instructions may be spoken in Telugu, English, Telugu-English code-switching, or another regional language. The product is designed to preserve that source context instead of silently converting approximate family knowledge into invented precision.

## Why this project exists

Recipes are records of technique, memory, relationship, and place, but much of that knowledge remains undocumented:

- audio explanations that are never transcribed;
- cooking demonstrations that are never indexed;
- handwritten or photographed notes that remain isolated;
- approximate quantities that lose their original meaning when rewritten;
- uncertainty that is erased when a recipe is generated as a polished final answer.

Andaaz Se brings these memories together and presents structured ingredients, steps, evidence, warnings, missing information, and confidence for human review.

## Implemented product experience

The React application provides these user journeys:

1. **Browse and discover** seed recipes and a family recipe collection.
2. **Preserve a memory** by adding a title, family contributor, region, category, language, and optional notes.
3. **Supply evidence** by recording audio in the browser or selecting an existing audio file, cooking video, or photographs.
4. **Save a local draft** for browser-local collection management.
5. **Start live processing** to create a backend recipe, presign and upload media, register assets, and queue a processing job.
6. **Follow processing** by polling the current job state and reviewing stage, warning, and error information.
7. **Review the reconstruction** in an editable interface that separates source conversation, structured ingredients, steps, uncertainties, and evidence references.
8. **Verify and save** the recipe in the collection or keep it as a draft.

The browser stores recipe metadata and edits in `localStorage` under `ai_andaaz_se_recipes_v2`. Uploaded files are browser-local preview objects until they are transferred to S3 and registered with the backend. A terminal backend job may be restored after a refresh, and the frontend retrieves the generated recipe or evidence when the review/detail view is opened.

## Key capabilities

- Direct browser microphone capture and existing audio/video/photo selection.
- Presigned Amazon S3 uploads with server-side declared size and original filename metadata.
- Private media asset registration with S3 `HeadObject` verification.
- Mono 16 kHz FLAC audio preparation, FFmpeg chunking, and timestamped Whisper transcription.
- Independent transcription jobs for recipe audio and video audio tracks.
- Video inspection, bounded frame extraction, and timestamped visual observations.
- Image decoding and bounded preparation for visual analysis.
- Evidence aggregation that retains transcript segments and visual observations as separate references.
- Optional Groq-backed recipe generation grounded in existing evidence IDs.
- Explicit missing-information, uncertainty, warning, confidence, and review-status fields.
- SQLite persistence for recipes, media assets, transcription jobs, processing jobs, evidence, and generated output.
- Human review and editing before a recipe is marked verified.

## How the system works

```mermaid
flowchart TD
    U[User] --> FE[React + TypeScript UI]
    FE -->|Create and update recipes| API[FastAPI REST API]
    FE -->|Presign request| API
    FE -->|Presigned PUT| S3[Private Amazon S3 bucket]
    FE -->|Register uploaded object| API
    FE -->|Start processing| API

    API --> RW[In-process recipe worker]
    API --> TW[In-process transcription worker]

    RW --> REPO[SQLite recipe repository]
    TW --> TREPO[SQLite transcription repository]
    RW --> TRepo[Existing transcription jobs]
    RW -->|Reuse transcription worker| TW

    RW --> INSPECT[FFprobe media inspection]
    RW --> AUDIO[Audio preparation and FFmpeg chunking]
    RW --> VIDEO[Video frame extraction]
    RW --> IMAGE[Image validation and preparation]

    AUDIO --> ASR[Groq Whisper transcription]
    ASR --> TREPO
    TW --> ASR
    VIDEO --> VISUAL[Optional Groq visual analysis]
    IMAGE --> VISUAL

    TREPO --> RW
    VISUAL --> EVIDENCE[Evidence aggregation]
    ASR --> EVIDENCE
    EVIDENCE --> GENERATE[Optional evidence-grounded recipe generation]
    GENERATE --> REPO

    FE -->|Poll job status| API
    API --> REPO
    API -->|Recipe, evidence, warnings| FE
```

### Presentation layer

React 19, TypeScript, Vite, and Tailwind CSS provide the SPA. The main application state is implemented in `App.tsx`, with dedicated views for discovery, preservation, processing, review, and recipe detail. `localStorage` preserves metadata and edits across browser refreshes, while `MediaAsset.previewUrl` remains a temporary browser-only preview.

### API layer

FastAPI exposes versioned REST routes under `/api/v1`, Pydantic models validate request and response shapes, CORS is explicitly configured, and the interactive OpenAPI UI is available at `http://127.0.0.1:8000/docs`.

### Storage and persistence

Amazon S3 is used for uploaded source media. SQLite is the persistence layer for recipe records, assets, transcription jobs, processing jobs, evidence, and generated JSON. The default database file is `backend/data/transcriptions.sqlite3`; recipe tables share this existing file.

### Processing layer

Two Python `threading.Thread` workers start with the FastAPI application lifespan:

- a transcription worker claims audio/video transcription jobs;
- a recipe worker claims recipe jobs and coordinates modality-specific processing.

Both are in-process workers backed by SQLite transactions. They are not distributed queues. The implementation explicitly expects one Uvicorn process, because one worker thread of each type is started per process.

On graceful shutdown, each worker sets a stop event and waits for its active thread to finish.

## Multimodal processing architecture

### Audio

For a standalone transcription or an audio asset linked from recipe processing:

1. The backend verifies the S3 object exists, its content type is allowed, and its size is within configured limits.
2. A transcription or recipe worker downloads the source privately to a temporary directory.
3. FFprobe determines duration and stream eligibility.
4. FFmpeg normalizes the first audio stream to mono FLAC, with the configured sample rate and optional denoise/dynamic-normalization filters.
5. Short recordings remain a single provider-ready chunk. Longer recordings are split into bounded timeline windows with overlap.
6. Each chunk is submitted to Groq Whisper with verbose JSON and segment timestamps.
7. Provider results are reconciled by reconstructed timeline offsets. Exact boundary duplicates whose timestamps overlap are removed.
8. If timestamps are unavailable, the provider's text is retained without speculative overlap removal.
9. Warnings, missing intervals, provider/model metadata, chunk metadata, source language, and detected language values are persisted.

The defaults prepare mono 16 kHz FLAC, use 1-second overlap, and allow 128 chunks. Partial FFmpeg decoding may produce a `partially_readable_audio` warning and identify an unreadable tail rather than fabricating missing transcript text.

Transcription supports the configured Groq Whisper model IDs and a `language_hint` of `auto`, `te`, or `en`. The implementation does not call Groq's translation endpoint and does not claim universal language or regional-dialect coverage.

### Video

Recipe video processing performs independent video and audio work:

- FFprobe validates duration, dimensions, stream types, codec metadata, and audio presence.
- FFmpeg extracts periodic frames, scene-change frames, and key frames.
- Frame extraction is bounded by configured interval, scene threshold, and maximum frame count.
- Frames are deduplicated by content hash and near-identical timestamps.
- Timestamped frame evidence is temporary and is removed after provider processing.
- A video with an audio stream creates or reuses a transcription job.
- A video without an audio stream is marked as visual-only / silent.

The visual pipeline provides context such as visible ingredients, equipment, actions, stages, and appearance. It does not verify every on-screen action or infer hidden or off-screen information.

### Images

Registered images are:

- checked against supported image MIME types;
- decoded and inspected with FFprobe;
- checked for size, dimensions, pixel count, and declared content-type/codec compatibility;
- resized to a bounded JPEG analysis image;
- processed by the configured visual provider when enabled.

Prepared source and analysis files are temporary. HEIC/HEIF support depends on the local FFmpeg build being able to decode it.

### Evidence aggregation

Evidence is the bridge between raw modality output and generated recipe data. The repository retains:

- audio transcript segments with source audio ID, text, timestamps, language, and confidence;
- full transcript text when provider segments are unavailable;
- visual observations with source media ID, kind, label, description, confidence, and optional video timestamp.

Evidence aggregation does not silently collapse conflicting observations. A stable duplicate is removed only when its evidence ID/type/sample/time/text or description fingerprint is identical. Conflicting visual labels remain separate and generate a warning that human review is required.

### Recipe generation

When `RECIPE_GENERATION_PROVIDER=groq`, the backend sends aggregated evidence to a configured chat-completion model and validates the JSON against `GeneratedRecipe`.

The generation contract preserves:

- recipe name and language metadata;
- ingredients and optional quantity/unit/original-expression fields;
- numbered steps and optional original-language text;
- ingredients used and evidence IDs;
- confidence and estimated-step indicators;
- missing information;
- uncertainties and warnings;
- source media IDs;
- a review status of `needs_review` or `provisional`.

The provider prompt requires it not to invent ingredients, quantities, units, times, or actions. A post-generation validator rejects items without valid evidence IDs and rejects quantity/unit/original-expression values that do not appear in the cited evidence text or description. This is evidence grounding, not a guarantee of culinary correctness or semantic completeness.

With providers disabled, image and visual processing remains validated but produces no visual or recipe claims. The job becomes `partially_completed` rather than inventing observations or a recipe.

### Validation and persistence

Backend Pydantic schemas validate generated item structure. SQLite stores the latest terminal generated recipe and evidence in the recipe record. Processing jobs retain stage, status, result, warning, and error fields, and media assets retain their own integrity, processing status, metadata, and failure details.

Generated values and source evidence can be edited in the frontend. Human verification remains the authority for confirming the family's original recipe.

## Technology stack

| Area | Technology | Purpose |
|---|---|---|
| Frontend | React 19 | SPA views and interactive recipe workflow |
| Frontend language | TypeScript | Typed application services and models |
| Frontend build | Vite | Development server, SPA build, and assets |
| Frontend styling | Tailwind CSS | Shared design tokens and responsive UI |
| Frontend dev/prod server | Express 4 | SPA serving and optional legacy `/api/process-recipe` route |
| Backend | Python 3.11+ | Primary implementation runtime |
| Backend framework | FastAPI | Versioned REST API and OpenAPI UI |
| API data validation | Pydantic | Request, response, recipe, asset, and job schemas |
| ASGI server | Uvicorn | Local backend server |
| Storage | Amazon S3 | Private source-media storage |
| AWS SDK | boto3/botocore | Presigned PUT URLs and S3 object verification/download |
| Persistence | SQLite | Transcription, recipe, asset, evidence, and job records |
| Media tools | FFmpeg / FFprobe | Audio normalization, chunking, stream probing, frame extraction, image preparation |
| Speech provider | Groq | Whisper transcription |
| Visual provider | Optional Groq-compatible chat-completion model | Image/frame observations |
| Recipe provider | Optional Groq-compatible chat-completion model | Structured evidence-grounded recipe generation |
| HTTP provider client | httpx | Hosted provider requests |
| Testing | pytest | Backend unit and isolated integration coverage |
| Frontend validation | TypeScript `tsc --noEmit` | Static type checking |
| Package management | pip and npm | Backend and frontend dependencies |

The optional Express server and Gemini integration are separate from the main FastAPI workflow. The React UI contains an isolated legacy `POST /api/process-recipe` adapter, but the live preserve workflow in `App.tsx` creates and processes FastAPI recipes rather than calling this route.

## Repository structure

```text
Andaaz-Se/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI lifespan, middleware, routers
│   │   ├── api/routes/             # Health, upload, transcription, recipe routes
│   │   ├── core/config.py          # Environment-backed application settings
│   │   ├── schemas/                # Pydantic API and processing models
│   │   └── services/
│   │       ├── s3.py               # S3 client and presigned upload URLs
│   │       ├── audio_preparation.py
│   │       ├── transcription_provider.py
│   │       ├── transcription_worker.py
│   │       ├── transcription_repository.py
│   │       ├── visual_media.py
│   │       ├── visual_analysis.py
│   │       ├── evidence_aggregation.py
│   │       ├── recipe_generation.py
│   │       ├── recipe_processing_worker.py
│   │       ├── recipe_repository.py
│   │       └── recipe_assets.py
│   ├── tests/                      # Mocked unit/integration-style test modules
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx                 # Application state and live backend orchestration
│   │   ├── components/             # Views and shared UI components
│   │   ├── services/               # FastAPI client and backend recipe adapter
│   │   ├── types/recipe.ts         # Frontend domain types
│   │   ├── data/seedRecipes.ts     # Demonstration recipes
│   │   ├── assets/images/          # Bundled application imagery
│   │   └── index.css               # Tailwind imports and design tokens
│   ├── server.ts                   # Express/Vite server and legacy Gemini route
│   ├── vite.config.ts
│   ├── package.json
│   └── .env.example
└── README.md
```

## Backend API reference

The API prefix is `/api/v1` unless `API_PREFIX` is changed. The examples below use actual route and schema names rather than a separate generated contract.

### Health and uploads

| Method | Route | Purpose | Request / important response |
|---|---|---|---|
| `GET` | `/api/v1/health` | Process health | Returns `{"status":"ok"}` |
| `POST` | `/api/v1/uploads/presign` | Create a presigned private S3 PUT URL | Body: `filename`, `content_type`, `size_bytes`; returns `upload_url`, `object_key`, `method`, `expires_in`, `required_headers` |

Presign validation rejects unsupported MIME types, files above the general size limit, and images above `IMAGE_MAX_SIZE_BYTES`. The URL expires after `PRESIGNED_URL_TTL_SECONDS`. Upload metadata includes declared size and original filename. A basic presigned PUT validates those values only when the backend later performs `HeadObject`.

The frontend sends the file with `upload.required_headers`, including `Content-Type`, using an HTTP `PUT`. It does not expose the presigned URL in application logs or error details.

### Standalone transcriptions

| Method | Route | Purpose | Request / important response |
|---|---|---|---|
| `POST` | `/api/v1/transcriptions` | Queue an audio or video transcription | Body: `s3_key`, optional `language_hint` (`auto`, `te`, `en`); optional `Idempotency-Key`; returns transcription ID, status, timestamps, and `status_url` |
| `GET` | `/api/v1/transcriptions/{transcription_id}` | Retrieve a transcription job | Returns status, error fields, and the persisted transcript when complete |

Standalone transcription POST requests verify the object key, S3 existence, MIME type, and actual object size. The route returns `202` for a new job or `200` when an active job is reused. An idempotency key reused for a different request returns `409`.

### Recipes and media assets

| Method | Route | Purpose | Request / important response |
|---|---|---|---|
| `POST` | `/api/v1/recipes` | Create a recipe | Optional body: `recipe_name`; returns `201` with recipe/evidence/assets fields |
| `GET` | `/api/v1/recipes` | List non-archived recipes | Optional `limit` from 1 to 100; default 50 |
| `GET` | `/api/v1/recipes/{recipe_id}` | Retrieve a recipe | Includes assets, processing status, generated recipe, and terminal evidence |
| `PATCH` | `/api/v1/recipes/{recipe_id}` | Update the recipe name | Body must set `recipe_name` |
| `DELETE` | `/api/v1/recipes/{recipe_id}` | Soft archive a recipe | Returns `204`; source objects and evidence are retained |
| `POST` | `/api/v1/recipes/{recipe_id}/assets` | Register an uploaded S3 object | Body: `object_key`, `original_filename`; verifies S3 metadata before persistence |
| `GET` | `/api/v1/recipes/{recipe_id}/assets` | List registered assets | Returns asset integrity and processing metadata |
| `POST` | `/api/v1/recipes/{recipe_id}/process` | Create or reuse a processing job | Returns `202` for a new job or `200` for an active/reusable job |
| `GET` | `/api/v1/recipes/{recipe_id}/processing/{job_id}` | Poll a processing job | Returns status, stage, timestamps, error fields, and terminal result |

## Recipe and asset schemas

A `RecipeResponse` includes:

- `recipe_id`, `recipe_name`, timestamps, and `processing_status`;
- `media_assets`;
- `generated_recipe`;
- `evidence`;
- `archived`.

A generated recipe includes `recipe_name`, `languages_detected`, ingredients, steps, `missing_information`, `uncertainties`, `warnings`, `source_media`, and `review_status`.

Each ingredient may include `quantity`, `unit`, `original_expression`, confidence, and evidence IDs. Each step includes numbered instruction text, optional original-language text, ingredients used, evidence IDs, confidence, and `is_estimated`.

Evidence records include an evidence ID, evidence type, sample ID, text or visual description, timestamp/end time, language, confidence, kind, and label.

## Processing lifecycle

Recipe processing jobs use these statuses:

| Status | Meaning |
|---|---|
| `not_started` | No processing job is active or has begun |
| `pending` | Job is queued or waiting for a separate transcription job |
| `processing` | A worker has claimed the job |
| `completed` | Processing finished with no tracked modality/provider failures |
| `partially_completed` | Some evidence or processing succeeded; warnings or media/provider failures remain |
| `failed` | The job could not process or all modalities failed |

The frontend polls every two seconds while the processing view is open. Repeated network failures use bounded exponential backoff, and polling can be paused or resumed. Terminal results are fetched from `GET /api/v1/recipes/{recipe_id}` when review/detail is opened.

The worker recovers recipe jobs left in `processing` and transcription jobs left in `processing` when the application starts. The job becomes pending and stage metadata records that it was recovered after restart. A failed transcription does not discard successfully processed images or video evidence, and independent media modalities are not intentionally rolled back.

If a provider is disabled or unavailable:

- visual observations are not fabricated;
- recipe generation is skipped or marked with a warning/error code;
- the result may be `partially_completed`;
- `failed` is reserved for all modalities failing or an explicitly unrecoverable job state.

The frontend's generated-recipe notices display provider warnings, missing information, uncertainties, source media, and review status.

## Local setup

### Prerequisites

- Windows 11 or another supported Windows development environment.
- Python 3.11 or newer. The repository has a 3.14 virtual environment in the current workspace, and the code uses `StrEnum`, so Python 3.11+ is the minimum language baseline.
- Node.js with npm. Node 20 or newer is recommended; the frontend package does not declare an exact engine range.
- FFmpeg and FFprobe available on `PATH`.
- An AWS account, an S3 bucket, and configured AWS credentials with upload and read permissions for the upload prefix.
- A Groq API key only when transcription, visual analysis, or recipe generation is enabled.

Verify local media tools:

```powershell
ffmpeg -version
ffprobe -version
```

### Backend setup

From the repository root:

```powershell
cd backend
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If Python 3.14 is not installed, use an available supported Python 3.11+ interpreter instead, for example:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Configure AWS credentials through the AWS credential chain or a named local profile. Do not place access keys in `.env`. The configured profile needs permission to generate and complete `PutObject` operations under the configured upload prefix and `GetObject`/`HeadObject` access for backend processing. Use a private bucket and keep it out of browser/server logs.

Start the API from `backend/`:

```powershell
uvicorn app.main:app --reload
```

The API runs at `http://127.0.0.1:8000`; Swagger is at `http://127.0.0.1:8000/docs`.

### Frontend setup

In a second terminal:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

The Express/Vite development server is configured for port `3000` and is available at `http://localhost:3000`.

Set `VITE_API_BASE_URL` to the FastAPI origin, for example `http://127.0.0.1:8000`. The browser client automatically adds `/api/v1`.

The frontend can also be served or built with:

```powershell
npm run lint
npm run build
npm run preview
npm start
```

`npm start` serves the production Express server. Native TypeScript execution support varies by Node release; use `npx tsx server.ts` if needed.

## Environment configuration

Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env`. Never commit real credentials.

### Application and persistence

| Variable | Default | Purpose |
|---|---:|---|
| `APP_NAME` | `Andaaz Se API` | FastAPI application name |
| `API_PREFIX` | `/api/v1` | API route prefix |
| `LOG_LEVEL` | `INFO` | Backend log level |
| `CORS_ALLOWED_ORIGINS` | Localhost ports 3000 and 5173 | Browser origins allowed by CORS |
| `TRANSCRIPTION_DB_PATH` | `backend/data/transcriptions.sqlite3` | SQLite database path |

### AWS and S3

| Variable | Default | Purpose |
|---|---:|---|
| `AWS_REGION` | `ap-south-2` | S3 region |
| `AWS_PROFILE` | Local profile name | AWS SDK profile |
| `S3_BUCKET` | Configured private bucket | Upload and media download bucket |
| `S3_UPLOAD_PREFIX` | `uploads/` | Allowed upload object prefix |
| `PRESIGNED_URL_TTL_SECONDS` | `900` | Presigned PUT lifetime |
| `MAX_UPLOAD_SIZE_BYTES` | `524288000` | General upload/object limit |

Do not print or log credentials. The current implementation does not expose S3 deletion through the recipe API.

### Transcription and media

| Variable | Default | Purpose |
|---:|---:|---|
| `MEDIA_MAX_DURATION_SECONDS` | `3600` | Maximum media duration |
| `MEDIA_MAX_TEMP_BYTES` | `1073741824` | Temporary source-file cap |
| `MEDIA_DOWNLOAD_TIMEOUT_SECONDS` | `900` | S3 download limit |
| `MEDIA_PROBE_TIMEOUT_SECONDS` | `30` | FFprobe limit |
| `MEDIA_EXTRACT_TIMEOUT_SECONDS` | `1800` | FFmpeg extraction limit |
| `AUDIO_SAMPLE_RATE` | `16000` | Normalized audio sample rate |
| `AUDIO_CHANNELS` | `1` | Mono normalization |
| `AUDIO_CHUNK_MAX_BYTES` | `20971520` | Provider chunk byte limit |
| `AUDIO_CHUNK_MAX_DURATION_SECONDS` | `600` | Window duration |
| `AUDIO_CHUNK_OVERLAP_SECONDS` | `1.0` | Boundary overlap |
| `AUDIO_MAX_CHUNKS` | `128` | Maximum chunk count |
| `AUDIO_PREPARATION_TIMEOUT_SECONDS` | `1800` | Audio preparation limit |
| `AUDIO_DENOISE_ENABLED` | `false` | Optional FFmpeg denoise |
| `AUDIO_DYNAMIC_NORMALIZATION_ENABLED` | `false` | Optional dynamic normalization |
| `AUDIO_DURATION_TOLERANCE_SECONDS` | `0.25` | Tail recovery tolerance |
| `TRANSCRIPTION_WORKER_POLL_INTERVAL_SECONDS` | `1.0` | In-process worker poll interval |

### AI provider configuration

| Variable | Default | Purpose |
|---|---:|---|
| `GROQ_API_KEY` | unset | Groq credential |
| `GROQ_TRANSCRIPTION_MODEL` | `whisper-large-v3` | Whisper model |
| `GROQ_REQUEST_TIMEOUT_SECONDS` | `120` | Audio provider timeout |
| `GROQ_MAX_FILE_BYTES` | `25000000` | Per-chunk provider upload limit |
| `VISUAL_ANALYSIS_PROVIDER` | `none` | `none` or `groq` |
| `VISUAL_ANALYSIS_MODEL` | `qwen/qwen3.8-27b` | Visual chat-completion model |
| `RECIPE_GENERATION_PROVIDER` | `none` | `none` or `groq` |
| `RECIPE_GENERATION_MODEL` | `openai/gpt-oss-20b` | Recipe chat-completion model |
| `GROQ_CHAT_REQUEST_TIMEOUT_SECONDS` | `120` | Visual/recipe provider timeout |

### Image and visual configuration

| Variable | Default | Purpose |
|---|---:|---|
| `IMAGE_MAX_SIZE_BYTES` | `20971520` | Original image size |
| `IMAGE_MAX_PIXELS` | `50000000` | Image/video dimensions pixel limit |
| `IMAGE_MAX_DIMENSION` | `8192` | Maximum original image width or height |
| `VISUAL_FRAME_INTERVAL_SECONDS` | `10` | Periodic video sampling |
| `VISUAL_SCENE_THRESHOLD` | `0.35` | Scene-change threshold |
| `VISUAL_MAX_FRAMES_PER_VIDEO` | `24` | Frame extraction budget |
| `VISUAL_FRAME_MAX_DIMENSION` | `1024` | Bounded analysis dimension |
| `FFMPEG_BINARY` | `ffmpeg` | FFmpeg executable |
| `FFPROBE_BINARY` | `ffprobe` | FFprobe executable |

### Frontend configuration

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | FastAPI origin used before the `/api/v1` suffix |
| `GEMINI_API_KEY` | Optional server-side key for the legacy Express `/api/process-recipe` route only |
| `APP_URL` | Optional application URL metadata |

Do not prefix `GEMINI_API_KEY` with `VITE_`. The browser should not receive provider secrets.

## Running the full application

Run both terminals as separate processes:

```powershell
# Terminal 1: repository root
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

```powershell
# Terminal 2: repository root
cd frontend
npm run dev
```

Open `http://localhost:3000`, preserve a recipe, upload supported media, and use the processing and review views. If only the backend is needed, API documentation remains at `http://127.0.0.1:8000/docs`.

## Testing

The backend test suite uses temporary SQLite databases and mocked S3/provider behavior. It does not upload real media or require external provider credentials for the normal suite.

From `backend/`:

```powershell
python -m pip install -r requirements.txt
python -m pytest
```

Coverage includes:

- FastAPI health and upload routes;
- recipe CRUD, soft archive, asset registration, and processing job routes;
- standalone transcription routes and idempotency behavior;
- S3 URL and object metadata behavior;
- FFmpeg audio normalization, chunk overlap, and recovery;
- media size, stream, and duration validation;
- Whisper chunk parsing and overlap deduplication;
- transcription worker recovery and persistence;
- image and video frame validation;
- visual and recipe provider adapters;
- recipe modality orchestration and partial result behavior;
- SQLite repository persistence and interrupted-job recovery.

Verified baseline:

```text
104 backend tests passed
```

The frontend type check also passes:

```powershell
npm run lint
```

Some standalone scripts under `backend/tests/` are explicitly integration tools rather than pytest tests. They require AWS/Groq consent and credentials and send real media to external services. Do not run them with family recordings or private media without informed consent.

## Security and privacy

- Provider API keys are read from environment variables and must remain on the backend or local development machine.
- S3 uploads use presigned PUT URLs and a private bucket. Source objects are registered by S3 object metadata and `HeadObject`.
- Uploads are constrained by declared and actual size, allowed MIME types, and image/video limits.
- Temporary source media and FFmpeg/FFmpeg-derived files are processed in temporary directories and removed after their context exits where that service owns them.
- SQLite contains transcription text, evidence, media metadata, and processing records. Restrict database and temporary file permissions and use encrypted storage for sensitive family recordings.
- CORS allows configured local origins and credentials are not enabled in the FastAPI middleware.
- The current backend has no authentication or authorization model.
- Recipes are not assigned to authenticated owners, and the API exposes repository records by recipe ID.
- Recipe deletion is a soft archive. It does not delete S3 objects or purge transcripts/evidence.
- The app is appropriate for local or controlled deployment, but it is not an enterprise tenant isolation or end-to-end encrypted service.
- Visual and transcript providers receive media/evidence externally only when explicitly configured.
- Browser recipe data is stored in `localStorage`; it is not a secure archive and can be cleared or inspected by scripts running in that origin.

## Implementation status

### Implemented

- React preservation, collection, processing, review, detail, and printable UI.
- Browser-local recording and media preview.
- FastAPI recipe, asset, upload, transcription, health, and processing endpoints.
- Presigned S3 uploads and S3 metadata verification.
- SQLite persistence and interrupted-job recovery.
- FFmpeg/FFprobe media validation and preparation.
- Audio chunking and optional Groq Whisper transcription.
- Video frame extraction and image preparation.
- Optional Groq visual analysis.
- Optional evidence-grounded Groq recipe generation.
- Evidence and warning presentation in the frontend.
- Partial processing and human-review workflows.

### Integration and validation in progress

- Real-world Groq response compatibility should be validated with account-specific models and quotas.
- Telugu and code-switching quality depends on provider behavior and consented test recordings.
- HEIC/HEIF decoding depends on the installed FFmpeg build.
- S3 browser PUT behavior depends on bucket CORS and credentials outside the repository.
- Provider-level recipe accuracy remains subject to human review.
- The standalone external integration scripts are not exercised by the default unit suite.

### Future enhancements

- Broader regional-language and code-switching support.
- More robust multimodal evidence alignment and conflict resolution.
- Human-readable transcript editing and family-member correction.
- Recipe version history and change attribution.
- Authentication, user ownership, family sharing, and role-based access.
- Durable production job queues and multiple-worker support.
- Object lifecycle management and explicit retention/consent controls.
- Metrics, tracing, provider audit logs, and media-processing observability.
- Server-validated uploads or presigned POST policies to enforce uploaded byte counts.
- Translation and normalized-language metadata that do not alter original expressions.
- End-to-end backup, encryption, and recovery guidance for deployed installations.

## Contributing

Contributions are welcome in these areas:

- backend modality and provider adapters;
- evidence-grounded generation validation;
- transcript and recipe review UX;
- test coverage and synthetic fixtures;
- media format compatibility;
- privacy and deployed-data lifecycle controls.

Before a change:

1. Inspect the affected backend schema, route, and worker.
2. Add or update the smallest relevant pytest or TypeScript test.
3. Run `python -m pytest` and `npm run lint`.
4. Do not commit `.env`, credentials, private recordings, SQLite databases, or provider data.

## License

No license file is present in the repository, so a license has not been claimed or inferred by this README.
