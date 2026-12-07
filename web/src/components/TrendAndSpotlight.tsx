import { Cpu, ExternalLink, Sparkles, TrendingUp, Wrench } from 'lucide-react';
import type { DailyDigest } from '../types';
import { MathMarkdown } from './MathMarkdown';

interface TrendAndSpotlightProps {
  digest: DailyDigest;
  onJumpToArxiv?: (arxivId: string) => void;
}

export function TrendAndSpotlight({ digest, onJumpToArxiv }: TrendAndSpotlightProps) {
  const showSpotlight =
    digest.edition_type === 'sunday' && digest.weekly_spotlight !== null;

  return (
    <div className="trend-stack">
      <section className="trend-card">
        <div className="trend-card-header">
          <div className="trend-title-wrap">
            <TrendingUp size={16} className="accent-icon" />
            <h2>今日趋势简评 · {digest.date}</h2>
          </div>
          <span className="trend-meta">
            {digest.edition_type === 'sunday'
              ? '周日特刊'
              : digest.edition_type === 'saturday'
                ? '周六版'
                : '工作日精读'}{' '}
            · 共 {digest.papers.length} 篇
          </span>
        </div>

        <div className="trend-summary-body">
          <MathMarkdown content={digest.trend_summary} />
        </div>

        <div className="section-notes-grid">
          <div className="section-note-box">
            <div className="section-note-label">板块一 · 灵巧手观察</div>
            <MathMarkdown content={digest.section_notes.dexterous_hands} />
          </div>
          <div className="section-note-box">
            <div className="section-note-label">板块二 · 具身智能拓展观察</div>
            <MathMarkdown content={digest.section_notes.expanded_embodied} />
          </div>
        </div>
      </section>

      {showSpotlight && digest.weekly_spotlight && (
        <section className="spotlight-card">
          <div className="spotlight-header">
            <div className="trend-title-wrap">
              <Sparkles size={16} className="accent-icon" />
              <h2>Weekly Spotlight · 周度横向对比</h2>
            </div>
            <span className="spotlight-range">{digest.weekly_spotlight.week_range}</span>
          </div>

          <div className="spotlight-overview">
            <MathMarkdown content={digest.weekly_spotlight.overview} />
          </div>

          {digest.weekly_spotlight.comparison_table.length > 0 && (
            <div className="spotlight-table-wrap">
              <table className="spotlight-table">
                <thead>
                  <tr>
                    <th>技术主题</th>
                    <th>代表论文</th>
                    <th>核心路线</th>
                    <th>真机状态</th>
                    <th>开源情况</th>
                    <th>核心启示</th>
                  </tr>
                </thead>
                <tbody>
                  {digest.weekly_spotlight.comparison_table.map((row, idx) => (
                    <tr key={`${row.theme}-${idx}`}>
                      <td className="spotlight-theme-cell">{row.theme}</td>
                      <td>
                        <div className="spotlight-papers-cell">
                          {row.representative_papers.map((p, i) => (
                            <span key={`${p}-${i}`} className="mini-chip">
                              {p}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td>{row.core_route}</td>
                      <td>{row.real_robot_status}</td>
                      <td>{row.open_source_status}</td>
                      <td>{row.key_takeaway}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {digest.weekly_spotlight.top_reproduce_projects.length > 0 && (
            <div className="reproduce-section">
              <h3 className="reproduce-heading">
                <Wrench size={15} /> 本周 Top {digest.weekly_spotlight.top_reproduce_projects.length} 值得复现项目
              </h3>
              <div className="reproduce-grid">
                {digest.weekly_spotlight.top_reproduce_projects.map((proj) => (
                  <article key={`${proj.rank}-${proj.arxiv_id}`} className="reproduce-card">
                    <div className="reproduce-card-top">
                      <span className="reproduce-rank">#{proj.rank}</span>
                      <span className="mono-id">{proj.arxiv_id}</span>
                    </div>
                    <h4 className="reproduce-title">{proj.title}</h4>
                    <p className="reproduce-reason">{proj.reproduce_reason}</p>
                    <div className="reproduce-hw">
                      <Cpu size={13} />
                      <span>{proj.hardware_requirement}</span>
                    </div>
                    <div className="reproduce-actions">
                      {proj.code_url && (
                        <a
                          href={proj.code_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="link-pill"
                        >
                          Code <ExternalLink size={11} />
                        </a>
                      )}
                      {onJumpToArxiv && (
                        <button
                          type="button"
                          className="link-pill link-pill--btn"
                          onClick={() => onJumpToArxiv(proj.arxiv_id)}
                        >
                          查看精读
                        </button>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
