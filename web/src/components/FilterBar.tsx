import { Code2, Globe, Search, Star, X } from 'lucide-react';
import type { SectionType } from '../types';

export type SectionFilter = 'all' | SectionType;
export type StarFilter = 0 | 4 | 5;
export type SearchScope = 'all' | 'day';

interface FilterBarProps {
  query: string;
  onQueryChange: (val: string) => void;
  section: SectionFilter;
  onSectionChange: (val: SectionFilter) => void;
  minStars: StarFilter;
  onMinStarsChange: (val: StarFilter) => void;
  openSourceOnly: boolean;
  onOpenSourceOnlyChange: (val: boolean) => void;
  searchScope?: SearchScope;
  onSearchScopeChange?: (scope: SearchScope) => void;
  canGlobalSearch?: boolean;
  loadingGlobalSearch?: boolean;
  isFavoritesView?: boolean;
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
  searchScope = 'all',
  onSearchScopeChange,
  canGlobalSearch = false,
  loadingGlobalSearch = false,
  isFavoritesView = false,
  counts,
}: FilterBarProps) {
  const showScopeToggle = !isFavoritesView && canGlobalSearch && Boolean(query.trim()) && Boolean(onSearchScopeChange);

  return (
    <section className="filter-bar" aria-label="论文筛选工具条">
      <div className="filter-row-top">
        <div className="search-box">
          <Search size={15} className="search-icon" />
          <input
            type="text"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder={
              isFavoritesView
                ? '在收藏夹中搜索标题、arXiv ID、标签或灵巧手型号…'
                : '搜索标题、arXiv ID、标签、机构、方法或灵巧手型号（自动支持跨 30 天全库检索）…'
            }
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

        {showScopeToggle && onSearchScopeChange && (
          <div className="scope-toggle-group" role="group" aria-label="检索范围">
            <button
              type="button"
              className={`pill-filter ${searchScope === 'all' ? 'pill-filter--active' : ''}`}
              onClick={() => onSearchScopeChange('all')}
              title="搜索近 30 天全部已归档日报"
            >
              <Globe size={12} /> {loadingGlobalSearch ? '全库加载中…' : '全库 30 天'}
            </button>
            <button
              type="button"
              className={`pill-filter ${searchScope === 'day' ? 'pill-filter--active' : ''}`}
              onClick={() => onSearchScopeChange('day')}
              title="仅在当前选中日期中过滤"
            >
              仅当前日
            </button>
          </div>
        )}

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
