# KnowledgeHub AI — Project Context

> Purpose of this file: a portable memory snapshot. Upload it to any Claude session
> and the model will instantly know the architecture, decisions, and state of this
> project. Keep it updated when the pipeline changes.
>
> Last updated: 2026-12-14 (upgrade phases 1 and 2 on branch
> `claude/knowledgehub-upgrade-gjvyrp`: tests, evaluation harness, and the
> retrieval/answer-quality upgrade). The section "Upgrade, December 2026" below
> supersedes older statements further down where they disagree.

## What this project is

A RAG (Retrieval-Augmented Generation) document Q&A app, optimized for large legal
PDFs (e.g. a 400–500 page college constitution: acts, statutes, ordinances). Users
upload PDFs, the backend chunks them along legal section boundaries, embeds into
Postgres+pgvector, and a chat UI streams grounded answers with section + page citations.

- **Repo root:** `c:\Users\pvrk2\Data Science\KnowledgeHub AI`
- **Owner:** P. V. Rama Krishna Prasad (solo project)
- **Stack:** FastAPI + SQLAlchemy + Alembic + Postgres/pgvector (backend), React 19 + Vite + TypeScript + axios + react-markdown/KaTeX (frontend), Gemini `gemini-3.6-flash` for generation, local `BAAI/bge-small-en-v1.5` (384-dim) for embeddings.
- **Python env (dev machine):** conda env `knowledgehub` (Python 3.12) at `C:\Users\pvrk2\anaconda3\envs\knowledgehub`. It is now first on PATH, so bare `python` resolves to 3.12.13 — but a 3.14 without the deps also exists on this machine, so prefer the explicit path when in doubt (the stray `cpython-314` `.pyc` files are the scar from running under it).
- **Python env (hosted machine):** plain `backend/.venv` from `backend/requirements.txt`, created by `scripts/setup.ps1`. No conda on the target.


## Upgrade, December 2026

Work happens on branch `claude/knowledgehub-upgrade-gjvyrp`, one phase per pull
request, so `main` stays clean.

### Phase 1: measuring quality

- `backend/tests/`: pytest suite. Unit tests (chunking, parser, context builder,
  fusion, quote verification) need nothing. Tests marked `db` (`tests/test_api.py`)
  run the whole API against a real Postgres + pgvector database named by
  `TEST_DATABASE_URL`, with small fake models from `tests/conftest.py` (bag-of-words
  embedder, word-overlap reranker, an LLM that quotes the best passage), so they run
  offline in seconds. They are skipped when `TEST_DATABASE_URL` is unset. The `db`
  fixture drops and rebuilds the schema with the real migrations, so never point
  it at the real database.
- `backend/eval/`: `run.py` asks a question set (`questions.jsonl`) through the live
  API and reports hit@1/3/k, MRR, phrase recall, page-citation accuracy, quotes
  verified, not-found accuracy, false not-found rate and (optional) Gemini-judged
  faithfulness; results are saved to `eval/results/` and `--compare` diffs two runs.
  `generate.py` drafts questions from indexed chunks for a human to check. See
  `eval/README.md`.
- Fixed the `useDocuments.ts` lint error; `npm run lint` is clean.

### Phase 2: retrieval and answer quality

Pipeline now:

```
question + history
 -> query_service.plan: small talk skips search; follow-ups rewritten into a
    standalone question plus 2 rephrasings and keywords (Gemini fast model,
    JSON schema; rule-based fallback when Gemini is off or fails)
 -> retrieval_service.retrieve:
      vector leg per query (HNSW, ef_search 100, MIN_SIMILARITY prune)
    + keyword leg (OR'ed to_tsquery over the words, ts_rank_cd)
    + reference leg ("Section 12", "Ordinance 5" matched against section_title)
    -> RRF fusion -> cross-encoder rerank (bge-reranker-base, local, CPU)
    -> RERANK_MIN_SCORE gate: below it the question counts as not covered,
       Gemini is NOT called, and the answer lists the closest provisions
    -> +-1 neighbour expansion (is_neighbor = true)
 -> prompt: system prompt + mode (answer | dispute) + conversation rules,
    history sent as real chat turns
 -> Gemini with fallback chain (GEMINI_MODEL then GEMINI_FALLBACK_MODELS),
    retries on 408/429/5xx, clear 503 when every model fails
 -> verification_service: every quoted passage is matched against the
    retrieved chunks (word shingles), cited pages checked against source pages
```

- **Dispute mode** (`mode: "dispute"` on `/chat`): reads `DISPUTE_TOP_K` passages
  and answers as Issue / Relevant provisions / Conflicts and gaps / Position on
  each side / Conclusion from the documents.
- **SSE events** from `/chat/stream`: `status` (understanding, searching, writing),
  `query`, `sources` (with `confidence`), `delta`, `verification`, `done`, `error`.
  The stream opens its own DB session.
- **Ingestion**: PDF (with table extraction to Markdown and Tesseract OCR for
  scanned pages when Tesseract is installed), Word `.docx` (paragraphs and tables
  in order), `.txt` and `.md`. Duplicate files (same sha256) are not indexed
  twice. Documents carry `content_hash`, `file_size`, `file_type`, `page_count`,
  `warnings`; chunks carry `page_index` (physical PDF page, for opening the
  viewer at the right page; `page_start` stays the printed label).
- **Document API**: `GET /documents/{id}`, `/file` (inline, for the viewer),
  `/outline`, `/chunks?start&limit`, `PATCH` rename, `POST /reindex`, `DELETE`.
  `GET /info` reports models and switches to the UI.
- **Embedding column** is now dimensionless in the model. On startup
  `main.check_vector_dimension` resizes an empty column to the configured model,
  and refuses to start (with the fix in the message) when stored vectors have
  another size. `python -m scripts.reembed_all --rebuild` resizes and re-embeds.
- Migration `c71e2d9a4b01` (new document/chunk columns, backfills `page_index`);
  the embeddings migration now runs `CREATE EXTENSION IF NOT EXISTS vector`, so
  a fresh database (Docker, Supabase) needs no manual step.
- `MIN_SIMILARITY` default is 0.45: the reranker is now the main relevance
  gate, so the vector floor only trims obvious noise. A `.env` that still sets
  0.52 keeps working.

### Phase 3: chat history, dispute mode, sources, feedback, documents

- **Saved conversations**: tables `conversations` and `messages` (migration
  `d4f8a1c93e27`). `/chat` and `/chat/stream` save every exchange (unless
  `save: false`, which the evaluation harness sends) and return
  `conversation_id` and `message_id` (in the `done` event when streaming).
  Sending `conversation_id` without `history` makes the server use the saved
  turns as conversation memory. Answers keep their sources, quote check,
  query rewrite and confidence.
- **API**: `GET /conversations?q=` (search titles and messages),
  `GET/PATCH/DELETE /conversations/{id}`, `GET /conversations/{id}/export?format=md|docx`,
  `POST /messages/{id}/feedback` (rating 1, -1 or 0 to clear, optional
  comment), `GET /feedback` (counts plus recent "not helpful" answers, the best
  source of new evaluation questions). `conversations.user_id` is NULL until
  login (phase 4) fills it; `app/api/deps.current_user_id` is the hook.
- **Frontend**: chat history in the sidebar (drawer on phones) with search,
  rename and delete; New chat; Answer / Dispute analysis toggle; live stage
  text while searching; source pills open a viewer with the cited passage, the
  text around it and the original PDF page (`#page=` physical page); a badge
  showing how many quotes were found word for word, expandable per quote;
  thumbs up/down with an optional reason; copy; Word and Markdown export; Stop
  button. Upload accepts PDF, Word, .txt and .md and reports duplicates; each
  document card shows type, pages, sections, size and warnings, and can open
  the file, show its contents (section list linking to pages), rename, index
  again and delete (with confirmation). A banner appears when the server has
  no Gemini key.
- **Frontend tests**: `npm test` (vitest + Testing Library + jsdom), covering the
  streaming parser, chat flow, source viewer, ratings, history list and
  document actions.

### Phase 4: login, Docker, hosting

- **Login (optional)**: `AUTH_ENABLED` (off by default) and `SECRET_KEY`
  (32+ characters, checked at startup). Table `users` (migration
  `e9b2c7d15a48`), scrypt password hashes and HMAC-signed session tokens
  from the standard library (`app/services/auth_service.py`), sent as an
  HttpOnly cookie `kh_session` or `Authorization: Bearer`. Five failed
  logins per username (twenty per client address) in five minutes pause
  attempts. Roles: admin (documents, users, feedback report) and viewer
  (search, chat, own history). `app/api/deps.py` has `require_user`,
  `require_admin`, `current_user_id`; every router except health and auth
  needs a user when login is on. Conversations and feedback are per user.
  Endpoints: `GET /auth/session`, `POST /auth/login`, `POST /auth/logout`,
  `POST /auth/password`, `GET/POST /users`, `DELETE /users/{id}`.
  `scripts/create_user.py` makes accounts and resets passwords.
- **Frontend**: `components/auth/AuthGate.tsx` shows a sign-in screen when
  the server asks for one and returns to it on any 401; the sidebar shows
  the user with a sign-out button; viewers see a read-only upload page.
- **Files in the database (optional)**: `STORE_FILES_IN_DB` keeps a copy of
  each upload in table `document_files` (migration `f3a9d2b6c814`);
  `DocumentService.local_file` restores it to disk when the host wiped it.
  `StorageService.upload_dir` now reads `UPLOAD_DIR` on every use.
- **Docker**: `Dockerfile` (Node build stage, then Python 3.12 slim with CPU
  torch, Tesseract, models baked in unless `PRELOAD_MODELS=0`, non-root uid
  1000), `docker/start.sh` (waits for the database, `alembic upgrade head`,
  uvicorn on `$PORT`), `docker-compose.yml` (pgvector/pgvector:pg16 plus the
  app, volumes for data), `.env.docker.example`, `.dockerignore`.
  `docs/HOSTING.md`: own computer with Docker (recommended, optional
  Cloudflare Tunnel), Hugging Face Spaces with Neon or Supabase, other hosts.
- **Checked**: 60 backend tests and 11 frontend tests pass; migrations up,
  down and up again; the image built in the dev sandbox (with PyPI torch,
  as the CPU index and Hugging Face were blocked there) and ran its
  migrations against a pgvector container. Not checked: model download and
  serving inside the image, a real host.

### Phase 6: live on Vercel

Hosted on Vercel (team Ramu, project `knowledge-hub-ipu-agent`) with a
free Neon Postgres from the Vercel Storage tab. `vercel.json` defines two
services: `web` (Vite build of `frontend/`, SPA rewrite) and `api`
(`backend/main.py`, FastAPI, `/api/*`). See `docs/HOSTING.md` for every
environment variable.

- Models run through fastembed on ONNX Runtime by default
  (`services/onnx_models.py`, `MODEL_RUNTIME=onnx`); `MODEL_RUNTIME=torch`
  with `requirements-torch.txt` brings back sentence-transformers.
- Large uploads: the browser sends files over 3.5 MB in pieces
  (`PUT /api/documents/uploads/{id}/parts/{n}`, then `POST .../complete`),
  stored in the `upload_parts` table, because Vercel caps request bodies at
  4.5 MB. Small files still go to `/api/documents/upload` in batches.
- `PROCESS_INLINE`: index before answering the upload, since serverless
  work after a response may be cut off. The upload panel says "indexed"
  when the server returns finished documents.
- `RUN_MIGRATIONS_ON_START` runs `alembic upgrade head` under a Postgres
  advisory lock; `ADMIN_PASSWORD` creates the first admin when none exists.
- OCR is off on Vercel (no Tesseract).

### Phase 5: interface redesign

The whole frontend was redrawn as an annotated statute book: a grey desk,
one white sheet, ink text, seal blue `#2347A8` for actions and gold for the
law itself (quotes, page numbers). Answers and the rules are set in Source
Serif 4; the interface in IBM Plex Sans (both from `@fontsource`, Inter
removed). Dark mode follows the system.

- `index.css`: every colour, radius, shadow and timing is a token
  (`--desk`, `--sheet`, `--ink`/`-2`/`-3`, `--seal*`, `--gold*`, `--ok`,
  `--warn`, `--bad`, `--r-*`, `--shadow-*`, `--ease`, `--fast`, `--mid`).
  Small grey text (`--ink-3`) is at least 4.5:1 on every surface in both
  modes. Reduced motion is respected.
- `App.tsx`: two views, Ask and Library, both kept mounted. Sidebar holds
  the brand, the two views, recent questions (search, rename, delete with
  confirm), the signed-in user and the server status. Below 1024px the
  sidebar becomes a drawer behind a menu button. The landing page is gone
  (`components/landing/` removed): the empty Ask view is the start screen.
- Ask view (`ChatWindow`, `ChatMessage`, `ChatInput`): questions in sans,
  answers in serif, the sources as numbered margin notes beside each answer
  when the column is wider than 880px (container query), below it
  otherwise. The composer carries the Answer / Dispute analysis switch, the
  search scope and the send button. Word and Markdown export sit in the
  top bar. `sourceUtils.ts` strips repeated heading lines from note excerpts
  (`sourceExcerpt`) and joins PDF line breaks back into paragraphs
  (`reflow`) for the source viewer.
- Library (`UploadPanel`): one drop strip and a dense list, one row per
  document with its facts, "Ask about this" (scopes the Ask view to that
  file), open, contents, rename, index again and delete.
- Sign-in (`AuthGate`): a two-panel card.
- **Checked**: tsc, eslint and 11 frontend tests pass; screenshots at
  1440x900 and 390x844 in light and dark mode with headless Chrome.

## Architecture / pipeline (end to end) (before the upgrade)

```
PDF upload → file saved + Document(status="processing") committed → HTTP 200 in <1 s
  └─ BackgroundTask: PyMuPDF per-page parse → structure-aware chunking (legal headings,
     section titles, page ranges) → batched bge-small embeddings (batch 64, normalized)
     → commit per batch → status="ready" (or "failed" + error_message)

Chat question → bge query embedding (with bge query prefix) → HYBRID retrieval:
  vector leg (HNSW cosine, ef_search=100, MIN_SIMILARITY floor)
  + FTS leg (tsvector @@ plainto_tsquery, ts_rank_cd)  → RRF fusion (k=60) → top_k hits
  → ±1 neighbor expansion (single query) → context grouped into contiguous runs,
  overlap-deduped, ~30k char budget → prompt → Gemini → SSE stream
  (sources event first, then delta tokens, then done)
```

### Backend layout (`backend/`)

- `main.py` — FastAPI app with `lifespan`: warms the embedding model at startup and sweeps stuck `status="processing"` documents to `failed` (a restart kills in-flight BackgroundTasks). **Single origin:** `api_router` is mounted under `prefix="/api"`, then `frontend/dist` is mounted at `/` via `StaticFiles(html=True)` — so one process serves both halves and no CORS middleware is needed. Registration order is load-bearing (a root mount matches everything); the dist path resolves from `__file__`, not the CWD; the `is_dir()` guard skips the mount when there is no build, keeping `--reload` dev usable.
- `app/api/routes/`
  - `document.py` — `POST /documents/upload` (multi-file; registers rows, schedules `process_document` background tasks, returns immediately) and `GET /documents` (list, newest first).
  - `chat.py` — `POST /chat` (JSON `{answer, sources}`) and `POST /chat/stream` (SSE via StreamingResponse).
  - `search.py` — `POST /search` retrieval-only endpoint; returns similarity, section_title, page_start/end, text.
  - `health.py` — `GET /health`.
- `app/services/`
  - `document_service.py` — split API: `register_uploads(files, db)` (save file + `Document(status="processing")`, request session) and `process_document(document_id, file_path)` (background; opens its OWN `SessionLocal()`; parse → chunk → insert → embed in batches with per-batch commits so partially embedded docs are queryable → `ready`; on exception → `failed` + `error_message`).
  - `parser_service.py` — `extract_pages(path) -> [{"page_number", "text"}]` (PyMuPDF, per-page; PDF only). `_page_number(page, position)` prefers the **printed** page label from the PDF's `/PageLabels` (`page.get_label()`) and falls back to the physical position; only numeric labels are used, since `page_start`/`page_end` are integer columns, so roman front matter (`"iv"`) and compound labels (`"A-3"`) keep their physical index. **The real GGSIPU PDF has no `/PageLabels` at all (0 of 424 pages), so it is unaffected** — the change matters for PDFs that do declare them. Each page passes through `_clean_text`: superscript/subscript digits become `^n`/`_n` **before** NFKC (otherwise `x²` would silently flatten to `x2`), then NFKC folds ligatures (`ﬁ`→`fi`) and styled math glyphs (`𝑥`→`x`), the fraction slash becomes `/`, and glyphs in Unicode categories Cc/Cf/Co/Cn/Cs plus U+FFFD are dropped (private-use chars from embedded subset fonts are the usual mojibake source). Newlines/tabs are preserved — the heading regex depends on them.
  - `chunking_service.py` — **structure-aware** `chunk_pages(pages)`: joins pages with an offset→page table; `HEADING_RE` (module-level, `re.MULTILINE`) finds legal headings (CHAPTER/ARTICLE/PART/SCHEDULE with roman/arabic/letter numerals, STATUTE/ORDINANCE/ACT/REGULATION, `Section 12.`-style, `12. Numbered Clause` style; tails must look like titles, not sentences); sections between headings become chunks (`section_title`, `page_start`, `page_end`); sections >1800 chars get a 1200/200 sliding window with `"<title> (continued)\n"` prefixes; structural banners (heading with body <50 chars, e.g. "CHAPTER I") merge forward into the next section's first chunk. Legacy `chunk_text` kept as fallback.
  - `embedding_service.py` — `BAAI/bge-small-en-v1.5` singleton (`settings.EMBEDDING_MODEL_NAME`); **`embed_query(text)`** (adds the bge query prefix, normalized) vs **`embed_passages(texts)`** (batched, NO prefix, normalized). The asymmetry is the bge v1.5 convention — never prefix passages.
  - `retrieval_service.py` — hybrid: `_vector_candidates` (sets `hnsw.ef_search=100`, pool of `CANDIDATE_POOL=30`, then prunes below `MIN_SIMILARITY`), `_fts_candidates` (tsvector `@@ plainto_tsquery('english', q)` ordered by `ts_rank_cd`, also selects cosine distance so FTS-only hits carry real similarity), `_fuse` (RRF `1/(60+rank)` keyed by chunk id), `_expand_with_neighbors` (single OR'd-ranges query, dedup by `(document_id, chunk_index)`, neighbors inherit min parent distance, hits ordered first). Scope rules unchanged: `document_id` > `document_ids` (`[]` → `[]` instantly, `None` → whole DB).
  - `context_builder_service.py` — sorts chunks by `(document_id, chunk_index)`, groups contiguous runs into blocks headed `[Document: X | Section: Y | Page: n]` (or `Pages: a-b` when the block spans several), dedups the sliding-window overlap (longest buffer-suffix ≤300 chars that prefixes the next chunk), budget `CONTEXT_MAX_CHARS=30000`, truncation drops whole trailing runs. **A run never spans a section boundary** — it breaks on `section_title` change as well as on an index gap. This is load-bearing for citations: before that guard, neighbor expansion merged seven sections across three pages into one block labelled with only the first section title and the full 2-4 page span, so the model cited "p. 2-4" for a provision on p. 3.
  - `chat_service.py` — `chat()` (blocking) and `chat_stream()` (does retrieval/context/prompt/sources EAGERLY while the request DB session is alive, then returns a generator that only talks to Gemini). SSE frames: `sources` first (always), `delta` per token chunk, `done`, `error`. Sources include `section_title`, `page_start`, `page_end`.
  - `llm_service.py` / `providers/gemini_provider.py` — `generate` + `generate_stream` (`generate_content_stream`), model `gemini-3.6-flash`.
  - `storage_service.py`, `chunk_service.py` — file persistence; chunk row inserts (now carrying section/page metadata).
- `app/prompts/` — `templates.py` holds `SYSTEM_PROMPT`, written for legal-document Q&A (~1,250 tokens). Sections: **ROLE** (formal register; audience = administrators and legal staff), **READING THE CONTEXT** (documents the block-header format literally, and warns that `(continued)` markers are chunking artifacts and that blocks are in document order, *not* relevance order), **CITATION** (instrument + section + page), **ANSWERING** (direct answer → verbatim blockquote → citation → formal explanation, anchored by a placeholder skeleton), **LEGAL PRECISION** (preserve `shall`/`may`; reproduce dates, deadlines, amounts, quorums exactly and never compute or convert; state relative deadlines with their triggering event; always name the instrument because section numbers repeat across them; Act > Statute > Ordinance > Rule, conflicts presented rather than silently resolved; report provisos and commencement dates), **LIMITS OF THE CONTEXT** (flag cross-references to unretrieved provisions, flag truncated extracts, say plainly when the answer is absent), **RESTRICTIONS** (all facts from context, with one narrow exception — a general legal/academic term may be defined when visibly labelled `*General note (not from the documents): …*`, never to fill a substantive gap), **FORMATTING** (Markdown, blockquotes, and the LaTeX math rule). `prompt_builder.py` wraps system + context + question, unchanged.
- `app/models/` — `Chunk`: + `section_title` (String 300), `page_start`/`page_end` (Int), `text_search` (TSVECTOR, STORED generated `to_tsvector('english', text)`), GIN index `idx_chunk_text_search_gin`, HNSW index on `embedding Vector(384)`. `Document`: + `error_message` (Text). **`app/models/__init__.py` imports both models** — required so string-based relationships resolve when only one model is imported.
- `app/core/config.py` — new keys: `EMBEDDING_MODEL_NAME`, `BGE_QUERY_PREFIX`, `EMBED_BATCH_SIZE=64`, `RRF_K=60`, `CANDIDATE_POOL=30`, `CONTEXT_MAX_CHARS=30000`. **`MIN_SIMILARITY=0.52`** (retuned for bge geometry — relevant hits ~0.63–0.75, noise ~0.46–0.60; deliberately permissive because a blocked legit query is worse than one LLM call over weak context). `.env` also sets 0.52.
- `alembic/versions/` — 5 migrations; head `b3d1a7c42f10` (chunk metadata + tsvector generated column + GIN + documents.error_message).
- `scripts/reembed_all.py` — `python -m scripts.reembed_all` from `backend/`: re-embeds every chunk in pages of 500 (must run after any embedding-model change; old vectors don't error, they're just silently wrong).

### Frontend layout (`frontend/src/`) (before the Phase 5 redesign; see above)

- **Theme:** blue on white, with a matching blue-on-navy dark mode. All 18 colours are CSS custom properties in `index.css` (`:root` + a `prefers-color-scheme: dark` block) consumed by ~125 `var(--kh-*)` references, so a palette change is that one file. The accent `#0b63ce` is sampled from the university emblem. `--kh-success`/`--kh-danger` are real green/red again (the monochrome commit had flattened both to `#111111`, leaving failed and successful uploads distinguishable only by icon).
- **Brand:** `public/ipu-logo.png` (GGSIPU emblem, 1200×1056, transparent) — 44px in the sidebar, 120px on the landing hero, 34px in the topbar below 860px (where the sidebar hides), and the favicon. Expect the Devanagari rim text to be illegible at sidebar size; that is normal for a seal.
- `components/landing/LandingPage.tsx` — full-viewport hero (emblem, title, "Get started", three feature cards, health dot). `AppTab` is now `"landing" | "upload" | "chat"`, default `"landing"`, rendered as an early return so the shell does not compete with it. **Not persisted** — a reload always shows the hero, which is what you want when demoing. Clicking the sidebar brand or the topbar mark returns to it.
- `hooks/useDocuments.ts` — owns the session document list: membership = localStorage (docs uploaded from this browser), field values refreshed from `GET /documents` (server wins), polls every 2.5 s while any doc is `processing`. **Has a known eslint error** (`react-hooks/set-state-in-effect` at line 62) — `npm run lint` is not clean.
- `App.tsx` — uses the hook; upload no longer auto-switches to chat (user watches status flip to ready). The sidebar brand is a `<button>` containing spans, not `h1`/`p` (a button may only hold phrasing content); the page heading is the topbar `h1`. `.kh-workspace` is keyed on `activeTab` so the cross-fade replays on tab change.
- `components/upload/UploadPanel.tsx` — status badges per card (processing → spinner "indexing…", failed → alert icon + error tooltip); non-ready cards disabled; copy says "indexing in the background".
- `components/chat/ChatWindow.tsx` — streams via `streamChatMessage` into a growing assistant message (sources set on the `sources` event); falls back to non-streaming `sendChatMessage` once if the stream fails before any delta; typing indicator hidden once tokens flow.
- `components/chat/ChatMessage.tsx` — renders answers with `react-markdown` + `remark-math` + `rehype-katex` (KaTeX CSS/fonts bundled locally, no CDN). `normalizeMathDelimiters()` rewrites Gemini's `\( … \)` → `$ … $` and `\[ … \]` → `$$ … $$` first, because remark-math only parses `$` delimiters. **Source pills** dedup by section (not document) and render as structured JSX — `<span class="source-name">` (ellipsizes, `min-width: 0`) plus a solid-blue `<span class="source-page">` badge reading `Page 12` / `Pages 3–4`. The badge carries **`flex-shrink: 0`**, which is the whole fix: the page used to be the tail of one flat string inside a 260px pill with `text-overflow: ellipsis`, so it was always the first thing clipped. `uniqueSources()` now unions `min(page_start)`/`max(page_end)` across each dedup group — previously it kept only the best-scoring chunk and discarded the section's real span, so a section over pp. 11–14 could show a bare "Page 12" while the model had been handed `Pages: 11-14`.
- `services/api.ts` — `uploadDocuments`, `getDocuments`, `sendChatMessage`, `streamChatMessage(query, scope, {onSources, onDelta})` (fetch + ReadableStream + TextDecoder, frames split on `\n\n`; axios can't stream in browsers), `getHealth`. Base URL is `import.meta.env.VITE_API_BASE_URL || "/api"` — the fallback is what makes single-origin hosting work with no rebuild.
- `vite.config.ts` — dev proxy `/api/*` → `http://127.0.0.1:8000`, **prefix forwarded unchanged** (the `rewrite` was removed when the backend took ownership of `/api`), so dev and production hit identical paths.
- **Motion:** `kh-spin` (spinners), `kh-pulse` (thinking dots), plus `kh-rise` / `kh-fade` / `kh-emblem-in` for hero entrance, message bubbles, view cross-fade, and staggered source pills; hover lift on cards. A `prefers-reduced-motion` block collapses all of it, and `:focus-visible` rings were added because the `button` reset had stripped focus indication entirely (the app was not keyboard-navigable).

## How to run

**Hosted (one process, one port)** — `scripts\start.bat`, then <http://localhost:8000>.
FastAPI serves the API under `/api` and `frontend/dist` at `/`. Requires
`backend/.venv` from `scripts\setup.ps1`, so this does **not** work on the dev
machine (which uses conda) until that venv exists.

**Dev (two processes)**

```
# backend (from backend/; .env needs DATABASE_URL, GEMINI_API_KEY, APP_NAME, DEBUG, API_VERSION)
C:\Users\pvrk2\anaconda3\envs\knowledgehub\python.exe -m alembic upgrade head
C:\Users\pvrk2\anaconda3\envs\knowledgehub\python.exe -m uvicorn main:app --reload   # port 8000

# frontend (from frontend/)
npm run dev     # http://localhost:5173, proxies /api to 8000
```

Requires Postgres with `pgvector`. First backend start downloads bge-small (~130 MB) from HF.
After frontend changes, `npm run build` before using `start.bat` — it serves `dist`, not source.

See `README.md` for full new-machine setup (Python 3.12, Node 24, PostgreSQL 18 x64,
and the pgvector `vector.dll` copy trick that avoids building it with MSVC).

## Key decisions & gotchas

- **bge prefix asymmetry**: query embeddings get `BGE_QUERY_PREFIX`, passages never do — misuse silently degrades retrieval; that's why the service exposes only `embed_query`/`embed_passages`.
- **Changing embedding models** requires `scripts/reembed_all.py` (or re-upload); the 384-dim column matches bge-small AND MiniLM, so nothing errors — retrieval is just garbage until re-embedded.
- The FTS leg exists because exact references ("Section 42(3)", dates, ordinance numbers) are lexical; MIN_SIMILARITY prunes only the vector leg, so FTS-only hits still reach fusion.
- Background ingestion = FastAPI BackgroundTasks (in-process): fine solo, not a multi-user queue; `--reload`/restart kills in-flight jobs → lifespan sweep marks them failed.
- Heading regex was calibrated on synthetic text; **do one calibration pass on the real constitution PDF** (check `SELECT section_title, page_start FROM chunks ORDER BY chunk_index` after upload). Scanned/OCR PDFs without real newlines would defeat the line-anchored patterns.
- **The prompt and the context format are a contract.** `SYSTEM_PROMPT` documents the block-header format verbatim, so changing the header in `context_builder_service._render_run` (field names, page label, ordering) requires updating the READING THE CONTEXT and CITATION sections in the same commit, or citations silently degrade.
- **Math rendering**: the FORMATTING math rule tells Gemini to emit LaTeX in `$…$`/`$$…$$` and never raw unicode math symbols; the frontend renders it with KaTeX. Both halves are required — the prompt alone would show raw `\frac{}{}`, and KaTeX alone wouldn't catch unicode-glyph answers. Mid-stream, an unclosed `$$` shows as plain text until its closing delimiter arrives, then snaps to typeset math (expected, harmless).
- KaTeX pushes the JS bundle to ~648 kB (200 kB gzipped), past Vite's 500 kB advisory. Fine for a local app; code-split if it ever ships publicly.
- Old dev DB contains duplicate uploads of the same files (same filename, different document_ids) — retrieval showing "duplicate" rows is data, not a bug.
- Documents indexed **before** the parser normalization keep their old text; re-upload to clean up mojibake in existing chunks.
- No document delete endpoint yet; localStorage membership still defines the "session uploads only" scope. Files on disk and rows in Postgres are linked by no deletion logic at all, so they drift — `scripts/reset_data.py` clears both together.
- Secrets (`.env`) untracked; never re-commit them.
- **Route order in `main.py` is load-bearing.** `app.mount("/")` matches everything, so any new router must be included *before* it or it will 404.
- **No authentication anywhere.** `start.ps1` binds `127.0.0.1` deliberately; widening to `0.0.0.0` would let anyone on the network upload documents and read everyone else's.
- **Never add `--reload` or `--workers` to the hosted start command.** Reload kills in-flight ingestion `BackgroundTasks` mid-run (the lifespan sweep then marks them `failed`); extra workers each load their own copy of the model and cannot see each other's jobs.
- **torch must be installed from the CPU index before `requirements.txt`.** `sentence-transformers` depends on it, so installing the requirements file first resolves the CUDA build — 2–3 GB instead of ~200 MB. `requirements.txt` deliberately omits torch and says so at the top.
- Page numbers are the **printed** label when the PDF declares `/PageLabels`, else physical position. Labels are not guaranteed unique (front-matter "1" and body "1" can coexist), and existing chunks keep whatever was stored at ingest — re-upload to refresh.

## Git history (newest first)

- `e24de19` Serve the frontend from FastAPI and add Windows setup scripts (single origin under `/api` + `StaticFiles`, pinned `backend/requirements.txt`, `scripts/setup.ps1` + `start.ps1`/`start.bat`, `README.md`)
- `9d6fc1d` Add hybrid retrieval, streaming chat, and a blue/white redesign — this one commit absorbs the whole previously-uncommitted body of work: the large-legal-PDF optimization pass (bge-small embeddings, structure-aware chunking with section/page citations, hybrid RRF retrieval, background ingestion + `GET /documents` + polling UI, SSE streaming chat, migration `b3d1a7c42f10`), the math-rendering fix, the legal-domain prompt, and the 2026-08-07 redesign + page-number rework
- `7e9cc54` Support multi-file upload and cite real filenames instead of UUIDs
- `49bb7c2` Switch UI to monochrome black-and-white theme
- `7c81d53` Add chat retrieval scope: session uploads only vs whole database
- `dfcea69` Clean up repo: remove secrets/artifacts, dead code, fix prompt/serialization bugs
- `514ee12` Complete end-to-end RAG pipeline with Gemini integration
- `5699a30` Implement semantic retrieval with pgvector and HNSW indexing
- `28e2c38` / `ee47a43` Set up Alembic database migrations

## Verification history (2026-08-05)

All five optimization stages implemented and verified end-to-end on a live server:
upload returned in 0.11 s → background-indexed → hybrid search hit exact sections with
correct pages → `/chat/stream` streamed sources-then-deltas with a correct answer →
`/chat` fallback works → migration applied (head `b3d1a7c42f10`) → all 729 existing
chunks re-embedded → frontend `tsc` + production build clean.

Math rendering fix then verified with a generated math-rules PDF: Gemini emitted
`$$\frac{\sum(C_i \times G_i)}{\sum C_i}$$`, which rendered as 18 KaTeX nodes with no
raw LaTeX leaking, markdown lists/bold intact, and the same result over `/chat/stream`.
`_clean_text` unit-checked against ligatures, styled math glyphs, exponents, vulgar
fractions, private-use junk, U+FFFD, and control chars.

The legal-domain prompt was then verified on a 4-page constitution fixture (CHAPTER /
ORDINANCE / STATUTE / SCHEDULE headings, a 30-day deadline, a cross-reference to a
non-existent Section 45, an undefined "quorum", a CGPA formula). All seven behaviors
passed: verbatim quote with `Statute 7, Section 7 (…, p. 3)`; "30 days" reproduced with
its trigger event; `shall be appointed` preserved; a missing parking policy reported as
absent with the searched scope named; the quorum definition emitted as a labelled general
note; the unretrieved Section 45 explicitly flagged; LaTeX still emitted. Same shape over
`/chat/stream`.

## State as of 2026-08-07

The database was wiped clean (`scripts/reset_data.py`, added that day) and the **real
424-page GGSIPU compilation** re-uploaded and indexed — it is the only document in the
DB. Heading-regex calibration against it has **not** been done yet.

Redesign and page-number rework verified: `tsc -b` + production build clean; page labels
unit-tested against three generated PDFs (roman front matter, no labels, compound `A-1`)
and end-to-end through a real upload, where a section on physical page 5 printed "2"
correctly stored `page_start = 2`.

Single-origin hosting verified on the live server: `GET /` serves the built React app,
`/api/health` and `/api/documents` return 200, `/docs` renders, `/health` correctly 404s,
and `/api/chat/stream` produced `sources` → 11 × `delta` → `done` with correct citations
(so the root `StaticFiles` mount does not buffer or swallow SSE). Dev verified in
parallel: `localhost:5173/api/*` still proxies correctly with the rewrite removed.

`scripts/setup.ps1` has **never been run end to end** — its pieces are verified and it
parses clean, but the full run gets its first real exercise on the university PC.
`scripts/start.ps1` cannot run on this machine until `backend/.venv` exists (dev here
uses conda); its guard was confirmed to refuse cleanly.

## Possible next steps (not committed to)

- **Calibrate the heading regex against the real GGSIPU PDF** — check
  `SELECT section_title, page_start FROM chunks ORDER BY chunk_index`; the regex was
  tuned on synthetic text and this is the highest-value open item.
- Set up the university PC: run `setup.ps1` there for its first real test.
- Fix the `useDocuments.ts` eslint error so `npm run lint` is clean.
- Document delete endpoint / dedup of the old dev uploads
- Non-PDF formats (parser is PyMuPDF-only)
- Real task queue if it ever becomes multi-user
- Consider a manual page offset for PDFs that print page numbers but declare no
  `/PageLabels` — the GGSIPU compilation is exactly that case.
- Non-PDF formats (parser is PyMuPDF-only)
- Real task queue if it ever becomes multi-user
