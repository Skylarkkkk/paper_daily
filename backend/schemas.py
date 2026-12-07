"""Pydantic v2 data contracts and triple-deduplication helpers."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

EditionType = Literal["weekday", "saturday", "sunday"]
SectionType = Literal["dexterous_hands", "expanded_embodied"]

_ARXIV_URL_RE = re.compile(
    r"^(?:https?://)?(?:(?:www|export)\.)?arxiv\.org/(?:abs|html|pdf|src|e-print)/(.+)$",
    re.IGNORECASE,
)
_ARXIV_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)
_ARXIV_PREFIX_RE = re.compile(r"^arxiv:\s*", re.IGNORECASE)


class TldrAndRating(BaseModel):
    tldr: str
    stars: int = Field(ge=1, le=5)
    rating_reason: str


class PaperLinks(BaseModel):
    arxiv_abs: str
    arxiv_html: str | None = None
    arxiv_pdf: str | None = None
    project: str | None = None
    code: str | None = None
    weights: str | None = None


class OpenSourceInfo(BaseModel):
    has_code: bool
    has_weights: bool
    has_project: bool
    status_note: str


class PaperMetadata(BaseModel):
    title_en: str
    title_zh: str
    authors: list[str]
    affiliations: list[str]
    published_date: str
    source_type: str = "arxiv_html"
    links: PaperLinks
    open_source: OpenSourceInfo


class PaperMotivation(BaseModel):
    pain_points: list[str]
    core_insight: str


class PaperMethodology(BaseModel):
    overview: str
    io_spec: str
    training_mechanism: str
    data_and_metrics: str


class KeyFormula(BaseModel):
    name: str
    latex: str
    explanation: str


class PaperFormulasAndAlgorithm(BaseModel):
    key_formulas: list[KeyFormula]
    reward_or_loss_design: str
    pseudocode: str = ""


class PaperExperiments(BaseModel):
    simulators: list[str]
    real_world_platforms: list[str]
    hand_models: list[str]
    baselines_comparison: list[str] = Field(default_factory=list)
    key_quantitative_results: str
    ablation_findings: list[str]


class PaperLimitationsAndTakeaways(BaseModel):
    limitations: list[str]
    dexterous_hand_takeaways: list[str]
    abstract_en: str


class PaperFigure(BaseModel):
    figure_id: str = Field(min_length=1)
    role: Literal["pipeline", "teaser", "figure"] = "pipeline"
    url: str = Field(min_length=1)
    caption: str = ""


class PaperDigestEntry(BaseModel):
    paper_uid: str
    index_in_day: int
    arxiv_id: str
    section: SectionType
    sub_category: str
    tags: list[str]
    is_backfill: bool = False
    key_figures: list[PaperFigure] = Field(default_factory=list)
    tldr_and_rating: TldrAndRating
    metadata: PaperMetadata
    motivation: PaperMotivation
    methodology: PaperMethodology
    formulas_and_algorithm: PaperFormulasAndAlgorithm
    experiments: PaperExperiments
    limitations_and_takeaways: PaperLimitationsAndTakeaways


class SpotlightComparisonRow(BaseModel):
    theme: str
    representative_papers: list[str]
    core_route: str
    real_robot_status: str
    open_source_status: str
    key_takeaway: str


class TopReproduceProject(BaseModel):
    rank: int
    title: str
    arxiv_id: str
    code_url: str | None = None
    hardware_requirement: str
    reproduce_reason: str


class WeeklySpotlight(BaseModel):
    week_range: str
    overview: str
    comparison_table: list[SpotlightComparisonRow]
    top_reproduce_projects: list[TopReproduceProject]


class SectionNotes(BaseModel):
    dexterous_hands: str
    expanded_embodied: str


class DailyDigest(BaseModel):
    date: str
    timezone: str = "Asia/Shanghai"
    edition_type: EditionType
    generated_at: str
    trend_summary: str
    section_notes: SectionNotes
    weekly_spotlight: WeeklySpotlight | None = None
    papers: list[PaperDigestEntry]


class DigestIndexItem(BaseModel):
    date: str
    edition_type: EditionType
    total_papers: int
    dexterous_count: int
    expanded_count: int
    open_source_count: int
    five_star_count: int
    trend_preview: str
    has_weekly_spotlight: bool


class DigestIndex(BaseModel):
    updated_at: str
    total_days: int
    total_papers: int
    dates: list[DigestIndexItem]


class PushedPaperRecord(BaseModel):
    arxiv_id: str
    normalized_url: str
    normalized_title: str
    title_en: str
    pushed_date: str


class PushedPapersLedger(BaseModel):
    updated_at: str
    entries: list[PushedPaperRecord]


class FavoritePaperRecord(BaseModel):
    arxiv_id: str
    origin_date: str
    saved_at: str
    paper: PaperDigestEntry


class FavoritesCollection(BaseModel):
    updated_at: str
    items: list[FavoritePaperRecord] = Field(default_factory=list)


def normalize_arxiv_id(raw: str) -> str:
    """Normalize an arXiv identifier or arXiv URL to its canonical versionless ID."""
    if not raw:
        return ""
    value = raw.strip()
    value = _ARXIV_PREFIX_RE.sub("", value).strip()

    match = _ARXIV_URL_RE.match(value)
    if match:
        value = match.group(1)

    # Strip query string and fragment if present
    value = value.split("?", 1)[0].split("#", 1)[0].strip()
    value = value.strip("/")

    if value.lower().endswith(".pdf"):
        value = value[:-4]

    value = _ARXIV_VERSION_RE.sub("", value)
    return value.strip("/")


def normalize_url(url: str) -> str:
    """Normalize URL to https, lowercase host, no query/fragment/trailing slash, canonical arXiv abs."""
    if not url:
        return ""
    raw = url.strip()
    if not raw:
        return ""

    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = f"https://{raw.lstrip('/')}"

    parts = urlsplit(raw)
    netloc = parts.netloc.lower()
    if netloc.endswith(":443"):
        netloc = netloc[:-4]
    elif netloc.endswith(":80"):
        netloc = netloc[:-3]

    path = parts.path.rstrip("/")

    if netloc in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        arxiv_match = re.match(r"^/(?:abs|html|pdf)/(.+)$", path, re.IGNORECASE)
        if arxiv_match:
            canonical_id = normalize_arxiv_id(arxiv_match.group(1))
            if canonical_id:
                return f"https://arxiv.org/abs/{canonical_id}"
        netloc = "arxiv.org"

    if not path:
        return f"https://{netloc}"
    return f"https://{netloc}{path}"


def normalize_title_en(title_en: str) -> str:
    """Normalize English title by stripping, lowercasing, and removing all whitespace."""
    if not title_en:
        return ""
    return re.sub(r"\s+", "", title_en.strip().lower())


def is_duplicate_paper(
    arxiv_id: str,
    url: str,
    title_en: str,
    ledger: PushedPapersLedger,
) -> tuple[bool, str | None]:
    """Check whether a candidate paper duplicates any record in the ledger."""
    norm_id = normalize_arxiv_id(arxiv_id)
    norm_url = normalize_url(url)
    norm_title = normalize_title_en(title_en)

    for entry in ledger.entries:
        entry_id = normalize_arxiv_id(entry.arxiv_id)
        if norm_id and entry_id and norm_id == entry_id:
            return True, f"duplicate_arxiv_id:{norm_id}"

        entry_url = normalize_url(entry.normalized_url)
        if norm_url and entry_url and norm_url == entry_url:
            return True, f"duplicate_url:{norm_url}"

        entry_title = (
            normalize_title_en(entry.normalized_title)
            if entry.normalized_title
            else normalize_title_en(entry.title_en)
        )
        if norm_title and entry_title and norm_title == entry_title:
            return True, f"duplicate_title:{norm_title}"

    return False, None
