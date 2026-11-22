"""
recommendation_model.py
=======================
Standalone TF-IDF + cosine similarity text-matching engine.

What this module does
---------------------
Given ONE student text document and a LIST of internship text documents, it
returns one text-similarity score (0 to 100) per internship, in the same order
as the input list.

What this score is NOT
----------------------
The score is a measure of how much vocabulary the two texts share, weighted by
how distinctive each word is. It is NOT a probability, NOT a selection
prediction, and NOT a statement about whether a student will be hired or is
eligible. Eligibility and rule-based skill matching are handled elsewhere in
the application and are deliberately untouched by this module.

Design rules
------------
* Pure text in, plain Python numbers out.
* No Flask, no MySQL, no file or network access, no random numbers.
* No training data: TF-IDF statistics are computed on the fly from the
  documents passed in on each call.

Public API
----------
    compute_similarity_scores(student_text, internship_texts) -> list[float]
"""

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# --- Vectorizer settings (kept as constants so they are easy to find/tune) ---
# Common English words ("the", "and", "with", ...) carry no matching signal.
STOP_WORDS = "english"
# (1, 1) = single words only. (1, 2) would also use two-word phrases.
NGRAM_RANGE = (1, 1)
# Number of decimal places in the returned 0-100 score.
SCORE_DECIMALS = 2


def _clean_text(value):
    """
    Convert any input value into a safe string.

    * ``None`` (e.g. a NULL database column) becomes ``""``.
    * Non-string values become ``""`` rather than crashing the whole batch.
    * Strings are stripped of leading/trailing whitespace.

    Lower-casing and punctuation handling are done later by TfidfVectorizer.
    """
    if not isinstance(value, str):
        return ""
    return value.strip()


def _build_vectorizer():
    """
    Create a fresh TfidfVectorizer.

    A new instance is created on every call because TF-IDF statistics (the
    vocabulary and IDF weights) depend on the documents being compared. Nothing
    is learned or stored between calls.

    Settings:
      * lowercase=True      -> "Python" and "python" are the same word.
      * stop_words          -> common English filler words are removed.
      * smooth_idf=True     -> idf = ln((1 + n) / (1 + df)) + 1, which avoids
                               division by zero and never gives a word a
                               weight of exactly 0.
      * norm="l2"           -> every document vector is scaled to length 1.
    """
    return TfidfVectorizer(
        lowercase=True,
        stop_words=STOP_WORDS,
        ngram_range=NGRAM_RANGE,
        smooth_idf=True,
        norm="l2",
    )


def _to_score(cosine_value):
    """
    Convert a cosine similarity (0.0 to 1.0) to a 0-100 score.

    The value is clamped first because floating-point arithmetic can produce
    results such as 1.0000000000000002 for identical documents.
    """
    clamped = min(max(float(cosine_value), 0.0), 1.0)
    return round(clamped * 100.0, SCORE_DECIMALS)


def compute_similarity_scores(student_text, internship_texts):
    """
    Score how textually similar a student document is to each internship document.

    Parameters
    ----------
    student_text : str | None
        One text document describing the student (e.g. skills, interests,
        project/resume text). ``None`` or non-string input is treated as empty.
    internship_texts : list[str | None] | None
        One text document per internship (e.g. title + description + required
        skills). ``None`` is treated as an empty list. Individual entries that
        are ``None``/non-string/blank are treated as empty text.

    Returns
    -------
    list[float]
        One score per internship, in the SAME ORDER and with the SAME LENGTH as
        ``internship_texts``. Each score is between 0.0 and 100.0.
        A score of 0.0 means "no usable shared vocabulary", which includes the
        cases where the student text, or that internship's text, is empty or
        made up only of stop words.

    Raises
    ------
    TypeError
        If ``internship_texts`` is a single string (or bytes) instead of a list
        of documents. Iterating over a string would silently treat every
        character as a document, so this is rejected explicitly.

    Notes
    -----
    TF-IDF weights are computed from the student document plus the internship
    documents passed in this call. Therefore the same student/internship pair
    can receive a slightly different score if the surrounding set of
    internships changes. Scores are best used to compare internships within one
    call, not as absolute values across different calls.
    """
    # ---- 1. Validate and normalise the inputs -----------------------------
    if internship_texts is None:
        return []
    if isinstance(internship_texts, (str, bytes)):
        raise TypeError(
            "internship_texts must be a list of strings, not a single string."
        )

    internships = [_clean_text(text) for text in internship_texts]
    scores = [0.0] * len(internships)  # default: 0.0 for every internship
    if not internships:
        return scores  # empty list -> empty result

    student = _clean_text(student_text)

    # ---- 2. Find which documents have at least one usable word ------------
    # The analyzer applies the SAME lower-casing, tokenising and stop-word
    # removal that the vectorizer will use. A document that produces zero
    # tokens (empty, punctuation only, or only stop words) cannot be vectorised
    # and would make scikit-learn raise "empty vocabulary", so it is detected
    # here and simply keeps its default score of 0.0.
    vectorizer = _build_vectorizer()
    analyzer = vectorizer.build_analyzer()

    if not analyzer(student):
        return scores  # nothing to match against -> all zeros

    usable_positions = [
        position for position, text in enumerate(internships) if analyzer(text)
    ]
    if not usable_positions:
        return scores  # no internship has usable text -> all zeros

    # ---- 3. Build TF-IDF vectors ------------------------------------------
    # Row 0 is the student; rows 1..k are the usable internships. IDF is
    # learned from this small corpus, so words appearing in many of these
    # documents are weighted down and rarer, more distinctive words are
    # weighted up.
    corpus = [student] + [internships[position] for position in usable_positions]
    tfidf_matrix = vectorizer.fit_transform(corpus)

    # ---- 4. Cosine similarity: student row vs. every internship row -------
    student_vector = tfidf_matrix[0]
    internship_vectors = tfidf_matrix[1:]
    similarities = cosine_similarity(student_vector, internship_vectors).ravel()

    # ---- 5. Put each score back at its ORIGINAL input position ------------
    for similarity, position in zip(similarities, usable_positions):
        scores[position] = _to_score(similarity)

    return scores
