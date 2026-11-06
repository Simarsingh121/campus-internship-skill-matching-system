"""
Run from the backend folder:
    python -m unittest test_skill_extractor.py -v

These tests do not connect to MySQL. They test the extractor against representative
skill rows and include negative cases to catch accidental substring matches.
"""
import unittest
from skill_extractor import extract_skills

SKILLS = [
    {"skill_id": 1, "skill_name": "Python"},
    {"skill_id": 2, "skill_name": "Java"},
    {"skill_id": 3, "skill_name": "JavaScript"},
    {"skill_id": 4, "skill_name": "SQL"},
    {"skill_id": 5, "skill_name": "C"},
    {"skill_id": 6, "skill_name": "C++"},
    {"skill_id": 7, "skill_name": "Machine Learning"},
    {"skill_id": 8, "skill_name": "Power BI"},
    {"skill_id": 9, "skill_name": "PostgreSQL"},
    {"skill_id": 10, "skill_name": "Scikit-learn"},
    {"skill_id": 11, "skill_name": "Git"},
    {"skill_id": 12, "skill_name": "HTML"},
]


class SkillExtractorTests(unittest.TestCase):
    def names(self, text):
        return {item["skill_name"]: item for item in extract_skills(text, SKILLS)}

    def test_exact_names(self):
        found = self.names("Built dashboards using Python, SQL and Power BI.")
        self.assertTrue({"Python", "SQL", "Power BI"}.issubset(found))
        self.assertEqual(found["Python"]["extraction_method"], "DICTIONARY")

    def test_aliases(self):
        found = self.names("Used JS, Postgres, sklearn and ML in projects.")
        self.assertTrue({"JavaScript", "PostgreSQL", "Scikit-learn", "Machine Learning"}.issubset(found))
        self.assertEqual(found["JavaScript"]["extraction_method"], "DICTIONARY")

    def test_java_does_not_match_javascript(self):
        found = self.names("Developed frontend applications using JavaScript.")
        self.assertIn("JavaScript", found)
        self.assertNotIn("Java", found)

    def test_sql_does_not_match_nosql(self):
        found = self.names("Worked with NoSQL databases.")
        self.assertNotIn("SQL", found)

    def test_c_does_not_match_html_or_cplusplus(self):
        found = self.names("Created pages using HTML and C++.")
        self.assertIn("HTML", found)
        self.assertIn("C++", found)
        self.assertNotIn("C", found)

    def test_single_transposition_typo(self):
        found = self.names("Experience with Pyhton programming.")
        self.assertIn("Python", found)
        self.assertEqual(found["Python"]["extraction_method"], "FUZZY_MATCH")

    def test_no_false_positive_from_unrelated_word(self):
        found = self.names("I am a powerful communicator with strong teamwork.")
        self.assertNotIn("Power BI", found)
        self.assertNotIn("Python", found)

    def test_short_names_are_not_fuzzy_matched(self):
        found = self.names("I used SQ and Jvaa in a project.")
        self.assertNotIn("SQL", found)
        self.assertNotIn("Java", found)

    def test_empty_inputs(self):
        self.assertEqual(extract_skills("", SKILLS), [])
        self.assertEqual(extract_skills("Python", []), [])

    def test_result_shape_and_order(self):
        found = extract_skills("Python and JS", SKILLS)
        self.assertTrue(all(
            set(item) == {"skill_id", "skill_name", "confidence_score", "extraction_method"}
            for item in found
        ))
        self.assertEqual(found, sorted(found, key=lambda x: (-x["confidence_score"], x["skill_name"].casefold())))


if __name__ == "__main__":
    unittest.main()
