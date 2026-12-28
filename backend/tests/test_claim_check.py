"""The claim check: finds wrong figures, corrects only with proof."""

from types import SimpleNamespace

import pytest

from app.core import tuning
from app.services.claim_check_service import ClaimCheckService, figures, statements

RULE = ("4.6.3 The supervisor may grant leave of not more than Five (5) working days at one time. Any leave beyond "
        "Five (5) working days would require prior written application to the Dean of the School for approval.")
CHUNKS = [SimpleNamespace(text=RULE, section_title="Ordinance 12: Ph.D. › 4. Duration", page_start=184, page_end=184)]
RIGHT = """Under Ordinance 12, a supervisor may grant up to five working days of leave at one time.

> The supervisor may grant leave of not more than Five (5) working days at one time.

— Clause 4.6.3 of Ordinance 12 (rules.txt, p. 184)

1. Longer leave needs the approval of the Dean of the School."""
WRONG = RIGHT.replace("up to five working days", "up to fifteen working days")


def service(*problems, error=None):

    calls = []

    def generate_json(prompt, **kwargs):
        calls.append(prompt)
        if error:
            raise error
        return {"problems": list(problems)}

    made = ClaimCheckService(SimpleNamespace(generate_json=generate_json))
    made.calls = calls
    return made


@pytest.fixture
def mode():
    tokens = []

    def use(value):
        tokens.append(tuning.use(CLAIM_CHECK=value))

    yield use

    for token in reversed(tokens):
        tuning.reset(token)


def test_figures_are_the_same_in_words_and_digits():

    assert figures("sixty-five years") == figures("65 years") == {"65"}
    assert figures("seventy-five per cent, 7.5%, Rs. 44,56,27,796") == {"75", "7.5", "445627796"}
    assert figures("thrice a year") == {"3"}


def test_statements_leave_out_quotes_and_sources():

    found = statements(RIGHT)

    assert len(found) == 2
    assert found[1].startswith("1. Longer leave")


def test_a_right_answer_costs_no_model_call(mode):

    mode("smart")
    check = service()
    report = check.check(RIGHT, "who grants leave", CHUNKS)

    assert report.checked == 2 and not report.unsupported and not report.corrected
    assert check.calls == []


def test_a_wrong_figure_is_found_and_put_right(mode):

    mode("smart")
    check = service({
        "statement": 1, "proof": "leave of not more than Five (5) working days at one time",
        "corrected": "Under Ordinance 12, a supervisor may grant up to five working days of leave at one time.",
    })
    report = check.check(WRONG, "who grants leave", CHUNKS)

    assert report.answer == RIGHT
    assert report.corrected and not report.unsupported


@pytest.mark.parametrize("problem", [
    # proof that is not in the passages
    {"statement": 1, "proof": "the supervisor may grant leave of ten working days", "corrected": "Ten working days."},
    # a figure from nowhere
    {"statement": 1, "proof": "leave of not more than Five (5) working days", "corrected": "Up to nine working days."},
    # a statement that does not exist
    {"statement": 9, "proof": "leave of not more than Five (5) working days", "corrected": "Five days."},
    # the proof agrees with the statement
    {"statement": 1, "proof": "leave of not more than Five (5) working days at one time", "corrected": "A supervisor may grant some leave."},
])
def test_a_correction_without_proof_changes_nothing(mode, problem):

    mode("always")
    report = service(problem).check(RIGHT, "who grants leave", CHUNKS)

    assert report.answer is None and report.corrected == []


def test_a_busy_model_leaves_the_answer_and_the_warning(mode):

    mode("smart")
    report = service(error=RuntimeError("busy")).check(WRONG, "who grants leave", CHUNKS)

    assert report.answer is None and not report.by_model
    assert len(report.unsupported) == 1 and "fifteen" in report.unsupported[0]


def test_off_does_nothing(mode):

    mode("off")

    assert service().check(WRONG, "q", CHUNKS) is None
