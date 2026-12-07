"""Unit tests for the daily digest pipeline, validator, Markdown renderer, index builder, and file lock."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest

from backend.schemas import (
    DailyDigest,
    DigestIndex,
    PaperDigestEntry,
    PushedPaperRecord,
    PushedPapersLedger,
)
from scripts.daily_digest import (
    CandidatePaper,
    LockAlreadyHeldError,
    ProcessFileLock,
    SelectedPaperPlan,
    anchor_paper_entry,
    determine_edition_type,
    extract_json_from_text,
    parse_arxiv_atom_feed,
    rebuild_digest_index,
    render_digest_markdown,
    update_pushed_papers_ledger,
)
from scripts.validate_digest import main as validate_cli_main
from scripts.validate_digest import validate_digest_data


def _make_paper(
    *,
    arxiv_id: str = "2504.10001",
    index_in_day: int = 1,
    section: str = "dexterous_hands",
    title_en: str = "DexPolicy: Tactile In-Hand Manipulation via Diffusion",
    stars: int = 5,
    code_url: str | None = "https://github.com/example/dexpolicy",
) -> dict[str, Any]:
    return {
        "paper_uid": f"2026-04-10-{arxiv_id}",
        "index_in_day": index_in_day,
        "arxiv_id": arxiv_id,
        "section": section,
        "sub_category": "In-Hand Manipulation",
        "tags": ["Dexterous Hand", "Diffusion Policy", "Tactile"],
        "is_backfill": False,
        "tldr_and_rating": {
            "tldr": "提出结合触觉反馈的扩散策略，在 Allegro Hand 上实现高成功率手内旋转。",
            "stars": stars,
            "rating_reason": "真机验证充分，开源代码完整，对多指灵巧手触觉闭环有直接参考价值。",
        },
        "metadata": {
            "title_en": title_en,
            "title_zh": "DexPolicy：基于扩散模型的触觉手内操作策略",
            "authors": ["Alice Zhang", "Bob Li"],
            "affiliations": ["Stanford University"],
            "published_date": "2026-04-09",
            "source_type": "arxiv_html",
            "links": {
                "arxiv_abs": f"https://arxiv.org/abs/{arxiv_id}",
                "arxiv_html": f"https://arxiv.org/html/{arxiv_id}",
                "arxiv_pdf": f"https://arxiv.org/pdf/{arxiv_id}",
                "project": "https://example.github.io/dexpolicy",
                "code": code_url,
                "weights": None,
            },
            "open_source": {
                "has_code": bool(code_url),
                "has_weights": False,
                "has_project": True,
                "status_note": "已开源训练与真机推理代码" if code_url else "暂未开源",
            },
        },
        "motivation": {
            "pain_points": ["纯视觉策略在严重遮挡下难以感知手指接触力变化。"],
            "core_insight": "将低维触觉接触图与本体感知对齐后注入 Diffusion Policy 条件编码器。",
        },
        "methodology": {
            "overview": "双流特征编码器融合视觉点云与 16 路指尖触觉读数，输出未来 H 步关节目标。",
            "io_spec": "输入：点云 + 16-DoF 关节角 + 触觉力矩；输出：H=8 步关节位置增量。",
            "training_mechanism": "在 Isaac Gym 中通过教师-学生蒸馏并加入域随机化。",
            "data_and_metrics": "评估 20 类不规则物体连续旋转圈数与掉落率。",
        },
        "formulas_and_algorithm": {
            "key_formulas": [
                {
                    "name": "Diffusion Denoising Loss",
                    "latex": r"\mathcal{L}_{\text{diff}} = \mathbb{E}_{t,\epsilon}\left[\|\epsilon - \epsilon_\theta(a_t, o, \tau, t)\|_2^2\right]",
                    "explanation": "以观测 o 与触觉表征 tau 为条件预测噪声残差。",
                }
            ],
            "reward_or_loss_design": "结合旋转角速度奖励与指尖接触力平滑惩罚。",
            "pseudocode": "for step in rollout:\n  obs = fuse(pointcloud, proprio, tactile)\n  action_chunk = denoise(obs)\n  execute(action_chunk[0])",
        },
        "experiments": {
            "simulators": ["Isaac Gym"],
            "real_world_platforms": ["Franka FR3 + Allegro Hand"],
            "hand_models": ["Allegro Hand"],
            "baselines_comparison": ["PPO-Vision", "ACT"],
            "key_quantitative_results": "真机平均连续旋转 4.8 圈，较纯视觉基线提升 32.5%。",
            "ablation_findings": ["移除触觉分支后掉落率上升 24%。"],
        },
        "limitations_and_takeaways": {
            "limitations": ["对极细小物体仍受限于传感器空间分辨率。"],
            "dexterous_hand_takeaways": ["触觉特征在高频控制环中可采用轻量化 MLP 降维。"],
            "abstract_en": "We present DexPolicy, a tactile-conditioned diffusion policy for in-hand manipulation.",
        },
    }


def _make_digest(
    *,
    date_str: str = "2026-04-10",
    edition_type: str = "weekday",
    papers: list[dict[str, Any]] | None = None,
    weekly_spotlight: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "date": date_str,
        "timezone": "Asia/Shanghai",
        "edition_type": edition_type,
        "generated_at": f"{date_str}T09:30:00+08:00",
        "trend_summary": "今日灵巧手触觉扩散策略与双臂 Sim2Real 迁移均有显著进展。",
        "section_notes": {
            "dexterous_hands": "覆盖 1 篇多指灵巧手触觉手内操作论文。",
            "expanded_embodied": "覆盖 1 篇具身操作策略论文。",
        },
        "weekly_spotlight": weekly_spotlight,
        "papers": papers if papers is not None else [_make_paper()],
    }


def _make_spotlight() -> dict[str, Any]:
    return {
        "week_range": "2026-04-06 ~ 2026-04-12",
        "overview": "本周灵巧手方向聚焦触觉融合与高频闭环控制，具身方向聚焦统一 VLA 动作表示。",
        "comparison_table": [
            {
                "theme": "触觉灵巧操作",
                "representative_papers": ["2504.10001"],
                "core_route": "Tactile + Diffusion Policy",
                "real_robot_status": "Allegro Hand 真机验证",
                "open_source_status": "代码开源",
                "key_takeaway": "低维触觉编码显著降低手内操作掉落率。",
            }
        ],
        "top_reproduce_projects": [
            {
                "rank": 1,
                "title": "DexPolicy: Tactile In-Hand Manipulation via Diffusion",
                "arxiv_id": "2504.10001",
                "code_url": "https://github.com/example/dexpolicy",
                "hardware_requirement": "单卡 RTX 4090 + Allegro Hand",
                "reproduce_reason": "代码结构清晰、仿真到真机脚本完整。",
            }
        ],
    }


# ---------------------------------------------------------------------------
# validate_digest.py tests
# ---------------------------------------------------------------------------


def test_validate_digest_passes_valid_weekday() -> None:
    digest = _make_digest()
    ok, errors = validate_digest_data(digest, ledger=PushedPapersLedger(updated_at="", entries=[]))
    assert ok is True
    assert errors == []


def test_validate_digest_catches_missing_module_fields() -> None:
    digest = _make_digest()
    paper = digest["papers"][0]
    paper["tldr_and_rating"]["tldr"] = "   "
    paper["motivation"]["pain_points"] = []
    paper["formulas_and_algorithm"]["key_formulas"] = []
    paper["formulas_and_algorithm"]["pseudocode"] = "even non-empty pseudocode cannot replace formula"
    paper["limitations_and_takeaways"]["abstract_en"] = ""

    ok, errors = validate_digest_data(digest, strict_dedup=False)
    assert ok is False
    joined = "\n".join(errors)
    assert "tldr_and_rating.tldr" in joined
    assert "motivation.pain_points" in joined
    assert "formulas_and_algorithm" in joined
    assert "abstract_en" in joined


def test_validate_digest_catches_bad_urls() -> None:
    digest = _make_digest()
    digest["papers"][0]["metadata"]["links"]["code"] = "ftp://invalid-scheme.example/repo"
    digest["papers"][0]["metadata"]["links"]["project"] = "not a url"

    ok, errors = validate_digest_data(digest, strict_dedup=False)
    assert ok is False
    joined = "\n".join(errors)
    assert "metadata.links.code" in joined
    assert "metadata.links.project" in joined


def test_validate_digest_catches_out_of_range_stars() -> None:
    digest_high = _make_digest()
    digest_high["papers"][0]["tldr_and_rating"]["stars"] = 6
    ok, errors = validate_digest_data(digest_high, strict_dedup=False)
    assert ok is False
    assert errors

    digest_bool = _make_digest()
    digest_bool["papers"][0]["tldr_and_rating"]["stars"] = True
    ok_b, errors_b = validate_digest_data(digest_bool, strict_dedup=False)
    assert ok_b is False
    assert any("strict integer" in e or "stars" in e for e in errors_b)


def test_validate_digest_catches_within_day_triple_duplicates() -> None:
    p1 = _make_paper(arxiv_id="2504.10001v1", index_in_day=1, title_en="Alpha Hand")
    p2 = _make_paper(arxiv_id="2504.10001v2", index_in_day=2, title_en="Beta Hand")
    ok, errors = validate_digest_data(_make_digest(papers=[p1, p2]), strict_dedup=False)
    assert ok is False
    assert any("duplicate arxiv_id" in e for e in errors)

    p3 = _make_paper(arxiv_id="2504.10002", index_in_day=1, title_en="Same   Title  Here")
    p4 = _make_paper(arxiv_id="2504.10003", index_in_day=2, title_en="same title here")
    ok2, errors2 = validate_digest_data(_make_digest(papers=[p3, p4]), strict_dedup=False)
    assert ok2 is False
    assert any("duplicate normalized title_en" in e for e in errors2)


def test_validate_digest_catches_ledger_duplicates() -> None:
    ledger = PushedPapersLedger(
        updated_at="2026-04-09T09:30:00+08:00",
        entries=[
            PushedPaperRecord(
                arxiv_id="2504.10001",
                normalized_url="https://arxiv.org/abs/2504.10001",
                normalized_title="dexpolicy:tactilein-handmanipulationviadiffusion",
                title_en="DexPolicy: Tactile In-Hand Manipulation via Diffusion",
                pushed_date="2026-04-09",
            )
        ],
    )
    digest = _make_digest()
    ok_strict, errors_strict = validate_digest_data(digest, ledger=ledger, strict_dedup=True)
    assert ok_strict is False
    assert any("pushed_papers ledger" in e for e in errors_strict)

    ok_relaxed, errors_relaxed = validate_digest_data(digest, ledger=ledger, strict_dedup=False)
    assert ok_relaxed is True
    assert errors_relaxed == []


def test_validate_digest_sunday_spotlight_rules() -> None:
    sunday_missing = _make_digest(date_str="2026-04-12", edition_type="sunday", weekly_spotlight=None)
    ok, errors = validate_digest_data(sunday_missing, strict_dedup=False)
    assert ok is False
    assert any("weekly_spotlight" in e for e in errors)

    bad_spot = copy.deepcopy(_make_spotlight())
    bad_spot["comparison_table"] = []
    bad_spot["top_reproduce_projects"] = []
    sunday_empty = _make_digest(date_str="2026-04-12", edition_type="sunday", weekly_spotlight=bad_spot)
    ok2, errors2 = validate_digest_data(sunday_empty, strict_dedup=False)
    assert ok2 is False
    assert any("comparison_table" in e for e in errors2)
    assert any("top_reproduce_projects" in e for e in errors2)

    sunday_ok = _make_digest(
        date_str="2026-04-12",
        edition_type="sunday",
        weekly_spotlight=_make_spotlight(),
    )
    ok3, errors3 = validate_digest_data(sunday_ok, strict_dedup=False)
    assert ok3 is True
    assert errors3 == []


def test_validate_digest_cli_exit_codes(tmp_path: Path) -> None:
    valid_path = tmp_path / "2026-04-10.json"
    valid_path.write_text(json.dumps(_make_digest(), ensure_ascii=False), encoding="utf-8")
    assert validate_cli_main([str(valid_path), "--ignore-ledger"]) == 0

    invalid_path = tmp_path / "invalid.json"
    bad = _make_digest()
    bad["papers"][0]["tldr_and_rating"]["tldr"] = ""
    invalid_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    assert validate_cli_main([str(invalid_path), "--ignore-ledger"]) == 1


# ---------------------------------------------------------------------------
# Markdown rendering, Index rebuild, Ledger update, Fact anchoring, File lock
# ---------------------------------------------------------------------------


def test_render_digest_markdown_contains_all_sections() -> None:
    digest = DailyDigest.model_validate(
        _make_digest(
            date_str="2026-04-12",
            edition_type="sunday",
            weekly_spotlight=_make_spotlight(),
        )
    )
    md = render_digest_markdown(digest)
    assert "# 具身智能与灵巧手每日文献精读 | 2026-04-12" in md
    assert "## Weekly Spotlight (2026-04-06 ~ 2026-04-12)" in md
    assert "| 主题方向 | 代表论文 |" in md
    assert "$$" in md
    assert "```text" not in md
    assert "<summary>Original English Abstract</summary>" in md
    assert "We present DexPolicy" in md


def test_rebuild_digest_index_orders_descending_and_counts(tmp_path: Path) -> None:
    digests_dir = tmp_path / "digests"
    digests_dir.mkdir()
    index_path = tmp_path / "index.json"

    d1 = _make_digest(
        date_str="2026-04-10",
        edition_type="weekday",
        papers=[
            _make_paper(arxiv_id="2504.10001", section="dexterous_hands", stars=5, code_url="https://github.com/a/b"),
            _make_paper(arxiv_id="2504.10002", index_in_day=2, section="expanded_embodied", title_en="VLA World", stars=4, code_url=None),
        ],
    )
    d2 = _make_digest(
        date_str="2026-04-12",
        edition_type="sunday",
        papers=[_make_paper(arxiv_id="2504.10003", section="dexterous_hands", stars=5)],
        weekly_spotlight=_make_spotlight(),
    )
    (digests_dir / "2026-04-10.json").write_text(json.dumps(d1, ensure_ascii=False), encoding="utf-8")
    (digests_dir / "2026-04-12.json").write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")

    idx = rebuild_digest_index(digests_dir, index_path)
    loaded = DigestIndex.model_validate(json.loads(index_path.read_text(encoding="utf-8")))
    assert idx.total_days == 2
    assert loaded.total_papers == 3
    assert [d.date for d in loaded.dates] == ["2026-04-12", "2026-04-10"]
    assert loaded.dates[0].has_weekly_spotlight is True
    assert loaded.dates[1].dexterous_count == 1
    assert loaded.dates[1].expanded_count == 1
    assert loaded.dates[1].open_source_count == 1
    assert loaded.dates[1].five_star_count == 1


def test_update_pushed_papers_ledger_dedups_and_force_replaces(tmp_path: Path) -> None:
    ledger_path = tmp_path / "pushed_papers.json"
    digest = DailyDigest.model_validate(_make_digest(date_str="2026-04-10"))

    l1 = update_pushed_papers_ledger(digest, ledger_path, force=False)
    assert len(l1.entries) == 1
    # Second run without force should not duplicate
    l2 = update_pushed_papers_ledger(digest, ledger_path, force=False)
    assert len(l2.entries) == 1
    # Force run for same date replaces cleanly without growing
    l3 = update_pushed_papers_ledger(digest, ledger_path, force=True)
    assert len(l3.entries) == 1


def test_process_file_lock_blocks_active_and_recovers_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock_path = tmp_path / "daily_digest.lock"

    # Simulate an active other process holding the lock
    other_pid = os.getpid() + 12345
    lock_path.write_text(json.dumps({"pid": other_pid}), encoding="utf-8")
    monkeypatch.setattr("scripts.daily_digest.is_pid_running", lambda pid: pid == other_pid)

    with pytest.raises(LockAlreadyHeldError):
        with ProcessFileLock(lock_path):
            pass

    # Now simulate stale lock (dead PID) -> should auto-clean and acquire
    monkeypatch.setattr("scripts.daily_digest.is_pid_running", lambda pid: False)
    with ProcessFileLock(lock_path):
        assert lock_path.exists()
        lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
        assert lock_data["pid"] == os.getpid()
    assert not lock_path.exists()


def test_anchor_paper_entry_and_helpers() -> None:
    assert determine_edition_type("2026-04-10") == "weekday"  # Friday
    assert determine_edition_type("2026-04-11") == "saturday"
    assert determine_edition_type("2026-04-12") == "sunday"

    extracted = extract_json_from_text('Here is JSON:\n```json\n{"a": 1}\n```')
    assert extracted == {"a": 1}

    sample_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2504.99999v2</id>
        <published>2026-04-09T18:00:00Z</published>
        <title>  Dexterous   Grasping  </title>
        <summary>We release code at https://github.com/org/dexgrasp.</summary>
        <author><name>Jane Doe</name></author>
        <category term="cs.RO"/>
      </entry>
    </feed>"""
    cands = parse_arxiv_atom_feed(sample_atom, "arxiv_dexterous")
    assert len(cands) == 1
    assert cands[0].arxiv_id == "2504.99999"
    assert cands[0].github_url == "https://github.com/org/dexgrasp"

    raw_entry = PaperDigestEntry.model_validate(_make_paper(arxiv_id="wrong", code_url="not-a-url"))
    cand = CandidatePaper(
        arxiv_id="2504.99999v2",
        title="Real Verbatim Title",
        authors=["Jane Doe"],
        published="2026-04-09",
        categories=["cs.RO"],
        abstract="Real verbatim abstract text.",
        abs_url="https://arxiv.org/abs/2504.99999",
        pdf_url="https://arxiv.org/pdf/2504.99999",
        github_url="https://github.com/org/dexgrasp",
    )
    anchored = anchor_paper_entry(
        raw_entry,
        cand,
        source_type="arxiv_html",
        html_url="https://arxiv.org/html/2504.99999",
        index_in_day=1,
        target_date="2026-04-10",
        plan=SelectedPaperPlan(
            arxiv_id="2504.99999",
            section="dexterous_hands",
            sub_category="Dexterous Grasping",
        ),
    )
    assert anchored.arxiv_id == "2504.99999"
    assert anchored.metadata.title_en == "Real Verbatim Title"
    assert anchored.metadata.links.code == "https://github.com/org/dexgrasp"
    assert anchored.limitations_and_takeaways.abstract_en == "Real verbatim abstract text."


def test_prune_expired_data_removes_old_digests_and_keeps_ledger(tmp_path: Path) -> None:
    from scripts.daily_digest import prune_expired_data

    digests_dir = tmp_path / "data" / "digests"
    figures_dir = tmp_path / "data" / "figures"
    archive_dir = tmp_path / "archive"
    cache_dir = tmp_path / "cache" / "papers"
    for d in (digests_dir, figures_dir / "2026-10-01", figures_dir / "2026-12-05", archive_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)

    old_digest = _make_digest(date_str="2026-10-01", papers=[_make_paper(arxiv_id="2610.00001", title_en="Old Paper")])
    new_digest = _make_digest(date_str="2026-12-05", papers=[_make_paper(arxiv_id="2612.00002", title_en="New Paper")])
    (digests_dir / "2026-10-01.json").write_text(json.dumps(old_digest), encoding="utf-8")
    (digests_dir / "2026-12-05.json").write_text(json.dumps(new_digest), encoding="utf-8")
    (figures_dir / "2026-10-01" / "2610.00001_fig1.webp").write_bytes(b"old")
    (figures_dir / "2026-12-05" / "2612.00002_fig1.webp").write_bytes(b"new")
    (archive_dir / "2026-10-01.md").write_text("# old", encoding="utf-8")
    (archive_dir / "2026-12-05.md").write_text("# new", encoding="utf-8")

    old_cache = cache_dir / "2610.00001.txt"
    old_cache.write_text("old text", encoding="utf-8")
    old_ts = os.path.getmtime(old_cache) - 45 * 86400
    os.utime(old_cache, (old_ts, old_ts))

    ledger = {
        "updated_at": "2026-12-07T00:00:00+08:00",
        "entries": [
            {
                "arxiv_id": "2610.00001",
                "normalized_url": "https://arxiv.org/abs/2610.00001",
                "normalized_title": "oldpaper",
                "title_en": "Old Paper",
                "pushed_date": "2026-10-01",
            },
            {
                "arxiv_id": "2501.00000",
                "normalized_url": "https://arxiv.org/abs/2501.00000",
                "normalized_title": "ancientpaper",
                "title_en": "Ancient Paper",
                "pushed_date": "2025-01-01",
            },
        ],
    }
    (tmp_path / "data" / "pushed_papers.json").write_text(json.dumps(ledger), encoding="utf-8")

    removed = prune_expired_data(
        tmp_path,
        "2026-12-07",
        retention_days=30,
        ledger_retention_days=365,
    )
    assert removed["digests"] == ["2026-10-01.json"]
    assert removed["figures"] == ["2026-10-01"]
    assert removed["archives"] == ["2026-10-01.md"]
    assert removed["cache_papers"] == ["2610.00001.txt"]
    assert removed["ledger_entries"] == ["2501.00000"]

    # Recent files preserved
    assert (digests_dir / "2026-12-05.json").is_file()
    assert (figures_dir / "2026-12-05" / "2612.00002_fig1.webp").is_file()
    assert (archive_dir / "2026-12-05.md").is_file()
    # Index rebuilt with only recent date
    idx_data = json.loads((tmp_path / "data" / "index.json").read_text(encoding="utf-8"))
    assert [d["date"] for d in idx_data["dates"]] == ["2026-12-05"]
    # 2026-10-01 stays in dedup ledger (< 365 days) so it cannot be re-pushed!
    ledger_after = json.loads((tmp_path / "data" / "pushed_papers.json").read_text(encoding="utf-8"))
    assert [e["arxiv_id"] for e in ledger_after["entries"]] == ["2610.00001"]


def test_prune_expired_data_preserves_noted_papers_in_favorites(tmp_path: Path) -> None:
    from backend.chat_store import ChatStore
    from backend.favorites_store import load_favorites
    from scripts.daily_digest import prune_expired_data

    digests_dir = tmp_path / "data" / "digests"
    figures_dir = tmp_path / "data" / "figures"
    (figures_dir / "2026-10-01").mkdir(parents=True, exist_ok=True)
    digests_dir.mkdir(parents=True, exist_ok=True)

    fig_path = figures_dir / "2026-10-01" / "2610.00001_fig1.webp"
    fig_path.write_bytes(b"fake-webp-bytes")

    noted_paper = _make_paper(arxiv_id="2610.00001", title_en="Noted Dexterous Hand Paper")
    noted_paper["key_figures"] = [
        {
            "figure_id": "Figure 1",
            "role": "pipeline",
            "url": "data/figures/2026-10-01/2610.00001_fig1.webp",
            "caption": "Pipeline overview",
        }
    ]
    old_digest = _make_digest(date_str="2026-10-01", papers=[noted_paper])
    (digests_dir / "2026-10-01.json").write_text(json.dumps(old_digest, ensure_ascii=False), encoding="utf-8")

    # User wrote a local reading note for 2610.00001
    store = ChatStore(tmp_path / "cache" / "chat_store.sqlite3")
    store.save_note("2610.00001", "Important contact-implicit trick to reproduce!")

    removed = prune_expired_data(tmp_path, "2026-12-07", retention_days=30, ledger_retention_days=365)
    assert removed["digests"] == ["2026-10-01.json"]
    assert removed["figures"] == ["2026-10-01"]

    # Paper and its local figure must be permanently preserved in favorites!
    favs = load_favorites(tmp_path)
    assert len(favs.items) == 1
    assert favs.items[0].arxiv_id == "2610.00001"
    assert favs.items[0].origin_date == "2026-10-01"
    assert favs.items[0].paper.key_figures[0].url == "data/figures/favorites/2610.00001_fig1.webp"
    assert (tmp_path / "data" / "figures" / "favorites" / "2610.00001_fig1.webp").read_bytes() == b"fake-webp-bytes"

