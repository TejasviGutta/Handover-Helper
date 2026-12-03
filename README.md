# Handover Helper

## Run the application with Docker Compose

Use Docker Desktop in Linux container mode or Docker Engine with Compose v2.
The first build needs access to Docker Hub, npm, PyPI, PyTorch and GitHub.
The first start also downloads the embedding model from Hugging Face and the
two Qwen model tags from Ollama. Allow about 5 GB for Qwen alone, plus images,
embedding cache, build cache and the document index. The existing Supabase
project must be reachable from both the browser and FastAPI.

### Environment variables

Compose reads one file: `.env` in the repository root, next to `compose.yaml`.
Create it with `Copy-Item .env.example .env` (PowerShell) or
`cp .env.example .env`. Git ignores it. Never commit it. Ask the project
owner for the Supabase values through a private channel.

| Variable | Required | Used by | Value |
| --- | --- | --- | --- |
| `SUPABASE_URL` | Yes | Frontend build and FastAPI | Project URL, `https://<project>.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` | Yes | Frontend build and FastAPI | Public publishable (anon) key |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | FastAPI only, at runtime | Backend-only service-role key. Keep secret. |
| `APP_PORT` | No | Nginx host port | Default `8080` |
| `OLLAMA_MODEL` | No | Learn | Default `qwen3:4b` |
| `GUIDE_OLLAMA_MODEL` | No | Guide generation | Default `qwen3:4b` |
| `QUIZ_LLM_MODEL` | No | Quizzes | Default `qwen3:4b-instruct` |

Compose stops with "required variable ... is missing a value" if a required
variable is unset. All three Supabase values must come from the same project.
The URL and publishable key are compiled into the frontend image as
`VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`. Run
`docker compose build frontend` after changing either. That key is public by
design, so the `SecretsUsedInArgOrEnv` build-check warning for it is
expected. The service-role key never enters an image. Compose sets the Ollama
URLs and `FRONTEND_ORIGIN` itself. Do not share the output of
`docker compose config`, because it expands the keys. Startup runs no
database migrations.

If you already run the app without Docker, `BackEnd/.env` holds the same three
Supabase variables. Instead of creating `.env`, you can add
`--env-file BackEnd/.env` after `docker compose` in every command below.
`FrontEnd/.env` (`VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`,
optional `VITE_API_URL`) is used only by `npm run dev` and is ignored by
Docker.

### First startup

1. Clone the repository and create `.env` as described above.
2. Build the images with `docker compose build`. The first build takes several
   minutes. The backend image is about 4 GB. To import an existing index
   (see "Document indexes"), do it now, before the backend first starts.
3. Start the CPU stack with `docker compose up -d`. Check
   `docker compose ps -a` and follow `docker compose logs -f model-init backend`.
   The initializer checks each configured tag and pulls missing models. Its
   successful exit is expected. FastAPI loads MiniLM before its health check
   passes. Nginx starts once the backend is healthy.
4. Open <http://localhost:8080>. Check <http://localhost:8080/api/health>.
   Nginx serves the React build, including deep links, and forwards `/api/`
   to the private FastAPI service. Only the frontend publishes a loopback port.
   Set `APP_PORT` if 8080 is occupied. If using Supabase email links, the
   deployment origin must already be allowed in the project's redirect settings.

### Document indexes

Documents, redacted text, conversations and knowledge gaps live in the shared
Supabase project. Each teammate sees the handovers their account can access,
on any installation. The Learn vector
index does not. It is a local Chroma database in each installation's `chroma`
volume. A new clone starts with an empty index. The repository never contains
an index: `chroma_data/`, its backups and `*.sqlite3` files are ignored. In
Learn, documents without local vectors show **Not indexed**, and questions
about them return "Document has not been indexed".

Choose one way to fill the index:

- **Index what you need (recommended for teammates).** Use the method under
  "Rebuild from authorized redacted text" below. It reads redacted text you
  are allowed to see from Supabase. No file needs to be copied and no
  service key is used outside FastAPI. New uploads are indexed automatically.
- **Import an existing index.** For moving one machine's own index into
  Docker, use "Copy an existing index" below. Do not send `chroma_data` to
  other people through chat or email. It contains redacted document text,
  and it only matches documents in the same Supabase project.

Never point two running backends at the same writable index.

**Copy an existing index.** Stop the local FastAPI process and all other
writers before taking a backup of the entire `chroma_data` directory,
including SQLite and segment files. Keep that backup. With the Compose backend
also stopped, import the quiescent directory into an empty Docker volume.
This PowerShell example mounts the source read-only and refuses to overwrite
an existing destination. A failed copy can leave a partial destination. Keep
it offline and use a fresh empty Chroma volume before retrying.

```powershell
$indexSource = (Resolve-Path ./chroma_data).Path
docker compose run --rm --no-deps -v "${indexSource}:/source:ro" backend sh -ec 'test -s /source/chroma.sqlite3 && test -z "$(ls -A /srv/chroma_data)" && cp -R /source/. /srv/chroma_data/ && diff -qr /source /srv/chroma_data'
```

**Rebuild from authorized redacted text.** When starting with a fresh volume
or migrating an incompatible index, retain the old directory and its backup.
Sign in, open Learn, and select **Retry indexing** on each required document
marked **Not indexed**, or call authenticated
`POST /api/learn/documents/{document_id}/index`. A short document indexes in
about a second. Verify each is indexed and
ask a document-backed question before retiring the old installation. Repeat
for other authorized handovers as needed. This path reuses saved redacted
text and stable chunk IDs. It requires no re-upload or bulk service-key script.

### Models, GPU and persistence

CPU mode is the default. Learn and guide generation use `qwen3:4b`. Quizzes
use `qwen3:4b-instruct`. The model variables in `.env.example` configure both
the pull step and their consumers. Ollama loads one model at a time. FastAPI
runs one worker for its embedded Chroma store and in-memory guide jobs.
On a host with NVIDIA container support, enable GPU access for Ollama with:

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d
```

If the CUDA runner crashes, use `docker compose up -d --force-recreate ollama`
without the GPU file and retry the request. Check `docker compose exec ollama
ollama ps` during inference for the active processor.

| Storage | Contents | Lifetime |
| --- | --- | --- |
| `chroma` | Local Chroma database and vector segments | Named volume |
| `embeddings` | MiniLM and Hugging Face cache | Named volume |
| `ollama_models` | Ollama manifests and model blobs | Named volume |
| Cloud Supabase | Auth, handovers, documents, conversations, gaps, guides and quizzes | Existing cloud project |

Use `docker compose down` to shut down and `docker compose up -d` to start
again with the same volumes. Use the same Compose files when restarting in GPU
mode. The `down -v` option deletes the named volumes. Download generated draft
PDFs while the generation job is active. Server restarts expire these jobs.
`down` and `up -d --no-build` keep the Chroma index, MiniLM cache and Qwen
models. The initializer finds the cached tags and pulls nothing. On CPU, the
first Learn answer after a restart takes about 50 seconds while the models
load. Later answers take about 6 to 15 seconds.

### Known issue: AI guide generation fails

AI guide generation currently fails before producing a PDF. The error is
"The AI returned a priority without matching evidence. Try generating again."
It has failed on every handover tested. Retrying does not help, because the
guide planner runs `qwen3:4b` at temperature 0 and gets the same output.

`generate_guide` in `BackEnd/app/guide_generation.py` asks the model for guide
sections and optional first-week priorities. Each priority must point to an
excerpt the model also placed in that priority's section. The model often
breaks this rule, and the validator then rejects the whole guide. The Docker
setup does not change this code. A fix is deferred. Until then, draft guide
PDF downloads cannot be tested. Learn, knowledge gaps and uploads do not use
this code and work normally.

### Troubleshooting

- For startup failures inspect `docker compose ps -a` and the failing service's
  logs. A model pull error blocks backend startup. Once connectivity is
  restored, rerun `docker compose up -d`. A registry EOF during build or pull
  requires connectivity to the registry's blob CDN as well as its API.
- If older documents appear without vectors, follow the import or authorized
  reindex procedure above. Never share a writable index between two backends.
- At startup the backend logs a Hugging Face warning about unauthenticated
  requests. The cached MiniLM model is still used and nothing is downloaded.
- For sign-in or handover loading failures, check the backend health URL,
  matching Supabase project values and browser network responses for `/api/`.
- Use `docker stats --no-stream` for live consumption and
  `docker system df -v` for image, volume and build-cache usage.

## Contacts map

Each handover page includes contacts with a name, email, role or team, and
responsibility notes. Uploading a document automatically extracts email-based
contacts locally before PII redaction. Table headers and labeled fields supply
roles and responsibilities, while local Presidio name detection can associate
names with nearby emails. Missing names use the email as their label, and missing
roles display "Contact". Review extracted fields for accuracy. Email links open
the user's mail application. Handover
participants and members can read contacts through the backend. App viewers
and members with viewer access cannot add, edit, or remove contacts.

Apply `BackEnd/supabase/migrations/202612020001_contacts_map.sql` before deploying
the contacts routes. It creates `public.contacts` with row-level security and
backend-only table access. All requests use the existing handover permission
checks. Updates and deletes require the current revision to prevent stale edits.
The migration creates a new table and leaves existing handover rows intact.
Then apply `BackEnd/supabase/migrations/202612020002_document_contacts.sql` to
add source document references and duplicate protection. Extraction preserves
existing contacts and manual corrections when the same email is found again.
Contact fields are stored separately from redacted document text and never sent
to the AI search index. Only new uploads populate contacts automatically.
Re-upload an older document to extract its contacts. Contact extraction failures
are shown on the upload page and do not discard a successfully saved document.

Handover Helper is a React/Vite application for transferring project knowledge. It includes authentication, a dashboard, and a quiz builder for creating editable knowledge checks from handover documents.

## Features

- Supabase sign-in and account creation
- Dashboard navigation
- Responsive quiz builder matching the existing application design
- Editable multiple-choice questions and correct-answer selection
- Browser-based draft saving and restoration
- Learner preview with scoring and retry support
- JSON quiz export

## Local setup

1. Open `FrontEnd` in a terminal.
2. Copy `.env.example` to `.env`.
3. Add the Supabase project URL and publishable key to `.env`.
4. Install dependencies and start Vite:

```powershell
npm install
npm run dev
```

Open the address printed by Vite. The quiz builder is available at `/create-quiz` and from the Quizzes card on the dashboard.

## Validation

```powershell
npm run lint
npm run build
```

Real `.env` files, dependencies, and generated build output are intentionally excluded from Git.

## Decision log and guide review API

The API uses the existing Supabase authentication and profiles. Apply
`BackEnd/supabase/migrations/202611150001_handover_workflow.sql` after the shared
handover schema is installed. This ZIP does not include that schema. The API
expects `public.handovers` to have a UUID primary key named `id` and text
columns `departing_employee` and `incoming_employee` containing the respective
users' Supabase Auth email addresses. Participant access matches confirmed
sign-in emails, ignoring case and surrounding whitespace. Decision and review
attribution use the authenticated account's UUID.

From `BackEnd`, install its `requirements.txt`, configure `SUPABASE_URL`,
`SUPABASE_PUBLISHABLE_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` in the backend
environment, then run `python -m uvicorn app.main:app --reload`. Open
`http://localhost:8000/docs`. Each route requires an
`Authorization: Bearer <Supabase access token>` header.

All routes below start with `/handovers/{handover_id}`. The outgoing owner,
successor, and admins can read records. Viewers with access can only read.

| Method and path | Behavior |
| --- | --- |
| `GET /decisions` | List decisions newest first. Use `offset` and `limit` to page results. |
| `POST /decisions` | Record a decision with `title`, `decision_date` (YYYY-MM-DD), and optional `details`. The API records the signed-in user as the author. |
| `GET /guide` | Get guide content, status, revision, and latest review metadata. |
| `PUT /guide` | The outgoing owner or an admin saves `content`. Send revision `0` to create the draft or the current revision to edit a draft or a guide with requested changes. |
| `POST /guide/submit` | The outgoing owner or an admin sends the current `revision` to start a review. |
| `POST /guide/review` | The successor or an admin can request changes with a comment. The departing employee approves the final guide, including a draft they submitted themselves. Send the current `revision` and the `outcome`. |

Use the returned revision for the next mutation. A stale revision or an
invalid transition returns HTTP 409. An approved guide is read-only.

Apply `BackEnd/supabase/migrations/202611160002_allow_departing_guide_signoff.sql`
after the initial workflow migration, before deploying departing-employee
approval. It updates the guide review constraint so the departing employee can
sign off on a guide they submitted.

For local development, run FastAPI on port 8000 and Vite on port 5173. Vite
forwards frontend API requests to FastAPI. In a deployed frontend, set
`VITE_API_URL` to the backend's HTTPS origin before building. Set
`FRONTEND_ORIGIN` on the deployed backend to the frontend's HTTPS origin.
Keep the Supabase service-role key in the backend's private environment.
