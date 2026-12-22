"""Local FastAPI Bridge Server for interactive paper reading, notes, and digest triggering."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
import sys
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.chat_store import ChatStore
from backend.cli_adapter import (
    PROJECT_ROOT,
    AgyCliAdapter,
    CliExecutionError,
    load_app_config,
)
from backend.favorites_store import (
    add_or_update_favorite,
    load_favorites,
    remove_favorite,
)
from backend.paper_fetcher import FetchedPaperText, get_or_fetch_paper_text
from backend.schemas import PaperDigestEntry, normalize_arxiv_id


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_bridge_token(env_path: Path) -> str:
    """Read BRIDGE_TOKEN from .env, or generate and append one without overwriting other keys."""
    if env_path.is_file():
        values = dotenv_values(env_path)
        existing = (values.get("BRIDGE_TOKEN") or "").strip()
        if existing:
            return existing

    token = secrets.token_urlsafe(32)
    env_path.parent.mkdir(parents=True, exist_ok=True)
    if env_path.is_file():
        content = env_path.read_text(encoding="utf-8", errors="replace")
        prefix = "" if (not content or content.endswith("\n")) else "\n"
        with env_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{prefix}BRIDGE_TOKEN={token}\n")
    else:
        env_path.write_text(f"BRIDGE_TOKEN={token}\n", encoding="utf-8")
    return token


class NoteUpdateRequest(BaseModel):
    content: str = ""


class FavoriteUpsertRequest(BaseModel):
    origin_date: str = ""
    paper: PaperDigestEntry


class ChatRequest(BaseModel):
    arxiv_id: str = Field(min_length=1)
    question: str | None = None
    message: str | None = None
    selected_quote: str | None = None
    paper_date: str | None = None
    paper_digest: dict[str, Any] | None = None
    fetch_full_text: bool | None = None
    use_full_text: bool = True
    use_cli_session: bool = False
    reset_conversation: bool = False


class TriggerDigestRequest(BaseModel):
    date: str | None = None
    dry_run: bool = False
    force: bool = False
    no_push: bool = False
    skip_git: bool = False
    max_papers: int | None = None


def _format_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _find_paper_digest(
    arxiv_id: str,
    digests_dir: Path,
    paper_date: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any] | None:
    canonical = normalize_arxiv_id(arxiv_id)
    if not canonical:
        return None

    candidate_files: list[Path] = []
    if digests_dir.is_dir():
        if paper_date:
            specific = digests_dir / f"{paper_date}.json"
            if specific.is_file():
                candidate_files.append(specific)

        for path in sorted(digests_dir.glob("*.json"), reverse=True):
            if path not in candidate_files:
                candidate_files.append(path)

    for path in candidate_files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        papers = raw.get("papers") if isinstance(raw, dict) else None
        if not isinstance(papers, list):
            continue
        for paper in papers:
            if not isinstance(paper, dict):
                continue
            pid = normalize_arxiv_id(str(paper.get("arxiv_id", "")))
            if pid and pid == canonical:
                return paper

    if repo_root is not None:
        favs = load_favorites(repo_root)
        for item in favs.items:
            pid = normalize_arxiv_id(item.arxiv_id)
            if pid and pid == canonical:
                return item.paper.model_dump(mode="json")
    return None


def _truncate_history_item(content: str, limit: int) -> str:
    text = (content or "").strip()
    if len(text) <= limit:
        return text
    if limit <= 80:
        return text[:limit]
    head = max(120, int(limit * 0.65))
    tail = max(80, limit - head - 30)
    if head + tail + 30 >= len(text):
        return text
    return f"{text[:head].rstrip()}\n...[历史长回答中间省略]...\n{text[-tail:].lstrip()}"


def _budget_chat_history(
    messages: list[dict[str, Any]],
    max_turns: int,
    max_chars: int = 24000,
) -> list[dict[str, Any]]:
    """Keep recent turns within a bounded char budget while keeping the newest 2 turns high-fidelity."""
    if max_turns <= 0 or max_chars <= 0 or not messages:
        return []
    candidate = messages[-(max_turns * 2) :]
    total_len = len(candidate)
    selected_rev: list[dict[str, Any]] = []
    used = 0

    for offset, msg in enumerate(reversed(candidate)):
        content = str(msg.get("content", "") or "")
        is_recent_turn = offset < 4  # newest 2 Q&A turns
        per_msg_cap = 8000 if is_recent_turn else 2000
        trimmed = _truncate_history_item(content, per_msg_cap)
        if not trimmed:
            continue
        remaining = max_chars - used
        if remaining < 240 and selected_rev:
            break
        if len(trimmed) > remaining:
            trimmed = _truncate_history_item(trimmed, max(240, remaining))
        copied = dict(msg)
        copied["content"] = trimmed
        selected_rev.append(copied)
        used += len(trimmed)
        if used >= max_chars and (total_len - 1 - offset) >= 0:
            break

    return list(reversed(selected_rev))


def _build_chat_prompt(
    *,
    arxiv_id: str,
    user_message: str,
    paper_digest: dict[str, Any] | None,
    paper_text: FetchedPaperText | None,
    selected_quote: str | None,
    history: list[dict[str, Any]],
) -> str:
    sections: list[str] = [
        (
            "你是具身智能与灵巧手领域的资深学术阅读助手。请基于以下论文结构化精读与原文上下文，"
            "准确、深入、结构清晰地用中文回答用户问题（保留关键英文专业术语），严禁编造论文中不存在的实验数据或公式。\n"
            "注意：本论文的结构化精读卡片、全文正本与近期对话历史已完整附在下方，请直接回答，严禁调用任何工作区文件读取、终端命令行或联网检索工具。"
        ),
        f"## 目标论文 arXiv ID\n{arxiv_id}",
    ]

    if paper_digest:
        digest_json = json.dumps(paper_digest, ensure_ascii=False, indent=2)
        if len(digest_json) > 12000:
            digest_json = digest_json[:12000] + "\n... (truncated)"
        sections.append(f"## 论文精读卡片（JSON）\n```json\n{digest_json}\n```")

    if paper_text and paper_text.text:
        sections.append(
            f"## 论文原文摘录（来源: {paper_text.source_type}）\n{paper_text.text}"
        )

    if history:
        hist_lines: list[str] = []
        for item in history:
            role_label = "用户" if item.get("role") == "user" else "助手"
            quote = item.get("selected_quote")
            quote_part = f" [划词引用: {quote}]" if quote else ""
            hist_lines.append(f"- {role_label}{quote_part}: {item.get('content', '')}")
        sections.append("## 近期对话历史\n" + "\n".join(hist_lines))

    if selected_quote:
        sections.append(f"## 用户当前划词引用片段\n> {selected_quote}")

    sections.append(f"## 用户当前问题\n{user_message}")
    return "\n\n".join(sections)


def create_app(
    *,
    config: dict[str, Any] | None = None,
    cli_adapter: AgyCliAdapter | None = None,
    chat_store: ChatStore | None = None,
    bridge_token: str | None = None,
    env_path: Path | None = None,
    project_root: Path | None = None,
    paper_cache_dir: Path | None = None,
    paper_fetcher: Any = None,
) -> FastAPI:
    """Create a configured FastAPI Bridge Server instance."""
    root = Path(project_root) if project_root is not None else PROJECT_ROOT
    cfg = config if config is not None else load_app_config()
    adapter = cli_adapter if cli_adapter is not None else AgyCliAdapter(config=cfg, workdir=root)
    store = chat_store if chat_store is not None else ChatStore(root / "cache" / "chat_store.sqlite3")
    resolved_env_path = Path(env_path) if env_path is not None else (root / ".env")
    token = bridge_token if bridge_token is not None else ensure_bridge_token(resolved_env_path)
    cache_dir = Path(paper_cache_dir) if paper_cache_dir is not None else (root / "cache" / "papers")
    digests_dir = root / "data" / "digests"
    fetch_fn = paper_fetcher if paper_fetcher is not None else get_or_fetch_paper_text

    bridge_cfg = cfg.get("bridge", {})
    allowed_origins = {
        str(origin).rstrip("/")
        for origin in bridge_cfg.get("allowed_origins", ["https://skylarkkkk.github.io"])
        if str(origin).strip()
    }
    local_regex_str = str(
        bridge_cfg.get(
            "allow_local_regex",
            r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        )
    )
    local_origin_re = re.compile(local_regex_str)

    def is_origin_allowed(origin: str | None) -> bool:
        if not origin:
            return False
        cleaned = origin.strip().rstrip("/")
        if cleaned in allowed_origins:
            return True
        return bool(local_origin_re.match(cleaned))

    def apply_cors_headers(response: Response, origin: str) -> None:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, X-Bridge-Token, Accept, Cache-Control"
        )
        response.headers["Access-Control-Allow-Private-Network"] = "true"
        response.headers["Access-Control-Max-Age"] = "600"

    app = FastAPI(
        title="Embodied AI & Dexterous Hand Paper Bridge",
        version="1.0.0",
    )
    app.state.config = cfg
    app.state.cli_adapter = adapter
    app.state.chat_store = store
    app.state.bridge_token = token
    app.state.project_root = root
    app.state.digest_state = {
        "running": False,
        "pid": None,
        "started_at": None,
        "finished_at": None,
        "exit_code": None,
        "log_path": str(root / "cache" / "logs" / "trigger_digest.log"),
        "error": None,
    }
    app.state.digest_task = None

    @app.middleware("http")
    async def cors_and_pna_middleware(request: Request, call_next: Any) -> Response:
        origin = request.headers.get("origin")
        if request.method == "OPTIONS":
            if origin and is_origin_allowed(origin):
                resp = Response(status_code=status.HTTP_204_NO_CONTENT)
                apply_cors_headers(resp, origin)
                return resp
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Origin not allowed"},
            )

        response = await call_next(request)
        if origin and is_origin_allowed(origin):
            apply_cors_headers(response, origin)
        return response

    trust_whitelisted_origins = bool(bridge_cfg.get("trust_whitelisted_origins", True))

    def require_token(
        request: Request,
        x_bridge_token: str | None = Header(default=None, alias="X-Bridge-Token"),
    ) -> None:
        if x_bridge_token and hmac.compare_digest(x_bridge_token, token):
            return
        origin = request.headers.get("origin")
        if trust_whitelisted_origins and origin and is_origin_allowed(origin):
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Bridge-Token",
        )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        cli_health = await adapter.check_health()
        return {
            "ok": True,
            "service": "embodied-paper-bridge",
            "cli_available": bool(cli_health.get("available")),
            "cli_executable": cli_health.get("executable"),
            "cli_version": cli_health.get("version"),
            "auth_required": True,
            "trust_whitelisted_origins": trust_whitelisted_origins,
            "digest_running": bool(app.state.digest_state["running"]),
        }

    @app.get("/api/auth-check", dependencies=[Depends(require_token)])
    async def auth_check() -> dict[str, Any]:
        return {"ok": True, "authenticated": True}

    @app.get("/api/chat/{arxiv_id:path}", dependencies=[Depends(require_token)])
    async def get_chat_history(arxiv_id: str) -> dict[str, Any]:
        canonical = normalize_arxiv_id(arxiv_id) or arxiv_id.strip()
        return {
            "arxiv_id": canonical,
            "messages": store.get_messages(canonical),
            "conversation_id": store.get_last_conversation_id(canonical),
        }

    @app.delete("/api/chat/{arxiv_id:path}", dependencies=[Depends(require_token)])
    async def delete_chat_history(arxiv_id: str) -> dict[str, Any]:
        canonical = normalize_arxiv_id(arxiv_id) or arxiv_id.strip()
        store.clear_messages(canonical)
        return {"ok": True, "arxiv_id": canonical}

    @app.get("/api/notes/{arxiv_id:path}", dependencies=[Depends(require_token)])
    async def get_paper_note(arxiv_id: str) -> dict[str, Any]:
        return store.get_note(arxiv_id)

    @app.put("/api/notes/{arxiv_id:path}", dependencies=[Depends(require_token)])
    async def put_paper_note(arxiv_id: str, body: NoteUpdateRequest) -> dict[str, Any]:
        return store.save_note(arxiv_id, body.content)

    @app.get("/api/favorites", dependencies=[Depends(require_token)])
    async def get_favorites() -> dict[str, Any]:
        return load_favorites(root).model_dump(mode="json")

    @app.post("/api/favorites", dependencies=[Depends(require_token)])
    async def upsert_favorite(body: FavoriteUpsertRequest) -> dict[str, Any]:
        updated = add_or_update_favorite(
            root,
            body.paper,
            origin_date=body.origin_date,
        )
        return updated.model_dump(mode="json")

    @app.delete("/api/favorites/{arxiv_id:path}", dependencies=[Depends(require_token)])
    async def delete_favorite(arxiv_id: str) -> dict[str, Any]:
        updated = remove_favorite(root, arxiv_id)
        return updated.model_dump(mode="json")

    @app.post("/api/chat", dependencies=[Depends(require_token)])
    async def chat_stream(req: ChatRequest, request: Request) -> StreamingResponse:
        user_text = (req.question or req.message or "").strip()
        if not user_text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Either 'question' or 'message' must be non-empty",
            )
        should_fetch_full_text = (
            req.fetch_full_text if req.fetch_full_text is not None else req.use_full_text
        )
        canonical = normalize_arxiv_id(req.arxiv_id) or req.arxiv_id.strip()
        max_chars = int(bridge_cfg.get("max_paper_context_chars", 65000))
        history_turns = max(0, int(bridge_cfg.get("history_turns", 8)))
        max_history_chars = max(2000, int(bridge_cfg.get("max_history_chars", 24000)))
        chat_mode = str(cfg.get("cli", {}).get("chat_mode", "") or "") or None
        chat_timeout = int(cfg.get("cli", {}).get("chat_timeout_sec", 300))

        async def event_generator() -> AsyncIterator[str]:
            cli_stream: AsyncIterator[Any] | None = None
            producer_task: asyncio.Task[None] | None = None
            chunks: list[str] = []
            final_conv_id: str | None = None
            persisted = False

            try:
                yield _format_sse(
                    "status",
                    {"stage": "preparing", "message": "正在加载论文上下文..."},
                )

                paper_digest = req.paper_digest
                if paper_digest is None:
                    paper_digest = _find_paper_digest(
                        canonical, digests_dir, paper_date=req.paper_date, repo_root=root
                    )

                fetched_text: FetchedPaperText | None = None
                if should_fetch_full_text and canonical:
                    try:
                        fetched_text = await fetch_fn(
                            canonical,
                            cache_dir=cache_dir,
                            max_chars=max_chars,
                        )
                    except Exception:
                        fetched_text = None

                if req.reset_conversation:
                    history: list[dict[str, Any]] = []
                    prev_conv_id: str | None = None
                else:
                    all_msgs = store.get_messages(canonical)
                    history = _budget_chat_history(
                        all_msgs,
                        max_turns=history_turns,
                        max_chars=max_history_chars,
                    )
                    prev_conv_id = store.get_last_conversation_id(canonical)

                cli_conv_id = (
                    prev_conv_id if (req.use_cli_session and not req.reset_conversation) else None
                )
                final_conv_id = cli_conv_id

                yield _format_sse(
                    "meta",
                    {
                        "arxiv_id": canonical,
                        "has_digest": paper_digest is not None,
                        "paper_source": fetched_text.source_type if fetched_text else None,
                        "from_cache": fetched_text.from_cache if fetched_text else False,
                        "conversation_id": cli_conv_id,
                    },
                )

                prompt = _build_chat_prompt(
                    arxiv_id=canonical,
                    user_message=user_text,
                    paper_digest=paper_digest,
                    paper_text=fetched_text,
                    selected_quote=req.selected_quote,
                    history=history,
                )

                yield _format_sse(
                    "status",
                    {"stage": "generating", "message": "正在结合上下文深度思考并生成回答..."},
                )

                final_usage: dict[str, Any] | None = None
                final_text = ""

                cli_stream = adapter.stream_prompt(
                    prompt,
                    conversation_id=cli_conv_id,
                    mode=chat_mode,
                    timeout_sec=chat_timeout,
                )

                queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

                async def _produce() -> None:
                    assert cli_stream is not None
                    try:
                        async for ev in cli_stream:
                            await queue.put(("event", ev))
                        await queue.put(("eof", None))
                    except BaseException as exc:
                        await queue.put(("exc", exc))

                producer_task = asyncio.create_task(_produce())
                loop = asyncio.get_running_loop()
                think_started_at = loop.time()

                while True:
                    if await request.is_disconnected():
                        return
                    try:
                        kind, payload = await asyncio.wait_for(queue.get(), timeout=5.0)
                    except asyncio.TimeoutError:
                        elapsed = int(loop.time() - think_started_at)
                        yield ": keep-alive\n\n"
                        yield _format_sse(
                            "status",
                            {
                                "stage": "thinking",
                                "message": (
                                    f"长回答持续输出中（已用时 {elapsed}s）..."
                                    if chunks
                                    else f"正在结合全文与对话上下文深度推理（已用时 {elapsed}s）..."
                                ),
                            },
                        )
                        continue

                    if kind == "eof":
                        break
                    if kind == "exc":
                        raise payload

                    ev = payload
                    if ev.conversation_id:
                        final_conv_id = ev.conversation_id
                    if ev.type == "init":
                        yield _format_sse(
                            "meta",
                            {
                                "arxiv_id": canonical,
                                "conversation_id": final_conv_id,
                            },
                        )
                    elif ev.type == "status":
                        yield _format_sse(
                            "status",
                            {"stage": "tool", "message": ev.text},
                        )
                    elif ev.type == "delta":
                        chunks.append(ev.text)
                        yield _format_sse("delta", {"text": ev.text})
                    elif ev.type == "result":
                        final_text = ev.text or "".join(chunks)
                        final_usage = ev.usage

                if not final_text:
                    final_text = "".join(chunks)

                user_msg = store.append_message(
                    canonical,
                    role="user",
                    content=user_text,
                    selected_quote=req.selected_quote,
                    conversation_id=final_conv_id,
                )
                assistant_msg = store.append_message(
                    canonical,
                    role="assistant",
                    content=final_text,
                    selected_quote=None,
                    conversation_id=final_conv_id,
                )
                persisted = True

                yield _format_sse(
                    "done",
                    {
                        "user_message": user_msg,
                        "assistant_message": assistant_msg,
                        "conversation_id": final_conv_id,
                        "usage": final_usage,
                    },
                )
            except asyncio.CancelledError:
                raise
            except (CliExecutionError, Exception) as exc:
                partial_text = "".join(chunks).strip()
                if partial_text and not persisted:
                    store.append_message(
                        canonical,
                        role="user",
                        content=user_text,
                        selected_quote=req.selected_quote,
                        conversation_id=final_conv_id,
                    )
                    store.append_message(
                        canonical,
                        role="assistant",
                        content=partial_text + "\n\n> *[提示：生成超时或中断，以上为已输出部分]*",
                        selected_quote=None,
                        conversation_id=final_conv_id,
                    )
                    persisted = True
                yield _format_sse("error", {"error": str(exc)})
            finally:
                if producer_task is not None and not producer_task.done():
                    producer_task.cancel()
                    try:
                        await producer_task
                    except (asyncio.CancelledError, Exception):
                        pass
                if cli_stream is not None and hasattr(cli_stream, "aclose"):
                    try:
                        await cli_stream.aclose()
                    except Exception:
                        pass

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/trigger-digest", dependencies=[Depends(require_token)])
    async def trigger_digest(
        body: TriggerDigestRequest | None = None,
    ) -> JSONResponse:
        if app.state.digest_state["running"]:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "ok": False,
                    "detail": "Daily digest is already running",
                    "status": app.state.digest_state,
                },
            )

        script_path = root / "scripts" / "daily_digest.py"
        if not script_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Digest script not found: {script_path}",
            )

        log_path = root / "cache" / "logs" / "trigger_digest.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = [sys.executable, str(script_path)]
        if body is not None:
            if body.date:
                cmd.extend(["--date", body.date])
            if body.dry_run:
                cmd.append("--dry-run")
            if body.force:
                cmd.append("--force")
            if body.skip_git or body.no_push:
                cmd.append("--skip-git")
            if body.max_papers is not None:
                cmd.extend(["--max-papers", str(body.max_papers)])

        app.state.digest_state.update(
            {
                "running": True,
                "pid": None,
                "started_at": _utc_now_iso(),
                "finished_at": None,
                "exit_code": None,
                "log_path": str(log_path),
                "error": None,
            }
        )

        async def _run_digest_bg() -> None:
            log_fh = log_path.open("w", encoding="utf-8")
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=log_fh,
                    stderr=log_fh,
                    cwd=str(root),
                )
                app.state.digest_state["pid"] = proc.pid
                rc = await proc.wait()
                app.state.digest_state["exit_code"] = rc
                if rc != 0:
                    app.state.digest_state["error"] = f"Exited with code {rc}"
            except Exception as exc:
                app.state.digest_state["error"] = str(exc)
            finally:
                log_fh.close()
                app.state.digest_state["running"] = False
                app.state.digest_state["finished_at"] = _utc_now_iso()

        app.state.digest_task = asyncio.create_task(_run_digest_bg())
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={
                "ok": True,
                "running": app.state.digest_state["running"],
                "last_exit_code": app.state.digest_state["exit_code"],
                "last_error": app.state.digest_state["error"],
                "status": app.state.digest_state,
            },
        )

    @app.get("/api/digest-status", dependencies=[Depends(require_token)])
    async def digest_status() -> dict[str, Any]:
        log_tail = ""
        log_path = Path(app.state.digest_state["log_path"])
        if log_path.is_file():
            try:
                text = log_path.read_text(encoding="utf-8", errors="replace")
                log_tail = text[-4000:]
            except Exception:
                log_tail = ""
        return {
            "ok": True,
            **app.state.digest_state,
            "last_exit_code": app.state.digest_state["exit_code"],
            "last_error": app.state.digest_state["error"],
            "status": "running" if app.state.digest_state["running"] else "completed",
            "log_tail": log_tail,
        }

    return app


app = create_app()


def main() -> None:
    import uvicorn

    cfg = load_app_config()
    bridge_cfg = cfg.get("bridge", {})
    host = str(bridge_cfg.get("host", "127.0.0.1"))
    port = int(bridge_cfg.get("port", 8765))
    env_file = PROJECT_ROOT / ".env"
    ensure_bridge_token(env_file)
    print(
        f"[embodied-paper-bridge] Starting on http://{host}:{port} "
        f"(BRIDGE_TOKEN loaded from {env_file})"
    )
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
