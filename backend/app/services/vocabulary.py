"""Everyday words → the words the rule books use.

People ask "can I change my college"; the rule is headed "Migration of
Students". The query rewrite usually makes that jump, but it is a model
call that can fail, so the common cases are written down here and added to
every search. Each entry is (pattern in the question, terms to search for).
Terms are only ever ADDED to a search, so a wrong match costs little.
"""

import re

GLOSSARY: list[tuple[str, str]] = [
    # ------------------------------------------------- students and study
    (r"\b(change|switch|shift|transfer|move|badal\w*)\b.*\b(college|institute|institution|university|campus)\b"
     r"|\b(college|institute|university)\b.*\b(change|transfer|badal\w*)\b",
     "migration of students intra and inter-university migration"),
    (r"\b(change|switch|shift|upgrade)\b.*\b(branch|stream|course|programme|program)\b",
     "change of programme discipline"),
    (r"\b(attendance|attend|bunk\w*|hazri|haziri|upasthiti)\b",
     "minimum attendance shortage of attendance condoned eligible to appear"),
    (r"\b(detain\w*|debar\w*|barred|not allowed to sit)\b", "detained shortage of attendance not eligible"),
    (r"\b(year ?back|yearback|back ?log\w*|backs?|kt|atkt|promot\w*)\b"
     r"|\bfail\w*\b.*\b(subject|paper|course|year|semester)\w*",
     "promoted to next academic year credits academic break re-appear supplementary examination"),
    (r"\b(re-?check\w*|re-?evaluat\w*|re-?valuat\w*|re-?count\w*|re-?total\w*)\b",
     "re-checking of examination script re-evaluation answer script"),
    (r"\b(cheat\w*|copying|copied|chits?|nakal|impersonat\w*)\b", "use of unfair means in examination"),
    (r"\b(pass|passing|minimum)\b.*\b(marks?|percent\w*|grade)\b|\bkitne marks\b", "minimum passing marks"),
    (r"\b(percentage|convert|conversion)\b.*\b(cgpa|sgpa)\b|\b(cgpa|sgpa)\b.*\b(percentage|convert\w*)\b",
     "CGPA multiplied by 10 equivalent percentage"),
    (r"\b(bully\w*|ragging|ragged|harass\w* (by )?seniors?|seniors?\b.{0,30}\bharass\w*)\b", "prohibition of ragging"),
    (r"\b(kicked? out|thrown out|expel\w*|rusticat\w*|suspend\w*|nikal\w*)\b",
     "expulsion rustication removal from the rolls suspension penalties"),
    (r"\b(punish\w*|saza|penalt\w*|fine)\b", "penalties for breach of discipline"),
    (r"\b(appeal\w*|challeng\w*|contest|fight)\b.*\b(decision|penalt\w*|punish\w*|order|action|disciplin\w*)\b"
     r"|\b(disciplin\w*|penalt\w*|punish\w*)\b.*\bappeal\w*",
     "aggrieved with the penalty may appeal to the Vice-Chancellor decision final"),
    (r"\b(complain\w*|grievance|shikayat)\b", "grievance aggrieved redress"),
    (r"\b(drop ?out|leave the course|quit)\b", "withdrawal discontinue studies cancellation of admission"),
    (r"\b(gap year|take a break|semester break)\b", "academic break"),
    (r"\b(topper|gold medal|best student)\b", "medals prizes awards"),
    (r"\b(degree ceremony|graduation)\b", "convocation conferment of degrees"),
    # -------------------------------------------------------------- leave
    (r"\b(leave|leaves|chh?utt?i|day off|time off)\b", "leave of absence leave rules"),
    (r"\b(maternity|pregnan\w*|child ?care)\b", "maternity leave child care leave maternity benefits women employee"),
    # -------------------------------------------------------------- staff
    (r"\b(salary|salaries|pay|tankhwah|stipend)\b", "emoluments scale of pay allowances"),
    (r"\b(fired?|sack\w*|terminat\w*|dismiss\w*)\b", "removal of employees dismissal termination of service"),
    (r"\b(hire\w*|hiring|recruit\w*|get a job)\b", "appointment selection committee"),
    (r"\b(teacher|professor|faculty)\b.*\b(misconduct|disciplin\w*|penalt\w*|punish\w*)\b",
     "code of professional ethics discipline penalty teaching staff"),
    (r"\b(pf|provident fund|pension|gratuity|retire\w*)\b", "provident fund pension gratuity superannuation"),
    (r"\bwho\b.*\b(is|are|was)\b.*\b(vice.?chancellor|vc|registrar|chancellor|dean|controller)\b"
     r"|\b(current|present|name of)\b.*\b(vice.?chancellor|vc|registrar|chancellor|dean|controller)\b",
     "following attended the meeting Chairperson Member Secretary Prof. Dr. Registrar Vice Chancellor GGSIPU"),
    # ------------------------------------------------------------- Hindi
    (r"\b(pariksha|imtihan|paper dene|exam dene|exam de)\b", "examination appear"),
    (r"\b(niyam|kanoon)\b", "rules ordinance"),
    (r"\b(fees?|fee|shulk)\b", "tuition fee examination fee enrolment fee"),
]

# Abbreviations written out, so both forms are searched.
ABBREVIATIONS = {
    "vc": "Vice-Chancellor",
    "pvc": "Pro Vice-Chancellor",
    "bom": "Board of Management",
    "coe": "Controller of Examinations",
    "cof": "Controller of Finance",
    "ac": "Academic Council",
    "ph.d": "Doctor of Philosophy",
    "phd": "Doctor of Philosophy",
    "mbbs": "Bachelor of Medicine Bachelor of Surgery",
    "bhms": "Homoeopathic Medicine and Surgery",
    "bams": "Ayurvedic Medicine and Surgery",
    "bpt": "Bachelor of Physiotherapy",
    "btech": "Bachelor's degree semester system",
    "b.tech": "Bachelor's degree semester system",
    "bca": "Bachelor's degree semester system",
    "bba": "Bachelor's degree semester system",
    "mtech": "Master's degree semester system",
    "m.tech": "Master's degree semester system",
    "mba": "Master's degree semester system",
    "mca": "Master's degree semester system",
}

_COMPILED = [(re.compile(pattern, re.IGNORECASE | re.DOTALL), terms) for pattern, terms in GLOSSARY]
_WORD = re.compile(r"[a-z][a-z.]*[a-z]|[a-z]")


def official_terms(question: str, limit: int = 5) -> list[str]:
    """Rule-book phrases to search for alongside the question."""

    found = [terms for pattern, terms in _COMPILED if pattern.search(question)]
    words = _WORD.findall(question.lower())
    found += [ABBREVIATIONS[w] for w in dict.fromkeys(words) if w in ABBREVIATIONS]

    return list(dict.fromkeys(found))[:limit]
