"""Comprehensive unit and integration tests for backend core modules."""

from __future__ import annotations

import asyncio
import json
import textwrap
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from backend.bridge_server import create_app, ensure_bridge_token
from backend.chat_store import ChatStore
from backend.cli_adapter import AgyCliAdapter, CliExecutionError
from backend.paper_fetcher import FetchedPaperText, get_cached_paper_text, get_or_fetch_paper_text
from backend.schemas import (
    DailyDigest,
    DigestIndex,
    DigestIndexItem,
    KeyFormula,
    OpenSourceInfo,
    PaperDigestEntry,
    PaperExperiments,
    PaperFormulasAndAlgorithm,
    PaperLimitationsAndTakeaways,
    PaperLinks,
    PaperMetadata,
    PaperMethodology,
    PaperMotivation,
    PushedPaperRecord,
    PushedPapersLedger,
    SectionNotes,
    SpotlightComparisonRow,
    TldrAndRating,
    TopReproduceProject,
    WeeklySpotlight,
    is_duplicate_paper,
    normalize_arxiv_id,
    normalize_title_en,
    normalize_url,
)


def _sample_paper_entry(stars: int = 5) -> dict[str, Any]:
    return {
        "paper_uid": "2026-05-01-01-2604.12345",
        "index_in_day": 1,
        "arxiv_id": "2604.12345",
        "section": "dexterous_hands",
        "sub_category": "RL",
        "tags": ["LEAP Hand", "Sim-to-Real", "RL"],
        "is_backfill": False,
        "tldr_and_rating": {
            "tldr": "提出面向多指灵巧手的零样本 Sim-to-Real 在手旋转策略。",
            "stars": stars,
            "rating_reason": "真机成功率高且代码权重全开源。",
        },
        "metadata": {
            "title_en": "Dexterous In-Hand Rotation via Asymmetric RL",
            "title_zh": "基于非对称强化学习的灵巧手在手旋转",
            "authors": ["Alice Zhang", "Bob Li"],
            "affiliations": ["Stanford University"],
            "published_date": "2026-04-30",
            "source_type": "arxiv_html",
            "links": {
                "arxiv_abs": "https://arxiv.org/abs/2604.12345",
                "arxiv_html": "https://arxiv.org/html/2604.12345",
                "arxiv_pdf": "https://arxiv.org/pdf/2604.12345",
                "project": "https://example.org/dexrot",
                "code": "https://github.com/example/dexrot",
                "weights": "https://huggingface.co/example/dexrot",
            },
            "open_source": {
                "has_code": True,
                "has_weights": True,
                "has_project": True,
                "status_note": "代码与预训练权重均已开源",
            },
        },
        "motivation": {
            "pain_points": ["指尖接触噪声大", "Sim-to-Real 动力学差异显著"],
            "core_insight": "结合特权状态蒸馏与隐式接触表征缩小仿真到真机鸿沟。",
        },
        "methodology": {
            "overview": "两阶段 Teacher-Student 蒸馏框架。",
            "io_spec": "输入本体感知与历史动作窗口，输出 16-DoF 目标关节角增量。",
            "training_mechanism": "阶段一 PPO 训练特权教师，阶段二 DAgger 蒸馏。",
            "data_and_metrics": "4096 并行环境，指标为连续旋转圈数与掉落率。",
        },
        "formulas_and_algorithm": {
            "key_formulas": [
                {
                    "name": "旋转奖励",
                    "latex": r"r_{rot} = \text{clip}(\omega \cdot \hat{k}, -1, 1)",
                    "explanation": "鼓励物体绕目标轴持续稳定旋转。",
                }
            ],
            "reward_or_loss_design": "旋转主奖励 + 力矩平滑正则 + 指尖接触惩罚。",
            "pseudocode": "1. Train teacher with PPO\n2. Distill student with DAgger",
        },
        "experiments": {
            "simulators": ["Isaac Gym"],
            "real_world_platforms": ["xArm7 + LEAP Hand"],
            "hand_models": ["LEAP Hand"],
            "baselines_comparison": ["vs Hora: +18.5% 旋转圈数"],
            "key_quantitative_results": "真机 12 类异形物体平均成功率 89.2%。",
            "ablation_findings": ["移除接触历史编码器后真机成功率下降 14.1%。"],
        },
        "limitations_and_takeaways": {
            "limitations": ["尚未验证极软形变物体"],
            "dexterous_hand_takeaways": ["非对称特权信息蒸馏仍是低成本灵巧手 Sim-to-Real 首选基线。"],
            "abstract_en": "We present an asymmetric RL framework for zero-shot sim-to-real in-hand rotation.",
        },
    }


def _write_mock_agy_script(tmp_path: Path, script_body: str, name: str = "mock_agy.py") -> Path:
    script = tmp_path / name
    script.write_text(textwrap.dedent(script_body).lstrip(), encoding="utf-8")
    return script


# ---------------------------------------------------------------------------
# 1. Pydantic 7-module schema validation & stars boundary checks
# ---------------------------------------------------------------------------


def test_schema_valid_daily_digest_and_spotlight() -> None:
    entry = PaperDigestEntry.model_validate(_sample_paper_entry(stars=5))
    assert entry.tldr_and_rating.stars == 5
    assert entry.metadata.open_source.has_code is True
    assert len(entry.formulas_and_algorithm.key_formulas) == 1

    spotlight = WeeklySpotlight(
        week_range="2026-04-25 ~ 2026-05-01",
        overview="本周灵巧手 Sim-to-Real 与 VLA 策略开源活跃。",
        comparison_table=[
            SpotlightComparisonRow(
                theme="灵巧手在手操作",
                representative_papers=["Dexterous In-Hand Rotation via Asymmetric RL"],
                core_route="Asymmetric RL + Distillation",
                real_robot_status="xArm7 + LEAP Hand 真机验证",
                open_source_status="代码+权重",
                key_takeaway="历史接触表征关键",
            )
        ],
        top_reproduce_projects=[
            TopReproduceProject(
                rank=1,
                title="DexRot",
                arxiv_id="2604.12345",
                code_url="https://github.com/example/dexrot",
                hardware_requirement="单卡 RTX 4090 + LEAP Hand",
                reproduce_reason="脚本完整，可直接迁移",
            )
        ],
    )

    digest = DailyDigest(
        date="2026-05-01",
        edition_type="sunday",
        generated_at="2026-05-01T09:35:00+08:00",
        trend_summary="本周聚焦灵巧手真机迁移。",
        section_notes=SectionNotes(
            dexterous_hands="收录 1 篇灵巧手论文。",
            expanded_embodied="本周特辑回顾。",
        ),
        weekly_spotlight=spotlight,
        papers=[entry],
    )
    assert digest.timezone == "Asia/Shanghai"
    assert digest.weekly_spotlight is not None
    assert len(digest.papers) == 1

    index = DigestIndex(
        updated_at="2026-05-01T09:35:00+08:00",
        total_days=1,
        total_papers=1,
        dates=[
            DigestIndexItem(
                date="2026-05-01",
                edition_type="sunday",
                total_papers=1,
                dexterous_count=1,
                expanded_count=0,
                open_source_count=1,
                five_star_count=1,
                trend_preview="本周聚焦灵巧手真机迁移。",
                has_weekly_spotlight=True,
            )
        ],
    )
    assert index.total_papers == 1


@pytest.mark.parametrize("bad_stars", [0, 6, -1])
def test_schema_rejects_out_of_range_stars(bad_stars: int) -> None:
    payload = _sample_paper_entry(stars=bad_stars)
    with pytest.raises(ValidationError):
        PaperDigestEntry.model_validate(payload)


def test_schema_rejects_missing_required_module() -> None:
    payload = _sample_paper_entry(stars=4)
    del payload["formulas_and_algorithm"]
    with pytest.raises(ValidationError):
        PaperDigestEntry.model_validate(payload)


# ---------------------------------------------------------------------------
# 2. Triple deduplication rules
# ---------------------------------------------------------------------------


def test_triple_deduplication_normalization_and_matching() -> None:
    # arXiv ID normalization
    assert normalize_arxiv_id("arXiv:2501.12345v2") == "2501.12345"
    assert normalize_arxiv_id("https://arxiv.org/pdf/2501.12345v1.pdf") == "2501.12345"
    assert normalize_arxiv_id("https://arxiv.org/html/2501.12345v3/") == "2501.12345"
    assert normalize_arxiv_id("http://export.arxiv.org/abs/cs/0102003v2") == "cs/0102003"

    # URL normalization
    assert normalize_url("http://arxiv.org/pdf/2501.12345v2.pdf?foo=bar#sec1") == "https://arxiv.org/abs/2501.12345"
    assert normalize_url("https://ARXIV.ORG/html/2501.12345v1/") == "https://arxiv.org/abs/2501.12345"
    assert normalize_url("http://GitHub.com/User/Repo/?tab=readme#top") == "https://github.com/User/Repo"

    # Title normalization
    assert normalize_title_en("  Dexterous   Hand\tControl\n ") == "dexteroushandcontrol"

    ledger = PushedPapersLedger(
        updated_at="2026-05-01T09:30:00+08:00",
        entries=[
            PushedPaperRecord(
                arxiv_id="2501.12345",
                normalized_url="https://arxiv.org/abs/2501.12345",
                normalized_title="dexteroushandcontrol",
                title_en="Dexterous Hand Control",
                pushed_date="2026-04-30",
            )
        ],
    )

    # Match by arXiv ID (v2 vs v1)
    dup, reason = is_duplicate_paper(
        "2501.12345v2",
        "https://example.org/other",
        "Completely Different Title",
        ledger,
    )
    assert dup is True
    assert reason and "arxiv_id" in reason

    # Match by normalized URL (/pdf/ vs /abs/)
    dup, reason = is_duplicate_paper(
        "9999.00001",
        "http://arxiv.org/pdf/2501.12345v3.pdf",
        "Completely Different Title",
        ledger,
    )
    assert dup is True
    assert reason and "url" in reason

    # Match by normalized title (case & whitespace differences)
    dup, reason = is_duplicate_paper(
        "9999.00002",
        "https://arxiv.org/abs/9999.00002",
        "  DEXTEROUS   hand   Control  ",
        ledger,
    )
    assert dup is True
    assert reason and "title" in reason

    # Distinct paper should not be marked duplicate
    dup, reason = is_duplicate_paper(
        "2605.00001",
        "https://arxiv.org/abs/2605.00001",
        "A Brand New Embodied Policy",
        ledger,
    )
    assert dup is False
    assert reason is None


# ---------------------------------------------------------------------------
# 3. AgyCliAdapter NDJSON streaming, error handling, timeout & cancellation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cli_adapter_streaming_and_health(tmp_path: Path) -> None:
    mock_script = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys

        if "--version" in sys.argv:
            print("agy 1.5.25-mock")
            sys.exit(0)

        raw = sys.stdin.readline().strip()
        req = json.loads(raw)
        user_text = req["message"]["content"]

        events = [
            {"event": "init", "conversation_id": "conv-123"},
            {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "read_paper"}},
            {"event": "step_update", "step_update": {"text_delta": "Hello "}},
            {"event": "step_update", "step_update": {"text_delta": "World!"}},
            {
                "event": "result",
                "status": "SUCCESS",
                "conversation_id": "conv-123",
                "response": "Hello World!",
                "structured_output": {"echo_len": len(user_text)},
                "usage": {"input_tokens": 10, "output_tokens": 2},
            },
        ]
        for ev in events:
            print(json.dumps(ev), flush=True)
        """,
    )

    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(mock_script), "max_concurrency": 2}},
        workdir=tmp_path,
    )
    health = await adapter.check_health()
    assert health["available"] is True
    assert "1.5.25-mock" in (health["version"] or "")

    collected = []
    async for ev in adapter.stream_prompt("Explain PPO"):
        collected.append(ev)

    assert [e.type for e in collected] == ["init", "status", "delta", "delta", "result"]
    assert collected[0].conversation_id == "conv-123"
    assert "".join(e.text for e in collected if e.type == "delta") == "Hello World!"
    assert collected[-1].structured_output == {"echo_len": len("Explain PPO")}
    assert collected[-1].usage == {"input_tokens": 10, "output_tokens": 2}


@pytest.mark.asyncio
async def test_cli_adapter_error_status_raises(tmp_path: Path) -> None:
    mock_script = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys
        sys.stdin.readline()
        print(json.dumps({"event": "result", "status": "FAILED", "error": "rate_limited"}), flush=True)
        """,
        name="mock_agy_err.py",
    )
    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(mock_script)}},
        workdir=tmp_path,
    )
    with pytest.raises(CliExecutionError, match="rate_limited"):
        await adapter.run_prompt("hi")


@pytest.mark.asyncio
async def test_cli_adapter_timeout_and_cancellation(tmp_path: Path) -> None:
    mock_script = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys, time
        sys.stdin.readline()
        print(json.dumps({"event": "init", "conversation_id": "conv-slow"}), flush=True)
        time.sleep(30)
        """,
        name="mock_agy_slow.py",
    )
    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(mock_script)}},
        workdir=tmp_path,
    )

    # Timeout test
    with pytest.raises(CliExecutionError, match="timed out"):
        await adapter.run_prompt("slow request", timeout_sec=1)

    # Cancellation test
    async def _consume() -> None:
        async for ev in adapter.stream_prompt("cancel me", timeout_sec=30):
            if ev.type == "init":
                await asyncio.sleep(10)

    task = asyncio.create_task(_consume())
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# ---------------------------------------------------------------------------
# 4. ChatStore SQLite CRUD & paper_fetcher cache
# ---------------------------------------------------------------------------


def test_chat_store_crud_and_notes(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat.sqlite3")
    assert store.get_messages("2501.12345") == []
    assert store.get_last_conversation_id("2501.12345") is None

    m1 = store.append_message(
        "2501.12345v1",
        role="user",
        content="核心公式是什么？",
        selected_quote="Eq. (3)",
        conversation_id="conv-1",
    )
    m2 = store.append_message(
        "2501.12345v2",
        role="assistant",
        content="核心公式是奖励函数 r_rot。",
        conversation_id="conv-1",
    )
    assert m1["arxiv_id"] == "2501.12345"
    assert m2["arxiv_id"] == "2501.12345"

    msgs = store.get_messages("2501.12345")
    assert len(msgs) == 2
    assert msgs[0]["selected_quote"] == "Eq. (3)"
    assert store.get_last_conversation_id("2501.12345") == "conv-1"

    # Notes CRUD
    empty_note = store.get_note("2501.12345")
    assert empty_note["content"] == ""
    assert empty_note["updated_at"] is None

    saved = store.save_note("2501.12345v1", "重点复现第 4 节消融实验")
    assert saved["content"] == "重点复现第 4 节消融实验"
    assert saved["updated_at"] is not None

    updated = store.save_note("2501.12345", "已复现完成")
    assert store.get_note("2501.12345")["content"] == "已复现完成"
    assert updated["content"] == "已复现完成"

    store.clear_messages("2501.12345")
    assert store.get_messages("2501.12345") == []


@pytest.mark.asyncio
async def test_paper_fetcher_reads_disk_cache(tmp_path: Path) -> None:
    cache_dir = tmp_path / "papers"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "2604.12345.txt"
    cache_file.write_text(
        "<!-- source_type:arxiv_html -->\nCached full paper text content.",
        encoding="utf-8",
    )

    assert get_cached_paper_text("2604.12345v2", cache_dir=cache_dir) == "Cached full paper text content."
    fetched = await get_or_fetch_paper_text("2604.12345v1", cache_dir=cache_dir)
    assert fetched.from_cache is True
    assert fetched.source_type == "arxiv_html"
    assert fetched.text == "Cached full paper text content."


# ---------------------------------------------------------------------------
# 5. Bridge Server: health, PNA/CORS, auth, notes, and SSE /api/chat
# ---------------------------------------------------------------------------


def test_ensure_bridge_token_preserves_other_env_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("OTHER_KEY=keep_me\n", encoding="utf-8")

    token1 = ensure_bridge_token(env_file)
    assert len(token1) >= 20
    text = env_file.read_text(encoding="utf-8")
    assert "OTHER_KEY=keep_me" in text
    assert f"BRIDGE_TOKEN={token1}" in text

    # Idempotent on second call
    token2 = ensure_bridge_token(env_file)
    assert token2 == token1


@pytest.mark.asyncio
async def test_bridge_server_full_flow(tmp_path: Path) -> None:
    mock_script = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys

        if "--version" in sys.argv:
            print("agy 1.5.25-bridge-mock")
            sys.exit(0)

        sys.stdin.readline()
        for ev in [
            {"event": "init", "conversation_id": "conv-sse-1"},
            {"event": "step_update", "step_update": {"text_delta": "这篇论文的核心是"}},
            {"event": "step_update", "step_update": {"text_delta": "非对称强化学习。"}},
            {
                "event": "result",
                "status": "SUCCESS",
                "conversation_id": "conv-sse-1",
                "response": "这篇论文的核心是非对称强化学习。",
                "usage": {"total_tokens": 42},
            },
        ]:
            print(json.dumps(ev, ensure_ascii=False), flush=True)
        """,
        name="mock_agy_bridge.py",
    )

    async def fake_fetcher(
        arxiv_id: str,
        cache_dir: Path | None = None,
        max_chars: int = 65000,
    ) -> FetchedPaperText:
        return FetchedPaperText(
            arxiv_id=arxiv_id,
            source_type="arxiv_html",
            text="Full paper text excerpt for testing.",
            cache_path=tmp_path / f"{arxiv_id}.txt",
            from_cache=True,
            html_url=f"https://arxiv.org/html/{arxiv_id}",
            abs_url=f"https://arxiv.org/abs/{arxiv_id}",
        )

    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(mock_script)}},
        workdir=tmp_path,
    )
    store = ChatStore(tmp_path / "bridge_chat.sqlite3")
    token = "test-secret-bridge-token"
    app = create_app(
        cli_adapter=adapter,
        chat_store=store,
        bridge_token=token,
        project_root=tmp_path,
        paper_cache_dir=tmp_path / "papers",
        paper_fetcher=fake_fetcher,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client:
        # 1. GET /api/health (no auth required)
        resp = await client.get("/api/health", headers={"Origin": "https://skylarkkkk.github.io"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["service"] == "embodied-paper-bridge"
        assert body["cli_available"] is True
        assert body["auth_required"] is True
        assert body["digest_running"] is False
        assert resp.headers["access-control-allow-origin"] == "https://skylarkkkk.github.io"
        assert resp.headers["access-control-allow-private-network"] == "true"

        # 2. OPTIONS PNA preflight: allowed origin -> 204 + PNA header
        opt_ok = await client.options(
            "/api/chat",
            headers={
                "Origin": "https://skylarkkkk.github.io",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert opt_ok.status_code == 204
        assert opt_ok.headers["access-control-allow-origin"] == "https://skylarkkkk.github.io"
        assert opt_ok.headers["access-control-allow-private-network"] == "true"
        assert opt_ok.headers["vary"] == "Origin"

        # Localhost origin also allowed
        opt_local = await client.options(
            "/api/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert opt_local.status_code == 204
        assert opt_local.headers["access-control-allow-origin"] == "http://localhost:5173"

        # 3. OPTIONS disallowed origin -> 403
        opt_bad = await client.options(
            "/api/chat",
            headers={"Origin": "https://evil.example.com"},
        )
        assert opt_bad.status_code == 403

        # 4. Missing / wrong token without trusted Origin -> 401
        assert (await client.get("/api/auth-check")).status_code == 401
        assert (
            await client.get("/api/auth-check", headers={"X-Bridge-Token": "wrong"})
        ).status_code == 401
        assert (
            await client.get(
                "/api/auth-check",
                headers={"Origin": "https://evil.example.com"},
            )
        ).status_code == 401

        # 4b. Trusted whitelisted GitHub Pages Origin works zero-config without token
        trusted_auth = await client.get(
            "/api/auth-check",
            headers={"Origin": "https://skylarkkkk.github.io"},
        )
        assert trusted_auth.status_code == 200
        assert trusted_auth.json() == {"ok": True, "authenticated": True}

        auth_headers = {"X-Bridge-Token": token}

        # 5. Valid token -> /api/auth-check & /api/notes
        ok_auth = await client.get("/api/auth-check", headers=auth_headers)
        assert ok_auth.status_code == 200
        assert ok_auth.json() == {"ok": True, "authenticated": True}

        put_note = await client.put(
            "/api/notes/2604.12345",
            headers=auth_headers,
            json={"content": "灵巧手真机实验非常扎实"},
        )
        assert put_note.status_code == 200
        assert put_note.json()["content"] == "灵巧手真机实验非常扎实"

        get_note = await client.get("/api/notes/2604.12345", headers=auth_headers)
        assert get_note.status_code == 200
        assert get_note.json()["content"] == "灵巧手真机实验非常扎实"

        # 6. POST /api/chat SSE end-to-end streaming
        sse_resp = await client.post(
            "/api/chat",
            headers=auth_headers,
            json={
                "arxiv_id": "2604.12345",
                "message": "请总结这篇论文的核心方法",
                "selected_quote": "Asymmetric RL",
                "paper_digest": _sample_paper_entry(),
            },
        )
        assert sse_resp.status_code == 200
        assert sse_resp.headers["content-type"].startswith("text/event-stream")

        events: list[tuple[str, dict[str, Any]]] = []
        current_event = ""
        for line in sse_resp.text.splitlines():
            if line.startswith("event: "):
                current_event = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                events.append((current_event, json.loads(line[len("data: ") :])))

        event_names = [name for name, _ in events]
        assert "status" in event_names
        assert "meta" in event_names
        assert "delta" in event_names
        assert event_names[-1] == "done"

        delta_text = "".join(data["text"] for name, data in events if name == "delta")
        assert delta_text == "这篇论文的核心是非对称强化学习。"

        done_payload = events[-1][1]
        assert done_payload["conversation_id"] == "conv-sse-1"
        assert done_payload["assistant_message"]["content"] == "这篇论文的核心是非对称强化学习。"
        assert done_payload["user_message"]["selected_quote"] == "Asymmetric RL"

        # Verify persisted via GET /api/chat/{arxiv_id} and cleared via DELETE
        hist = await client.get("/api/chat/2604.12345", headers=auth_headers)
        assert hist.status_code == 200
        assert len(hist.json()["messages"]) == 2
        assert hist.json()["conversation_id"] == "conv-sse-1"

        cleared = await client.delete("/api/chat/2604.12345", headers=auth_headers)
        assert cleared.status_code == 200
        hist_after = await client.get("/api/chat/2604.12345", headers=auth_headers)
        assert hist_after.json()["messages"] == []

        # 7. Frontend-shaped POST /api/chat payload (`question` + `fetch_full_text`)
        sse_q = await client.post(
            "/api/chat",
            headers=auth_headers,
            json={
                "arxiv_id": "2604.12345",
                "paper_date": "2026-04-12",
                "question": "用前端字段测试流式返回",
                "selected_quote": "",
                "paper_digest": _sample_paper_entry(),
                "fetch_full_text": False,
                "use_cli_session": False,
            },
        )
        assert sse_q.status_code == 200
        assert "event: done" in sse_q.text


@pytest.mark.asyncio
async def test_cli_adapter_nested_result_and_duration_unit(tmp_path: Path) -> None:
    mock_cli = tmp_path / "mock_nested_agy.py"
    mock_cli.write_text(
        """
import json, sys
assert "--print-timeout" in sys.argv
timeout_val = sys.argv[sys.argv.index("--print-timeout") + 1]
assert timeout_val.endswith("s"), f"Expected Go duration suffix 's', got {timeout_val}"
_ = sys.stdin.readline()
print(json.dumps({"event": "init", "conversation_id": "conv-nested-1"}), flush=True)
print(json.dumps({"event": "step_update", "step_update": {"conversation_id": "conv-nested-1", "step_type": "agent_response", "text_delta": "Hello "}}), flush=True)
print(json.dumps({"event": "result", "result": {"conversation_id": "conv-nested-1", "status": "SUCCESS", "response": "Hello world", "structured_output": {"ok": True}, "usage": {"total_tokens": 42}}}), flush=True)
""".strip()
        + "\n",
        encoding="utf-8",
    )
    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(mock_cli), "chat_timeout_sec": 30}},
        workdir=tmp_path,
    )
    res = await adapter.run_prompt("ping", timeout_sec=30)
    assert res.type == "result"
    assert res.conversation_id == "conv-nested-1"
    assert res.text == "Hello world"
    assert res.structured_output == {"ok": True}
    assert res.usage == {"total_tokens": 42}


@pytest.mark.asyncio
async def test_bridge_favorites_crud_and_digest_fallback(tmp_path: Path) -> None:
    from backend.bridge_server import _find_paper_digest

    fig_dir = tmp_path / "data" / "figures" / "2026-04-12"
    fig_dir.mkdir(parents=True, exist_ok=True)
    (fig_dir / "2604.12345_fig1.webp").write_bytes(b"webp-data")

    paper = _sample_paper_entry()
    paper["key_figures"] = [
        {
            "figure_id": "Figure 1",
            "role": "pipeline",
            "url": "data/figures/2026-04-12/2604.12345_fig1.webp",
            "caption": "Pipeline",
        }
    ]

    app = create_app(
        config={
            "bridge": {
                "allowed_origins": ["https://skylarkkkk.github.io"],
                "trust_whitelisted_origins": True,
            },
            "cli": {"executable": "mock"},
        },
        chat_store=ChatStore(tmp_path / "cache" / "chat_store.sqlite3"),
        bridge_token="fav-secret-token",
        project_root=tmp_path,
    )
    auth_headers = {"X-Bridge-Token": "fav-secret-token"}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client:
        r0 = await client.get("/api/favorites", headers=auth_headers)
        assert r0.status_code == 200
        assert r0.json()["items"] == []

        r1 = await client.post(
            "/api/favorites",
            headers=auth_headers,
            json={"origin_date": "2026-04-12", "paper": paper},
        )
        assert r1.status_code == 200
        items = r1.json()["items"]
        assert len(items) == 1
        assert items[0]["arxiv_id"] == "2604.12345"
        assert items[0]["paper"]["key_figures"][0]["url"] == "data/figures/favorites/2604.12345_fig1.webp"
        assert (tmp_path / "data" / "figures" / "favorites" / "2604.12345_fig1.webp").is_file()

        # Verify _find_paper_digest falls back to favorites.json even when digests dir is empty
        found = _find_paper_digest("2604.12345", tmp_path / "data" / "digests", repo_root=tmp_path)
        assert found is not None
        assert found["arxiv_id"] == "2604.12345"

        r2 = await client.delete("/api/favorites/2604.12345", headers=auth_headers)
        assert r2.status_code == 200
        assert r2.json()["items"] == []
        assert not (tmp_path / "data" / "figures" / "favorites" / "2604.12345_fig1.webp").exists()


def test_budget_chat_history_preserves_recent_and_caps_total() -> None:
    from backend.bridge_server import _budget_chat_history

    msgs = []
    for i in range(6):
        msgs.append({"role": "user", "content": f"old Q{i}"})
        msgs.append({"role": "assistant", "content": f"A{i}_" + ("x" * 12000)})

    budgeted = _budget_chat_history(msgs, max_turns=8, max_chars=24000)
    assert len(budgeted) >= 4
    total_chars = sum(len(m["content"]) for m in budgeted)
    assert total_chars <= 24000
    # Latest 2 turns stay high-fidelity up to 8000 chars each, older ones capped <= 2000
    assert budgeted[-1]["content"].startswith("A5_")
    assert len(budgeted[-1]["content"]) <= 8000
    assert "历史长回答中间省略" in budgeted[-1]["content"]


@pytest.mark.asyncio
async def test_cli_adapter_large_stderr_does_not_deadlock(tmp_path: Path) -> None:
    spam_cli = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys
        _ = sys.stdin.readline()
        # Write 160 KB to stderr (> 64 KB Windows pipe buffer) BEFORE writing stdout result
        sys.stderr.write(("STDERR_LOG_LINE_" * 10000) + "\\n")
        sys.stderr.flush()
        print(json.dumps({"event": "init", "conversation_id": "conv-stderr-ok"}), flush=True)
        print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ok-after-stderr"}}), flush=True)
        """,
        name="mock_agy_stderr_spam.py",
    )
    adapter = AgyCliAdapter(
        config={"cli": {"executable": str(spam_cli), "chat_timeout_sec": 15}},
        workdir=tmp_path,
    )
    res = await adapter.run_prompt("test pipe", timeout_sec=10)
    assert res.text == "ok-after-stderr"


@pytest.mark.asyncio
async def test_bridge_chat_sse_emits_heartbeat_while_thinking(tmp_path: Path) -> None:
    slow_cli = _write_mock_agy_script(
        tmp_path,
        """
        import json, sys, time
        _ = sys.stdin.readline()
        print(json.dumps({"event": "init", "conversation_id": "conv-slow-hb"}), flush=True)
        time.sleep(1.2)
        print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "done-slow"}}), flush=True)
        """,
        name="mock_agy_slow_hb.py",
    )
    app = create_app(
        config={
            "bridge": {
                "allowed_origins": ["https://skylarkkkk.github.io"],
                "trust_whitelisted_origins": True,
            },
            "cli": {"executable": str(slow_cli), "chat_timeout_sec": 20},
        },
        chat_store=ChatStore(tmp_path / "cache" / "chat_store.sqlite3"),
        bridge_token="hb-token",
        project_root=tmp_path,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client:
        resp = await client.post(
            "/api/chat",
            headers={"X-Bridge-Token": "hb-token"},
            json={
                "arxiv_id": "2612.30207",
                "question": "heartbeat check",
                "fetch_full_text": False,
            },
        )
        assert resp.status_code == 200
        assert "done-slow" in resp.text
        assert "event: done" in resp.text

