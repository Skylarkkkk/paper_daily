"""Antigravity CLI (`agy`) subprocess adapter with NDJSON streaming and concurrency control."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import shutil
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_APP_CONFIG: dict[str, Any] = {
    "cli": {
        "provider": "auto",
        "executable": "agy",
        "model": "",
        "effort": "",
        "digest_mode": "",
        "chat_mode": "",
        "chat_timeout_sec": 300,
        "digest_timeout_sec": 600,
        "max_concurrency": 2,
    },
    "bridge": {
        "host": "127.0.0.1",
        "port": 8765,
        "allowed_origins": ["https://skylarkkkk.github.io"],
        "allow_local_regex": r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        "trust_whitelisted_origins": True,
        "max_paper_context_chars": 65000,
        "history_turns": 8,
        "max_history_chars": 24000,
    },
    "digest": {
        "timezone": "Asia/Shanghai",
        "schedule_time": "09:30",
        "arxiv_categories": ["cs.RO", "cs.LG", "cs.AI", "cs.CV"],
        "max_dexterous": 5,
        "max_expanded": 5,
        "min_expanded": 3,
        "auto_git_push": True,
        "retention_days": 30,
        "ledger_retention_days": 365,
    },
    "github": {
        "repo_url": "https://github.com/Skylarkkkk/paper_daily",
        "pages_url": "https://skylarkkkk.github.io/paper_daily/",
        "branch": "main",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_app_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load config.yaml (falling back to config.example.yaml) deep-merged with defaults."""
    candidates: list[Path] = []
    if config_path is not None:
        candidates.append(Path(config_path))
    else:
        candidates.append(PROJECT_ROOT / "config.yaml")
        candidates.append(PROJECT_ROOT / "config.example.yaml")

    for path in candidates:
        if path.is_file():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(raw, dict):
                return _deep_merge(DEFAULT_APP_CONFIG, raw)
    return copy.deepcopy(DEFAULT_APP_CONFIG)


@dataclass
class CliStreamEvent:
    type: Literal["init", "delta", "status", "result", "error"]
    text: str = ""
    conversation_id: str | None = None
    structured_output: Any = None
    usage: dict[str, Any] | None = None
    error: str | None = None


class CliExecutionError(RuntimeError):
    """Raised when the agy CLI fails, times out, or returns a non-SUCCESS result."""


async def _terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Force-terminate a subprocess and its children safely across Windows and Unix."""
    if proc.returncode is not None:
        return
    pid = proc.pid
    if sys.platform == "win32" and pid is not None:
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/F",
                "/T",
                "/PID",
                str(pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5.0)
        except Exception:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
    else:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except Exception:
        pass


async def _feed_stdin(proc: asyncio.subprocess.Process, payload: bytes) -> None:
    """Write prompt bytes to stdin asynchronously and close without deadlocking pipes."""
    if proc.stdin is None:
        return
    try:
        proc.stdin.write(payload)
        await proc.stdin.drain()
        proc.stdin.close()
        try:
            await proc.stdin.wait_closed()
        except Exception:
            pass
    except (BrokenPipeError, ConnectionResetError, OSError):
        try:
            proc.stdin.close()
        except Exception:
            pass


async def _drain_stderr(stream: asyncio.StreamReader | None, max_chars: int = 32768) -> str:
    """Continuously drain stderr in the background so the OS pipe buffer never fills and blocks."""
    if stream is None:
        return ""
    tail = ""
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        piece = chunk.decode("utf-8", errors="replace")
        if piece:
            tail = (tail + piece)[-max_chars:]
    return tail.strip()


class AgyCliAdapter:
    """Adapter encapsulating all `agy` CLI subprocess invocations."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        workdir: Path | None = None,
    ) -> None:
        self.config = (
            _deep_merge(DEFAULT_APP_CONFIG, config)
            if config is not None
            else load_app_config()
        )
        self.workdir = Path(workdir) if workdir is not None else PROJECT_ROOT
        self._semaphores: dict[int, asyncio.Semaphore] = {}

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        loop_id = id(loop)
        sem = self._semaphores.get(loop_id)
        if sem is None:
            max_conc = max(1, int(self.config.get("cli", {}).get("max_concurrency", 2)))
            sem = asyncio.Semaphore(max_conc)
            self._semaphores[loop_id] = sem
        return sem

    def resolve_provider(self, exe: Path | None = None) -> Literal["agy", "gemini"]:
        cli_cfg = self.config.get("cli", {})
        raw = str(cli_cfg.get("provider", "auto") or "auto").strip().lower()
        if raw in {"agy", "gemini"}:
            return raw  # type: ignore[return-value]
        name = (exe.name if exe is not None else str(cli_cfg.get("executable", ""))).lower()
        if "gemini" in name:
            return "gemini"
        return "agy"

    def resolve_executable(self) -> Path:
        """Resolve the official local CLI executable (agy or gemini) in strict priority order."""
        cli_cfg = self.config.get("cli", {})
        provider_pref = str(cli_cfg.get("provider", "auto") or "auto").strip().lower()
        configured = str(cli_cfg.get("executable", "") or "").strip()

        if configured:
            cfg_path = Path(configured)
            if cfg_path.is_file():
                return cfg_path.resolve()

        env_path = os.environ.get("AGY_CLI_PATH", "").strip()
        if env_path:
            p = Path(env_path)
            if p.is_file():
                return p.resolve()

        if configured and configured not in {"agy", "agy-cli", "gemini"}:
            found_cfg = shutil.which(configured)
            if found_cfg:
                return Path(found_cfg).resolve()

        search_names = ("gemini",) if provider_pref == "gemini" else ("agy", "agy-cli", "gemini")
        for name in search_names:
            found = shutil.which(name)
            if found:
                return Path(found).resolve()

        if provider_pref != "gemini":
            local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
            if local_appdata:
                p = Path(local_appdata) / "agy" / "bin" / "agy.exe"
                if p.is_file():
                    return p.resolve()

            home_win = Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
            if home_win.is_file():
                return home_win.resolve()

            home_unix = Path.home() / ".local" / "bin" / "agy"
            if home_unix.is_file():
                return home_unix.resolve()

        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            gem_js = Path(appdata) / "npm" / "node_modules" / "@google" / "gemini-cli" / "bundle" / "gemini.js"
            if gem_js.is_file():
                return gem_js.resolve()
            gem_cmd = Path(appdata) / "npm" / "gemini.cmd"
            if gem_cmd.is_file():
                return gem_cmd.resolve()

        raise FileNotFoundError(
            "Unable to locate official agy or gemini CLI executable. Configure cli.executable or AGY_CLI_PATH."
        )

    def _build_base_exec(self, exe: Path) -> list[str]:
        suffix = exe.suffix.lower()
        if suffix == ".py":
            return [sys.executable, str(exe)]
        if suffix in {".js", ".mjs", ".cjs"}:
            node = shutil.which("node") or "node"
            return [node, str(exe)]
        return [str(exe)]

    async def check_health(self, timeout_sec: float = 10.0) -> dict[str, Any]:
        """Verify that the agy CLI exists and responds to `--version`."""
        try:
            exe = self.resolve_executable()
        except FileNotFoundError as exc:
            return {
                "available": False,
                "executable": None,
                "version": None,
                "error": str(exc),
            }

        cmd = [*self._build_base_exec(exe), "--version"]
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.workdir),
            )
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=timeout_sec
            )
            stdout_s = stdout_b.decode("utf-8", errors="replace").strip()
            stderr_s = stderr_b.decode("utf-8", errors="replace").strip()
            if proc.returncode == 0:
                version = stdout_s.splitlines()[0].strip() if stdout_s else "unknown"
                return {
                    "available": True,
                    "executable": str(exe),
                    "version": version,
                    "error": None,
                }
            return {
                "available": False,
                "executable": str(exe),
                "version": None,
                "error": stderr_s or stdout_s or f"Exit code {proc.returncode}",
            }
        except asyncio.TimeoutError:
            if proc is not None:
                await _terminate_process_tree(proc)
            return {
                "available": False,
                "executable": str(exe),
                "version": None,
                "error": f"Version check timed out after {timeout_sec}s",
            }
        except Exception as exc:
            if proc is not None:
                await _terminate_process_tree(proc)
            return {
                "available": False,
                "executable": str(exe),
                "version": None,
                "error": str(exc),
            }

    async def stream_prompt(
        self,
        prompt: str,
        *,
        conversation_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        mode: str | None = None,
        timeout_sec: int | None = None,
        json_schema_path: Path | None = None,
        disable_slash_commands: bool = True,
    ) -> AsyncIterator[CliStreamEvent]:
        """Stream response events from official local CLI (`agy` or `gemini`) via stdin/stdout without a shell."""
        exe = self.resolve_executable()
        provider = self.resolve_provider(exe)
        cli_cfg = self.config.get("cli", {})

        eff_model = model if model is not None else str(cli_cfg.get("model", "") or "")
        eff_effort = effort if effort is not None else str(cli_cfg.get("effort", "") or "")
        eff_mode = mode if mode is not None else ""
        eff_timeout = (
            timeout_sec
            if timeout_sec is not None
            else int(cli_cfg.get("chat_timeout_sec", 180))
        )

        if provider == "gemini":
            cmd = [
                *self._build_base_exec(exe),
                "-p",
                "Read the complete academic prompt from stdin and answer directly.",
            ]
            if eff_model:
                cmd.extend(["-m", eff_model])

            sem = self._get_semaphore()
            async with sem:
                proc_g: asyncio.subprocess.Process | None = None
                stdin_task: asyncio.Task[None] | None = None
                stderr_task: asyncio.Task[str] | None = None
                loop = asyncio.get_running_loop()
                deadline = (
                    (loop.time() + float(eff_timeout)) if eff_timeout and eff_timeout > 0 else None
                )
                try:
                    proc_g = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        cwd=str(self.workdir),
                        limit=16 * 1024 * 1024,
                    )
                    assert proc_g.stdin is not None and proc_g.stdout is not None and proc_g.stderr is not None
                    stdin_task = asyncio.create_task(_feed_stdin(proc_g, prompt.encode("utf-8")))
                    stderr_task = asyncio.create_task(_drain_stderr(proc_g.stderr))

                    yield CliStreamEvent(type="init", conversation_id=conversation_id)
                    collected: list[str] = []
                    while True:
                        remaining = (deadline - loop.time()) if deadline is not None else None
                        if remaining is not None and remaining <= 0:
                            raise CliExecutionError(f"Gemini CLI timed out after {eff_timeout}s")
                        try:
                            chunk = await asyncio.wait_for(
                                proc_g.stdout.read(2048), timeout=remaining
                            )
                        except asyncio.TimeoutError as exc:
                            raise CliExecutionError(
                                f"Gemini CLI timed out after {eff_timeout}s"
                            ) from exc
                        if not chunk:
                            break
                        piece = chunk.decode("utf-8", errors="replace")
                        if piece:
                            collected.append(piece)
                            yield CliStreamEvent(
                                type="delta",
                                text=piece,
                                conversation_id=conversation_id,
                            )

                    await proc_g.wait()
                    await stdin_task
                    stderr_text = await stderr_task
                    full_text = "".join(collected).strip()
                    if proc_g.returncode != 0 and not full_text:
                        raise CliExecutionError(
                            stderr_text or f"Gemini CLI exited with code {proc_g.returncode}"
                        )
                    yield CliStreamEvent(
                        type="result",
                        text=full_text,
                        conversation_id=conversation_id,
                    )
                finally:
                    if proc_g is not None and proc_g.returncode is None:
                        await _terminate_process_tree(proc_g)
                    for bg_task in (stdin_task, stderr_task):
                        if bg_task is not None and not bg_task.done():
                            bg_task.cancel()
                            try:
                                await bg_task
                            except (asyncio.CancelledError, Exception):
                                pass
            return

        cmd = [
            *self._build_base_exec(exe),
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
        ]
        if disable_slash_commands:
            cmd.append("--disable-slash-commands")
        if eff_model:
            cmd.extend(["--model", eff_model])
        if eff_effort:
            cmd.extend(["--effort", eff_effort])
        if eff_mode:
            cmd.extend(["--mode", eff_mode])
        if conversation_id:
            cmd.extend(["--conversation", conversation_id])
        if json_schema_path is not None:
            cmd.extend(["--json-schema", str(json_schema_path)])
        if eff_timeout and eff_timeout > 0:
            cmd.extend(["--print-timeout", f"{int(eff_timeout)}s"])

        sem = self._get_semaphore()
        async with sem:
            proc: asyncio.subprocess.Process | None = None
            stdin_task: asyncio.Task[None] | None = None
            stderr_task: asyncio.Task[str] | None = None
            loop = asyncio.get_running_loop()
            deadline = (loop.time() + float(eff_timeout)) if eff_timeout and eff_timeout > 0 else None

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(self.workdir),
                    limit=16 * 1024 * 1024,
                )

                assert proc.stdin is not None
                assert proc.stdout is not None
                assert proc.stderr is not None

                payload_line = (
                    json.dumps(
                        {"event": "user", "message": {"content": prompt}},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                stdin_task = asyncio.create_task(_feed_stdin(proc, payload_line.encode("utf-8")))
                stderr_task = asyncio.create_task(_drain_stderr(proc.stderr))

                current_conv_id = conversation_id
                emitted_delta = False
                got_result = False

                while True:
                    remaining: float | None = None
                    if deadline is not None:
                        remaining = deadline - loop.time()
                        if remaining <= 0:
                            raise CliExecutionError(
                                f"CLI timed out after {eff_timeout}s"
                            )

                    try:
                        raw_line = await asyncio.wait_for(
                            proc.stdout.readline(), timeout=remaining
                        )
                    except asyncio.TimeoutError as exc:
                        raise CliExecutionError(
                            f"CLI timed out after {eff_timeout}s"
                        ) from exc

                    if not raw_line:
                        break

                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue

                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if not isinstance(msg, dict):
                        continue

                    event_name = msg.get("event")
                    if msg.get("conversation_id"):
                        current_conv_id = str(msg["conversation_id"])

                    if event_name == "init":
                        yield CliStreamEvent(
                            type="init",
                            conversation_id=current_conv_id,
                        )
                    elif event_name == "step_update":
                        su = msg.get("step_update")
                        if not isinstance(su, dict):
                            su = {}
                        if su.get("conversation_id"):
                            current_conv_id = str(su["conversation_id"])
                        text_delta = su.get("text_delta")
                        if isinstance(text_delta, str) and text_delta:
                            emitted_delta = True
                            yield CliStreamEvent(
                                type="delta",
                                text=text_delta,
                                conversation_id=current_conv_id,
                            )
                        else:
                            step_type = su.get("step_type") or msg.get("step_type")
                            if step_type == "tool":
                                tool_name = (
                                    su.get("tool_name")
                                    or su.get("name")
                                    or su.get("status")
                                    or "tool"
                                )
                                yield CliStreamEvent(
                                    type="status",
                                    text=f"Running tool: {tool_name}",
                                    conversation_id=current_conv_id,
                                )
                    elif event_name == "result":
                        res = msg.get("result")
                        if not isinstance(res, dict):
                            res = msg
                        if res.get("conversation_id"):
                            current_conv_id = str(res["conversation_id"])
                        status = str(res.get("status", msg.get("status", "SUCCESS"))).upper()
                        if status != "SUCCESS":
                            err_msg = (
                                res.get("error")
                                or res.get("message")
                                or msg.get("error")
                                or msg.get("message")
                                or f"CLI result status={status}"
                            )
                            raise CliExecutionError(str(err_msg))

                        response_text = res.get("response", msg.get("response"))
                        if response_text is None:
                            response_text = ""
                        elif not isinstance(response_text, str):
                            response_text = json.dumps(response_text, ensure_ascii=False)

                        if not emitted_delta and response_text:
                            emitted_delta = True
                            yield CliStreamEvent(
                                type="delta",
                                text=response_text,
                                conversation_id=current_conv_id,
                            )

                        structured_output = res.get("structured_output")
                        if structured_output is None:
                            structured_output = msg.get("structured_output")
                        usage = res.get("usage")
                        if not isinstance(usage, dict):
                            usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else None

                        got_result = True
                        yield CliStreamEvent(
                            type="result",
                            text=response_text,
                            conversation_id=current_conv_id,
                            structured_output=structured_output,
                            usage=usage,
                        )
                    elif event_name == "error":
                        err_msg = msg.get("error") or msg.get("message") or "Unknown CLI error"
                        raise CliExecutionError(str(err_msg))

                remaining_wait = (
                    max(0.1, deadline - loop.time()) if deadline is not None else 10.0
                )
                try:
                    await asyncio.wait_for(proc.wait(), timeout=remaining_wait)
                except asyncio.TimeoutError as exc:
                    raise CliExecutionError(
                        f"CLI process did not exit within {eff_timeout}s"
                    ) from exc

                await stdin_task
                stderr_text = await stderr_task

                if not got_result:
                    if proc.returncode != 0:
                        raise CliExecutionError(
                            stderr_text or f"CLI exited with code {proc.returncode}"
                        )
                    raise CliExecutionError(
                        stderr_text or "CLI exited without emitting a result event"
                    )
            finally:
                if proc is not None and proc.returncode is None:
                    await _terminate_process_tree(proc)
                for bg_task in (stdin_task, stderr_task):
                    if bg_task is not None and not bg_task.done():
                        bg_task.cancel()
                        try:
                            await bg_task
                        except (asyncio.CancelledError, Exception):
                            pass

    async def run_prompt(
        self,
        prompt: str,
        *,
        conversation_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        mode: str | None = None,
        timeout_sec: int | None = None,
        json_schema_path: Path | None = None,
        disable_slash_commands: bool = True,
    ) -> CliStreamEvent:
        """Collect all streamed events and return the final `result` event."""
        final_result: CliStreamEvent | None = None
        async for event in self.stream_prompt(
            prompt,
            conversation_id=conversation_id,
            model=model,
            effort=effort,
            mode=mode,
            timeout_sec=timeout_sec,
            json_schema_path=json_schema_path,
            disable_slash_commands=disable_slash_commands,
        ):
            if event.type == "result":
                final_result = event
        if final_result is None:
            raise CliExecutionError("CLI stream ended without a result event")
        return final_result
