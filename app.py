"""FinPilot - Multi-agent expense assistant (Streamlit).

Run:  streamlit run streamlit_app.py
Needs GEMINI_API_KEY in your .env (used by the LangGraph agents).
"""
import uuid
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from app.config import GROQ_API_KEY as GEMINI_API_KEY
from app.db import init_db, get_connection, get_all_expenses, add_expense
from app.graph import app_graph
from app.state import financestate

DEFAULT_CATEGORIES = ["food", "groceries", "transport", "shopping", "bills",
                      "rent", "health", "entertainment", "travel", "education"]
ROUTE_LABELS = {"query": "🔎 Query agent", "write": "✍️ Write agent", "report": "📊 Report agent"}

st.set_page_config(page_title="FinPilot", page_icon="💸", layout="wide")
init_db()


# ---------- Database helpers ----------
def load_expenses() -> pd.DataFrame:
    rows = get_all_expenses()
    df = pd.DataFrame(rows, columns=["id", "category", "amount", "date"])
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.sort_values(["date", "id"], ascending=False).reset_index(drop=True)
    return df


def delete_expense_by_id(expense_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
    conn.commit()
    conn.close()


# ---------- LangGraph helpers ----------
def run_message(message: str):
    """Send a message through the graph; pauses before execute_write for approval."""
    thread_id = str(uuid.uuid4())  # fresh thread per message
    config = {"configurable": {"thread_id": thread_id}}
    try:
        result = app_graph.invoke(financestate(user_message=message), config)
        snapshot = app_graph.get_state(config)
    except Exception as e:
        return f"⚠️ Something went wrong: `{type(e).__name__}: {e}`", None

    if snapshot.next == ("execute_write",):
        action = result.get("pending_action") or snapshot.values.get("pending_action")
        st.session_state.pending = {"thread_id": thread_id, "action": action}
        return "I need your approval before changing any data. Review the action below.", ROUTE_LABELS["write"]

    meta = "🛡️ Blocked by guardrail" if result.get("is_safe") is False else ROUTE_LABELS.get(result.get("route"))
    return result.get("final_response") or "(no response)", meta


def resolve_pending(approved: bool):
    pending = st.session_state.pending
    config = {"configurable": {"thread_id": pending["thread_id"]}}
    try:
        app_graph.update_state(config, {"approved": approved})
        final = app_graph.invoke(None, config)
        text = final.get("final_response") or "Done."
        msg = ("✅ " if approved else "🚫 ") + text
    except Exception as e:
        msg = f"⚠️ Could not complete the action: `{type(e).__name__}: {e}`"
    st.session_state.messages.append({"role": "assistant", "content": msg, "meta": None})
    st.session_state.pending = None


# ---------- Session state ----------
st.session_state.setdefault("messages", [])
st.session_state.setdefault("pending", None)

df = load_expenses()

# ---------- Sidebar: add expense ----------
with st.sidebar:
    st.title("💸 FinPilot")
    st.caption("Multi-agent personal finance assistant")
    st.subheader("➕ Add expense")

    existing = sorted(set(DEFAULT_CATEGORIES) | set(df["category"].str.lower())) if not df.empty else DEFAULT_CATEGORIES
    with st.form("add_expense", clear_on_submit=True):
        d = st.date_input("Date", value=date.today())
        category = st.selectbox("Category", existing)
        custom = st.text_input("…or new category", placeholder="e.g. gifts")
        amount = st.number_input("Amount (₹)", min_value=0.0, step=10.0, format="%.2f")
        submitted = st.form_submit_button("Add expense", width="stretch")
        if submitted:
            if amount <= 0:
                st.error("Amount must be greater than 0.")
            else:
                add_expense((custom.strip().lower() or category), float(amount), d.isoformat())
                st.success("Expense added!")
                st.rerun()

    st.divider()
    if GEMINI_API_KEY and GEMINI_API_KEY != "paste_your_key_here":
        st.success("Gemini key loaded", icon="🔑")
    else:
        st.warning("GEMINI_API_KEY missing in .env — chat won't work.", icon="⚠️")

# ---------- Main ----------
tab_dash, tab_ask, tab_data = st.tabs(["📊 Dashboard", "💬 Ask FinPilot", "🧾 Expenses"])

with tab_dash:
    if df.empty:
        st.info("No expenses yet. Add your first one from the sidebar 👈")
    else:
        now = pd.Timestamp.today()
        month_df = df[(df["date"].dt.month == now.month) & (df["date"].dt.year == now.year)]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total spent", f"₹{df['amount'].sum():,.0f}")
        c2.metric("This month", f"₹{month_df['amount'].sum():,.0f}")
        c3.metric("Avg expense", f"₹{df['amount'].mean():,.0f}")
        c4.metric("Transactions", len(df))

        left, right = st.columns(2)
        with left:
            by_cat = df.groupby("category", as_index=False)["amount"].sum()
            st.plotly_chart(
                px.pie(by_cat, names="category", values="amount", hole=0.45, title="Spending by category"),
                width="stretch",
            )
        with right:
            monthly = (df.dropna(subset=["date"])
                         .assign(month=df["date"].dt.to_period("M").astype(str))
                         .groupby("month", as_index=False)["amount"].sum())
            st.plotly_chart(px.bar(monthly, x="month", y="amount", title="Monthly spending"),
                            width="stretch")

with tab_ask:
    st.caption("Ask things like: *How much did I spend on food?* · *Give me a summary of my expenses* · "
               "*Add 400 for groceries today* · *Delete a transport expense*")

    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            if m.get("meta"):
                st.caption(m["meta"])
            st.markdown(m["content"])

    # Human-in-the-loop approval card
    pending = st.session_state.pending
    if pending:
        action = pending["action"] or {}
        with st.container(border=True):
            st.subheader("⏸️ Approval needed")
            if "error" in action:
                st.warning(action["error"])
            else:
                a, b, c, e = st.columns(4)
                a.metric("Action", str(action.get("action", "-")).title())
                b.metric("Category", str(action.get("category", "-")).title())
                c.metric("Amount", f"₹{action['amount']:,.0f}" if action.get("amount") is not None else "-")
                e.metric("Date", action.get("date") or "-")
            col1, col2, _ = st.columns([1, 1, 4])
            if col1.button("✅ Approve", type="primary", width="stretch"):
                resolve_pending(True)
                st.rerun()
            if col2.button("❌ Reject", width="stretch"):
                resolve_pending(False)
                st.rerun()

    if question := st.chat_input("Ask about your expenses...", disabled=st.session_state.pending is not None):
        st.session_state.messages.append({"role": "user", "content": question, "meta": None})
        with st.spinner("Thinking..."):
            answer, meta = run_message(question)
        st.session_state.messages.append({"role": "assistant", "content": answer, "meta": meta})
        st.rerun()

    if st.session_state.messages and st.button("Clear chat"):
        st.session_state.messages = []
        st.session_state.pending = None
        st.rerun()

with tab_data:
    if df.empty:
        st.info("Nothing to show yet.")
    else:
        view = df.assign(date=df["date"].dt.date)
        st.dataframe(view.drop(columns=["id"]), width="stretch", hide_index=True)
        st.download_button("⬇️ Download CSV", view.to_csv(index=False), "expenses.csv", "text/csv")

        with st.expander("🗑️ Delete an expense"):
            options = {f"#{r.id} · {r.date} · {r.category} · ₹{r.amount:,.0f}": r.id
                       for r in view.itertuples()}
            choice = st.selectbox("Select expense", list(options.keys()))
            if st.button("Delete", type="primary"):
                delete_expense_by_id(options[choice])
                st.rerun()