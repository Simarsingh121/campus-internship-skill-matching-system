-- Campus Internship & Skill Matching System
-- MySQL 8.0.16+ recommended
-- Core schema + matching view + application status audit triggers.
-- Run this script in a MySQL client with permission to create the database.
-- For managed hosting, create/select your database first and remove CREATE DATABASE / USE if needed.
--
-- v2 changes (see campus_internship_schema_v2_changes.md):
--   1. Status-history triggers record @app_user_id instead of NULL.
--   2. BEFORE UPDATE trigger on applications enforces status transitions.
--   3. BEFORE INSERT trigger on applications checks publication status and deadline.
--   4. resumes.current_flag + unique key: at most one current resume per student.
--   5. resume_skills.review_status replaces is_confirmed; MANUAL_REVIEW removed;
--      a trigger carries earlier rejections forward to new resumes.

CREATE DATABASE IF NOT EXISTS campus_internship_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
USE campus_internship_db;

SET NAMES utf8mb4;
-- This is a first-install schema. It intentionally does not DROP existing tables.
-- For an existing database, use the migration section in the changes document.

CREATE TABLE users (
    user_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('STUDENT', 'ADMIN') NOT NULL DEFAULT 'STUDENT',
    account_status ENUM('ACTIVE', 'INACTIVE', 'LOCKED') NOT NULL DEFAULT 'ACTIVE',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uq_users_email UNIQUE (email)
) ENGINE=InnoDB;

CREATE TABLE departments (
    department_id SMALLINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    department_name VARCHAR(100) NOT NULL,
    department_code VARCHAR(20) NOT NULL,
    CONSTRAINT uq_departments_name UNIQUE (department_name),
    CONSTRAINT uq_departments_code UNIQUE (department_code)
) ENGINE=InnoDB;

CREATE TABLE students (
    student_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    registration_no VARCHAR(30) NOT NULL,
    department_id SMALLINT UNSIGNED NOT NULL,
    cgpa DECIMAL(4,2) NOT NULL,
    graduation_year YEAR NOT NULL,
    phone VARCHAR(20) NULL,
    profile_summary TEXT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uq_students_user UNIQUE (user_id),
    CONSTRAINT uq_students_registration UNIQUE (registration_no),
    CONSTRAINT chk_students_cgpa CHECK (cgpa >= 0.00 AND cgpa <= 10.00),
    CONSTRAINT fk_students_user FOREIGN KEY (user_id)
        REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_students_department FOREIGN KEY (department_id)
        REFERENCES departments(department_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_students_department_year (department_id, graduation_year)
) ENGINE=InnoDB;

CREATE TABLE companies (
    company_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    company_name VARCHAR(150) NOT NULL,
    industry VARCHAR(100) NULL,
    location VARCHAR(150) NULL,
    website VARCHAR(255) NULL,
    contact_email VARCHAR(150) NULL,
    description TEXT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_companies_contact_email UNIQUE (contact_email),
    INDEX idx_companies_name (company_name)
) ENGINE=InnoDB;

CREATE TABLE opportunities (
    opportunity_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    company_id BIGINT UNSIGNED NOT NULL,
    title VARCHAR(150) NOT NULL,
    opportunity_type ENUM('INTERNSHIP', 'FULL_TIME') NOT NULL,
    description TEXT NOT NULL,
    minimum_cgpa DECIMAL(4,2) NOT NULL DEFAULT 0.00,
    minimum_graduation_year YEAR NULL,
    maximum_graduation_year YEAR NULL,
    location VARCHAR(150) NULL,
    minimum_compensation DECIMAL(12,2) NULL,
    maximum_compensation DECIMAL(12,2) NULL,
    compensation_period ENUM('MONTHLY', 'ANNUAL', 'STIPEND', 'UNSPECIFIED')
        NOT NULL DEFAULT 'UNSPECIFIED',
    application_deadline DATE NOT NULL,
    status ENUM('DRAFT', 'PUBLISHED', 'CLOSED') NOT NULL DEFAULT 'DRAFT',
    created_by BIGINT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_opportunities_cgpa CHECK (minimum_cgpa >= 0.00 AND minimum_cgpa <= 10.00),
    CONSTRAINT chk_opportunities_grad_years CHECK (
        minimum_graduation_year IS NULL OR maximum_graduation_year IS NULL
        OR minimum_graduation_year <= maximum_graduation_year
    ),
    CONSTRAINT chk_opportunities_compensation CHECK (
        minimum_compensation IS NULL OR maximum_compensation IS NULL
        OR minimum_compensation <= maximum_compensation
    ),
    CONSTRAINT fk_opportunities_company FOREIGN KEY (company_id)
        REFERENCES companies(company_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_opportunities_creator FOREIGN KEY (created_by)
        REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_opportunities_status_deadline (status, application_deadline),
    INDEX idx_opportunities_company (company_id)
) ENGINE=InnoDB;

CREATE TABLE skills (
    skill_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    skill_name VARCHAR(100) NOT NULL,
    category VARCHAR(80) NULL,
    CONSTRAINT uq_skills_name UNIQUE (skill_name)
) ENGINE=InnoDB;

CREATE TABLE student_skills (
    student_id BIGINT UNSIGNED NOT NULL,
    skill_id BIGINT UNSIGNED NOT NULL,
    proficiency_level ENUM('BEGINNER', 'INTERMEDIATE', 'ADVANCED') NOT NULL DEFAULT 'BEGINNER',
    verified_source ENUM('RESUME_CONFIRMED', 'MANUAL') NOT NULL DEFAULT 'MANUAL',
    added_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (student_id, skill_id),
    CONSTRAINT fk_student_skills_student FOREIGN KEY (student_id)
        REFERENCES students(student_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_student_skills_skill FOREIGN KEY (skill_id)
        REFERENCES skills(skill_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_student_skills_skill (skill_id, student_id)
) ENGINE=InnoDB;

CREATE TABLE opportunity_skills (
    opportunity_id BIGINT UNSIGNED NOT NULL,
    skill_id BIGINT UNSIGNED NOT NULL,
    skill_type ENUM('REQUIRED', 'PREFERRED') NOT NULL DEFAULT 'REQUIRED',
    weight TINYINT UNSIGNED NOT NULL DEFAULT 1,
    PRIMARY KEY (opportunity_id, skill_id),
    CONSTRAINT chk_opportunity_skill_weight CHECK (weight BETWEEN 1 AND 5),
    CONSTRAINT fk_opportunity_skills_opportunity FOREIGN KEY (opportunity_id)
        REFERENCES opportunities(opportunity_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_opportunity_skills_skill FOREIGN KEY (skill_id)
        REFERENCES skills(skill_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_opportunity_skills_skill (skill_id, opportunity_id)
) ENGINE=InnoDB;

CREATE TABLE opportunity_departments (
    opportunity_id BIGINT UNSIGNED NOT NULL,
    department_id SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (opportunity_id, department_id),
    CONSTRAINT fk_opportunity_departments_opportunity FOREIGN KEY (opportunity_id)
        REFERENCES opportunities(opportunity_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_opportunity_departments_department FOREIGN KEY (department_id)
        REFERENCES departments(department_id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE resumes (
    resume_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    student_id BIGINT UNSIGNED NOT NULL,
    version_no SMALLINT UNSIGNED NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    file_size_bytes INT UNSIGNED NOT NULL,
    file_sha256 CHAR(64) NOT NULL,
    file_data MEDIUMBLOB NOT NULL,
    extracted_text MEDIUMTEXT NULL,
    parse_status ENUM('PENDING', 'PROCESSED', 'FAILED', 'NEEDS_OCR') NOT NULL DEFAULT 'PENDING',
    parser_version VARCHAR(40) NULL,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    -- Generated helper for the one-current-resume rule. It is 1 for the current
    -- resume and NULL otherwise; UNIQUE ignores NULLs, so any number of old
    -- resumes are allowed but only one current row per student.
    -- Never insert or update this column directly.
    current_flag TINYINT GENERATED ALWAYS AS (IF(is_current, 1, NULL)) VIRTUAL,
    uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    parsed_at DATETIME NULL,
    CONSTRAINT uq_resume_student_version UNIQUE (student_id, version_no),
    CONSTRAINT uq_resume_id_student UNIQUE (resume_id, student_id),
    CONSTRAINT uq_one_current_resume UNIQUE (student_id, current_flag),
    CONSTRAINT chk_resume_file_size CHECK (file_size_bytes BETWEEN 1 AND 5242880),
    CONSTRAINT chk_resume_mime CHECK (
        mime_type IN (
            'application/pdf',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )
    ),
    CONSTRAINT fk_resumes_student FOREIGN KEY (student_id)
        REFERENCES students(student_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_resumes_student_current (student_id, is_current)
) ENGINE=InnoDB;

-- resume_skills holds only skills DETECTED from a resume by the parser.
-- Manually typed skills go straight to student_skills (verified_source = 'MANUAL').
-- review_status tracks the student's decision:
--   DETECTED  = suggested by the parser, not yet reviewed
--   CONFIRMED = student accepted it (the app must also upsert student_skills in the same transaction)
--   REJECTED  = student said it is wrong; never suggested again (see trigger below)
-- The matching view reads only student_skills, so DETECTED/REJECTED rows never affect eligibility.
CREATE TABLE resume_skills (
    resume_id BIGINT UNSIGNED NOT NULL,
    skill_id BIGINT UNSIGNED NOT NULL,
    confidence_score DECIMAL(5,4) NULL,
    extraction_method ENUM('DICTIONARY', 'FUZZY_MATCH') NOT NULL,
    review_status ENUM('DETECTED', 'CONFIRMED', 'REJECTED') NOT NULL DEFAULT 'DETECTED',
    confirmed_at DATETIME NULL,
    PRIMARY KEY (resume_id, skill_id),
    CONSTRAINT chk_resume_skill_confidence CHECK (
        confidence_score IS NULL OR confidence_score BETWEEN 0.0000 AND 1.0000
    ),
    CONSTRAINT chk_resume_skill_review CHECK (
        (review_status = 'CONFIRMED' AND confirmed_at IS NOT NULL)
        OR (review_status <> 'CONFIRMED' AND confirmed_at IS NULL)
    ),
    CONSTRAINT fk_resume_skills_resume FOREIGN KEY (resume_id)
        REFERENCES resumes(resume_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_resume_skills_skill FOREIGN KEY (skill_id)
        REFERENCES skills(skill_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_resume_skills_skill (skill_id, resume_id)
) ENGINE=InnoDB;

CREATE TABLE applications (
    application_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    student_id BIGINT UNSIGNED NOT NULL,
    opportunity_id BIGINT UNSIGNED NOT NULL,
    resume_id BIGINT UNSIGNED NULL,
    application_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status ENUM(
        'APPLIED', 'UNDER_REVIEW', 'SHORTLISTED',
        'REJECTED', 'SELECTED', 'WITHDRAWN'
    ) NOT NULL DEFAULT 'APPLIED',
    cover_letter TEXT NULL,
    CONSTRAINT uq_application_student_opportunity UNIQUE (student_id, opportunity_id),
    CONSTRAINT fk_applications_student FOREIGN KEY (student_id)
        REFERENCES students(student_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_applications_opportunity FOREIGN KEY (opportunity_id)
        REFERENCES opportunities(opportunity_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_applications_resume_owner FOREIGN KEY (resume_id, student_id)
        REFERENCES resumes(resume_id, student_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    INDEX idx_applications_opportunity_status (opportunity_id, status),
    INDEX idx_applications_student_status (student_id, status)
) ENGINE=InnoDB;

CREATE TABLE application_status_history (
    history_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    application_id BIGINT UNSIGNED NOT NULL,
    old_status ENUM(
        'APPLIED', 'UNDER_REVIEW', 'SHORTLISTED',
        'REJECTED', 'SELECTED', 'WITHDRAWN'
    ) NULL,
    new_status ENUM(
        'APPLIED', 'UNDER_REVIEW', 'SHORTLISTED',
        'REJECTED', 'SELECTED', 'WITHDRAWN'
    ) NOT NULL,
    changed_by BIGINT UNSIGNED NULL,
    changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    remarks VARCHAR(500) NULL,
    CONSTRAINT fk_status_history_application FOREIGN KEY (application_id)
        REFERENCES applications(application_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_status_history_user FOREIGN KEY (changed_by)
        REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL,
    INDEX idx_status_history_application_date (application_id, changed_at)
) ENGINE=InnoDB;

CREATE TABLE interviews (
    interview_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    application_id BIGINT UNSIGNED NOT NULL,
    round_number SMALLINT UNSIGNED NOT NULL,
    interview_datetime DATETIME NOT NULL,
    interview_mode ENUM('ONLINE', 'OFFLINE') NOT NULL,
    interview_location VARCHAR(200) NULL,
    result ENUM('PENDING', 'PASSED', 'FAILED') NOT NULL DEFAULT 'PENDING',
    feedback TEXT NULL,
    created_by BIGINT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_interview_application_round UNIQUE (application_id, round_number),
    CONSTRAINT chk_interview_round CHECK (round_number >= 1),
    CONSTRAINT fk_interviews_application FOREIGN KEY (application_id)
        REFERENCES applications(application_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_interviews_creator FOREIGN KEY (created_by)
        REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE offers (
    offer_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    application_id BIGINT UNSIGNED NOT NULL,
    offer_date DATE NOT NULL,
    compensation DECIMAL(12,2) NOT NULL,
    compensation_period ENUM('MONTHLY', 'ANNUAL', 'STIPEND') NOT NULL,
    joining_date DATE NULL,
    offer_status ENUM('PENDING', 'ACCEPTED', 'DECLINED', 'EXPIRED') NOT NULL DEFAULT 'PENDING',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_offer_application UNIQUE (application_id),
    CONSTRAINT chk_offer_compensation CHECK (compensation >= 0),
    CONSTRAINT fk_offers_application FOREIGN KEY (application_id)
        REFERENCES applications(application_id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- One current resume per student is enforced by uq_one_current_resume.
-- The upload transaction must set the old row's is_current = FALSE BEFORE
-- inserting the new current row (see the changes document for the sequence).
-- The composite FK on applications ensures that a selected resume belongs
-- to the same student who submitted the application.

-- Audit user: the Flask app must run SET @app_user_id = <users.user_id> on the
-- SAME connection before any INSERT/UPDATE on applications, and SET @app_user_id = NULL
-- in a finally block afterwards. If it is NULL, changed_by is stored as NULL.

DELIMITER $$

-- Application submission checks that belong in the database:
--   * the opportunity must exist, be PUBLISHED and not past its deadline
--   * a new application must start as APPLIED (no inserting directly as SELECTED)
-- CGPA, graduation year, department and required-skill eligibility are checked by
-- Flask using vw_student_opportunity_match inside the same transaction.
CREATE TRIGGER trg_application_before_insert
BEFORE INSERT ON applications
FOR EACH ROW
BEGIN
    DECLARE v_opportunity_status VARCHAR(20);
    DECLARE v_deadline DATE;

    SELECT status, application_deadline
      INTO v_opportunity_status, v_deadline
      FROM opportunities
     WHERE opportunity_id = NEW.opportunity_id;

    IF v_opportunity_status IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Opportunity does not exist';
    END IF;

    IF v_opportunity_status <> 'PUBLISHED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Applications are only allowed for published opportunities';
    END IF;

    IF v_deadline < CURRENT_DATE() THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The application deadline for this opportunity has passed';
    END IF;

    IF NEW.status <> 'APPLIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A new application must start with status APPLIED';
    END IF;
END$$

CREATE TRIGGER trg_application_after_insert
AFTER INSERT ON applications
FOR EACH ROW
BEGIN
    INSERT INTO application_status_history
        (application_id, old_status, new_status, changed_by, remarks)
    VALUES
        (NEW.application_id, NULL, NEW.status, @app_user_id, 'Application submitted');
END$$

-- Allowed status transitions (forward only):
--   APPLIED      -> UNDER_REVIEW, REJECTED, WITHDRAWN
--   UNDER_REVIEW -> SHORTLISTED, REJECTED, WITHDRAWN
--   SHORTLISTED  -> SELECTED, REJECTED, WITHDRAWN
--   SELECTED     -> REJECTED, WITHDRAWN   (only while no offer row exists)
--   REJECTED, WITHDRAWN are terminal.
CREATE TRIGGER trg_application_before_status_update
BEFORE UPDATE ON applications
FOR EACH ROW
BEGIN
    IF NEW.status <> OLD.status THEN
        IF OLD.status IN ('REJECTED', 'WITHDRAWN') THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'REJECTED and WITHDRAWN applications cannot change status';
        END IF;

        IF OLD.status = 'SELECTED'
           AND EXISTS (SELECT 1 FROM offers WHERE application_id = OLD.application_id) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Status cannot change away from SELECTED once an offer exists';
        END IF;

        IF NOT (
               (OLD.status = 'APPLIED'      AND NEW.status IN ('UNDER_REVIEW', 'REJECTED', 'WITHDRAWN'))
            OR (OLD.status = 'UNDER_REVIEW' AND NEW.status IN ('SHORTLISTED', 'REJECTED', 'WITHDRAWN'))
            OR (OLD.status = 'SHORTLISTED'  AND NEW.status IN ('SELECTED', 'REJECTED', 'WITHDRAWN'))
            OR (OLD.status = 'SELECTED'     AND NEW.status IN ('REJECTED', 'WITHDRAWN'))
        ) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Invalid application status transition';
        END IF;
    END IF;
END$$

CREATE TRIGGER trg_application_after_status_update
AFTER UPDATE ON applications
FOR EACH ROW
BEGIN
    IF OLD.status <> NEW.status THEN
        INSERT INTO application_status_history
            (application_id, old_status, new_status, changed_by, remarks)
        VALUES
            (NEW.application_id, OLD.status, NEW.status, @app_user_id, 'Status updated');
    END IF;
END$$

CREATE TRIGGER trg_offer_before_insert
BEFORE INSERT ON offers
FOR EACH ROW
BEGIN
    DECLARE current_application_status VARCHAR(30);

    SELECT status
      INTO current_application_status
      FROM applications
     WHERE application_id = NEW.application_id;

    IF current_application_status IS NULL
       OR current_application_status <> 'SELECTED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'An offer can only be created for a selected application';
    END IF;
END$$

-- Rejected skills are not suggested again: if the same student already rejected
-- this skill on ANY of their resumes, a new DETECTED row is stored as REJECTED.
-- To let a student "un-reject" a skill, the app must change that student's old
-- REJECTED rows for the skill back to DETECTED.
CREATE TRIGGER trg_resume_skill_before_insert
BEFORE INSERT ON resume_skills
FOR EACH ROW
BEGIN
    IF NEW.review_status = 'DETECTED'
       AND EXISTS (
            SELECT 1
              FROM resume_skills rs
              JOIN resumes r_old ON r_old.resume_id = rs.resume_id
              JOIN resumes r_new ON r_new.resume_id = NEW.resume_id
                                AND r_new.student_id = r_old.student_id
             WHERE rs.skill_id = NEW.skill_id
               AND rs.review_status = 'REJECTED'
       ) THEN
        SET NEW.review_status = 'REJECTED';
    END IF;
END$$

DELIMITER ;

-- Matching view:
-- Eligibility is separate from recommendation score.
-- Mandatory skills are hard requirements.
-- Skill score is weighted using opportunity_skills.weight.
-- Department restrictions are open to all departments when no rows exist
-- for that opportunity in opportunity_departments.
-- Only student_skills (confirmed skills) are used; resume_skills never affects matching.
CREATE OR REPLACE VIEW vw_student_opportunity_match AS
WITH published_pairs AS (
    SELECT
        s.student_id,
        o.opportunity_id,
        s.cgpa,
        s.graduation_year,
        s.department_id,
        o.minimum_cgpa,
        o.minimum_graduation_year,
        o.maximum_graduation_year
    FROM students s
    CROSS JOIN opportunities o
    WHERE o.status = 'PUBLISHED'
      AND o.application_deadline >= CURRENT_DATE()
),
skill_summary AS (
    SELECT
        p.student_id,
        p.opportunity_id,
        COUNT(os.skill_id) AS total_opportunity_skills,
        COALESCE(SUM(os.weight), 0) AS total_skill_weight,
        COALESCE(SUM(
            CASE WHEN ss.skill_id IS NOT NULL THEN 1 ELSE 0 END
        ), 0) AS matched_skill_count,
        COALESCE(SUM(
            CASE
                WHEN os.skill_type = 'REQUIRED' AND ss.skill_id IS NULL THEN 1
                ELSE 0
            END
        ), 0) AS missing_required_skill_count,
        COALESCE(SUM(
            CASE WHEN ss.skill_id IS NOT NULL THEN os.weight ELSE 0 END
        ), 0) AS matched_skill_weight
    FROM published_pairs p
    LEFT JOIN opportunity_skills os
        ON os.opportunity_id = p.opportunity_id
    LEFT JOIN student_skills ss
        ON ss.student_id = p.student_id
       AND ss.skill_id = os.skill_id
    GROUP BY p.student_id, p.opportunity_id
),
department_check AS (
    SELECT
        p.student_id,
        p.opportunity_id,
        CASE
            WHEN NOT EXISTS (
                SELECT 1
                FROM opportunity_departments od
                WHERE od.opportunity_id = p.opportunity_id
            ) THEN 1
            WHEN EXISTS (
                SELECT 1
                FROM opportunity_departments od
                WHERE od.opportunity_id = p.opportunity_id
                  AND od.department_id = p.department_id
            ) THEN 1
            ELSE 0
        END AS department_eligible
    FROM published_pairs p
)
SELECT
    p.student_id,
    p.opportunity_id,
    CASE WHEN p.cgpa >= p.minimum_cgpa THEN 1 ELSE 0 END AS cgpa_eligible,
    CASE
        WHEN (p.minimum_graduation_year IS NULL OR p.graduation_year >= p.minimum_graduation_year)
         AND (p.maximum_graduation_year IS NULL OR p.graduation_year <= p.maximum_graduation_year)
        THEN 1 ELSE 0
    END AS graduation_year_eligible,
    d.department_eligible,
    ss.total_opportunity_skills,
    ss.matched_skill_count,
    ss.missing_required_skill_count,
    CASE
        WHEN ss.total_skill_weight > 0
        THEN ROUND(100.0 * ss.matched_skill_weight / ss.total_skill_weight, 2)
        ELSE NULL
    END AS weighted_skill_match_pct,
    CASE
        WHEN p.cgpa >= p.minimum_cgpa
         AND (
             (p.minimum_graduation_year IS NULL OR p.graduation_year >= p.minimum_graduation_year)
             AND (p.maximum_graduation_year IS NULL OR p.graduation_year <= p.maximum_graduation_year)
         )
         AND d.department_eligible = 1
         AND ss.missing_required_skill_count = 0
        THEN 1 ELSE 0
    END AS is_eligible
FROM published_pairs p
JOIN skill_summary ss
  ON ss.student_id = p.student_id
 AND ss.opportunity_id = p.opportunity_id
JOIN department_check d
  ON d.student_id = p.student_id
 AND d.opportunity_id = p.opportunity_id;

-- Useful validation queries:
-- SELECT * FROM vw_student_opportunity_match WHERE student_id = 1 ORDER BY is_eligible DESC, weighted_skill_match_pct DESC;
-- SELECT * FROM vw_student_opportunity_match WHERE student_id = 1 AND is_eligible = 1;
-- SELECT * FROM resume_skills WHERE resume_id = 1 AND review_status = 'DETECTED';
-- SELECT * FROM student_skills WHERE student_id = 1;
SHOW DATABASES;
USE campus_internship_db;

SHOW TRIGGERS;
SHOW TABLES;