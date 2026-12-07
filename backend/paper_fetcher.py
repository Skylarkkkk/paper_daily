"""arXiv full-text HTML fetcher with abs fallback and local disk cache."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
from bs4 import BeautifulSoup

from backend.schemas import normalize_arxiv_id

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_DIR = PROJECT_ROOT / "cache" / "papers"
_META_HEADER_RE = re.compile(r"^<!--\s*source_type:(arxiv_html|arxiv_pdf|arxiv_abs)\s*-->\r?\n")
_REFS_HEADING_RE = re.compile(r"(?im)^\s*(?:references|bibliography)\s*$")


@dataclass
class FetchedPaperText:
    arxiv_id: str
    source_type: Literal["arxiv_html", "arxiv_pdf", "arxiv_abs"]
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


def _parse_cached_content(raw: str) -> tuple[Literal["arxiv_html", "arxiv_pdf", "arxiv_abs"], str]:
    match = _META_HEADER_RE.match(raw)
    if match:
        raw_src = match.group(1)
        if raw_src == "arxiv_abs":
            return "arxiv_abs", raw[match.end() :]
        if raw_src == "arxiv_pdf":
            return "arxiv_pdf", raw[match.end() :]
        return "arxiv_html", raw[match.end() :]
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


def _has_substantial_body(text: str, min_pre_ref_chars: int = 3500) -> bool:
    """Detect broken LaTeXML HTML builds that contain only title/abstract + References."""
    if not text:
        return False
    m = _REFS_HEADING_RE.search(text)
    body = text[: m.start()] if m else text
    return len(body.strip()) >= min_pre_ref_chars


def _extract_arxiv_pdf_text(pdf_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except Exception:
        return ""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages_text: list[str] = []
        for page in reader.pages:
            t = page.extract_text() or ""
            if t.strip():
                pages_text.append(t)
        return _clean_whitespace("\n\n".join(pages_text))
    except Exception:
        return ""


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

    source_type: Literal["arxiv_html", "arxiv_pdf", "arxiv_abs"] = "arxiv_html"
    extracted_text = ""
    pdf_url = f"https://arxiv.org/pdf/{canonical_id}"

    headers = {
        "User-Agent": "EmbodiedPaperDaily/1.0 (+https://github.com/Skylarkkkk/paper_daily)"
    }
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=45.0,
        headers=headers,
    ) as client:
        html_candidate = ""
        try:
            resp = await client.get(html_url)
            if resp.status_code == 200 and resp.text:
                html_candidate = _extract_arxiv_html_text(resp.text)
                if _has_substantial_body(html_candidate):
                    extracted_text = html_candidate
                    source_type = "arxiv_html"
        except httpx.HTTPError:
            pass

        # Fallback to full PDF text when arXiv HTML 404s or has broken/partial LaTeXML body
        if not extracted_text:
            try:
                pdf_resp = await client.get(pdf_url)
                if pdf_resp.status_code == 200 and pdf_resp.content:
                    pdf_candidate = _extract_arxiv_pdf_text(pdf_resp.content)
                    if len(pdf_candidate) >= 1000:
                        extracted_text = pdf_candidate
                        source_type = "arxiv_pdf"
            except httpx.HTTPError:
                pass

        if not extracted_text and len(html_candidate) >= 500:
            extracted_text = html_candidate
            source_type = "arxiv_html"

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
