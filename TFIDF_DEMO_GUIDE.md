# Campus Internship & Skill Matching System: TF-IDF add-on

## 1. Set up (once)
1. Create the database: run `database/campus_internship_schema_v2.sql`, then `database/seed_data.sql` (MySQL 8.4).
   - Seed deadlines run from 2026-12-05 to 2027-01-20. Run the demo before 2026-12-05, or edit the dates in section 5 of the seed file.
2. In `backend/`, copy `.env.example` to `.env` and fill in DB_USER, DB_PASSWORD and a SECRET_KEY.
3. Create a fresh virtual environment and install:
       cd backend
       python -m venv venv
       venv\Scripts\activate          (Windows)
       pip install -r requirements.txt
4. Run tests (no MySQL needed): `python -m unittest test_skill_extractor test_recommendation_model test_dashboard_similarity -v`
5. Start the app: `python app.py`, then open http://127.0.0.1:5000

## 2. Demo logins (from seed_data.sql)
- Student: aarav.sharma@example.com / Student@12345 (also diya.verma, rohan.mehta, sanya.kapoor, karan.singh)
- Admin: admin@example.com / Admin@12345

## 3. Demo script (about 5 minutes)
1. Log in as a student: the Recommended Internships list shows each internship's **Weighted skill match** (existing SQL logic) and the new **Text similarity (informational)** row.
2. Go to Resume, upload a PDF/DOCX, review and confirm skills. Return to the dashboard: the text-similarity values now also use the resume text.
3. Point out the rules:
   - Eligibility (CGPA, graduation year, department, required skills) comes only from the SQL view, and text similarity never changes it.
   - Order = eligible first, then weighted skill match, then text similarity (tie-breaker only), then deadline.
   - Only confirmed skills are used. Unreviewed resume detections are never read.
4. Show the tests passing, especially `test_dashboard_similarity.py`.

## 4. How it works (for viva questions)
- TF-IDF turns each text into a vector: words that are rare across the compared documents get higher weight.
- Cosine similarity measures the angle between the student vector and each internship vector (0 = no shared vocabulary, 100 = identical).
- Student text = profile summary + current processed resume text (first 20,000 characters) + confirmed skills.
- Internship text = title + description + required/preferred skill names.
- The score measures shared wording only. It is not a prediction of selection.
- If scikit-learn is missing or an error occurs, the dashboard works exactly as before, without the score.

## 5. Files added or changed
- New: `backend/recommendation_model.py`, `backend/test_recommendation_model.py`, `backend/test_dashboard_similarity.py`
- Changed: `backend/app.py` (helper `apply_text_similarity` plus one call), `backend/templates/student_dashboard.html`, `backend/requirements.txt`
- Setting: `TEXT_SIMILARITY_AS_TIEBREAKER` in `app.py`. False shows scores without reordering.
