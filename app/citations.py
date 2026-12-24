"""Verify that LLM [file:start-end] citations map to actual retrieved code chunks."""

import re

CITATION_PATTERN = re.compile(r"\[([^\[\]:\s]+\.py):(\d+)-(\d+)\]")


def verify_citations(answer_text: str, sources: list[dict]) -> dict:
    """Check every [file:start-end] citation in answer_text against retrieved sources."""
    matches = CITATION_PATTERN.findall(answer_text or "")
    if not matches:
        return {
            "total_citations": 0,
            "verified_count": 0,
            "unverified_count": 0,
            "citation_precision": 1.0,
            "verified": [],
            "unverified": [],
        }

    verified = []
    unverified = []

    for file_path, start_s, end_s in matches:
        start_line = int(start_s)
        end_line = int(end_s)
        tag = f"{file_path}:{start_line}-{end_line}"

        matched = any(
            src.get("file") == file_path
            and start_line >= int(src.get("start_line", 0))
            and end_line <= int(src.get("end_line", 0))
            for src in sources
        )
        if matched:
            verified.append(tag)
        else:
            unverified.append(tag)

    total = len(matches)
    precision = round(len(verified) / total, 3) if total else 1.0
    return {
        "total_citations": total,
        "verified_count": len(verified),
        "unverified_count": len(unverified),
        "citation_precision": precision,
        "verified": verified,
        "unverified": unverified,
    }
