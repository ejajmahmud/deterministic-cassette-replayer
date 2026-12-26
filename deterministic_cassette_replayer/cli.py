"""CLI entrypoint for deterministic-cassette-replayer."""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .core import (
    Cassette,
    CassetteMissError,
    CassetteRecorder,
    CassetteReplayError,
    CassetteReplayer,
    ReplayOptions,
)


def _run_demo() -> dict:
    rec = CassetteRecorder("demo-mcp-llm-cassette")
    rec.record("mcp_tool", "search_issues", {"repo": "ai-daily", "state": "open", "request_id": "r1"}, {"count": 3}, latency_ms=18.5)
    rec.record("llm", "gpt-5", {"prompt": "Summarize 3 issues", "timestamp": 1000}, {"summary": "All minor docs."}, latency_ms=145.0)
    cassette = rec.build()

    replayer = CassetteReplayer(cassette, options=ReplayOptions(mode="sequential"))
    r1 = replayer.replay("mcp_tool", "search_issues", {"repo": "ai-daily", "state": "open", "request_id": "r99"})
    r2 = replayer.replay("llm", "gpt-5", {"prompt": "Summarize 3 issues", "timestamp": 2000})
    return {"demo": True, "replayed": [r1, r2], "report": replayer.report().to_dict()}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deterministic-cassette-replayer",
        description="Replay LLM and MCP interactions using canonical SHA-256 signatures and CI diff diagnostics.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in record + sequential replay demo")
    parser.add_argument("--input", type=str, help="Path to JSON file with {'cassette': {...}, 'calls': [...], 'mode': 'strict'}")
    args = parser.parse_args(argv)

    if args.demo:
        print(json.dumps(_run_demo(), indent=2))
        return 0

    if not args.input:
        parser.error("Provide --input <path.json> or --demo")

    try:
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        cassette = Cassette.from_dict(raw["cassette"])
        mode = str(raw.get("mode", "strict"))
        replayer = CassetteReplayer(cassette, options=ReplayOptions(mode=mode))
        responses = []
        for call in raw.get("calls", []):
            responses.append(replayer.replay(call["kind"], call["target"], call["payload"]))
    except CassetteMissError as exc:
        print(json.dumps({"error": str(exc), "diff": exc.diff.to_dict() if exc.diff else None}, indent=2), file=sys.stderr)
        return 1
    except (OSError, json.JSONDecodeError, KeyError, CassetteReplayError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"responses": responses, "report": replayer.report().to_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
