"""Exercise the real UI and Supabase client with an in-memory HTTP transport."""
import json
import os
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import httpx
from streamlit.testing.v1 import AppTest
from supabase import ClientOptions, create_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import database


class CloudFixture:
    def __init__(self):
        self.user = {"id": "11111111-1111-4111-8111-111111111111", "aud": "authenticated",
                     "email": "reader@example.test", "user_metadata": {"username": "Reader"},
                     "app_metadata": {}, "created_at": "2026-01-01T00:00:00Z"}
        self.rows = {"transactions": [], "settings": [], "goals": [], "profiles": [],
                     "split_groups": [], "split_group_members": [], "split_bills": [],
                     "split_bill_shares": [], "split_settlements": []}
        self.calls = []

    def respond(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        body = json.loads(request.content) if request.content else {}
        if path == "/auth/v1/recover":
            return httpx.Response(200, json={})
        if path == "/auth/v1/user":
            return httpx.Response(200, json=self.user)
        if path == "/auth/v1/signup":
            return httpx.Response(200, json=self.user)
        if path in ("/auth/v1/token", "/auth/v1/verify"):
            return httpx.Response(200, json={"access_token": "test-access-token", "refresh_token": "test-refresh",
                                             "token_type": "bearer", "expires_in": 3600, "user": self.user})
        if path == "/auth/v1/logout":
            return httpx.Response(204)
        table = path.rsplit("/", 1)[-1]
        if table == "reset_spendwise_data":
            for rows in self.rows.values():
                rows.clear()
            return httpx.Response(200, json=None)
        if table == "create_spendwise_group":
            self.rows["split_groups"].append({"id": 1, "name": body["group_name"], "created_by": self.user["id"]})
            self.rows["split_group_members"] = [{"id": i, "group_id": 1, "friend_name": name,
                                                 "user_id": self.user["id"] if i == 0 else None}
                                                for i, name in enumerate(body["members"])]
            return httpx.Response(200, json=1)
        if table == "add_spendwise_bill":
            self.rows["split_bills"].append({"id": 1, "group_id": 1, "description": body["description_text"],
                                            "amount": body["bill_amount"], "paid_by_name": body["payer"],
                                            "paid_by_uid": body["payer_uid"], "date": body["bill_date"]})
            self.rows["split_bill_shares"] = [{"bill_id": 1, "member_name": name, "share_amount": amount}
                                               for name, amount in body["shares"].items()]
            return httpx.Response(200, json=None)
        rows = self.rows[table]
        if request.method == "PATCH":
            rows[0].update(body)
            return httpx.Response(200, json=rows)
        if request.method == "GET":
            start = int(request.url.params.get("offset", 0))
            return httpx.Response(200, json=rows[start:])
        if request.method == "POST":
            record = {"id": len(rows) + 1, "created_at": date.today().isoformat(), **body}
            rows.append(record)
            return httpx.Response(201, json=[record])
        if request.method == "DELETE":
            row_id = int(request.url.params["id"].removeprefix("eq."))
            rows[:] = [row for row in rows if row["id"] != row_id]
            return httpx.Response(200, json=[])
        raise AssertionError((request.method, path))


def check(app):
    assert not app.exception, [item.message for item in app.exception]
    assert not app.error, [item.value for item in app.error]
    return app


def press(app, label):
    check(next(button for button in app.button if button.label == label).click().run())


def visit(app, page):
    check(app.radio(key="destination").set_value(page).run())


def main():
    fixture = CloudFixture()
    url = "https://spendwise.example.test"
    with httpx.Client(transport=httpx.MockTransport(fixture.respond)) as http:
        options = ClientOptions(httpx_client=http, auto_refresh_token=False)
        client = create_client(url, "test-key", options)
        with patch.object(database, "create_client", return_value=client), patch.dict(os.environ, {
            "SUPABASE_URL": url, "SUPABASE_KEY": "test-key", "GEMINI_API_KEY": "",
        }):
            app = check(AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run())
            assert app.button(key="cta_login").label == "Log In"
            check(app.button(key="cta_get_started").click().run())
            app.text_input(key="auth_email").set_value(fixture.user["email"])
            app.text_input(key="auth_username").set_value("Reader")
            app.text_input(key="auth_password").set_value("test-password")
            press(app, "Create account")
            app.text_input(key="auth_email").set_value(fixture.user["email"])
            app.text_input(key="auth_password").set_value("test-password")
            press(app, "Sign in")
            assert app.session_state["user"] == "Reader"
            assert ("POST", "/auth/v1/signup") in fixture.calls
            assert ("POST", "/auth/v1/token") in fixture.calls

            press(app, "Add transaction")
            assert app.session_state["destination"] == "Expense Tracker"
            app.number_input[0].set_value(70.)
            app.text_area[0].set_value("Lunch")
            press(app, "Save Transaction")
            assert fixture.rows["transactions"][0]["user_id"] == fixture.user["id"]
            press(app, "Income")
            app.number_input[0].set_value(125000.)
            app.text_area[0].set_value("Salary")
            press(app, "Save Transaction")
            visit(app, "History")
            check(app.selectbox(key="stmt_type_filter").set_value("Expense").run())
            assert any("₹1,24,930.00" in block.value for block in app.markdown)

            assert any("Lunch" in block.value for block in app.markdown)
            assert len(app.get("download_button")) == 1
            visit(app, "Analytics")
            assert "Food & Dining" in app.success[-1].value
            visit(app, "Smart Goals")
            app.text_input[0].set_value("Trip")
            app.number_input[0].set_value(5000.)
            press(app, "💾 Save smart goal")
            assert fixture.rows["goals"][0]["name"] == "Trip"
            app.number_input[0].set_value(1000.)
            press(app, "Update Amount")
            assert fixture.rows["goals"][0]["current_amount"] == 1000
            visit(app, "Split Bills")
            app.text_input[0].set_value("Dinner")
            app.text_area[0].set_value("Mira")
            press(app, "Initialize Group")
            next(field for field in app.text_input if field.label == "Description").set_value("Cafe")
            app.number_input[0].set_value(1200.)
            press(app, "Save & Split Equally")
            assert len(fixture.rows["split_bill_shares"]) == 2
            press(app, "Log Settlement")
            assert fixture.rows["split_settlements"][0]["amount"] == 600
            visit(app, "AI Copilot")
            press(app, "How is my financial health?")
            assert app.session_state["chat_history"][-1]["ai"]
            visit(app, "Settings")
            app.number_input[0].set_value(4200.)
            press(app, "Save Settings")
            assert fixture.rows["settings"][0]["monthly_budget"] == 4200
            visit(app, "Dashboard")
            visit(app, "Settings")
            press(app, "Hard Reset Account Data")
            press(app, "Cancel Reset")
            press(app, "Hard Reset Account Data")
            press(app, "Yes, Permanently Wipe All My Data")
            assert ("POST", "/rest/v1/rpc/reset_spendwise_data") in fixture.calls
            press(app, "Sign out")
            check(app.button(key="cta_login").click().run())
            press(app, "Forgot password?")
            assert any(b.label == "Send recovery code" for b in app.button)
            assert "chat_history" not in app.session_state
            app.text_input(key="fp_email").set_value(fixture.user["email"])
            press(app, "Send recovery code")
            app.text_input[1].set_value("123456")
            app.text_input[2].set_value("new-example-password")
            press(app, "Set new password")
            assert ("PUT", "/auth/v1/user") in fixture.calls
    print("PASS: Supabase signup and login, all eight destinations, password recovery, goals, settlements, writes, reset and logout")


if __name__ == "__main__":
    main()
