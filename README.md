# SpendWise - AI Financial Co-Pilot

SpendWise tracks income, expenses, budgets, savings goals and shared bills in Indian rupees. Accounts and financial records use Supabase.

## Run the app

From the project directory on Windows with Python 3.12:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open [SpendWise](http://localhost:8501) and choose **Create an account** or **Sign in**.

## Configure Supabase

Apply [supabase_schema.sql](supabase_schema.sql) to the project in the Supabase SQL Editor. Configure `SUPABASE_URL` and the publishable or anon key as `SUPABASE_KEY` in the environment, `key.env`, or Streamlit secrets. When email confirmation is enabled, confirm signup before signing in. Include `{{ .Token }}` in the Supabase Reset Password email template for code-based recovery.

## Copilot

Copilot can summarize recorded activity without an AI key. For Gemini, configure `GEMINI_API_KEY` or enter a key for the current signed-in session in Settings. A live question sends the question, financial totals, spending categories and goal summaries to Gemini.

## Smoke check

Run `python tests/smoke_app.py` with the project environment active to test the interface with a simulated Supabase service
