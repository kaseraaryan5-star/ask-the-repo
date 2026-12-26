"""Model Context Protocol (MCP) JSON-RPC 2.0 Tool Server for Ask the Repo (v3.0.0)."""
from __future__ import annotations

import json
import sys
from typing import Any, Dict

from app.citations import verify_citations
from app.multi_repo_graph import build_cross_repo_graph

MCP_TOOLS = [
    {
        "name": "build_multi_repo_graph",
        "description": "Parse multiple Python repositories via AST to map cross-service HTTP endpoints, callers, and symbol dependencies with exact file:line spans.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "repo_name": {"type": "string"},
                            "files": {"type": "object"},
                        },
                        "required": ["repo_name", "files"],
                    },
                }
            },
            "required": ["repos"],
        },
    },
    {
        "name": "verify_citation_span",
        "description": "Deterministically verify whether cited file:start-end line spans exist within source files to prevent hallucinated line numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "answer_text": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["answer_text", "sources"],
        },
    },
]


def handle_mcp_request(payload: Dict[str, Any]) -> Dict[str, Any]:
    req_id = payload.get("id", 1)
    method = payload.get("method", "")
    params = payload.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "ask-the-repo-mcp", "version": "3.0.0"},
                "capabilities": {"tools": {}},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name")
        args = params.get("arguments") or {}
        if tool_name == "build_multi_repo_graph":
            graph = build_cross_repo_graph(args.get("repos", []))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(graph)}], "structuredContent": graph},
            }
        if tool_name == "verify_citation_span":
            verified = verify_citations(args.get("answer_text", ""), args.get("sources", []))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(verified)}], "structuredContent": verified},
            }
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"}}

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        resp = handle_mcp_request(json.loads(line))
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
