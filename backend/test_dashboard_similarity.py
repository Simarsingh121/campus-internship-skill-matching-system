"""
Run from the backend folder:
    python -m unittest test_dashboard_similarity -v

These tests do NOT connect to MySQL. A small fake cursor stands in for the
database and returns hand-written rows, so they check how app.py USES the
database results (ordering, eligibility, query count, error handling) and how
the real student_dashboard.html template renders them.

They cannot prove that the SQL text itself runs on MySQL 8.4. That needs a
manual run against the real database (see the steps in the hand-over notes).
"""
import ast
import copy
import inspect
import os
import sys
import types
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

# app.py refuses to start without a SECRET_KEY. setdefault keeps a real one if
# backend/.env already provides it.
os.environ.setdefault("SECRET_KEY", "test-only-secret-key")

# db.py imports mysql.connector at import time. If the connector is not
# installed in the environment running the tests, register a tiny stand-in so
# app.py can still be imported. It is never used to connect to anything.
try:
    import mysql.connector  # noqa: F401
except ImportError:
    _mysql = types.ModuleType("mysql")
    _connector = types.ModuleType("mysql.connector")
    _connector.Error = type("Error", (Exception,), {})
    _connector.connect = lambda *a, **k: None
    _mysql.connector = _connector
    sys.modules["mysql"] = _mysql
    sys.modules["mysql.connector"] = _connector

import app as dashboard_app  # noqa: E402  (the backend/app.py module)

STUDENT_PROFILE = "MCA student interested in data analysis and machine learning."
STUDENT_RESUME = (
    "Built data analysis projects in Python and SQL using pandas. "
    "Trained machine learning models and wrote reports."
)
DATA_TEXT = "Data Analyst Intern. Analyse datasets with Python and SQL and build machine learning models."
WEB_TEXT = "Frontend Developer Intern. Build responsive websites with HTML, CSS and JavaScript."
HOTEL_TEXT = "Hospitality Intern. Assist catering staff and coordinate banquet events."


def make_item(opportunity_id, title, description, is_eligible, weighted,
              matched=(), missing_required=(), missing_preferred=()):
    """One dashboard row, shaped like the dict student_dashboard() builds."""
    return {
        "opportunity_id": opportunity_id,
        "title": title,
        "description": description,
        "is_eligible": is_eligible,
        "weighted_skill_match_pct": weighted,
        "matched_skills": list(matched),
        "missing_required_skills": list(missing_required),
        "missing_preferred_skills": list(missing_preferred),
        "eligible": bool(is_eligible),
        "match_percentage": round(float(weighted or 0), 1),
        "eligibility_reasons": [] if is_eligible else ["Missing required skills"],
    }


class FakeCursor:
    """Minimal stand-in for a mysql-connector dictionary cursor (helper tests)."""

    def __init__(self, resume_text=None, skills=(), fail_on=None):
        self.resume_text = resume_text
        self.skills = list(skills)
        self.fail_on = fail_on
        self.executed = []          # list of (sql, params)
        self._rows = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("simulated database failure")
        if "FROM resumes" in sql:
            self._rows = [] if self.resume_text is None else [{"resume_text": self.resume_text}]
        elif "FROM student_skills" in sql:
            self._rows = [{"skill_name": name} for name in self.skills]
        else:
            raise AssertionError("Unexpected query from apply_text_similarity: " + sql)

    def fetchall(self):
        return self._rows

    def all_sql(self):
        return "\n".join(sql for sql, _ in self.executed)


def run_helper(items, cursor=None, student=None):
    cursor = cursor or FakeCursor(resume_text=STUDENT_RESUME, skills=["Python", "SQL"])
    student = student if student is not None else {"profile_summary": STUDENT_PROFILE}
    dashboard_app.apply_text_similarity(cursor, student, 7, items)
    return cursor


def titles(items):
    return [item["title"] for item in items]


class ApplyTextSimilarityTests(unittest.TestCase):
    def sample_items(self):
        return [
            make_item(1, "Web", WEB_TEXT, 1, Decimal("50.00")),
            make_item(2, "Data", DATA_TEXT, 1, Decimal("50.00")),
            make_item(3, "Hotel", HOTEL_TEXT, 1, Decimal("50.00")),
        ]

    # --- scores -----------------------------------------------------------
    def test_every_item_gets_a_score_in_range(self):
        items = self.sample_items()
        run_helper(items)
        for item in items:
            self.assertIsInstance(item["text_similarity_pct"], float)
            self.assertTrue(0.0 <= item["text_similarity_pct"] <= 100.0)

    def test_related_internship_scores_higher_than_unrelated(self):
        items = self.sample_items()
        run_helper(items)
        by_title = {i["title"]: i["text_similarity_pct"] for i in items}
        self.assertGreater(by_title["Data"], by_title["Web"])
        self.assertEqual(by_title["Hotel"], 0.0)

    # --- eligibility is untouched ----------------------------------------
    def test_eligibility_and_skill_match_fields_are_never_modified(self):
        items = [
            make_item(1, "Data", DATA_TEXT, 1, Decimal("80.00")),
            make_item(2, "Web", WEB_TEXT, 0, Decimal("90.00"), missing_required=["React"]),
            make_item(3, "Hotel", HOTEL_TEXT, None, None),
        ]
        before = {i["opportunity_id"]: copy.deepcopy(i) for i in items}
        run_helper(items)
        protected = ("is_eligible", "eligible", "eligibility_reasons",
                     "weighted_skill_match_pct", "match_percentage",
                     "matched_skills", "missing_required_skills", "missing_preferred_skills")
        for item in items:
            for key in protected:
                self.assertEqual(item[key], before[item["opportunity_id"]][key], key)

    def test_ineligible_internship_never_outranks_eligible_one(self):
        # The ineligible internship has the BEST text match and the highest skill %.
        items = [
            make_item(1, "Hotel", HOTEL_TEXT, 1, Decimal("10.00")),
            make_item(2, "Perfect text", STUDENT_RESUME, 0, Decimal("99.00"),
                      missing_required=["Docker"]),
        ]
        run_helper(items)
        self.assertEqual(titles(items), ["Hotel", "Perfect text"])
        self.assertEqual(items[1]["is_eligible"], 0)
        self.assertFalse(items[1]["eligible"])
        self.assertGreater(items[1]["text_similarity_pct"], items[0]["text_similarity_pct"])

    def test_unavailable_eligibility_stays_after_eligible_items(self):
        items = [
            make_item(1, "Hotel", HOTEL_TEXT, 1, Decimal("0.00")),
            make_item(2, "Data", DATA_TEXT, None, None),
        ]
        run_helper(items)
        self.assertEqual(titles(items), ["Hotel", "Data"])

    # --- ordering ---------------------------------------------------------
    def test_similarity_only_breaks_ties_in_skill_match(self):
        items = [
            make_item(1, "Hotel tie", HOTEL_TEXT, 1, Decimal("50.00")),
            make_item(2, "Data tie", DATA_TEXT, 1, Decimal("50.00")),
            make_item(3, "High skill", HOTEL_TEXT, 1, Decimal("60.00")),
            make_item(4, "Low skill", STUDENT_RESUME, 1, Decimal("40.00")),
        ]
        run_helper(items)
        # Skill match decides first: 60, then the 50/50 tie (text decides), then 40,
        # even though "Low skill" has the best text similarity of all.
        self.assertEqual(titles(items), ["High skill", "Data tie", "Hotel tie", "Low skill"])

    def test_full_ties_keep_the_sql_deadline_order(self):
        # Identical title + description + skills -> identical similarity, so the
        # original (deadline) order must survive. Items are told apart by id.
        items = [make_item(n, "Data Intern", DATA_TEXT, 1, Decimal("50.00")) for n in (11, 12, 13)]
        run_helper(items)
        self.assertEqual(len({i["text_similarity_pct"] for i in items}), 1)
        self.assertEqual([i["opportunity_id"] for i in items], [11, 12, 13])

    def test_switch_off_shows_scores_but_keeps_sql_order(self):
        items = self.sample_items()           # SQL order: Web, Data, Hotel
        with mock.patch.object(dashboard_app, "TEXT_SIMILARITY_AS_TIEBREAKER", False):
            run_helper(items)
        self.assertEqual(titles(items), ["Web", "Data", "Hotel"])
        self.assertTrue(all(i["text_similarity_pct"] is not None for i in items))

    # --- queries ----------------------------------------------------------
    def test_exactly_two_queries_regardless_of_internship_count(self):
        for count in (1, 5, 60):
            items = [make_item(n, f"Job {n}", DATA_TEXT, 1, Decimal("10.00")) for n in range(count)]
            cursor = run_helper(items)
            self.assertEqual(len(cursor.executed), 2, f"{count} internships")

    def test_no_queries_for_an_empty_list(self):
        cursor = run_helper([])
        self.assertEqual(cursor.executed, [])

    def test_unconfirmed_resume_detections_are_never_read(self):
        cursor = run_helper(self.sample_items())
        sql = cursor.all_sql()
        self.assertNotIn("resume_skills", sql)
        self.assertIn("FROM student_skills", sql)
        self.assertIn("'RESUME_CONFIRMED', 'MANUAL'", sql)
        # Check the function's code (not its docstring, which names the table
        # precisely to say it is never read).
        function = ast.parse(inspect.getsource(dashboard_app.apply_text_similarity)).body[0]
        code_without_docstring = "\n".join(ast.unparse(node) for node in function.body[1:])
        self.assertNotIn("resume_skills", code_without_docstring)

    def test_resume_query_is_scoped_to_this_students_current_processed_resume(self):
        cursor = run_helper(self.sample_items())
        resume_sql, resume_params = cursor.executed[0]
        self.assertIn("student_id = %s", resume_sql)
        self.assertIn("is_current = TRUE", resume_sql)
        self.assertIn("parse_status = 'PROCESSED'", resume_sql)
        self.assertNotIn("file_data", resume_sql)
        self.assertEqual(resume_params, (dashboard_app.RESUME_TEXT_CHAR_LIMIT, 7))
        _, skill_params = cursor.executed[1]
        self.assertEqual(skill_params, (7,))

    # --- safe handling of missing / empty data ---------------------------
    def test_missing_resume_still_scores_from_profile_and_skills(self):
        items = self.sample_items()
        run_helper(items, cursor=FakeCursor(resume_text=None, skills=["Python", "SQL"]))
        self.assertTrue(all(i["text_similarity_pct"] is not None for i in items))
        self.assertGreater(
            next(i for i in items if i["title"] == "Data")["text_similarity_pct"], 0.0)

    def test_blank_resume_text_is_treated_as_missing(self):
        items = self.sample_items()
        run_helper(items, cursor=FakeCursor(resume_text="   \n ", skills=["Python"]))
        self.assertTrue(all(i["text_similarity_pct"] is not None for i in items))

    def test_no_student_text_at_all_leaves_scores_none_and_order_unchanged(self):
        items = self.sample_items()
        run_helper(items, cursor=FakeCursor(resume_text=None, skills=[]),
                   student={"profile_summary": None})
        self.assertEqual(titles(items), ["Web", "Data", "Hotel"])
        self.assertTrue(all(i["text_similarity_pct"] is None for i in items))

    def test_internship_with_empty_description_and_no_skills(self):
        items = [make_item(1, "Data", None, 1, None), make_item(2, "Web", "", 1, None)]
        run_helper(items)
        self.assertTrue(all(isinstance(i["text_similarity_pct"], float) for i in items))

    # --- failures never break the dashboard ------------------------------
    def test_library_missing_disables_similarity_without_error(self):
        items = self.sample_items()
        with mock.patch.object(dashboard_app, "compute_similarity_scores", None):
            cursor = run_helper(items)
        self.assertEqual(cursor.executed, [])      # not even a query is wasted
        self.assertEqual(titles(items), ["Web", "Data", "Hotel"])
        self.assertTrue(all(i["text_similarity_pct"] is None for i in items))

    def test_database_error_is_swallowed_and_logged(self):
        items = self.sample_items()
        before = copy.deepcopy(items)
        with self.assertLogs(dashboard_app.app.logger, level="ERROR"):
            run_helper(items, cursor=FakeCursor(skills=["Python"], fail_on="FROM student_skills"))
        self.assertEqual(titles(items), titles(before))
        self.assertTrue(all(i["text_similarity_pct"] is None for i in items))

    def test_model_error_is_swallowed_and_logged(self):
        items = self.sample_items()
        with mock.patch.object(dashboard_app, "compute_similarity_scores",
                               side_effect=ValueError("boom")):
            with self.assertLogs(dashboard_app.app.logger, level="ERROR"):
                run_helper(items)
        self.assertEqual(titles(items), ["Web", "Data", "Hotel"])
        self.assertTrue(all(i["text_similarity_pct"] is None for i in items))

    def test_wrong_length_model_result_cannot_corrupt_the_list(self):
        items = self.sample_items()
        with mock.patch.object(dashboard_app, "compute_similarity_scores", return_value=[99.0]):
            run_helper(items)
        # zip() stops at the shortest list; the rest stay None and nothing crashes.
        self.assertEqual(len(items), 3)
        self.assertEqual([i["text_similarity_pct"] for i in items][1:], [None, None])


class TextDocumentBuilderTests(unittest.TestCase):
    def test_student_document_skips_none_and_blank_parts(self):
        doc = dashboard_app.build_student_text_document(None, "  ", ["Python", "SQL"])
        self.assertEqual(doc, "Python, SQL")

    def test_student_document_empty_when_nothing_is_available(self):
        self.assertEqual(dashboard_app.build_student_text_document(None, None, []), "")

    def test_internship_document_has_title_description_and_skills(self):
        doc = dashboard_app.build_internship_text_document("Data Intern", "Analyse data", ["Python", "SQL"])
        self.assertEqual(doc, "Data Intern\nAnalyse data\nPython, SQL")


# ---------------------------------------------------------------------------
# Route-level tests: the real /student/dashboard route and real template, with a
# fake database connection.
# ---------------------------------------------------------------------------
STUDENT_ROW = {
    "student_id": 7, "registration_no": "MCA2027-01", "department_id": 1,
    "cgpa": Decimal("8.20"), "graduation_year": 2027, "phone": None,
    "profile_summary": STUDENT_PROFILE,
}


def dashboard_row(opportunity_id, title, description, days, is_eligible, weighted):
    """One row as the main dashboard query returns it (SQL order is the caller's job)."""
    return {
        "opportunity_id": opportunity_id, "title": title, "description": description,
        "location": "Remote", "minimum_compensation": None, "maximum_compensation": None,
        "compensation_period": "UNSPECIFIED", "minimum_cgpa": Decimal("6.00"),
        "minimum_graduation_year": None, "maximum_graduation_year": None,
        "application_deadline": date.today() + timedelta(days=days),
        "company_name": "Acme Ltd", "is_eligible": is_eligible,
        "cgpa_eligible": 1, "graduation_year_eligible": 1, "department_eligible": 1,
        "missing_required_skill_count": 0 if is_eligible else 1,
        "weighted_skill_match_pct": weighted,
    }


class FakeDashboardCursor:
    """Answers each query the dashboard route runs, by recognising its SQL."""

    def __init__(self, db):
        self.db = db
        self._rows = []

    def execute(self, sql, params=None):
        self.db.executed.append(sql)
        if self.db.fail_on and self.db.fail_on in sql:
            raise RuntimeError("simulated database failure")
        if "FROM students" in sql:
            self._rows = [dict(self.db.student)] if self.db.student else []
        elif "FROM resumes" in sql:
            text = self.db.resume_text
            self._rows = [] if text is None else [{"resume_text": text}]
        elif "FROM student_skills ss" in sql:
            self._rows = [{"skill_name": n} for n in self.db.confirmed_skills]
        elif "vw_student_opportunity_match" in sql:
            self._rows = [dict(r) for r in self.db.opportunities]
        elif "FROM opportunity_skills os" in sql:
            self._rows = [dict(r) for r in self.db.skill_rows]
        elif "COUNT(*)" in sql:
            self._rows = [{"total": len(self.db.opportunities) if "FROM opportunities" in sql else 0}]
        else:                                   # recent applications, offers
            self._rows = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class FakeConnection:
    def __init__(self, opportunities, skill_rows=(), student=STUDENT_ROW,
                 resume_text=STUDENT_RESUME, confirmed_skills=("Python", "SQL"), fail_on=None):
        self.opportunities = list(opportunities)
        self.skill_rows = list(skill_rows)
        self.student = student
        self.resume_text = resume_text
        self.confirmed_skills = list(confirmed_skills)
        self.fail_on = fail_on
        self.executed = []

    def cursor(self, dictionary=False):
        return FakeDashboardCursor(self)

    def close(self):
        pass


class DashboardRouteTests(unittest.TestCase):
    def setUp(self):
        dashboard_app.app.config["TESTING"] = True
        self.client = dashboard_app.app.test_client()
        with self.client.session_transaction() as sess:
            sess["user_id"] = 1
            sess["role"] = "STUDENT"

    def get_dashboard(self, connection):
        with mock.patch.object(dashboard_app, "get_db_connection", return_value=connection):
            return self.client.get("/student/dashboard")

    def sql_order_rows(self):
        # Rows exactly as the SQL ORDER BY would return them:
        # eligible first, skill % descending, then earliest deadline.
        return [
            dashboard_row(1, "Hospitality Intern", HOTEL_TEXT, 5, 1, Decimal("50.00")),
            dashboard_row(2, "Data Analyst Intern", DATA_TEXT, 20, 1, Decimal("50.00")),
            dashboard_row(3, "Frontend Intern", WEB_TEXT, 10, 0, Decimal("90.00")),
        ]

    def test_dashboard_orders_ties_by_similarity_and_keeps_eligibility(self):
        connection = FakeConnection(self.sql_order_rows())
        response = self.get_dashboard(connection)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        # Tie at 50% skill match: the data internship now comes before the hotel
        # one although its deadline is later. The ineligible one stays last even
        # though its skill % is the highest.
        self.assertLess(html.index("Data Analyst Intern"), html.index("Hospitality Intern"))
        self.assertLess(html.index("Hospitality Intern"), html.index("Frontend Intern"))

        self.assertEqual(html.count('class="eligibility yes"'), 2)
        self.assertEqual(html.count('class="eligibility no"'), 1)
        self.assertEqual(html.count("Text similarity (informational)"), 3)
        self.assertIn("text similarity breaks ties", html)

    def test_dashboard_makes_a_constant_number_of_extra_queries(self):
        def run(count):
            rows = [dashboard_row(n, f"Job {n}", DATA_TEXT, n, 1, Decimal("10.00"))
                    for n in range(1, count + 1)]
            connection = FakeConnection(rows)
            self.assertEqual(self.get_dashboard(connection).status_code, 200)
            return connection.executed

        few, many = run(3), run(40)
        self.assertEqual(len(few), len(many))
        for executed in (few, many):
            self.assertEqual(sum("FROM resumes" in q for q in executed), 1)
            self.assertEqual(sum("FROM student_skills ss" in q for q in executed), 1)
            self.assertFalse(any("resume_skills" in q for q in executed))

    def test_dashboard_still_renders_when_scikit_learn_is_unavailable(self):
        connection = FakeConnection(self.sql_order_rows())
        with mock.patch.object(dashboard_app, "compute_similarity_scores", None):
            response = self.get_dashboard(connection)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Text similarity", html)
        self.assertNotIn("breaks ties", html)
        # Original SQL order is preserved.
        self.assertLess(html.index("Hospitality Intern"), html.index("Data Analyst Intern"))
        self.assertLess(html.index("Data Analyst Intern"), html.index("Frontend Intern"))

    def test_dashboard_still_renders_when_the_similarity_query_fails(self):
        connection = FakeConnection(self.sql_order_rows(), fail_on="FROM resumes")
        with self.assertLogs(dashboard_app.app.logger, level="ERROR"):
            response = self.get_dashboard(connection)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Text similarity", html)
        self.assertLess(html.index("Hospitality Intern"), html.index("Data Analyst Intern"))
        self.assertEqual(html.count('class="eligibility yes"'), 2)

    def test_student_without_resume_profile_or_skills_sees_the_normal_dashboard(self):
        student = dict(STUDENT_ROW, profile_summary=None)
        connection = FakeConnection(self.sql_order_rows(), student=student,
                                    resume_text=None, confirmed_skills=())
        response = self.get_dashboard(connection)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Text similarity", html)
        self.assertLess(html.index("Hospitality Intern"), html.index("Data Analyst Intern"))

    def test_no_open_internships(self):
        response = self.get_dashboard(FakeConnection([]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("No open internships are available right now.",
                      response.get_data(as_text=True))

    def test_student_profile_missing_path_is_unchanged(self):
        response = self.get_dashboard(FakeConnection([], student=None))
        self.assertEqual(response.status_code, 200)

    def test_non_student_is_still_redirected_to_login(self):
        with self.client.session_transaction() as sess:
            sess["role"] = "ADMIN"
        response = self.client.get("/student/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])


class DependencyRulesTests(unittest.TestCase):
    def test_requirements_lists_scikit_learn(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")
        with open(path, encoding="ascii") as handle:
            names = [line.split("==")[0].strip().lower() for line in handle if line.strip()]
        self.assertIn("scikit-learn", names)


if __name__ == "__main__":
    unittest.main()
