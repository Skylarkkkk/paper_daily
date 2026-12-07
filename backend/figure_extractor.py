"""Hybrid author figure extractor (arXiv HTML direct URLs + PyMuPDF PDF crop fallback)."""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from backend.schemas import PaperFigure, normalize_arxiv_id

logger = logging.getLogger("figure_extractor")

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_PIPELINE_RE = re.compile(
    r"\b(overview|pipeline|framework|architecture|system|method|bilevel|workflow|paradigm|schematic|retarget|stack|model|diagram|approach)\b",
    re.IGNORECASE,
)
_FIG_CAPTION_RE = re.compile(r"^(?:Figure|Fig\.?)\s*(\d+)\s*[:.]\s*", re.IGNORECASE)


def _safe_id(canonical_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", canonical_id).strip("_")


def _clean_caption(text: str, max_len: int = 280) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _classify_figure_role(fig_num: int, caption: str) -> Literal["pipeline", "teaser", "figure"]:
    if _PIPELINE_RE.search(caption):
        return "pipeline"
    if fig_num == 1:
        return "teaser"
    return "figure"


def _select_best_figures(
    candidates: list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]],
    max_figures: int = 2,
) -> list[PaperFigure]:
    """Choose up to max_figures prioritizing 1 pipeline overview + 1 teaser."""
    if not candidates:
        return []

    chosen: list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]] = []
    used_nums: set[int] = set()

    # 1. Best pipeline/overview figure (prefer Fig 1..4)
    pipelines = [c for c in candidates if c[1] == "pipeline"]
    if pipelines:
        # Prefer dedicated overview Fig 2/3 over Fig 1 if both exist, else Fig 1
        pipelines.sort(key=lambda c: (0 if c[0] in (2, 3) else 1, c[0]))
        best_pipe = pipelines[0]
        chosen.append(best_pipe)
        used_nums.add(best_pipe[0])

    # 2. Teaser Figure 1 (if not already selected)
    teasers = [c for c in candidates if c[0] == 1 and c[0] not in used_nums]
    if teasers and len(chosen) < max_figures:
        t = teasers[0]
        chosen.append((t[0], "teaser", t[2], t[3]))
        used_nums.add(t[0])

    # 3. Fill remaining slots with earliest figures
    for c in sorted(candidates, key=lambda item: item[0]):
        if len(chosen) >= max_figures:
            break
        if c[0] not in used_nums:
            chosen.append(c)
            used_nums.add(c[0])

    return [
        PaperFigure(
            figure_id=f"Figure {num}",
            role=role,
            url=url,
            caption=_clean_caption(cap),
        )
        for num, role, url, cap in chosen[:max_figures]
    ]


async def _extract_from_arxiv_html(
    client: httpx.AsyncClient,
    canonical_id: str,
) -> list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]]:
    """Tier 1: Extract direct raster figure URLs from https://arxiv.org/html/<id> (0 KB local)."""
    html_url = f"https://arxiv.org/html/{canonical_id}"
    try:
        resp = await client.get(html_url)
        if resp.status_code != 200 or not resp.text:
            return []
    except httpx.HTTPError:
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    base_url = str(resp.url)
    base_tag = soup.find("base")
    if base_tag and base_tag.get("href"):
        base_url = urljoin(base_url, str(base_tag["href"]))

    top_figs = [f for f in soup.find_all("figure") if not f.find_parent("figure")]
    results: list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]] = []

    for fig in top_figs[:8]:
        imgs = [im for im in fig.find_all("img") if im.get("src")]
        # Only use direct HTML URL when the figure is a single unified image (not a 4-panel grid)
        if len(imgs) != 1:
            continue

        caps = fig.find_all("figcaption")
        caption = caps[-1].get_text(" ", strip=True) if caps else ""
        m = _FIG_CAPTION_RE.match(caption)
        if not m:
            continue
        fig_num = int(m.group(1))
        if fig_num > 5:
            continue

        src = str(imgs[0].get("src", "")).strip()
        if not src or src.startswith("data:"):
            continue
        full_url = urljoin(base_url, src)

        try:
            head = await client.head(full_url)
            ctype = (head.headers.get("content-type") or "").lower()
            clen = int(head.headers.get("content-length") or 0)
            if head.status_code != 200 or not ctype.startswith("image/"):
                continue
            if clen and clen < 5000:
                continue
        except Exception:
            continue

        role = _classify_figure_role(fig_num, caption)
        results.append((fig_num, role, full_url, caption))

    return results


def _crop_pdf_figures_sync(
    pdf_bytes: bytes,
    canonical_id: str,
    target_date: str,
    repo_root: Path,
    needed_nums: set[int] | None = None,
    max_figures: int = 2,
) -> list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]]:
    """Tier 2: Crop Figure 1..4 visual regions above captions from arXiv PDF into compressed WebP."""
    try:
        import fitz  # PyMuPDF
        from PIL import Image
    except Exception as exc:
        logger.warning("PyMuPDF/Pillow unavailable for PDF figure crop: %s", exc)
        return []

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    candidates: list[tuple[int, Literal["pipeline", "teaser", "figure"], int, fitz.Rect, str]] = []
    seen_nums: set[int] = set()

    max_pages = min(6, len(doc))
    for page_idx in range(max_pages):
        page = doc[page_idx]
        pw, ph = page.rect.width, page.rect.height
        blocks = page.get_text("blocks")

        # Locate Figure 1..4 caption blocks
        caption_blocks: list[tuple[int, fitz.Rect, str]] = []
        for b in blocks:
            if len(b) < 5 or not isinstance(b[4], str):
                continue
            txt = re.sub(r"\s+", " ", b[4]).strip()
            m = _FIG_CAPTION_RE.match(txt)
            if not m:
                continue
            fig_num = int(m.group(1))
            if fig_num < 1 or fig_num > 4 or fig_num in seen_nums:
                continue
            if needed_nums is not None and fig_num not in needed_nums:
                continue
            rect = fitz.Rect(b[0], b[1], b[2], b[3])
            caption_blocks.append((fig_num, rect, txt))

        if not caption_blocks:
            continue

        # Collect visual element boxes on this page (embedded images + vector drawings)
        visual_rects: list[fitz.Rect] = []
        for img_info in page.get_image_info(xrefs=False):
            bbox = img_info.get("bbox")
            if bbox:
                r = fitz.Rect(bbox)
                if r.width > 12 and r.height > 12 and r.y0 > 20 and r.y1 < ph - 20:
                    visual_rects.append(r)

        for d in page.get_drawings():
            r = d.get("rect")
            if r is None:
                continue
            rr = fitz.Rect(r)
            if (rr.width > 6 or rr.height > 6) and rr.width < pw * 0.98 and rr.height < ph * 0.85:
                if rr.y0 > 24 and rr.y1 < ph - 24:
                    visual_rects.append(rr)

        # Body-text paragraph blocks (long prose blocks that bound figure regions vertically)
        body_blocks: list[fitz.Rect] = []
        for b in blocks:
            if len(b) < 5 or not isinstance(b[4], str):
                continue
            txt = re.sub(r"\s+", " ", b[4]).strip()
            r = fitz.Rect(b[0], b[1], b[2], b[3])
            # Long text paragraph (not a caption and not a short diagram label)
            if len(txt) >= 130 and not _FIG_CAPTION_RE.match(txt):
                body_blocks.append(r)

        for fig_num, cap_rect, cap_txt in caption_blocks:
            # Determine whether full-width or single-column caption
            is_wide = cap_rect.width > pw * 0.55
            col_x0 = 24.0 if is_wide else max(24.0, cap_rect.x0 - 20.0)
            col_x1 = pw - 24.0 if is_wide else min(pw - 24.0, cap_rect.x1 + 20.0)

            # Find lowest body-text paragraph above the caption in the same horizontal span
            top_limit = 30.0
            for br in body_blocks:
                if br.y1 <= cap_rect.y0 - 15:
                    horiz_overlap = min(br.x1, col_x1) - max(br.x0, col_x0)
                    if horiz_overlap > 40:
                        top_limit = max(top_limit, br.y1 + 4.0)

            # Union visual elements sitting between top_limit and cap_rect.y0
            matched: list[fitz.Rect] = []
            for vr in visual_rects:
                if vr.y1 <= cap_rect.y0 + 6 and vr.y0 >= top_limit - 12:
                    horiz_overlap = min(vr.x1, col_x1 + 10) - max(vr.x0, col_x0 - 10)
                    if horiz_overlap > 10:
                        matched.append(vr)

            # Also include short text labels inside the figure vertical band
            if matched:
                union = fitz.Rect(matched[0])
                for r in matched[1:]:
                    union |= r
                for b in blocks:
                    if len(b) < 5 or not isinstance(b[4], str):
                        continue
                    r = fitz.Rect(b[0], b[1], b[2], b[3])
                    txt = re.sub(r"\s+", " ", b[4]).strip()
                    if (
                        len(txt) < 130
                        and r.y1 <= cap_rect.y0 + 2
                        and r.y0 >= max(top_limit, union.y0 - 22)
                        and r.x0 >= col_x0 - 10
                        and r.x1 <= col_x1 + 10
                    ):
                        union |= r
            else:
                # Fallback band directly above caption if PDF uses unparsed form XObjects
                if cap_rect.y0 - top_limit < 80:
                    continue
                union = fitz.Rect(col_x0, top_limit, col_x1, cap_rect.y0 - 2)

            # Sanity-check crop size
            if union.width < 120 or union.height < 65:
                continue

            pad = 8.0
            crop_rect = fitz.Rect(
                max(12.0, union.x0 - pad),
                max(12.0, union.y0 - pad),
                min(pw - 12.0, union.x1 + pad),
                min(cap_rect.y0 - 1.0, union.y1 + pad),
            )
            if crop_rect.height < 60 or crop_rect.width < 120:
                continue

            role = _classify_figure_role(fig_num, cap_txt)
            candidates.append((fig_num, role, page_idx, crop_rect, cap_txt))
            seen_nums.add(fig_num)

    if not candidates:
        doc.close()
        return []

    # Rank and keep top max_figures before rendering WebPs
    ranked_meta = _select_best_figures(
        [(num, role, f"__page_{pidx}", cap) for num, role, pidx, _, cap in candidates],
        max_figures=max_figures,
    )
    selected_ids = {int(f.figure_id.split()[-1]) for f in ranked_meta}

    out_dir = repo_root / "data" / "figures" / target_date
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_pid = _safe_id(canonical_id)

    saved: list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]] = []
    for fig_num, role, page_idx, crop_rect, cap_txt in candidates:
        if fig_num not in selected_ids:
            continue
        page = doc[page_idx]
        pix = page.get_pixmap(clip=crop_rect, dpi=180, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        if img.width > 1600:
            new_h = max(1, int(img.height * (1600 / img.width)))
            img = img.resize((1600, new_h), Image.Resampling.LANCZOS)

        fname = f"{safe_pid}_fig{fig_num}.webp"
        out_path = out_dir / fname
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=84, method=4)
        out_path.write_bytes(buf.getvalue())
        rel_url = f"data/figures/{target_date}/{fname}"
        saved.append((fig_num, role, rel_url, cap_txt))

    doc.close()
    return saved


async def extract_paper_figures(
    arxiv_id: str,
    target_date: str,
    repo_root: Path | None = None,
    max_figures: int = 2,
) -> list[PaperFigure]:
    """Extract 1-2 key author figures (Pipeline Overview + Teaser) via HTML direct URLs or PDF crop."""
    canonical_id = normalize_arxiv_id(arxiv_id)
    if not canonical_id:
        return []

    root = Path(repo_root) if repo_root is not None else PROJECT_ROOT
    headers = {
        "User-Agent": "EmbodiedPaperDaily/1.0 (+https://github.com/Skylarkkkk/paper_daily)"
    }

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=35.0,
        headers=headers,
    ) as client:
        html_cands = await _extract_from_arxiv_html(client, canonical_id)
        has_pipeline = any(c[1] == "pipeline" for c in html_cands)

        # If Tier 1 already captured a pipeline figure (or max_figures clean figures), no PDF needed!
        if html_cands and (has_pipeline or len(html_cands) >= max_figures):
            return _select_best_figures(html_cands, max_figures=max_figures)

        # Tier 2: PDF crop fallback for papers missing HTML images (e.g., vector PDFs or broken LaTeXML)
        pdf_cands: list[tuple[int, Literal["pipeline", "teaser", "figure"], str, str]] = []
        try:
            pdf_resp = await client.get(f"https://arxiv.org/pdf/{canonical_id}")
            if pdf_resp.status_code == 200 and pdf_resp.content:
                existing_nums = {c[0] for c in html_cands}
                needed = {1, 2, 3, 4} - existing_nums if html_cands else None
                pdf_cands = _crop_pdf_figures_sync(
                    pdf_resp.content,
                    canonical_id=canonical_id,
                    target_date=target_date,
                    repo_root=root,
                    needed_nums=needed,
                    max_figures=max_figures,
                )
        except Exception as exc:
            logger.warning("PDF figure extraction failed for %s: %s", canonical_id, exc)

        combined = html_cands + pdf_cands
        return _select_best_figures(combined, max_figures=max_figures)
