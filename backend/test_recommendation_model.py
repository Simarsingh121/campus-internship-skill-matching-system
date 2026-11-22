"""
Run from the backend folder:
    python -m unittest test_recommendation_model -v

These tests do not connect to MySQL and do not import Flask. They only
exercise the TF-IDF + cosine similarity text-matching functions using small,
hand-written example sentences (no random or fabricated training data).
"""
import ast
import inspect
import math
import unittest

import recommendation_model
from recommendation_model import compute_similarity_scores

STUDENT = (
    "Computer science student skilled in Python, SQL and machine learning. "
    "Built data analysis projects using pandas and scikit-learn."
)
DATA_INTERNSHIP = (
    "Data Analyst Intern. Work with Python and SQL to analyse datasets, "
    "build machine learning models and create reports."
)
WEB_INTERNSHIP = (
    "Frontend Developer Intern. Build responsive websites using HTML, CSS "
    "and JavaScript with React."
)
UNRELATED_INTERNSHIP = (
    "Hospitality Intern. Assist catering staff, manage guest bookings and "
    "coordinate banquet events."
)


class NormalMatchingTests(unittest.TestCase):
    def test_related_internship_scores_high_and_in_range(self):
        scores = compute_similarity_scores(STUDENT, [DATA_INTERNSHIP, UNRELATED_INTERNSHIP])
        self.assertGreater(scores[0], 20.0)
        self.assertTrue(all(0.0 <= s <= 100.0 for s in scores))

    def test_identical_text_scores_100(self):
        scores = compute_similarity_scores("python sql analytics", ["python sql analytics"])
        self.assertAlmostEqual(scores[0], 100.0, places=2)

    def test_case_and_punctuation_do_not_change_score(self):
        plain = compute_similarity_scores("python sql", ["python sql", "java"])
        noisy = compute_similarity_scores("PYTHON, SQL!!", ["Python... SQL?", "JAVA"])
        self.assertEqual(plain, noisy)

    def test_hand_calculated_example(self):
        # Corpus = student + 3 internships = 4 documents.
        #   df(python)=2, df(sql)=2, df(java)=1
        #   idf(python)=idf(sql)=ln(5/3)+1, idf(java)=ln(5/2)+1
        # Student vector = equal weight on python and sql -> (0.7071, 0.7071)
        # "python" doc   = (1, 0, 0) -> cosine = 0.7071 -> 70.71
        # "sql" doc      = (0, 1, 0) -> cosine = 0.7071 -> 70.71
        # "java" doc     = shares nothing with the student -> 0.0
        scores = compute_similarity_scores("python sql", ["python", "sql", "java"])
        expected = round(math.sqrt(0.5) * 100, 2)  # 70.71
        self.assertEqual(scores, [expected, expected, 0.0])


class UnrelatedTextTests(unittest.TestCase):
    def test_no_shared_words_scores_zero(self):
        scores = compute_similarity_scores(STUDENT, [UNRELATED_INTERNSHIP])
        self.assertEqual(scores, [0.0])

    def test_unrelated_scores_below_related(self):
        scores = compute_similarity_scores(STUDENT, [UNRELATED_INTERNSHIP, DATA_INTERNSHIP])
        self.assertLess(scores[0], scores[1])


class EmptyInputTests(unittest.TestCase):
    def test_empty_student_text(self):
        self.assertEqual(compute_similarity_scores("", [DATA_INTERNSHIP, WEB_INTERNSHIP]), [0.0, 0.0])

    def test_whitespace_only_student_text(self):
        self.assertEqual(compute_similarity_scores("   \n\t ", [DATA_INTERNSHIP]), [0.0])

    def test_none_student_text(self):
        self.assertEqual(compute_similarity_scores(None, [DATA_INTERNSHIP]), [0.0])

    def test_empty_internship_list(self):
        self.assertEqual(compute_similarity_scores(STUDENT, []), [])

    def test_none_internship_list(self):
        self.assertEqual(compute_similarity_scores(STUDENT, None), [])

    def test_both_empty(self):
        self.assertEqual(compute_similarity_scores("", []), [])

    def test_empty_internship_text_keeps_position(self):
        scores = compute_similarity_scores(STUDENT, ["", DATA_INTERNSHIP, "   ", None])
        self.assertEqual(len(scores), 4)
        self.assertEqual(scores[0], 0.0)
        self.assertGreater(scores[1], 0.0)
        self.assertEqual(scores[2], 0.0)
        self.assertEqual(scores[3], 0.0)

    def test_all_internship_texts_empty(self):
        self.assertEqual(compute_similarity_scores(STUDENT, ["", None, "  "]), [0.0, 0.0, 0.0])

    def test_stop_words_only_student(self):
        self.assertEqual(
            compute_similarity_scores("the and of with a to", [DATA_INTERNSHIP]), [0.0]
        )

    def test_stop_words_only_internship(self):
        scores = compute_similarity_scores(STUDENT, ["the and of with a to", DATA_INTERNSHIP])
        self.assertEqual(scores[0], 0.0)
        self.assertGreater(scores[1], 0.0)

    def test_punctuation_only_text(self):
        self.assertEqual(compute_similarity_scores("!!! ??? ...", ["--- ***"]), [0.0])

    def test_non_string_entries_do_not_crash(self):
        scores = compute_similarity_scores(STUDENT, [123, DATA_INTERNSHIP, ["python"]])
        self.assertEqual(scores[0], 0.0)
        self.assertGreater(scores[1], 0.0)
        self.assertEqual(scores[2], 0.0)

    def test_single_string_instead_of_list_is_rejected(self):
        with self.assertRaises(TypeError):
            compute_similarity_scores(STUDENT, DATA_INTERNSHIP)


class MultipleInternshipTests(unittest.TestCase):
    def setUp(self):
        self.internships = [WEB_INTERNSHIP, DATA_INTERNSHIP, UNRELATED_INTERNSHIP]

    def test_one_score_per_internship_in_input_order(self):
        scores = compute_similarity_scores(STUDENT, self.internships)
        self.assertEqual(len(scores), 3)
        # Position 1 (data internship) must be the best match for this student.
        self.assertEqual(scores.index(max(scores)), 1)
        self.assertEqual(scores[2], 0.0)

    def test_reversing_input_reverses_output(self):
        forward = compute_similarity_scores(STUDENT, self.internships)
        backward = compute_similarity_scores(STUDENT, list(reversed(self.internships)))
        for a, b in zip(forward, reversed(backward)):
            self.assertAlmostEqual(a, b, places=2)

    def test_duplicate_internships_get_equal_scores(self):
        scores = compute_similarity_scores(STUDENT, [DATA_INTERNSHIP, WEB_INTERNSHIP, DATA_INTERNSHIP])
        self.assertEqual(scores[0], scores[2])

    def test_deterministic_and_inputs_not_modified(self):
        internships = list(self.internships)
        first = compute_similarity_scores(STUDENT, internships)
        second = compute_similarity_scores(STUDENT, internships)
        self.assertEqual(first, second)
        self.assertEqual(internships, self.internships)

    def test_scores_are_plain_floats_in_range(self):
        scores = compute_similarity_scores(STUDENT, self.internships)
        for score in scores:
            self.assertIsInstance(score, float)
            self.assertGreaterEqual(score, 0.0)
            self.assertLessEqual(score, 100.0)


class ModuleRulesTests(unittest.TestCase):
    def test_module_does_not_import_flask_or_mysql(self):
        tree = ast.parse(inspect.getsource(recommendation_model))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for forbidden in ("flask", "mysql", "db", "werkzeug", "random"):
            self.assertNotIn(forbidden, imported)


if __name__ == "__main__":
    unittest.main()
