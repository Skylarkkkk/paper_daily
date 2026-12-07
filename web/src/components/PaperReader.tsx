import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Copy,
  ExternalLink,
  FileText,
  Globe,
  Image as ImageIcon,
  Maximize2,
  MessageSquare,
  Package,
  Quote,
  Star,
  X,
} from 'lucide-react';
import type { BridgeStatusSummary, PaperDigestEntry, PaperFigure } from '../types';
import { formatPaperNumber } from '../utils/mathMarkdown';
import { FormulaDisplay, MathMarkdown } from './MathMarkdown';
import { renderStars } from './PaperCard';
import { SideChatPanel } from './SideChatPanel';

interface PaperReaderProps {
  paper: PaperDigestEntry;
  paperDate: string;
  initialOpenChat?: boolean;
  bridgeStatus: BridgeStatusSummary;
  onBack: () => void;
  onOpenBridgeSettings: () => void;
}

interface FloatingSelection {
  text: string;
  x: number;
  y: number;
}

const MODULE_TOC = [
  { id: 'mod-1', num: '01', label: '概览' },
  { id: 'mod-2', num: '02', label: '元信息' },
  { id: 'mod-3', num: '03', label: '动机' },
  { id: 'mod-4', num: '04', label: '方法' },
  { id: 'mod-5', num: '05', label: '公式' },
  { id: 'mod-6', num: '06', label: '实验' },
  { id: 'mod-7', num: '07', label: '局限&启发' },
] as const;

function resolveFigureUrl(url: string): string {
  const trimmed = (url || '').trim();
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  const base = (import.meta.env.BASE_URL || '/').replace(/\/?$/, '/');
  return `${base}${trimmed.replace(/^\/+/, '')}`;
}

export function PaperReader({
  paper,
  paperDate,
  initialOpenChat = false,
  bridgeStatus,
  onBack,
  onOpenBridgeSettings,
}: PaperReaderProps) {
  const [activeTab, setActiveTab] = useState<'digest' | 'pdf'>('digest');
  const [abstractOpen, setAbstractOpen] = useState(false);
  const [pseudoExpanded, setPseudoExpanded] = useState(false);
  const [copiedPseudo, setCopiedPseudo] = useState(false);
  const [activeFigIdx, setActiveFigIdx] = useState(0);
  const [brokenFigUrls, setBrokenFigUrls] = useState<Record<string, boolean>>({});
  const [lightboxFig, setLightboxFig] = useState<PaperFigure | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(initialOpenChat);
  const [selectedQuote, setSelectedQuote] = useState('');
  const [quoteTick, setQuoteTick] = useState(0);
  const [floatingSel, setFloatingSel] = useState<FloatingSelection | null>(null);

  const readerPaneRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setActiveTab('digest');
    setAbstractOpen(false);
    setPseudoExpanded(false);
    setActiveFigIdx(0);
    setBrokenFigUrls({});
    setLightboxFig(null);
    setFloatingSel(null);
    setSelectedQuote('');
    if (initialOpenChat) {
      setDrawerOpen(true);
    }
  }, [paper.paper_uid, initialOpenChat]);

  useEffect(() => {
    if (!lightboxFig) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightboxFig(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lightboxFig]);

  const jumpToModule = (id: string) => {
    const el = document.getElementById(id);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const checkSelection = useCallback(() => {
    const container = readerPaneRef.current;
    if (!container) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
      setFloatingSel(null);
      return;
    }
    const text = sel.toString().trim();
    if (text.length < 4) {
      setFloatingSel(null);
      return;
    }
    const range = sel.getRangeAt(0);
    if (!container.contains(range.commonAncestorContainer)) {
      setFloatingSel(null);
      return;
    }
    const rect = range.getBoundingClientRect();
    if (!rect || (rect.width === 0 && rect.height === 0)) {
      setFloatingSel(null);
      return;
    }
    const x = Math.min(
      Math.max(rect.left + rect.width / 2, 80),
      window.innerWidth - 100
    );
    const y = Math.max(rect.top - 10, 64);
    setFloatingSel({ text, x, y });
  }, []);

  useEffect(() => {
    const handleScroll = () => setFloatingSel(null);
    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest('.highlight-ask-btn')) return;
      // Selection clears naturally if user clicks elsewhere
    };
    window.addEventListener('scroll', handleScroll, true);
    window.addEventListener('mousedown', handleMouseDown);
    return () => {
      window.removeEventListener('scroll', handleScroll, true);
      window.removeEventListener('mousedown', handleMouseDown);
    };
  }, []);

  const handleAskSelectedText = () => {
    if (!floatingSel) return;
    setSelectedQuote(floatingSel.text);
    setQuoteTick((t) => t + 1);
    setDrawerOpen(true);
    setFloatingSel(null);
    window.getSelection()?.removeAllRanges();
  };

  const handleCopyPseudocode = async () => {
    try {
      await navigator.clipboard.writeText(paper.formulas_and_algorithm.pseudocode);
      setCopiedPseudo(true);
      window.setTimeout(() => setCopiedPseudo(false), 1800);
    } catch {
      // ignore clipboard error
    }
  };

  const { metadata, tldr_and_rating, motivation, methodology, formulas_and_algorithm, experiments, limitations_and_takeaways } =
    paper;
  const { links, open_source } = metadata;
  const pdfUrl = links.arxiv_pdf || `https://arxiv.org/pdf/${paper.arxiv_id}`;
  const htmlUrl = links.arxiv_html || `https://arxiv.org/html/${paper.arxiv_id}`;
  const alphaxivUrl = `https://www.alphaxiv.org/abs/${paper.arxiv_id}`;
  const starArr = renderStars(tldr_and_rating.stars);

  return (
    <div className="reader-shell">
      <div
        className="reader-main"
        ref={readerPaneRef}
        onMouseUp={checkSelection}
        onKeyUp={checkSelection}
      >
        <div className="reader-top-actions">
          <button type="button" className="btn-ghost" onClick={onBack}>
            <ArrowLeft size={15} /> 返回每日列表
          </button>

          <div className="reader-top-right">
            <div className="segmented-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'digest'}
                className={`seg-tab ${activeTab === 'digest' ? 'seg-tab--active' : ''}`}
                onClick={() => setActiveTab('digest')}
              >
                <BookOpen size={14} /> 7 大模块精读
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'pdf'}
                className={`seg-tab ${activeTab === 'pdf' ? 'seg-tab--active' : ''}`}
                onClick={() => setActiveTab('pdf')}
              >
                <FileText size={14} /> arXiv 原文阅读
              </button>
            </div>

            <button
              type="button"
              className="btn-primary btn-sm mobile-chat-toggle"
              onClick={() => setDrawerOpen((v) => !v)}
            >
              <MessageSquare size={14} /> Side Chat
            </button>
          </div>
        </div>

        <header className="reader-header-card">
          <div className="paper-card-meta-row">
            <div className="paper-card-ids">
              <span className="paper-num">{formatPaperNumber(paper.index_in_day)}</span>
              <span className="mono-id">arXiv:{paper.arxiv_id}</span>
              <span
                className={`section-pill ${
                  paper.section === 'dexterous_hands'
                    ? 'section-pill--dex'
                    : 'section-pill--exp'
                }`}
              >
                {paper.section === 'dexterous_hands'
                  ? '板块一 · 灵巧手'
                  : '板块二 · 拓展领域'}
              </span>
              {paper.sub_category && (
                <span className="subcat-pill">{paper.sub_category}</span>
              )}
              <span className="meta-date-pill">{metadata.published_date}</span>
            </div>

            <div className="star-rating">
              {starArr.map((filled, idx) => (
                <Star
                  key={idx}
                  size={15}
                  className={filled ? 'star-filled' : 'star-empty'}
                  fill={filled ? 'currentColor' : 'none'}
                />
              ))}
              <span className="star-num">{tldr_and_rating.stars}.0</span>
            </div>
          </div>

          <h1 className="reader-title-en">{metadata.title_en}</h1>
          <p className="reader-title-zh">{metadata.title_zh}</p>

          <div className="reader-hint-bar">
            <Quote size={13} />
            <span>提示：在下方精读正文中划选任意文字，即可浮出「问 Side Chat」按钮进行带上下文追问。</span>
          </div>
        </header>

        {activeTab === 'digest' ? (
          <div className="modules-flow">
            {/* Sticky Quick-Jump Module TOC */}
            <nav className="module-toc-bar" aria-label="精读模块快速导航">
              {MODULE_TOC.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className="toc-pill"
                  onClick={() => jumpToModule(m.id)}
                >
                  <span className="toc-pill-num">{m.num}</span>
                  <span>{m.label}</span>
                </button>
              ))}
            </nav>

            {/* Module 1: TL;DR & Rating */}
            <section className="module-card" id="mod-1">
              <div className="module-head">
                <span className="module-idx">01</span>
                <h2>TL;DR 与推荐星级理由</h2>
              </div>
              <div className="tldr-callout">
                <MathMarkdown content={tldr_and_rating.tldr} />
              </div>
              <div className="kv-block">
                <span className="kv-label">评分理由（{tldr_and_rating.stars}★）</span>
                <MathMarkdown content={tldr_and_rating.rating_reason} />
              </div>
            </section>

            {/* Module 2: Metadata & Links */}
            <section className="module-card" id="mod-2">
              <div className="module-head">
                <span className="module-idx">02</span>
                <h2>完整元信息与外链资源</h2>
              </div>
              <div className="meta-grid">
                <div className="meta-row">
                  <span className="meta-key">作者</span>
                  <span className="meta-val">{metadata.authors.join(', ') || '—'}</span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">机构</span>
                  <span className="meta-val">
                    {metadata.affiliations.join(' · ') || '—'}
                  </span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">发布与来源</span>
                  <span className="meta-val">
                    {metadata.published_date} · {metadata.source_type}
                  </span>
                </div>
                <div className="meta-row">
                  <span className="meta-key">开源状态</span>
                  <span className="meta-val">{open_source.status_note || '—'}</span>
                </div>
              </div>

              <div className="external-links-bar">
                <a
                  href={links.arxiv_abs}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  arXiv Abs <ExternalLink size={11} />
                </a>
                <a
                  href={htmlUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  arXiv HTML <ExternalLink size={11} />
                </a>
                <a
                  href={pdfUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  arXiv PDF <ExternalLink size={11} />
                </a>
                <a
                  href={alphaxivUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  alphaXiv <ExternalLink size={11} />
                </a>
                {links.code && (
                  <a
                    href={links.code}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="link-pill link-pill--accent"
                  >
                    <Code2 size={12} /> Code <ExternalLink size={11} />
                  </a>
                )}
                {links.weights && (
                  <a
                    href={links.weights}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="link-pill link-pill--accent"
                  >
                    <Package size={12} /> Weights <ExternalLink size={11} />
                  </a>
                )}
                {links.project && (
                  <a
                    href={links.project}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="link-pill link-pill--accent"
                  >
                    <Globe size={12} /> Project <ExternalLink size={11} />
                  </a>
                )}
              </div>

              {paper.tags.length > 0 && (
                <div className="paper-tags" style={{ marginTop: '12px' }}>
                  {paper.tags.map((t) => (
                    <span key={t} className="tag-chip">
                      #{t}
                    </span>
                  ))}
                </div>
              )}
            </section>

            {/* Module 3: Motivation + Author Pipeline/Teaser Figures */}
            <section className="module-card" id="mod-3">
              <div className="module-head">
                <span className="module-idx">03</span>
                <h2>核心痛点与 Motivation</h2>
              </div>

              {(() => {
                const figs = (paper.key_figures || []).filter(
                  (f) => f && f.url && !brokenFigUrls[f.url]
                );
                if (figs.length === 0) return null;
                const safeIdx = Math.min(activeFigIdx, figs.length - 1);
                const curFig = figs[safeIdx];
                const resolvedSrc = resolveFigureUrl(curFig.url);
                const roleLabel = (role: PaperFigure['role']) =>
                  role === 'pipeline'
                    ? 'Pipeline / 框架总览'
                    : role === 'teaser'
                      ? 'Teaser / 问题示意'
                      : '论文原图';

                return (
                  <div className="paper-figure-showcase">
                    <div className="figure-showcase-bar">
                      <div className="figure-showcase-title">
                        <ImageIcon size={14} />
                        <span>作者原图 · {roleLabel(curFig.role)}</span>
                      </div>
                      <div className="figure-showcase-controls">
                        {figs.length > 1 && (
                          <div className="figure-tabs" role="tablist">
                            {figs.map((f, idx) => (
                              <button
                                key={`${f.figure_id}-${idx}`}
                                type="button"
                                role="tab"
                                aria-selected={idx === safeIdx}
                                className={`figure-tab-btn ${idx === safeIdx ? 'figure-tab-btn--active' : ''}`}
                                onClick={() => setActiveFigIdx(idx)}
                              >
                                {f.figure_id} · {f.role === 'pipeline' ? 'Pipeline' : f.role === 'teaser' ? 'Teaser' : '图'}
                              </button>
                            ))}
                          </div>
                        )}
                        <button
                          type="button"
                          className="btn-ghost btn-xs"
                          onClick={() => setLightboxFig(curFig)}
                          title="点击查看大图"
                        >
                          <Maximize2 size={12} /> 放大原图
                        </button>
                      </div>
                    </div>

                    <div
                      className="figure-canvas"
                      role="button"
                      tabIndex={0}
                      onClick={() => setLightboxFig(curFig)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setLightboxFig(curFig);
                        }
                      }}
                      title="点击放大查看高清原图"
                    >
                      <img
                        src={resolvedSrc}
                        alt={curFig.caption || curFig.figure_id}
                        className="figure-img"
                        loading="lazy"
                        onError={() =>
                          setBrokenFigUrls((prev) => ({ ...prev, [curFig.url]: true }))
                        }
                      />
                    </div>

                    {curFig.caption && (
                      <p className="figure-caption">
                        <strong>{curFig.figure_id}：</strong>
                        {curFig.caption.replace(/^(?:Figure|Fig\.?)\s*\d+\s*[:.]\s*/i, '')}
                      </p>
                    )}
                  </div>
                );
              })()}

              <div className="kv-block">
                <span className="kv-label">现有工作痛点</span>
                <ul className="styled-list">
                  {motivation.pain_points.map((pt, idx) => (
                    <li key={idx}>
                      <MathMarkdown content={pt} />
                    </li>
                  ))}
                </ul>
              </div>
              <div className="insight-box">
                <span className="kv-label">Core Insight（核心洞察）</span>
                <MathMarkdown content={motivation.core_insight} />
              </div>
            </section>

            {/* Module 4: Methodology (single-column stacked panels for optimal CJK readability) */}
            <section className="module-card" id="mod-4">
              <div className="module-head">
                <span className="module-idx">04</span>
                <h2>方法 / 数据集 / Benchmark 拆解</h2>
              </div>
              <div className="method-stack">
                <div className="sub-panel">
                  <span className="kv-label">方法总览</span>
                  <MathMarkdown content={methodology.overview} />
                </div>
                <div className="sub-panel sub-panel--io">
                  <span className="kv-label">输入与输出契约 (I/O Spec)</span>
                  <MathMarkdown content={methodology.io_spec} />
                </div>
                <div className="sub-panel">
                  <span className="kv-label">训练与推理机制</span>
                  <MathMarkdown content={methodology.training_mechanism} />
                </div>
                <div className="sub-panel">
                  <span className="kv-label">数据规模与评测指标</span>
                  <MathMarkdown content={methodology.data_and_metrics} />
                </div>
              </div>
            </section>

            {/* Module 5: Formulas & Algorithm */}
            <section className="module-card" id="mod-5">
              <div className="module-head">
                <span className="module-idx">05</span>
                <h2>关键公式与核心算法</h2>
              </div>

              {formulas_and_algorithm.key_formulas.length > 0 && (
                <div className="formulas-list">
                  {formulas_and_algorithm.key_formulas.map((f, idx) => (
                    <div key={`${f.name}-${idx}`} className="formula-card">
                      <div className="formula-name">{f.name}</div>
                      <div className="formula-box">
                        <FormulaDisplay latex={f.latex} displayMode />
                      </div>
                      <div className="formula-expl">
                        <MathMarkdown content={f.explanation} />
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <div className="kv-block">
                <span className="kv-label">奖励函数 / 损失设计</span>
                <MathMarkdown content={formulas_and_algorithm.reward_or_loss_design} />
              </div>

              {formulas_and_algorithm.pseudocode && (() => {
                const pseudoLines = formulas_and_algorithm.pseudocode.split('\n');
                const isLongPseudo = pseudoLines.length > 18;
                const displayPseudo =
                  isLongPseudo && !pseudoExpanded
                    ? pseudoLines.slice(0, 16).join('\n')
                    : formulas_and_algorithm.pseudocode;
                return (
                  <div className="kv-block">
                    <div className="code-header-row">
                      <span className="kv-label">
                        核心伪代码（{pseudoLines.length} 行）
                      </span>
                      <div className="code-header-actions">
                        {isLongPseudo && (
                          <button
                            type="button"
                            className="btn-ghost btn-xs"
                            onClick={() => setPseudoExpanded((v) => !v)}
                          >
                            {pseudoExpanded ? (
                              <>
                                <ChevronUp size={12} /> 收起
                              </>
                            ) : (
                              <>
                                <ChevronDown size={12} /> 展开全部
                              </>
                            )}
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn-ghost btn-xs"
                          onClick={handleCopyPseudocode}
                        >
                          {copiedPseudo ? <Check size={12} /> : <Copy size={12} />}
                          {copiedPseudo ? '已复制' : '复制伪代码'}
                        </button>
                      </div>
                    </div>
                    <div
                      className={`pseudocode-wrap ${
                        isLongPseudo && !pseudoExpanded ? 'pseudocode-wrap--collapsed' : ''
                      }`}
                    >
                      <pre className="pseudocode-block">
                        <code>{displayPseudo}</code>
                      </pre>
                      {isLongPseudo && !pseudoExpanded && (
                        <button
                          type="button"
                          className="pseudocode-expand-bar"
                          onClick={() => setPseudoExpanded(true)}
                        >
                          <ChevronDown size={13} /> 展开剩余 {pseudoLines.length - 16} 行伪代码
                        </button>
                      )}
                    </div>
                  </div>
                );
              })()}
            </section>

            {/* Module 6: Experiments */}
            <section className="module-card" id="mod-6">
              <div className="module-head">
                <span className="module-idx">06</span>
                <h2>实验设置、量化结果与消融</h2>
              </div>

              <div className="hw-chips-grid">
                <div className="hw-group">
                  <span className="kv-label">仿真器</span>
                  <div className="chip-wrap">
                    {experiments.simulators.length > 0 ? (
                      experiments.simulators.map((s) => (
                        <span key={s} className="mini-chip">
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">未提及</span>
                    )}
                  </div>
                </div>

                <div className="hw-group">
                  <span className="kv-label">真机平台</span>
                  <div className="chip-wrap">
                    {experiments.real_world_platforms.length > 0 ? (
                      experiments.real_world_platforms.map((s) => (
                        <span key={s} className="mini-chip">
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">未提及 / 纯仿真</span>
                    )}
                  </div>
                </div>

                <div className="hw-group">
                  <span className="kv-label">灵巧手 / 末端型号</span>
                  <div className="chip-wrap">
                    {experiments.hand_models.length > 0 ? (
                      experiments.hand_models.map((s) => (
                        <span key={s} className="mini-chip mini-chip--accent">
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">未提及</span>
                    )}
                  </div>
                </div>
              </div>

              <div className="kv-block">
                <span className="kv-label">核心量化结果</span>
                <MathMarkdown content={experiments.key_quantitative_results} />
              </div>

              {experiments.baselines_comparison.length > 0 && (
                <div className="kv-block">
                  <span className="kv-label">Baseline 对比要点</span>
                  <ul className="styled-list">
                    {experiments.baselines_comparison.map((item, idx) => (
                      <li key={idx}>
                        <MathMarkdown content={item} />
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {experiments.ablation_findings.length > 0 && (
                <div className="kv-block">
                  <span className="kv-label">消融实验结论</span>
                  <ul className="styled-list">
                    {experiments.ablation_findings.map((item, idx) => (
                      <li key={idx}>
                        <MathMarkdown content={item} />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            {/* Module 7: Limitations & Takeaways */}
            <section className="module-card" id="mod-7">
              <div className="module-head">
                <span className="module-idx">07</span>
                <h2>局限性与灵巧手迁移启发</h2>
              </div>

              <div className="kv-block">
                <span className="kv-label">主要局限性</span>
                <ul className="styled-list">
                  {limitations_and_takeaways.limitations.map((item, idx) => (
                    <li key={idx}>
                      <MathMarkdown content={item} />
                    </li>
                  ))}
                </ul>
              </div>

              <div className="insight-box">
                <span className="kv-label">对灵巧手研究的迁移启发</span>
                <ul className="styled-list">
                  {limitations_and_takeaways.dexterous_hand_takeaways.map((item, idx) => (
                    <li key={idx}>
                      <MathMarkdown content={item} />
                    </li>
                  ))}
                </ul>
              </div>

              <div className="verbatim-abstract">
                <button
                  type="button"
                  className="abstract-toggle"
                  onClick={() => setAbstractOpen((v) => !v)}
                  aria-expanded={abstractOpen}
                >
                  <span>英文原摘要（Abstract · Verbatim）</span>
                  {abstractOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                </button>
                {abstractOpen && (
                  <p className="abstract-body">{limitations_and_takeaways.abstract_en}</p>
                )}
              </div>
            </section>
          </div>
        ) : (
          <section className="pdf-viewer-card">
            <div className="pdf-toolbar">
              <span className="pdf-toolbar-title">
                arXiv PDF 预览 · {paper.arxiv_id}
              </span>
              <div className="pdf-toolbar-links">
                <a
                  href={htmlUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  arXiv HTML <ExternalLink size={11} />
                </a>
                <a
                  href={links.arxiv_abs}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  arXiv Abs <ExternalLink size={11} />
                </a>
                <a
                  href={alphaxivUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill link-pill--accent"
                >
                  alphaXiv <ExternalLink size={11} />
                </a>
                <a
                  href={pdfUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  新标签打开 PDF <ExternalLink size={11} />
                </a>
              </div>
            </div>
            <iframe
              src={pdfUrl}
              title={`arXiv PDF ${paper.arxiv_id}`}
              className="pdf-iframe"
            />
          </section>
        )}
      </div>

      {/* Figure Lightbox Zoom Modal */}
      {lightboxFig && (
        <div
          className="figure-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={lightboxFig.figure_id}
          onClick={(e) => {
            if (e.target === e.currentTarget) setLightboxFig(null);
          }}
        >
          <div className="figure-lightbox-card">
            <div className="figure-lightbox-head">
              <strong>
                {lightboxFig.figure_id} ·{' '}
                {lightboxFig.role === 'pipeline'
                  ? 'Pipeline / 框架总览图'
                  : lightboxFig.role === 'teaser'
                    ? 'Teaser / 问题示意图'
                    : '论文原图'}
              </strong>
              <div className="figure-lightbox-actions">
                <a
                  href={resolveFigureUrl(lightboxFig.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-pill"
                >
                  新标签打开 <ExternalLink size={11} />
                </a>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setLightboxFig(null)}
                  aria-label="关闭原图预览"
                >
                  <X size={16} />
                </button>
              </div>
            </div>
            <div className="figure-lightbox-body">
              <img
                src={resolveFigureUrl(lightboxFig.url)}
                alt={lightboxFig.caption || lightboxFig.figure_id}
                className="figure-lightbox-img"
              />
            </div>
            {lightboxFig.caption && (
              <p className="figure-lightbox-caption">{lightboxFig.caption}</p>
            )}
          </div>
        </div>
      )}

      {/* Floating Highlight-to-Ask button */}
      {floatingSel && (
        <button
          type="button"
          className="highlight-ask-btn"
          style={{ left: `${floatingSel.x}px`, top: `${floatingSel.y}px` }}
          onClick={handleAskSelectedText}
        >
          <MessageSquare size={13} /> 问 Side Chat
        </button>
      )}

      {/* Mobile backdrop for slide-over Side Chat drawer */}
      {drawerOpen && (
        <div
          className="drawer-backdrop"
          onClick={() => setDrawerOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={`reader-side ${drawerOpen ? 'reader-side--open' : ''}`}
        aria-label="Side Chat 与个人笔记面板"
      >
        <SideChatPanel
          paper={paper}
          paperDate={paperDate}
          bridgeStatus={bridgeStatus}
          selectedQuote={selectedQuote}
          quoteTick={quoteTick}
          onClearQuote={() => setSelectedQuote('')}
          onOpenBridgeSettings={onOpenBridgeSettings}
          onCloseDrawer={() => setDrawerOpen(false)}
        />
      </aside>
    </div>
  );
}
