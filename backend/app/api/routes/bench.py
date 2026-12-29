"""Speed test: answer one question and report where the time went.

Admin only, and nothing is saved. GET so it can be opened in a signed-in
browser tab:

    /api/bench/ask?id=g01
    /api/bench/ask?id=g01&thinking=low&rewrite=groq&chain=groq,gemini,lite

Options (each overrides one setting for this request only):
    thinking  Gemini answer model's thinking level (minimal, low, medium, high)
    rewrite   on, off (rule-based), or groq
    chain     answer model order, e.g. groq,gemini,lite
    rerank    on or off
    pool      how many candidates the reranker reads
    top_k     extracts sent to the model
    mode      answer or dispute
    picker    on or off (a language model picks the passages)
    full      true returns the whole answer and what was read
    library   a trial index to search instead of the library ("clauses")
    main      another main Gemini model, e.g. gemini-3.8-flash
    claims    the claim check: off, smart or always
    effort    how long Groq thinks: low, medium or high

/api/bench/search?library=clauses compares searches with no model call.

/api/bench/batch?ids=e01,e02 runs several test questions in one go.

It runs the same code as a chat message, in one thread, so the overrides
reach every stage.
"""

import json
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core import tuning
from app.core.config import settings
from app.core.timing import clock
from app.database.database import get_db
from app.schemas.search import ChatRequest
from app.services import trial_library
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService

router = APIRouter(prefix="/bench", tags=["Speed test"])

# When this server instance started (this module loads at start-up).
INSTANCE_STARTED = time.time()

EVAL_FOLDER = Path(__file__).resolve().parents[3] / "eval"
QUESTION_FILES = [EVAL_FOLDER / "questions.ggsipu.jsonl", EVAL_FOLDER / "questions.everyday.jsonl"]

_chat_service = None


def chat_service():

    global _chat_service

    if _chat_service is None:
        # The chat route's instance, so model clients are shared.
        from app.api.routes.chat import chat_service as shared

        _chat_service = shared

    return _chat_service


def hindi_questions() -> list[dict]:
    """Questions of the set again in Hindi or Hinglish, with the same
    expected pages."""

    known = load_questions()
    lines = (EVAL_FOLDER / "questions.hindi.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]

    return [{**known[row["same_as"]], "id": row["id"], "question": row["question"]} for row in rows]


def load_questions() -> dict[str, dict]:

    questions = {}

    for path in QUESTION_FILES:

        if not path.exists():
            continue

        for line in path.read_text(encoding="utf-8").splitlines():

            line = line.strip()

            if not line or line.startswith("//"):
                continue

            item = json.loads(line)
            questions[item["id"]] = item

    return questions


def parse_event(raw: str) -> tuple[str, dict]:

    name = data = None

    for line in raw.splitlines():

        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])

    return name or "", data or {}


def pages_of(source: dict) -> set[int]:

    start, end = source.get("page_start"), source.get("page_end")

    if start is None:
        return set()

    return set(range(start, (end or start) + 1))


@router.get("/questions")
def questions():

    return [
        {"id": q["id"], "category": q.get("category"), "question": q["question"]}
        for q in load_questions().values()
    ]


BRIEF_LEAVES_OUT = {"q", "first_s", "rewrite", "kind", "again", "stages", "check"}

# Stop starting new questions this long into a batch; the host ends a
# request at 300 s.
BATCH_SECONDS = 235


class BatchRun:
    """One batch, worked through in its own thread. Browsers can send the
    same request twice, and every question costs free quota, so requests
    for the same batch share one run."""

    def __init__(self, wanted: list[str], pause: float, options: dict):

        self.wanted = wanted
        self.pause = pause
        self.options = options
        self.rows: list[dict] = []
        self.started = clock()
        self.finished = False
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):

        try:
            while self.wanted and clock() - self.started < BATCH_SECONDS:

                if self.rows:
                    time.sleep(self.pause)

                self.rows.append(self._row(self.wanted.pop(0)))

        finally:
            self.finished = True

    def _row(self, name: str) -> dict:

        try:
            full = ask(
                id=name, q=None, thinking=None, rewrite=None, rerank=None, pool=None,
                mode="dispute" if name.startswith("d") else "answer", full=True, **self.options,
            )
        except Exception as error:
            return {"id": name, "error": str(error)[:300]}

        server = full["server"] or {}

        return {
            "id": name,
            "q": full["question"],
            "s": round(full["total_ms"] / 1000, 1),
            "first_s": round((full["first_words_ms"] or 0) / 1000, 1),
            "model": server.get("answer_model"),
            "rewrite": server.get("rewritten_by"),
            "kind": server.get("kind"),
            "verdict": server.get("verdict"),
            "again": server.get("searched_again"),
            "stages": {k: v for k, v in (server.get("stages_ms") or {}).items() if v >= 300},
            "failed": [
                f"{e['event']}: {e['error'][:90]}" for e in server.get("events", []) if e.get("error")
            ],
            "error": full["error"],
            "check": full.get("check") and {k: v for k, v in full["check"].items() if k != "phrases_found"},
            "quotes": full["quotes"],
            "claims": full["claims"],
            "read": full["read"],
            "answer": full["answer"],
        }


_runs: dict[tuple, BatchRun] = {}
_runs_lock = threading.Lock()


@router.get("/batch")
def batch(
    ids: str = Query(max_length=600),
    pause: float = Query(default=2.0, ge=0, le=60),
    chars: int = Query(default=1500, ge=100, le=9000),
    chain: str | None = None,
    picker: str | None = None,
    top_k: int | None = Query(default=None, ge=1, le=20),
    library: str | None = Query(default=None, max_length=40),
    main: str | None = Query(default=None, max_length=60),
    claims: str | None = Query(default=None, pattern="^(off|smart|always)$"),
    effort: str | None = Query(default=None, pattern="^(low|medium|high)$"),
    again: int = 0,
    brief: bool = False,
):
    """Several test questions one after the other, each cut down to what a
    person needs to judge the answer, one JSON line per question as it is
    answered:

        /api/bench/batch?ids=e01,e02,e03

    Questions whose id starts with d run in dispute mode. pause spaces them
    out for the free per-minute limits. Any left when time runs out are
    listed on the last line. Asking for the same batch again shows the same
    results; add again=1, again=2 ... to run it afresh. brief leaves out the
    question and the timings of each stage."""

    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    options = {
        "chain": chain, "picker": picker, "top_k": top_k, "library": library, "main": main, "claims": claims,
        "effort": effort,
    }
    key = (tuple(wanted), *options.values(), again)

    with _runs_lock:

        run = _runs.get(key)

        if run is None:
            run = _runs[key] = BatchRun(list(wanted), pause, options)

    def lines():

        sent = 0

        while True:

            finished = run.finished

            while sent < len(run.rows):
                row = dict(run.rows[sent])
                row["answer"] = (row.get("answer") or "")[:chars]

                if brief:
                    row = {k: v for k, v in row.items() if v and k not in BRIEF_LEAVES_OUT}

                yield json.dumps(row, ensure_ascii=False) + "\n"
                sent += 1

            if finished:
                break

            time.sleep(0.5)

        yield json.dumps({"left": run.wanted, "batch": "finished", "total_s": round(clock() - run.started)}) + "\n"

    return StreamingResponse(lines(), media_type="text/plain; charset=utf-8")


class PoolReader:
    """Takes the place of the passage picker and keeps what it was given."""

    def __init__(self):
        self.chunks = []

    def pick(self, plan, chunks, limit, timer=None, notes=""):

        from app.services.passage_picker import Picked

        self.chunks = list(chunks)

        return Picked("not_found", [], [])


def first_right(item: dict, chunks) -> int | None:
    """Where the first passage with the answer stands: it is on an expected
    page and holds one of the expected phrases."""

    from app.services.verification_service import normalise

    pages = set(item.get("expected_pages") or [])
    phrases = [" ".join(normalise(p)) for p in item.get("expected_phrases") or []]

    for rank, chunk in enumerate(chunks, start=1):

        if chunk.page_start is None:
            continue

        if not pages & set(range(chunk.page_start, (chunk.page_end or chunk.page_start) + 1)):
            continue

        text = " ".join(normalise(chunk.text))

        if not phrases or any(phrase in text for phrase in phrases):
            return rank

    return None


@router.get("/search")
def search(
    library: str = Query(default="", max_length=200),
    pool: int = Query(default=36, ge=6, le=60),
    detail: bool = False,
    hindi: bool = False,
    db: Session = Depends(get_db),
):
    """How far up the right passage comes for every test question, before
    any language model has a say. Only the rule-based question rewrite is
    used, so this spends no free quota:

        /api/bench/search?library=windows,clauses,labels

    hindi=true asks the Hindi and Hinglish ones instead. library is one or
    more trial indexes; "live" is the library itself."""

    from app.services.query_service import QueryPlan, QueryService
    from app.services.retrieval_service import RetrievalService

    service = RetrievalService()
    service.picker = reader = PoolReader()
    asked = hindi_questions() if hindi else [
        q for q in load_questions().values() if q.get("expected_pages") and q.get("answerable", True)
    ]
    names = [n.strip() for n in library.split(",") if n.strip()] or ["live"]
    report = {"questions": len(asked), "trial_indexes": trial_library.available()}
    ranks: dict[str, dict[str, int | None]] = {}

    for name in names:

        token = tuning.use(
            TRIAL_LIBRARY="" if name == "live" else name, PICKER_POOL=pool,
            PASSAGE_PICKER_ENABLED=True, SECOND_SEARCH_ENABLED=False,
        )
        started = clock()

        try:
            ranks[name] = {}

            for item in asked:
                plan = QueryService._finish(QueryPlan(item["question"], item["question"], rewritten_by="rules"))
                service.retrieve(plan, db, with_neighbors=False)
                ranks[name][item["id"]] = first_right(item, reader.chunks)

        finally:
            tuning.reset(token)

        found = [r for r in ranks[name].values() if r]
        report[name] = {
            "first": sum(r == 1 for r in found),
            "top 6": sum(r <= 6 for r in found),
            "top 12": sum(r <= 12 for r in found),
            f"top {pool}": len(found),
            "mean reciprocal rank": round(sum(1 / r for r in found) / len(asked), 3),
            "missed": [i for i, r in ranks[name].items() if r is None],
            "seconds": round(clock() - started, 1),
        }

    if detail or len(names) > 1:
        report["ranks where they differ" if not detail else "ranks"] = {
            i: [ranks[n][i] for n in names]
            for i in ranks[names[0]]
            if detail or len({ranks[n][i] for n in names}) > 1
        }

    return report


@router.get("/ask")
def ask(
    id: str | None = None,
    q: str | None = Query(default=None, max_length=2000),
    thinking: str | None = None,
    rewrite: str | None = None,
    chain: str | None = None,
    rerank: str | None = None,
    pool: int | None = Query(default=None, ge=1, le=60),
    top_k: int | None = Query(default=None, ge=1, le=20),
    mode: str = "answer",
    picker: str | None = None,
    full: bool = False,
    library: str | None = Query(default=None, max_length=40),
    main: str | None = Query(default=None, max_length=60),
    claims: str | None = Query(default=None, pattern="^(off|smart|always)$"),
    effort: str | None = Query(default=None, pattern="^(low|medium|high)$"),
):

    item = None

    if id:
        item = {**load_questions(), **{q["id"]: q for q in hindi_questions()}}.get(id)

        if item is None:
            raise HTTPException(status_code=404, detail=f"No test question {id}")

        q = item["question"]

    if not q:
        raise HTTPException(status_code=400, detail="Give id (a test question) or q (any question).")

    overrides = {}

    if thinking is not None:
        overrides["GEMINI_THINKING_LEVEL"] = "" if thinking == "default" else thinking

    if rewrite == "off":
        overrides["QUERY_REWRITE_ENABLED"] = False
    elif rewrite == "groq":
        overrides["QUERY_REWRITE_PROVIDER"] = "groq"
    elif rewrite == "on":
        overrides["QUERY_REWRITE_ENABLED"] = True

    if chain:
        overrides["ANSWER_CHAIN"] = chain

    if rerank in ("on", "off"):
        overrides["RERANKER_ENABLED"] = rerank == "on"

    if pool:
        overrides["RERANK_POOL"] = pool

    if picker in ("on", "off"):
        overrides["PASSAGE_PICKER_ENABLED"] = picker == "on"

    if library:

        if library not in trial_library.available():
            raise HTTPException(status_code=404, detail=f"Trial indexes: {trial_library.available()}")

        overrides["TRIAL_LIBRARY"] = library

    if main:
        overrides["GEMINI_MODEL"] = main

    if claims:
        overrides["CLAIM_CHECK"] = claims

    if effort:
        overrides["GROQ_REASONING_EFFORT"] = effort

    request = ChatRequest(
        query=q,
        mode="dispute" if mode == "dispute" else "answer",
        top_k=top_k,
        save=False,
    )

    warm = {
        "instance_age_s": round(time.time() - INSTANCE_STARTED, 1),
        "embedder_loaded_before": EmbeddingService._model is not None,
        "reranker_loaded_before": RerankerService._model is not None,
    }

    token = tuning.use(**overrides)
    started = clock()
    arrivals: dict[str, int] = {}
    answer_parts: list[str] = []
    sources: list[dict] = []
    verification = timings = error = None
    resets = 0

    try:
        for raw in chat_service().chat_stream(request, user_id=None):

            name, data = parse_event(raw)
            at = round((clock() - started) * 1000)

            if name == "status":
                arrivals.setdefault(f"status: {data.get('stage')}", at)
            else:
                arrivals.setdefault(name, at)

            if name == "delta":
                answer_parts.append(data.get("text", ""))
            elif name == "reset":
                resets += 1
                answer_parts.clear()
            elif name == "sources":
                sources = data.get("sources") or []
            elif name == "verification":
                verification = data
            elif name == "done":
                timings = data.get("timings")
            elif name == "error":
                error = data.get("message")

    finally:
        tuning.reset(token)

    answer = "".join(answer_parts)
    result = {
        "id": id,
        "question": q,
        "settings": overrides or "normal",
        "total_ms": round((clock() - started) * 1000),
        "first_words_ms": arrivals.get("delta"),
        "event_arrival_ms": arrivals,
        "server": timings,
        "instance": warm,
        "restarts": resets,
        "error": error,
        "answer_chars": len(answer),
        "answer_start": answer[:400],
        "sources": len(sources),
        "quotes": (
            {"total": verification.get("quotes_total"), "verified": verification.get("quotes_verified")}
            if verification else None
        ),
        "claims": (verification or {}).get("claims"),
    }

    if full:
        result["answer"] = answer
        # Where the model read, best first, without the neighbours.
        result["read"] = [
            f"{(s.get('section_title') or s.get('filename') or '')[:70]} p.{s.get('page_start')}"
            for s in sources if not s.get("is_neighbor")
        ][:12]

    if item:
        low = re.sub(r"\s+", " ", answer.lower())
        phrases = item.get("expected_phrases") or []
        found_pages = set().union(*(pages_of(s) for s in sources)) if sources else set()
        expected_pages = set(item.get("expected_pages") or [])

        result["check"] = {
            "expected_answer": item.get("answer"),
            "phrases_found": [p for p in phrases if p.lower() in low],
            "phrases_missing": [p for p in phrases if p.lower() not in low],
            "expected_page_retrieved": bool(expected_pages & found_pages) if expected_pages else None,
        }

    return result
