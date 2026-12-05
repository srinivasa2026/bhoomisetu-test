# BhoomiSetu
Karnataka land & property marketplace. FastAPI + SQLite + Jinja2, no JS framework.

## Run (Windows PowerShell)
    py -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    Copy-Item .env.example .env      # then edit .env (admin password, phone, email)
    uvicorn app:app --reload
Open http://127.0.0.1:8000  ·  Admin: http://127.0.0.1:8000/admin
