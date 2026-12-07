"""arXiv full-text HTML fetcher with abs fallback and local disk cache."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
from bs4 import BeautifulSoup

from backend.schemas import normalize_arxiv_id

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_DIR = PROJECT_ROOT / "cache" / "papers"
_META_HEADER_RE = re.compile(r"^<!--\s*source_type:(arxiv_html|arxiv_abs)\s*-->\r?\n")


@dataclass
class FetchedPaperText:
    arxiv_id: str
    source_type: Literal["arxiv_html", "arxiv_abs"]
    text: str
    cache_path: Path
    from_cache: bool
    html_url: str
    abs_url: str


def _safe_id(canonical_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", canonical_id).strip("_")


def _resolve_cache_path(canonical_id: str, cache_dir: Path | None = None) -> Path:
    base_dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
    return base_dir / f"{_safe_id(canonical_id)}.txt"


def _parse_cached_content(raw: str) -> tuple[Literal["arxiv_html", "arxiv_abs"], str]:
    match = _META_HEADER_RE.match(raw)
    if match:
        src_type: Literal["arxiv_html", "arxiv_abs"] = (
            "arxiv_abs" if match.group(1) == "arxiv_abs" else "arxiv_html"
        )
        return src_type, raw[match.end() :]
    return "arxiv_html", raw


def get_cached_paper_text(
    arxiv_id: str,
    cache_dir: Path | None = None,
) -> str | None:
    """Return cached paper text if present and non-empty, otherwise None."""
    canonical_id = normalize_arxiv_id(arxiv_id)
    if not canonical_id:
        return None
    cache_path = _resolve_cache_path(canonical_id, cache_dir)
    if not cache_path.is_file():
        return None
    raw = cache_path.read_text(encoding="utf-8", errors="replace")
    _, text = _parse_cached_content(raw)
    stripped = text.strip()
    return stripped if stripped else None


def _clean_whitespace(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    compact: list[str] = []
    blank_streak = 0
    for line in lines:
        if not line:
            blank_streak += 1
            if blank_streak <= 1:
                compact.append("")
        else:
            blank_streak = 0
            compact.append(line)
    return "\n".join(compact).strip()


def _extract_arxiv_html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["script", "style", "nav", "header", "footer", "noscript"]):
        tag.decompose()

    root = soup.find("article") or soup.find("main") or soup.body or soup
    raw_text = root.get_text(separator="\n")
    return _clean_whitespace(raw_text)


def _extract_arxiv_abs_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    parts: list[str] = []

    title_el = soup.select_one("h1.title")
    if title_el:
        title_txt = re.sub(r"^Title:\s*", "", title_el.get_text(" ", strip=True), flags=re.IGNORECASE)
        if title_txt:
            parts.append(f"Title: {title_txt}")

    authors_el = soup.select_one("div.authors")
    if authors_el:
        authors_txt = re.sub(
            r"^Authors:\s*", "", authors_el.get_text(" ", strip=True), flags=re.IGNORECASE
        )
        if authors_txt:
            parts.append(f"Authors: {authors_txt}")

    abstract_el = soup.select_one("blockquote.abstract")
    if abstract_el:
        abs_txt = re.sub(
            r"^Abstract:\s*", "", abstract_el.get_text(" ", strip=True), flags=re.IGNORECASE
        )
        if abs_txt:
            parts.append(f"Abstract:\n{abs_txt}")

    if not parts:
        for tag in soup.find_all(["script", "style", "nav", "header", "footer", "noscript"]):
            tag.decompose()
        return _clean_whitespace(soup.get_text(separator="\n"))

    return _clean_whitespace("\n\n".join(parts))


async def get_or_fetch_paper_text(
    arxiv_id: str,
    cache_dir: Path | None = None,
    max_chars: int = 65000,
    force_refresh: bool = False,
) -> FetchedPaperText:
    """Fetch arXiv HTML full text (with /abs fallback) and cache it to disk."""
    canonical_id = normalize_arxiv_id(arxiv_id)
    if not canonical_id:
        raise ValueError(f"Invalid arXiv ID: {arxiv_id!r}")

    html_url = f"https://arxiv.org/html/{canonical_id}"
    abs_url = f"https://arxiv.org/abs/{canonical_id}"
    cache_path = _resolve_cache_path(canonical_id, cache_dir)

    if not force_refresh and cache_path.is_file():
        raw = cache_path.read_text(encoding="utf-8", errors="replace")
        cached_source, cached_text = _parse_cached_content(raw)
        if cached_text.strip():
            return FetchedPaperText(
                arxiv_id=canonical_id,
                source_type=cached_source,
                text=cached_text[:max_chars],
                cache_path=cache_path,
                from_cache=True,
                html_url=html_url,
                abs_url=abs_url,
            )

    source_type: Literal["arxiv_html", "arxiv_abs"] = "arxiv_html"
    extracted_text = ""

    headers = {
        "User-Agent": "EmbodiedPaperDaily/1.0 (+https://github.com/Skylarkkkk/paper_daily)"
    }
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=30.0,
        headers=headers,
    ) as client:
        try:
            resp = await client.get(html_url)
            if resp.status_code == 200 and resp.text:
                candidate = _extract_arxiv_html_text(resp.text)
                if len(candidate) >= 500:
                    extracted_text = candidate
                    source_type = "arxiv_html"
        except httpx.HTTPError:
            pass

        if len(extracted_text) < 500:
            abs_resp = await client.get(abs_url)
            abs_resp.raise_for_status()
            extracted_text = _extract_arxiv_abs_text(abs_resp.text)
            source_type = "arxiv_abs"

    truncated = extracted_text[:max_chars]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        f"<!-- source_type:{source_type} -->\n{truncated}",
        encoding="utf-8",
    )

    return FetchedPaperText(
        arxiv_id=canonical_id,
        source_type=source_type,
        text=truncated,
        cache_path=cache_path,
        from_cache=False,
        html_url=html_url,
        abs_url=abs_url,
    )
