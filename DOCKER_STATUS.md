# Docker status

Dockerization is ready for team testing on CPU. It was verified with Docker
Desktop 29.10.1 on Windows on 2026-12-03 with a signed-in admin test account.
GPU inference remains untested. AI guide generation has a known application
issue that is deferred. See "Open items" below.

## Quick start for teammates

```powershell
git clone <repository-url>
cd Handover-Helper
git switch feature/dockerization
Copy-Item .env.example .env   # then fill in the three SUPABASE_ values
docker compose build
docker compose up -d --wait --wait-timeout 480
curl.exe -fsS http://localhost:8080/api/health
```

Open http://localhost:8080 and sign in with your own account. Your Learn index
starts empty. Use **Retry indexing** in Learn on the documents you need. See
README.md for the environment variable table, index options, GPU mode and
troubleshooting. Use `docker compose down` to stop and keep the volumes.
`down -v` deletes the index and model caches.

On the original development machine, the stack reuses `BackEnd/.env` by adding
`--env-file BackEnd/.env` after `docker compose`.

## Verified

- **Images and health.** Nginx, FastAPI and Ollama report healthy. The model
  initializer exits 0. Same-origin `/api/health` returns HTTP 200. Protected
  routes return 401 without credentials. The service-role key stays in FastAPI.
- **Migrated index.** The host `chroma_data` was imported into the `chroma`
  volume. The original remains in place, with a timestamped local backup that
  is not committed. The redacted collection held 20 vectors for 9 documents.
  Learn reports exactly those 9 as indexed. A question on a migrated 12-chunk
  PDF returned a grounded answer with 3 sources in about 62 seconds (cold).
- **Upload and indexing.** A synthetic text document was uploaded to a test
  handover. It was redacted and indexed as 3 chunks.
- **Learn, follow-ups and memory.** Answers were correct and cited sources.
  A follow-up using "it" was resolved from the earlier turn. After a page
  reload, the conversation kept its generated title and all messages.
- **Learn to Close the gaps to Learn.** A question the document cannot answer
  returned "insufficient information" and recorded an open gap. After the gap
  was answered, a new conversation answered from it and cited "Answered
  knowledge gap".
- **Restart persistence.** `docker compose down` followed by
  `up -d --no-build --wait` took 46 seconds. Chroma counts (23 redacted, 33
  legacy), conversations, messages and gap states were unchanged. Learn
  answered a follow-up in the old conversation in 48 seconds (cold).
- **Model caches.** Both Qwen tags stayed cached (about 4.7 GiB in total). The
  initializer pulled nothing on restart. The MiniLM cache stayed at 88 MiB.
- **PDF rendering.** `render_pdf` produced a valid PDF, including non-ASCII
  text, inside the backend image.
- **Reindexing.** **Retry indexing** (`POST /api/learn/documents/{id}/index`)
  indexed a previously unindexed document in about a second.
- **Clean clone.** A fresh clone of this branch contains no `.env`, index or
  database file. With `.env.example` copied to `.env`, the CPU and GPU Compose
  files parse and `docker build --check` passes for both Dockerfiles. The one
  warning is about the public publishable key build argument, which is
  expected. A full build from the clean clone was not repeated. The images
  were built from the same inputs.
- **Secrets.** Neither built image contains a `.env` or SQLite file. The
  `.dockerignore` files exclude `.env*`. `.gitignore` covers `.env` files,
  `chroma_data/`, Chroma backup directories and `*.sqlite3`.

## Open items

- **AI guide generation fails (fix deferred).** Every attempt on two handovers failed with
  "The AI returned a priority without matching evidence". A 4-line synthetic
  batch run inside the backend reproduced it: `qwen3:4b` returns a priority
  action whose required section does not contain that excerpt, and
  `generate_guide` rejects the whole guide. The planner runs at temperature 0,
  so retries repeat the failure. The guide code is unchanged on this branch.
  The draft PDF download therefore could not be tested end to end.
  No handover has an approved guide, so `/guide/approved.pdf` was not tested.
- Quiz generation and completion were not retested in this pass.
- Minor, not caused by Docker:
  - Learn sources show "Document" instead of the file name.
  - The gap notice reads "Question added to ." without the handover name.
  - Gap questions keep unresolved pronouns, such as "for it".
  - Presidio flagged one PERSON in a document that names no one.
- The backend logs a Hugging Face unauthenticated-request warning at startup.
  No download occurs.

The primary registry CDN reset some downloads on this machine. Pulling the
same image tags via mirror.gcr.io and tagging them locally allowed the
builds to proceed. Existing images can be reused until build inputs change.
