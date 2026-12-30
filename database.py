"""Supabase authentication and financial records for SpendWise."""
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from supabase import create_client

load_dotenv(Path(__file__).with_name("key.env"))


def config_value(name):
    if name in os.environ:
        return os.environ[name]
    try:
        return st.secrets.get(name, "")
    except FileNotFoundError:
        return ""


def get_supabase_client():
    """Keep each browser session's authentication and storage client together."""
    if "cloud_client" not in st.session_state:
        url, key = config_value("SUPABASE_URL"), config_value("SUPABASE_KEY")
        if not (url and key):
            raise RuntimeError("Set SUPABASE_URL and SUPABASE_KEY to connect SpendWise.")
        st.session_state.cloud_client = create_client(url, key)
    return st.session_state.cloud_client


def get_goals(user_uuid: str) -> list:
    """Load all goals for the user, from Supabase (cached per session until mutated)."""
    if st.session_state.get("_cache_uid") == user_uuid and "_cache_goals" in st.session_state:
        return [g.copy() for g in st.session_state["_cache_goals"]]
    client = get_supabase_client()
    res = client.table("goals").select("*").eq("user_id", user_uuid).order("created_at").execute()
    # Standardize records
    goals = []
    for r in res.data:
        goals.append({
            "id": r["id"],
            "user_id": r["user_id"],
            "name": r["name"],
            "target_amount": float(r["target_amount"]),
            "current_amount": float(r["current_amount"]),
            "target_date": r["target_date"],
            "created_at": r["created_at"]
        })
    st.session_state["_cache_goals"] = goals
    return [g.copy() for g in goals]


def add_goal(user_uuid: str, name: str, target: float, current: float, date_str: str) -> bool:
    """Save a goal to Supabase."""
    client = get_supabase_client()
    client.table("goals").insert({
        "user_id": user_uuid,
        "name": name,
        "target_amount": target,
        "current_amount": current,
        "target_date": date_str
    }).execute()
    st.session_state.pop("_cache_goals", None)
    return True


def delete_goal_db(user_uuid: str, goal_id: int) -> bool:
    """Delete a goal."""
    client = get_supabase_client()
    client.table("goals").delete().eq("id", goal_id).eq("user_id", user_uuid).execute()
    st.session_state.pop("_cache_goals", None)
    return True


def update_goal_progress_db(user_uuid: str, goal_id: int, current: float) -> bool:
    """Update progress amount of a goal."""
    client = get_supabase_client()
    client.table("goals").update({"current_amount": current}).eq("id", goal_id).eq("user_id", user_uuid).execute()
    st.session_state.pop("_cache_goals", None)
    return True


def get_groups(user_uuid: str, username: str) -> list:
    """Load groups that user created or is part of."""
    client = get_supabase_client()
    memberships = client.table("split_group_members").select("group_id,friend_name").eq("user_id", user_uuid).execute().data
    names = {member["group_id"]: member["friend_name"] for member in memberships}
    created = client.table("split_groups").select("id").eq("created_by", user_uuid).execute().data
    ids = set(names).union(group["id"] for group in created)
    if not ids:
        return []
    groups = client.table("split_groups").select("*").in_("id", list(ids)).order("created_at").execute().data
    return [{**group, "member_name": names.get(group["id"])} for group in groups]


def create_group_db(user_uuid: str, creator_name: str, group_name: str, member_names: list) -> int:
    """Create a split group and add members."""
    # Ensure creator is in the member names
    all_members = list(dict.fromkeys([creator_name] + member_names))
    
    client = get_supabase_client()
    return client.rpc("create_spendwise_group", {
        "group_name": group_name, "creator_name": creator_name, "members": all_members
    }).execute().data


def get_group_members(group_id: int) -> list:
    """Fetch all members of a group."""
    client = get_supabase_client()
    res = client.table("split_group_members").select("*").eq("group_id", group_id).order("id").execute()
    return [m["friend_name"] for m in res.data]


def add_split_bill_db(group_id: int, description: str, amount: float, paid_by_name: str, paid_by_uid: str, date_str: str, shares: dict) -> bool:
    """Add a bill and insert splits."""
    client = get_supabase_client()
    client.rpc("add_spendwise_bill", {
        "gid": group_id, "description_text": description, "bill_amount": amount,
        "payer": paid_by_name, "payer_uid": paid_by_uid, "bill_date": date_str,
        "shares": shares,
    }).execute()
    return True


def get_group_bills(group_id: int) -> list:
    """Get all bills for a group."""
    client = get_supabase_client()
    res = client.table("split_bills").select("*").eq("group_id", group_id).order("date", desc=True).execute()
    bills = []
    for r in res.data:
        bills.append({
            "id": r["id"],
            "description": r["description"],
            "amount": float(r["amount"]),
            "paid_by_name": r["paid_by_name"],
            "paid_by_uid": r["paid_by_uid"],
            "date": r["date"]
        })
    return bills


def get_bill_shares(bill_id: int) -> list:
    """Fetch details of how a bill was split."""
    client = get_supabase_client()
    res = client.table("split_bill_shares").select("*").eq("bill_id", bill_id).execute()
    return [{"member_name": s["member_name"], "share_amount": float(s["share_amount"])} for s in res.data]


def add_settlement_db(group_id: int, from_member: str, to_member: str, amount: float, date_str: str) -> bool:
    """Add a settlement record."""
    client = get_supabase_client()
    client.table("split_settlements").insert({
        "group_id": group_id,
        "from_member": from_member,
        "to_member": to_member,
        "amount": amount,
        "date": date_str
    }).execute()
    return True


def get_group_settlements(group_id: int) -> list:
    """Get settlement history for a group."""
    client = get_supabase_client()
    res = client.table("split_settlements").select("*").eq("group_id", group_id).order("date", desc=True).execute()
    settlements = []
    for r in res.data:
        settlements.append({
            "id": r["id"],
            "from_member": r["from_member"],
            "to_member": r["to_member"],
            "amount": float(r["amount"]),
            "date": r["date"]
        })
    return settlements


def hard_reset_user_data(user_uuid: str) -> bool:
    if not user_uuid or user_uuid != st.session_state.get("user_uuid"):
        raise ValueError("Sign in before resetting an account.")
    get_supabase_client().rpc("reset_spendwise_data").execute()
    for key in ("gemini_key", "_cache_transactions", "_cache_settings", "_cache_goals"):
        st.session_state.pop(key, None)
    return True
