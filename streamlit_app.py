import os

import streamlit as st

# On Streamlit Cloud the keys live in st.secrets; the app code reads os.environ.
try:
    for key in ("GOOGLE_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL"):
        if key in st.secrets and not os.getenv(key):
            os.environ[key] = str(st.secrets[key])
except Exception:
    pass  # no secrets file locally; .env is used instead

from app.ask import answer
from app.github import clone
from app.indexer import index_repo

MAX_CHUNKS = 1500


def friendly_error(e: Exception) -> str:
    msg = str(e)
    if "503" in msg or "UNAVAILABLE" in msg:
        return (
            "Gemini is busy right now (high demand on Google's side). "
            "Please wait a minute and press Ask again."
        )
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        return (
            "The demo's Gemini quota is rate-limited right now. "
            "Please try again in a few minutes."
        )
    if "API key" in msg or "PERMISSION_DENIED" in msg:
        return "The demo is misconfigured (API key issue). Please try again later."
    return "Something went wrong while generating the answer. Please try again."


st.set_page_config(page_title="Ask the Repo", page_icon="🔎")
st.title("🔎 Ask the Repo")
st.caption(
    "Ask questions about a public Python repo on GitHub. Every answer cites file:line "
    "and links to the exact code. Demo may be rate-limited; if it fails, try again in a minute."
)

st.subheader("1. Repo URL")
repo_url = st.text_input(
    "Public GitHub repo URL",
    value=st.session_state.get("indexed_repo", ""),
    placeholder="https://github.com/owner/repo",
)

if st.button("Index repo"):
    if not repo_url.strip():
        st.warning("Paste a GitHub repo URL first.")
    else:
        try:
            with st.spinner("Cloning and indexing (10-30 seconds)..."):
                with clone(repo_url.strip()) as (path, base_url):
                    n = index_repo(path, base_url=base_url, max_chunks=MAX_CHUNKS)
            st.session_state["indexed_repo"] = repo_url.strip()
            st.session_state["chunks"] = n
            st.success(f"Indexed {n} chunks.")
        except ValueError as e:
            st.error(str(e))
        except Exception as e:  # network, git, embedding errors
            st.error(f"Indexing failed: {e}")

st.subheader("2. Ask a question")
if "indexed_repo" not in st.session_state:
    st.info(
        "Index a repo first. Note: the index is shared, so indexing a new repo "
        "replaces the previous one."
    )
else:
    st.caption(
        f"Indexed: {st.session_state['indexed_repo']} "
        f"({st.session_state.get('chunks', '?')} chunks)"
    )
    question = st.text_input(
        "Your question", placeholder="What does the github_url function do?"
    )
    k = st.slider(
        "How many code chunks to retrieve",
        3, 12, 8,
        help="Comparison questions ('difference between X and Y') need a higher value.",
    )
    if st.button("Ask") and question.strip():
        try:
            with st.spinner("Thinking..."):
                result = answer(question.strip(), k)
            st.markdown("**Answer**")
            st.write(result["answer"])
            st.markdown("**Sources**")
            for s in result.get("sources", []):
                label = f"{s['file']}:{s['start_line']}-{s['end_line']} ({s.get('symbol', '')})"
                if s.get("url"):
                    st.markdown(f"- [{label}]({s['url']}) · score {s.get('score', '')}")
                else:
                    st.markdown(f"- {label} · score {s.get('score', '')}")
        except Exception as e:
            st.warning(friendly_error(e))
            with st.expander("Technical details"):
                st.code(str(e))

# --- v3.0.0: Multi-Repo Cross-Service AST Dependency Graph Explorer ---
st.divider()
with st.expander("🔗 v3.0.0: Multi-Repo Cross-Service AST Graph & MCP Server", expanded=False):
    st.caption(
        "Why AST beyond single-repo grep? Parse multiple microservices simultaneously to trace "
        "cross-repo HTTP routes, callers, and shared symbols with exact file:line spans."
    )
    from app.multi_repo_graph import build_cross_repo_graph

    col1, col2 = st.columns(2)
    with col1:
        repo_a_name = st.text_input("Service A Name", value="billing-service", key="v3_repo_a")
        repo_a_code = st.text_area(
            "Service A Python Code",
            value=(
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n\n"
                "@app.post(\"/v1/invoices/charge\")\n"
                "def charge_invoice(user_id: str):\n"
                "    return {\"status\": \"charged\", \"user_id\": user_id}\n"
            ),
            height=150,
            key="v3_code_a",
        )
    with col2:
        repo_b_name = st.text_input("Service B Name", value="checkout-gateway", key="v3_repo_b")
        repo_b_code = st.text_area(
            "Service B Python Code",
            value=(
                "import httpx\n\n"
                "def trigger_billing(user_id: str):\n"
                "    return httpx.post(\"http://billing-service/v1/invoices/charge\", json={\"user_id\": user_id})\n"
            ),
            height=150,
            key="v3_code_b",
        )

    if st.button("Build Cross-Repo AST Graph", key="v3_build_btn"):
        graph = build_cross_repo_graph(
            [
                {"repo_name": repo_a_name, "files": {"routes.py": repo_a_code}},
                {"repo_name": repo_b_name, "files": {"client.py": repo_b_code}},
            ]
        )
        m = graph["metrics"]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Services", m["repo_count"])
        c2.metric("AST Nodes", m["node_count"])
        c3.metric("Total Edges", m["edge_count"])
        c4.metric("Cross-Repo Edges", m["cross_repo_edge_count"])
        st.subheader("Verified Cross-Service Edges")
        for edge in graph["edges"]:
            st.success(f"**{edge['relation']}**: `{edge['source']}` → `{edge['target']}` ({edge['evidence']})")
        with st.expander("Raw Graph JSON & MCP Tool Schema"):
            st.json(graph)
