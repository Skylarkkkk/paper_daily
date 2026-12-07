import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, Bookmark, BookOpen, RefreshCw } from 'lucide-react';
import type {
  BridgeStatusSummary,
  DailyDigest,
  DigestIndex,
  FavoritePaperRecord,
  PaperDigestEntry,
  ThemeMode,
} from './types';
import {
  fetchAllDigests,
  fetchDailyDigest,
  fetchDigestIndex,
  fetchStaticFavorites,
} from './services/dataClient';
import {
  deleteRemoteFavorite,
  getRemoteFavorites,
  loadLocalFavorites,
  saveLocalFavorites,
  saveRemoteFavorite,
  testBridgeConnection,
} from './services/bridgeClient';
import { TopBar } from './components/TopBar';
import { DateSidebar } from './components/DateSidebar';
import {
  FilterBar,
  type SearchScope,
  type SectionFilter,
  type StarFilter,
} from './components/FilterBar';
import { TrendAndSpotlight } from './components/TrendAndSpotlight';
import { PaperCard } from './components/PaperCard';
import { PaperReader } from './components/PaperReader';
import { BridgeSettingsModal } from './components/BridgeSettingsModal';

interface PaperWithDate {
  paper: PaperDigestEntry;
  paperDate: string;
}

function readInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem('eph_theme');
    return saved === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function parseHashRoute(): { view?: 'daily' | 'favorites'; date?: string; arxivId?: string } {
  const raw = window.location.hash.replace(/^#\/?/, '');
  if (!raw) return {};
  const parts = raw.split('/').map(decodeURIComponent);
  if (parts[0] === 'favorites') {
    return { view: 'favorites', arxivId: parts[1] || undefined };
  }
  if (parts[0] === 'paper' && parts[1] && parts[2]) {
    return { view: 'daily', date: parts[1], arxivId: parts[2] };
  }
  if (parts[0] === 'date' && parts[1]) {
    return { view: 'daily', date: parts[1] };
  }
  return {};
}

function mergeFavorites(
  primary: FavoritePaperRecord[],
  secondary: FavoritePaperRecord[]
): FavoritePaperRecord[] {
  const seen = new Set<string>();
  const out: FavoritePaperRecord[] = [];
  for (const list of [primary, secondary]) {
    for (const item of list) {
      const id = (item.arxiv_id || item.paper?.arxiv_id || '').trim();
      if (!id || seen.has(id)) continue;
      seen.add(id);
      out.push(item);
    }
  }
  return out;
}

function matchesFilters(
  paper: PaperDigestEntry,
  query: string,
  sectionFilter: SectionFilter,
  minStars: StarFilter,
  openSourceOnly: boolean
): boolean {
  if (sectionFilter !== 'all' && paper.section !== sectionFilter) return false;
  if (minStars > 0 && paper.tldr_and_rating.stars < minStars) return false;
  if (openSourceOnly) {
    const os = paper.metadata.open_source;
    if (!os.has_code && !os.has_weights && !os.has_project) return false;
  }
  const q = query.trim().toLowerCase();
  if (q) {
    const hay = [
      paper.arxiv_id,
      paper.metadata.title_en,
      paper.metadata.title_zh,
      paper.sub_category,
      paper.tags.join(' '),
      paper.metadata.authors.join(' '),
      paper.metadata.affiliations.join(' '),
      paper.tldr_and_rating.tldr,
      paper.experiments.hand_models.join(' '),
      paper.experiments.simulators.join(' '),
      paper.experiments.real_world_platforms.join(' '),
    ]
      .join(' ')
      .toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
  const [indexData, setIndexData] = useState<DigestIndex | null>(null);
  const [indexError, setIndexError] = useState('');
  const [loadingIndex, setLoadingIndex] = useState(true);

  const [viewMode, setViewMode] = useState<'daily' | 'favorites'>('daily');
  const [selectedDate, setSelectedDate] = useState('');
  const [digest, setDigest] = useState<DailyDigest | null>(null);
  const [loadingDigest, setLoadingDigest] = useState(false);
  const [digestError, setDigestError] = useState('');

  // Cross-30-day global search pool
  const [allDigests, setAllDigests] = useState<DailyDigest[]>([]);
  const [loadingGlobalSearch, setLoadingGlobalSearch] = useState(false);
  const [searchScope, setSearchScope] = useState<SearchScope>('all');

  // Favorites (permanent, exempt from 30-day pruning)
  const [favorites, setFavorites] = useState<FavoritePaperRecord[]>(loadLocalFavorites);

  const [selectedArxivId, setSelectedArxivId] = useState<string | null>(null);
  const [selectedPaperDate, setSelectedPaperDate] = useState<string>('');
  const [openChatOnEnter, setOpenChatOnEnter] = useState(false);

  // Filters
  const [query, setQuery] = useState('');
  const [sectionFilter, setSectionFilter] = useState<SectionFilter>('all');
  const [minStars, setMinStars] = useState<StarFilter>(0);
  const [openSourceOnly, setOpenSourceOnly] = useState(false);

  // Bridge state
  const [bridgeStatus, setBridgeStatus] = useState<BridgeStatusSummary>({
    state: 'checking',
    health: null,
    message: '正在检测本机 Bridge…',
  });
  const [bridgeModalOpen, setBridgeModalOpen] = useState(false);

  // Apply theme
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      localStorage.setItem('eph_theme', theme);
    } catch {
      // ignore
    }
  }, [theme]);

  // Auto-probe local Bridge once on mount
  useEffect(() => {
    let active = true;
    testBridgeConnection().then((res) => {
      if (active) setBridgeStatus(res);
    });
    return () => {
      active = false;
    };
  }, []);

  // Hydrate static favorites.json on mount
  useEffect(() => {
    let active = true;
    fetchStaticFavorites().then((staticItems) => {
      if (!active || staticItems.length === 0) return;
      setFavorites((prev) => {
        const merged = mergeFavorites(prev, staticItems);
        saveLocalFavorites(merged);
        return merged;
      });
    });
    return () => {
      active = false;
    };
  }, []);

  // Sync favorites from local Bridge when online
  useEffect(() => {
    if (bridgeStatus.state !== 'ready') return;
    let active = true;
    getRemoteFavorites()
      .then((remoteItems) => {
        if (!active) return;
        setFavorites((prev) => {
          const merged = mergeFavorites(remoteItems, prev);
          saveLocalFavorites(merged);
          return merged;
        });
      })
      .catch(() => {
        // silently keep local/static favorites
      });
    return () => {
      active = false;
    };
  }, [bridgeStatus.state]);

  const loadIndex = useCallback(async () => {
    setLoadingIndex(true);
    setIndexError('');
    try {
      const idx = await fetchDigestIndex();
      setIndexData(idx);
      const route = parseHashRoute();
      if (route.view === 'favorites') {
        setViewMode('favorites');
        if (idx.dates.length > 0) {
          setSelectedDate(idx.dates[0].date);
        }
        if (route.arxivId) {
          setSelectedArxivId(route.arxivId);
        }
      } else if (idx.dates.length > 0) {
        const matchedDate =
          route.date && idx.dates.some((d) => d.date === route.date)
            ? route.date
            : idx.dates[0].date;
        setSelectedDate(matchedDate);
        if (route.arxivId) {
          setSelectedArxivId(route.arxivId);
          setSelectedPaperDate(matchedDate);
        }
      } else {
        setSelectedDate('');
      }
    } catch (err) {
      setIndexError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingIndex(false);
    }
  }, []);

  useEffect(() => {
    loadIndex();
  }, [loadIndex]);

  // Listen to browser back/forward hash navigation
  useEffect(() => {
    const onHashChange = () => {
      const route = parseHashRoute();
      if (route.view === 'favorites') {
        setViewMode('favorites');
        setSelectedArxivId(route.arxivId ?? null);
        return;
      }
      setViewMode('daily');
      if (route.date) {
        setSelectedDate(route.date);
      }
      setSelectedArxivId(route.arxivId ?? null);
      if (route.date && route.arxivId) {
        setSelectedPaperDate(route.date);
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  // Load selected date's digest
  const loadDigest = useCallback(async (date: string, force = false) => {
    if (!date) {
      setDigest(null);
      return;
    }
    setLoadingDigest(true);
    setDigestError('');
    try {
      const data = await fetchDailyDigest(date, force);
      setDigest(data);
    } catch (err) {
      setDigestError(err instanceof Error ? err.message : String(err));
      setDigest(null);
    } finally {
      setLoadingDigest(false);
    }
  }, []);

  useEffect(() => {
    if (selectedDate) {
      loadDigest(selectedDate);
    }
  }, [selectedDate, loadDigest]);

  // Lazily fetch all digests across 30-day archive when searching globally
  useEffect(() => {
    const hasQuery = Boolean(query.trim());
    if (!hasQuery || searchScope !== 'all' || viewMode !== 'daily' || !indexData) {
      return;
    }
    const allDateStrs = indexData.dates.map((d) => d.date);
    if (allDateStrs.length === 0) return;
    if (allDigests.length >= allDateStrs.length) return;

    let cancelled = false;
    setLoadingGlobalSearch(true);
    fetchAllDigests(allDateStrs)
      .then((loaded) => {
        if (!cancelled) {
          setAllDigests(loaded);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingGlobalSearch(false);
      });

    return () => {
      cancelled = true;
    };
  }, [query, searchScope, viewMode, indexData, allDigests.length]);

  const favoriteIdSet = useMemo(() => {
    return new Set(favorites.map((f) => f.arxiv_id));
  }, [favorites]);

  const handleToggleFavorite = useCallback(
    async (paper: PaperDigestEntry, originDate?: string) => {
      const resolvedDate = originDate || selectedPaperDate || selectedDate || paper.metadata.published_date || '';
      const alreadyFav = favoriteIdSet.has(paper.arxiv_id);

      if (alreadyFav) {
        setFavorites((prev) => {
          const next = prev.filter((item) => item.arxiv_id !== paper.arxiv_id);
          saveLocalFavorites(next);
          return next;
        });
        if (bridgeStatus.state === 'ready') {
          try {
            const remote = await deleteRemoteFavorite(paper.arxiv_id);
            setFavorites(remote);
            saveLocalFavorites(remote);
          } catch {
            // keep optimistic local state
          }
        }
      } else {
        const newRecord: FavoritePaperRecord = {
          arxiv_id: paper.arxiv_id,
          origin_date: resolvedDate,
          saved_at: new Date().toISOString(),
          paper,
        };
        setFavorites((prev) => {
          const next = [newRecord, ...prev.filter((item) => item.arxiv_id !== paper.arxiv_id)];
          saveLocalFavorites(next);
          return next;
        });
        if (bridgeStatus.state === 'ready') {
          try {
            const remote = await saveRemoteFavorite(paper, resolvedDate);
            setFavorites(remote);
            saveLocalFavorites(remote);
          } catch {
            // keep optimistic local state
          }
        }
      }
    },
    [favoriteIdSet, selectedPaperDate, selectedDate, bridgeStatus.state]
  );

  const handleSelectDate = (date: string) => {
    setViewMode('daily');
    setSelectedDate(date);
    setSelectedArxivId(null);
    setOpenChatOnEnter(false);
    window.location.hash = `#/date/${encodeURIComponent(date)}`;
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleSelectFavorites = () => {
    setViewMode('favorites');
    setSelectedArxivId(null);
    setOpenChatOnEnter(false);
    window.location.hash = '#/favorites';
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleOpenPaper = (paper: PaperDigestEntry, focusChat = false, paperDateOverride?: string) => {
    const targetDate = paperDateOverride || selectedDate || paper.metadata.published_date || '';
    setSelectedArxivId(paper.arxiv_id);
    setSelectedPaperDate(targetDate);
    setOpenChatOnEnter(focusChat);
    if (viewMode === 'favorites') {
      window.location.hash = `#/favorites/${encodeURIComponent(paper.arxiv_id)}`;
    } else if (targetDate) {
      if (targetDate !== selectedDate && indexData?.dates.some((d) => d.date === targetDate)) {
        setSelectedDate(targetDate);
      }
      window.location.hash = `#/paper/${encodeURIComponent(targetDate)}/${encodeURIComponent(paper.arxiv_id)}`;
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleBackToFeed = () => {
    setSelectedArxivId(null);
    setOpenChatOnEnter(false);
    if (viewMode === 'favorites') {
      window.location.hash = '#/favorites';
    } else if (selectedDate) {
      window.location.hash = `#/date/${encodeURIComponent(selectedDate)}`;
    } else {
      window.location.hash = '';
    }
  };

  const handleJumpToArxiv = (arxivId: string) => {
    if (!digest) return;
    const found = digest.papers.find((p) => p.arxiv_id === arxivId);
    if (found) {
      handleOpenPaper(found, false, digest.date);
    }
  };

  const isGlobalSearchActive =
    viewMode === 'daily' && Boolean(query.trim()) && searchScope === 'all' && (indexData?.dates.length || 0) > 1;

  const baseEntries: PaperWithDate[] = useMemo(() => {
    if (viewMode === 'favorites') {
      return favorites.map((f) => ({
        paper: f.paper,
        paperDate: f.origin_date || f.paper.metadata.published_date || '',
      }));
    }
    if (isGlobalSearchActive && allDigests.length > 0) {
      const seen = new Set<string>();
      const combined: PaperWithDate[] = [];
      for (const d of allDigests) {
        for (const p of d.papers) {
          if (seen.has(p.arxiv_id)) continue;
          seen.add(p.arxiv_id);
          combined.push({ paper: p, paperDate: d.date });
        }
      }
      return combined;
    }
    if (!digest) return [];
    return digest.papers.map((p) => ({ paper: p, paperDate: digest.date }));
  }, [viewMode, favorites, isGlobalSearchActive, allDigests, digest]);

  const filteredEntries = useMemo(() => {
    return baseEntries.filter((entry) =>
      matchesFilters(entry.paper, query, sectionFilter, minStars, openSourceOnly)
    );
  }, [baseEntries, query, sectionFilter, minStars, openSourceOnly]);

  const filterCounts = useMemo(() => {
    return {
      all: baseEntries.length,
      dexterous: baseEntries.filter((e) => e.paper.section === 'dexterous_hands').length,
      expanded: baseEntries.filter((e) => e.paper.section === 'expanded_embodied').length,
      shown: filteredEntries.length,
    };
  }, [baseEntries, filteredEntries]);

  const activeEntry: PaperWithDate | null = useMemo(() => {
    if (!selectedArxivId) return null;
    const fromFiltered = filteredEntries.find((e) => e.paper.arxiv_id === selectedArxivId);
    if (fromFiltered) return fromFiltered;
    const fromBase = baseEntries.find((e) => e.paper.arxiv_id === selectedArxivId);
    if (fromBase) return fromBase;
    if (digest) {
      const fromDigest = digest.papers.find((p) => p.arxiv_id === selectedArxivId);
      if (fromDigest) return { paper: fromDigest, paperDate: digest.date };
    }
    const fromFav = favorites.find((f) => f.arxiv_id === selectedArxivId);
    if (fromFav) {
      return {
        paper: fromFav.paper,
        paperDate: fromFav.origin_date || fromFav.paper.metadata.published_date || '',
      };
    }
    return null;
  }, [selectedArxivId, filteredEntries, baseEntries, digest, favorites]);

  const siblingEntries = useMemo(() => {
    if (!activeEntry) return [];
    if (filteredEntries.some((e) => e.paper.arxiv_id === activeEntry.paper.arxiv_id)) {
      return filteredEntries;
    }
    if (baseEntries.some((e) => e.paper.arxiv_id === activeEntry.paper.arxiv_id)) {
      return baseEntries;
    }
    return [activeEntry];
  }, [activeEntry, filteredEntries, baseEntries]);

  const activeSiblingIdx = useMemo(() => {
    if (!activeEntry) return -1;
    return siblingEntries.findIndex((e) => e.paper.arxiv_id === activeEntry.paper.arxiv_id);
  }, [activeEntry, siblingEntries]);

  const prevEntry = activeSiblingIdx > 0 ? siblingEntries[activeSiblingIdx - 1] : null;
  const nextEntry =
    activeSiblingIdx >= 0 && activeSiblingIdx < siblingEntries.length - 1
      ? siblingEntries[activeSiblingIdx + 1]
      : null;

  const handleNavigateSibling = useCallback(
    (direction: 'prev' | 'next') => {
      const target = direction === 'prev' ? prevEntry : nextEntry;
      if (!target) return;
      handleOpenPaper(target.paper, false, target.paperDate);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [prevEntry, nextEntry, viewMode, selectedDate]
  );

  return (
    <div className="app-root">
      <TopBar
        dates={indexData?.dates || []}
        selectedDate={selectedDate}
        onSelectDate={handleSelectDate}
        onGoHome={() => {
          setViewMode('daily');
          setSelectedArxivId(null);
          setOpenChatOnEnter(false);
          if (selectedDate) {
            window.location.hash = `#/date/${encodeURIComponent(selectedDate)}`;
          } else {
            window.location.hash = '';
          }
        }}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
        bridgeStatus={bridgeStatus}
        onOpenBridgeSettings={() => setBridgeModalOpen(true)}
        isReadingPaper={Boolean(activeEntry)}
        favoritesCount={favorites.length}
        isFavoritesView={viewMode === 'favorites'}
        onSelectFavorites={handleSelectFavorites}
      />

      <main className="app-main">
        {loadingIndex ? (
          <div className="state-box">
            <RefreshCw size={20} className="spin" />
            <span>正在加载文献归档索引…</span>
          </div>
        ) : indexError ? (
          <div className="state-box state-box--error">
            <AlertCircle size={20} />
            <div>
              <strong>暂未读取到日报索引文件</strong>
              <p>{indexError}</p>
              <p className="muted-text">
                请确认 <code>data/index.json</code> 已生成，或点击下方重试。
              </p>
            </div>
            <button type="button" className="btn-secondary btn-sm" onClick={loadIndex}>
              重新加载
            </button>
          </div>
        ) : !indexData || (indexData.dates.length === 0 && favorites.length === 0) ? (
          <div className="state-box">
            <BookOpen size={20} />
            <div>
              <strong>暂无每日精读数据</strong>
              <p className="muted-text">
                运行每日调研任务后，精读卡片将自动展示在此处。
              </p>
            </div>
          </div>
        ) : activeEntry ? (
          <PaperReader
            paper={activeEntry.paper}
            paperDate={activeEntry.paperDate}
            initialOpenChat={openChatOnEnter}
            bridgeStatus={bridgeStatus}
            onBack={handleBackToFeed}
            onOpenBridgeSettings={() => setBridgeModalOpen(true)}
            prevPaper={prevEntry?.paper ?? null}
            nextPaper={nextEntry?.paper ?? null}
            positionLabel={
              siblingEntries.length > 1 && activeSiblingIdx >= 0
                ? `${activeSiblingIdx + 1} / ${siblingEntries.length}`
                : ''
            }
            onNavigateSibling={siblingEntries.length > 1 ? handleNavigateSibling : undefined}
            isFavorite={favoriteIdSet.has(activeEntry.paper.arxiv_id)}
            onToggleFavorite={() =>
              handleToggleFavorite(activeEntry.paper, activeEntry.paperDate)
            }
          />
        ) : (
          <div className="feed-layout">
            <DateSidebar
              dates={indexData.dates}
              selectedDate={selectedDate}
              onSelectDate={handleSelectDate}
              totalPapersAll={indexData.total_papers}
              favoritesCount={favorites.length}
              isFavoritesView={viewMode === 'favorites'}
              onSelectFavorites={handleSelectFavorites}
            />

            <div className="feed-content">
              {viewMode === 'favorites' ? (
                <>
                  <section className="trend-card favorites-banner">
                    <div className="trend-card-header">
                      <div className="trend-title-wrap">
                        <Bookmark size={17} className="accent-icon" fill="currentColor" />
                        <h2>我的永久收藏夹</h2>
                      </div>
                      <span className="trend-meta">{favorites.length} 篇已收藏</span>
                    </div>
                    <p className="muted-text" style={{ margin: 0, fontSize: '0.88rem' }}>
                      收藏的论文及写过个人笔记的论文会自动归档并豁免 30 天滚动清理（关联原图同步永久保留）；私人笔记与对话仅存本机，不上传公开仓库。
                    </p>
                  </section>

                  <FilterBar
                    query={query}
                    onQueryChange={setQuery}
                    section={sectionFilter}
                    onSectionChange={setSectionFilter}
                    minStars={minStars}
                    onMinStarsChange={setMinStars}
                    openSourceOnly={openSourceOnly}
                    onOpenSourceOnlyChange={setOpenSourceOnly}
                    isFavoritesView
                    counts={filterCounts}
                  />

                  {filteredEntries.length === 0 ? (
                    <div className="state-box">
                      <span>
                        {favorites.length === 0
                          ? '收藏夹还是空的，点击任意论文卡片右上角的「收藏」按钮即可永久保留。'
                          : '收藏夹中没有符合当前筛选条件的论文。'}
                      </span>
                    </div>
                  ) : (
                    <div className="paper-list">
                      {filteredEntries.map((entry) => (
                        <PaperCard
                          key={`fav-${entry.paper.arxiv_id}`}
                          paper={entry.paper}
                          paperDate={entry.paperDate}
                          showDateBadge
                          isFavorite={favoriteIdSet.has(entry.paper.arxiv_id)}
                          onToggleFavorite={handleToggleFavorite}
                          onOpenReader={handleOpenPaper}
                        />
                      ))}
                    </div>
                  )}
                </>
              ) : loadingDigest ? (
                <div className="state-box">
                  <RefreshCw size={18} className="spin" />
                  <span>正在加载 {selectedDate} 精读日报…</span>
                </div>
              ) : digestError || !digest ? (
                <div className="state-box state-box--error">
                  <AlertCircle size={18} />
                  <span>{digestError || '无法加载当日数据'}</span>
                  <button
                    type="button"
                    className="btn-secondary btn-sm"
                    onClick={() => loadDigest(selectedDate, true)}
                  >
                    重试
                  </button>
                </div>
              ) : (
                <>
                  {!isGlobalSearchActive && (
                    <TrendAndSpotlight
                      digest={digest}
                      onJumpToArxiv={handleJumpToArxiv}
                    />
                  )}

                  <FilterBar
                    query={query}
                    onQueryChange={setQuery}
                    section={sectionFilter}
                    onSectionChange={setSectionFilter}
                    minStars={minStars}
                    onMinStarsChange={setMinStars}
                    openSourceOnly={openSourceOnly}
                    onOpenSourceOnlyChange={setOpenSourceOnly}
                    searchScope={searchScope}
                    onSearchScopeChange={setSearchScope}
                    canGlobalSearch={(indexData?.dates.length || 0) > 1}
                    loadingGlobalSearch={loadingGlobalSearch}
                    counts={filterCounts}
                  />

                  {filteredEntries.length === 0 ? (
                    <div className="state-box">
                      <span>没有符合当前筛选条件的论文，请尝试放宽关键词或星级过滤。</span>
                    </div>
                  ) : (
                    <div className="paper-list">
                      {filteredEntries.map((entry) => (
                        <PaperCard
                          key={`${entry.paperDate}-${entry.paper.paper_uid}`}
                          paper={entry.paper}
                          paperDate={entry.paperDate}
                          showDateBadge={isGlobalSearchActive}
                          isFavorite={favoriteIdSet.has(entry.paper.arxiv_id)}
                          onToggleFavorite={handleToggleFavorite}
                          onOpenReader={handleOpenPaper}
                        />
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </main>

      <BridgeSettingsModal
        open={bridgeModalOpen}
        onClose={() => setBridgeModalOpen(false)}
        bridgeStatus={bridgeStatus}
        onStatusUpdated={setBridgeStatus}
        onDigestFinished={() => {
          loadIndex();
          if (selectedDate) loadDigest(selectedDate, true);
        }}
      />
    </div>
  );
}

export default App;
