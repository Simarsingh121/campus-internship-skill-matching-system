from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash, generate_password_hash
from db import get_db_connection
from mysql.connector import Error
from dotenv import load_dotenv
import os
import re
import logging
from io import BytesIO
from flask import send_file
import hashlib
from datetime import date, datetime

import resume_parser
from skill_extractor import extract_skills

# TF-IDF text similarity is an optional, informational feature. If scikit-learn
# (or one of its dependencies) is missing or broken, the rest of the application
# must keep working, so a failed import disables only the similarity score
# instead of stopping app start-up.
try:
    from recommendation_model import compute_similarity_scores
except Exception as _text_similarity_import_error:  # ImportError or a broken binary dependency
    compute_similarity_scores = None
    logging.getLogger(__name__).warning(
        "Text similarity disabled: could not import recommendation_model (%s). "
        "Install scikit-learn to enable it.", _text_similarity_import_error
    )

# Load local environment variables before reading application configuration.
load_dotenv()

app = Flask(__name__)
secret_key = os.getenv("SECRET_KEY")
if not secret_key:
    raise RuntimeError(
        "SECRET_KEY is missing. Add a strong random SECRET_KEY to backend/.env "
        "before starting the application."
    )

app.config["SECRET_KEY"] = secret_key
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("SESSION_COOKIE_SECURE", "0").strip().lower() in {
    "1", "true", "yes", "on"
}

# Resume uploads: Flask refuses any request body larger than this (5 MB file + form overhead).
# The exact 5 MB file limit is checked again in resume_parser.validate_upload().
app.config["MAX_CONTENT_LENGTH"] = resume_parser.MAX_FILE_BYTES + 512 * 1024


@app.route("/")
def home():
    if "user_id" in session:
        if session.get("role") == "ADMIN":
            return redirect(url_for("admin_dashboard"))
        if session.get("role") == "STUDENT":
            return redirect(url_for("student_dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        connection = get_db_connection()

        if connection is None:
            flash("Database connection failed.", "danger")
            return render_template("login.html")

        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT user_id, full_name, email, password_hash, role
                FROM users
                WHERE email = %s AND account_status = 'ACTIVE'
                """,
                (email,)
            )
            user = cursor.fetchone()

            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["user_id"]
                session["full_name"] = user["full_name"]
                session["role"] = user["role"]

                if user["role"] == "ADMIN":
                    return redirect(url_for("admin_dashboard"))
                return redirect(url_for("student_dashboard"))

            flash("Invalid email or password.", "danger")
        finally:
            cursor.close()
            connection.close()

    return render_template("login.html")



# ===========================================================================
# STUDENT REGISTRATION
# Public sign-up creates an INACTIVE account. An administrator must activate
# it from Student Management before the student can log in.
# ===========================================================================

@app.route("/register", methods=["GET", "POST"])
def student_register():
    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed. Please try again.", "danger")
        return redirect(url_for("login"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT department_id, department_name FROM departments ORDER BY department_name")
        departments = cursor.fetchall()

        if request.method == "GET":
            return render_template("register.html", departments=departments)

        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        registration_no = request.form.get("registration_no", "").strip().upper()
        department_raw = request.form.get("department_id", "").strip()
        cgpa_raw = request.form.get("cgpa", "").strip()
        graduation_year_raw = request.form.get("graduation_year", "").strip()
        phone = request.form.get("phone", "").strip() or None
        profile_summary = request.form.get("profile_summary", "").strip() or None

        errors = []
        if not full_name or len(full_name) > 100:
            errors.append("Enter your full name (maximum 100 characters).")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 150:
            errors.append("Enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must contain at least 8 characters.")
        if password != confirm_password:
            errors.append("Password and confirm password do not match.")
        if not registration_no or len(registration_no) > 30:
            errors.append("Enter a valid registration number (maximum 30 characters).")
        if not department_raw.isdigit() or int(department_raw) not in {int(d["department_id"]) for d in departments}:
            errors.append("Select a valid department.")
        try:
            cgpa = float(cgpa_raw)
            if not 0 <= cgpa <= 10:
                raise ValueError
        except (TypeError, ValueError):
            cgpa = None
            errors.append("CGPA must be a number between 0 and 10.")
        try:
            graduation_year = int(graduation_year_raw)
            if not 2000 <= graduation_year <= 2155:
                raise ValueError
        except (TypeError, ValueError):
            graduation_year = None
            errors.append("Enter a valid graduation year between 2000 and 2155.")
        if phone and len(phone) > 20:
            errors.append("Phone number must be 20 characters or fewer.")
        if profile_summary and len(profile_summary) > 2000:
            errors.append("Profile summary must be 2,000 characters or fewer.")

        if errors:
            for message in errors:
                flash(message, "warning")
            return render_template("register.html", departments=departments)

        cursor.execute("SELECT user_id FROM users WHERE email = %s", (email,))
        if cursor.fetchone():
            flash("An account with this email already exists.", "warning")
            return render_template("register.html", departments=departments)

        cursor.execute("SELECT student_id FROM students WHERE registration_no = %s", (registration_no,))
        if cursor.fetchone():
            flash("This registration number is already registered.", "warning")
            return render_template("register.html", departments=departments)

        begin_transaction(connection)
        cursor.execute("""
            INSERT INTO users (full_name, email, password_hash, role, account_status)
            VALUES (%s, %s, %s, 'STUDENT', 'INACTIVE')
        """, (full_name, email, generate_password_hash(password),))
        user_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO students
                (user_id, registration_no, department_id, cgpa, graduation_year, phone, profile_summary)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (user_id, registration_no, int(department_raw), cgpa,
              graduation_year, phone, profile_summary))
        connection.commit()
        flash("Registration submitted. Your account is pending administrator approval. You can log in after it is activated.", "success")
        return redirect(url_for("login"))

    except Error as exc:
        connection.rollback()
        app.logger.exception("Student self-registration failed: %s", exc)
        flash("Registration could not be completed. Check whether the email or registration number is already used.", "danger")
        return render_template("register.html", departments=departments)
    finally:
        cursor.close()
        connection.close()


# --- TF-IDF text similarity for the student dashboard -----------------------
# The score is INFORMATIONAL and a SECONDARY ranking tie-breaker only. It is
# never used for eligibility, never replaces weighted_skill_match_pct, and is
# not a probability or a selection prediction.
RESUME_TEXT_CHAR_LIMIT = 20000          # cap on resume characters read per request
TEXT_SIMILARITY_AS_TIEBREAKER = True    # False = show the score, keep the SQL ordering


def _join_text_parts(parts):
    """Join the non-blank string fragments with newlines (None/blank are skipped)."""
    return "\n".join(
        part.strip() for part in parts if isinstance(part, str) and part.strip()
    )


def build_student_text_document(profile_summary, resume_text, skill_names):
    """Student document = profile summary + current resume text + confirmed skills."""
    return _join_text_parts([profile_summary, resume_text, ", ".join(skill_names)])


def build_internship_text_document(title, description, skill_names):
    """Internship document = title + description + required/preferred skill names."""
    return _join_text_parts([title, description, ", ".join(skill_names)])


def apply_text_similarity(cursor, student, student_id, opportunities):
    """
    Add item['text_similarity_pct'] to every dashboard opportunity.

    * Value is a 0-100 float, or None when no score could be computed
      (no student text, scikit-learn missing, or any error below).
    * Uses the caller's cursor; the caller closes it. Exactly two queries,
      however many internships are listed (no N+1). Internship titles,
      descriptions and skill names were already loaded by the dashboard.
    * Reads only student_skills (confirmed or manual skills). It never reads
      resume_skills, so unreviewed or rejected detections are never used.
    * Never changes eligibility fields or weighted_skill_match_pct.
    * On success only, re-orders ties: eligible first, then weighted skill match
      (both exactly as the SQL ORDER BY), then text similarity. The sort is
      stable, so remaining ties keep the SQL deadline order.
    * Never raises: failures are logged and the dashboard renders as before.
    """
    for item in opportunities:
        item["text_similarity_pct"] = None
    if not opportunities or compute_similarity_scores is None:
        return

    try:
        # Query 1: only THIS student's current, successfully parsed resume.
        # Only the first RESUME_TEXT_CHAR_LIMIT characters are read; the file
        # itself (file_data) is never loaded.
        cursor.execute(
            """
            SELECT LEFT(extracted_text, %s) AS resume_text
            FROM resumes
            WHERE student_id = %s
              AND is_current = TRUE
              AND parse_status = 'PROCESSED'
            LIMIT 1
            """,
            (RESUME_TEXT_CHAR_LIMIT, student_id)
        )
        resume_rows = cursor.fetchall()
        resume_text = resume_rows[0]["resume_text"] if resume_rows else None

        # Query 2: confirmed/manual skills only.
        cursor.execute(
            """
            SELECT sk.skill_name
            FROM student_skills ss
            JOIN skills sk ON sk.skill_id = ss.skill_id
            WHERE ss.student_id = %s
              AND ss.verified_source IN ('RESUME_CONFIRMED', 'MANUAL')
            ORDER BY sk.skill_name
            """,
            (student_id,)
        )
        student_skill_names = [row["skill_name"] for row in cursor.fetchall()]

        student_document = build_student_text_document(
            student.get("profile_summary"), resume_text, student_skill_names
        )
        if not student_document:
            return  # nothing to compare: leave every score as None

        # matched + missing required + missing preferred = every required or
        # preferred skill of the internship (already built by the dashboard).
        internship_documents = [
            build_internship_text_document(
                item["title"],
                item.get("description"),
                item["matched_skills"]
                + item["missing_required_skills"]
                + item["missing_preferred_skills"],
            )
            for item in opportunities
        ]

        scores = compute_similarity_scores(student_document, internship_documents)
        for item, score in zip(opportunities, scores):
            item["text_similarity_pct"] = float(score)

        if TEXT_SIMILARITY_AS_TIEBREAKER:
            # Same first two keys as the SQL ORDER BY; text similarity third.
            # sorted() + slice assignment: the list is replaced only if the
            # whole sort succeeds.
            opportunities[:] = sorted(opportunities, key=lambda item: (
                0 if item["is_eligible"] == 1 else 1,
                -(item["weighted_skill_match_pct"] or 0),
                -(item["text_similarity_pct"] or 0),
            ))
    except Exception:
        app.logger.exception("Text similarity failed for student_id=%s", student_id)
        for item in opportunities:
            item["text_similarity_pct"] = None


@app.route("/student/dashboard")
def student_dashboard():
    if "user_id" not in session or session.get("role") != "STUDENT":
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("login"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT student_id, registration_no, department_id, cgpa,
                   graduation_year, phone, profile_summary
            FROM students
            WHERE user_id = %s
            """,
            (session["user_id"],)
        )
        student = cursor.fetchone()

        if not student:
            flash("Student profile was not found for this account.", "warning")
            return render_template(
                "student_dashboard.html",
                student=None,
                stats={"applications": 0, "under_review": 0,
                       "shortlisted": 0, "available": 0},
                applications=[],
                opportunities=[]
            )

        student_id = student["student_id"]

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM applications
            WHERE student_id = %s
            """,
            (student_id,)
        )
        application_total = cursor.fetchone()["total"]

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM applications
            WHERE student_id = %s AND status = 'UNDER_REVIEW'
            """,
            (student_id,)
        )
        under_review = cursor.fetchone()["total"]

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM applications
            WHERE student_id = %s AND status = 'SHORTLISTED'
            """,
            (student_id,)
        )
        shortlisted = cursor.fetchone()["total"]

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM opportunities
            WHERE status = 'PUBLISHED'
              AND opportunity_type = 'INTERNSHIP'
              AND application_deadline >= CURRENT_DATE()
            """
        )
        available = cursor.fetchone()["total"]

        
        
        # Fetch the student's recent applications
        cursor.execute(
            """
            SELECT o.title AS opportunity_title,
                   c.company_name,
                   a.application_date,
                   a.status
            FROM applications a
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            WHERE a.student_id = %s
            ORDER BY a.application_date DESC
            LIMIT 5
            """,
            (student_id,)
        )
        applications = cursor.fetchall()

        # Show only offers belonging to this student. The application join is
        # the ownership boundary; a student cannot view another student's offer.
        cursor.execute(
            """
            SELECT f.offer_id, f.offer_date, f.compensation,
                   f.compensation_period, f.joining_date, f.offer_status,
                   o.title AS opportunity_title, c.company_name
            FROM offers f
            JOIN applications a ON a.application_id = f.application_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            WHERE a.student_id = %s
            ORDER BY f.offer_date DESC, f.offer_id DESC
            LIMIT 20
            """,
            (student_id,)
        )
        offers = cursor.fetchall()

        # Fetch every currently open internship together with the database's
        # existing eligibility and weighted-skill-match calculation.
        cursor.execute(
            """
            SELECT o.opportunity_id, o.title, o.description, o.location,
                   o.minimum_compensation, o.maximum_compensation,
                   o.compensation_period, o.minimum_cgpa,
                   o.minimum_graduation_year, o.maximum_graduation_year,
                   o.application_deadline, c.company_name,
                   vm.is_eligible, vm.cgpa_eligible,
                   vm.graduation_year_eligible, vm.department_eligible,
                   vm.missing_required_skill_count,
                   vm.weighted_skill_match_pct
            FROM opportunities o
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN vw_student_opportunity_match vm
              ON vm.opportunity_id = o.opportunity_id
             AND vm.student_id = %s
            WHERE o.status = 'PUBLISHED'
              AND o.opportunity_type = 'INTERNSHIP'
              AND o.application_deadline >= CURRENT_DATE()
            ORDER BY
              CASE WHEN vm.is_eligible = 1 THEN 0 ELSE 1 END ASC,
              COALESCE(vm.weighted_skill_match_pct, 0) DESC,
              o.application_deadline ASC
            """,
            (student_id,)
        )
        opportunities = cursor.fetchall()

        # Fetch all required/preferred skills for these internships in one query.
        # A skill counts as matched only when it exists in student_skills, which
        # is populated by the student's confirmed resume-skill decisions.
        if opportunities:
            opportunity_ids = [item["opportunity_id"] for item in opportunities]
            placeholders = ", ".join(["%s"] * len(opportunity_ids))
            cursor.execute(
                f"""
                SELECT os.opportunity_id, os.skill_type, sk.skill_name,
                       ss.skill_id AS matched_skill_id
                FROM opportunity_skills os
                JOIN skills sk ON sk.skill_id = os.skill_id
                LEFT JOIN student_skills ss
                  ON ss.skill_id = os.skill_id AND ss.student_id = %s
                WHERE os.opportunity_id IN ({placeholders})
                ORDER BY os.opportunity_id,
                         CASE os.skill_type WHEN 'REQUIRED' THEN 0 ELSE 1 END,
                         sk.skill_name
                """,
                (student_id, *opportunity_ids)
            )
            skill_rows = cursor.fetchall()
        else:
            skill_rows = []

        skills_by_opportunity = {}
        for skill_row in skill_rows:
            skill_data = skills_by_opportunity.setdefault(
                skill_row["opportunity_id"],
                {"matched": [], "missing_required": [], "missing_preferred": []}
            )
            if skill_row["matched_skill_id"] is not None:
                skill_data["matched"].append(skill_row["skill_name"])
            elif skill_row["skill_type"] == "REQUIRED":
                skill_data["missing_required"].append(skill_row["skill_name"])
            else:
                skill_data["missing_preferred"].append(skill_row["skill_name"])

        for item in opportunities:
            skill_data = skills_by_opportunity.get(
                item["opportunity_id"],
                {"matched": [], "missing_required": [], "missing_preferred": []}
            )
            item["matched_skills"] = skill_data["matched"]
            item["missing_required_skills"] = skill_data["missing_required"]
            item["missing_preferred_skills"] = skill_data["missing_preferred"]
            item["match_percentage"] = round(float(item["weighted_skill_match_pct"] or 0), 1)
            item["match_available"] = item["is_eligible"] is not None
            item["eligible"] = bool(item["is_eligible"])

            reasons = []
            if item["match_available"]:
                if not item["cgpa_eligible"]:
                    reasons.append("CGPA requirement not met")
                if not item["graduation_year_eligible"]:
                    reasons.append("Graduation year requirement not met")
                if not item["department_eligible"]:
                    reasons.append("Department not eligible")
                if item["missing_required_skills"]:
                    reasons.append("Missing required skills")
            else:
                reasons.append("Eligibility data unavailable")
            item["eligibility_reasons"] = reasons

        # Secondary, informational TF-IDF score (never affects eligibility).
        apply_text_similarity(cursor, student, student_id, opportunities)

        stats = {
            "applications": application_total,
            "under_review": under_review,
            "shortlisted": shortlisted,
            "available": available
        }

        return render_template(
            "student_dashboard.html",
            student=student,
            stats=stats,
            applications=applications,
            opportunities=opportunities,
            offers=offers
        )
    finally:
        cursor.close()
        connection.close()


def get_student_id(cursor, user_id):
    """Return the student record for the logged-in user, or None."""
    cursor.execute(
        "SELECT student_id FROM students WHERE user_id = %s",
        (user_id,)
    )
    row = cursor.fetchone()
    return row["student_id"] if row else None


def get_opportunity_page_data(cursor, student_id, opportunity_id):
    """Build the exact context expected by opportunity_details.html."""
    cursor.execute(
        """
        SELECT o.opportunity_id, o.title, o.description, o.minimum_cgpa,
               o.minimum_graduation_year, o.maximum_graduation_year,
               o.location, o.minimum_compensation, o.maximum_compensation,
               o.compensation_period, o.application_deadline, o.status,
               c.company_name
        FROM opportunities o
        JOIN companies c ON c.company_id = o.company_id
        WHERE o.opportunity_id = %s
          AND o.opportunity_type = 'INTERNSHIP'
          AND o.status = 'PUBLISHED'
        """,
        (opportunity_id,)
    )
    opportunity = cursor.fetchone()
    if not opportunity:
        return None

    cursor.execute(
        """
        SELECT is_eligible, cgpa_eligible, graduation_year_eligible,
               department_eligible, missing_required_skill_count,
               weighted_skill_match_pct
        FROM vw_student_opportunity_match
        WHERE student_id = %s AND opportunity_id = %s
        """,
        (student_id, opportunity_id)
    )
    match = cursor.fetchone()

    # The matching view intentionally excludes opportunities whose deadline
    # has passed. Keep the details page available, but never allow an application.
    application_open = (
        opportunity["application_deadline"] is not None
        and opportunity["application_deadline"] >= date.today()
    )

    ineligibility_reasons = []
    matched_skills = []
    missing_required_skills = []
    is_eligible = False

    if match:
        is_eligible = bool(match["is_eligible"])
        if not match["cgpa_eligible"]:
            ineligibility_reasons.append(
                f"Your CGPA does not meet the minimum requirement of {opportunity['minimum_cgpa']}."
            )
        if not match["graduation_year_eligible"]:
            ineligibility_reasons.append("Your graduation year does not meet this internship's requirements.")
        if not match["department_eligible"]:
            ineligibility_reasons.append("Your department is not eligible for this internship.")

        cursor.execute(
            """
            SELECT sk.skill_name
            FROM opportunity_skills os
            JOIN skills sk ON sk.skill_id = os.skill_id
            JOIN student_skills ss
              ON ss.skill_id = os.skill_id AND ss.student_id = %s
            WHERE os.opportunity_id = %s
            ORDER BY CASE os.skill_type WHEN 'REQUIRED' THEN 0 ELSE 1 END, sk.skill_name
            """,
            (student_id, opportunity_id)
        )
        matched_skills = [row["skill_name"] for row in cursor.fetchall()]

        cursor.execute(
            """
            SELECT sk.skill_name
            FROM opportunity_skills os
            JOIN skills sk ON sk.skill_id = os.skill_id
            LEFT JOIN student_skills ss
              ON ss.skill_id = os.skill_id AND ss.student_id = %s
            WHERE os.opportunity_id = %s
              AND os.skill_type = 'REQUIRED'
              AND ss.skill_id IS NULL
            ORDER BY sk.skill_name
            """,
            (student_id, opportunity_id)
        )
        missing_required_skills = [row["skill_name"] for row in cursor.fetchall()]
        if missing_required_skills:
            ineligibility_reasons.append(
                "Missing required skills: " + ", ".join(missing_required_skills) + "."
            )
    else:
        if not application_open:
            ineligibility_reasons.append("The application deadline has passed.")
        else:
            ineligibility_reasons.append("Eligibility information is currently unavailable.")

    cursor.execute(
        """
        SELECT application_id, status, application_date
        FROM applications
        WHERE student_id = %s AND opportunity_id = %s
        """,
        (student_id, opportunity_id)
    )
    existing_application = cursor.fetchone()

    return {
        "opportunity": opportunity,
        "match": match,
        "is_eligible": is_eligible,
        "ineligibility_reasons": ineligibility_reasons,
        "application_open": application_open,
        "matched_skills": matched_skills,
        "missing_required_skills": missing_required_skills,
        "already_applied": existing_application is not None,
        "existing_application": existing_application
    }


@app.route("/student/opportunity/<int:opportunity_id>")
def opportunity_details(opportunity_id):
    if "user_id" not in session or session.get("role") != "STUDENT":
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        page_data = get_opportunity_page_data(cursor, student_id, opportunity_id)
        if page_data is None:
            flash("This internship is unavailable or is no longer published.", "warning")
            return redirect(url_for("student_dashboard"))

        return render_template("opportunity_details.html", **page_data)
    except Error as exc:
        app.logger.exception("Could not load internship details: %s", exc)
        flash("Could not load internship details. Please try again.", "danger")
        return redirect(url_for("student_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/student/opportunity/<int:opportunity_id>/apply", methods=["GET", "POST"])
def apply_internship(opportunity_id):
    if "user_id" not in session or session.get("role") != "STUDENT":
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        page_data = get_opportunity_page_data(cursor, student_id, opportunity_id)
        if page_data is None:
            flash("This internship is unavailable or is no longer published.", "warning")
            return redirect(url_for("student_dashboard"))

        # A current resume is required for every application.
        cursor.execute(
            """
            SELECT resume_id, version_no, original_filename, parse_status
            FROM resumes
            WHERE student_id = %s AND is_current = TRUE
            """,
            (student_id,)
        )
        current_resume = cursor.fetchone()
        if current_resume is None:
            flash("Upload a resume before applying for an internship.", "warning")
            return redirect(url_for("resume_upload"))
        if current_resume["parse_status"] != "PROCESSED":
            flash("Your current resume could not be read. Upload a text-based PDF or DOCX before applying.", "warning")
            return redirect(url_for("resume_upload"))

        if request.method == "GET":
            if page_data["already_applied"]:
                flash("You have already applied for this internship.", "info")
                return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
            if not page_data["application_open"]:
                flash("The application deadline has passed.", "warning")
                return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
            if not page_data["is_eligible"]:
                flash("You are not eligible for this internship.", "warning")
                return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
            return render_template(
                "apply_internship.html",
                opportunity=page_data["opportunity"],
                current_resume=current_resume
            )

        cover_letter = request.form.get("cover_letter", "").strip()
        if not cover_letter:
            flash("Please enter a cover letter before submitting.", "warning")
            return render_template(
                "apply_internship.html",
                opportunity=page_data["opportunity"],
                current_resume=current_resume
            ), 400
        if len(cover_letter) > 2000:
            flash("Your cover letter must not exceed 2,000 characters.", "warning")
            return render_template(
                "apply_internship.html",
                opportunity=page_data["opportunity"],
                current_resume=current_resume
            ), 400
        if page_data["already_applied"]:
            flash("You have already applied for this internship.", "info")
            return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
        if not page_data["application_open"]:
            flash("The application deadline has passed.", "warning")
            return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
        if not page_data["is_eligible"]:
            flash("You are not eligible for this internship.", "warning")
            return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))

        # Recheck eligibility and deadline immediately before inserting. The DB
        # trigger also independently validates publication status and deadline.
        connection.commit()
        connection.start_transaction()

        # Match the resume-upload lock order: lock the student first, then read
        # the current resume. This prevents a concurrent resume replacement
        # while the application is being submitted.
        cursor.execute(
            "SELECT student_id FROM students WHERE student_id = %s FOR UPDATE",
            (student_id,)
        )
        if cursor.fetchone() is None:
            connection.rollback()
            flash("Student profile was not found. Please sign in again.", "warning")
            return redirect(url_for("student_dashboard"))

        cursor.execute(
            """
            SELECT resume_id, version_no, original_filename, parse_status
            FROM resumes
            WHERE student_id = %s AND is_current = TRUE
            FOR UPDATE
            """,
            (student_id,)
        )
        application_resume = cursor.fetchone()
        if application_resume is None or application_resume["parse_status"] != "PROCESSED":
            connection.rollback()
            flash("A readable current resume is required. Please upload a text-based PDF or DOCX first.", "warning")
            return redirect(url_for("resume_upload"))

        cursor.execute(
            """
            SELECT is_eligible
            FROM vw_student_opportunity_match
            WHERE student_id = %s AND opportunity_id = %s
            """,
            (student_id, opportunity_id)
        )
        latest_match = cursor.fetchone()
        if not latest_match or not latest_match["is_eligible"]:
            connection.rollback()
            flash("Your eligibility could not be confirmed. Please review the internship requirements.", "warning")
            return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))

        cursor.execute(
            "SELECT application_id FROM applications WHERE student_id = %s AND opportunity_id = %s",
            (student_id, opportunity_id)
        )
        if cursor.fetchone():
            connection.rollback()
            flash("You have already applied for this internship.", "info")
            return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))

        cursor.execute("SET @app_user_id = %s", (session["user_id"],))
        cursor.execute(
            """
            INSERT INTO applications
                (student_id, opportunity_id, resume_id, status, cover_letter)
            VALUES (%s, %s, %s, 'APPLIED', %s)
            """,
            (student_id, opportunity_id, application_resume["resume_id"], cover_letter)
        )
        connection.commit()
        flash("Your application was submitted successfully.", "success")
        return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))

    except Error as exc:
        connection.rollback()
        app.logger.exception("Application submission failed: %s", exc)
        message = str(exc)
        if "uq_application_student_opportunity" in message or "Duplicate entry" in message:
            flash("You have already applied for this internship.", "info")
        elif "deadline" in message.lower():
            flash("The application deadline has passed.", "warning")
        else:
            flash("Your application could not be submitted. Please try again.", "danger")
        return redirect(url_for("opportunity_details", opportunity_id=opportunity_id))
    finally:
        try:
            cursor.execute("SET @app_user_id = NULL")
        except Exception:
            pass
        cursor.close()
        connection.close()


# ===========================================================================
# PHASE 1: Resume upload, parsing and skill verification
# Tables used: resumes, resume_skills, skills, student_skills, students
# ===========================================================================

@app.errorhandler(413)
def resume_too_large(_error):
    """Raised by Flask when the uploaded request is bigger than MAX_CONTENT_LENGTH."""
    flash("The file is larger than 5 MB. Please upload a smaller resume.", "warning")
    return redirect(url_for("resume_upload"))


def student_logged_in():
    return "user_id" in session and session.get("role") == "STUDENT"


def begin_transaction(connection):
    """
    Start a fresh transaction. The connection may already hold an implicit read
    transaction (opened by an earlier SELECT), so that one is closed first.
    """
    if connection.in_transaction:
        connection.commit()
    connection.start_transaction()


def load_resume_history(cursor, student_id):
    """All resume versions of the student (newest first) with their skill counts."""
    cursor.execute(
        """
        SELECT r.resume_id, r.version_no, r.original_filename, r.file_size_bytes,
               r.parse_status, r.is_current, r.uploaded_at,
               COALESCE(SUM(rs.review_status = 'DETECTED'), 0)  AS detected_count,
               COALESCE(SUM(rs.review_status = 'CONFIRMED'), 0) AS confirmed_count,
               COALESCE(SUM(rs.review_status = 'REJECTED'), 0)  AS rejected_count
        FROM resumes r
        LEFT JOIN resume_skills rs ON rs.resume_id = r.resume_id
        WHERE r.student_id = %s
        GROUP BY r.resume_id, r.version_no, r.original_filename, r.file_size_bytes,
                 r.parse_status, r.is_current, r.uploaded_at
        ORDER BY r.version_no DESC
        LIMIT 20
        """,
        (student_id,)
    )
    return cursor.fetchall()


def load_profile_skills(cursor, student_id):
    """Skills currently saved in the student's profile (student_skills)."""
    cursor.execute(
        """
        SELECT sk.skill_name, sk.category, ss.proficiency_level, ss.verified_source
        FROM student_skills ss
        JOIN skills sk ON sk.skill_id = ss.skill_id
        WHERE ss.student_id = %s
        ORDER BY sk.skill_name
        """,
        (student_id,)
    )
    return cursor.fetchall()


def load_resume_for_student(cursor, student_id, resume_id, lock=False):
    """
    Return one resume row, but only if it belongs to this student (so a student
    cannot open someone else's resume by changing the number in the URL).
    The large columns file_data and extracted_text are not loaded.
    """
    sql = """
        SELECT resume_id, version_no, original_filename, mime_type, file_size_bytes,
               parse_status, parser_version, is_current, uploaded_at, parsed_at,
               CHAR_LENGTH(extracted_text) AS text_length
        FROM resumes
        WHERE resume_id = %s AND student_id = %s
    """
    if lock:
        sql += " FOR UPDATE"
    cursor.execute(sql, (resume_id, student_id))
    return cursor.fetchone()


def load_resume_skills(cursor, student_id, resume_id):
    """Skills detected in one resume, plus whether each is already in the student's profile."""
    cursor.execute(
        """
        SELECT rs.skill_id, sk.skill_name, sk.category,
               rs.confidence_score, rs.extraction_method,
               rs.review_status, rs.confirmed_at,
               ss.verified_source AS profile_source
        FROM resume_skills rs
        JOIN skills sk ON sk.skill_id = rs.skill_id
        LEFT JOIN student_skills ss
               ON ss.skill_id = rs.skill_id AND ss.student_id = %s
        WHERE rs.resume_id = %s
        ORDER BY rs.confidence_score DESC, sk.skill_name
        """,
        (student_id, resume_id)
    )
    return cursor.fetchall()


def save_new_resume_version(cursor, student_id, upload, sha256, parsed, detected):
    """
    Store the file as the student's new CURRENT resume and save the detected skills.
    Must run inside a transaction; the caller commits or rolls back.
    Returns (resume_id, version_no).
    """
    # Lock the student's row so two simultaneous uploads cannot pick the same version number.
    cursor.execute("SELECT student_id FROM students WHERE student_id = %s FOR UPDATE",
                   (student_id,))
    cursor.fetchall()     # read the result so the cursor is free for the next query

    cursor.execute(
        "SELECT COALESCE(MAX(version_no), 0) + 1 AS next_version FROM resumes WHERE student_id = %s",
        (student_id,)
    )
    version_no = int(cursor.fetchone()["next_version"])

    # The old current resume MUST be switched off BEFORE the new one is inserted,
    # because uq_one_current_resume allows only one current resume per student.
    cursor.execute(
        "UPDATE resumes SET is_current = FALSE WHERE student_id = %s AND is_current = TRUE",
        (student_id,)
    )

    # current_flag is a generated column: it is never written here.
    # parsed_at is filled (with the database clock) only when text was really extracted.
    cursor.execute(
        """
        INSERT INTO resumes
            (student_id, version_no, original_filename, mime_type, file_size_bytes,
             file_sha256, file_data, extracted_text, parse_status, parser_version,
             is_current, parsed_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, IF(%s, NOW(), NULL))
        """,
        (student_id, version_no, upload.filename, upload.mime_type, len(upload.data),
         sha256, upload.data, parsed.text, parsed.status, resume_parser.PARSER_VERSION,
         parsed.status == "PROCESSED")
    )
    resume_id = cursor.lastrowid

    # Every detected skill starts as DETECTED. (If the student rejected the same skill on an
    # earlier resume, the database trigger trg_resume_skill_before_insert stores it as REJECTED.)
    if detected:
        cursor.executemany(
            """
            INSERT INTO resume_skills
                (resume_id, skill_id, confidence_score, extraction_method, review_status)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [(resume_id, item["skill_id"], item["confidence_score"],
              item["extraction_method"], "DETECTED") for item in detected]
        )
    return resume_id, version_no


def handle_resume_upload(connection, cursor, student_id):
    """The POST part of the upload page. Returns a redirect response."""
    # 1. Validate the file (size, extension and real content).
    try:
        upload = resume_parser.validate_upload(request.files.get("resume"))
    except resume_parser.ResumeFormatError as exc:
        flash(str(exc), "warning")
        return redirect(url_for("resume_upload"))

    sha256 = hashlib.sha256(upload.data).hexdigest()

    # 2. Uploading the identical file again does not need a new version.
    cursor.execute(
        "SELECT resume_id FROM resumes WHERE student_id = %s AND is_current = TRUE AND file_sha256 = %s",
        (student_id, sha256)
    )
    same_file = cursor.fetchone()
    if same_file:
        flash("This is the same file as your current resume, so no new version was created.", "info")
        return redirect(url_for("resume_review", resume_id=same_file["resume_id"]))

    # 3. Extract the text and detect skills (before the transaction, so it stays short).
    parsed = resume_parser.parse_resume(upload.data, upload.file_type)
    detected = []
    if parsed.status == "PROCESSED":
        cursor.execute("SELECT skill_id, skill_name FROM skills")
        detected = extract_skills(parsed.text, cursor.fetchall())

    # 4. Save everything in ONE transaction: either all of it is stored or none of it.
    try:
        begin_transaction(connection)
        resume_id, version_no = save_new_resume_version(
            cursor, student_id, upload, sha256, parsed, detected)
        connection.commit()
    except Error as exc:
        connection.rollback()
        app.logger.exception("Resume upload failed: %s", exc)
        flash("Your resume could not be saved. Please try again.", "danger")
        return redirect(url_for("resume_upload"))

    if parsed.status == "PROCESSED" and detected:
        flash(f"Resume saved as version {version_no}. We found {len(detected)} possible "
              "skill(s). Please review them below.", "success")
    elif parsed.status == "PROCESSED":
        flash(f"Resume saved as version {version_no}, but none of the skills in our skills "
              "list were found in it.", "info")
    elif parsed.status == "NEEDS_OCR":
        flash(f"Resume saved as version {version_no}. " + parsed.message, "warning")
    else:
        flash(f"Resume saved as version {version_no}, but the text could not be read. "
              + parsed.message, "danger")
    return redirect(url_for("resume_review", resume_id=resume_id))


@app.route("/student/resume", methods=["GET", "POST"])
def resume_upload():
    if not student_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        if request.method == "POST":
            return handle_resume_upload(connection, cursor, student_id)

        history = load_resume_history(cursor, student_id)
        current_resume = next((r for r in history if r["is_current"]), None)
        profile_skills = load_profile_skills(cursor, student_id)
        return render_template(
            "resume_upload.html",
            history=history,
            current_resume=current_resume,
            profile_skills=profile_skills,
            max_mb=resume_parser.MAX_FILE_BYTES // (1024 * 1024)
        )
    except Error as exc:
        app.logger.exception("Could not load resume page: %s", exc)
        flash("Could not load the resume page. Please try again.", "danger")
        return redirect(url_for("student_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/student/resume/<int:resume_id>/review")
def resume_review(resume_id):
    if not student_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        resume = load_resume_for_student(cursor, student_id, resume_id)
        if resume is None:
            flash("That resume was not found.", "warning")
            return redirect(url_for("resume_upload"))

        skills = load_resume_skills(cursor, student_id, resume_id)
        return render_template(
            "resume_review.html",
            resume=resume,
            detected=[s for s in skills if s["review_status"] == "DETECTED"],
            confirmed=[s for s in skills if s["review_status"] == "CONFIRMED"],
            rejected=[s for s in skills if s["review_status"] == "REJECTED"]
        )
    except Error as exc:
        app.logger.exception("Could not load resume review: %s", exc)
        flash("Could not load the resume review page. Please try again.", "danger")
        return redirect(url_for("resume_upload"))
    finally:
        cursor.close()
        connection.close()


@app.route("/student/resume/<int:resume_id>/skills", methods=["POST"])
def resume_review_submit(resume_id):
    """Save the student's Confirm / Reject choices for the DETECTED skills of one resume."""
    if not student_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        begin_transaction(connection)

        # Ownership check + lock on the resume row.
        if load_resume_for_student(cursor, student_id, resume_id, lock=True) is None:
            connection.rollback()
            flash("That resume was not found.", "warning")
            return redirect(url_for("resume_upload"))

        # Only skills that are still DETECTED in the database can be decided.
        # The skill ids come from the database, never from the browser.
        cursor.execute(
            "SELECT skill_id FROM resume_skills WHERE resume_id = %s AND review_status = 'DETECTED' FOR UPDATE",
            (resume_id,)
        )
        pending_ids = [row["skill_id"] for row in cursor.fetchall()]

        confirm_ids, reject_ids = [], []
        for skill_id in pending_ids:
            choice = request.form.get(f"decision_{skill_id}")
            if choice == "confirm":
                confirm_ids.append(skill_id)
            elif choice == "reject":
                reject_ids.append(skill_id)
            # any other value means "decide later": the row stays DETECTED

        if not confirm_ids and not reject_ids:
            connection.rollback()
            flash("You have not chosen Confirm or Reject for any skill yet.", "info")
            return redirect(url_for("resume_review", resume_id=resume_id))

        for skill_id in confirm_ids:
            # CONFIRMED rows must have confirmed_at set (chk_resume_skill_review).
            cursor.execute(
                """
                UPDATE resume_skills
                SET review_status = 'CONFIRMED', confirmed_at = NOW()
                WHERE resume_id = %s AND skill_id = %s AND review_status = 'DETECTED'
                """,
                (resume_id, skill_id)
            )
            # Copy the skill into the student's profile (insert, or update if it exists).
            # proficiency_level is left alone: a new row gets the column default (BEGINNER).
            cursor.execute(
                """
                INSERT INTO student_skills (student_id, skill_id, verified_source)
                VALUES (%s, %s, 'RESUME_CONFIRMED')
                ON DUPLICATE KEY UPDATE verified_source = 'RESUME_CONFIRMED'
                """,
                (student_id, skill_id)
            )

        for skill_id in reject_ids:
            # REJECTED rows must have confirmed_at NULL. student_skills is not touched.
            cursor.execute(
                """
                UPDATE resume_skills
                SET review_status = 'REJECTED', confirmed_at = NULL
                WHERE resume_id = %s AND skill_id = %s AND review_status = 'DETECTED'
                """,
                (resume_id, skill_id)
            )

        connection.commit()
        left = len(pending_ids) - len(confirm_ids) - len(reject_ids)
        message = f"Saved: {len(confirm_ids)} confirmed, {len(reject_ids)} rejected."
        if left:
            message += f" {left} skill(s) are still waiting for your decision."
        flash(message, "success")
        return redirect(url_for("resume_review", resume_id=resume_id))

    except Error as exc:
        connection.rollback()
        app.logger.exception("Saving skill decisions failed: %s", exc)
        flash("Your choices could not be saved. Please try again.", "danger")
        return redirect(url_for("resume_review", resume_id=resume_id))
    finally:
        cursor.close()
        connection.close()


@app.route("/student/resume/<int:resume_id>/skills/<int:skill_id>/restore", methods=["POST"])
def resume_skill_restore(resume_id, skill_id):
    """
    Let the student change their mind about a REJECTED skill. As explained in the schema
    comments, ALL of the student's REJECTED rows for that skill go back to DETECTED, otherwise
    the trigger would keep rejecting it automatically on future resumes.
    """
    if not student_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        student_id = get_student_id(cursor, session["user_id"])
        if student_id is None:
            flash("Student profile was not found for this account.", "warning")
            return redirect(url_for("student_dashboard"))

        begin_transaction(connection)
        if load_resume_for_student(cursor, student_id, resume_id, lock=True) is None:
            connection.rollback()
            flash("That resume was not found.", "warning")
            return redirect(url_for("resume_upload"))

        cursor.execute(
            """
            UPDATE resume_skills rs
            JOIN resumes r ON r.resume_id = rs.resume_id
            SET rs.review_status = 'DETECTED', rs.confirmed_at = NULL
            WHERE r.student_id = %s AND rs.skill_id = %s AND rs.review_status = 'REJECTED'
            """,
            (student_id, skill_id)
        )
        restored = cursor.rowcount
        connection.commit()

        if restored:
            flash("The skill is back in your review list.", "success")
        else:
            flash("That skill was not in your rejected list.", "info")
        return redirect(url_for("resume_review", resume_id=resume_id))

    except Error as exc:
        connection.rollback()
        app.logger.exception("Restoring skill failed: %s", exc)
        flash("The skill could not be restored. Please try again.", "danger")
        return redirect(url_for("resume_review", resume_id=resume_id))
    finally:
        cursor.close()
        connection.close()



# ===========================================================================
# ADMIN: APPLICATION MANAGEMENT
# Uses existing applications, resumes and application_status_history tables.
# ===========================================================================

ADMIN_APPLICATION_STATUSES = (
    "APPLIED", "UNDER_REVIEW", "SHORTLISTED", "SELECTED", "REJECTED", "WITHDRAWN"
)

ADMIN_ALLOWED_TRANSITIONS = {
    "APPLIED": {"UNDER_REVIEW", "REJECTED", "WITHDRAWN"},
    "UNDER_REVIEW": {"SHORTLISTED", "REJECTED", "WITHDRAWN"},
    "SHORTLISTED": {"SELECTED", "REJECTED", "WITHDRAWN"},
    "SELECTED": {"REJECTED", "WITHDRAWN"},
    "REJECTED": set(),
    "WITHDRAWN": set(),
}


def admin_logged_in():
    return "user_id" in session and session.get("role") == "ADMIN"


@app.route("/admin/applications")
def admin_applications():
    if not admin_logged_in():
        return redirect(url_for("login"))

    status = request.args.get("status", "").strip().upper()
    search = request.args.get("q", "").strip()[:100]
    if status not in ADMIN_APPLICATION_STATUSES:
        status = ""

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        where_parts = []
        params = []
        if status:
            where_parts.append("a.status = %s")
            params.append(status)
        if search:
            like = f"%{search}%"
            where_parts.append("(u.full_name LIKE %s OR u.email LIKE %s OR o.title LIKE %s OR c.company_name LIKE %s)")
            params.extend([like, like, like, like])
        where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

        cursor.execute(f"""
            SELECT a.application_id, a.application_date, a.status,
                   u.full_name AS student_name, u.email AS student_email,
                   o.title AS opportunity_title, c.company_name,
                   r.original_filename, r.version_no,
                   CASE WHEN a.resume_id IS NULL THEN 0 ELSE 1 END AS has_resume
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN resumes r ON r.resume_id = a.resume_id
            {where_sql}
            ORDER BY a.application_date DESC, a.application_id DESC
            LIMIT 250
        """, tuple(params))
        applications = cursor.fetchall()

        cursor.execute("SELECT status, COUNT(*) AS total FROM applications GROUP BY status")
        counts = {row["status"]: row["total"] for row in cursor.fetchall()}
        return render_template(
            "admin_applications.html",
            applications=applications,
            status_options=ADMIN_APPLICATION_STATUSES,
            selected_status=status,
            search_query=search,
            total_displayed=len(applications),
            status_counts=counts,
        )
    except Error as exc:
        app.logger.exception("Could not load admin applications: %s", exc)
        flash("Could not load applications. Please try again.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/applications/<int:application_id>", methods=["GET", "POST"])
def admin_application_detail(application_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_applications"))

    cursor = connection.cursor(dictionary=True)
    try:
        if request.method == "POST":
            new_status = request.form.get("status", "").strip().upper()
            if new_status not in ADMIN_APPLICATION_STATUSES:
                flash("Invalid application status.", "warning")
                return redirect(url_for("admin_application_detail", application_id=application_id))

            cursor.execute("SELECT status FROM applications WHERE application_id = %s FOR UPDATE", (application_id,))
            current = cursor.fetchone()
            if current is None:
                connection.rollback()
                flash("Application not found.", "warning")
                return redirect(url_for("admin_applications"))

            old_status = current["status"]
            if new_status == old_status:
                connection.rollback()
                flash("The application already has this status.", "info")
                return redirect(url_for("admin_application_detail", application_id=application_id))
            if new_status not in ADMIN_ALLOWED_TRANSITIONS.get(old_status, set()):
                connection.rollback()
                flash(f"Status cannot change from {old_status.replace('_', ' ').title()} to {new_status.replace('_', ' ').title()}.", "warning")
                return redirect(url_for("admin_application_detail", application_id=application_id))

            cursor.execute("SET @app_user_id = %s", (session["user_id"],))
            cursor.execute("UPDATE applications SET status = %s WHERE application_id = %s", (new_status, application_id))
            connection.commit()
            flash("Application status updated. The change was recorded in the audit history.", "success")
            return redirect(url_for("admin_application_detail", application_id=application_id))

        cursor.execute("""
            SELECT a.application_id, a.application_date, a.status, a.cover_letter,
                   u.full_name AS student_name, u.email AS student_email,
                   s.registration_no, s.cgpa, s.graduation_year, s.phone,
                   d.department_name, d.department_code,
                   o.title AS opportunity_title, o.location, o.minimum_cgpa,
                   o.application_deadline, c.company_name,
                   r.resume_id, r.original_filename, r.version_no, r.mime_type, r.parse_status
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            LEFT JOIN departments d ON d.department_id = s.department_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN resumes r ON r.resume_id = a.resume_id
            WHERE a.application_id = %s
        """, (application_id,))
        application = cursor.fetchone()
        if application is None:
            flash("Application not found.", "warning")
            return redirect(url_for("admin_applications"))

        cursor.execute("""
            SELECT h.old_status, h.new_status, h.changed_at, h.remarks,
                   u.full_name AS changed_by_name
            FROM application_status_history h
            LEFT JOIN users u ON u.user_id = h.changed_by
            WHERE h.application_id = %s
            ORDER BY h.changed_at DESC, h.history_id DESC
        """, (application_id,))
        history = cursor.fetchall()

        allowed_next = sorted(ADMIN_ALLOWED_TRANSITIONS.get(application["status"], set()))
        return render_template(
            "admin_application_detail.html",
            application=application,
            history=history,
            allowed_next=allowed_next,
        )
    except Error as exc:
        connection.rollback()
        app.logger.exception("Admin application action failed: %s", exc)
        message = str(exc)
        if "Invalid application status transition" in message or "cannot change status" in message.lower():
            flash("The database rejected that status transition. Refresh and choose a permitted next status.", "warning")
        else:
            flash("Could not process this application. Please try again.", "danger")
        return redirect(url_for("admin_application_detail", application_id=application_id))
    finally:
        try:
            cursor.execute("SET @app_user_id = NULL")
        except Exception:
            pass
        cursor.close()
        connection.close()


@app.route("/admin/applications/<int:application_id>/resume")
def admin_application_resume(application_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_application_detail", application_id=application_id))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT r.original_filename, r.mime_type, r.file_data
            FROM applications a
            JOIN resumes r ON r.resume_id = a.resume_id AND r.student_id = a.student_id
            WHERE a.application_id = %s
        """, (application_id,))
        resume = cursor.fetchone()
        if not resume or not resume["file_data"]:
            flash("No resume is attached to this application.", "warning")
            return redirect(url_for("admin_application_detail", application_id=application_id))

        safe_name = os.path.basename(resume["original_filename"] or "resume")
        allowed_mimes = {
            "application/pdf": ".pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
        }
        mime = resume["mime_type"]
        if mime not in allowed_mimes:
            flash("The attached resume has an unsupported file type.", "warning")
            return redirect(url_for("admin_application_detail", application_id=application_id))
        return send_file(
            BytesIO(resume["file_data"]),
            mimetype=mime,
            as_attachment=True,
            download_name=safe_name,
            max_age=0,
        )
    except Error as exc:
        app.logger.exception("Could not retrieve application resume: %s", exc)
        flash("Could not retrieve the attached resume.", "danger")
        return redirect(url_for("admin_application_detail", application_id=application_id))
    finally:
        cursor.close()
        connection.close()



# ===========================================================================
# ADMIN: STUDENT MANAGEMENT
# Read-only student directory, profile inspection, skills, resumes and history.
# ===========================================================================


@app.route("/admin/students/new", methods=["GET", "POST"])
def admin_add_student():
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_students"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT department_id, department_name FROM departments ORDER BY department_name")
        departments = cursor.fetchall()

        if request.method == "GET":
            return render_template("admin_add_student.html", departments=departments)

        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        registration_no = request.form.get("registration_no", "").strip().upper()
        department_raw = request.form.get("department_id", "").strip()
        cgpa_raw = request.form.get("cgpa", "").strip()
        graduation_year_raw = request.form.get("graduation_year", "").strip()
        phone = request.form.get("phone", "").strip() or None
        profile_summary = request.form.get("profile_summary", "").strip() or None

        errors = []
        if not full_name or len(full_name) > 100:
            errors.append("Enter a full name (maximum 100 characters).")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 150:
            errors.append("Enter a valid email address.")
        if len(password) < 8:
            errors.append("Temporary password must contain at least 8 characters.")
        if not registration_no or len(registration_no) > 30:
            errors.append("Enter a valid registration number (maximum 30 characters).")
        if not department_raw.isdigit() or int(department_raw) not in {int(d["department_id"]) for d in departments}:
            errors.append("Select a valid department.")
        try:
            cgpa = float(cgpa_raw)
            if not 0 <= cgpa <= 10:
                raise ValueError
        except (TypeError, ValueError):
            cgpa = None
            errors.append("CGPA must be a number between 0 and 10.")
        try:
            graduation_year = int(graduation_year_raw)
            if not 2000 <= graduation_year <= 2155:
                raise ValueError
        except (TypeError, ValueError):
            graduation_year = None
            errors.append("Enter a valid graduation year between 2000 and 2155.")
        if phone and len(phone) > 20:
            errors.append("Phone number must be 20 characters or fewer.")
        if profile_summary and len(profile_summary) > 2000:
            errors.append("Profile summary must be 2,000 characters or fewer.")

        if errors:
            for message in errors:
                flash(message, "warning")
            return render_template("admin_add_student.html", departments=departments)

        cursor.execute("SELECT user_id FROM users WHERE email = %s", (email,))
        if cursor.fetchone():
            flash("An account with this email already exists.", "warning")
            return render_template("admin_add_student.html", departments=departments)
        cursor.execute("SELECT student_id FROM students WHERE registration_no = %s", (registration_no,))
        if cursor.fetchone():
            flash("This registration number is already in use.", "warning")
            return render_template("admin_add_student.html", departments=departments)

        begin_transaction(connection)
        cursor.execute("""
            INSERT INTO users (full_name, email, password_hash, role, account_status)
            VALUES (%s, %s, %s, 'STUDENT', 'ACTIVE')
        """, (full_name, email, generate_password_hash(password)))
        user_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO students
                (user_id, registration_no, department_id, cgpa, graduation_year, phone, profile_summary)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (user_id, registration_no, int(department_raw), cgpa,
              graduation_year, phone, profile_summary))
        connection.commit()
        flash("Student account created and activated successfully.", "success")
        return redirect(url_for("admin_students"))

    except Error as exc:
        connection.rollback()
        app.logger.exception("Admin student creation failed: %s", exc)
        flash("Student could not be created. Check for duplicate email or registration number.", "danger")
        return render_template("admin_add_student.html", departments=departments)
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/students/<int:student_id>/account-status", methods=["POST"])
def admin_student_account_status(student_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    new_status = request.form.get("account_status", "").strip().upper()
    if new_status not in ("ACTIVE", "INACTIVE", "LOCKED"):
        flash("Invalid account status.", "warning")
        return redirect(url_for("admin_students"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_students"))
    cursor = connection.cursor()
    try:
        cursor.execute("""
            UPDATE users u
            JOIN students s ON s.user_id = u.user_id
            SET u.account_status = %s
            WHERE s.student_id = %s
        """, (new_status, student_id))
        if cursor.rowcount != 1:
            connection.rollback()
            flash("Student account was not found or already has that status.", "info")
        else:
            connection.commit()
            flash("Student account status updated to " + new_status.title() + ".", "success")
        return redirect(url_for("admin_students"))
    except Error as exc:
        connection.rollback()
        app.logger.exception("Student account status update failed: %s", exc)
        flash("Could not update the student account status.", "danger")
        return redirect(url_for("admin_students"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/students")
def admin_students():
    if not admin_logged_in():
        return redirect(url_for("login"))

    search = request.args.get("q", "").strip()[:100]
    department_id = request.args.get("department", "").strip()
    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        where_parts = []
        params = []
        if search:
            like = f"%{search}%"
            where_parts.append(
                "(u.full_name LIKE %s OR u.email LIKE %s OR s.registration_no LIKE %s)"
            )
            params.extend([like, like, like])

        if department_id.isdigit():
            where_parts.append("s.department_id = %s")
            params.append(int(department_id))
        else:
            department_id = ""

        where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

        cursor.execute("""
            SELECT d.department_id, d.department_name
            FROM departments d
            ORDER BY d.department_name
        """)
        departments = cursor.fetchall()

        cursor.execute(f"""
            SELECT s.student_id, s.registration_no, s.cgpa, s.graduation_year,
                   s.phone, u.full_name, u.email, u.account_status, d.department_name,
                   COUNT(DISTINCT a.application_id) AS application_count,
                   COUNT(DISTINCT r.resume_id) AS resume_count,
                   COUNT(DISTINCT CASE WHEN a.status = 'SHORTLISTED'
                                       THEN a.application_id END) AS shortlisted_count
            FROM students s
            JOIN users u ON u.user_id = s.user_id
            LEFT JOIN departments d ON d.department_id = s.department_id
            LEFT JOIN applications a ON a.student_id = s.student_id
            LEFT JOIN resumes r ON r.student_id = s.student_id
            {where_sql}
            GROUP BY s.student_id, s.registration_no, s.cgpa, s.graduation_year,
                     s.phone, u.full_name, u.email, u.account_status, d.department_name
            ORDER BY u.full_name, s.student_id
            LIMIT 250
        """, tuple(params))
        students = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS total FROM students")
        total_students = cursor.fetchone()["total"]

        return render_template(
            "admin_students.html",
            students=students,
            departments=departments,
            selected_department=department_id,
            search_query=search,
            total_students=total_students,
            total_displayed=len(students),
        )
    except Error as exc:
        app.logger.exception("Could not load admin students: %s", exc)
        flash("Could not load students. Please try again.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/students/<int:student_id>")
def admin_student_detail(student_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_students"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT s.student_id, s.registration_no, s.cgpa, s.graduation_year,
                   s.phone, s.profile_summary,
                   u.full_name, u.email, d.department_name, d.department_code
            FROM students s
            JOIN users u ON u.user_id = s.user_id
            LEFT JOIN departments d ON d.department_id = s.department_id
            WHERE s.student_id = %s
        """, (student_id,))
        student = cursor.fetchone()
        if student is None:
            flash("Student not found.", "warning")
            return redirect(url_for("admin_students"))

        cursor.execute("""
            SELECT sk.skill_id, sk.skill_name, sk.category,
                   ss.proficiency_level, ss.verified_source, ss.added_at
            FROM student_skills ss
            JOIN skills sk ON sk.skill_id = ss.skill_id
            WHERE ss.student_id = %s
            ORDER BY sk.category, sk.skill_name
        """, (student_id,))
        profile_skills = cursor.fetchall()

        cursor.execute("""
            SELECT r.resume_id, r.version_no, r.original_filename, r.file_size_bytes,
                   r.parse_status, r.is_current, r.uploaded_at, r.parsed_at,
                   COALESCE(SUM(rs.review_status = 'DETECTED'), 0) AS detected_count,
                   COALESCE(SUM(rs.review_status = 'CONFIRMED'), 0) AS confirmed_count,
                   COALESCE(SUM(rs.review_status = 'REJECTED'), 0) AS rejected_count
            FROM resumes r
            LEFT JOIN resume_skills rs ON rs.resume_id = r.resume_id
            WHERE r.student_id = %s
            GROUP BY r.resume_id, r.version_no, r.original_filename, r.file_size_bytes,
                     r.parse_status, r.is_current, r.uploaded_at, r.parsed_at
            ORDER BY r.version_no DESC
            LIMIT 20
        """, (student_id,))
        resumes = cursor.fetchall()

        cursor.execute("""
            SELECT a.application_id, a.application_date, a.status,
                   a.cover_letter, o.title AS opportunity_title,
                   c.company_name, r.original_filename, r.version_no
            FROM applications a
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN resumes r ON r.resume_id = a.resume_id
            WHERE a.student_id = %s
            ORDER BY a.application_date DESC, a.application_id DESC
        """, (student_id,))
        applications = cursor.fetchall()

        stats = {
            "skills": len(profile_skills),
            "resumes": len(resumes),
            "applications": len(applications),
            "shortlisted": sum(1 for item in applications if item["status"] == "SHORTLISTED"),
            "selected": sum(1 for item in applications if item["status"] == "SELECTED"),
        }

        return render_template(
            "admin_student_detail.html",
            student=student,
            profile_skills=profile_skills,
            resumes=resumes,
            applications=applications,
            stats=stats,
        )
    except Error as exc:
        app.logger.exception("Could not load student profile: %s", exc)
        flash("Could not load this student profile. Please try again.", "danger")
        return redirect(url_for("admin_students"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/students/<int:student_id>/resumes/<int:resume_id>/download")
def admin_student_resume_download(student_id, resume_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_student_detail", student_id=student_id))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT original_filename, mime_type, file_data
            FROM resumes
            WHERE resume_id = %s AND student_id = %s
        """, (resume_id, student_id))
        resume = cursor.fetchone()
        if not resume or not resume["file_data"]:
            flash("Resume file was not found.", "warning")
            return redirect(url_for("admin_student_detail", student_id=student_id))

        allowed_mimes = {
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        if resume["mime_type"] not in allowed_mimes:
            flash("This resume has an unsupported file type.", "warning")
            return redirect(url_for("admin_student_detail", student_id=student_id))

        return send_file(
            BytesIO(resume["file_data"]),
            mimetype=resume["mime_type"],
            as_attachment=True,
            download_name=os.path.basename(resume["original_filename"] or "resume"),
            max_age=0,
        )
    except Error as exc:
        app.logger.exception("Could not download student resume: %s", exc)
        flash("Could not download this resume.", "danger")
        return redirect(url_for("admin_student_detail", student_id=student_id))
    finally:
        cursor.close()
        connection.close()



# ===========================================================================
# ADMIN: COMPANY MANAGEMENT
# Read-only company directory and company profile with internship/application
# summaries. Uses the existing companies, opportunities and applications tables.
# ===========================================================================

@app.route("/admin/companies")
def admin_companies():
    if not admin_logged_in():
        return redirect(url_for("login"))

    search = request.args.get("q", "").strip()[:100]
    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        where_sql = ""
        params = ()
        if search:
            like = f"%{search}%"
            where_sql = """
                WHERE c.company_name LIKE %s
                   OR c.industry LIKE %s
                   OR c.location LIKE %s
                   OR c.contact_email LIKE %s
            """
            params = (like, like, like, like)

        cursor.execute(f"""
            SELECT c.company_id, c.company_name, c.industry, c.location,
                   c.website, c.contact_email, c.description,
                   COUNT(DISTINCT o.opportunity_id) AS internship_count,
                   COUNT(DISTINCT CASE
                       WHEN o.status = 'PUBLISHED'
                        AND o.application_deadline >= CURRENT_DATE()
                       THEN o.opportunity_id END) AS active_internship_count,
                   COUNT(DISTINCT a.application_id) AS application_count
            FROM companies c
            LEFT JOIN opportunities o
                   ON o.company_id = c.company_id
                  AND o.opportunity_type = 'INTERNSHIP'
            LEFT JOIN applications a ON a.opportunity_id = o.opportunity_id
            {where_sql}
            GROUP BY c.company_id, c.company_name, c.industry, c.location,
                     c.website, c.contact_email, c.description
            ORDER BY c.company_name
            LIMIT 250
        """, params)
        companies = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS total FROM companies")
        total_companies = cursor.fetchone()["total"]

        return render_template(
            "admin_companies.html",
            companies=companies,
            search_query=search,
            total_companies=total_companies,
            total_displayed=len(companies),
        )
    except Error as exc:
        app.logger.exception("Could not load companies: %s", exc)
        flash("Could not load companies. Please try again.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/companies/<int:company_id>")
def admin_company_detail(company_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_companies"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT company_id, company_name, industry, location,
                   website, contact_email, description, created_at
            FROM companies
            WHERE company_id = %s
        """, (company_id,))
        company = cursor.fetchone()
        if company is None:
            flash("Company not found.", "warning")
            return redirect(url_for("admin_companies"))

        cursor.execute("""
            SELECT o.opportunity_id, o.title, o.opportunity_type,
                   o.location, o.minimum_cgpa, o.minimum_graduation_year,
                   o.maximum_graduation_year, o.minimum_compensation,
                   o.maximum_compensation, o.compensation_period,
                   o.application_deadline, o.status,
                   COUNT(DISTINCT a.application_id) AS application_count
            FROM opportunities o
            LEFT JOIN applications a ON a.opportunity_id = o.opportunity_id
            WHERE o.company_id = %s
            GROUP BY o.opportunity_id, o.title, o.opportunity_type,
                     o.location, o.minimum_cgpa, o.minimum_graduation_year,
                     o.maximum_graduation_year, o.minimum_compensation,
                     o.maximum_compensation, o.compensation_period,
                     o.application_deadline, o.status
            ORDER BY o.created_at DESC, o.opportunity_id DESC
        """, (company_id,))
        opportunities = cursor.fetchall()

        internship_opportunities = [
            item for item in opportunities
            if item["opportunity_type"] == "INTERNSHIP"
        ]
        stats = {
            "internships": len(internship_opportunities),
            "active": sum(
                1 for item in internship_opportunities
                if item["status"] == "PUBLISHED"
                and item["application_deadline"] is not None
                and item["application_deadline"] >= date.today()
            ),
            "applications": sum(item["application_count"] for item in internship_opportunities),
            "full_time": sum(1 for item in opportunities if item["opportunity_type"] == "FULL_TIME"),
        }

        return render_template(
            "admin_company_detail.html",
            company=company,
            opportunities=opportunities,
            stats=stats,
            today=date.today(),
        )
    except Error as exc:
        app.logger.exception("Could not load company profile: %s", exc)
        flash("Could not load this company. Please try again.", "danger")
        return redirect(url_for("admin_companies"))
    finally:
        cursor.close()
        connection.close()



# ===========================================================================
# ADMIN: INTERNSHIP MANAGEMENT
# Uses the existing opportunities, companies, skills, opportunity_skills,
# opportunity_departments and departments tables. No schema changes required.
# ===========================================================================

ADMIN_OPPORTUNITY_STATUSES = ("DRAFT", "PUBLISHED", "CLOSED")
ADMIN_COMPENSATION_PERIODS = ("MONTHLY", "ANNUAL", "STIPEND", "UNSPECIFIED")


def _admin_internship_form_data(cursor, opportunity_id=None):
    cursor.execute("""
        SELECT company_id, company_name
        FROM companies
        ORDER BY company_name
    """)
    companies = cursor.fetchall()

    cursor.execute("""
        SELECT department_id, department_name, department_code
        FROM departments
        ORDER BY department_name
    """)
    departments = cursor.fetchall()

    cursor.execute("""
        SELECT skill_id, skill_name, category
        FROM skills
        ORDER BY category, skill_name
    """)
    skills = cursor.fetchall()

    opportunity = None
    selected_skills = {}
    selected_departments = set()

    if opportunity_id is not None:
        cursor.execute("""
            SELECT opportunity_id, company_id, title, description,
                   minimum_cgpa, minimum_graduation_year, maximum_graduation_year,
                   location, minimum_compensation, maximum_compensation,
                   compensation_period, application_deadline, status
            FROM opportunities
            WHERE opportunity_id = %s AND opportunity_type = 'INTERNSHIP'
        """, (opportunity_id,))
        opportunity = cursor.fetchone()

        if opportunity:
            cursor.execute("""
                SELECT skill_id, skill_type, weight
                FROM opportunity_skills
                WHERE opportunity_id = %s
            """, (opportunity_id,))
            selected_skills = {
                row["skill_id"]: {
                    "skill_type": row["skill_type"],
                    "weight": row["weight"]
                }
                for row in cursor.fetchall()
            }

            cursor.execute("""
                SELECT department_id
                FROM opportunity_departments
                WHERE opportunity_id = %s
            """, (opportunity_id,))
            selected_departments = {
                row["department_id"] for row in cursor.fetchall()
            }

    return companies, departments, skills, opportunity, selected_skills, selected_departments


def _validate_admin_internship_form(form, valid_company_ids, valid_skill_ids, valid_department_ids):
    errors = []
    data = {}

    data["title"] = form.get("title", "").strip()
    data["description"] = form.get("description", "").strip()
    data["location"] = form.get("location", "").strip() or None
    data["status"] = form.get("status", "DRAFT").strip().upper()
    data["compensation_period"] = form.get("compensation_period", "UNSPECIFIED").strip().upper()

    if not data["title"] or len(data["title"]) > 150:
        errors.append("Title is required and must be 150 characters or fewer.")
    if not data["description"]:
        errors.append("Internship description is required.")
    if data["status"] not in ADMIN_OPPORTUNITY_STATUSES:
        errors.append("Choose a valid publication status.")
    if data["compensation_period"] not in ADMIN_COMPENSATION_PERIODS:
        errors.append("Choose a valid compensation period.")
    if data["location"] and len(data["location"]) > 150:
        errors.append("Location must be 150 characters or fewer.")

    try:
        data["company_id"] = int(form.get("company_id", ""))
        if data["company_id"] not in valid_company_ids:
            errors.append("Choose an existing company.")
    except (TypeError, ValueError):
        data["company_id"] = None
        errors.append("Choose a company.")

    try:
        data["minimum_cgpa"] = float(form.get("minimum_cgpa", "0"))
        if not 0 <= data["minimum_cgpa"] <= 10:
            errors.append("Minimum CGPA must be between 0 and 10.")
    except (TypeError, ValueError):
        data["minimum_cgpa"] = 0
        errors.append("Enter a valid minimum CGPA.")

    for key, label in (
        ("minimum_graduation_year", "Minimum graduation year"),
        ("maximum_graduation_year", "Maximum graduation year")
    ):
        raw = form.get(key, "").strip()
        if raw:
            try:
                year = int(raw)
                if not 2000 <= year <= 2100:
                    raise ValueError
                data[key] = year
            except ValueError:
                data[key] = None
                errors.append(f"{label} must be a valid year between 2000 and 2100.")
        else:
            data[key] = None

    if (data["minimum_graduation_year"] is not None
            and data["maximum_graduation_year"] is not None
            and data["minimum_graduation_year"] > data["maximum_graduation_year"]):
        errors.append("Minimum graduation year cannot exceed maximum graduation year.")

    try:
        data["application_deadline"] = date.fromisoformat(form.get("application_deadline", "").strip())
    except (TypeError, ValueError):
        data["application_deadline"] = None
        errors.append("Enter a valid application deadline.")

    def optional_amount(field, label):
        raw = form.get(field, "").strip()
        if not raw:
            return None
        try:
            amount = float(raw)
            if amount < 0 or amount > 9999999999.99:
                raise ValueError
            return round(amount, 2)
        except ValueError:
            errors.append(f"{label} must be a valid non-negative amount.")
            return None

    data["minimum_compensation"] = optional_amount("minimum_compensation", "Minimum compensation")
    data["maximum_compensation"] = optional_amount("maximum_compensation", "Maximum compensation")
    if (data["minimum_compensation"] is not None
            and data["maximum_compensation"] is not None
            and data["minimum_compensation"] > data["maximum_compensation"]):
        errors.append("Minimum compensation cannot exceed maximum compensation.")

    selected_skills = {}
    for skill_id in valid_skill_ids:
        skill_type = form.get(f"skill_{skill_id}", "").strip().upper()
        if skill_type in ("REQUIRED", "PREFERRED"):
            try:
                weight = int(form.get(f"weight_{skill_id}", "1"))
            except ValueError:
                weight = 0
            if not 1 <= weight <= 5:
                errors.append("Skill weights must be between 1 and 5.")
            else:
                selected_skills[skill_id] = {"skill_type": skill_type, "weight": weight}

    if data["status"] == "PUBLISHED":
        if not any(item["skill_type"] == "REQUIRED" for item in selected_skills.values()):
            errors.append("A published internship must have at least one required skill.")
        if data["application_deadline"] and data["application_deadline"] < date.today():
            errors.append("A past-deadline internship cannot be published.")

    selected_departments = set()
    for raw_id in form.getlist("department_ids"):
        try:
            department_id = int(raw_id)
            if department_id in valid_department_ids:
                selected_departments.add(department_id)
        except (TypeError, ValueError):
            continue

    data["selected_skills"] = selected_skills
    data["selected_departments"] = selected_departments
    return data, errors


@app.route("/admin/internships")
def admin_internships():
    if not admin_logged_in():
        return redirect(url_for("login"))

    search = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "").strip().upper()
    if status not in ADMIN_OPPORTUNITY_STATUSES:
        status = ""

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        where_parts = ["o.opportunity_type = 'INTERNSHIP'"]
        params = []
        if status:
            where_parts.append("o.status = %s")
            params.append(status)
        if search:
            like = f"%{search}%"
            where_parts.append("(o.title LIKE %s OR c.company_name LIKE %s OR o.location LIKE %s)")
            params.extend([like, like, like])

        where_sql = "WHERE " + " AND ".join(where_parts)
        cursor.execute(f"""
            SELECT o.opportunity_id, o.title, o.status, o.location,
                   o.minimum_cgpa, o.application_deadline, o.created_at,
                   c.company_name,
                   COUNT(DISTINCT a.application_id) AS application_count,
                   COUNT(DISTINCT os.skill_id) AS configured_skill_count,
                   COUNT(DISTINCT CASE WHEN os.skill_type = 'REQUIRED'
                                       THEN os.skill_id END) AS required_skill_count
            FROM opportunities o
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN applications a ON a.opportunity_id = o.opportunity_id
            LEFT JOIN opportunity_skills os ON os.opportunity_id = o.opportunity_id
            {where_sql}
            GROUP BY o.opportunity_id, o.title, o.status, o.location,
                     o.minimum_cgpa, o.application_deadline, o.created_at,
                     c.company_name
            ORDER BY o.created_at DESC, o.opportunity_id DESC
            LIMIT 250
        """, tuple(params))
        internships = cursor.fetchall()

        cursor.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(status = 'PUBLISHED' AND application_deadline >= CURRENT_DATE()) AS active,
                SUM(status = 'DRAFT') AS drafts,
                SUM(status = 'CLOSED' OR application_deadline < CURRENT_DATE()) AS closed
            FROM opportunities
            WHERE opportunity_type = 'INTERNSHIP'
        """)
        stats = cursor.fetchone() or {"total": 0, "active": 0, "drafts": 0, "closed": 0}

        return render_template(
            "admin_internships.html",
            internships=internships,
            stats=stats,
            search_query=search,
            selected_status=status,
            status_options=ADMIN_OPPORTUNITY_STATUSES
        )
    except Error:
        app.logger.exception("Could not load internship management.")
        flash("Could not load internships. Check the application log.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


def _admin_internship_form(opportunity_id=None):
    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_internships"))

    cursor = connection.cursor(dictionary=True)
    try:
        companies, departments, skills, opportunity, selected_skills, selected_departments = (
            _admin_internship_form_data(cursor, opportunity_id)
        )
        if opportunity_id is not None and opportunity is None:
            flash("Internship not found.", "warning")
            return redirect(url_for("admin_internships"))

        if request.method == "POST":
            valid_company_ids = {row["company_id"] for row in companies}
            valid_skill_ids = {row["skill_id"] for row in skills}
            valid_department_ids = {row["department_id"] for row in departments}
            data, errors = _validate_admin_internship_form(
                request.form, valid_company_ids, valid_skill_ids, valid_department_ids
            )

            if not errors:
                try:
                    connection.commit()
                    connection.start_transaction()

                    if opportunity_id is None:
                        cursor.execute("""
                            INSERT INTO opportunities
                                (company_id, title, opportunity_type, description,
                                 minimum_cgpa, minimum_graduation_year, maximum_graduation_year,
                                 location, minimum_compensation, maximum_compensation,
                                 compensation_period, application_deadline, status, created_by)
                            VALUES (%s, %s, 'INTERNSHIP', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """, (
                            data["company_id"], data["title"], data["description"],
                            data["minimum_cgpa"], data["minimum_graduation_year"],
                            data["maximum_graduation_year"], data["location"],
                            data["minimum_compensation"], data["maximum_compensation"],
                            data["compensation_period"], data["application_deadline"],
                            data["status"], session["user_id"]
                        ))
                        saved_id = cursor.lastrowid
                    else:
                        cursor.execute("""
                            UPDATE opportunities
                            SET company_id = %s, title = %s, description = %s,
                                minimum_cgpa = %s, minimum_graduation_year = %s,
                                maximum_graduation_year = %s, location = %s,
                                minimum_compensation = %s, maximum_compensation = %s,
                                compensation_period = %s, application_deadline = %s,
                                status = %s
                            WHERE opportunity_id = %s AND opportunity_type = 'INTERNSHIP'
                        """, (
                            data["company_id"], data["title"], data["description"],
                            data["minimum_cgpa"], data["minimum_graduation_year"],
                            data["maximum_graduation_year"], data["location"],
                            data["minimum_compensation"], data["maximum_compensation"],
                            data["compensation_period"], data["application_deadline"],
                            data["status"], opportunity_id
                        ))
                        saved_id = opportunity_id

                    # Replace only this internship's mappings, in the same transaction.
                    cursor.execute("DELETE FROM opportunity_skills WHERE opportunity_id = %s", (saved_id,))
                    if data["selected_skills"]:
                        cursor.executemany("""
                            INSERT INTO opportunity_skills
                                (opportunity_id, skill_id, skill_type, weight)
                            VALUES (%s, %s, %s, %s)
                        """, [
                            (saved_id, skill_id, item["skill_type"], item["weight"])
                            for skill_id, item in data["selected_skills"].items()
                        ])

                    cursor.execute("DELETE FROM opportunity_departments WHERE opportunity_id = %s", (saved_id,))
                    if data["selected_departments"]:
                        cursor.executemany("""
                            INSERT INTO opportunity_departments (opportunity_id, department_id)
                            VALUES (%s, %s)
                        """, [(saved_id, dep_id) for dep_id in data["selected_departments"]])

                    connection.commit()
                    flash("Internship saved successfully.", "success")
                    return redirect(url_for("admin_internships"))
                except Error as exc:
                    connection.rollback()
                    app.logger.exception("Saving internship failed: %s", exc)
                    flash("The internship could not be saved. No partial changes were kept.", "danger")
            else:
                for error in errors:
                    flash(error, "warning")

            # Preserve submitted values when validation fails.
            opportunity = dict(request.form)
            opportunity["company_id"] = request.form.get("company_id")
            selected_skills = data["selected_skills"]
            selected_departments = data["selected_departments"]

        return render_template(
            "admin_internship_form.html",
            opportunity=opportunity,
            companies=companies,
            departments=departments,
            skills=skills,
            selected_skills=selected_skills,
            selected_departments=selected_departments,
            status_options=ADMIN_OPPORTUNITY_STATUSES,
            compensation_periods=ADMIN_COMPENSATION_PERIODS,
            is_edit=opportunity_id is not None
        )
    except Error:
        app.logger.exception("Could not prepare internship form.")
        flash("Could not load the internship form.", "danger")
        return redirect(url_for("admin_internships"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/internships/new", methods=["GET", "POST"])
def admin_internship_create():
    if not admin_logged_in():
        return redirect(url_for("login"))
    return _admin_internship_form()


@app.route("/admin/internships/<int:opportunity_id>/edit", methods=["GET", "POST"])
def admin_internship_edit(opportunity_id):
    if not admin_logged_in():
        return redirect(url_for("login"))
    return _admin_internship_form(opportunity_id)


@app.route("/admin/internships/<int:opportunity_id>")
def admin_internship_detail(opportunity_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_internships"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT o.*, c.company_name,
                   COUNT(DISTINCT a.application_id) AS application_count
            FROM opportunities o
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN applications a ON a.opportunity_id = o.opportunity_id
            WHERE o.opportunity_id = %s AND o.opportunity_type = 'INTERNSHIP'
            GROUP BY o.opportunity_id, c.company_name
        """, (opportunity_id,))
        opportunity = cursor.fetchone()
        if not opportunity:
            flash("Internship not found.", "warning")
            return redirect(url_for("admin_internships"))

        cursor.execute("""
            SELECT sk.skill_name, sk.category, os.skill_type, os.weight
            FROM opportunity_skills os
            JOIN skills sk ON sk.skill_id = os.skill_id
            WHERE os.opportunity_id = %s
            ORDER BY CASE os.skill_type WHEN 'REQUIRED' THEN 0 ELSE 1 END,
                     sk.category, sk.skill_name
        """, (opportunity_id,))
        opportunity_skills = cursor.fetchall()

        cursor.execute("""
            SELECT d.department_name, d.department_code
            FROM opportunity_departments od
            JOIN departments d ON d.department_id = od.department_id
            WHERE od.opportunity_id = %s
            ORDER BY d.department_name
        """, (opportunity_id,))
        opportunity_departments = cursor.fetchall()

        cursor.execute("""
            SELECT a.application_id, a.status, a.application_date,
                   u.full_name AS student_name, u.email AS student_email
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            WHERE a.opportunity_id = %s
            ORDER BY a.application_date DESC
            LIMIT 10
        """, (opportunity_id,))
        recent_applications = cursor.fetchall()

        return render_template(
            "admin_internship_detail.html",
            opportunity=opportunity,
            opportunity_skills=opportunity_skills,
            opportunity_departments=opportunity_departments,
            recent_applications=recent_applications,
            today=date.today()
        )
    except Error:
        app.logger.exception("Could not load internship detail.")
        flash("Could not load this internship.", "danger")
        return redirect(url_for("admin_internships"))
    finally:
        cursor.close()
        connection.close()

@app.route("/admin/dashboard")
def admin_dashboard():
    if "user_id" not in session or session.get("role") != "ADMIN":
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("login"))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT COUNT(*) AS total FROM students")
        students = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM companies")
        companies = cursor.fetchone()["total"]

        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM opportunities
            WHERE opportunity_type = 'INTERNSHIP'
              AND status = 'PUBLISHED'
              AND application_deadline >= CURRENT_DATE()
        """)
        internships = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM applications")
        applications = cursor.fetchone()["total"]

        cursor.execute("""
            SELECT u.full_name AS student_name,
                   o.title AS opportunity_title,
                   c.company_name,
                   a.application_date,
                   a.status
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            ORDER BY a.application_date DESC
            LIMIT 5
        """)
        recent_applications = cursor.fetchall()

        cursor.execute("""
            SELECT o.title, c.company_name,
                   o.application_deadline, o.opportunity_type
            FROM opportunities o
            JOIN companies c ON c.company_id = o.company_id
            WHERE o.status = 'PUBLISHED'
            ORDER BY o.created_at DESC
            LIMIT 4
        """)
        recent_opportunities = cursor.fetchall()

        cursor.execute("""
            SELECT status, COUNT(*) AS total
            FROM applications
            GROUP BY status
        """)
        status_counts = {
            row["status"]: row["total"] for row in cursor.fetchall()
        }

        status_labels = [
            ("APPLIED", "Applied", "pending"),
            ("UNDER_REVIEW", "Under review", "review"),
            ("SHORTLISTED", "Shortlisted", "shortlisted"),
            ("SELECTED", "Selected", "selected"),
            ("REJECTED", "Rejected", "rejected"),
            ("WITHDRAWN", "Withdrawn", "withdrawn"),
        ]

        status_summary = []
        for key, label, css_class in status_labels:
            count = status_counts.get(key, 0)
            percentage = round((count / applications) * 100) if applications else 0
            status_summary.append({
                "label": label,
                "count": count,
                "percentage": percentage,
                "css_class": css_class
            })

        stats = {
            "students": students,
            "companies": companies,
            "internships": internships,
            "applications": applications
        }

        return render_template(
            "admin_dashboard.html",
            stats=stats,
            recent_applications=recent_applications,
            recent_opportunities=recent_opportunities,
            status_summary=status_summary
        )
    finally:
        cursor.close()
        connection.close()


# ===========================================================================
# ADMIN: INTERVIEW MANAGEMENT
# Uses the existing interviews and applications tables. No schema changes.
# ===========================================================================

ADMIN_INTERVIEW_MODES = ("ONLINE", "OFFLINE")
ADMIN_INTERVIEW_RESULTS = ("PENDING", "PASSED", "FAILED")


@app.route("/admin/interviews", methods=["GET", "POST"])
def admin_interviews():
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        if request.method == "POST":
            # A new interview can only be scheduled for an existing shortlisted application.
            raw_application_id = request.form.get("application_id", "").strip()
            raw_round = request.form.get("round_number", "1").strip()
            raw_datetime = request.form.get("interview_datetime", "").strip()
            mode = request.form.get("interview_mode", "").strip().upper()
            location = request.form.get("interview_location", "").strip()

            try:
                application_id = int(raw_application_id)
                round_number = int(raw_round)
                interview_datetime = datetime.fromisoformat(raw_datetime)
            except (TypeError, ValueError):
                flash("Choose a valid shortlisted application, round number and interview date/time.", "warning")
                return redirect(url_for("admin_interviews"))

            if round_number < 1 or round_number > 20:
                flash("Round number must be between 1 and 20.", "warning")
                return redirect(url_for("admin_interviews"))
            if mode not in ADMIN_INTERVIEW_MODES:
                flash("Choose Online or Offline mode.", "warning")
                return redirect(url_for("admin_interviews"))
            if not location or len(location) > 200:
                flash("Enter a meeting link or venue (maximum 200 characters).", "warning")
                return redirect(url_for("admin_interviews"))

            try:
                connection.commit()
                connection.start_transaction()

                cursor.execute("""
                    SELECT application_id, status
                    FROM applications
                    WHERE application_id = %s
                    FOR UPDATE
                """, (application_id,))
                application = cursor.fetchone()

                if not application or application["status"] != "SHORTLISTED":
                    connection.rollback()
                    flash("Only existing shortlisted applications can be scheduled for an interview.", "warning")
                    return redirect(url_for("admin_interviews"))

                cursor.execute("""
                    SELECT interview_id
                    FROM interviews
                    WHERE application_id = %s AND round_number = %s
                    LIMIT 1
                    FOR UPDATE
                """, (application_id, round_number))
                if cursor.fetchone():
                    connection.rollback()
                    flash("That interview round already exists for this application. Update the existing interview instead.", "warning")
                    return redirect(url_for("admin_interviews"))

                cursor.execute("""
                    INSERT INTO interviews
                        (application_id, round_number, interview_datetime,
                         interview_mode, interview_location, result, created_by)
                    VALUES (%s, %s, %s, %s, %s, 'PENDING', %s)
                """, (
                    application_id, round_number, interview_datetime,
                    mode, location, session["user_id"]
                ))
                connection.commit()
                flash("Interview scheduled successfully.", "success")
                return redirect(url_for("admin_interviews"))
            except Error as exc:
                connection.rollback()
                app.logger.exception("Interview scheduling failed: %s", exc)
                flash("The interview could not be scheduled. Check the application log.", "danger")
                return redirect(url_for("admin_interviews"))

        # Only shortlisted applications appear in the scheduling selector.
        cursor.execute("""
            SELECT a.application_id, u.full_name AS student_name,
                   o.title AS opportunity_title, c.company_name
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            WHERE a.status = 'SHORTLISTED'
            ORDER BY u.full_name, o.title, a.application_id
        """)
        shortlisted_applications = cursor.fetchall()

        cursor.execute("""
            SELECT i.interview_id, i.application_id, i.round_number,
                   i.interview_datetime, i.interview_mode,
                   i.interview_location, i.result, i.feedback, i.created_at,
                   u.full_name AS student_name,
                   o.title AS opportunity_title, c.company_name
            FROM interviews i
            JOIN applications a ON a.application_id = i.application_id
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            ORDER BY i.interview_datetime DESC, i.interview_id DESC
            LIMIT 300
        """)
        interviews = cursor.fetchall()

        cursor.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(result = 'PENDING') AS pending,
                SUM(result = 'PASSED') AS passed,
                SUM(result = 'FAILED') AS failed
            FROM interviews
        """)
        stats = cursor.fetchone() or {"total": 0, "pending": 0, "passed": 0, "failed": 0}

        return render_template(
            "admin_interviews.html",
            shortlisted_applications=shortlisted_applications,
            interviews=interviews,
            stats=stats,
            interview_modes=ADMIN_INTERVIEW_MODES,
            interview_results=ADMIN_INTERVIEW_RESULTS
        )
    except Error as exc:
        app.logger.exception("Could not load interview management: %s", exc)
        flash("Could not load interviews. Please check the application log.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/interviews/<int:interview_id>/update", methods=["POST"])
def admin_interview_update(interview_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    result = request.form.get("result", "").strip().upper()
    feedback = request.form.get("feedback", "").strip()

    if result not in ADMIN_INTERVIEW_RESULTS:
        flash("Choose a valid interview result.", "warning")
        return redirect(url_for("admin_interviews"))
    if len(feedback) > 5000:
        flash("Feedback cannot exceed 5,000 characters.", "warning")
        return redirect(url_for("admin_interviews"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor()
    try:
        cursor.execute("""
            UPDATE interviews
            SET result = %s, feedback = %s
            WHERE interview_id = %s
        """, (result, feedback or None, interview_id))
        if cursor.rowcount == 0:
            connection.rollback()
            flash("Interview not found or no changes were made.", "info")
        else:
            connection.commit()
            flash("Interview result and feedback updated.", "success")
    except Error as exc:
        connection.rollback()
        app.logger.exception("Interview update failed: %s", exc)
        flash("Interview details could not be updated.", "danger")
    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("admin_interviews"))



# ===========================================================================
# ADMIN: OFFER MANAGEMENT
# Uses the existing offers and applications tables. No schema changes.
# Only SELECTED applications can receive an offer.
# ===========================================================================

ADMIN_OFFER_PERIODS = ("MONTHLY", "ANNUAL", "STIPEND")
ADMIN_OFFER_STATUSES = ("PENDING", "ACCEPTED", "DECLINED", "EXPIRED")
ADMIN_OFFER_TRANSITIONS = {
    "PENDING": {"ACCEPTED", "DECLINED", "EXPIRED"},
    "ACCEPTED": set(),
    "DECLINED": set(),
    "EXPIRED": set(),
}


@app.route("/admin/offers", methods=["GET", "POST"])
def admin_offers():
    if not admin_logged_in():
        return redirect(url_for("login"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        if request.method == "POST":
            raw_application_id = request.form.get("application_id", "").strip()
            raw_compensation = request.form.get("compensation", "").strip()
            period = request.form.get("compensation_period", "").strip().upper()
            raw_joining_date = request.form.get("joining_date", "").strip()

            try:
                application_id = int(raw_application_id)
                if application_id <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                flash("Choose a valid selected application.", "warning")
                return redirect(url_for("admin_offers"))

            try:
                compensation = round(float(raw_compensation), 2)
                if compensation < 0 or compensation > 9999999999.99:
                    raise ValueError
            except (TypeError, ValueError):
                flash("Enter a valid non-negative compensation amount.", "warning")
                return redirect(url_for("admin_offers"))

            if period not in ADMIN_OFFER_PERIODS:
                flash("Choose Monthly, Annual or Stipend.", "warning")
                return redirect(url_for("admin_offers"))

            try:
                joining_date = date.fromisoformat(raw_joining_date) if raw_joining_date else None
            except ValueError:
                flash("Enter a valid joining date.", "warning")
                return redirect(url_for("admin_offers"))

            try:
                connection.commit()
                connection.start_transaction()

                cursor.execute("""
                    SELECT application_id, status
                    FROM applications
                    WHERE application_id = %s
                    FOR UPDATE
                """, (application_id,))
                application = cursor.fetchone()

                if not application or application["status"] != "SELECTED":
                    connection.rollback()
                    flash("An offer can only be created for an application with SELECTED status.", "warning")
                    return redirect(url_for("admin_offers"))

                cursor.execute(
                    "SELECT offer_id FROM offers WHERE application_id = %s FOR UPDATE",
                    (application_id,)
                )
                if cursor.fetchone():
                    connection.rollback()
                    flash("An offer already exists for this application. Update its status in the table below.", "warning")
                    return redirect(url_for("admin_offers"))

                cursor.execute("""
                    INSERT INTO offers
                        (application_id, offer_date, compensation,
                         compensation_period, joining_date, offer_status)
                    VALUES (%s, CURRENT_DATE(), %s, %s, %s, 'PENDING')
                """, (application_id, compensation, period, joining_date))
                connection.commit()
                flash("Offer created successfully with PENDING status.", "success")
                return redirect(url_for("admin_offers"))

            except Error as exc:
                connection.rollback()
                app.logger.exception("Offer creation failed: %s", exc)
                if "Duplicate entry" in str(exc):
                    flash("An offer already exists for this application.", "warning")
                else:
                    flash("The offer could not be created. Check the application log.", "danger")
                return redirect(url_for("admin_offers"))

        cursor.execute("""
            SELECT a.application_id, u.full_name AS student_name,
                   o.title AS opportunity_title, c.company_name
            FROM applications a
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            LEFT JOIN offers f ON f.application_id = a.application_id
            WHERE a.status = 'SELECTED' AND f.offer_id IS NULL
            ORDER BY a.application_date DESC, a.application_id DESC
        """)
        offerable_applications = cursor.fetchall()

        cursor.execute("""
            SELECT f.offer_id, f.application_id, f.offer_date, f.compensation,
                   f.compensation_period, f.joining_date, f.offer_status, f.created_at,
                   u.full_name AS student_name, u.email AS student_email,
                   o.title AS opportunity_title, c.company_name
            FROM offers f
            JOIN applications a ON a.application_id = f.application_id
            JOIN students s ON s.student_id = a.student_id
            JOIN users u ON u.user_id = s.user_id
            JOIN opportunities o ON o.opportunity_id = a.opportunity_id
            JOIN companies c ON c.company_id = o.company_id
            ORDER BY f.created_at DESC, f.offer_id DESC
            LIMIT 300
        """)
        offers = cursor.fetchall()

        cursor.execute("""
            SELECT offer_status, COUNT(*) AS total
            FROM offers
            GROUP BY offer_status
        """)
        status_counts = {row["offer_status"]: row["total"] for row in cursor.fetchall()}

        stats = {
            "total": len(offers),
            "pending": status_counts.get("PENDING", 0),
            "accepted": status_counts.get("ACCEPTED", 0),
            "declined": status_counts.get("DECLINED", 0),
            "expired": status_counts.get("EXPIRED", 0),
        }

        return render_template(
            "admin_offers.html",
            offers=offers,
            offerable_applications=offerable_applications,
            stats=stats,
            offer_periods=ADMIN_OFFER_PERIODS,
            offer_statuses=ADMIN_OFFER_STATUSES,
        )
    except Error as exc:
        app.logger.exception("Could not load offer management: %s", exc)
        flash("Could not load offers. Please check the application log.", "danger")
        return redirect(url_for("admin_dashboard"))
    finally:
        cursor.close()
        connection.close()


@app.route("/admin/offers/<int:offer_id>/status", methods=["POST"])
def admin_offer_update_status(offer_id):
    if not admin_logged_in():
        return redirect(url_for("login"))

    new_status = request.form.get("offer_status", "").strip().upper()
    if new_status not in ADMIN_OFFER_STATUSES:
        flash("Choose a valid offer status.", "warning")
        return redirect(url_for("admin_offers"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("admin_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        connection.commit()
        connection.start_transaction()
        cursor.execute(
            "SELECT offer_status FROM offers WHERE offer_id = %s FOR UPDATE",
            (offer_id,)
        )
        offer = cursor.fetchone()
        if offer is None:
            connection.rollback()
            flash("Offer not found.", "warning")
            return redirect(url_for("admin_offers"))

        old_status = offer["offer_status"]
        if new_status == old_status:
            connection.rollback()
            flash("The offer already has this status.", "info")
            return redirect(url_for("admin_offers"))

        if new_status not in ADMIN_OFFER_TRANSITIONS.get(old_status, set()):
            connection.rollback()
            flash(
                f"Offer status cannot change from {old_status.title()} to {new_status.title()}.",
                "warning"
            )
            return redirect(url_for("admin_offers"))

        cursor.execute(
            "UPDATE offers SET offer_status = %s WHERE offer_id = %s",
            (new_status, offer_id)
        )
        connection.commit()
        flash("Offer status updated successfully.", "success")
    except Error as exc:
        connection.rollback()
        app.logger.exception("Offer status update failed: %s", exc)
        flash("Offer status could not be updated. Please try again.", "danger")
    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("admin_offers"))



# ===========================================================================
# STUDENT: OFFER RESPONSE
# Students can respond only to their own PENDING offers.
# ===========================================================================
@app.route("/student/offers/<int:offer_id>/respond", methods=["POST"])
def student_offer_respond(offer_id):
    if not student_logged_in():
        return redirect(url_for("login"))

    decision = request.form.get("decision", "").strip().upper()
    if decision not in ("ACCEPTED", "DECLINED"):
        flash("Choose Accept or Decline.", "warning")
        return redirect(url_for("student_dashboard"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed.", "danger")
        return redirect(url_for("student_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        # Lock and verify the offer through the application ownership link.
        cursor.execute("""
            SELECT f.offer_id, f.offer_status
            FROM offers f
            JOIN applications a ON a.application_id = f.application_id
            JOIN students s ON s.student_id = a.student_id
            WHERE f.offer_id = %s AND s.user_id = %s
            FOR UPDATE
        """, (offer_id, session["user_id"]))
        offer = cursor.fetchone()

        if offer is None:
            connection.rollback()
            flash("Offer not found.", "warning")
            return redirect(url_for("student_dashboard"))

        if offer["offer_status"] != "PENDING":
            connection.rollback()
            flash("This offer has already been responded to and cannot be changed.", "info")
            return redirect(url_for("student_dashboard"))

        cursor.execute(
            "UPDATE offers SET offer_status = %s WHERE offer_id = %s AND offer_status = 'PENDING'",
            (decision, offer_id)
        )
        if cursor.rowcount != 1:
            connection.rollback()
            flash("The offer status changed before your response was saved. Refresh the page.", "warning")
            return redirect(url_for("student_dashboard"))

        connection.commit()
        flash(
            "Offer accepted successfully." if decision == "ACCEPTED"
            else "Offer declined successfully.",
            "success"
        )
        return redirect(url_for("student_dashboard"))

    except Error:
        connection.rollback()
        app.logger.exception("Student offer response failed.")
        flash("Your offer response could not be saved. Please try again.", "danger")
        return redirect(url_for("student_dashboard"))
    finally:
        cursor.close()
        connection.close()



@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes", "on"}
    app.run(debug=debug_mode)
