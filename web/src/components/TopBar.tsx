import {
  BookOpen,
  Bookmark,
  Calendar,
  Moon,
  Radio,
  Settings2,
  Sun,
  WifiOff,
  ShieldAlert,
} from 'lucide-react';
import type {
  BridgeStatusSummary,
  DigestIndexItem,
  ThemeMode,
} from '../types';

interface TopBarProps {
  dates: DigestIndexItem[];
  selectedDate: string;
  onSelectDate: (date: string) => void;
  onGoHome: () => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  bridgeStatus: BridgeStatusSummary;
  onOpenBridgeSettings: () => void;
  isReadingPaper: boolean;
  favoritesCount: number;
  isFavoritesView: boolean;
  onSelectFavorites: () => void;
}

function editionLabel(edition: DigestIndexItem['edition_type']): string {
  if (edition === 'sunday') return '周日特刊';
  if (edition === 'saturday') return '周六';
  return '工作日';
}

export function TopBar({
  dates,
  selectedDate,
  onSelectDate,
  onGoHome,
  theme,
  onToggleTheme,
  bridgeStatus,
  onOpenBridgeSettings,
  isReadingPaper,
  favoritesCount,
  isFavoritesView,
  onSelectFavorites,
}: TopBarProps) {
  const statusClass =
    bridgeStatus.state === 'ready'
      ? 'bridge-badge--ready'
      : bridgeStatus.state === 'unauthorized'
        ? 'bridge-badge--warn'
        : 'bridge-badge--offline';

  const statusText =
    bridgeStatus.state === 'ready'
      ? 'Bridge 在线'
      : bridgeStatus.state === 'unauthorized'
        ? 'Token 待配置'
        : bridgeStatus.state === 'checking'
          ? '检测中…'
          : 'Bridge 离线';

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="topbar-left">
          <button
            type="button"
            className="brand-btn"
            onClick={onGoHome}
            title="返回每日文献 Feed"
          >
            <span className="brand-mark">
              <BookOpen size={17} />
            </span>
            <span className="brand-text">
              <span className="brand-title">Embodied Paper Hub</span>
              <span className="brand-sub">具身智能 · 灵巧手精读</span>
            </span>
          </button>

          {dates.length > 0 && (
            <label className="date-quick-select" title="快速切换日报日期">
              <Calendar size={14} className="date-quick-icon" />
              <select
                value={selectedDate}
                onChange={(e) => onSelectDate(e.target.value)}
                aria-label="选择日报日期"
              >
                {dates.map((item) => (
                  <option key={item.date} value={item.date}>
                    {item.date} · {editionLabel(item.edition_type)} ({item.total_papers}篇)
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="topbar-right">
          {isReadingPaper && (
            <span className="topbar-mode-pill">精读模式</span>
          )}

          <button
            type="button"
            className={`topbar-fav-btn ${isFavoritesView && !isReadingPaper ? 'topbar-fav-btn--active' : ''}`}
            onClick={onSelectFavorites}
            title="打开永久收藏夹（豁免 30 天清理）"
          >
            <Bookmark size={13} fill={isFavoritesView || favoritesCount > 0 ? 'currentColor' : 'none'} />
            <span>收藏</span>
            {favoritesCount > 0 && <span className="topbar-fav-count">{favoritesCount}</span>}
          </button>

          <button
            type="button"
            className={`bridge-badge ${statusClass}`}
            onClick={onOpenBridgeSettings}
            title={bridgeStatus.message}
          >
            {bridgeStatus.state === 'ready' ? (
              <Radio size={13} />
            ) : bridgeStatus.state === 'unauthorized' ? (
              <ShieldAlert size={13} />
            ) : (
              <WifiOff size={13} />
            )}
            <span>{statusText}</span>
            <Settings2 size={12} className="bridge-badge-gear" />
          </button>

          <button
            type="button"
            className="icon-btn"
            onClick={onToggleTheme}
            aria-label={theme === 'light' ? '切换到暖深色主题' : '切换到浅色主题'}
            title={theme === 'light' ? '切换到暖深色主题' : '切换到浅色主题'}
          >
            {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
          </button>
        </div>
      </div>
    </header>
  );
}
