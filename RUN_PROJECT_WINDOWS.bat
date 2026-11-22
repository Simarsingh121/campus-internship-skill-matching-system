@echo off
title Campus Internship System
cd /d "%~dp0backend"
if not exist venv\Scripts\python.exe (
  echo Creating virtual environment...
  python -m venv venv
)
call venv\Scripts\activate
echo Installing requirements (first run takes a minute)...
pip install -r requirements.txt
echo.
echo Running tests...
python -m unittest test_skill_extractor test_recommendation_model test_dashboard_similarity
echo.
echo Starting app at http://127.0.0.1:5000  (Ctrl+C to stop)
python app.py
pause
