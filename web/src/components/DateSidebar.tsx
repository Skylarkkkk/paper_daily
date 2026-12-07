import { Sparkles } from 'lucide-react';
import type { DigestIndexItem, EditionType } from '../types';

interface DateSidebarProps {
  dates: DigestIndexItem[];
  selectedDate: string;
  onSelectDate: (date: string) => void;
  totalPapersAll: number;
}

function editionBadge(edition: EditionType): { label: string; cls: string } {
  switch (edition) {
    case 'sunday':
      return { label: '周日', cls: 'edition-tag--sunday' };
    case 'saturday':
      return { label: '周六', cls: 'edition-tag--saturday' };
    default:
      return { label: '工作日', cls: 'edition-tag--weekday' };
  }
}

export function DateSidebar({
  dates,
  selectedDate,
  onSelectDate,
  totalPapersAll,
}: DateSidebarProps) {
  return (
    <aside className="date-sidebar" aria-label="日期归档时间轴">
      <div className="sidebar-header">
        <span className="sidebar-title">归档时间轴</span>
        <span className="sidebar-meta">
          {dates.length} 天 · {totalPapersAll} 篇
        </span>
      </div>

      <div className="date-list">
        {dates.map((item) => {
          const active = item.date === selectedDate;
          const badge = editionBadge(item.edition_type);
          return (
            <button
              key={item.date}
              type="button"
              className={`date-item ${active ? 'date-item--active' : ''}`}
              onClick={() => onSelectDate(item.date)}
            >
              <div className="date-item-top">
                <span className="date-item-date">{item.date}</span>
                <span className={`edition-tag ${badge.cls}`}>{badge.label}</span>
              </div>
              <div className="date-item-bottom">
                <span className="date-item-count">{item.total_papers} 篇精读</span>
                <span className="date-item-sub">
                  灵巧手 {item.dexterous_count} · 拓展 {item.expanded_count}
                </span>
              </div>
              {item.has_weekly_spotlight && (
                <span className="date-item-spotlight">
                  <Sparkles size={11} /> Weekly Spotlight
                </span>
              )}
            </button>
          );
        })}
      </div>
    </aside>
  );
}
