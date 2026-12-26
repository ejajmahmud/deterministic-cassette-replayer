# Deterministic Cassette Replayer ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="Deterministic Cassette Replayer Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/deterministic-cassette-replayer/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/deterministic-cassette-replayer?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/deterministic-cassette-replayer/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**Deterministic Cassette Replayer** is a production-ready developer tool and connector: Records and replays LLM/MCP calls via SHA-256 signatures, strict modes, and diff diagnostics..

---

## 🚀 Problem Statement

Agent unit and integration tests flake or burn live API credits in CI because LLM completions and MCP tool responses vary across runs, while naive mocks hide subtle request payload regressions.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    Call["LLM / MCP Request"] --> Sign["Canonical SHA-256 Signer"]
    Sign --> Mode{"Replay Mode"}
    Mode -->|strict| Strict["Signature Lookup"]
    Mode -->|sequential| Seq["Cursor Index Check"]
    Mode -->|best_effort| Best["Target Field Matcher"]
    Strict --> Hit{"Match Found?"}
    Seq --> Hit
    Best --> Hit
    Hit -->|Yes| Resp["Recorded Response + Latency"]
    Hit -->|No| Diff["Field-Level ReplayDiff"]
```

---

## 📊 Performance Benchmarks

| Metric | Live API Tests in CI | Naive Static Stubs | Deterministic Cassette Replayer | Improvement |
|---|---|---|---|---|
| CI Cost & Flakiness | High token spend + flakes | Zero network cost | Zero network + 100% replayable | **Deterministic CI** |
| Prompt / Arg Regression Catch | Hard to spot drift | Stub ignores changed args | SHA-256 + field-level diffing | **Pinpoints arg drift** |
| Ordering Verification | Unchecked | Unordered dict lookup | Strict & sequential cursor modes | **Catches call reorder** |

---

## 🛠️ Installation & Quickstart

```bash
pip install deterministic_cassette_replayer
```

### Python API

```python
from deterministic_cassette_replayer import Cassette, CassetteRecorder, CassetteReplayer, ReplayOptions

rec = CassetteRecorder("ci-agent-run")
rec.record("llm", "gpt-5", {"prompt": "ping", "request_id": "1"}, {"text": "pong"}, latency_ms=42.0)
cassette = rec.build()

replayer = CassetteReplayer(cassette, options=ReplayOptions(mode="strict"))
resp = replayer.replay("llm", "gpt-5", {"prompt": "ping", "request_id": "999"})
print(resp, replayer.report().matched_calls, replayer.report().simulated_latency_ms)
```

### CLI Usage

```bash
deterministic-cassette-replayer --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
