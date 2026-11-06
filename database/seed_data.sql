-- Campus Internship & Skill Matching System: demo seed data
-- Target: campus_internship_db, schema v2, MySQL 8.0.16+ (written for 8.4)
-- Run AFTER campus_internship_schema_v2.sql, on EMPTY tables, in the mysql client or Workbench.
-- It only inserts rows; the schema is not touched.
--
-- Demo logins (all emails are on example.com, which is reserved and never delivers mail):
--   admin@example.com          Admin@12345
--   aarav.sharma@example.com   Student@12345
--   diya.verma@example.com     Student@12345
--   rohan.mehta@example.com    Student@12345
--   sanya.kapoor@example.com   Student@12345
--   karan.singh@example.com    Student@12345
--
-- Resumes: none are seeded (resumes, resume_skills stay empty); applications.resume_id is NULL.
--
-- Dates: all application deadlines are fixed dates (2026-12-05 to 2027-01-20).
-- trg_application_before_insert rejects applications once a deadline has passed,
-- so run this script before 2026-12-05 or move the deadlines in section 5.

USE campus_internship_db;
SET NAMES utf8mb4;

START TRANSACTION;

-- ---------------------------------------------------------------------------
-- 1. users (admin + 5 students)
--    Hashes are pbkdf2:sha256 (600000 iterations), valid for check_password_hash.
-- ---------------------------------------------------------------------------
INSERT INTO users (full_name, email, password_hash, role, account_status) VALUES
('Placement Cell Admin', 'admin@example.com',
 'pbkdf2:sha256:600000$4NwxL4qNbhxyzCcw$b8e7bdbf79114177fb49f86fcafa17b86a12aa89eb0d4a163b21d2e9a234b454',
 'ADMIN', 'ACTIVE'),
('Aarav Sharma', 'aarav.sharma@example.com',
 'pbkdf2:sha256:600000$N4iM3A7z9enYFRxW$3d13446337cf6e148e72e2fe17595279fb149f05c98e4063b5f76e89403174ce',
 'STUDENT', 'ACTIVE'),
('Diya Verma', 'diya.verma@example.com',
 'pbkdf2:sha256:600000$h5JmglxzSv6zuFo6$20302aab0ee69e75e7b30b3915cc6898de8d5e192b968379fb47c4c5f9980850',
 'STUDENT', 'ACTIVE'),
('Rohan Mehta', 'rohan.mehta@example.com',
 'pbkdf2:sha256:600000$1zsPRUCm0TpFT0WF$9cc19e9779dace73c5833a9e875d1b8668d8995d79a78543d7349b8321ec627e',
 'STUDENT', 'ACTIVE'),
('Sanya Kapoor', 'sanya.kapoor@example.com',
 'pbkdf2:sha256:600000$721P6nevBfkCE5mc$8f006ec4fd2551a81bb15ae9ab35d7acbdb473ea1c01029370f1037e9ce11dc1',
 'STUDENT', 'ACTIVE'),
('Karan Singh', 'karan.singh@example.com',
 'pbkdf2:sha256:600000$xExxfzjgt2Pkxu51$ba71a65f810ed026440336bc7224b47e1a7ce2b15f43f126175486d93c45d3b7',
 'STUDENT', 'ACTIVE');

SET @u_admin  = (SELECT user_id FROM users WHERE email = 'admin@example.com');
SET @u_aarav  = (SELECT user_id FROM users WHERE email = 'aarav.sharma@example.com');
SET @u_diya   = (SELECT user_id FROM users WHERE email = 'diya.verma@example.com');
SET @u_rohan  = (SELECT user_id FROM users WHERE email = 'rohan.mehta@example.com');
SET @u_sanya  = (SELECT user_id FROM users WHERE email = 'sanya.kapoor@example.com');
SET @u_karan  = (SELECT user_id FROM users WHERE email = 'karan.singh@example.com');

-- ---------------------------------------------------------------------------
-- 2. departments
-- ---------------------------------------------------------------------------
INSERT INTO departments (department_name, department_code) VALUES
('Computer Science and Engineering', 'CSE'),
('Electronics and Communication Engineering', 'ECE'),
('Information Technology', 'IT');

SET @d_cse = (SELECT department_id FROM departments WHERE department_code = 'CSE');
SET @d_ece = (SELECT department_id FROM departments WHERE department_code = 'ECE');
SET @d_it  = (SELECT department_id FROM departments WHERE department_code = 'IT');

-- ---------------------------------------------------------------------------
-- 3. students
-- ---------------------------------------------------------------------------
INSERT INTO students (user_id, registration_no, department_id, cgpa, graduation_year, phone, profile_summary) VALUES
(@u_aarav, '2023CSE1001', @d_cse, 8.62, 2027, '+91-90000-10001',
 'Pre-final year CSE student focused on data science. Built a retail demand forecasting project and enjoys turning messy data into dashboards.'),
(@u_diya,  '2023CSE1002', @d_cse, 9.05, 2027, '+91-90000-10002',
 'CSE student with a backend focus. Builds REST APIs in Python and Java and contributes to open-source tooling.'),
(@u_rohan, '2023ECE2001', @d_ece, 7.40, 2027, '+91-90000-10003',
 'ECE student interested in firmware. Has built microcontroller projects including a sensor data logger and a motor controller.'),
(@u_sanya, '2024IT3001',  @d_it,  6.80, 2028, '+91-90000-10004',
 'Second-year IT student exploring data analytics. Comfortable with basic Python and spreadsheets and learning SQL.'),
(@u_karan, '2024IT3002',  @d_it,  8.10, 2028, '+91-90000-10005',
 'IT student with solid Java skills. Has built a small web app with Flask and deployed it on a cloud free tier.');

SET @s_aarav = (SELECT student_id FROM students WHERE registration_no = '2023CSE1001');
SET @s_diya  = (SELECT student_id FROM students WHERE registration_no = '2023CSE1002');
SET @s_rohan = (SELECT student_id FROM students WHERE registration_no = '2023ECE2001');
SET @s_sanya = (SELECT student_id FROM students WHERE registration_no = '2024IT3001');
SET @s_karan = (SELECT student_id FROM students WHERE registration_no = '2024IT3002');

-- ---------------------------------------------------------------------------
-- 4. companies (fictional)
-- ---------------------------------------------------------------------------
INSERT INTO companies (company_name, industry, location, website, contact_email, description) VALUES
('Nimbus Data Labs', 'Data and AI Services', 'Bengaluru, Karnataka',
 'https://nimbus-data-labs.example.com', 'careers@nimbus-data-labs.example.com',
 'Analytics and machine learning consultancy building forecasting and reporting products for retail and logistics clients.'),
('Verdant Cloud Systems', 'Software Products', 'Pune, Maharashtra',
 'https://verdant-cloud-systems.example.com', 'campus@verdant-cloud-systems.example.com',
 'Cloud software company building scheduling and inventory platforms for small and mid-sized businesses.'),
('Kestrel Embedded Systems', 'Electronics and Embedded', 'Hyderabad, Telangana',
 'https://kestrel-embedded.example.com', 'hiring@kestrel-embedded.example.com',
 'Designs microcontroller-based controllers and sensor modules for industrial automation.');

SET @c_nimbus  = (SELECT company_id FROM companies WHERE contact_email = 'careers@nimbus-data-labs.example.com');
SET @c_verdant = (SELECT company_id FROM companies WHERE contact_email = 'campus@verdant-cloud-systems.example.com');
SET @c_kestrel = (SELECT company_id FROM companies WHERE contact_email = 'hiring@kestrel-embedded.example.com');

-- ---------------------------------------------------------------------------
-- 5. skills (10)
-- ---------------------------------------------------------------------------
INSERT INTO skills (skill_name, category) VALUES
('Python', 'Programming'),
('SQL', 'Databases'),
('Java', 'Programming'),
('Machine Learning', 'Data Science'),
('Data Visualization', 'Data Science'),
('Flask', 'Web Development'),
('Git', 'Tools'),
('Embedded C', 'Embedded Systems'),
('Cloud Computing', 'Cloud'),
('Signal Processing', 'Electronics');

SET @k_python = (SELECT skill_id FROM skills WHERE skill_name = 'Python');
SET @k_sql    = (SELECT skill_id FROM skills WHERE skill_name = 'SQL');
SET @k_java   = (SELECT skill_id FROM skills WHERE skill_name = 'Java');
SET @k_ml     = (SELECT skill_id FROM skills WHERE skill_name = 'Machine Learning');
SET @k_dataviz= (SELECT skill_id FROM skills WHERE skill_name = 'Data Visualization');
SET @k_flask  = (SELECT skill_id FROM skills WHERE skill_name = 'Flask');
SET @k_git    = (SELECT skill_id FROM skills WHERE skill_name = 'Git');
SET @k_embc   = (SELECT skill_id FROM skills WHERE skill_name = 'Embedded C');
SET @k_cloud  = (SELECT skill_id FROM skills WHERE skill_name = 'Cloud Computing');
SET @k_signal = (SELECT skill_id FROM skills WHERE skill_name = 'Signal Processing');

-- ---------------------------------------------------------------------------
-- 6. opportunities (5, all PUBLISHED, created by the admin)
-- ---------------------------------------------------------------------------
INSERT INTO opportunities
  (company_id, title, opportunity_type, description, minimum_cgpa,
   minimum_graduation_year, maximum_graduation_year, location,
   minimum_compensation, maximum_compensation, compensation_period,
   application_deadline, status, created_by)
VALUES
(@c_nimbus, 'Data Science Intern', 'INTERNSHIP',
 'Six-month internship on the forecasting team: clean and model sales data, train and evaluate ML models, and present results to client teams.',
 7.50, 2027, 2028, 'Bengaluru, Karnataka (hybrid)',
 30000.00, 40000.00, 'MONTHLY', '2026-12-15', 'PUBLISHED', @u_admin),
(@c_verdant, 'Backend Developer Intern', 'INTERNSHIP',
 'Build and test REST endpoints for the scheduling platform using Python and Flask, backed by a relational database.',
 7.00, 2027, 2028, 'Pune, Maharashtra (hybrid)',
 25000.00, 35000.00, 'MONTHLY', '2026-12-20', 'PUBLISHED', @u_admin),
(@c_kestrel, 'Embedded Systems Intern', 'INTERNSHIP',
 'Write and test firmware in C for industrial sensor modules and help validate signal acquisition on the bench.',
 7.00, 2027, 2027, 'Hyderabad, Telangana (on-site)',
 20000.00, 28000.00, 'MONTHLY', '2027-01-10', 'PUBLISHED', @u_admin),
(@c_verdant, 'Software Engineering Intern', 'INTERNSHIP',
 'Join a product squad building Java services for inventory management. Open to students from any branch.',
 7.50, 2027, 2028, 'Remote (India)',
 30000.00, 30000.00, 'MONTHLY', '2027-01-20', 'PUBLISHED', @u_admin),
(@c_nimbus, 'Data Analyst Intern', 'INTERNSHIP',
 'Write SQL queries and build dashboards for client reporting. Suitable for students early in their analytics journey.',
 6.50, 2027, 2028, 'Bengaluru, Karnataka (hybrid)',
 15000.00, 20000.00, 'MONTHLY', '2026-12-05', 'PUBLISHED', @u_admin);

SET @o_ds      = (SELECT opportunity_id FROM opportunities WHERE company_id = @c_nimbus  AND title = 'Data Science Intern');
SET @o_backend = (SELECT opportunity_id FROM opportunities WHERE company_id = @c_verdant AND title = 'Backend Developer Intern');
SET @o_embed   = (SELECT opportunity_id FROM opportunities WHERE company_id = @c_kestrel AND title = 'Embedded Systems Intern');
SET @o_swe     = (SELECT opportunity_id FROM opportunities WHERE company_id = @c_verdant AND title = 'Software Engineering Intern');
SET @o_analyst = (SELECT opportunity_id FROM opportunities WHERE company_id = @c_nimbus  AND title = 'Data Analyst Intern');

-- Department restrictions. No rows = open to all departments
-- (Software Engineering Intern and Data Analyst Intern are open to all).
INSERT INTO opportunity_departments (opportunity_id, department_id) VALUES
(@o_ds,      @d_cse), (@o_ds,      @d_it),
(@o_backend, @d_cse), (@o_backend, @d_it),
(@o_embed,   @d_ece);

-- Required and preferred skills with weights (1 to 5)
INSERT INTO opportunity_skills (opportunity_id, skill_id, skill_type, weight) VALUES
(@o_ds,      @k_python,  'REQUIRED',  5),
(@o_ds,      @k_sql,     'REQUIRED',  4),
(@o_ds,      @k_ml,      'REQUIRED',  4),
(@o_ds,      @k_dataviz, 'PREFERRED', 2),
(@o_ds,      @k_git,     'PREFERRED', 1),

(@o_backend, @k_python,  'REQUIRED',  4),
(@o_backend, @k_flask,   'REQUIRED',  4),
(@o_backend, @k_sql,     'REQUIRED',  3),
(@o_backend, @k_git,     'PREFERRED', 2),
(@o_backend, @k_cloud,   'PREFERRED', 2),

(@o_embed,   @k_embc,    'REQUIRED',  5),
(@o_embed,   @k_signal,  'REQUIRED',  3),
(@o_embed,   @k_python,  'PREFERRED', 2),
(@o_embed,   @k_git,     'PREFERRED', 1),

(@o_swe,     @k_java,    'REQUIRED',  5),
(@o_swe,     @k_sql,     'REQUIRED',  3),
(@o_swe,     @k_git,     'PREFERRED', 2),
(@o_swe,     @k_cloud,   'PREFERRED', 3),

(@o_analyst, @k_sql,     'REQUIRED',  5),
(@o_analyst, @k_dataviz, 'REQUIRED',  4),
(@o_analyst, @k_python,  'PREFERRED', 3);

-- ---------------------------------------------------------------------------
-- 7. student_skills (these alone drive the matching view)
--    No resumes are seeded, so every skill is MANUAL (RESUME_CONFIRMED would need a
--    confirmed resume_skills row).
-- ---------------------------------------------------------------------------
INSERT INTO student_skills (student_id, skill_id, proficiency_level, verified_source) VALUES
-- Aarav: data science profile
(@s_aarav, @k_python,  'ADVANCED',     'MANUAL'),
(@s_aarav, @k_sql,     'INTERMEDIATE', 'MANUAL'),
(@s_aarav, @k_ml,      'INTERMEDIATE', 'MANUAL'),
(@s_aarav, @k_dataviz, 'INTERMEDIATE', 'MANUAL'),
(@s_aarav, @k_git,     'INTERMEDIATE', 'MANUAL'),
-- Diya: backend profile
(@s_diya,  @k_python,  'ADVANCED',     'MANUAL'),
(@s_diya,  @k_java,    'INTERMEDIATE', 'MANUAL'),
(@s_diya,  @k_flask,   'INTERMEDIATE', 'MANUAL'),
(@s_diya,  @k_sql,     'INTERMEDIATE', 'MANUAL'),
(@s_diya,  @k_git,     'ADVANCED',     'MANUAL'),
(@s_diya,  @k_cloud,   'BEGINNER',     'MANUAL'),
-- Rohan: embedded profile
(@s_rohan, @k_embc,    'ADVANCED',     'MANUAL'),
(@s_rohan, @k_signal,  'INTERMEDIATE', 'MANUAL'),
(@s_rohan, @k_python,  'BEGINNER',     'MANUAL'),
(@s_rohan, @k_git,     'BEGINNER',     'MANUAL'),
-- Sanya: early analytics profile
(@s_sanya, @k_python,  'INTERMEDIATE', 'MANUAL'),
(@s_sanya, @k_sql,     'BEGINNER',     'MANUAL'),
(@s_sanya, @k_dataviz, 'BEGINNER',     'MANUAL'),
-- Karan: Java and web profile
(@s_karan, @k_java,    'ADVANCED',     'MANUAL'),
(@s_karan, @k_sql,     'INTERMEDIATE', 'MANUAL'),
(@s_karan, @k_flask,   'INTERMEDIATE', 'MANUAL'),
(@s_karan, @k_cloud,   'INTERMEDIATE', 'MANUAL'),
(@s_karan, @k_git,     'INTERMEDIATE', 'MANUAL'),
(@s_karan, @k_python,  'BEGINNER',     'MANUAL');

-- ---------------------------------------------------------------------------
-- 8. applications (resume_id is left NULL; no resumes are seeded)
--     The BEFORE INSERT trigger requires status = APPLIED, so every application
--     is inserted as APPLIED and then moved forward one legal step at a time.
--     @app_user_id is set so application_status_history.changed_by is filled
--     (student for the submission, admin for review decisions).
-- ---------------------------------------------------------------------------

-- Submissions (inserted as APPLIED)
SET @app_user_id = @u_aarav;
INSERT INTO applications (student_id, opportunity_id, application_date, cover_letter) VALUES
(@s_aarav, @o_ds, '2026-10-28 09:15:00',
 'I would like to apply for the Data Science Intern role. My forecasting project used Python and scikit-learn and I am keen to work on real client data.'),
(@s_aarav, @o_analyst, '2026-11-02 20:40:00',
 'I am also interested in the Data Analyst Intern role and enjoy building dashboards.');

SET @app_user_id = @u_diya;
INSERT INTO applications (student_id, opportunity_id, application_date, cover_letter) VALUES
(@s_diya, @o_backend, '2026-10-22 10:05:00',
 'I have built Flask REST APIs backed by relational databases and would like to grow as a backend developer at Verdant.'),
(@s_diya, @o_swe, '2026-10-29 16:20:00',
 'I am applying for the Software Engineering Intern role to work on Java services.');

SET @app_user_id = @u_karan;
INSERT INTO applications (student_id, opportunity_id, application_date, cover_letter) VALUES
(@s_karan, @o_swe, '2026-10-26 11:30:00',
 'Java is my strongest language and I would like to apply it on production inventory services.');

SET @app_user_id = @u_rohan;
INSERT INTO applications (student_id, opportunity_id, application_date, cover_letter) VALUES
(@s_rohan, @o_embed, '2026-10-30 18:10:00',
 'I have written firmware for sensor logging on microcontrollers and want to work on industrial modules at Kestrel.');

SET @app_user_id = @u_sanya;
INSERT INTO applications (student_id, opportunity_id, application_date, cover_letter) VALUES
(@s_sanya, @o_analyst, '2026-11-01 12:00:00',
 'I am starting out in analytics and would like to learn on the job.');

SET @a_aarav_ds      = (SELECT application_id FROM applications WHERE student_id = @s_aarav AND opportunity_id = @o_ds);
SET @a_diya_backend  = (SELECT application_id FROM applications WHERE student_id = @s_diya  AND opportunity_id = @o_backend);
SET @a_diya_swe      = (SELECT application_id FROM applications WHERE student_id = @s_diya  AND opportunity_id = @o_swe);
SET @a_karan_swe     = (SELECT application_id FROM applications WHERE student_id = @s_karan AND opportunity_id = @o_swe);
SET @a_rohan_embed   = (SELECT application_id FROM applications WHERE student_id = @s_rohan AND opportunity_id = @o_embed);
SET @a_sanya_analyst = (SELECT application_id FROM applications WHERE student_id = @s_sanya AND opportunity_id = @o_analyst);

-- Admin review decisions (each UPDATE is one allowed transition)
SET @app_user_id = @u_admin;

-- Aarav / Data Science: APPLIED -> UNDER_REVIEW -> SHORTLISTED
UPDATE applications SET status = 'UNDER_REVIEW' WHERE application_id = @a_aarav_ds;
UPDATE applications SET status = 'SHORTLISTED'  WHERE application_id = @a_aarav_ds;

-- Diya / Backend: APPLIED -> UNDER_REVIEW -> SHORTLISTED -> SELECTED (offer in section 10)
UPDATE applications SET status = 'UNDER_REVIEW' WHERE application_id = @a_diya_backend;
UPDATE applications SET status = 'SHORTLISTED'  WHERE application_id = @a_diya_backend;
UPDATE applications SET status = 'SELECTED'     WHERE application_id = @a_diya_backend;

-- Diya / SWE: APPLIED -> UNDER_REVIEW
UPDATE applications SET status = 'UNDER_REVIEW' WHERE application_id = @a_diya_swe;

-- Karan / SWE: APPLIED -> UNDER_REVIEW -> REJECTED
UPDATE applications SET status = 'UNDER_REVIEW' WHERE application_id = @a_karan_swe;
UPDATE applications SET status = 'REJECTED'     WHERE application_id = @a_karan_swe;

-- Rohan / Embedded: APPLIED -> UNDER_REVIEW
UPDATE applications SET status = 'UNDER_REVIEW' WHERE application_id = @a_rohan_embed;

-- Sanya / Analyst: the student withdraws (done as the student, not the admin)
SET @app_user_id = @u_sanya;
UPDATE applications SET status = 'WITHDRAWN' WHERE application_id = @a_sanya_analyst;

-- Aarav / Analyst stays APPLIED.

-- ---------------------------------------------------------------------------
-- 9. interviews (created by the admin; shortlisted or selected applications only)
-- ---------------------------------------------------------------------------
INSERT INTO interviews
  (application_id, round_number, interview_datetime, interview_mode, interview_location, result, feedback, created_by)
VALUES
(@a_aarav_ds, 1, '2026-11-18 11:00:00', 'ONLINE', 'Video call (link shared by email)', 'PENDING', NULL, @u_admin),
(@a_diya_backend, 1, '2026-10-30 15:00:00', 'ONLINE', 'Video call (link shared by email)', 'PASSED',
 'Strong grasp of REST design and SQL joins. Clear communicator.', @u_admin),
(@a_diya_backend, 2, '2026-11-02 11:00:00', 'OFFLINE', 'Verdant Cloud Systems, Pune office', 'PASSED',
 'Solved the system design exercise well. Recommended for selection.', @u_admin);

-- ---------------------------------------------------------------------------
-- 10. offers (trg_offer_before_insert needs the application to be SELECTED)
-- ---------------------------------------------------------------------------
INSERT INTO offers (application_id, offer_date, compensation, compensation_period, joining_date, offer_status) VALUES
(@a_diya_backend, '2026-11-03', 32000.00, 'MONTHLY', '2027-05-17', 'PENDING');

-- Clear the audit user so it cannot leak into later statements on this connection.
SET @app_user_id = NULL;

COMMIT;

-- ---------------------------------------------------------------------------
-- Quick checks (run after the script)
-- ---------------------------------------------------------------------------
-- Eligibility matrix (expected: Aarav eligible for Data Science and Data Analyst,
-- Diya and Karan for Backend/SWE as noted, Rohan only for Embedded, Sanya only for Data Analyst):
-- SELECT u.full_name, o.title, m.cgpa_eligible, m.graduation_year_eligible, m.department_eligible,
--        m.missing_required_skill_count, m.weighted_skill_match_pct, m.is_eligible
--   FROM vw_student_opportunity_match m
--   JOIN students s ON s.student_id = m.student_id JOIN users u ON u.user_id = s.user_id
--   JOIN opportunities o ON o.opportunity_id = m.opportunity_id
--  ORDER BY u.full_name, m.is_eligible DESC, m.weighted_skill_match_pct DESC;
-- SELECT * FROM application_status_history ORDER BY application_id, history_id;
