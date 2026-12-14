"""Evaluation harness: measure retrieval and answer quality on real questions.

Runs a question set against a RUNNING KnowledgeHub server over HTTP, so it
measures exactly what the dean would see and keeps working however the
internals change.

    # from backend/, with the server running on :8000
    python -m eval.run --questions eval/questions.jsonl
    python -m eval.run --questions eval/questions.jsonl --answers
    python -m eval.run --questions eval/questions.jsonl --answers --judge
    python -m eval.run --questions eval/questions.jsonl --compare eval/results/<older>.json

Question file: one JSON object per line (see eval/questions.example.jsonl).

    id                 unique id
    question           what the user would type
    answerable         false for questions the documents cannot answer
    expected_pages     printed page numbers that hold the answer
    expected_sections  substrings of the section title (e.g. "Statute 5")
    expected_phrases   short exact phrases the answer must contain
    history            optional earlier turns, for follow-up questions

A retrieved chunk counts as relevant when its page range overlaps
expected_pages, its section title contains one of expected_sections, or
its text contains one of expected_phrases.

Metrics
    hit@1 / hit@3 / hit@k   a relevant chunk is in the top 1 / 3 / k
    MRR                     mean reciprocal rank of the first relevant chunk
    phrase recall           share of expected phrases present in retrieved text
    with --answers:
    answer phrase recall    share of expected phrases present in the answer
    page citation accuracy  share of answers that cite an expected page
    cited pages grounded    share of cited pages that were actually retrieved
    not-found accuracy      unanswerable questions answered "not found"
    quote verification      share of quotes the server verified (when reported)
    with --judge (needs GEMINI_API_KEY):
    faithfulness            share of answers a Gemini judge found fully supported
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"

NOT_FOUND_PATTERNS = [
    r"couldn['’]?t find",
    r"could not find",
    r"not (?:addressed|covered|found|mentioned|specified|stated)",
    r"do(?:es)? not (?:address|contain|cover|mention|specify|state|answer)",
    r"no (?:relevant )?(?:information|provision)",
]

# "p. 12", "pp. 12-14", "Page 12", "Pages 3–4"
PAGE_CITATION_RE = re.compile(
    r"\b(?:pp?\.|pages?)\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?",
    re.IGNORECASE,
)


def load_questions(path):

    questions = []

    with open(path, encoding="utf-8") as handle:

        for line_number, line in enumerate(handle, start=1):

            line = line.strip()

            if not line or line.startswith("//"):
                continue

            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                sys.exit(f"{path}:{line_number}: invalid JSON ({error})")

            if "question" not in item:
                sys.exit(f"{path}:{line_number}: missing 'question'")

            item.setdefault("id", f"q{line_number}")
            item.setdefault("answerable", True)
            item.setdefault("expected_pages", [])
            item.setdefault("expected_sections", [])
            item.setdefault("expected_phrases", [])
            questions.append(item)

    return questions


def post_json(base_url, path, payload, timeout=180, token=None):

    headers = {"Content-Type": "application/json"}

    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def normalise(text):

    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def chunk_is_relevant(chunk, question):

    pages = set(question["expected_pages"])

    start = chunk.get("page_start")
    end = chunk.get("page_end") or start

    if pages and start is not None:
        if any(start <= page <= end for page in pages):
            return True

    title = normalise(chunk.get("section_title"))

    if title and any(normalise(s) in title for s in question["expected_sections"]):
        return True

    text = normalise(chunk.get("text"))

    return bool(text) and any(
        normalise(phrase) in text for phrase in question["expected_phrases"]
    )


def looks_not_found(answer):

    return any(re.search(p, answer or "", re.IGNORECASE) for p in NOT_FOUND_PATTERNS)


def cited_pages(answer):

    pages = set()

    for match in PAGE_CITATION_RE.finditer(answer or ""):

        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start

        if 0 < end - start < 50:
            pages.update(range(start, end + 1))
        else:
            pages.add(start)

    return pages


def phrase_recall(phrases, text):

    if not phrases:
        return None

    haystack = normalise(text)

    return sum(normalise(p) in haystack for p in phrases) / len(phrases)


def judge_faithfulness(question, answer, context):
    """Ask Gemini whether every claim in the answer is supported."""

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    prompt = (
        "You are grading a retrieval-augmented answer about university rules.\n"
        "Decide whether EVERY factual claim in the ANSWER is supported by the "
        "CONTEXT. Ignore style. Quotes must match the context in substance.\n"
        'Reply as JSON: {"faithful": true|false, "unsupported": ["..."]}\n\n'
        f"QUESTION:\n{question}\n\nCONTEXT:\n{context[:60000]}\n\nANSWER:\n{answer}"
    )

    response = client.models.generate_content(
        model=os.environ.get("EVAL_JUDGE_MODEL", "gemini-3.1-flash-lite"),
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
        ),
    )

    return json.loads(response.text)


def evaluate(args):

    questions = load_questions(args.questions)
    token = args.token or os.environ.get("KNOWLEDGEHUB_TOKEN")

    rows = []

    for index, question in enumerate(questions, start=1):

        print(f"[{index}/{len(questions)}] {question['id']}: {question['question'][:70]}")

        row = {"id": question["id"], "answerable": question["answerable"]}

        started = time.perf_counter()

        try:
            hits = post_json(
                args.base_url,
                "/search",
                {
                    "query": question["question"],
                    "top_k": args.top_k,
                    "history": question.get("history", []),
                },
                token=token,
            )
        except (urllib.error.URLError, TimeoutError) as error:
            sys.exit(f"Search request failed: {error}. Is the server running at {args.base_url}?")

        row["search_seconds"] = round(time.perf_counter() - started, 2)

        # /search returns the top hits first, then their neighbours; only
        # ranked hits count for hit@k.
        ranked = [h for h in hits if not h.get("is_neighbor")][: args.top_k]
        relevant = [chunk_is_relevant(h, question) for h in ranked]

        first = next((i for i, r in enumerate(relevant, start=1) if r), None)

        row["first_relevant_rank"] = first
        row["top_score"] = max(
            (h.get("score") for h in ranked if h.get("score") is not None),
            default=None,
        )
        row["retrieved"] = [
            {
                "section": h.get("section_title"),
                "pages": [h.get("page_start"), h.get("page_end")],
                "score": h.get("score"),
            }
            for h in ranked
        ]

        retrieved_text = "\n".join(h.get("text", "") for h in hits)
        row["retrieval_phrase_recall"] = phrase_recall(
            question["expected_phrases"], retrieved_text
        )

        if args.answers:

            started = time.perf_counter()

            response = post_json(
                args.base_url,
                "/chat",
                {
                    "query": question["question"],
                    "top_k": args.top_k,
                    "history": question.get("history", []),
                    "mode": question.get("mode", "answer"),
                    "save": False,
                },
                timeout=300,
                token=token,
            )

            row["answer_seconds"] = round(time.perf_counter() - started, 2)

            answer = response.get("answer", "")
            row["answer"] = answer
            row["not_found"] = looks_not_found(answer)

            cited = cited_pages(answer)
            retrieved_pages = set()

            for source in response.get("sources", []):

                start = source.get("page_start")
                end = source.get("page_end") or start

                if start is not None:
                    retrieved_pages.update(range(start, end + 1))

            row["cited_pages"] = sorted(cited)
            row["cited_pages_grounded"] = (
                len(cited & retrieved_pages) / len(cited) if cited else None
            )
            row["cites_expected_page"] = (
                bool(cited & set(question["expected_pages"]))
                if question["expected_pages"]
                else None
            )
            row["answer_phrase_recall"] = phrase_recall(
                question["expected_phrases"], answer
            )

            verification = response.get("verification") or {}

            if verification.get("quotes_total"):
                row["quotes_verified"] = (
                    verification["quotes_verified"] / verification["quotes_total"]
                )

            if args.judge and question["answerable"] and not row["not_found"]:

                try:
                    verdict = judge_faithfulness(
                        question["question"], answer, retrieved_text
                    )
                    row["faithful"] = bool(verdict.get("faithful"))
                    row["unsupported"] = verdict.get("unsupported", [])

                except Exception as error:  # judge is best-effort
                    row["judge_error"] = str(error)

        rows.append(row)

    return rows


def mean(values):

    values = [v for v in values if v is not None]

    return statistics.fmean(values) if values else None


def summarise(rows, top_k):

    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]

    def hit_at(k):
        return mean(
            [1.0 if r["first_relevant_rank"] and r["first_relevant_rank"] <= k else 0.0 for r in answerable]
        )

    summary = {
        "questions": len(rows),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "hit@1": hit_at(1),
        "hit@3": hit_at(3),
        f"hit@{top_k}": hit_at(top_k),
        "mrr": mean([1 / r["first_relevant_rank"] if r["first_relevant_rank"] else 0.0 for r in answerable]),
        "retrieval_phrase_recall": mean([r["retrieval_phrase_recall"] for r in answerable]),
        "search_seconds_avg": mean([r["search_seconds"] for r in rows]),
    }

    if any("answer" in r for r in rows):

        summary.update(
            {
                "answer_phrase_recall": mean([r.get("answer_phrase_recall") for r in answerable]),
                "page_citation_accuracy": mean(
                    [
                        1.0 if r.get("cites_expected_page") else 0.0
                        for r in answerable
                        if r.get("cites_expected_page") is not None
                    ]
                ),
                "cited_pages_grounded": mean([r.get("cited_pages_grounded") for r in rows]),
                "not_found_accuracy": mean([1.0 if r.get("not_found") else 0.0 for r in unanswerable]),
                "false_not_found_rate": mean([1.0 if r.get("not_found") else 0.0 for r in answerable]),
                "quotes_verified": mean([r.get("quotes_verified") for r in rows]),
                "faithfulness": mean(
                    [1.0 if r["faithful"] else 0.0 for r in rows if "faithful" in r]
                ),
                "answer_seconds_avg": mean([r.get("answer_seconds") for r in rows]),
            }
        )

    # Score distribution: the gap between answerable and unanswerable top
    # scores is what RERANK_MIN_SCORE (the "not found" threshold) is tuned on.
    good = [r["top_score"] for r in answerable if r["top_score"] is not None]
    bad = [r["top_score"] for r in unanswerable if r["top_score"] is not None]

    if good and bad:

        summary["top_score_answerable_min"] = min(good)
        summary["top_score_answerable_median"] = statistics.median(good)
        summary["top_score_unanswerable_max"] = max(bad)
        summary["suggested_min_score"] = round((statistics.median(good) + max(bad)) / 2, 4)

    return summary


def print_summary(summary, previous=None):

    print("\n" + "=" * 60)
    print("RESULTS")
    print("=" * 60)

    for key, value in summary.items():

        line = f"{key:30s} {format_value(value)}"

        if previous and isinstance(value, (int, float)) and isinstance(previous.get(key), (int, float)):
            delta = value - previous[key]
            line += f"   ({'+' if delta >= 0 else ''}{format_value(delta)} vs previous)"

        print(line)


def format_value(value):

    if value is None:
        return "n/a"

    if isinstance(value, float):
        return f"{value:.3f}"

    return str(value)


def main():

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--answers", action="store_true", help="also call /chat and grade the answers (uses Gemini quota)")
    parser.add_argument("--judge", action="store_true", help="grade faithfulness with a Gemini judge (needs GEMINI_API_KEY)")
    parser.add_argument("--compare", help="an earlier results file to show deltas against")
    parser.add_argument("--token", help="session token when login is enabled (or set KNOWLEDGEHUB_TOKEN)")
    args = parser.parse_args()

    if args.judge and not os.environ.get("GEMINI_API_KEY"):
        sys.exit("--judge needs GEMINI_API_KEY in the environment")

    rows = evaluate(args)
    summary = summarise(rows, args.top_k)

    previous = None

    if args.compare:
        with open(args.compare, encoding="utf-8") as handle:
            previous = json.load(handle)["summary"]

    print_summary(summary, previous)

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(
        json.dumps({"summary": summary, "rows": rows, "args": vars(args)}, indent=2),
        encoding="utf-8",
    )

    misses = [r["id"] for r in rows if r["answerable"] and not r["first_relevant_rank"]]

    if misses:
        print(f"\nRetrieval misses ({len(misses)}): {', '.join(misses)}")

    print(f"\nFull results: {out}")


if __name__ == "__main__":
    main()
