import { useState } from 'react';
import {
  BookOpen,
  Bookmark,
  Calendar,
  Code2,
  Cpu,
  ExternalLink,
  Globe,
  Hand,
  MessageSquare,
  Package,
  Star,
} from 'lucide-react';
import type { PaperDigestEntry } from '../types';
import { formatPaperNumber, resolveAssetUrl } from '../utils/mathMarkdown';

interface PaperCardProps {
  paper: PaperDigestEntry;
  paperDate?: string;
  showDateBadge?: boolean;
  isFavorite?: boolean;
  onToggleFavorite?: (paper: PaperDigestEntry, paperDate?: string) => void;
  onOpenReader: (paper: PaperDigestEntry, focusChat?: boolean, paperDate?: string) => void;
}

export function renderStars(stars: number): number[] {
  const clamped = Math.max(1, Math.min(5, Math.round(stars || 1)));
  return [1, 2, 3, 4, 5].map((n) => (n <= clamped ? 1 : 0));
}

function cleanHardwareLabel(raw: string): string {
  const cleaned = (raw || '')
    .replace(/（[^）]*）/g, '')
    .replace(/\([^)]*\)/g, '')
    .trim();
  const base = cleaned || (raw || '').trim();
  return base.length > 24 ? `${base.slice(0, 23)}…` : base;
}

function isMeaningfulHardware(item: string): boolean {
  const s = (item || '').trim();
  if (!s) return false;
  return !/^(未提及|无|纯仿真|暂无|none|n\/a|—|-)$/i.test(s);
}

export function PaperCard({
  paper,
  paperDate,
  showDateBadge = false,
  isFavorite = false,
  onToggleFavorite,
  onOpenReader,
}: PaperCardProps) {
  const [thumbBroken, setThumbBroken] = useState(false);

  const { metadata, tldr_and_rating, experiments } = paper;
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

  const realPlatforms = (experiments.real_world_platforms || []).filter(isMeaningfulHardware);
  const handModels = (experiments.hand_models || []).filter(isMeaningfulHardware);
  const simulators = (experiments.simulators || []).filter(isMeaningfulHardware);
  const hasRealRobot = realPlatforms.length > 0;

  const previewFig = !thumbBroken && paper.key_figures && paper.key_figures.length > 0
    ? paper.key_figures[0]
    : null;
  const previewSrc = previewFig ? resolveAssetUrl(previewFig.url) : '';

  return (
    <article className="paper-card">
      <div className="paper-card-meta-row">
        <div className="paper-card-ids">
          <span className="paper-num">{formatPaperNumber(paper.index_in_day)}</span>
          {showDateBadge && paperDate && (
            <span className="date-origin-pill" title={`收录日期：${paperDate}`}>
              <Calendar size={11} /> {paperDate}
            </span>
          )}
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

        <div className="paper-card-right-meta">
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

          {onToggleFavorite && (
            <button
              type="button"
              className={`fav-btn ${isFavorite ? 'fav-btn--active' : ''}`}
              onClick={() => onToggleFavorite(paper, paperDate)}
              title={isFavorite ? '从收藏夹移除' : '收藏论文（永久保留，豁免 30 天清理）'}
              aria-pressed={isFavorite}
            >
              <Bookmark size={13} fill={isFavorite ? 'currentColor' : 'none'} />
              <span>{isFavorite ? '已收藏' : '收藏'}</span>
            </button>
          )}
        </div>
      </div>

      <div className={`paper-card-main-grid ${previewSrc ? 'paper-card-main-grid--with-thumb' : ''}`}>
        <div className="paper-card-main-text">
          <div
            className="paper-card-titles"
            onClick={() => onOpenReader(paper, false, paperDate)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onOpenReader(paper, false, paperDate);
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

          {(hasRealRobot || simulators.length > 0 || handModels.length > 0) && (
            <div className="hw-inline-badges" aria-label="硬件与仿真验证概览">
              {hasRealRobot ? (
                <span className="hw-pill hw-pill--real" title={realPlatforms.join(' / ')}>
                  <Cpu size={11} /> 真机验证
                </span>
              ) : (
                simulators.length > 0 && (
                  <span className="hw-pill hw-pill--sim">
                    <Cpu size={11} /> 纯仿真
                  </span>
                )
              )}
              {handModels.slice(0, 2).map((hand) => (
                <span key={hand} className="hw-pill hw-pill--hand" title={hand}>
                  <Hand size={11} /> {cleanHardwareLabel(hand)}
                </span>
              ))}
              {simulators.slice(0, 1).map((sim) => (
                <span key={sim} className="hw-pill hw-pill--sim" title={sim}>
                  {cleanHardwareLabel(sim)}
                </span>
              ))}
            </div>
          )}

          {paper.tags.length > 0 && (
            <div className="paper-tags">
              {paper.tags.map((tag) => (
                <span key={tag} className="tag-chip">
                  #{tag}
                </span>
              ))}
            </div>
          )}
        </div>

        {previewSrc && previewFig && (
          <div
            className="paper-card-thumb"
            role="button"
            tabIndex={0}
            onClick={() => onOpenReader(paper, false, paperDate)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onOpenReader(paper, false, paperDate);
              }
            }}
            title={`点击进入精读查看高清原图（${previewFig.figure_id}）`}
          >
            <img
              src={previewSrc}
              alt={previewFig.caption || previewFig.figure_id}
              loading="lazy"
              onError={() => setThumbBroken(true)}
            />
            <span className="paper-card-thumb-tag">
              {previewFig.role === 'pipeline' ? 'Pipeline' : previewFig.role === 'teaser' ? 'Teaser' : previewFig.figure_id}
            </span>
          </div>
        )}
      </div>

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
            onClick={() => onOpenReader(paper, true, paperDate)}
          >
            <MessageSquare size={14} /> 打开 Side Chat
          </button>
          <button
            type="button"
            className="btn-primary btn-sm"
            onClick={() => onOpenReader(paper, false, paperDate)}
          >
            <BookOpen size={14} /> 进入精读
          </button>
        </div>
      </div>
    </article>
  );
}
