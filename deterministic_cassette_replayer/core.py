"""Core canonical SHA-256 cassette recording, strict/sequential replay, and diff diagnostics."""
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


class CassetteReplayError(RuntimeError):
    """Base error raised on invalid cassettes or replay failures."""


class CassetteMissError(CassetteReplayError):
    """Raised when no matching cassette interaction satisfies the replay mode."""

    def __init__(self, message: str, diff: Optional["ReplayDiff"] = None) -> None:
        super().__init__(message)
        self.diff = diff


DEFAULT_IGNORED_KEYS: Tuple[str, ...] = ("timestamp", "request_id", "trace_id", "span_id", "nonce")


def _canonicalize(obj: Any, ignored_keys: Tuple[str, ...]) -> Any:
    if isinstance(obj, dict):
        return {
            str(k): _canonicalize(v, ignored_keys)
            for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))
            if str(k) not in ignored_keys
        }
    if isinstance(obj, list):
        return [_canonicalize(v, ignored_keys) for v in obj]
    if isinstance(obj, float):
        return round(obj, 6)
    return obj


def compute_request_signature(
    kind: str,
    target: str,
    payload: Dict[str, Any],
    ignored_keys: Tuple[str, ...] = DEFAULT_IGNORED_KEYS,
) -> str:
    """Compute a deterministic SHA-256 signature for an LLM or MCP request."""
    if not kind or not target:
        raise CassetteReplayError("Request 'kind' and 'target' must be non-empty.")
    if not isinstance(payload, dict):
        raise CassetteReplayError("Request payload must be a dict.")
    norm = {
        "kind": kind.strip().lower(),
        "target": target.strip(),
        "payload": _canonicalize(payload, ignored_keys),
    }
    encoded = json.dumps(norm, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _diff_dicts(expected: Dict[str, Any], actual: Dict[str, Any], prefix: str = "") -> List[str]:
    diffs: List[str] = []
    keys = sorted(set(expected.keys()) | set(actual.keys()))
    for k in keys:
        path = f"{prefix}.{k}" if prefix else str(k)
        if k not in expected:
            diffs.append(f"+{path}={actual[k]!r}")
        elif k not in actual:
            diffs.append(f"-{path}={expected[k]!r}")
        elif isinstance(expected[k], dict) and isinstance(actual[k], dict):
            diffs.extend(_diff_dicts(expected[k], actual[k], prefix=path))
        elif expected[k] != actual[k]:
            diffs.append(f"~{path}: expected {expected[k]!r}, got {actual[k]!r}")
    return diffs


@dataclass(frozen=True)
class CassetteInteraction:
    """Recorded LLM or MCP request/response pair with canonical SHA-256 signature."""

    index: int
    kind: str
    target: str
    request: Dict[str, Any]
    response: Dict[str, Any]
    signature: str
    latency_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind,
            "target": self.target,
            "request": self.request,
            "response": self.response,
            "signature": self.signature,
            "latency_ms": round(self.latency_ms, 3),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], ignored_keys: Tuple[str, ...] = DEFAULT_IGNORED_KEYS) -> "CassetteInteraction":
        kind = str(data["kind"])
        target = str(data["target"])
        req = dict(data["request"])
        sig = str(data.get("signature") or compute_request_signature(kind, target, req, ignored_keys))
        return cls(
            index=int(data["index"]),
            kind=kind,
            target=target,
            request=req,
            response=dict(data["response"]),
            signature=sig,
            latency_ms=float(data.get("latency_ms", 0.0)),
        )


@dataclass(frozen=True)
class ReplayOptions:
    """Behavior configuration for CassetteReplayer."""

    mode: str = "strict"
    ignored_keys: Tuple[str, ...] = DEFAULT_IGNORED_KEYS
    allow_reuse: bool = False
    simulate_sleep: bool = False
    latency_scale: float = 1.0

    def __post_init__(self) -> None:
        if self.mode not in {"strict", "sequential", "best_effort"}:
            raise CassetteReplayError(f"Unsupported replay mode '{self.mode}'.")
        if self.latency_scale < 0.0:
            raise CassetteReplayError("latency_scale cannot be negative.")


@dataclass(frozen=True)
class ReplayDiff:
    """Diagnostic diff produced when an incoming request diverges from recorded interactions."""

    mode: str
    kind: str
    target: str
    actual_signature: str
    expected_signature: Optional[str]
    field_diffs: Tuple[str, ...]
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "kind": self.kind,
            "target": self.target,
            "actual_signature": self.actual_signature,
            "expected_signature": self.expected_signature,
            "field_diffs": list(self.field_diffs),
            "message": self.message,
        }


@dataclass(frozen=True)
class ReplayReport:
    """Summary of cassette replay fidelity, simulated latency, and diagnostics."""

    cassette_name: str
    mode: str
    total_recorded: int
    matched_calls: int
    missed_calls: int
    fallback_calls: int
    unconsumed_interactions: int
    simulated_latency_ms: float
    diffs: Tuple[ReplayDiff, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cassette_name": self.cassette_name,
            "mode": self.mode,
            "total_recorded": self.total_recorded,
            "matched_calls": self.matched_calls,
            "missed_calls": self.missed_calls,
            "fallback_calls": self.fallback_calls,
            "unconsumed_interactions": self.unconsumed_interactions,
            "simulated_latency_ms": round(self.simulated_latency_ms, 3),
            "diffs": [d.to_dict() for d in self.diffs],
        }


@dataclass(frozen=True)
class Cassette:
    """Immutable collection of recorded interactions."""

    name: str
    interactions: Tuple[CassetteInteraction, ...]
    schema_version: str = "1.0"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "interactions": [i.to_dict() for i in self.interactions],
        }

    def save(self, path: str) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def from_dict(cls, data: Dict[str, Any], ignored_keys: Tuple[str, ...] = DEFAULT_IGNORED_KEYS) -> "Cassette":
        if not isinstance(data, dict) or "interactions" not in data:
            raise CassetteReplayError("Cassette JSON must be an object with 'interactions'.")
        items = tuple(CassetteInteraction.from_dict(x, ignored_keys=ignored_keys) for x in data["interactions"])
        return cls(
            name=str(data.get("name", "unnamed-cassette")),
            interactions=items,
            schema_version=str(data.get("schema_version", "1.0")),
        )

    @classmethod
    def load(cls, path: str) -> "Cassette":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(raw)


class CassetteRecorder:
    """Records live LLM/MCP interactions into a canonical Cassette."""

    def __init__(self, name: str, ignored_keys: Tuple[str, ...] = DEFAULT_IGNORED_KEYS) -> None:
        if not name:
            raise CassetteReplayError("Cassette name cannot be empty.")
        self.name = name
        self.ignored_keys = ignored_keys
        self._items: List[CassetteInteraction] = []

    def record(
        self,
        kind: str,
        target: str,
        request: Dict[str, Any],
        response: Dict[str, Any],
        latency_ms: float = 0.0,
    ) -> CassetteInteraction:
        sig = compute_request_signature(kind, target, request, self.ignored_keys)
        item = CassetteInteraction(
            index=len(self._items),
            kind=kind.strip().lower(),
            target=target.strip(),
            request=dict(request),
            response=dict(response),
            signature=sig,
            latency_ms=max(0.0, float(latency_ms)),
        )
        self._items.append(item)
        return item

    def build(self) -> Cassette:
        return Cassette(name=self.name, interactions=tuple(self._items))


class CassetteReplayer:
    """Deterministic replayer with strict, sequential, and best_effort modes."""

    def __init__(self, cassette: Cassette, options: Optional[ReplayOptions] = None) -> None:
        self.cassette = cassette
        self.options = options or ReplayOptions()
        self._used_indices: set = set()
        self._seq_cursor = 0
        self._matched = 0
        self._missed = 0
        self._fallback = 0
        self._sim_latency_ms = 0.0
        self._diffs: List[ReplayDiff] = []

    def _find_closest_candidate(self, kind: str, target: str, norm_actual: Dict[str, Any]) -> Optional[CassetteInteraction]:
        candidates = [
            it
            for it in self.cassette.interactions
            if it.kind == kind and it.target == target and (self.options.allow_reuse or it.index not in self._used_indices)
        ]
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda it: len(_diff_dicts(_canonicalize(it.request, self.options.ignored_keys), norm_actual)),
        )

    def _apply_latency(self, item: CassetteInteraction) -> None:
        scaled = item.latency_ms * self.options.latency_scale
        self._sim_latency_ms += scaled
        if self.options.simulate_sleep and scaled > 0:
            time.sleep(scaled / 1000.0)

    def replay(self, kind: str, target: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        norm_kind = kind.strip().lower()
        norm_target = target.strip()
        sig = compute_request_signature(norm_kind, norm_target, payload, self.options.ignored_keys)
        norm_actual = _canonicalize(payload, self.options.ignored_keys)

        if self.options.mode == "sequential":
            if self._seq_cursor >= len(self.cassette.interactions):
                self._missed += 1
                diff = ReplayDiff(
                    mode="sequential",
                    kind=norm_kind,
                    target=norm_target,
                    actual_signature=sig,
                    expected_signature=None,
                    field_diffs=(),
                    message=f"Extra call at index {self._seq_cursor}; cassette exhausted.",
                )
                self._diffs.append(diff)
                raise CassetteMissError(diff.message, diff=diff)

            expected = self.cassette.interactions[self._seq_cursor]
            if expected.signature != sig:
                self._missed += 1
                norm_exp = _canonicalize(expected.request, self.options.ignored_keys)
                fdiffs = tuple(_diff_dicts(norm_exp, norm_actual))
                diff = ReplayDiff(
                    mode="sequential",
                    kind=norm_kind,
                    target=norm_target,
                    actual_signature=sig,
                    expected_signature=expected.signature,
                    field_diffs=fdiffs,
                    message=(
                        f"Sequential mismatch at index {self._seq_cursor}: "
                        f"expected {expected.kind}:{expected.target}, got {norm_kind}:{norm_target}."
                    ),
                )
                self._diffs.append(diff)
                raise CassetteMissError(diff.message, diff=diff)

            self._seq_cursor += 1
            self._used_indices.add(expected.index)
            self._matched += 1
            self._apply_latency(expected)
            return dict(expected.response)

        # strict or best_effort: match by SHA-256 signature
        for it in self.cassette.interactions:
            if it.signature == sig and (self.options.allow_reuse or it.index not in self._used_indices):
                self._used_indices.add(it.index)
                self._matched += 1
                self._apply_latency(it)
                return dict(it.response)

        closest = self._find_closest_candidate(norm_kind, norm_target, norm_actual)
        fdiffs = (
            tuple(_diff_dicts(_canonicalize(closest.request, self.options.ignored_keys), norm_actual))
            if closest is not None
            else ()
        )
        diff = ReplayDiff(
            mode=self.options.mode,
            kind=norm_kind,
            target=norm_target,
            actual_signature=sig,
            expected_signature=closest.signature if closest else None,
            field_diffs=fdiffs,
            message=f"No signature match for {norm_kind}:{norm_target} ({sig[:12]}).",
        )
        self._diffs.append(diff)

        if self.options.mode == "best_effort" and closest is not None:
            self._used_indices.add(closest.index)
            self._fallback += 1
            self._apply_latency(closest)
            return dict(closest.response)

        self._missed += 1
        raise CassetteMissError(diff.message, diff=diff)

    def report(self) -> ReplayReport:
        unconsumed = len(self.cassette.interactions) - len(self._used_indices)
        return ReplayReport(
            cassette_name=self.cassette.name,
            mode=self.options.mode,
            total_recorded=len(self.cassette.interactions),
            matched_calls=self._matched,
            missed_calls=self._missed,
            fallback_calls=self._fallback,
            unconsumed_interactions=max(0, unconsumed),
            simulated_latency_ms=self._sim_latency_ms,
            diffs=tuple(self._diffs),
        )
