"""Streamlit front end for the checked, read-only MCP questions."""

import asyncio
import logging
import os
import sys
from pathlib import Path
from threading import BoundedSemaphore

import streamlit as st

from app.questions import QUESTION_LIMIT, answer_text, cn, plan_question
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger(__name__)
ALLOWED_TOOLS = frozenset(
    {
        "list_venues",
        "compare_venues",
        "coverage",
        "get_episodes",
        "live_conditions",
        "recommend_park",
    }
)
CHAT_SLOTS = BoundedSemaphore(2)
EXAMPLES = (
    ("Best park right now", "Which park currently has the best air condition?"),
    ("明天去哪？", "明天去哪个公园空气更好？"),
    (
        "Compare two parks",
        "Compare Portage Park and Marquette Park morning and afternoon PM2.5.",
    ),
    ("哪个公园下午最低？", "五个公园里哪个公园下午 PM2.5 均值最低？"),
    ("查看共享站点", "Garfield Park 和 Douglass Park 共用哪个监测站？"),
    (
        "Latest readings",
        "Show the latest PurpleAir and AirNow readings for Marquette Park.",
    ),
)


async def call_tool(name, args):
    if name not in ALLOWED_TOOLS:
        raise ValueError("This tool is unavailable from the dashboard")
    keys = (
        "AIR_QUALITY_APP_AUTH",
        "AIR_QUALITY_SNOWFLAKE_ACCOUNT",
        "AIR_QUALITY_APP_SNOWFLAKE_USER",
    )
    environment = {k: os.environ[k] for k in keys if k in os.environ}
    launch = StdioServerParameters(
        command=sys.executable,
        args=["-I", str(ROOT / "mcp/server.py")],
        cwd=ROOT,
        env=environment,
    )
    async with Client(launch, mode="legacy", read_timeout_seconds=38) as client:
        result = await client.call_tool(name, args)
        if result.is_error or result.structured_content is None:
            raise RuntimeError("MCP returned an error")
        if result.structured_content.get("snowflake_role") != "APP_READER":
            raise RuntimeError("Unexpected serving role")
        return result.structured_content


def reply(question):
    try:
        plan = plan_question(question)
    except ValueError as exc:
        return {"role": "assistant", "text": str(exc)}
    if not CHAT_SLOTS.acquire(timeout=4):
        return {
            "role": "assistant",
            "text": (
                "当前有其他查询在运行，请稍后重试。"
                if plan.chinese
                else "Other queries are running. Try again in a moment."
            ),
        }
    try:
        result = asyncio.run(
            asyncio.wait_for(call_tool(plan.tool, plan.args), timeout=40)
        )
        return {
            "role": "assistant",
            "text": answer_text(plan, result),
            "tool": plan.tool,
            "query_ids": result.get("query_ids", []),
            "release_id": result.get("release_id"),
        }
    except Exception as exc:
        LOG.warning("Dashboard MCP call failed (%s)", type(exc).__name__)
        return {
            "role": "assistant",
            "text": (
                "这次查询没有完成，请稍后重试。"
                if cn(question)
                else "The data query could not finish. Try again in a moment."
            ),
        }
    finally:
        CHAT_SLOTS.release()


def render_message(item):
    with st.chat_message(item["role"]):
        if item["role"] == "user":
            st.text(item["text"])
        else:
            st.markdown(item["text"])
        if item.get("query_ids"):
            with st.expander("Query provenance · 查询来源"):
                st.write(f"MCP tool · {item['tool']}")
                if item.get("release_id"):
                    st.write(f"Historical release · {item['release_id'][:12]}")
                st.code("\n".join(item["query_ids"]), language=None)


def page():
    heading, clear = st.columns([4, 1], vertical_alignment="center")
    heading.subheader("Ask the Chicago air data")
    if clear.button("Clear chat"):
        st.session_state.air_questions = []
        st.rerun()
    st.caption(
        "Ask which park to visit now or later, compare historical readings, "
        "or check monitor coverage. 中文和英文均可。"
    )
    examples = st.columns(2)
    suggestion = None
    for i, (label, text) in enumerate(EXAMPLES):
        if examples[i % 2].button(label, key=f"air-example-{i}", width="stretch"):
            suggestion = text
    messages = st.session_state.setdefault("air_questions", [])
    for msg in messages:
        render_message(msg)
    text = st.chat_input(
        "Ask about a park or time window · 问一个场地或时段", max_chars=QUESTION_LIMIT
    )
    question = (suggestion or text or "").strip()
    if question:
        user_message = {"role": "user", "text": question}
        render_message(user_message)
        with st.spinner("Querying MCP and Snowflake…"):
            response = reply(question)
        st.session_state.air_questions = [*messages, user_message, response][-12:]
        render_message(response)
