import { Code2, Search, Star, X } from 'lucide-react';
import type { SectionType } from '../types';

export type SectionFilter = 'all' | SectionType;
export type StarFilter = 0 | 4 | 5;

interface FilterBarProps {
  query: string;
  onQueryChange: (val: string) => void;
  section: SectionFilter;
  onSectionChange: (val: SectionFilter) => void;
  minStars: StarFilter;
  onMinStarsChange: (val: StarFilter) => void;
  openSourceOnly: boolean;
  onOpenSourceOnlyChange: (val: boolean) => void;
  counts: {
    all: number;
    dexterous: number;
    expanded: number;
    shown: number;
  };
}

export function FilterBar({
  query,
  onQueryChange,
  section,
  onSectionChange,
  minStars,
  onMinStarsChange,
  openSourceOnly,
  onOpenSourceOnlyChange,
  counts,
}: FilterBarProps) {
  return (
    <section className="filter-bar" aria-label="论文筛选工具条">
      <div className="filter-row-top">
        <div className="search-box">
          <Search size={15} className="search-icon" />
          <input
            type="text"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder="搜索标题、arXiv ID、标签、机构、方法或灵巧手型号…"
            aria-label="关键词搜索"
          />
          {query && (
            <button
              type="button"
              className="search-clear"
              onClick={() => onQueryChange('')}
              aria-label="清空搜索"
            >
              <X size={14} />
            </button>
          )}
        </div>

        <label className="toggle-chip">
          <input
            type="checkbox"
            checked={openSourceOnly}
            onChange={(e) => onOpenSourceOnlyChange(e.target.checked)}
          />
          <Code2 size={14} />
          <span>仅看已开源</span>
        </label>
      </div>

      <div className="filter-row-bottom">
        <div className="segmented-tabs" role="tablist" aria-label="板块筛选">
          <button
            type="button"
            role="tab"
            aria-selected={section === 'all'}
            className={`seg-tab ${section === 'all' ? 'seg-tab--active' : ''}`}
            onClick={() => onSectionChange('all')}
          >
            全部 <span className="seg-count">{counts.all}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={section === 'dexterous_hands'}
            className={`seg-tab ${section === 'dexterous_hands' ? 'seg-tab--active' : ''}`}
            onClick={() => onSectionChange('dexterous_hands')}
          >
            板块一：灵巧手 <span className="seg-count">{counts.dexterous}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={section === 'expanded_embodied'}
            className={`seg-tab ${section === 'expanded_embodied' ? 'seg-tab--active' : ''}`}
            onClick={() => onSectionChange('expanded_embodied')}
          >
            板块二：拓展领域 <span className="seg-count">{counts.expanded}</span>
          </button>
        </div>

        <div className="star-filter-group" role="group" aria-label="星级筛选">
          <button
            type="button"
            className={`pill-filter ${minStars === 0 ? 'pill-filter--active' : ''}`}
            onClick={() => onMinStarsChange(0)}
          >
            全部星级
          </button>
          <button
            type="button"
            className={`pill-filter ${minStars === 4 ? 'pill-filter--active' : ''}`}
            onClick={() => onMinStarsChange(4)}
          >
            <Star size={12} /> 4★+
          </button>
          <button
            type="button"
            className={`pill-filter ${minStars === 5 ? 'pill-filter--active' : ''}`}
            onClick={() => onMinStarsChange(5)}
          >
            <Star size={12} /> 5★
          </button>
          <span className="filter-result-count">
            显示 {counts.shown} / {counts.all} 篇
          </span>
        </div>
      </div>
    </section>
  );
}
