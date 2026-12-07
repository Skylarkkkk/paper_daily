"""Daily paper discovery, full-text fetching, Agy CLI deep-reading, validation, and publishing pipeline.

Usage examples:
    python scripts/daily_digest.py --date 2026-04-12 --dry-run
    python scripts/daily_digest.py --date 2026-04-12 --no-write
    python scripts/daily_digest.py --edition sunday --max-papers 6 --force --skip-git
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.schemas import (  # noqa: E402
    DailyDigest,
    DigestIndex,
    DigestIndexItem,
    EditionType,
    PaperDigestEntry,
    PaperFigure,
    PushedPaperRecord,
    PushedPapersLedger,
    SectionNotes,
    SectionType,
    WeeklySpotlight,
    is_duplicate_paper,
    normalize_arxiv_id,
    normalize_title_en,
    normalize_url,
)
from scripts.validate_digest import load_ledger, validate_digest_data  # noqa: E402

logger = logging.getLogger("daily_digest")

ARXIV_API_URL = "https://export.arxiv.org/api/query"
HF_DAILY_PAPERS_URL = "https://huggingface.co/api/daily_papers"

ARXIV_QUERY_DEXTEROUS = (
    'cat:cs.RO AND (all:"dexterous" OR all:"allegro hand" OR all:"leap hand" '
    'OR all:"shadow hand" OR all:"in-hand manipulation" OR all:"multifingered")'
)
ARXIV_QUERY_EXPANDED = (
    'cat:cs.RO OR (cat:cs.LG AND (all:"robot" OR all:"manipulation" '
    'OR all:"reinforcement learning" OR all:"policy")) OR (cat:cs.AI AND all:"embodied")'
)

_ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}
_GITHUB_URL_RE = re.compile(r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_PROJECT_URL_RE = re.compile(
    r"https?://(?:[A-Za-z0-9-]+\.github\.io(?:/[^\s)\].,;]*)?|sites\.google\.com/[^\s)\].,;]*)"
)


def get_beijing_tz() -> timezone:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")  # type: ignore[return-value]
    except Exception:
        return timezone(timedelta(hours=8))


def now_beijing_iso() -> str:
    return datetime.now(get_beijing_tz()).isoformat(timespec="seconds")


def today_beijing_str() -> str:
    return datetime.now(get_beijing_tz()).strftime("%Y-%m-%d")


def determine_edition_type(date_str: str) -> EditionType:
    """Determine weekday/saturday/sunday edition type from YYYY-MM-DD."""
    dt = date.fromisoformat(date_str)
    weekday = dt.weekday()  # 0=Mon .. 5=Sat, 6=Sun
    if weekday == 5:
        return "saturday"
    if weekday == 6:
        return "sunday"
    return "weekday"


# ---------------------------------------------------------------------------
# Re-entrancy process file lock
# ---------------------------------------------------------------------------


class LockAlreadyHeldError(RuntimeError):
    """Raised when another active daily_digest process holds the lock."""


def is_pid_running(pid: int) -> bool:
    """Return True if a process with the given PID is currently running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # Error 5 (ACCESS_DENIED) means process exists but is inaccessible
            return ctypes.get_last_error() == 5
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True


class ProcessFileLock:
    """PID-based file lock that rejects concurrent runs and cleans stale locks."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._acquired = False

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            existing_pid = self._read_pid()
            if existing_pid is not None and existing_pid != os.getpid() and is_pid_running(existing_pid):
                raise LockAlreadyHeldError(
                    f"Lock {self.lock_path} is held by running PID {existing_pid}"
                )
            # Stale or unreadable lock -> clean up
            try:
                self.lock_path.unlink()
            except FileNotFoundError:
                pass

        payload = json.dumps(
            {"pid": os.getpid(), "acquired_at": now_beijing_iso()},
            ensure_ascii=False,
        )
        try:
            fd = os.open(
                str(self.lock_path),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            )
            try:
                os.write(fd, payload.encode("utf-8"))
            finally:
                os.close(fd)
        except FileExistsError as exc:
            existing_pid = self._read_pid()
            raise LockAlreadyHeldError(
                f"Lock {self.lock_path} was acquired concurrently by PID {existing_pid}"
            ) from exc
        self._acquired = True

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            existing_pid = self._read_pid()
            if existing_pid in (None, os.getpid()):
                self.lock_path.unlink(missing_ok=True)
        finally:
            self._acquired = False

    def _read_pid(self) -> int | None:
        try:
            raw = self.lock_path.read_text(encoding="utf-8").strip()
            if not raw:
                return None
            if raw.startswith("{"):
                data = json.loads(raw)
                return int(data["pid"])
            return int(raw.splitlines()[0].strip())
        except Exception:
            return None

    def __enter__(self) -> ProcessFileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


# ---------------------------------------------------------------------------
# Candidate discovery (arXiv Atom API + Hugging Face Daily Papers)
# ---------------------------------------------------------------------------


@dataclass
class CandidatePaper:
    arxiv_id: str
    title: str
    authors: list[str]
    published: str
    categories: list[str]
    abstract: str
    abs_url: str
    pdf_url: str
    github_url: str | None = None
    project_url: str | None = None
    hf_upvotes: int = 0
    query_sources: list[str] = field(default_factory=list)


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _is_valid_http_url(url: str | None) -> bool:
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        return False
    parts = urlsplit(stripped)
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def parse_arxiv_atom_feed(xml_text: str, source_tag: str) -> list[CandidatePaper]:
    """Parse arXiv Atom XML response into CandidatePaper records."""
    candidates: list[CandidatePaper] = []
    root = ET.fromstring(xml_text)
    for entry in root.findall("atom:entry", _ATOM_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
        arxiv_id = normalize_arxiv_id(raw_id)
        if not arxiv_id:
            continue

        title = _clean_whitespace(
            entry.findtext("atom:title", default="", namespaces=_ATOM_NS) or ""
        )
        abstract = _clean_whitespace(
            entry.findtext("atom:summary", default="", namespaces=_ATOM_NS) or ""
        )
        comment = _clean_whitespace(
            entry.findtext("arxiv:comment", default="", namespaces=_ATOM_NS) or ""
        )
        published_raw = (
            entry.findtext("atom:published", default="", namespaces=_ATOM_NS) or ""
        ).strip()
        published = published_raw[:10] if len(published_raw) >= 10 else published_raw

        authors = [
            _clean_whitespace(a.findtext("atom:name", default="", namespaces=_ATOM_NS) or "")
            for a in entry.findall("atom:author", _ATOM_NS)
        ]
        authors = [a for a in authors if a]

        categories = [
            cat.attrib.get("term", "").strip()
            for cat in entry.findall("atom:category", _ATOM_NS)
            if cat.attrib.get("term")
        ]

        search_blob = f"{abstract} {comment}"
        gh_match = _GITHUB_URL_RE.search(search_blob)
        proj_match = _PROJECT_URL_RE.search(search_blob)
        github_url = gh_match.group(0).rstrip(".,;)") if gh_match else None
        project_url = proj_match.group(0).rstrip(".,;)") if proj_match else None

        candidates.append(
            CandidatePaper(
                arxiv_id=arxiv_id,
                title=title,
                authors=authors,
                published=published,
                categories=categories,
                abstract=abstract,
                abs_url=f"https://arxiv.org/abs/{arxiv_id}",
                pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
                github_url=github_url,
                project_url=project_url,
                query_sources=[source_tag],
            )
        )
    return candidates


async def fetch_arxiv_candidates(
    client: httpx.AsyncClient,
    query: str,
    max_results: int,
    source_tag: str,
) -> list[CandidatePaper]:
    params = {
        "search_query": query,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "start": 0,
        "max_results": max_results,
    }
    resp = await client.get(ARXIV_API_URL, params=params, timeout=30.0)
    resp.raise_for_status()
    return parse_arxiv_atom_feed(resp.text, source_tag)


async def fetch_hf_daily_papers(client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    """Fetch Hugging Face Daily Papers metadata keyed by normalized arXiv ID."""
    result: dict[str, dict[str, Any]] = {}
    try:
        resp = await client.get(HF_DAILY_PAPERS_URL, timeout=15.0)
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            return result
        for item in items:
            if not isinstance(item, dict):
                continue
            paper = item.get("paper") if isinstance(item.get("paper"), dict) else item
            raw_id = str(paper.get("id") or item.get("id") or "")
            norm_id = normalize_arxiv_id(raw_id)
            if not norm_id:
                continue
            upvotes = int(paper.get("upvotes") or item.get("upvotes") or 0)
            gh = paper.get("githubRepo") or item.get("githubRepo")
            proj = paper.get("projectPage") or item.get("projectPage")
            result[norm_id] = {
                "hf_upvotes": upvotes,
                "github_url": gh if _is_valid_http_url(gh) else None,
                "project_url": proj if _is_valid_http_url(proj) else None,
            }
    except Exception as exc:
        logger.warning("Hugging Face Daily Papers fetch failed (non-fatal): %s", exc)
    return result


def filter_ledger_for_force(
    ledger: PushedPapersLedger,
    target_date: str,
    force: bool,
) -> PushedPapersLedger:
    """When --force is set, ignore ledger records belonging to target_date."""
    if not force:
        return ledger
    return PushedPapersLedger(
        updated_at=ledger.updated_at,
        entries=[e for e in ledger.entries if e.pushed_date != target_date],
    )


def merge_and_dedup_candidates(
    groups: list[list[CandidatePaper]],
    hf_meta: dict[str, dict[str, Any]],
    ledger: PushedPapersLedger,
) -> list[CandidatePaper]:
    """Merge multi-query arXiv candidates, attach HF signals, and remove ledger duplicates."""
    merged: dict[str, CandidatePaper] = {}
    seen_titles: set[str] = set()

    for group in groups:
        for cand in group:
            norm_id = normalize_arxiv_id(cand.arxiv_id)
            norm_title = normalize_title_en(cand.title)
            if not norm_id:
                continue
            if norm_id in merged:
                existing = merged[norm_id]
                for src in cand.query_sources:
                    if src not in existing.query_sources:
                        existing.query_sources.append(src)
                if not existing.github_url and cand.github_url:
                    existing.github_url = cand.github_url
                if not existing.project_url and cand.project_url:
                    existing.project_url = cand.project_url
                continue
            if norm_title and norm_title in seen_titles:
                continue

            is_dup, _ = is_duplicate_paper(norm_id, cand.abs_url, cand.title, ledger)
            if is_dup:
                continue

            if norm_id in hf_meta:
                cand.hf_upvotes = int(hf_meta[norm_id].get("hf_upvotes") or 0)
                if not cand.github_url and hf_meta[norm_id].get("github_url"):
                    cand.github_url = hf_meta[norm_id]["github_url"]
                if not cand.project_url and hf_meta[norm_id].get("project_url"):
                    cand.project_url = hf_meta[norm_id]["project_url"]
                if "hf_daily" not in cand.query_sources:
                    cand.query_sources.append("hf_daily")

            merged[norm_id] = cand
            if norm_title:
                seen_titles.add(norm_title)

    # Prioritize dexterous-query hits, then HF upvotes, then recency
    def _sort_key(c: CandidatePaper) -> tuple[int, int, str]:
        is_dex = 1 if "arxiv_dexterous" in c.query_sources else 0
        return (is_dex, c.hf_upvotes, c.published)

    return sorted(merged.values(), key=_sort_key, reverse=True)


# ---------------------------------------------------------------------------
# Structured JSON extraction & Agy CLI invocation helpers
# ---------------------------------------------------------------------------


class SelectedPaperPlan(BaseModel):
    arxiv_id: str
    section: SectionType
    sub_category: str
    is_backfill: bool = False
    selection_reason: str = ""


class CandidateSelectionResult(BaseModel):
    trend_summary: str
    section_notes: SectionNotes
    selected: list[SelectedPaperPlan] = Field(default_factory=list)


def extract_json_from_text(text: str) -> Any:
    """Extract a JSON object or array from raw LLM output (handling markdown fences)."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("Empty model output")

    # Try direct parse first
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Try fenced ```json ... ``` blocks
    fence_matches = re.findall(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    for block in fence_matches:
        try:
            return json.loads(block.strip())
        except json.JSONDecodeError:
            continue

    # Try slicing outermost { ... } or [ ... ]
    first_obj = cleaned.find("{")
    last_obj = cleaned.rfind("}")
    if first_obj != -1 and last_obj > first_obj:
        try:
            return json.loads(cleaned[first_obj : last_obj + 1])
        except json.JSONDecodeError:
            pass

    raise ValueError("Could not parse valid JSON from model response")


async def run_structured_prompt(
    adapter: Any,
    prompt: str,
    model_cls: type[BaseModel],
    *,
    cli_cfg: dict[str, Any],
    max_retries: int = 1,
) -> BaseModel:
    """Invoke AgyCliAdapter with a temporary JSON schema file and Pydantic validation retry."""
    schema_dict = model_cls.model_json_schema()
    last_error: Exception | None = None

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".schema.json",
        encoding="utf-8",
        delete=False,
    ) as tmp:
        json.dump(schema_dict, tmp, ensure_ascii=False, indent=2)
        schema_path = Path(tmp.name)

    try:
        current_prompt = prompt
        for attempt in range(max_retries + 1):
            event = await adapter.run_prompt(
                current_prompt,
                model=cli_cfg.get("model") or None,
                effort=cli_cfg.get("effort") or None,
                mode=(cli_cfg.get("digest_mode") or None),
                timeout_sec=int(cli_cfg.get("digest_timeout_sec") or 600),
                json_schema_path=schema_path,
                disable_slash_commands=True,
            )
            try:
                raw_obj = (
                    event.structured_output
                    if getattr(event, "structured_output", None) is not None
                    else extract_json_from_text(getattr(event, "text", ""))
                )
                return model_cls.model_validate(raw_obj)
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Structured output validation failed (attempt %d/%d) for %s: %s",
                    attempt + 1,
                    max_retries + 1,
                    model_cls.__name__,
                    exc,
                )
                current_prompt = (
                    f"{prompt}\n\n"
                    f"上一次输出未通过 JSON/Schema 校验，错误信息如下：\n{exc}\n"
                    "请严格仅输出符合 JSON Schema 的合法 JSON 对象，不要附加任何额外解释或 Markdown。"
                )
        raise RuntimeError(
            f"Failed to obtain valid {model_cls.__name__} after {max_retries + 1} attempts: {last_error}"
        )
    finally:
        schema_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Fact anchoring (anti-hallucination)
# ---------------------------------------------------------------------------


def anchor_paper_entry(
    entry: PaperDigestEntry,
    candidate: CandidatePaper,
    source_type: str,
    html_url: str | None,
    index_in_day: int,
    target_date: str,
    plan: SelectedPaperPlan,
    key_figures: list[PaperFigure] | None = None,
) -> PaperDigestEntry:
    """Anchor model-generated PaperDigestEntry with ground-truth arXiv/HF metadata and URLs."""
    norm_id = normalize_arxiv_id(candidate.arxiv_id)
    data = entry.model_dump()

    data["arxiv_id"] = norm_id
    data["paper_uid"] = f"{target_date}-{norm_id.replace('/', '_')}"
    data["index_in_day"] = index_in_day
    data["section"] = plan.section
    data["sub_category"] = plan.sub_category or data.get("sub_category") or "Embodied AI"
    data["is_backfill"] = bool(plan.is_backfill)
    if key_figures is not None:
        data["key_figures"] = [f.model_dump() for f in key_figures]

    # Clamp stars to strict int 1..5
    stars = int(data["tldr_and_rating"].get("stars", 3))
    data["tldr_and_rating"]["stars"] = max(1, min(5, stars))

    # Anchor metadata facts
    meta = data["metadata"]
    meta["title_en"] = candidate.title
    if candidate.authors:
        meta["authors"] = list(candidate.authors)
    if candidate.published:
        meta["published_date"] = candidate.published
    meta["source_type"] = source_type

    links = meta["links"]
    links["arxiv_abs"] = f"https://arxiv.org/abs/{norm_id}"
    links["arxiv_pdf"] = f"https://arxiv.org/pdf/{norm_id}"
    links["arxiv_html"] = (
        html_url
        if _is_valid_http_url(html_url)
        else f"https://arxiv.org/html/{norm_id}"
    )

    # Sanitize optional links & fill from HF/arXiv regex discoveries when missing
    for key, fallback in (
        ("code", candidate.github_url),
        ("project", candidate.project_url),
        ("weights", None),
    ):
        val = links.get(key)
        if not _is_valid_http_url(val):
            links[key] = fallback if _is_valid_http_url(fallback) else None

    os_info = meta["open_source"]
    os_info["has_code"] = bool(links.get("code"))
    os_info["has_project"] = bool(links.get("project"))
    os_info["has_weights"] = bool(links.get("weights"))
    if not str(os_info.get("status_note", "")).strip():
        os_info["status_note"] = "已开源代码" if os_info["has_code"] else "暂未发现公开代码仓库"

    # Anchor verbatim English abstract and strip pseudocode
    if candidate.abstract:
        data["limitations_and_takeaways"]["abstract_en"] = candidate.abstract
    if isinstance(data.get("formulas_and_algorithm"), dict):
        data["formulas_and_algorithm"]["pseudocode"] = ""

    return PaperDigestEntry.model_validate(data)


# ---------------------------------------------------------------------------
# Index rebuilding, Markdown rendering, Ledger updating, Git publishing
# ---------------------------------------------------------------------------


def rebuild_digest_index(digests_dir: Path, index_path: Path) -> DigestIndex:
    """Scan all data/digests/YYYY-MM-DD.json files (newest first) and rebuild data/index.json."""
    items: list[DigestIndexItem] = []
    total_papers = 0

    if digests_dir.exists():
        digest_files = sorted(digests_dir.glob("*.json"), reverse=True)
        for path in digest_files:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                digest = DailyDigest.model_validate(raw)
            except Exception as exc:
                logger.warning("Skipping unreadable digest %s: %s", path, exc)
                continue

            dex_count = sum(1 for p in digest.papers if p.section == "dexterous_hands")
            exp_count = sum(1 for p in digest.papers if p.section == "expanded_embodied")
            os_count = sum(
                1
                for p in digest.papers
                if p.metadata.open_source.has_code or p.metadata.open_source.has_weights
            )
            five_star = sum(1 for p in digest.papers if p.tldr_and_rating.stars == 5)
            preview = digest.trend_summary.strip()
            if len(preview) > 140:
                preview = preview[:137].rstrip() + "..."

            total_papers += len(digest.papers)
            items.append(
                DigestIndexItem(
                    date=digest.date,
                    edition_type=digest.edition_type,
                    total_papers=len(digest.papers),
                    dexterous_count=dex_count,
                    expanded_count=exp_count,
                    open_source_count=os_count,
                    five_star_count=five_star,
                    trend_preview=preview,
                    has_weekly_spotlight=digest.weekly_spotlight is not None,
                )
            )

    items.sort(key=lambda item: item.date, reverse=True)
    index = DigestIndex(
        updated_at=now_beijing_iso(),
        total_days=len(items),
        total_papers=total_papers,
        dates=items,
    )
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(index.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return index


def update_pushed_papers_ledger(
    digest: DailyDigest,
    ledger_path: Path,
    *,
    force: bool = False,
) -> PushedPapersLedger:
    """Append newly published papers into data/pushed_papers.json without duplicates."""
    ledger = load_ledger(ledger_path)
    if force:
        ledger = filter_ledger_for_force(ledger, digest.date, force=True)

    for paper in digest.papers:
        is_dup, _ = is_duplicate_paper(
            paper.arxiv_id,
            paper.metadata.links.arxiv_abs,
            paper.metadata.title_en,
            ledger,
        )
        if is_dup:
            continue
        ledger.entries.append(
            PushedPaperRecord(
                arxiv_id=normalize_arxiv_id(paper.arxiv_id),
                normalized_url=normalize_url(paper.metadata.links.arxiv_abs),
                normalized_title=normalize_title_en(paper.metadata.title_en),
                title_en=paper.metadata.title_en,
                pushed_date=digest.date,
            )
        )

    ledger.updated_at = now_beijing_iso()
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(
        json.dumps(ledger.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ledger


def _fmt_md_field(label: str, value: str) -> list[str]:
    text = (value or "").strip()
    if not text:
        return []
    if text.startswith("- ") or text.startswith("|") or "\n" in text:
        return [f"- **{label}**：", "", text]
    return [f"- **{label}**：{text}"]


def render_digest_markdown(digest: DailyDigest) -> str:
    """Render a DailyDigest into a clean, readable Markdown archive document."""
    edition_labels = {
        "weekday": "工作日常规版",
        "saturday": "周六深度补漏版",
        "sunday": "周日 Weekly Spotlight 版",
    }
    section_labels = {
        "dexterous_hands": "板块一：灵巧手操作全覆盖（Dexterous Hands）",
        "expanded_embodied": "板块二：具身智能与机器人学习拓展精选（Expanded Embodied AI）",
    }

    lines: list[str] = [
        f"# 具身智能与灵巧手每日文献精读 | {digest.date}",
        "",
        f"> **版本**：{edition_labels.get(digest.edition_type, digest.edition_type)}  ",
        f"> **生成时间**：{digest.generated_at} ({digest.timezone})  ",
        f"> **入选论文**：{len(digest.papers)} 篇",
        "",
        "## 今日趋势简评",
        "",
        digest.trend_summary.strip(),
        "",
        f"- **灵巧手板块说明**：{digest.section_notes.dexterous_hands}",
        f"- **拓展领域说明**：{digest.section_notes.expanded_embodied}",
        "",
    ]

    if digest.weekly_spotlight is not None:
        ws = digest.weekly_spotlight
        lines.extend(
            [
                f"## Weekly Spotlight ({ws.week_range})",
                "",
                ws.overview.strip(),
                "",
                "### 本周主题横向对比",
                "",
                "| 主题方向 | 代表论文 | 核心技术路线 | 真机验证 | 开源状态 | 核心启示 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in ws.comparison_table:
            reps = ", ".join(row.representative_papers)
            lines.append(
                f"| {row.theme} | {reps} | {row.core_route} | {row.real_robot_status} | {row.open_source_status} | {row.key_takeaway} |"
            )
        lines.extend(
            [
                "",
                "### Top 最值得复现项目",
                "",
                "| 排名 | 论文标题 | arXiv | 代码链接 | 硬件需求 | 推荐复现理由 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for proj in ws.top_reproduce_projects:
            code_md = f"[Code]({proj.code_url})" if proj.code_url else "—"
            lines.append(
                f"| #{proj.rank} | {proj.title} | `{proj.arxiv_id}` | {code_md} | {proj.hardware_requirement} | {proj.reproduce_reason} |"
            )
        lines.append("")

    for section_key in ("dexterous_hands", "expanded_embodied"):
        sec_papers = [p for p in digest.papers if p.section == section_key]
        lines.append(f"## {section_labels[section_key]}")
        lines.append("")
        if not sec_papers:
            lines.append("_本板块今日无新增入选论文。_")
            lines.append("")
            continue

        for paper in sec_papers:
            stars_str = "★" * paper.tldr_and_rating.stars + "☆" * (
                5 - paper.tldr_and_rating.stars
            )
            backfill_tag = " `[Backfill]`" if paper.is_backfill else ""
            lines.extend(
                [
                    f"### {paper.index_in_day}. {paper.metadata.title_zh}{backfill_tag}",
                    f"**{paper.metadata.title_en}**",
                    "",
                    f"- **推荐指数**：{stars_str} ({paper.tldr_and_rating.stars}/5) — {paper.tldr_and_rating.rating_reason}",
                    f"- **TL;DR**：{paper.tldr_and_rating.tldr}",
                    f"- **子方向 / 标签**：`{paper.sub_category}` | "
                    + (", ".join(f"`{t}`" for t in paper.tags) if paper.tags else "—"),
                    f"- **作者**：{', '.join(paper.metadata.authors)}",
                    f"- **机构**：{', '.join(paper.metadata.affiliations) if paper.metadata.affiliations else '—'}",
                    f"- **发布日期**：{paper.metadata.published_date} | **解析来源**：`{paper.metadata.source_type}`",
                ]
            )

            link_parts = [f"[arXiv Abs]({paper.metadata.links.arxiv_abs})"]
            if paper.metadata.links.arxiv_html:
                link_parts.append(f"[HTML]({paper.metadata.links.arxiv_html})")
            if paper.metadata.links.arxiv_pdf:
                link_parts.append(f"[PDF]({paper.metadata.links.arxiv_pdf})")
            if paper.metadata.links.project:
                link_parts.append(f"[Project]({paper.metadata.links.project})")
            if paper.metadata.links.code:
                link_parts.append(f"[Code]({paper.metadata.links.code})")
            if paper.metadata.links.weights:
                link_parts.append(f"[Weights]({paper.metadata.links.weights})")
            lines.append(f"- **链接**：{' · '.join(link_parts)}")
            lines.append(f"- **开源状态**：{paper.metadata.open_source.status_note}")
            lines.append("")

            lines.append("#### 研究动机与核心洞察")
            for pt in paper.motivation.pain_points:
                lines.append(f"- {pt}")
            lines.append(f"- **Core Insight**：{paper.motivation.core_insight}")
            if paper.key_figures:
                lines.append("")
                for fig in paper.key_figures:
                    role_label = "Pipeline / 框架总览" if fig.role == "pipeline" else "Teaser / 示意图"
                    lines.append(f"![{fig.figure_id} ({role_label})]({fig.url})")
                    if fig.caption:
                        lines.append(f"*{fig.figure_id} ({role_label})：{fig.caption}*")
            lines.append("")

            lines.append("#### 方法详解")
            lines.extend(_fmt_md_field("整体架构", paper.methodology.overview))
            lines.extend(_fmt_md_field("输入 / 输出规范", paper.methodology.io_spec))
            lines.extend(_fmt_md_field("训练机制", paper.methodology.training_mechanism))
            if paper.methodology.data_and_metrics:
                lines.extend(_fmt_md_field("数据与评测指标", paper.methodology.data_and_metrics))
            lines.append("")

            lines.append("#### 核心公式与目标函数设计")
            for formula in paper.formulas_and_algorithm.key_formulas:
                lines.append(f"**{formula.name}**")
                lines.append("$$")
                lines.append(formula.latex.strip())
                lines.append("$$")
                lines.append(formula.explanation.strip())
                lines.append("")
            if paper.formulas_and_algorithm.reward_or_loss_design:
                lines.extend(
                    _fmt_md_field(
                        "Reward / Loss 设计",
                        paper.formulas_and_algorithm.reward_or_loss_design,
                    )
                )
            lines.append("")

            lines.append("#### 实验设置与关键结果")
            lines.append(
                f"- **仿真器**：{', '.join(paper.experiments.simulators) if paper.experiments.simulators else '—'}"
            )
            lines.append(
                f"- **真机平台**：{', '.join(paper.experiments.real_world_platforms) if paper.experiments.real_world_platforms else '—'}"
            )
            lines.append(
                f"- **灵巧手 / 夹爪模型**：{', '.join(paper.experiments.hand_models) if paper.experiments.hand_models else '—'}"
            )
            if paper.experiments.baselines_comparison:
                lines.append(
                    f"- **对比 Baselines**：{', '.join(paper.experiments.baselines_comparison)}"
                )
            lines.extend(_fmt_md_field("关键定量结果", paper.experiments.key_quantitative_results))
            if paper.experiments.ablation_findings:
                lines.append("- **消融发现**：")
                for ab in paper.experiments.ablation_findings:
                    lines.append(f"  - {ab}")
            lines.append("")

            lines.append("#### 局限性与灵巧手研究启发")
            lines.append("- **局限性**：")
            for lim in paper.limitations_and_takeaways.limitations:
                lines.append(f"  - {lim}")
            lines.append("- **灵巧手迁移启发**：")
            for tk in paper.limitations_and_takeaways.dexterous_hand_takeaways:
                lines.append(f"  - {tk}")
            lines.extend(
                [
                    "",
                    "<details>",
                    "<summary>Original English Abstract</summary>",
                    "",
                    paper.limitations_and_takeaways.abstract_en.strip(),
                    "",
                    "</details>",
                    "",
                    "---",
                    "",
                ]
            )

    return "\n".join(lines).rstrip() + "\n"


def prune_expired_data(
    repo_root: Path,
    reference_date: str,
    *,
    retention_days: int = 30,
    ledger_retention_days: int = 365,
) -> dict[str, list[str]]:
    """Prune digests, figures, markdown archives, and paper cache older than retention_days.

    Keeps data/pushed_papers.json entries for ledger_retention_days (default 365) so pruned
    papers are never re-pushed.
    """
    removed: dict[str, list[str]] = {
        "digests": [],
        "figures": [],
        "archives": [],
        "cache_papers": [],
        "ledger_entries": [],
    }
    if retention_days <= 0:
        return removed

    ref_dt = date.fromisoformat(reference_date)
    cutoff = ref_dt - timedelta(days=retention_days)

    from backend.chat_store import ChatStore
    from backend.favorites_store import add_or_update_favorite, load_favorites

    db_path = repo_root / "cache" / "chat_store.sqlite3"
    noted_ids: set[str] = set()
    if db_path.is_file():
        try:
            noted_ids = ChatStore(db_path).list_noted_arxiv_ids()
        except Exception as exc:
            logger.warning("Failed to inspect ChatStore notes before pruning: %s", exc)

    existing_fav_ids: set[str] = {
        normalize_arxiv_id(item.arxiv_id) or item.arxiv_id.strip()
        for item in load_favorites(repo_root).items
    }
    protected_ids = noted_ids | existing_fav_ids

    digests_dir = repo_root / "data" / "digests"
    if digests_dir.is_dir():
        for path in sorted(digests_dir.glob("*.json")):
            try:
                file_dt = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if file_dt < cutoff:
                if protected_ids:
                    try:
                        expired_digest = DailyDigest.model_validate(
                            json.loads(path.read_text(encoding="utf-8"))
                        )
                        for p in expired_digest.papers:
                            canon = normalize_arxiv_id(p.arxiv_id) or p.arxiv_id.strip()
                            if canon in protected_ids:
                                add_or_update_favorite(
                                    repo_root,
                                    p,
                                    origin_date=expired_digest.date,
                                )
                    except Exception as exc:
                        logger.warning(
                            "Failed to archive protected papers from %s before pruning: %s",
                            path.name,
                            exc,
                        )
                path.unlink(missing_ok=True)
                removed["digests"].append(path.name)

    figures_dir = repo_root / "data" / "figures"
    if figures_dir.is_dir():
        for child in sorted(figures_dir.iterdir()):
            if not child.is_dir():
                continue
            try:
                dir_dt = date.fromisoformat(child.name)
            except ValueError:
                continue
            if dir_dt < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed["figures"].append(child.name)

    archive_dir = repo_root / "archive"
    if archive_dir.is_dir():
        for path in sorted(archive_dir.glob("*.md")):
            try:
                file_dt = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if file_dt < cutoff:
                path.unlink(missing_ok=True)
                removed["archives"].append(path.name)

    cache_papers_dir = repo_root / "cache" / "papers"
    if cache_papers_dir.is_dir():
        cutoff_ts = time.time() - retention_days * 86400
        for path in sorted(cache_papers_dir.glob("*.txt")):
            try:
                if path.stat().st_mtime < cutoff_ts:
                    path.unlink(missing_ok=True)
                    removed["cache_papers"].append(path.name)
            except OSError:
                continue

    if removed["digests"]:
        rebuild_digest_index(digests_dir, repo_root / "data" / "index.json")

    if ledger_retention_days > 0:
        ledger_path = repo_root / "data" / "pushed_papers.json"
        if ledger_path.is_file():
            ledger = load_ledger(ledger_path)
            ledger_cutoff = ref_dt - timedelta(days=ledger_retention_days)
            kept: list[PushedPaperRecord] = []
            for entry in ledger.entries:
                try:
                    entry_dt = date.fromisoformat(entry.pushed_date)
                except ValueError:
                    kept.append(entry)
                    continue
                if entry_dt < ledger_cutoff:
                    removed["ledger_entries"].append(entry.arxiv_id)
                else:
                    kept.append(entry)
            if removed["ledger_entries"]:
                ledger.entries = kept
                ledger.updated_at = now_beijing_iso()
                ledger_path.write_text(
                    json.dumps(ledger.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

    return removed


def git_publish(target_date: str, edition: EditionType, branch: str = "main") -> None:
    """Stage data/ and archive/ (including pruned deletions), commit if changed, and push to origin."""
    subprocess.run(
        ["git", "add", "-A", "data/", "archive/"],
        cwd=str(REPO_ROOT),
        check=True,
    )
    diff_res = subprocess.run(
        ["git", "diff", "--cached", "--quiet"],
        cwd=str(REPO_ROOT),
    )
    if diff_res.returncode == 0:
        logger.info("No staged changes under data/ or archive/; skipping git commit/push.")
        return

    commit_msg = f"digest: {target_date} ({edition})"
    subprocess.run(
        ["git", "commit", "-m", commit_msg],
        cwd=str(REPO_ROOT),
        check=True,
    )
    subprocess.run(
        ["git", "push", "origin", branch],
        cwd=str(REPO_ROOT),
        check=True,
    )
    logger.info("Pushed '%s' to origin/%s.", commit_msg, branch)


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------


def _build_selection_prompt(
    candidates: list[CandidatePaper],
    target_date: str,
    edition: EditionType,
    max_dexterous: int,
    max_expanded: int,
    min_expanded: int,
    max_papers: int | None,
) -> str:
    compact = [
        {
            "arxiv_id": c.arxiv_id,
            "title": c.title,
            "authors": c.authors[:6],
            "published": c.published,
            "categories": c.categories,
            "hf_upvotes": c.hf_upvotes,
            "github_url": c.github_url,
            "query_sources": c.query_sources,
            "abstract": c.abstract[:1200],
        }
        for c in candidates[:60]
    ]
    cap_clause = (
        f"总入选篇数不得超过 {max_papers} 篇。"
        if max_papers is not None
        else f"板块一 `dexterous_hands` 选 0–{max_dexterous} 篇，板块二 `expanded_embodied` 选 {min_expanded}–{max_expanded} 篇。"
    )
    edition_clause = {
        "weekday": "工作日版：优先挑选最近 48 小时内最具方法创新或真机突破的论文。",
        "saturday": "周六补漏深度版：可适当纳入近一周内尚未推送的高质量论文（标记 `is_backfill: true`）。",
        "sunday": "周日版：精选高质量代表作，兼顾本周趋势复盘。",
    }[edition]

    return (
        f"你是具身智能与灵巧手领域的资深顶会审稿人（RSS/CoRL/ICRA/NeurIPS）。"
        f"今天是 {target_date}（{edition}）。\n"
        f"请从下方候选论文列表中，严格按双板块规则筛选今日入选论文。\n\n"
        f"筛选规则：\n"
        f"1. {cap_clause}\n"
        f"2. {edition_clause}\n"
        f"3. 板块一 (`dexterous_hands`)：灵巧手全覆盖（RL、模仿学习 IL/VLA/Diffusion/Teleop、Agent 方法、数据集、Benchmark），包含多指灵巧手（Allegro / LEAP / Shadow / Inspire / Bionics 等）、手内操作（in-hand manipulation）与灵巧抓取。\n"
        f"4. 板块二 (`expanded_embodied`)：严格限定以下 4 类方向（优先：真机验证 > 开源代码与权重 > 顶级实验室 > 对灵巧手/具身任务的迁移价值）：\n"
        f"   (a) 具身推理与 LLM/VLM 驱动的机器人（如 Robot-Use Agent / 推理模型 RL 后训练操控机器人）；\n"
        f"   (b) 面向机器人与连续控制的 RL 算法改进（高样本效率、Sim2Real、Offline-to-Online、扩散/流策略 RL、异步 RL 引擎等）；\n"
        f"   (c) 通用操作与 VLA 基础模型（对灵巧手有明确借鉴意义的双臂/跨本体/VLA 架构）；\n"
        f"   (d) 通用 RL / LLM Post-training 算法突破（虽无机器人实验但算法具有明确迁移价值）。\n"
        f"5. 严格排除规则：排除纯触觉硬件传感器、纯世界模型视频生成、纯物理仿真器工具类论文（除非与灵巧手操作或 RL/VLA 直接强绑定），并拒绝与机器人/具身无关的纯 CV/NLP 论文或纯机械结构设计。\n"
        f"6. 严禁编造 `arxiv_id`：每一篇 `selected` 项的 `arxiv_id` 必须完全来自下方候选列表。\n"
        f"7. 用简洁、易扫读的 Markdown 分点撰写 `trend_summary`（2–3 条 `- **趋势关键词**：一句话总结`）与 `section_notes`（每板块 1–2 句精炼概括，禁止超长一整段）。\n"
        f"8. 注意：所有候选信息均已完整提供在下方，请直接生成符合 JSON Schema 的结构化结果，严禁调用任何工具（如命令行、文件读取或网页搜索）。\n\n"
        f"候选论文列表（JSON）：\n{json.dumps(compact, ensure_ascii=False)}"
    )


def _build_paper_digest_prompt(
    candidate: CandidatePaper,
    plan: SelectedPaperPlan,
    full_text: str,
    source_type: str,
    target_date: str,
    index_in_day: int,
) -> str:
    return (
        "你是具身智能与灵巧手方向的资深研究科学家。请严格基于下方提供的论文元数据与真实全文，"
        "生成结构化中文精读 JSON（严格遵守给定的 `PaperDigestEntry` JSON Schema）。\n\n"
        "硬性写作、排版与事实要求（务必保证极高可读性，杜绝文字墙）：\n"
        "1. **克制英文括号注音**：中文精读为主，仅对核心专有名词/缩写/硬件/算法名（如 Sim2Real, VLA, MPC, MANO, LEAP Hand, Diffusion Policy）保留英文；**严禁**对普通修饰词或常见词逐个加英文括号（如禁止写 `即插即用（plug-and-play）`、`无需重训（without retraining）`、`冻结（frozen model）`、`无标注（unlabeled）`）。\n"
        "2. **严禁大段不分行的文字墙**：凡是超过 100 字的文本字段（`overview`、`io_spec`、`training_mechanism`、`data_and_metrics`、`reward_or_loss_design`、`rating_reason`），**必须**使用 Markdown 分点列表（`- **小标题**：精炼说明`）或 `\\n\\n` 短段落分段，每小点控制在 1–2 句话（40–75 字）。\n"
        "3. **严禁编造**：不得编造论文中未出现的实验数字、仿真器名称、开源链接或公式；若文中未提及，仅用 1 句极简说明（如 `未披露开源代码`），严禁反复写长篇免责废话。\n"
        "4. **7 大必填模块格式规范（严格去重，拒绝跨模块复读）**：\n"
        "   - `tldr_and_rating`: 一句话核心总结（<= 65 字）+ 1~5 整数星级 + **一句话核心打分定性理由**（<= 75 字，只点明核心技术创新与验证层级；**严禁**在此处重复罗列局限/不足，所有局限统一收归模块 7）。\n"
        "   - `metadata`: 准确英文原题、自然中文译题、作者、机构、发表日期、链接与精简开源状态。\n"
        "   - `motivation`: `pain_points` 每条必须以 `**4~10字核心痛点**：` 开头且 <= 65 字；`core_insight` 用 2 句精炼点破核心切入点。\n"
        "   - `methodology`: `overview` 用 3–4 条分点拆解核心模块；`io_spec` 严格按 `- **输入**：...\\n- **输出**：...\\n- **动作空间/频率**：...` 分行；`training_mechanism` 与 `data_and_metrics` 也用 2–3 条短分点。\n"
        "   - `formulas_and_algorithm`: 至少包含 1 个规范 LaTeX 核心公式（`latex` 字段不要包裹外层 `$$`，`explanation` 用 1–2 句讲清核心物理/优化含义），`reward_or_loss_design` 分点写清各项作用；`pseudocode` 固定留空字符串 `\"\"`（**不需要生成伪代码**）。\n"
        "   - `experiments`: 仿真器/真机/灵巧手型号尽量精简为清晰短标签；`baselines_comparison` 固定留空数组 `[]`，将所有与基线的定量对比统一收口到 `key_quantitative_results`（紧凑 Markdown 表格 `| 场景/平台 | 本文方法 | 最强基线 | 关键提升 |` + 1–2 条精炼结论要点）；`ablation_findings` 写 2–3 条消融结论，每条以 `**关键词**：` 开头（<= 65 字）。\n"
        "   - `limitations_and_takeaways`: `limitations` 与 `dexterous_hand_takeaways` 每条均以 `**4~10字核心锚点**：` 开头且 <= 65 字；保留完整英文原摘要 `abstract_en`。\n"
        f"4. 固定标识字段：`paper_uid`=\"{target_date}-{candidate.arxiv_id.replace('/', '_')}\"，`index_in_day`={index_in_day}，`arxiv_id`=\"{candidate.arxiv_id}\"，`section`=\"{plan.section}\"，`sub_category`=\"{plan.sub_category}\"，`is_backfill`={str(plan.is_backfill).lower()}。\n"
        f"5. 注意：论文元数据与正文已完整提供在下方，请直接生成符合 JSON Schema 的结构化结果，严禁调用任何工具（如命令行、文件读取或网页搜索）。\n\n"
        f"论文元数据：\n{json.dumps({'arxiv_id': candidate.arxiv_id, 'title_en': candidate.title, 'authors': candidate.authors, 'published_date': candidate.published, 'categories': candidate.categories, 'abs_url': candidate.abs_url, 'pdf_url': candidate.pdf_url, 'github_url': candidate.github_url, 'project_url': candidate.project_url, 'source_type': source_type, 'abstract_en': candidate.abstract}, ensure_ascii=False)}\n\n"
        f"论文正文内容（{source_type}）：\n{full_text}"
    )


def _build_weekly_spotlight_prompt(
    target_date: str,
    recent_digests: list[DailyDigest],
    today_papers: list[PaperDigestEntry],
) -> str:
    dt_end = date.fromisoformat(target_date)
    dt_start = dt_end - timedelta(days=6)
    week_range = f"{dt_start.isoformat()} ~ {dt_end.isoformat()}"

    summaries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for d in recent_digests:
        for p in d.papers:
            if p.arxiv_id in seen_ids:
                continue
            seen_ids.add(p.arxiv_id)
            summaries.append(
                {
                    "date": d.date,
                    "arxiv_id": p.arxiv_id,
                    "title_en": p.metadata.title_en,
                    "title_zh": p.metadata.title_zh,
                    "section": p.section,
                    "sub_category": p.sub_category,
                    "stars": p.tldr_and_rating.stars,
                    "tldr": p.tldr_and_rating.tldr,
                    "code_url": p.metadata.links.code,
                    "real_world_platforms": p.experiments.real_world_platforms,
                    "hand_models": p.experiments.hand_models,
                    "open_source_note": p.metadata.open_source.status_note,
                }
            )
    for p in today_papers:
        if p.arxiv_id in seen_ids:
            continue
        seen_ids.add(p.arxiv_id)
        summaries.append(
            {
                "date": target_date,
                "arxiv_id": p.arxiv_id,
                "title_en": p.metadata.title_en,
                "title_zh": p.metadata.title_zh,
                "section": p.section,
                "sub_category": p.sub_category,
                "stars": p.tldr_and_rating.stars,
                "tldr": p.tldr_and_rating.tldr,
                "code_url": p.metadata.links.code,
                "real_world_platforms": p.experiments.real_world_platforms,
                "hand_models": p.experiments.hand_models,
                "open_source_note": p.metadata.open_source.status_note,
            }
        )

    return (
        f"请基于过去 7 天（{week_range}）入选的具身智能与灵巧手论文，生成周日 `WeeklySpotlight` 结构化 JSON。\n"
        f"要求：\n"
        f"1. `week_range` 设为 \"{week_range}\"。\n"
        f"2. `overview` 总结本周核心技术演进脉络（3-5 句中文）。\n"
        f"3. `comparison_table` 至少包含 2-4 个主题方向横向对比行，均引用真实入选论文。\n"
        f"4. `top_reproduce_projects` 精选 1-3 个最值得复现的项目（按 rank 1..3 排序），不得编造 `code_url`（无代码则填 null）。\n"
        f"5. 注意：近 7 天论文清单已完整提供在下方，请直接生成符合 JSON Schema 的结构化结果，严禁调用任何工具。\n\n"
        f"近 7 天论文清单：\n{json.dumps(summaries, ensure_ascii=False)}"
    )


def _load_recent_digests(digests_dir: Path, target_date: str, days: int = 7) -> list[DailyDigest]:
    dt_end = date.fromisoformat(target_date)
    dt_start = dt_end - timedelta(days=days - 1)
    results: list[DailyDigest] = []
    if not digests_dir.exists():
        return results
    for path in sorted(digests_dir.glob("*.json")):
        stem = path.stem
        try:
            d = date.fromisoformat(stem)
        except ValueError:
            continue
        if dt_start <= d < dt_end:
            try:
                results.append(
                    DailyDigest.model_validate(json.loads(path.read_text(encoding="utf-8")))
                )
            except Exception as exc:
                logger.warning("Failed to load recent digest %s: %s", path, exc)
    return results


# ---------------------------------------------------------------------------
# Main async pipeline
# ---------------------------------------------------------------------------


async def run_pipeline(args: argparse.Namespace) -> int:
    from backend.cli_adapter import AgyCliAdapter, load_app_config
    from backend.figure_extractor import extract_paper_figures
    from backend.paper_fetcher import get_or_fetch_paper_text

    config = load_app_config()
    cli_cfg = config.get("cli", {})
    digest_cfg = config.get("digest", {})
    bridge_cfg = config.get("bridge", {})
    github_cfg = config.get("github", {})

    target_date = args.date or today_beijing_str()
    # Validate date format early
    date.fromisoformat(target_date)

    retention_days = (
        args.retention_days
        if args.retention_days is not None
        else int(digest_cfg.get("retention_days", 30))
    )
    ledger_retention_days = int(digest_cfg.get("ledger_retention_days", 365))

    if args.prune_only:
        removed = prune_expired_data(
            REPO_ROOT,
            target_date,
            retention_days=retention_days,
            ledger_retention_days=ledger_retention_days,
        )
        print(f"[PRUNE] retention_days={retention_days}: {json.dumps(removed, ensure_ascii=False)}")
        return 0

    edition: EditionType = args.edition or determine_edition_type(target_date)

    digests_dir = REPO_ROOT / "data" / "digests"
    digest_path = digests_dir / f"{target_date}.json"
    index_path = REPO_ROOT / "data" / "index.json"
    ledger_path = REPO_ROOT / "data" / "pushed_papers.json"
    archive_path = REPO_ROOT / "archive" / f"{target_date}.md"

    if digest_path.exists() and not args.force and not args.no_write:
        logger.info(
            "Digest %s already exists (use --force to overwrite). Exiting cleanly.",
            digest_path,
        )
        return 0

    full_ledger = load_ledger(ledger_path)
    effective_ledger = filter_ledger_for_force(full_ledger, target_date, force=args.force)

    logger.info("Fetching candidates for %s (%s)...", target_date, edition)
    async with httpx.AsyncClient(
        headers={"User-Agent": "EmbodiedPaperHub/1.0 (+https://github.com/Skylarkkkk/paper_daily)"},
        follow_redirects=True,
    ) as client:
        dex_cands, exp_cands, hf_meta = await asyncio.gather(
            fetch_arxiv_candidates(client, ARXIV_QUERY_DEXTEROUS, 30, "arxiv_dexterous"),
            fetch_arxiv_candidates(client, ARXIV_QUERY_EXPANDED, 50, "arxiv_expanded"),
            fetch_hf_daily_papers(client),
        )

    candidates = merge_and_dedup_candidates(
        [dex_cands, exp_cands],
        hf_meta,
        effective_ledger,
    )
    logger.info(
        "Fetched %d dexterous + %d expanded arXiv entries; %d deduplicated candidates remaining.",
        len(dex_cands),
        len(exp_cands),
        len(candidates),
    )
    if not candidates:
        logger.error("No new candidate papers found after deduplication.")
        return 1

    cand_map = {normalize_arxiv_id(c.arxiv_id): c for c in candidates}
    adapter = AgyCliAdapter(config=config, workdir=REPO_ROOT)

    max_dexterous = int(digest_cfg.get("max_dexterous", 5))
    max_expanded = int(digest_cfg.get("max_expanded", 5))
    min_expanded = int(digest_cfg.get("min_expanded", 3))

    selection_prompt = _build_selection_prompt(
        candidates=candidates,
        target_date=target_date,
        edition=edition,
        max_dexterous=max_dexterous,
        max_expanded=max_expanded,
        min_expanded=min_expanded,
        max_papers=args.max_papers,
    )
    selection: CandidateSelectionResult = await run_structured_prompt(  # type: ignore[assignment]
        adapter,
        selection_prompt,
        CandidateSelectionResult,
        cli_cfg=cli_cfg,
        max_retries=1,
    )

    # Filter out any non-existent or duplicate IDs from selection
    valid_plans: list[SelectedPaperPlan] = []
    seen_sel: set[str] = set()
    for plan in selection.selected:
        norm_id = normalize_arxiv_id(plan.arxiv_id)
        if norm_id in cand_map and norm_id not in seen_sel:
            plan.arxiv_id = norm_id
            valid_plans.append(plan)
            seen_sel.add(norm_id)

    if args.max_papers is not None:
        valid_plans = valid_plans[: args.max_papers]

    if not valid_plans:
        logger.error("Selection returned zero valid candidates from the fetched pool.")
        return 1

    logger.info(
        "Selected %d paper(s): %s",
        len(valid_plans),
        ", ".join(f"{p.arxiv_id}({p.section})" for p in valid_plans),
    )

    max_chars = int(bridge_cfg.get("max_paper_context_chars", 65000))
    max_conc = max(1, int(cli_cfg.get("max_concurrency", 2)))
    sem = asyncio.Semaphore(max_conc)

    async def _process_one(idx: int, plan: SelectedPaperPlan) -> PaperDigestEntry:
        cand = cand_map[plan.arxiv_id]
        fetched, figures = await asyncio.gather(
            get_or_fetch_paper_text(
                plan.arxiv_id,
                cache_dir=REPO_ROOT / "cache" / "papers",
                max_chars=max_chars,
            ),
            extract_paper_figures(
                plan.arxiv_id,
                target_date=target_date,
                repo_root=REPO_ROOT,
                max_figures=2,
            ),
        )
        prompt = _build_paper_digest_prompt(
            candidate=cand,
            plan=plan,
            full_text=fetched.text,
            source_type=fetched.source_type,
            target_date=target_date,
            index_in_day=idx,
        )
        async with sem:
            entry: PaperDigestEntry = await run_structured_prompt(  # type: ignore[assignment]
                adapter,
                prompt,
                PaperDigestEntry,
                cli_cfg=cli_cfg,
                max_retries=1,
            )
        return anchor_paper_entry(
            entry=entry,
            candidate=cand,
            source_type=fetched.source_type,
            html_url=fetched.html_url,
            index_in_day=idx,
            target_date=target_date,
            plan=plan,
            key_figures=figures,
        )

    paper_entries = await asyncio.gather(
        *[_process_one(idx, plan) for idx, plan in enumerate(valid_plans, start=1)]
    )

    weekly_spotlight: WeeklySpotlight | None = None
    if edition == "sunday":
        recent = _load_recent_digests(digests_dir, target_date, days=7)
        ws_prompt = _build_weekly_spotlight_prompt(target_date, recent, list(paper_entries))
        weekly_spotlight = await run_structured_prompt(  # type: ignore[assignment]
            adapter,
            ws_prompt,
            WeeklySpotlight,
            cli_cfg=cli_cfg,
            max_retries=1,
        )

    digest = DailyDigest(
        date=target_date,
        timezone=str(digest_cfg.get("timezone", "Asia/Shanghai")),
        edition_type=edition,
        generated_at=now_beijing_iso(),
        trend_summary=selection.trend_summary,
        section_notes=selection.section_notes,
        weekly_spotlight=weekly_spotlight,
        papers=list(paper_entries),
    )

    ok, errors = validate_digest_data(
        digest.model_dump(mode="json"),
        ledger=effective_ledger,
        strict_dedup=True,
    )
    if not ok:
        logger.error("Validation failed with %d error(s):", len(errors))
        for err in errors:
            logger.error("  - %s", err)
        return 1

    if args.no_write:
        print(
            f"[PASS] --no-write mode: {target_date} ({edition}) validated "
            f"with {len(digest.papers)} paper(s). No files written."
        )
        return 0

    digests_dir.mkdir(parents=True, exist_ok=True)
    digest_path.write_text(
        json.dumps(digest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    rebuild_digest_index(digests_dir, index_path)

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(render_digest_markdown(digest), encoding="utf-8")

    update_pushed_papers_ledger(digest, ledger_path, force=args.force)

    if retention_days > 0:
        pruned = prune_expired_data(
            REPO_ROOT,
            target_date,
            retention_days=retention_days,
            ledger_retention_days=ledger_retention_days,
        )
        if any(pruned.values()):
            logger.info("Pruned expired data (> %d days): %s", retention_days, pruned)

    print(
        f"[OK] Generated {digest_path.relative_to(REPO_ROOT)}, "
        f"{archive_path.relative_to(REPO_ROOT)}, updated data/index.json and data/pushed_papers.json."
    )

    should_push = (
        not args.dry_run
        and not args.skip_git
        and bool(digest_cfg.get("auto_git_push", True))
    )
    if should_push:
        branch = str(github_cfg.get("branch", "main"))
        git_publish(target_date, edition, branch=branch)
    else:
        logger.info("Skipping git commit/push (--dry-run/--skip-git or auto_git_push=false).")

    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Embodied Paper Hub daily arXiv/HF discovery and Agy CLI deep-reading pipeline."
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Target date in YYYY-MM-DD (default: current Asia/Shanghai date)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run full pipeline and write local data/archive files, but skip git commit & push",
    )
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Run pipeline and print validation result without writing files or pushing git",
    )
    parser.add_argument(
        "--edition",
        choices=["weekday", "saturday", "sunday"],
        default=None,
        help="Override edition type (default: inferred from --date weekday)",
    )
    parser.add_argument(
        "--max-papers",
        type=int,
        default=None,
        help="Optional cap on total selected papers",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing data/digests/YYYY-MM-DD.json and ignore same-date ledger entries",
    )
    parser.add_argument(
        "--skip-git",
        action="store_true",
        help="Skip git commit and git push",
    )
    parser.add_argument(
        "--prune-only",
        action="store_true",
        help="Only prune digests/figures/archives/cache older than retention_days and rebuild index.json",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=None,
        help="Override rolling retention window in days (default: config digest.retention_days, 30)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    lock_path = REPO_ROOT / "cache" / "daily_digest.lock"
    try:
        with ProcessFileLock(lock_path):
            return asyncio.run(run_pipeline(args))
    except LockAlreadyHeldError as exc:
        logger.warning("Exiting safely: %s", exc)
        return 0
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
        return 130
    except Exception as exc:
        logger.exception("Daily digest pipeline failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
