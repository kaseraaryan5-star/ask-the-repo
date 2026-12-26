"""Multi-Repo Cross-Service AST Dependency Graph Engine (v3.0.0)."""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, asdict
from typing import Dict, List, Any


ROUTE_DECORATORS = {"get", "post", "put", "delete", "patch"}
HTTP_CALL_METHODS = {"get", "post", "put", "delete", "patch", "request"}


@dataclass
class GraphNode:
    id: str
    repo: str
    file: str
    symbol: str
    kind: str  # "function" | "class" | "endpoint"
    start_line: int
    end_line: int
    route_path: str | None = None


@dataclass
class GraphEdge:
    source: str
    target: str
    relation: str  # "calls_symbol" | "calls_http_route"
    evidence: str


def _extract_route_path(decorator: ast.AST) -> str | None:
    if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
        if decorator.func.attr.lower() in ROUTE_DECORATORS and decorator.args:
            first_arg = decorator.args[0]
            if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                return first_arg.value
    return None


def _extract_string_urls(node: ast.AST) -> List[str]:
    urls: List[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            val = child.value.strip()
            if val.startswith("/") or "http://" in val or "https://" in val:
                urls.append(val)
        elif isinstance(child, ast.JoinedStr):
            parts = []
            for v in child.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("{param}")
            joined = "".join(parts)
            if "/" in joined:
                urls.append(joined)
    return urls


def build_cross_repo_graph(repos: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build an AST-verified symbol & HTTP route dependency graph across multiple repos."""
    nodes: List[GraphNode] = []
    edges: List[GraphEdge] = []
    symbol_index: Dict[str, List[GraphNode]] = {}
    route_index: Dict[str, GraphNode] = {}
    parsed_bodies: List[tuple[GraphNode, ast.AST]] = []

    for repo_item in repos:
        repo_name = repo_item["repo_name"]
        files: Dict[str, str] = repo_item.get("files", {})
        for file_path, source in files.items():
            try:
                tree = ast.parse(source, filename=file_path)
            except SyntaxError:
                continue

            for item in ast.walk(tree):
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    route_path = None
                    for dec in item.decorator_list:
                        rp = _extract_route_path(dec)
                        if rp:
                            route_path = rp
                            break
                    kind = "endpoint" if route_path else "function"
                    node_id = f"{repo_name}:{file_path}:{item.name}"
                    gnode = GraphNode(
                        id=node_id,
                        repo=repo_name,
                        file=file_path,
                        symbol=item.name,
                        kind=kind,
                        start_line=item.lineno,
                        end_line=getattr(item, "end_lineno", item.lineno),
                        route_path=route_path,
                    )
                    nodes.append(gnode)
                    symbol_index.setdefault(item.name, []).append(gnode)
                    if route_path:
                        route_index[route_path] = gnode
                    parsed_bodies.append((gnode, item))

                elif isinstance(item, ast.ClassDef):
                    node_id = f"{repo_name}:{file_path}:{item.name}"
                    gnode = GraphNode(
                        id=node_id,
                        repo=repo_name,
                        file=file_path,
                        symbol=item.name,
                        kind="class",
                        start_line=item.lineno,
                        end_line=getattr(item, "end_lineno", item.lineno),
                    )
                    nodes.append(gnode)
                    symbol_index.setdefault(item.name, []).append(gnode)

    # Resolve cross-service HTTP calls & symbol calls
    for src_node, body in parsed_bodies:
        urls = _extract_string_urls(body)
        for url in urls:
            for route_path, target_node in route_index.items():
                if src_node.repo != target_node.repo and (
                    url.endswith(route_path) or route_path in url
                ):
                    edges.append(
                        GraphEdge(
                            source=src_node.id,
                            target=target_node.id,
                            relation="calls_http_route",
                            evidence=f"{src_node.symbol} -> {url} ({target_node.repo}:{target_node.file}:{target_node.start_line})",
                        )
                    )

        for child in ast.walk(body):
            if isinstance(child, ast.Call):
                callee_name = None
                if isinstance(child.func, ast.Name):
                    callee_name = child.func.id
                elif isinstance(child.func, ast.Attribute):
                    callee_name = child.func.attr
                if callee_name and callee_name in symbol_index:
                    for target_node in symbol_index[callee_name]:
                        if target_node.repo != src_node.repo:
                            edges.append(
                                GraphEdge(
                                    source=src_node.id,
                                    target=target_node.id,
                                    relation="calls_symbol",
                                    evidence=f"{src_node.symbol} invokes {callee_name}() defined in {target_node.repo}",
                                )
                            )

    cross_repo_edges = [e for e in edges if e.source.split(":")[0] != e.target.split(":")[0]]
    return {
        "nodes": [asdict(n) for n in nodes],
        "edges": [asdict(e) for e in edges],
        "metrics": {
            "repo_count": len(repos),
            "node_count": len(nodes),
            "edge_count": len(edges),
            "cross_repo_edge_count": len(cross_repo_edges),
        },
    }
