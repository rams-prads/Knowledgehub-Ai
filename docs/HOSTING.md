# Hosting KnowledgeHub AI for free

KnowledgeHub runs as one Docker container (the UI and the API on one
port) plus a PostgreSQL database with the pgvector extension. Nothing in it
needs a paid service: the embedding and reranking models are open models
that run on the CPU, and answers come from the Gemini free tier.

The models need roughly 1.5 to 2 GB of memory, so very small free web
hosts (512 MB) are too small. Free plans also change often: check the
current limits on each provider's pricing page before you rely on one.

Before any of these, turn login on (section 4) so only the people you
create accounts for can read the documents.

## Live site: Vercel (what this project uses)

The repo deploys to Vercel as two services in one project (`vercel.json`):
the React app from `frontend/` and the FastAPI app from `backend/`, with
`/api/*` going to the backend. A push to `main` deploys to production; a
push to any other branch makes a preview.

What the Vercel setup changes, and why:

- **Models run on ONNX Runtime** (fastembed) instead of PyTorch, so the
  backend fits a serverless function. They download to `/tmp` on a cold
  start, which makes the first question after a quiet spell slower.
- **The reranker is the smaller `Xenova/ms-marco-MiniLM-L-12-v2`.**
- **Files are stored in the database** (`STORE_FILES_IN_DB=true`), because a
  function's disk is thrown away.
- **Uploads over 3.5 MB go up in pieces**, because Vercel refuses request
  bodies over 4.5 MB. The browser does this on its own.
- **Indexing runs during the upload** (`PROCESS_INLINE=true`), because work
  after a response is not guaranteed to finish. A function can run for 5
  minutes on the free plan, which is plenty for a rule book of a few
  hundred pages.
- **Migrations and the first admin are set up on start**
  (`RUN_MIGRATIONS_ON_START=true`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`).
- **OCR is off**: Tesseract is not available there, so scanned pages without
  a text layer are skipped with a warning. Index scanned books on a machine
  with Tesseract, against the same database.

Environment variables on the Vercel project:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Set by the Neon integration (Storage tab) |
| `GEMINI_API_KEY` | Your key, marked Sensitive |
| `GROQ_API_KEY` | Optional second model, used when Gemini is out of free quota; free key from console.groq.com, Sensitive |
| `SECRET_KEY` | A random value of 48+ characters, Sensitive |
| `ADMIN_PASSWORD` | The admin's password, Sensitive |
| `AUTH_ENABLED` | `true` |
| `ADMIN_USERNAME` | `admin` |
| `MODEL_RUNTIME` | `onnx` |
| `MODEL_CACHE_DIR` | `/tmp/fastembed` |
| `RERANKER_MODEL` | `Xenova/ms-marco-MiniLM-L-12-v2` |
| `PROCESS_INLINE` | `true` |
| `RUN_MIGRATIONS_ON_START` | `true` |
| `STORE_FILES_IN_DB` | `true` |
| `UPLOAD_DIR` | `/tmp/uploads` |
| `OCR_ENABLED` | `false` |
| `WARM_UP_MODELS` | `false` |

## Option 1: a college computer with Docker (recommended)

The most dependable free setup. Any always-on Windows, Mac or Linux machine
with 4 GB of RAM or more will do.

1. Install Docker Desktop (Windows, Mac) or Docker Engine (Linux).
2. In the project folder, copy `.env.docker.example` to `.env.docker` and
   fill in `GEMINI_API_KEY`, `AUTH_ENABLED=True` and a `SECRET_KEY`.
3. Start it:

   ```
   docker compose up --build -d
   ```

   The first build downloads Python, Node and the models (a few GB) and
   takes a while; later starts take seconds.
4. Create the first administrator:

   ```
   docker compose exec app python -m scripts.create_user dean --role admin --name "Dean"
   ```

5. Open http://localhost:8000 on that computer, or
   `http://<that computer's address>:8000` from others on the college
   network.

Documents, the search index and chat history live in Docker volumes, so
they survive restarts and rebuilds. To update after pulling new code:
`docker compose up --build -d` (the database is migrated on start).

**Reaching it from outside the college network.** A free Cloudflare Tunnel
gives the app an https address without opening router ports. Install
`cloudflared` and run `cloudflared tunnel --url http://localhost:8000` for
a quick temporary address, or set up a named tunnel in the free Cloudflare
Zero Trust plan for a permanent one. Keep login on when you do this.

**Backups.** Everything is in Postgres:

```
docker compose exec db pg_dump -U knowledgehub knowledgehub > backup.sql
```

## Option 2: Hugging Face Spaces + a free hosted Postgres

Fully online, nothing to keep running yourself. Hugging Face changed which
free Space types new accounts can create during 2026, so first check that
your account can create a free "Docker" Space on CPU hardware.

1. **Database.** Create a free Postgres project on [Neon](https://neon.com)
   or [Supabase](https://supabase.com). Both support pgvector (the app
   switches it on itself). Copy the connection string; it looks like
   `postgresql://user:password@host/dbname?sslmode=require`.
   Neon's free plan gives 1 GB per project, which holds thousands of pages
   of rule books, and pauses the database when idle (the first question
   after a pause takes a few extra seconds). Supabase pauses free projects
   after a period without use; you un-pause them from its dashboard.
2. **Space.** On huggingface.co choose New Space, SDK "Docker", hardware
   "CPU basic", visibility Private if you prefer.
3. **Settings.** In the Space's Settings, add these as Secrets:
   `DATABASE_URL`, `GEMINI_API_KEY`, `SECRET_KEY`, and as a Variable
   `AUTH_ENABLED=True`.
4. **Code.** A Space needs a short header at the top of its README. Push
   this repository to the Space with that header added:

   ```
   git remote add space https://huggingface.co/spaces/<you>/<space-name>
   git checkout -b space
   printf -- '---\ntitle: KnowledgeHub AI\nsdk: docker\napp_port: 8000\n---\n\n' | cat - README.md > README.tmp && mv README.tmp README.md
   git commit -am "Space header"
   git push space space:main
   ```

   The Space builds the Dockerfile (10 to 20 minutes the first time).
5. **First administrator.** Spaces have no console for running commands,
   so create the account from your own computer against the same
   database:

   ```
   cd backend
   set DATABASE_URL=<the same connection string>     (Windows; use export on Mac/Linux)
   python -m scripts.create_user dean --role admin
   ```

The Space's disk is wiped on every restart. The Docker image sets
`STORE_FILES_IN_DB=True`, so a copy of each uploaded file is kept in
Postgres and the source viewer and re-indexing keep working. Free Spaces
also go to sleep when nobody uses them for a while; the next visit wakes
them up (expect a minute or two).

## Option 3: any other Docker host

Any host that runs a Dockerfile and gives about 2 GB of memory works the
same way: set `DATABASE_URL`, `GEMINI_API_KEY`, `AUTH_ENABLED=True`,
`SECRET_KEY`, and `PORT` if the host chooses the port. The container runs
the database migrations itself before it starts serving.

## 4. Login

Login is off by default so local use stays simple. Turn it on whenever
anyone else can reach the app:

| Setting | Value |
| --- | --- |
| `AUTH_ENABLED` | `True` |
| `SECRET_KEY` | a long random value: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `SESSION_HOURS` | how long a sign-in lasts (default 12) |

The app refuses to start with login on and no proper `SECRET_KEY`.
Changing the key signs everyone out.

Roles:

- **admin**: everything, including uploading, renaming, re-indexing and
  deleting documents, reading the feedback report and managing users.
- **viewer**: searching, asking questions, and their own chat history.

Each person sees only their own chats. Manage accounts with
`python -m scripts.create_user <name> [--role admin] [--name "Shown name"]`
and `--reset-password`, or through the API (`/api/users`, admin only).
Passwords are stored as scrypt hashes; five wrong passwords for one
account pause sign-in attempts for that account for five minutes.

The evaluation harness signs in with a token:
`python -m eval.run --token <token>` (the token is returned by
`POST /api/auth/login`).

## Settings that matter for hosting

| Setting | Why |
| --- | --- |
| `STORE_FILES_IN_DB` | keep uploaded files in Postgres (on in the Docker image) |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` is about 10x faster on a small CPU, slightly less accurate |
| `RERANKER_ENABLED` | `False` saves memory and time on very small machines |
| `CORS_ORIGINS` | only if the UI is served from a different address than the API |
| `MAX_UPLOAD_MB` | upload size limit (default 100) |
