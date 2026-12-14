"""Draft evaluation questions from the documents already indexed.

Samples chunks spread evenly through each ready document and asks Gemini
to write one realistic question per chunk, with the exact phrase, section
and page that answer it. The output is a DRAFT: read every line, fix or
delete weak ones, and add ten or so questions the rules do not answer
(set "answerable": false) before treating it as the real set.

    # from backend/ (uses DATABASE_URL and GEMINI_API_KEY from .env)
    python -m eval.generate --count 50 --out eval/questions.draft.jsonl
"""

import argparse
import json
import random
import sys
import time

from google import genai
from google.genai import types

from app.core.config import settings
from app.database.database import SessionLocal
from app.models import Chunk, Document

PROMPT = """You are helping build a test set for a search assistant used by a
university dean to look up rules in the university's Act, Statutes and
Ordinances.

Read the EXTRACT and write ONE question that a dean, registrar or faculty
member would realistically ask, answered by this extract. Phrase it the way
a person would ask, NOT by copying the extract's wording, and do not mention
the section number unless people would naturally use it.

Return JSON:
{{"question": "...",
  "expected_phrases": ["a short exact phrase (2-8 words) copied verbatim from the extract that the answer must contain"],
  "usable": true}}

Set "usable" to false if the extract is a table of contents, index, header,
or too fragmentary to answer anything.

SECTION: {section}
EXTRACT:
{text}
"""


def sample_chunks(db, count, seed):

    random.seed(seed)

    documents = db.query(Document).filter(Document.status == "ready").all()

    if not documents:
        sys.exit("No ready documents are indexed. Upload the rule books first.")

    per_document = max(1, count // len(documents))
    picked = []

    for document in documents:

        chunks = (
            db.query(Chunk)
            .filter(Chunk.document_id == document.id)
            .order_by(Chunk.chunk_index)
            .all()
        )

        # Long enough to hold a real provision.
        chunks = [c for c in chunks if len(c.text) > 300]

        if not chunks:
            continue

        step = max(1, len(chunks) // per_document)
        picked.extend(chunks[random.randrange(step)::step][:per_document])

    return picked[:count]


def main():

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--out", default="eval/questions.draft.jsonl")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--model", default=settings.GEMINI_FAST_MODEL if hasattr(settings, "GEMINI_FAST_MODEL") else "gemini-3.1-flash-lite")
    args = parser.parse_args()

    if not settings.GEMINI_API_KEY:
        sys.exit("Set GEMINI_API_KEY in backend/.env first.")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    db = SessionLocal()

    try:
        chunks = sample_chunks(db, args.count, args.seed)
        written = 0

        with open(args.out, "w", encoding="utf-8") as out:

            for index, chunk in enumerate(chunks, start=1):

                try:
                    response = client.models.generate_content(
                        model=args.model,
                        contents=PROMPT.format(section=chunk.section_title or "unknown", text=chunk.text[:4000]),
                        config=types.GenerateContentConfig(temperature=0.4, response_mime_type="application/json"),
                    )
                    draft = json.loads(response.text)

                except Exception as error:
                    print(f"  skipped chunk {chunk.chunk_index}: {error}")
                    time.sleep(4)
                    continue

                if not draft.get("usable", True) or not draft.get("question"):
                    continue

                pages = (
                    list(range(chunk.page_start, (chunk.page_end or chunk.page_start) + 1))
                    if chunk.page_start is not None
                    else []
                )

                item = {
                    "id": f"g{index:03d}",
                    "question": draft["question"],
                    "answerable": True,
                    "expected_pages": pages,
                    "expected_sections": [chunk.section_title] if chunk.section_title else [],
                    "expected_phrases": [p for p in draft.get("expected_phrases", []) if p and p in chunk.text],
                    "source_document": chunk.document.original_filename,
                }

                out.write(json.dumps(item, ensure_ascii=False) + "\n")
                written += 1
                print(f"[{index}/{len(chunks)}] {item['question']}")

                # Stay well inside free-tier requests-per-minute limits.
                time.sleep(4)

        print(f"\nWrote {written} draft questions to {args.out}. Review them, then add unanswerable ones.")

    finally:
        db.close()


if __name__ == "__main__":
    main()
