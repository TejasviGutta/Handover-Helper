# Docker checkpoint

Core Dockerization is implemented on feature/dockerization. Docker Desktop
29.10.1 built both application images. Nginx, FastAPI and Ollama were healthy
at checkpoint time. The model initializer exited successfully.

## Resume on this machine

The stack uses the existing ignored BackEnd/.env. The built images and named
volumes are already present. From the repository root, reuse them with:

```powershell
docker compose --env-file BackEnd/.env up -d --wait --wait-timeout 480
curl.exe -fsS http://localhost:8080/api/health
```

Open http://localhost:8080. On a fresh checkout, copy .env.example to .env,
fill in the placeholders, then run:

```powershell
docker compose build
docker compose up -d --wait --wait-timeout 480
```

CPU is the default. On a configured NVIDIA host, use
`docker compose -f compose.yaml -f compose.gpu.yaml up -d` with the same
environment values. Use `docker compose down` to stop the stack and retain
the volumes. See README.md for existing-index import and reindex instructions.

## Verified

- CPU and GPU Compose configurations parse. GPU inference remains untested.
- Nginx served the production app at three deep links. The built frontend
  contains the publishable key. The service-role key is confined to FastAPI.
- Same-origin API health returned HTTP 200. Protected routes returned 401
  without credentials. Supabase Auth was reachable from the Compose network.
- Ollama provisioned qwen3:4b and qwen3:4b-instruct. Both occupy about 4.7 GiB
  together. MiniLM populated about 88 MiB in the embedding cache.
- A separate local smoke container verified extraction, PII redaction,
  vector retrieval and CPU Learn inference in 54.5 seconds. That run used
  synthetic text and its own Chroma volume. Its later guide and quiz results
  were pending at checkpoint time.
- Docker reported roughly 106 MB for the frontend image, 4 GB for the
  backend image and 9.21 GB for the Ollama image.

## Remaining verification

- Sign in with an authorized test account and verify handover loading,
  document upload, Learn memory and the knowledge-gap cycle, guide PDF
  download and quiz generation and completion. No authenticated test
  session was confirmed at checkpoint time.
- Verify persistence after restarting. The production Compose Chroma volume
  is initialized separately from the existing host index. The host index
  remains in place. Import it or reindex authorized redacted documents before
  expecting existing vectors in Compose.
- For the optional synthetic run, check the final results in
  %TEMP%/handover-docker-test.log. Its separate volume name is saved in
  %TEMP%/handover-docker-smoke-volume.txt.

The primary registry CDN reset some downloads on this machine. Pulling the
same image tags via mirror.gcr.io and tagging them locally allowed the
builds to proceed. Existing images can be reused until build inputs change.
