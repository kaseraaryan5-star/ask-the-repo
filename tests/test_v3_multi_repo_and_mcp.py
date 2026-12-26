from fastapi.testclient import TestClient
from app.api import app

client = TestClient(app)


def test_v3_multi_repo_cross_service_ast_graph():
    payload = {
        "repos": [
            {
                "repo_name": "billing-service",
                "files": {
                    "routes.py": (
                        "from fastapi import FastAPI\n"
                        "app = FastAPI()\n"
                        "@app.post(\"/v1/invoices/charge\")\n"
                        "def charge_invoice(user_id: str):\n"
                        "    return {\"status\": \"charged\"}\n"
                    )
                },
            },
            {
                "repo_name": "checkout-gateway",
                "files": {
                    "client.py": (
                        "import httpx\n"
                        "def trigger_billing(user_id: str):\n"
                        "    return httpx.post(\"http://billing-service/v1/invoices/charge\", json={\"user_id\": user_id})\n"
                    )
                },
            },
        ]
    }
    res = client.post("/v3/multi-repo/graph", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["metrics"]["repo_count"] == 2
    assert data["metrics"]["cross_repo_edge_count"] == 1
    edge = data["edges"][0]
    assert edge["relation"] == "calls_http_route"
    assert "checkout-gateway" in edge["source"]
    assert "billing-service" in edge["target"]


def test_v3_mcp_tools_list_and_call():
    list_res = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert list_res.status_code == 200
    tools = list_res.json()["result"]["tools"]
    tool_names = {t["name"] for t in tools}
    assert "build_multi_repo_graph" in tool_names
    assert "verify_citation_span" in tool_names

    call_res = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "build_multi_repo_graph",
                "arguments": {
                    "repos": [
                        {
                            "repo_name": "auth-api",
                            "files": {"main.py": "@app.get(\"/verify\")\ndef verify(): pass\n"},
                        },
                        {
                            "repo_name": "edge-proxy",
                            "files": {"proxy.py": "def check(): return get(\"http://auth-api/verify\")\n"},
                        },
                    ]
                },
            },
        },
    )
    assert call_res.status_code == 200
    sc = call_res.json()["result"]["structuredContent"]
    assert sc["metrics"]["cross_repo_edge_count"] == 1
