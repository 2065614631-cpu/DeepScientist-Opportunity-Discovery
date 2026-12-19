"""Thin structured-output adapter over the local Codex CLI.

DeepScientist already owns the user's Codex login and model configuration.
The opportunity pipeline reuses that runtime instead of introducing another
model API key or a second agent stack.  Every call is read-only, time-boxed,
and asks Codex for a JSON object validated by an explicit JSON Schema.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


class CodexAnalysisError(RuntimeError):
    pass


def _resolve_codex_binary() -> str:
    configured = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_CODEX", "").strip()
    if configured:
        return configured
    found = shutil.which("codex")
    if found:
        return found
    candidates = [
        Path.home() / ".npm-global" / "bin" / "codex",
        Path("/home/ubuntu/.npm-global/bin/codex"),
        Path("/usr/local/bin/codex"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    raise CodexAnalysisError(
        "Codex CLI was not found. Ensure `codex --version` works in the daemon's environment."
    )


class CodexAnalysisClient:
    def __init__(self, home: Path, *, binary: str | None = None) -> None:
        self.home = Path(home)
        self.workdir = self.home / "cache" / "opportunity" / "agent"
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.binary = binary or _resolve_codex_binary()
        self._lock = threading.Lock()

    def run_json(
        self,
        *,
        prompt: str,
        schema: dict[str, Any],
        search: bool = False,
        model: str = "",
        reasoning_effort: str = "medium",
        timeout_seconds: int = 600,
    ) -> dict[str, Any]:
        """Run one Codex turn and return its structured final message."""
        with self._lock:
            started = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="opp-", dir=self.workdir) as temporary:
                workdir = Path(temporary)
                schema_path = workdir / "schema.json"
                output_path = workdir / "output.json"
                schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")

                args = [self.binary]
                if search:
                    args.append("--search")
                args.extend(
                    [
                        "exec",
                        "--json",
                        "--skip-git-repo-check",
                        "--cd",
                        str(workdir),
                    ]
                )
                if model.strip():
                    args.extend(["--model", model.strip()])
                args.extend(
                    [
                        "--output-schema",
                        str(schema_path),
                        "--output-last-message",
                        str(output_path),
                        "--sandbox",
                        "read-only",
                        "-c",
                        'approval_policy="never"',
                    ]
                )
                if reasoning_effort.strip():
                    args.extend(["-c", f'model_reasoning_effort="{reasoning_effort.strip()}"'])
                args.append("-")

                try:
                    completed = subprocess.run(
                        args,
                        input=prompt.encode("utf-8"),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        cwd=str(workdir),
                        timeout=max(30, int(timeout_seconds)),
                        check=False,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise CodexAnalysisError(
                        f"Codex analysis timed out after {timeout_seconds}s"
                    ) from exc
                except OSError as exc:
                    raise CodexAnalysisError(f"Unable to start Codex CLI: {exc}") from exc

                if completed.returncode != 0:
                    stderr = completed.stderr.decode("utf-8", errors="replace").strip()
                    raise CodexAnalysisError(
                        f"Codex analysis failed with exit code {completed.returncode}: {stderr[-1200:]}"
                    )
                try:
                    raw = output_path.read_text(encoding="utf-8")
                except OSError as exc:
                    raise CodexAnalysisError(
                        "Codex did not write its structured final message."
                    ) from exc
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise CodexAnalysisError(
                        f"Codex returned invalid JSON: {raw[:300]}"
                    ) from exc
                if not isinstance(payload, dict):
                    raise CodexAnalysisError("Codex returned a non-object JSON document.")
                elapsed = time.monotonic() - started
                # Keep timing visible in logs without echoing the prompt.
                payload.setdefault("_meta", {})
                if isinstance(payload["_meta"], dict):
                    payload["_meta"].setdefault("elapsed_seconds", round(elapsed, 1))
                return payload
