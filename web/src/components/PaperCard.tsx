import {
  BookOpen,
  Code2,
  ExternalLink,
  Globe,
  MessageSquare,
  Package,
  Star,
} from 'lucide-react';
import type { PaperDigestEntry } from '../types';
import { formatPaperNumber } from '../utils/mathMarkdown';

interface PaperCardProps {
  paper: PaperDigestEntry;
  onOpenReader: (paper: PaperDigestEntry, focusChat?: boolean) => void;
}

export function renderStars(stars: number): number[] {
  const clamped = Math.max(1, Math.min(5, Math.round(stars || 1)));
  return [1, 2, 3, 4, 5].map((n) => (n <= clamped ? 1 : 0));
}

export function PaperCard({ paper, onOpenReader }: PaperCardProps) {
  const { metadata, tldr_and_rating } = paper;
  const { links, open_source } = metadata;
  const starArr = renderStars(tldr_and_rating.stars);

  const sectionLabel =
    paper.section === 'dexterous_hands' ? '板块一 · 灵巧手' : '板块二 · 拓展领域';
  const sectionClass =
    paper.section === 'dexterous_hands'
      ? 'section-pill--dex'
      : 'section-pill--exp';

  const authorsPreview =
    metadata.authors.length > 5
      ? `${metadata.authors.slice(0, 5).join(', ')} 等 ${metadata.authors.length} 人`
      : metadata.authors.join(', ');

  return (
    <article className="paper-card">
      <div className="paper-card-meta-row">
        <div className="paper-card-ids">
          <span className="paper-num">{formatPaperNumber(paper.index_in_day)}</span>
          <a
            href={links.arxiv_abs}
            target="_blank"
            rel="noopener noreferrer"
            className="mono-id mono-id--link"
            title="在 arXiv 查看摘要"
          >
            arXiv:{paper.arxiv_id}
          </a>
          <span className={`section-pill ${sectionClass}`}>{sectionLabel}</span>
          {paper.sub_category && (
            <span className="subcat-pill">{paper.sub_category}</span>
          )}
          {paper.is_backfill && <span className="backfill-pill">补录</span>}
        </div>

        <div
          className="star-rating"
          title={`推荐星级 ${tldr_and_rating.stars}/5：${tldr_and_rating.rating_reason}`}
          aria-label={`推荐星级 ${tldr_and_rating.stars} 星`}
        >
          {starArr.map((filled, idx) => (
            <Star
              key={idx}
              size={14}
              className={filled ? 'star-filled' : 'star-empty'}
              fill={filled ? 'currentColor' : 'none'}
            />
          ))}
          <span className="star-num">{tldr_and_rating.stars}.0</span>
        </div>
      </div>

      <div
        className="paper-card-titles"
        onClick={() => onOpenReader(paper, false)}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            onOpenReader(paper, false);
          }
        }}
      >
        <h3 className="paper-title-en">{metadata.title_en}</h3>
        <p className="paper-title-zh">{metadata.title_zh}</p>
      </div>

      <div className="paper-authors-line">
        {authorsPreview && <span className="paper-authors">{authorsPreview}</span>}
        {metadata.affiliations.length > 0 && (
          <span className="paper-affils">
            · {metadata.affiliations.slice(0, 3).join(' / ')}
          </span>
        )}
      </div>

      <p className="paper-tldr">
        <span className="tldr-prefix">TL;DR</span>
        {tldr_and_rating.tldr}
      </p>

      {paper.tags.length > 0 && (
        <div className="paper-tags">
          {paper.tags.map((tag) => (
            <span key={tag} className="tag-chip">
              #{tag}
            </span>
          ))}
        </div>
      )}

      <div className="paper-card-footer">
        <div className="os-badges">
          {open_source.has_code &&
            (links.code ? (
              <a
                href={links.code}
                target="_blank"
                rel="noopener noreferrer"
                className="os-badge os-badge--code"
              >
                <Code2 size={12} /> Code <ExternalLink size={10} />
              </a>
            ) : (
              <span className="os-badge os-badge--code">
                <Code2 size={12} /> Code
              </span>
            ))}
          {open_source.has_weights &&
            (links.weights ? (
              <a
                href={links.weights}
                target="_blank"
                rel="noopener noreferrer"
                className="os-badge os-badge--weights"
              >
                <Package size={12} /> Weights <ExternalLink size={10} />
              </a>
            ) : (
              <span className="os-badge os-badge--weights">
                <Package size={12} /> Weights
              </span>
            ))}
          {open_source.has_project &&
            (links.project ? (
              <a
                href={links.project}
                target="_blank"
                rel="noopener noreferrer"
                className="os-badge os-badge--project"
              >
                <Globe size={12} /> Project <ExternalLink size={10} />
              </a>
            ) : (
              <span className="os-badge os-badge--project">
                <Globe size={12} /> Project
              </span>
            ))}
          {!open_source.has_code &&
            !open_source.has_weights &&
            !open_source.has_project && (
              <span className="os-badge os-badge--muted">暂未开源</span>
            )}
        </div>

        <div className="card-actions">
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => onOpenReader(paper, true)}
          >
            <MessageSquare size={14} /> 打开 Side Chat
          </button>
          <button
            type="button"
            className="btn-primary btn-sm"
            onClick={() => onOpenReader(paper, false)}
          >
            <BookOpen size={14} /> 进入精读
          </button>
        </div>
      </div>
    </article>
  );
}
