# Campus Internship & Skill Matching System

## Project Overview

A database-driven web application developed as part of the MCA Database Management System (DBMS) course at Thapar Institute of Engineering & Technology, Patiala.

The system helps students find suitable internship opportunities based on their academic eligibility, technical skills and resume content. It also provides an administrative portal to manage the campus recruitment process.

## Key Features

- Student registration and authentication
- Student and administrator dashboards
- PDF and DOCX resume processing
- Automatic skill detection and confirmation
- Academic eligibility checking
- Weighted skill matching
- TF-IDF and cosine similarity-based recommendations
- Internship application and status tracking
- Interview and offer management

## Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript, Bootstrap |
| Backend | Python, Flask, Jinja2 |
| Database | MySQL |
| Recommendation | Scikit-learn, TF-IDF, Cosine Similarity |
| Resume Processing | pypdf, python-docx |
| Development Tools | VS Code, MySQL Workbench, Git |

## Database Design

The relational database consists of:

- 15 interconnected tables
- 6 database triggers
- 1 SQL matching view
- Primary, foreign and composite keys
- Integrity constraints and indexes
- Transaction management
- Normalization principles up to 3NF

## Recommendation System

Internship opportunities are ranked using three criteria:

1. Academic and skill eligibility
2. Weighted skill matching percentage
3. TF-IDF and cosine similarity

Text similarity is used as an additional ranking criterion, not as a prediction of hiring probability.

## Project Structure

- `backend/` — Flask application, frontend templates and recommendation logic
- `database/` — MySQL schema and sample data
- `RUN_PROJECT_WINDOWS.bat` — Windows startup script
- `TFIDF_DEMO_GUIDE.md` — Recommendation feature guide

## Project Team

- Simranjeet Singh
- Taruni Batra

**Course:** Database Management System (DBMS)  
**Programme:** Master of Computer Applications (MCA)  
**Institute:** Thapar Institute of Engineering & Technology, Patiala  
**Academic Session:** 2026–2027
