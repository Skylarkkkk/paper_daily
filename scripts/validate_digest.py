"""Strict validator for DailyDigest JSON files and payloads.

Can be imported as a module (`validate_digest_data`) or run as a CLI:
    python scripts/validate_digest.py data/digests/YYYY-MM-DD.json [--ledger data/pushed_papers.json] [--ignore-ledger]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.schemas import (  # noqa: E402
    DailyDigest,
    PushedPapersLedger,
    is_duplicate_paper,
    normalize_arxiv_id,
    normalize_title_en,
    normalize_url,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_non_empty_str_list(values: Any) -> bool:
    return isinstance(values, list) and any(
        isinstance(item, str) and bool(item.strip()) for item in values
    )


def _is_valid_http_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    stripped = url.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        return False
    parts = urlsplit(stripped)
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def load_ledger(ledger_path: Path | None) -> PushedPapersLedger:
    """Load pushed papers ledger from disk, returning an empty ledger if absent."""
    if ledger_path is None or not ledger_path.exists():
        return PushedPapersLedger(updated_at="", entries=[])
    raw = json.loads(ledger_path.read_text(encoding="utf-8"))
    return PushedPapersLedger.model_validate(raw)


def validate_digest_data(
    digest_dict: dict[str, Any] | DailyDigest,
    ledger: PushedPapersLedger | None = None,
    strict_dedup: bool = True,
) -> tuple[bool, list[str]]:
    """Validate a DailyDigest payload against schema, content completeness, URL, and dedup rules."""
    errors: list[str] = []

    raw_payload: dict[str, Any] | None = None
    if isinstance(digest_dict, DailyDigest):
        digest = digest_dict
    elif isinstance(digest_dict, dict):
        raw_payload = digest_dict
        try:
            digest = DailyDigest.model_validate(digest_dict)
        except ValidationError as exc:
            for err in exc.errors():
                loc = ".".join(str(part) for part in err.get("loc", ()))
                msg = err.get("msg", "validation error")
                errors.append(f"schema[{loc}]: {msg}")
            return False, errors
    else:
        return False, ["schema: digest payload must be a dict or DailyDigest instance"]

    if not _DATE_RE.match(digest.date):
        errors.append(f"digest.date must match YYYY-MM-DD, got '{digest.date}'")
    if not _is_non_empty_str(digest.trend_summary):
        errors.append("digest.trend_summary must be non-empty")

    # Sunday edition must include Weekly Spotlight with comparison_table and top_reproduce_projects
    if digest.edition_type == "sunday":
        if digest.weekly_spotlight is None:
            errors.append("sunday edition requires non-null weekly_spotlight")
        else:
            if not digest.weekly_spotlight.comparison_table:
                errors.append(
                    "sunday weekly_spotlight.comparison_table must be non-empty"
                )
            if not digest.weekly_spotlight.top_reproduce_projects:
                errors.append(
                    "sunday weekly_spotlight.top_reproduce_projects must be non-empty"
                )
            for idx, proj in enumerate(digest.weekly_spotlight.top_reproduce_projects):
                if proj.code_url and not _is_valid_http_url(proj.code_url):
                    errors.append(
                        f"weekly_spotlight.top_reproduce_projects[{idx}].code_url is not a valid http(s) URL: '{proj.code_url}'"
                    )

    seen_ids: dict[str, int] = {}
    seen_urls: dict[str, int] = {}
    seen_titles: dict[str, int] = {}

    raw_papers = (
        raw_payload.get("papers")
        if isinstance(raw_payload, dict) and isinstance(raw_payload.get("papers"), list)
        else None
    )

    for idx, paper in enumerate(digest.papers):
        label = f"papers[{idx}] ({paper.arxiv_id or paper.paper_uid or 'unknown'})"

        # Strict integer check for stars (reject booleans or non-int coerced floats if raw_payload available)
        stars = paper.tldr_and_rating.stars
        if isinstance(stars, bool) or not isinstance(stars, int) or not (1 <= stars <= 5):
            errors.append(f"{label}: tldr_and_rating.stars must be an integer in 1..5")
        if raw_papers is not None and idx < len(raw_papers):
            raw_stars = (
                raw_papers[idx].get("tldr_and_rating", {}).get("stars")
                if isinstance(raw_papers[idx], dict)
                else None
            )
            if isinstance(raw_stars, bool) or not isinstance(raw_stars, int):
                errors.append(
                    f"{label}: tldr_and_rating.stars must be a strict integer, got {type(raw_stars).__name__}"
                )

        # Module 1: TLDR & Rating
        if not _is_non_empty_str(paper.tldr_and_rating.tldr):
            errors.append(f"{label}: tldr_and_rating.tldr must be non-empty")
        if not _is_non_empty_str(paper.tldr_and_rating.rating_reason):
            errors.append(f"{label}: tldr_and_rating.rating_reason must be non-empty")

        # Module 2: Metadata & Links
        if not _is_non_empty_str(paper.metadata.title_en):
            errors.append(f"{label}: metadata.title_en must be non-empty")
        if not _is_non_empty_str(paper.metadata.title_zh):
            errors.append(f"{label}: metadata.title_zh must be non-empty")
        if not _is_non_empty_str_list(paper.metadata.authors):
            errors.append(f"{label}: metadata.authors must be a non-empty list")

        links = paper.metadata.links
        if not _is_valid_http_url(links.arxiv_abs):
            errors.append(
                f"{label}: metadata.links.arxiv_abs must be a valid http(s) URL, got '{links.arxiv_abs}'"
            )
        for link_field in ("arxiv_html", "arxiv_pdf", "project", "code", "weights"):
            link_val = getattr(links, link_field, None)
            if link_val is not None and str(link_val).strip() != "":
                if not _is_valid_http_url(str(link_val)):
                    errors.append(
                        f"{label}: metadata.links.{link_field} must be a valid http(s) URL, got '{link_val}'"
                    )

        for f_idx, fig in enumerate(paper.key_figures):
            fig_url = (fig.url or "").strip()
            is_rel_fig = fig_url.startswith("data/figures/") and ".." not in fig_url
            if not (_is_valid_http_url(fig_url) or is_rel_fig):
                errors.append(
                    f"{label}: key_figures[{f_idx}].url must be http(s) or data/figures/... path, got '{fig_url}'"
                )

        # Module 3: Motivation
        if not _is_non_empty_str_list(paper.motivation.pain_points):
            errors.append(f"{label}: motivation.pain_points must be non-empty")
        if not _is_non_empty_str(paper.motivation.core_insight):
            errors.append(f"{label}: motivation.core_insight must be non-empty")

        # Module 4: Methodology
        if not _is_non_empty_str(paper.methodology.overview):
            errors.append(f"{label}: methodology.overview must be non-empty")
        if not _is_non_empty_str(paper.methodology.io_spec):
            errors.append(f"{label}: methodology.io_spec must be non-empty")
        if not _is_non_empty_str(paper.methodology.training_mechanism):
            errors.append(f"{label}: methodology.training_mechanism must be non-empty")

        # Module 5: Formulas & Algorithm
        has_valid_formula = any(
            _is_non_empty_str(f.name)
            and _is_non_empty_str(f.latex)
            and _is_non_empty_str(f.explanation)
            for f in paper.formulas_and_algorithm.key_formulas
        )
        has_pseudocode = _is_non_empty_str(paper.formulas_and_algorithm.pseudocode)
        if not (has_valid_formula or has_pseudocode):
            errors.append(
                f"{label}: formulas_and_algorithm requires at least one valid key_formula or non-empty pseudocode"
            )

        # Module 6: Experiments
        if not _is_non_empty_str(paper.experiments.key_quantitative_results):
            errors.append(
                f"{label}: experiments.key_quantitative_results must be non-empty"
            )

        # Module 7: Limitations & Takeaways
        if not _is_non_empty_str_list(paper.limitations_and_takeaways.limitations):
            errors.append(
                f"{label}: limitations_and_takeaways.limitations must be non-empty"
            )
        if not _is_non_empty_str_list(
            paper.limitations_and_takeaways.dexterous_hand_takeaways
        ):
            errors.append(
                f"{label}: limitations_and_takeaways.dexterous_hand_takeaways must be non-empty"
            )
        if not _is_non_empty_str(paper.limitations_and_takeaways.abstract_en):
            errors.append(
                f"{label}: limitations_and_takeaways.abstract_en must be non-empty"
            )

        # Within-day triple deduplication
        norm_id = normalize_arxiv_id(paper.arxiv_id)
        norm_url = normalize_url(links.arxiv_abs)
        norm_title = normalize_title_en(paper.metadata.title_en)

        if norm_id:
            if norm_id in seen_ids:
                errors.append(
                    f"{label}: duplicate arxiv_id '{norm_id}' within same digest (first at papers[{seen_ids[norm_id]}])"
                )
            else:
                seen_ids[norm_id] = idx

        if norm_url:
            if norm_url in seen_urls:
                errors.append(
                    f"{label}: duplicate normalized URL '{norm_url}' within same digest (first at papers[{seen_urls[norm_url]}])"
                )
            else:
                seen_urls[norm_url] = idx

        if norm_title:
            if norm_title in seen_titles:
                errors.append(
                    f"{label}: duplicate normalized title_en '{norm_title}' within same digest (first at papers[{seen_titles[norm_title]}])"
                )
            else:
                seen_titles[norm_title] = idx

        # Historical ledger triple deduplication
        if strict_dedup and ledger is not None:
            is_dup, reason = is_duplicate_paper(
                paper.arxiv_id,
                links.arxiv_abs,
                paper.metadata.title_en,
                ledger,
            )
            if is_dup:
                errors.append(f"{label}: duplicates pushed_papers ledger ({reason})")

    return len(errors) == 0, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a DailyDigest JSON file against schema, completeness, URL, and deduplication rules."
    )
    parser.add_argument(
        "digest_path",
        type=Path,
        help="Path to data/digests/YYYY-MM-DD.json",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=REPO_ROOT / "data" / "pushed_papers.json",
        help="Path to pushed_papers.json ledger (default: data/pushed_papers.json)",
    )
    parser.add_argument(
        "--ignore-ledger",
        action="store_true",
        help="Skip cross-day deduplication check against pushed_papers.json",
    )
    args = parser.parse_args(argv)

    if not args.digest_path.exists():
        print(f"[FAIL] Digest file not found: {args.digest_path}", file=sys.stderr)
        return 1

    try:
        digest_dict = json.loads(args.digest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[FAIL] Failed to parse JSON '{args.digest_path}': {exc}", file=sys.stderr)
        return 1

    ledger: PushedPapersLedger | None = None
    if not args.ignore_ledger:
        try:
            ledger = load_ledger(args.ledger)
        except Exception as exc:
            print(f"[FAIL] Failed to load ledger '{args.ledger}': {exc}", file=sys.stderr)
            return 1

    ok, errors = validate_digest_data(
        digest_dict,
        ledger=ledger,
        strict_dedup=not args.ignore_ledger,
    )
    if ok:
        print(f"[PASS] {args.digest_path} validated successfully.")
        return 0

    print(f"[FAIL] {args.digest_path} failed validation with {len(errors)} error(s):", file=sys.stderr)
    for err in errors:
        print(f"  - {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
