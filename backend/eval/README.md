# Evaluation

"Better" has to be measured, or every change is a guess. This folder holds a
question set with known answers and a harness that scores the running app.

## 1. Build the question set (once)

1. Start the app and make sure the rule books are uploaded and `ready`.
2. Draft questions from the indexed text (about 50, using the free Gemini tier):

   ```
   cd backend
   python -m eval.generate --count 50 --out eval/questions.draft.jsonl
   ```

3. Review the draft line by line. Fix wording so it sounds like the dean, drop
   weak lines, and correct the pages if they look wrong.
4. Add 10 or more questions the documents do **not** answer, with
   `"answerable": false`. These test that the assistant says "not found"
   instead of inventing an answer.
5. Add a few follow-ups with a `history` field (see `questions.example.jsonl`)
   to test conversation memory.
6. Save it as `eval/questions.jsonl`.

The more of these come from real disputes the dean has had, the better.

## 2. Run it

With the backend running on port 8000:

```
python -m eval.run --questions eval/questions.jsonl                # retrieval only, no Gemini quota
python -m eval.run --questions eval/questions.jsonl --answers      # also grade answers
python -m eval.run --questions eval/questions.jsonl --answers --judge   # plus a faithfulness judge
```

Each run saves `eval/results/<timestamp>.json`. Compare two runs with
`--compare eval/results/<older>.json` to see what a change did.

## 3. What the numbers mean

| Metric | Meaning | Aim |
|---|---|---|
| hit@1, hit@3, hit@k | a relevant chunk is in the top 1, 3 or k results | hit@k above 0.9 |
| MRR | how high the first relevant chunk ranks, on average | as close to 1 as possible |
| answer phrase recall | expected exact phrases present in the answer | above 0.8 |
| page citation accuracy | answers that cite one of the expected pages | above 0.8 |
| cited pages grounded | cited pages that were really retrieved (catches invented pages) | 1.0 |
| not-found accuracy | unanswerable questions correctly answered "not found" | above 0.9 |
| false not-found rate | answerable questions wrongly answered "not found" | below 0.05 |
| quotes verified | quotes the server matched word for word against the source | 1.0 |
| faithfulness | answers a judge found fully supported by the retrieved text | above 0.9 |

`suggested_min_score` is printed when the set has unanswerable questions. It
is the midpoint between typical answerable and the best unanswerable top
score; set `RERANK_MIN_SCORE` in `.env` to it to tune when the app answers
"not found" without calling Gemini.

The unit tests live in `backend/tests` and run with `pytest` (no database or
API key needed; database tests run when `TEST_DATABASE_URL` is set).

## The GGSIPU question set

`questions.ggsipu.jsonl` holds 48 questions written from the real rule books:
the GGSIPU Act, Statutes and Ordinances compilation (.txt), the Ordinance 10
PDF (annual system, 2015-16) and the scanned minutes of the 90th Board of
Management meeting. Every expected phrase was checked against the page it is
listed under. Pages are the printed page numbers for the compilation and PDF
page numbers for the Ordinance 10 PDF.

It covers plain lookups, numbers and deadlines, questions worded differently
from the text, questions across both documents, dispute questions
(`"mode": "dispute"`), five questions the books do not answer, and three on
the scanned minutes (these need OCR, which is off on Vercel).

    python -m eval.run --questions eval/questions.ggsipu.jsonl --answers
