"""Persistent favorites storage (data/favorites.json) immune to 30-day rolling cleanup."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.schemas import (
    FavoritePaperRecord,
    FavoritesCollection,
    PaperDigestEntry,
    normalize_arxiv_id,
)


def _now_beijing_iso() -> str:
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Shanghai")
    except Exception:
        tz = timezone(timedelta(hours=8))
    return datetime.now(tz).isoformat(timespec="seconds")


def favorites_file_path(repo_root: Path) -> Path:
    return repo_root / "data" / "favorites.json"


def load_favorites(repo_root: Path) -> FavoritesCollection:
    """Load data/favorites.json from disk, returning an empty collection if absent."""
    path = favorites_file_path(repo_root)
    if not path.is_file():
        return FavoritesCollection(updated_at="", items=[])
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return FavoritesCollection.model_validate(raw)
    except Exception:
        return FavoritesCollection(updated_at="", items=[])


def save_favorites(repo_root: Path, favs: FavoritesCollection) -> None:
    """Atomically write FavoritesCollection to data/favorites.json."""
    path = favorites_file_path(repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(favs.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _preserve_local_figures(repo_root: Path, paper: PaperDigestEntry) -> PaperDigestEntry:
    """Copy any date-scoped local figures (data/figures/<date>/<file>) into data/figures/favorites/."""
    data = paper.model_dump(mode="json")
    figures = data.get("key_figures") or []
    if not figures:
        return PaperDigestEntry.model_validate(data)

    fav_fig_dir = repo_root / "data" / "figures" / "favorites"
    updated_figures = []
    for fig in figures:
        url = str(fig.get("url") or "").strip()
        if url.startswith("data/figures/") and not url.startswith("data/figures/favorites/") and ".." not in url:
            src_path = repo_root / url
            if src_path.is_file():
                fav_fig_dir.mkdir(parents=True, exist_ok=True)
                dst_path = fav_fig_dir / src_path.name
                if src_path.resolve() != dst_path.resolve():
                    shutil.copy2(src_path, dst_path)
                fig = {**fig, "url": f"data/figures/favorites/{src_path.name}"}
        updated_figures.append(fig)

    data["key_figures"] = updated_figures
    return PaperDigestEntry.model_validate(data)


def add_or_update_favorite(
    repo_root: Path,
    paper: PaperDigestEntry,
    origin_date: str,
) -> FavoritesCollection:
    """Insert or update a favorited paper and preserve any local cropped figures."""
    favs = load_favorites(repo_root)
    canonical = normalize_arxiv_id(paper.arxiv_id) or paper.arxiv_id.strip()
    preserved_paper = _preserve_local_figures(repo_root, paper)
    now_iso = _now_beijing_iso()

    existing_origin = origin_date.strip()
    remaining: list[FavoritePaperRecord] = []
    for item in favs.items:
        item_id = normalize_arxiv_id(item.arxiv_id) or item.arxiv_id.strip()
        if item_id == canonical:
            if not existing_origin:
                existing_origin = item.origin_date
            continue
        remaining.append(item)

    record = FavoritePaperRecord(
        arxiv_id=canonical,
        origin_date=existing_origin or preserved_paper.metadata.published_date or "",
        saved_at=now_iso,
        paper=preserved_paper,
    )
    favs.items = [record, *remaining]
    favs.updated_at = now_iso
    save_favorites(repo_root, favs)
    return favs


def remove_favorite(repo_root: Path, arxiv_id: str) -> FavoritesCollection:
    """Remove a paper from data/favorites.json and clean up unreferenced favorite figures."""
    favs = load_favorites(repo_root)
    canonical = normalize_arxiv_id(arxiv_id) or arxiv_id.strip()

    removed_urls: set[str] = set()
    kept: list[FavoritePaperRecord] = []
    for item in favs.items:
        item_id = normalize_arxiv_id(item.arxiv_id) or item.arxiv_id.strip()
        if item_id == canonical:
            for fig in item.paper.key_figures:
                if fig.url.startswith("data/figures/favorites/"):
                    removed_urls.add(fig.url)
        else:
            kept.append(item)

    still_used_urls: set[str] = {
        fig.url
        for item in kept
        for fig in item.paper.key_figures
        if fig.url.startswith("data/figures/favorites/")
    }
    for orphan_url in removed_urls - still_used_urls:
        if ".." not in orphan_url:
            orphan_path = repo_root / orphan_url
            orphan_path.unlink(missing_ok=True)

    favs.items = kept
    favs.updated_at = _now_beijing_iso()
    save_favorites(repo_root, favs)
    return favs
