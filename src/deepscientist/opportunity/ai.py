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

import httpx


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
                    detail = _codex_failure_detail(completed.stdout, completed.stderr)
                    raise CodexAnalysisError(
                        f"Codex analysis failed with exit code {completed.returncode}: {detail}"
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


def _codex_failure_detail(stdout: bytes, stderr: bytes) -> str:
    """Collect the useful error text from Codex's JSON stream or stderr.

    ``codex exec --json`` reports quota/auth failures in a structured
    ``task_complete`` event on stdout, often with an empty stderr.  The old
    adapter only surfaced stderr, which is why the UI showed a bare
    ``exit code 1:``.  Keep the error bounded and do not include prompts.
    """

    parts: list[str] = []
    for line in stdout.decode("utf-8", errors="replace").splitlines()[-80:]:
        try:
            item = json.loads(line)
        except (TypeError, ValueError):
            continue

        def visit(value: Any, depth: int = 0) -> None:
            if depth > 5:
                return
            if isinstance(value, dict):
                error = value.get("error")
                if isinstance(error, dict):
                    message = error.get("message") or error.get("detail") or error.get("code")
                    if isinstance(message, str):
                        message = message.strip()
                        if message and message not in parts:
                            parts.append(message)
                elif isinstance(error, str) and error.strip():
                    message = error.strip()
                    if message not in parts:
                        parts.append(message)
                for child in value.values():
                    if isinstance(child, (dict, list)):
                        visit(child, depth + 1)
            elif isinstance(value, list):
                for child in value[:20]:
                    if isinstance(child, (dict, list)):
                        visit(child, depth + 1)

        visit(item)
    text = stderr.decode("utf-8", errors="replace").strip()
    if text and text not in parts:
        parts.append(text)
    return " | ".join(parts)[-1400:]


def _chat_api_config() -> tuple[str, str, str, int]:
    base_url = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_MODEL", "").strip()
    key = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_KEY", "").strip()
    if not key:
        # Optional indirection so callers can reuse an existing provider env
        # variable (for example the one 学术助手 uses) without copying it.
        key_env = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_KEY_ENV", "").strip()
        if key_env:
            key = os.environ.get(key_env, "").strip()
    missing = [
        name
        for name, value in (
            ("DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL", base_url),
            ("DEEPSCIENTIST_OPPORTUNITY_API_MODEL", model),
            ("DEEPSCIENTIST_OPPORTUNITY_API_KEY (or *_API_KEY_ENV)", key),
        )
        if not value
    ]
    if missing:
        raise CodexAnalysisError(
            "OpenAI-compatible opportunity analysis API is not configured; missing "
            + ", ".join(missing)
        )
    raw_max = os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_MAX_TOKENS", "").strip()
    try:
        max_tokens = int(raw_max) if raw_max else 32768
    except ValueError:
        max_tokens = 32768
    max_tokens = max(256, min(max_tokens, 200000))
    return base_url, model, key, max_tokens


class OpenAIChatAnalysisClient:
    """Structured-output adapter for an OpenAI-compatible Chat API.

    This lets the opportunity pipeline reuse an API subscription the user
    already configured instead of consuming the Codex CLI account quota.  It
    uses ``response_format=json_schema`` so the same JSON schemas still make
    the output deterministic.  This backend has no web-search tool; the
    opportunity prompt tells the deep-scout stage to rely on the provided
    deterministic arXiv search results instead of claiming a web search.
    """

    supports_web_search = False

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self.workdir = self.home / "cache" / "opportunity" / "agent"
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.base_url, self.model, self.api_key, self.max_tokens = _chat_api_config()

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
        selected_model = model.strip() or self.model
        payload: dict[str, Any] = {
            "model": selected_model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "max_completion_tokens": self.max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "deepscientist_opportunity_analysis",
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        if reasoning_effort.strip():
            payload["reasoning_effort"] = reasoning_effort.strip()

        started = time.monotonic()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "DeepScientist-Opportunity/1.0",
            "Accept": "application/json",
        }
        try:
            with httpx.Client(
                timeout=httpx.Timeout(float(max(30, int(timeout_seconds))), connect=30.0),
                follow_redirects=True,
            ) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise CodexAnalysisError(
                f"Analysis API timed out after {timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise CodexAnalysisError(f"Analysis API request failed: {type(exc).__name__}: {exc}") from exc

        if response.status_code >= 400:
            detail = ""
            try:
                body = response.json()
                error = body.get("error") if isinstance(body, dict) else None
                if isinstance(error, dict):
                    code = error.get("code") or error.get("type")
                    message = error.get("message") or ""
                    detail = " / ".join(str(x).strip() for x in (code, message) if str(x).strip())
                elif isinstance(error, str):
                    detail = error.strip()
                elif isinstance(body, dict):
                    detail = str(body.get("message") or "").strip()
            except (TypeError, ValueError):
                pass
            if not detail:
                detail = response.text[:500].strip()
            raise CodexAnalysisError(
                f"Analysis API HTTP {response.status_code}: {detail[:800]}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise CodexAnalysisError("Analysis API returned a non-JSON response.") from exc
        if not isinstance(data, dict):
            raise CodexAnalysisError("Analysis API returned an invalid response object.")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise CodexAnalysisError("Analysis API returned no choices.")
        choice = choices[0]
        finish_reason = choice.get("finish_reason")
        if finish_reason == "length":
            raise CodexAnalysisError(
                "Analysis API output hit max_completion_tokens (finish_reason=length)."
            )
        if finish_reason == "content_filter":
            raise CodexAnalysisError("Analysis API output was filtered (finish_reason=content_filter).")
        if finish_reason in {"tool_calls", "function_call"}:
            raise CodexAnalysisError("Analysis API unexpectedly requested a tool call.")
        message = choice.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            content = "".join(
                str(part.get("text") or "")
                for part in content
                if isinstance(part, dict)
            )
        if not isinstance(content, str) or not content.strip():
            raise CodexAnalysisError("Analysis API returned no text content.")
        raw = content.strip().lstrip("\ufeff")
        if raw.startswith("```"):
            lines = raw.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            raw = "\n".join(lines).strip()
        try:
            parsed = json.loads(raw)
        except ValueError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start < 0 or end <= start:
                raise CodexAnalysisError(f"Analysis API returned invalid JSON: {raw[:300]}")
            try:
                parsed = json.loads(raw[start : end + 1])
            except ValueError as exc:
                raise CodexAnalysisError(f"Analysis API returned invalid JSON: {raw[:300]}") from exc
        if not isinstance(parsed, dict):
            raise CodexAnalysisError("Analysis API returned a non-object JSON document.")
        elapsed = time.monotonic() - started
        parsed.setdefault("_meta", {})
        if isinstance(parsed["_meta"], dict):
            parsed["_meta"].setdefault("elapsed_seconds", round(elapsed, 1))
            parsed["_meta"].setdefault("backend", "openai_compatible_chat")
            parsed["_meta"].setdefault("model", selected_model)
        return parsed


def build_analysis_client(home: Path) -> Any:
    """Use the configured Chat API when present; otherwise keep Codex CLI."""

    if os.environ.get("DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL", "").strip():
        return OpenAIChatAnalysisClient(home)
    return CodexAnalysisClient(home)
