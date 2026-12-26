"""Unit tests for deterministic-cassette-replayer."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from deterministic_cassette_replayer import (
    Cassette,
    CassetteMissError,
    CassetteRecorder,
    CassetteReplayError,
    CassetteReplayer,
    ReplayOptions,
    compute_request_signature,
)
from deterministic_cassette_replayer.cli import main as cli_main


class TestDeterministicCassetteReplayer(unittest.TestCase):
    def test_canonical_signature_ignores_volatile_keys(self) -> None:
        s1 = compute_request_signature("llm", "gpt-5", {"b": 2, "a": 1, "timestamp": 100, "trace_id": "x"})
        s2 = compute_request_signature("llm", "gpt-5", {"a": 1, "b": 2, "timestamp": 999, "trace_id": "y"})
        self.assertEqual(s1, s2)

    def test_strict_replay_consumes_and_tracks_latency(self) -> None:
        rec = CassetteRecorder("unit-test")
        rec.record("mcp_tool", "read_db", {"id": 7}, {"row": "ok"}, latency_ms=25.0)
        replayer = CassetteReplayer(rec.build(), options=ReplayOptions(mode="strict"))
        resp = replayer.replay("mcp_tool", "read_db", {"id": 7})
        self.assertEqual(resp, {"row": "ok"})
        rep = replayer.report()
        self.assertEqual(rep.matched_calls, 1)
        self.assertEqual(rep.unconsumed_interactions, 0)
        self.assertAlmostEqual(rep.simulated_latency_ms, 25.0)

        with self.assertRaises(CassetteMissError):
            replayer.replay("mcp_tool", "read_db", {"id": 7})

    def test_sequential_mode_detects_reorder_and_field_diff(self) -> None:
        rec = CassetteRecorder("seq-test")
        rec.record("llm", "claude-sonnet-4", {"step": 1}, {"out": "a"})
        rec.record("llm", "claude-sonnet-4", {"step": 2}, {"out": "b"})
        replayer = CassetteReplayer(rec.build(), options=ReplayOptions(mode="sequential"))

        with self.assertRaises(CassetteMissError) as ctx:
            replayer.replay("llm", "claude-sonnet-4", {"step": 2})
        self.assertIsNotNone(ctx.exception.diff)
        self.assertTrue(any("step" in d for d in ctx.exception.diff.field_diffs))

    def test_best_effort_fallback_logs_diff_and_returns_closest(self) -> None:
        rec = CassetteRecorder("fallback")
        rec.record("llm", "gpt-5", {"prompt": "hello", "temp": 0.0}, {"reply": "hi"})
        replayer = CassetteReplayer(rec.build(), options=ReplayOptions(mode="best_effort"))
        resp = replayer.replay("llm", "gpt-5", {"prompt": "hello", "temp": 0.2})
        self.assertEqual(resp, {"reply": "hi"})
        rep = replayer.report()
        self.assertEqual(rep.fallback_calls, 1)
        self.assertEqual(len(rep.diffs), 1)

    def test_save_and_load_roundtrip(self) -> None:
        rec = CassetteRecorder("disk")
        rec.record("mcp_tool", "ping", {"k": "v"}, {"ok": True}, latency_ms=5.0)
        cas = rec.build()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cas.json"
            cas.save(str(path))
            loaded = Cassette.load(str(path))
            self.assertEqual(loaded.name, "disk")
            self.assertEqual(loaded.interactions[0].signature, cas.interactions[0].signature)

    def test_invalid_inputs_raise(self) -> None:
        with self.assertRaises(CassetteReplayError):
            ReplayOptions(mode="invalid_mode")
        with self.assertRaises(CassetteReplayError):
            CassetteRecorder("")

    def test_cli_demo_and_input(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["demo"])
        self.assertEqual(data["report"]["matched_calls"], 2)

        rec = CassetteRecorder("cli-test")
        rec.record("llm", "gpt-5", {"q": "test"}, {"a": "ok"})
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "play.json"
            p.write_text(
                json.dumps(
                    {
                        "cassette": rec.build().to_dict(),
                        "mode": "strict",
                        "calls": [{"kind": "llm", "target": "gpt-5", "payload": {"q": "test"}}],
                    }
                ),
                encoding="utf-8",
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--input", str(p)])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["responses"], [{"a": "ok"}])


if __name__ == "__main__":
    unittest.main()
