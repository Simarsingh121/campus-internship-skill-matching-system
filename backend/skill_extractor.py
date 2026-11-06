"""
skill_extractor.py
==================
Conservative resume skill extraction using the existing MySQL `skills` table.

Methods stored in resume_skills.extraction_method:
  DICTIONARY  exact skill name or explicitly configured alias
  FUZZY_MATCH one-character typo or adjacent-letter transposition in a
              single-word skill name of at least 6 characters

All detections remain DETECTED. A student must confirm a skill before it
is copied into student_skills.
"""

import re

# Aliases are deliberately explicit. Avoid broad words that can create false
# positives. An alias is considered only when its canonical skill exists in DB.
ALIASES = {
    "python": ["python3"],
    "java": ["java se", "core java"],
    "javascript": ["JS", "ECMAScript"],
    "c++": ["cpp"],
    "c": ["c language"],
    "r": ["r language", "r programming"],
    "machine learning": ["ML"],
    "data visualization": ["data visualisation"],
    "embedded c": ["embedded c programming"],
    "signal processing": ["dsp", "digital signal processing"],
    "node.js": ["nodejs"],
    "power bi": ["powerbi", "power bi desktop"],
    "google bigquery": ["bigquery"],
    "postgresql": ["postgres", "postgre sql"],
    "mongodb": ["mongo db"],
    "sqlite": ["sqlite3"],
    "oracle database": ["oracle db"],
    "scikit-learn": ["scikit learn", "sklearn"],
    "apache spark": ["spark"],
    "apache airflow": ["airflow"],
    "apache kafka": ["kafka"],
    "google sheets": ["google spreadsheet", "google spreadsheets"],
        "rest api": ["restful api", "rest apis"],
    "html": ["html5"],
    "css": ["css3"],
    "git": ["git version control"],
    "github": ["git hub"],
    "dax": ["data analysis expressions"],
    "etl": ["extract transform load", "extract, transform, load"],
    "ci/cd": ["continuous integration continuous delivery",
              "continuous integration/continuous deployment"],
}

EXACT_CONFIDENCE = 1.0
ALIAS_CONFIDENCE = 0.90
FUZZY_CONFIDENCE = 0.88
MIN_FUZZY_NAME_LENGTH = 6
MAX_TOKENS = 20000


def _case_sensitive(phrase, is_alias=False):
    """Keep short names and uppercase abbreviations case-sensitive."""
    compact = phrase.strip()
    if len(compact) <= 2:
        return True
    return is_alias and compact.isupper() and len(compact) <= 4


def _build_pattern(phrase, is_alias=False):
    """
    Match a whole technical term/phrase.
    Spaces, hyphens and underscores are interchangeable.
    Java won't match JavaScript; SQL won't match NoSQL; C won't match C++/C#.
    """
    phrase = phrase.strip()
    parts = [re.escape(part) for part in re.split(r"[\s\-_]+", phrase) if part]
    if not parts:
        return re.compile(r"(?!x)x")
    body = r"[\s\-_]+".join(parts)
    after = r"(?![A-Za-z0-9])"
    if not phrase.endswith(("+", "#")):
        after += r"(?![+#])"
    flags = 0 if _case_sensitive(phrase, is_alias) else re.IGNORECASE
    return re.compile(r"(?<![A-Za-z0-9])" + body + after, flags)


def _dictionary_hit(skill_name, text):
    if _build_pattern(skill_name).search(text):
        return EXACT_CONFIDENCE
    for alias in ALIASES.get(skill_name.casefold(), []):
        if _build_pattern(alias, is_alias=True).search(text):
            return ALIAS_CONFIDENCE
    return None


def _damerau_levenshtein_at_most_one(a, b):
    """True only for identical strings or one insertion/deletion/substitution/
    adjacent transposition. This intentionally rejects broad fuzzy similarity.
    """
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False

    # One substitution or one adjacent transposition (equal lengths).
    if len(a) == len(b):
        differences = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(differences) == 1:
            return True
        if len(differences) == 2:
            i, j = differences
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False

    # One insertion or deletion.
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    i = j = edits = 0
    while i < len(shorter) and j < len(longer):
        if shorter[i] == longer[j]:
            i += 1
            j += 1
        else:
            edits += 1
            j += 1
            if edits > 1:
                return False
    return True


def _fuzzy_single_word_hit(skill_name, text):
    """
    Very conservative typo check. Only single-word skills >= 6 chars are
    considered; short names and multiword skills never use fuzzy matching.
    """
    target = skill_name.casefold()
    if len(target) < MIN_FUZZY_NAME_LENGTH or not re.fullmatch(r"[a-z][a-z0-9]*", target):
        return False

    words = re.findall(r"[a-z][a-z0-9]*", text.casefold())[:MAX_TOKENS]
    for word in words:
        if word == target or abs(len(word) - len(target)) > 1:
            continue
        if word[0] != target[0]:
            continue
        if _damerau_levenshtein_at_most_one(target, word):
            return True
    return False


def extract_skills(text, skills):
    """
    Parameters
    ----------
    text : str
        Text extracted from a PDF/DOCX resume.
    skills : iterable[dict]
        Rows from skills table, each containing skill_id and skill_name.

    Returns
    -------
    list[dict]
        skill_id, skill_name, confidence_score, extraction_method.
        Each canonical skill appears at most once, sorted by confidence.
    """
    if not text or not skills:
        return []

    results = []
    for skill in skills:
        name = (skill.get("skill_name") or "").strip()
        if not name:
            continue

        confidence = _dictionary_hit(name, text)
        method = "DICTIONARY" if confidence is not None else None

        if confidence is None and _fuzzy_single_word_hit(name, text):
            confidence = FUZZY_CONFIDENCE
            method = "FUZZY_MATCH"

        if confidence is not None:
            results.append({
                "skill_id": skill["skill_id"],
                "skill_name": name,
                "confidence_score": round(float(confidence), 4),
                "extraction_method": method,
            })

    results.sort(key=lambda item: (-item["confidence_score"], item["skill_name"].casefold()))
    return results
