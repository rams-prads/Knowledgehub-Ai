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

/api/bench/batch?ids=e01,e02 runs several test questions in one go.

It runs the same code as a chat message, in one thread, so the overrides
reach every stage.
"""

import json
import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.core import tuning
from app.core.timing import clock
from app.schemas.search import ChatRequest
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


# Stop starting new questions this long into a batch; the host ends a
# request at 300 s.
BATCH_SECONDS = 235


@router.get("/batch")
def batch(
    ids: str = Query(max_length=600),
    pause: float = Query(default=2.0, ge=0, le=30),
    chars: int = Query(default=900, ge=100, le=6000),
    chain: str | None = None,
    picker: str | None = None,
    top_k: int | None = Query(default=None, ge=1, le=20),
):
    """Several test questions one after the other, each cut down to what a
    person needs to judge the answer:

        /api/bench/batch?ids=e01,e02,e03

    Questions whose id starts with d run in dispute mode. pause spaces them
    out for the free per-minute limits. Any left when time runs out are
    listed in "left"."""

    started = clock()
    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    rows = []

    while wanted and clock() - started < BATCH_SECONDS:

        name = wanted.pop(0)

        if rows:
            time.sleep(pause)

        full = ask(
            id=name, q=None, chain=chain, picker=picker, top_k=top_k,
            thinking=None, rewrite=None, rerank=None, pool=None,
            mode="dispute" if name.startswith("d") else "answer", full=True,
        )
        server = full["server"] or {}
        rows.append({
            "id": name,
            "q": full["question"],
            "s": round(full["total_ms"] / 1000, 1),
            "first_s": round((full["first_words_ms"] or 0) / 1000, 1),
            "model": server.get("answer_model"),
            "rewrite": server.get("rewritten_by"),
            "kind": server.get("kind"),
            "verdict": server.get("verdict"),
            "again": server.get("searched_again"),
            "failed": [
                f"{e['event']}: {e['error'][:90]}" for e in server.get("events", []) if e.get("error")
            ],
            "error": full["error"],
            "check": full.get("check") and {k: v for k, v in full["check"].items() if k != "phrases_found"},
            "quotes": full["quotes"],
            "read": full["read"],
            "answer": full["answer"][:chars],
        })

    return {"rows": rows, "left": wanted, "total_s": round(clock() - started)}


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
):

    item = None

    if id:
        item = load_questions().get(id)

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
