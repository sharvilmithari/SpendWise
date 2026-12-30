from currency import fmt
import datetime
import random
import re
import httpx
from postgrest.exceptions import APIError
from html import escape
from pathlib import Path

from charts import breakdown, spending_trend
import pandas as pd
import streamlit as st

from database import config_value, get_supabase_client, hard_reset_user_data
from landing import BRAND, apply_styles, show_landing_page

favicon_path = Path(__file__).with_name("favicon.png")
st.set_page_config(
    page_title="SpendWise India",
    page_icon=str(favicon_path) if favicon_path.exists() else "SW",
    layout="wide",
    initial_sidebar_state="auto",
)

# ─────────────────────────────────────────────
#  CONFIGURATION & CONSTANTS
# ─────────────────────────────────────────────

EXPENSE_CATEGORIES = [
    "Food & Dining",
    "Groceries",
    "Travel & Transport",
    "Bills & Utilities",
    "Rent & Housing",
    "Shopping & Apparel",
    "Recharge & Subscriptions",
    "Entertainment & Leisure",
    "Healthcare & Medical",
    "Education & Courses",
    "Personal Care & Grooming",
    "Investments & Savings",
    "Debt & Loan EMI",
    "Gifts & Donations",
    "Insurance",
    "Other Expense",
]

INCOME_CATEGORIES = [
    "Salary",
    "Stipend",
    "Allowance",
    "Freelance / Side Gig",
    "Part-time Job",
    "Investments & Returns",
    "Gift & Cash",
    "Other Income",
]

CHART_COLORS = [
    "#FF6B6B", "#4ECDC4", "#45B7D1", "#96CEB4",
    "#FFEAA7", "#DDA0DD", "#98D8C8", "#F7DC6F",
    "#BB8FCE", "#F87171", "#6EE7B7", "#818CF8",
    "#FBBF24", "#34D399", "#C084FC", "#38BDF8"
]


# ─────────────────────────────────────────────
#  AUTH — Supabase Auth + profiles table
#
#  profiles table schema:
#    id          uuid primary key references auth.users(id)
#    username    text
#    created_at  timestamptz default now()
#
#  transactions table:
#    user_id     uuid (not username)
#
#  settings table:
#    user_id     uuid (not username)
# ─────────────────────────────────────────────

def signup(email: str, username: str, password: str) -> tuple:
    """
    Create a Supabase Auth user and insert profile row.
    Returns (True, "") on success or (False, error_message) on failure.
    """
    email, username = email.strip(), username.strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not username:
        return False, "Enter a valid email address and display name."
    try:
        supabase = get_supabase_client()
        res = supabase.auth.sign_up({"email": email, "password": password, "options": {"data": {"username": username}}})
        if res.user is None:
            return False, "Signup failed. Please try again."
        return True, ""
    except Exception as e:
        err = str(e)
        err_lower = err.lower()
        if "already registered" in err_lower or "already been registered" in err_lower:
            return False, "An account with this email already exists."
        if "name or service not known" in err_lower or "getaddrinfo failed" in err_lower or "connect" in err_lower or "temporary failure" in err_lower:
            return False, "Failed to connect to the Supabase database. Please check if your SUPABASE_URL in key.env is correct/active, and that your internet connection is active."
        return False, err


def login(email: str, password: str) -> tuple:
    """
    Sign in via Supabase Auth.
    Stores user_uuid, user_email, and username in session_state.
    Returns (True, "") on success, or (False, error_message) on failure.
    """
    try:
        supabase = get_supabase_client()
        res = supabase.auth.sign_in_with_password({"email": email, "password": password})
        if res.user is None:
            return False, "Login failed. Please try again."
        profile = supabase.table("profiles").select("username").eq("id", res.user.id).limit(1).execute()
        meta = res.user.user_metadata or {}
        name = profile.data[0]["username"] if profile.data else meta.get("username")
        st.session_state.update(
            user_uuid=res.user.id,
            user_email=res.user.email,
            user=name or res.user.email,
            review_prompt_done=bool(meta.get("review_submitted", False)),
        )
        return True, ""
    except Exception as e:
        err = str(e)
        err_lower = err.lower()
        if "name or service not known" in err_lower or "getaddrinfo failed" in err_lower or "connect" in err_lower or "temporary failure" in err_lower:
            return False, "Failed to connect to the Supabase database. Please check if your SUPABASE_URL in key.env is correct/active, and that your internet connection is active."
        return False, err


def request_password_reset(email: str) -> tuple:
    """Send a password reset email via Supabase Auth."""
    try:
        supabase = get_supabase_client()
        supabase.auth.reset_password_email(email)
        return True, ""
    except Exception as e:
        err = str(e)
        err_lower = err.lower()
        if "name or service not known" in err_lower or "getaddrinfo failed" in err_lower or "connect" in err_lower or "temporary failure" in err_lower:
            return False, "Failed to connect to the Supabase database. Please check if your SUPABASE_URL in key.env is correct/active, and that your internet connection is active."
        return False, err


# ─────────────────────────────────────────────
#  DATA LAYER — Supabase transactions table
# ─────────────────────────────────────────────

def load_user_data() -> pd.DataFrame:
    """Load all transactions for the logged-in user (cached per session until mutated)."""

    uid = st.session_state.user_uuid
    if st.session_state.get("_cache_uid") == uid and "_cache_transactions" in st.session_state:
        return st.session_state["_cache_transactions"].copy()
    client = get_supabase_client()
    rows = []
    while True:
        batch = (client.table("transactions").select("*").eq("user_id", uid)
                 .order("id").range(len(rows), len(rows) + 499).execute().data)
        if not batch:
            break
        rows.extend(batch)
    df = pd.DataFrame(rows, columns=["id", "type", "amount", "category", "date", "notes"])
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df = df.dropna(subset=["date", "amount"])
    st.session_state["_cache_uid"] = uid
    st.session_state["_cache_transactions"] = df
    return df.copy()


def save_transaction(t_type, amount, category, date, notes):
    uid = st.session_state.user_uuid
    client = get_supabase_client()
    client.table("transactions").insert({
        "user_id": uid, "type": t_type, "amount": amount, "category": category,
        "date": str(date), "notes": notes
    }).execute()
    st.session_state.pop("_cache_transactions", None)


def delete_transaction_db(row_id):
    uid = st.session_state.user_uuid
    client = get_supabase_client()
    client.table("transactions").delete().eq("user_id", uid).eq("id", row_id).execute()
    st.session_state.pop("_cache_transactions", None)


def load_settings(username):
    defaults = {"monthly_budget": 0.0, "daily_limit": 0.0}
    uid = st.session_state.user_uuid
    if st.session_state.get("_cache_uid") == uid and "_cache_settings" in st.session_state:
        return st.session_state["_cache_settings"].copy()
    client = get_supabase_client()
    rows = client.table("settings").select("monthly_budget,daily_limit").eq("user_id", uid).execute().data
    result = rows[0] if rows else defaults
    st.session_state["_cache_uid"] = uid
    st.session_state["_cache_settings"] = result
    return result.copy()


def save_settings(username, settings):
    uid = st.session_state.user_uuid
    client = get_supabase_client()
    existing = client.table("settings").select("user_id").eq("user_id", uid).limit(1).execute().data
    if existing:
        client.table("settings").update(settings).eq("user_id", uid).execute()
    else:
        client.table("settings").insert({"user_id": uid, **settings}).execute()
    st.session_state["_cache_uid"] = uid
    st.session_state["_cache_settings"] = settings.copy()


# ─────────────────────────────────────────────
#  CUSTOM CSS — Professional Dark Theme
# ─────────────────────────────────────────────

def get_summary(df: pd.DataFrame) -> dict:
    total_income  = df[df["type"] == "Income"]["amount"].sum()
    total_expense = df[df["type"] == "Expense"]["amount"].sum()
    return {"income": total_income, "expense": total_expense, "balance": total_income - total_expense}


def get_today_expense(df: pd.DataFrame) -> float:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    today = pd.Timestamp.now().normalize()
    mask = (df["type"] == "Expense") & (df["date"].dt.normalize() == today)
    return df[mask]["amount"].sum()


def get_this_month_expense(df: pd.DataFrame) -> float:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    now = pd.Timestamp.now()
    mask = (df["type"] == "Expense") & (df["date"].dt.year == now.year) & (df["date"].dt.month == now.month)
    return df[mask]["amount"].sum()


CARD_ICONS = {
    "card-income": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#34d399" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4h12M7 8h12M10 4c7 0 7 8 0 8H7l9 9"/></svg>',
    "card-expense": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#f87171" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
    "card-balance": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#818cf8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/></svg>',
    "card-budget": '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fbbf24" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>'
}

def render_metric_card(label, value, card_class, value_class, sub=""):
    icon = CARD_ICONS.get(card_class, '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>')
    sub_html = f'<div class="metric-sub">{sub}</div>' if sub else ""
    st.markdown(f"""
    <div class="metric-card {card_class}">
        <span class="metric-card-icon">{icon}</span>
        <div class="metric-label">{label}</div>
        <div class="metric-value {value_class}">{value}</div>
        {sub_html}
    </div>
    """, unsafe_allow_html=True)

def render_banner(message, level="warn"):
    st.markdown(f'<div class="banner banner-{level}">{message}</div>', unsafe_allow_html=True)

def render_section_header(title):
    st.markdown(f'<div class="section-header">{title}</div>', unsafe_allow_html=True)


# ─────────────────────────────────────────────
#  PAGE: DASHBOARD
# ─────────────────────────────────────────────

def navigate_to(page):
    st.session_state.destination = page


def page_dashboard(df: pd.DataFrame, settings: dict):
    from ai_copilot import calculate_health_score, generate_automated_insights, get_predictions
    from database import get_goals, get_groups
    from split_bills import calculate_group_balances
    
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])

    user_uuid = st.session_state.get("user_uuid")
    username = st.session_state.get("user")

    summary = get_summary(df)
    today = datetime.date.today()
    st.html(f"""
<section class="account-landscape">
<small>{today:%B %Y}</small>
<h1>Net balance</h1>
<button class="privacy" type="button" aria-pressed="false">Hide balance</button>
<strong>{fmt(summary["balance"])}</strong>
<span>All income less expenses since your first entry</span>
</section>""")
    month_expense = get_this_month_expense(df)
    today_expense = get_today_expense(df)
    
    # Load AI insights and values
    goals = get_goals(user_uuid)
    health_info = calculate_health_score(df, settings)
    insights = generate_automated_insights(df, settings, goals)
    predictions = get_predictions(df, settings)

    # 1. Row 1: KPI Metric Cards
    c1, c2, c3 = st.columns(3)
    with c1:
        render_metric_card("Total Income", fmt(summary["income"]), "card-income", "income", "All time")
    with c2:
        render_metric_card("Total Expenses", fmt(summary["expense"]), "card-expense", "expense", "All time")
    with c3:
        budget = settings["monthly_budget"]
        remaining = budget - month_expense if budget > 0 else 0
        if not budget:
            sub = "Set a spending limit in Settings"
        else:
            sub = fmt(abs(remaining)) + (" left" if remaining >= 0 else " over budget")
        render_metric_card("Monthly Budget", fmt(budget), "card-budget", "budget", sub)

    with st.container(key="quick_actions", horizontal=True):
        st.button("Add transaction", icon=":material/add:", type="primary",
                  on_click=navigate_to, args=("Expense Tracker",))
        st.button("View history", icon=":material/receipt_long:", on_click=navigate_to, args=("History",))
        if not budget:
            st.button("Set budget", icon=":material/tune:", on_click=navigate_to, args=("Settings",))

    if budget > 0:
        st.progress(float(min(1, max(0, month_expense / budget))),
                    text=f"{today:%B} budget · {fmt(month_expense)} of {fmt(budget)} spent")

    # 2. Alerts, warnings, and predicted spending banner
    if predictions["warning"]:
        render_banner(predictions["warning"], "warn")

    budget = settings["monthly_budget"]
    if budget > 0:
        pct = (month_expense / budget) * 100
        if month_expense > budget:
            render_banner(f"Budget exceeded! You've spent {fmt(month_expense)} of your {fmt(budget)} budget this month ({pct:.0f}%).", "danger")
        elif pct >= 80:
            render_banner(f"Heads up! You've used {pct:.0f}% of your monthly budget. Only {fmt(budget - month_expense)} remaining.", "warn")

    daily_limit = settings.get("daily_limit", 0)
    if daily_limit > 0 and today_expense > daily_limit:
        render_banner(f"Daily limit breached! Today's spending: {fmt(today_expense)} (limit: {fmt(daily_limit)}).", "danger")

    expenses = df.loc[df["type"] == "Expense"]
    if not expenses.empty:
        render_section_header("Monthly spending")
        monthly = expenses.groupby(expenses["date"].dt.to_period("M"))["amount"].sum().tail(6)
        st.html(spending_trend(monthly))

    # 3. Row 2: Financial Health & AI Insights (Glassmorphism layout)
    col_health, col_insights = st.columns([1, 2])
    
    with col_health:
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>Health Score')
        st.markdown(f"""
        <div class="metric-card card-balance health-score-card">
            <div class="health-score-number">
                {health_info['score']}<span>/100</span>
            </div>
            <div class="health-score-status">{health_info['status']}</div>
            <div class="health-score-desc">
                Calculated on savings rate, consistency, and budget usage.
            </div>
        </div>
        """, unsafe_allow_html=True)
        
    with col_insights:
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>Copilot Insights')
        insight_html = ""
        for ins in insights:
            cls = ""
            ins_lower = ins.lower()
            if any(kw in ins_lower for kw in ["increased", "warning", "exceed", "budget", "entertainment", "shopping"]):
                cls = "warn"
            elif any(kw in ins_lower for kw in ["dropped", "saved", "good work", "excellent", "close to achieving"]):
                cls = "good"
                
            insight_html += f"""
            <div class="copilot-insight {cls}">
                {escape(ins)}
            </div>
            """
        st.markdown(insight_html, unsafe_allow_html=True)

    # 4. Row 3: Month at Glance, Goals Progress, and Split Bills summaries
    col_goals, col_splits = st.columns([1, 1])
    
    with col_goals:
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg>Goal Progress')
        if not goals:
            st.button("Create a savings goal", on_click=navigate_to, args=("Smart Goals",))
        else:
            for goal in goals[:3]:
                target = goal["target_amount"]
                current = goal["current_amount"]
                pct = min(100.0, (current / target) * 100 if target > 0 else 100.0)
                st.markdown(f"**{goal['name']}** - {fmt(current)} of {fmt(target)} ({pct:.0f}%)")
                st.progress(pct / 100.0)
                
    with col_splits:
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>Split Bills Standings')
        groups = get_groups(user_uuid, username)
        if not groups:
            st.button("Create a group", on_click=navigate_to, args=("Split Bills",))
        else:
            summary_found = False
            for group in groups:
                balances, simplified = calculate_group_balances(group["id"])
                user_bal = round(balances.get(group["member_name"], 0.0), 2)
                if user_bal != 0:
                    summary_found = True
                    color_bal = "color:#34d399;" if user_bal > 0 else "color:#f87171;"
                    sign = "+" if user_bal > 0 else ""
                    st.markdown(f"**{escape(group['name'])}**: <span style='font-family:monospace; {color_bal} font-weight:700;'>{sign}{fmt(user_bal)}</span>", unsafe_allow_html=True)
            if not summary_found and groups:
                st.success("You are completely settled up in all your groups!")

    # 5. Row 4: Recent Transactions
    render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>Recent Transactions')
    if df.empty:
        st.info("Your latest transactions will appear here after your first entry.")
    else:
        recent = df.sort_values("date", ascending=False).head(5).copy()
        recent["date"] = recent["date"].dt.strftime("%d %b %Y")
        recent["amount"] = recent["amount"].apply(fmt)
        recent = recent[["date", "type", "category", "amount", "notes"]].rename(
            columns={"date": "Date", "type": "Type", "category": "Category", "amount": "Amount", "notes": "Notes"}
        )
        st.dataframe(recent, width="stretch", hide_index=True)



# ─────────────────────────────────────────────
#  PAGE: ADD TRANSACTION
# ─────────────────────────────────────────────

def page_add_transaction(df: pd.DataFrame, settings: dict):
    st.markdown('<div class="page-title">Add Transaction</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-subtitle">Record a new income or expense entry</div>', unsafe_allow_html=True)

    if notice := st.session_state.pop("transaction_notice", None):
        st.toast(notice, icon=":material/check_circle:")

    if warning := st.session_state.pop("transaction_warning", None):
        st.warning(warning)

    if "txn_type_radio" not in st.session_state:
        st.session_state["txn_type_radio"] = "Expense"
    t_type = st.session_state["txn_type_radio"]

    _c1, _c2 = st.columns(2)
    with _c1:
        if st.button("Expense", key="_exp_btn", type="primary" if t_type == "Expense" else "secondary", width="stretch"):
            st.session_state["txn_type_radio"] = "Expense"
            st.rerun()
    with _c2:
        if st.button("Income", key="_inc_btn", type="primary" if t_type == "Income" else "secondary", width="stretch"):
            st.session_state["txn_type_radio"] = "Income"
            st.rerun()

    t_type = st.session_state["txn_type_radio"]

    if "prev_type" not in st.session_state:
        st.session_state.prev_type = t_type
    if st.session_state.prev_type != t_type:
        st.session_state.pop("exp_cat", None)
        st.session_state.pop("inc_cat", None)
        st.session_state.prev_type = t_type

    with st.form("add_txn_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            if t_type == "Expense":
                category = st.selectbox("Category", EXPENSE_CATEGORIES, key="exp_cat")
            else:
                category = st.selectbox("Category", INCOME_CATEGORIES, key="inc_cat")
            amount = st.number_input("Amount (₹)", min_value=0.0, step=10.0, format="%.2f")
        with col2:
            date = st.date_input("Date", value=datetime.date.today())
            notes = st.text_area("Notes (optional)", placeholder="e.g. Lunch at canteen...", height=120)

        submitted = st.form_submit_button("Save Transaction", width="stretch")

        if submitted:
            if amount <= 0:
                st.error("Please enter a valid amount greater than ₹0.")
            else:
                daily_limit = settings.get("daily_limit", 0)
                if t_type == "Expense" and daily_limit > 0 and date == datetime.date.today():
                    today_total = get_today_expense(df) + amount
                    if today_total > daily_limit:
                        st.session_state.transaction_warning = f"Today’s spending is {fmt(today_total)}, above your {fmt(daily_limit)} daily limit."

                save_transaction(t_type, amount, category, date, notes)
                st.session_state.transaction_notice = f"{t_type} of {fmt(amount)} added successfully!"
                st.rerun()

    if settings["monthly_budget"] > 0:
        month_expense = get_this_month_expense(df)
        remaining = settings["monthly_budget"] - month_expense
        st.markdown("<br>", unsafe_allow_html=True)
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>Budget Reminder')
        pct = (month_expense / settings["monthly_budget"]) * 100
        st.progress(min(pct / 100, 1.0))
        st.caption(f"Spent {fmt(month_expense)} of {fmt(settings['monthly_budget'])} ({pct:.1f}%) — {fmt(max(remaining, 0))} remaining this month")


# ─────────────────────────────────────────────
#  PAGE: TRANSACTION HISTORY (Bank Statement)
# ─────────────────────────────────────────────

def page_history(df: pd.DataFrame):
    import calendar

    st.markdown('<div class="page-title">Transaction History</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-subtitle">Review your monthly balance or export a filtered statement.</div>', unsafe_allow_html=True)

    user_uuid = st.session_state.get("user_uuid")
    all_data = df  # Full data for delete operations

    if df.empty:
        st.info("No transactions recorded yet. Start by adding one!")
        return

    # ── Month selector ──
    periods = sorted(df["date"].dt.to_period("M").unique(), reverse=True)
    available_months = [(period.year, period.month) for period in periods]

    if not available_months:
        st.info("No transaction history found.")
        return

    # Build labels for dropdown
    now = datetime.datetime.now()
    month_labels = []
    for y, m in available_months:
        label = f"{calendar.month_name[m]} {y}"
        if y == now.year and m == now.month:
            label += " (Current)"
        month_labels.append(label)

    render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>Select Month')

    selected_label = st.selectbox("Statement Period", month_labels, label_visibility="collapsed")
    selected_idx = month_labels.index(selected_label)
    sel_year, sel_month = available_months[selected_idx]

    # ── Monthly summary ──
    start_dt = pd.Timestamp(year=sel_year, month=sel_month, day=1)
    prev_df = df[df["date"] < start_dt]
    opening = prev_df[prev_df["type"] == "Income"]["amount"].sum() - prev_df[prev_df["type"] == "Expense"]["amount"].sum()

    curr_mask = (df["date"].dt.year == sel_year) & (df["date"].dt.month == sel_month)
    curr_df = df[curr_mask]
    tot_inc = curr_df[curr_df["type"] == "Income"]["amount"].sum()
    tot_exp = curr_df[curr_df["type"] == "Expense"]["amount"].sum()
    net = tot_inc - tot_exp
    summary = {
        "opening_balance": opening,
        "total_income": tot_inc,
        "total_expense": tot_exp,
        "net_change": net,
        "closing_balance": opening + net,
    }

    month_name_full = f"{calendar.month_name[sel_month]} {sel_year}"
    _, last_day = calendar.monthrange(sel_year, sel_month)
    period_str = f"01 {calendar.month_abbr[sel_month]} {sel_year} — {last_day} {calendar.month_abbr[sel_month]} {sel_year}"

    # Comparison with previous month
    prev_month = sel_month - 1 if sel_month > 1 else 12
    prev_year = sel_year if sel_month > 1 else sel_year - 1
    prev_mask = (df["date"].dt.year == prev_year) & (df["date"].dt.month == prev_month)
    prev_exp = df[prev_mask & (df["type"] == "Expense")]["amount"].sum()
    prev_summary = {"total_expense": prev_exp}

    net_class = "net-positive" if summary["net_change"] >= 0 else "net-negative"
    closing_cls = "closing" if summary["closing_balance"] >= 0 else "debit"

    # Spending comparison
    if prev_summary.get("total_expense", 0) > 0:
        pct_change = ((summary["total_expense"] - prev_summary["total_expense"]) / prev_summary["total_expense"]) * 100
        if pct_change > 1:
            comp_html = f'<div class="statement-comparison up"><svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="18 15 12 9 6 15"/></svg>Spending up {abs(pct_change):.0f}% vs {calendar.month_abbr[prev_month]} {prev_year}</div>'
        elif pct_change < -1:
            comp_html = f'<div class="statement-comparison down"><svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="6 9 12 15 18 9"/></svg>Spending down {abs(pct_change):.0f}% vs {calendar.month_abbr[prev_month]} {prev_year}</div>'
        else:
            comp_html = f'<div class="statement-comparison neutral">≈ Similar spending as {calendar.month_abbr[prev_month]} {prev_year}</div>'
    else:
        comp_html = ""

    # Statement header card
    st.markdown(f"""
    <div class="statement-header">
        <div class="statement-header-title">Account Statement — {month_name_full}</div>
        <div class="statement-header-period">{period_str}</div>
        <div class="statement-summary-grid">
            <div class="statement-summary-item">
                <div class="statement-summary-label">Opening Balance</div>
                <div class="statement-summary-value opening">{fmt(summary['opening_balance'])}</div>
            </div>
            <div class="statement-summary-item">
                <div class="statement-summary-label">Total Credits</div>
                <div class="statement-summary-value credit">{fmt(summary['total_income'])}</div>
            </div>
            <div class="statement-summary-item">
                <div class="statement-summary-label">Total Debits</div>
                <div class="statement-summary-value debit">{fmt(summary['total_expense'])}</div>
            </div>
            <div class="statement-summary-item">
                <div class="statement-summary-label">Net Change</div>
                <div class="statement-summary-value {net_class}">{'+ ' if summary['net_change'] >= 0 else ''}{fmt(summary['net_change'])}</div>
            </div>
            <div class="statement-summary-item">
                <div class="statement-summary-label">Closing Balance</div>
                <div class="statement-summary-value {closing_cls}">{fmt(summary['closing_balance'])}</div>
            </div>
        </div>
        {comp_html}
    </div>
    """, unsafe_allow_html=True)

    # ── Filters within selected month ──
    render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>Filters')
    f1, f2 = st.columns(2)
    with f1:
        type_filter = st.selectbox("Type", ["All", "Income", "Expense"], key="stmt_type_filter")
    with f2:
        # Get categories for this month's data
        curr_mask = (df["date"].dt.year == sel_year) & (df["date"].dt.month == sel_month)
        month_df = df[curr_mask].sort_values(["date", "id"], ascending=[True, True])
        month_txns = month_df.to_dict("records")

        cats_in_month = sorted(set(t["category"] for t in month_txns)) if month_txns else []
        all_cats = ["All"] + cats_in_month
        cat_filter = st.selectbox("Category", all_cats, key="stmt_cat_filter")

    # Apply filters
    running = summary["opening_balance"]
    for txn in month_txns:
        running += txn["amount"] if txn["type"] == "Income" else -txn["amount"]
        txn["balance"] = running
    filtered_txns = month_txns
    if type_filter != "All":
        filtered_txns = [t for t in filtered_txns if t["type"] == type_filter]
    if cat_filter != "All":
        filtered_txns = [t for t in filtered_txns if t["category"] == cat_filter]


    # ── Action bar ──
    col_dl, col_count = st.columns([3, 1])
    with col_dl:
        if filtered_txns:
            csv_df = pd.DataFrame(filtered_txns)
            csv_df = csv_df[["id", "date", "type", "category", "amount", "notes"]]
            st.download_button(
                label=f"📄 Download {month_name_full} Statement",
                data=csv_df.to_csv(index=False).encode("utf-8"),
                file_name=f"SpendWise_Statement_{sel_year}_{sel_month:02d}.csv",
                mime="text/csv",
            )
    with col_count:
        st.markdown(f'<div class="statement-record-count">{len(filtered_txns)} transaction(s)</div>', unsafe_allow_html=True)

    # ── Build statement table with running balance ──
    if not filtered_txns:
        st.markdown("""
        <div class="statement-table-wrapper">
            <div class="statement-empty">
                <div class="statement-empty-icon">📋</div>
                No transactions found for this period and filter.
            </div>
        </div>
        """, unsafe_allow_html=True)
    else:
        # Calculate running balance starting from opening balance
        rendered_rows = []
        for txn in filtered_txns:
            running = txn["balance"]
            if txn["type"] == "Income":
                amt_class = "stmt-credit"
                amt_display = fmt(txn["amount"])
            else:
                amt_class = "stmt-debit"
                amt_display = fmt(txn["amount"])

            # Format date
            try:
                if isinstance(txn["date"], (pd.Timestamp, datetime.date, datetime.datetime)):
                    date_str = txn["date"].strftime("%d %b %Y")
                else:
                    dt = datetime.datetime.strptime(str(txn["date"])[:10], "%Y-%m-%d")
                    date_str = dt.strftime("%d %b %Y")
            except Exception:
                date_str = str(txn["date"])[:10]

            bal_class = "stmt-balance" if running >= 0 else "stmt-balance negative"
            notes_text = txn["notes"] if txn["notes"] else "—"

            row_item = f"<tr><td><span class=\"stmt-date\">{date_str}</span></td><td><span class=\"stmt-category\">{escape(str(txn['category']))}</span></td><td>{escape(str(notes_text))}</td><td><span class=\"{amt_class}\">{amt_display}</span></td><td><span class=\"{bal_class}\">{fmt(running)}</span></td></tr>"
            rendered_rows.append(row_item)

        # Reverse list so newest dates are at the top while keeping running balances accurate
        rendered_rows.reverse()
        rows_html = "".join(rendered_rows)

        table_html = f'<div class="statement-table-wrapper"><div class="statement-table-scroll"><table class="statement-table"><thead><tr><th>Date</th><th>Category</th><th>Description</th><th>Amount</th><th>Balance</th></tr></thead><tbody>{rows_html}</tbody></table></div></div>'
        st.markdown(table_html, unsafe_allow_html=True)



    # ── Delete Transaction section ──
    render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>Delete Transaction')
    delete_source = list(reversed(filtered_txns)) if filtered_txns else []
    if not delete_source and not all_data.empty:
        delete_source = all_data.sort_values("date", ascending=False).to_dict("records")
    if delete_source:
        options = {
            i: (
                f"{(t['date'].strftime('%d %b %Y') if isinstance(t['date'], (pd.Timestamp, datetime.date, datetime.datetime)) else str(t['date'])[:10])}"
                f" · {t['category']} · {t['notes'] or '—'} · {fmt(t['amount'])}"
            )
            for i, t in enumerate(delete_source)
        }
        selected_idx = st.selectbox(
            "Select transaction to delete",
            list(options.keys()),
            format_func=lambda i: options[i],
        )
        if st.button("Delete", key="delete_txn_btn"):
            target_id = delete_source[selected_idx]["id"]
            delete_transaction_db(target_id)
            st.session_state.feedback = "Transaction deleted."
            st.rerun()
    else:
        st.caption("No transactions available to delete.")


# ─────────────────────────────────────────────
#  PAGE: ANALYTICS
# ─────────────────────────────────────────────

def page_analytics(df: pd.DataFrame):
    st.markdown('<div class="page-title">Analytics</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-subtitle">Visual breakdown of your spending patterns</div>', unsafe_allow_html=True)

    if df.empty or df[df["type"] == "Expense"].empty:
        st.info("Add some expense transactions to see analytics.")
        return

    expenses = df[df["type"] == "Expense"].copy()

    tab1, tab2, tab3 = st.tabs(["Category Breakdown", "Monthly Trend", "Summary Table"])

    with tab1:
        cat_totals = expenses.groupby("category")["amount"].sum().sort_values(ascending=False)
        st.html(breakdown(cat_totals, CHART_COLORS))

    with tab2:
        monthly = expenses.groupby(expenses["date"].dt.to_period("M"))["amount"].sum()
        st.html(spending_trend(monthly))

    with tab3:
        render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>Category-wise Summary')
        summary = expenses.groupby("category")["amount"].agg(["sum", "count", "mean"])
        summary.columns = ["Total Spent", "Transactions", "Avg per Transaction"]
        summary["Total Spent"] = summary["Total Spent"].apply(fmt)
        summary["Avg per Transaction"] = summary["Avg per Transaction"].apply(fmt)
        summary = summary.sort_values("Transactions", ascending=False)
        st.dataframe(summary, width="stretch")

    st.markdown("### Insights")
    raw_summary = expenses.groupby("category")["amount"].sum()
    if not raw_summary.empty:
        top_category = raw_summary.idxmax()
        max_amount = raw_summary.max()
        total_expense = raw_summary.sum()
        percentage = (max_amount / total_expense) * 100
        st.success(f"You spent most on **{top_category}** ({fmt(max_amount)}, {percentage:.1f}% of total expenses)")


# ─────────────────────────────────────────────
def update_user_name(user_uuid: str, new_username: str):
    client = get_supabase_client()
    client.table("profiles").upsert({"id": user_uuid, "username": new_username}).execute()
    st.session_state.user = new_username


# ─────────────────────────────────────────────
#  PAGE: SETTINGS
# ─────────────────────────────────────────────

def page_settings(settings: dict) -> dict:
    st.markdown('<div class="page-title">Settings</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-subtitle">Manage your profile, spending limits, and account data.</div>', unsafe_allow_html=True)

    user_uuid = st.session_state.get("user_uuid")
    current_username = st.session_state.get("user", "")

    if st.session_state.pop("settings_saved", False):
        st.success("Settings saved.")

    # ── Account Overview Banner ──
    initial = escape((current_username[:1] or "S").upper())
    safe_name = escape(current_username or "SpendWise User")
    mode_badge = "Cloud Sync"
    budget_val = float(settings.get("monthly_budget", 0) or 0)
    daily_val = float(settings.get("daily_limit", 0) or 0)
    budget_label = fmt(budget_val) if budget_val > 0 else "Not set"
    daily_label = fmt(daily_val) if daily_val > 0 else "Not set"

    st.markdown(
        f'<div class="settings-hero">'
        f'<div class="settings-avatar">{initial}</div>'
        f'<div class="settings-identity">'
        f'<div class="settings-name">{safe_name} <span class="settings-pill">{mode_badge}</span></div>'
        f'<div class="settings-meta">Monthly Budget: <strong>{budget_label}</strong> &middot; '
        f'Daily Limit: <strong>{daily_label}</strong></div>'
        f'</div></div>',
        unsafe_allow_html=True,
    )

    tab_general, tab_data = st.tabs(["Profile & Limits", "Data & Security"])

    with tab_general:
        with st.container(border=True):
            render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>Profile')
            col_name, col_mode = st.columns([2, 1])
            with col_name:
                new_username = st.text_input(
                    "Display Name",
                    value=current_username,
                    placeholder="Enter your display name",
                    help="Change your display name shown in the app",
                )
            with col_mode:
                st.text_input("Workspace Mode", value=mode_badge, disabled=True)

        with st.container(border=True):
            render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>Spending Limits')
            col_budget, col_daily = st.columns(2)
            with col_budget:
                budget = st.number_input(
                    "Monthly budget (₹)",
                    min_value=0.0,
                    value=budget_val,
                    step=500.0,
                    format="%.2f",
                    help="Set ₹0 to disable budget tracking",
                )
            with col_daily:
                daily = st.number_input(
                    "Daily expense limit (₹)",
                    min_value=0.0,
                    value=daily_val,
                    step=50.0,
                    format="%.2f",
                    help="You'll be warned when you exceed this each day. Set ₹0 to disable.",
                )
            if budget > 0:
                st.caption(f"Target pace: ~{fmt(budget / 30)}/day across a 30-day month.")
            else:
                st.caption("Monthly budget tracking is currently disabled (set above ₹0 to enable).")

        if st.button("Save Settings", type="primary", key="save_settings_btn"):
            if new_username and new_username.strip() and new_username != current_username:
                update_user_name(user_uuid, new_username.strip())
            new_settings = {"monthly_budget": budget, "daily_limit": daily}
            user = st.session_state["user"]
            save_settings(user, new_settings)
            st.session_state.settings_saved = True
            st.rerun()
            return new_settings

    with tab_data:
        with st.container(border=True):
            render_section_header("Privacy & Storage")
            st.caption("Your transactions, budgets, and goals are isolated to your account using Supabase Row-Level Security.")

        with st.container(border=True):
            render_section_header('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:6px;"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>Danger Zone')
            st.caption("Permanently erase all transactions, limits, goals, and split-bill groups created by your account.")

            if "confirm_reset_step" not in st.session_state:
                st.session_state["confirm_reset_step"] = False

            if not st.session_state["confirm_reset_step"]:
                if st.button("Hard Reset Account Data", key="reset_danger_btn"):
                    st.session_state["confirm_reset_step"] = True
                    st.rerun()
            else:
                st.warning("Hard reset will permanently delete your transactions, limits, goals, saved API key, and groups you created! This action cannot be undone.")
                col_yes, col_no = st.columns(2)
                with col_yes:
                    if st.button("Yes, Permanently Wipe All My Data", key="confirm_reset_yes"):
                        hard_reset_user_data(user_uuid)
                        st.session_state["confirm_reset_step"] = False
                        st.session_state.pop("chat_history", None)
                        st.success("Account data has been completely reset!")
                        st.rerun()

                with col_no:
                    if st.button("Cancel Reset", key="confirm_reset_cancel"):
                        st.session_state["confirm_reset_step"] = False
                        st.rerun()

    return settings




# ─────────────────────────────────────────────
#  SIDEBAR
# ─────────────────────────────────────────────

DESTINATIONS = {
    "Dashboard": ":material/space_dashboard: Overview", "Expense Tracker": ":material/add_circle: Add entry", "History": ":material/receipt_long: History",
    "Analytics": ":material/bar_chart: Analytics", "Smart Goals": ":material/flag: Goals", "Split Bills": ":material/group: Split bills",
    "AI Copilot": ":material/auto_awesome: Copilot", "Settings": ":material/tune: Settings",
}


def workspace_navigation():
    with st.sidebar:
        st.markdown(BRAND, unsafe_allow_html=True)
        page = st.radio("Workspace navigation", list(DESTINATIONS), format_func=DESTINATIONS.get,
                        label_visibility="collapsed", key="destination")
        st.toggle("Light theme", key="light_theme")
        st.divider()
        st.markdown(f'<span class="profile-label">{escape(st.session_state.user)}</span>', unsafe_allow_html=True)
        if st.button("Sign out", key="logout_btn", icon=":material/logout:", width="stretch"):
            try:
                get_supabase_client().auth.sign_out({"scope": "local"})
            finally:
                st.session_state.clear()
                st.rerun()
    return page


def auth_tab(tab):
    st.session_state.login_tab = tab


def show_login():
    from reviews import REVIEWS
    tab = st.session_state.get("login_tab", "login")
    picked = st.session_state.setdefault("auth_reviews", random.sample(REVIEWS, min(3, len(REVIEWS))))
    cards_html = "".join(
        f'<div class="auth-float-card auth-card-{i}">'
        f'<div class="auth-stars">{"&#9733;" * int(r.get("stars", 5))}</div>'
        f'<p>&ldquo;{escape(r["quote"])}&rdquo;</p>'
        f'<span><strong>{escape(r["short_name"])}</strong> &middot; {escape(r["role"])}</span>'
        f'</div>'
        for i, r in enumerate(picked, start=1)
    )
    st.html(f'<div class="auth-float-reviews" aria-label="User reviews">{cards_html}</div>')
    with st.container(key="auth_cover"):
        st.markdown(BRAND, unsafe_allow_html=True)
    with st.container(key="auth_panel"):
        titles = {"login": "Welcome back.", "signup": "Create your account.", "forgot": "Reset your password."}
        st.title(titles[tab])
        if notice := st.session_state.pop("auth_notice", None):
            st.success(notice)
        if not (config_value("SUPABASE_URL") and config_value("SUPABASE_KEY")):
            st.error("Sign-in requires SUPABASE_URL and SUPABASE_KEY in the app configuration.")
            return
        if tab in ("login", "signup"):
            signing_up = tab == "signup"
            with st.form(f"auth_{tab}"):
                email = st.text_input("Email", key="auth_email", placeholder="you@example.com")
                if signing_up:
                    username = st.text_input("Display name", key="auth_username")
                password = st.text_input("Password", type="password", key="auth_password")
                if st.form_submit_button("Create account" if signing_up else "Sign in", type="primary", width="stretch"):
                    if not email.strip() or not password:
                        st.error("Enter your email and password.")
                    elif signing_up and len(password) < 6:
                        st.error("Choose a password with at least six characters.")
                    else:
                        ok, message = signup(email, username, password) if signing_up else login(email.strip(), password)
                        if ok:
                            if signing_up:
                                auth_tab("login")
                                st.session_state.auth_notice = "Check your email if confirmation is required, then sign in."
                            st.rerun()
                        st.error(message)
            with st.container(horizontal=True):
                st.button("Sign in instead" if signing_up else "Create an account",
                          on_click=auth_tab, args=("login" if signing_up else "signup",))
                if not signing_up:
                    st.button("Forgot password?", on_click=auth_tab, args=("forgot",))
        else:
            email = st.text_input("Email", key="fp_email")
            if st.button("Send recovery code"):
                if email.strip():
                    ok, message = request_password_reset(email.strip())
                    if ok:
                        st.success("Check your email for the recovery code.")
                    else:
                        st.error(message)
                else:
                    st.error("Enter your email address.")
            with st.form("finish_recovery"):
                token = st.text_input("Recovery code")
                password = st.text_input("New password", type="password")
                if st.form_submit_button("Set new password", type="primary"):
                    if not email.strip() or not token.strip() or len(password) < 6:
                        st.error("Enter your email, recovery code, and a password of at least six characters.")
                    else:
                        try:
                            client = get_supabase_client()
                            client.auth.verify_otp({"type": "recovery", "email": email.strip(), "token": token.strip()})
                            client.auth.update_user({"password": password})
                        except Exception:
                            st.error("Password update failed. Check your code or request a new one.")
                        else:
                            st.session_state.pop("cloud_client", None)
                            st.session_state.auth_notice = "Password updated. Sign in with your new password."
                            auth_tab("login")
                            st.rerun()
            st.button("Back to sign in", on_click=auth_tab, args=("login",))


def render_one_time_review_prompt():
    if st.session_state.get("review_prompt_done", False):
        return
    with st.container(border=True):
        st.markdown("#### Quick feedback — how is SpendWise working for you?")
        st.caption("This one-time prompt helps us improve SpendWise. You can submit a short review or skip.")
        rating = st.radio(
            "Rating",
            [5, 4, 3, 2, 1],
            format_func=lambda n: "★" * n,
            horizontal=True,
            key="quick_review_stars",
        )
        comment = st.text_input(
            "Your review (optional)",
            placeholder="Share what you like or what we should improve...",
            key="quick_review_text",
        )
        col_sub, col_skip = st.columns([1, 1])
        with col_sub:
            if st.button("Submit Review", type="primary", key="submit_quick_review"):
                st.session_state["review_prompt_done"] = True
                try:
                    get_supabase_client().auth.update_user({
                        "data": {
                            "review_submitted": True,
                            "review_rating": int(rating),
                            "review_text": (comment or "").strip()[:500],
                        }
                    })
                except Exception:
                    pass
                st.session_state.feedback = "Thank you for your feedback!"
                st.rerun()
        with col_skip:
            if st.button("Maybe later", key="skip_quick_review"):
                st.session_state["review_prompt_done"] = True
                try:
                    get_supabase_client().auth.update_user({"data": {"review_submitted": True}})
                except Exception:
                    pass
                st.rerun()


def main():
    apply_styles()
    client = st.session_state.get("cloud_client")
    if st.session_state.get("user") and (client is None or not client.auth.get_session()):
        st.session_state.clear()
    if not st.session_state.get("user"):
        if st.session_state.get("page", "home") == "home":
            show_landing_page()
        else:
            show_login()
            if st.button("Back to SpendWise", key="back_to_home"):
                st.session_state.page = "home"
                st.rerun()
        return

    user = st.session_state.user
    user_uuid = st.session_state.user_uuid
    page = workspace_navigation()
    if notice := st.session_state.pop("feedback", None):
        st.toast(notice, icon=":material/check_circle:")
    if st.session_state.pop("celebrate", False):
        st.html('<div class="confetti" aria-hidden="true">' + ''.join(
            f'<i style="left:{i*37%100}%;animation-delay:{(i*13)%41/100}s"></i>'
            for i in range(48)) + '</div>')
    needs_fetch = (
        st.session_state.get("_cache_uid") != user_uuid
        or "_cache_transactions" not in st.session_state
        or "_cache_settings" not in st.session_state
    )
    skeleton = st.empty()
    if needs_fetch:
        skeleton.html('<div class="loading-bars" role="status" aria-label="Loading finances"></div>')
    try:
        df = load_user_data()
        settings = load_settings(user)
    finally:
        skeleton.empty()
    with st.container(key="workspace_" + page.replace(" ", "_")):
        render_page(page, df, settings, user_uuid, user)
        if page == "Dashboard":
            render_one_time_review_prompt()


def render_page(page, df, settings, user_uuid, user):

    if page == "Dashboard":
        page_dashboard(df, settings)
    elif page == "AI Copilot":
        from ai_copilot import ask_ai_copilot, calculate_health_score, generate_automated_insights, get_predictions
        from database import get_goals
        
        gemini_api_key = config_value("GEMINI_API_KEY") or st.session_state.get("gemini_key", "")
        goals = get_goals(user_uuid)
        health_info = calculate_health_score(df, settings)
        predictions = get_predictions(df, settings)
        
        st.markdown('<div class="page-title">AI Copilot</div>', unsafe_allow_html=True)
        st.markdown('<div class="page-subtitle">Ask about your spending, savings and goals.</div>', unsafe_allow_html=True)
        
        col_main, col_side = st.columns([2, 1])
        
        with col_side:
            st.markdown(f"""
            <div class="metric-card card-balance" style="margin-bottom:15px;">
                <div class="metric-label">Financial Health</div>
                <div class="metric-value balance" style="font-size:1.6rem; margin-top:5px;">{health_info['score']}/100</div>
                <div style="font-size:0.75rem; font-weight:700; color:#c1c5ed; margin-top:8px;">{health_info['status']}</div>
            </div>
            """, unsafe_allow_html=True)
            
            st.markdown("##### AI Suggestions")
            for sug in health_info["suggestions"][:3]:
                st.markdown(f"- {sug}")
                
            st.markdown("##### Expected Forecast")
            st.markdown(f"- **Expected Income**: {fmt(predictions['expected_income'])}")
            st.markdown(f"- **Expected Expenses**: {fmt(predictions['expected_expense'])}")
            st.markdown(f"- **Expected Net Savings**: {fmt(predictions['expected_savings'])}")
            if predictions['warning']:
                st.warning(predictions['warning'])
                
        with col_main:
            st.markdown("##### Ask AI Copilot")
            c_q1, c_q2 = st.columns(2)
            c_q3, c_q4 = st.columns(2)
            
            q_asked = ""
            with c_q1:
                if st.button("Can I afford an iPhone?", width="stretch"):
                    q_asked = "Can I afford an iPhone?"
            with c_q2:
                if st.button("How is my financial health?", width="stretch"):
                    q_asked = "How is my financial health?"
            with c_q3:
                if st.button("Where am I wasting money?", width="stretch"):
                    q_asked = "Where am I wasting money?"
            with c_q4:
                if st.button("How can I save ₹5,000 this month?", width="stretch"):
                    q_asked = "How can I save ₹5,000 this month?"
                    
            if "chat_history" not in st.session_state:
                st.session_state["chat_history"] = []
                
            user_input = st.text_input("Ask a question about your finances...", value=q_asked if q_asked else "", placeholder="e.g. Will I run out of money?")
            send_btn = st.button("Send to Copilot")
            
            user_input = q_asked or user_input.strip()
            if (send_btn or q_asked) and user_input:
                with st.spinner("Analyzing your transactions and thinking..."):
                    answer = ask_ai_copilot(df, settings, goals, user_input, gemini_api_key)
                    st.session_state["chat_history"].append({"user": user_input, "ai": answer})
                    
            if st.session_state["chat_history"]:
                st.markdown("<br>##### Conversation History", unsafe_allow_html=True)
                for chat in st.session_state["chat_history"]:
                    with st.chat_message("user"):
                        st.write(chat["user"])
                    with st.chat_message("assistant"):
                        if (send_btn or q_asked) and chat is st.session_state["chat_history"][-1]:
                            with st.container(key="new_reply"):
                                st.markdown(chat["ai"])
                        else:
                            st.markdown(chat["ai"])

    elif page == "Split Bills":
        from split_bills import page_split_bills
        page_split_bills(user_uuid, user)
        
    elif page == "Smart Goals":
        from goals import page_smart_goals
        page_smart_goals(df, user_uuid)
        
    elif page == "Expense Tracker":
        page_add_transaction(df, settings)
        
    elif page == "History":
        page_history(df)
        
    elif page == "Analytics":
        page_analytics(df)
        
    elif page == "Settings":
        updated = page_settings(settings)
        if updated is not None:
            settings = updated


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, APIError) as exc:
        detail = getattr(exc, "message", "") or str(exc)
        st.error(
            f"Could not complete the cloud database request ({detail}). "
            "Check your connection and that supabase_schema.sql has been applied, then retry."
        )
