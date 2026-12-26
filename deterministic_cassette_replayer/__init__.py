"""Deterministic SHA-256 cassette recorder and replayer for LLM and MCP tool calls."""
from .core import (
    Cassette,
    CassetteInteraction,
    CassetteMissError,
    CassetteRecorder,
    CassetteReplayError,
    CassetteReplayer,
    ReplayDiff,
    ReplayOptions,
    ReplayReport,
    compute_request_signature,
)

__version__ = "0.1.0"
__all__ = [
    "Cassette",
    "CassetteInteraction",
    "CassetteMissError",
    "CassetteRecorder",
    "CassetteReplayError",
    "CassetteReplayer",
    "ReplayDiff",
    "ReplayOptions",
    "ReplayReport",
    "compute_request_signature",
]
