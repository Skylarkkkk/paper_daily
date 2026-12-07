import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, BookOpen, RefreshCw } from 'lucide-react';
import type {
  BridgeStatusSummary,
  DailyDigest,
  DigestIndex,
  PaperDigestEntry,
  ThemeMode,
} from './types';
import { fetchDailyDigest, fetchDigestIndex } from './services/dataClient';
import { testBridgeConnection } from './services/bridgeClient';
import { TopBar } from './components/TopBar';
import { DateSidebar } from './components/DateSidebar';
import { FilterBar, type SectionFilter, type StarFilter } from './components/FilterBar';
import { TrendAndSpotlight } from './components/TrendAndSpotlight';
import { PaperCard } from './components/PaperCard';
import { PaperReader } from './components/PaperReader';
import { BridgeSettingsModal } from './components/BridgeSettingsModal';

function readInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem('eph_theme');
    return saved === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function parseHashRoute(): { date?: string; arxivId?: string } {
  const raw = window.location.hash.replace(/^#\/?/, '');
  if (!raw) return {};
  const parts = raw.split('/').map(decodeURIComponent);
  if (parts[0] === 'paper' && parts[1] && parts[2]) {
    return { date: parts[1], arxivId: parts[2] };
  }
  if (parts[0] === 'date' && parts[1]) {
    return { date: parts[1] };
  }
  return {};
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
  const [indexData, setIndexData] = useState<DigestIndex | null>(null);
  const [indexError, setIndexError] = useState('');
  const [loadingIndex, setLoadingIndex] = useState(true);

  const [selectedDate, setSelectedDate] = useState('');
  const [digest, setDigest] = useState<DailyDigest | null>(null);
  const [loadingDigest, setLoadingDigest] = useState(false);
  const [digestError, setDigestError] = useState('');

  const [selectedArxivId, setSelectedArxivId] = useState<string | null>(null);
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

  const loadIndex = useCallback(async () => {
    setLoadingIndex(true);
    setIndexError('');
    try {
      const idx = await fetchDigestIndex();
      setIndexData(idx);
      const route = parseHashRoute();
      if (idx.dates.length > 0) {
        const matchedDate =
          route.date && idx.dates.some((d) => d.date === route.date)
            ? route.date
            : idx.dates[0].date;
        setSelectedDate(matchedDate);
        if (route.arxivId) {
          setSelectedArxivId(route.arxivId);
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
      if (route.date) {
        setSelectedDate(route.date);
      }
      setSelectedArxivId(route.arxivId ?? null);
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

  const handleSelectDate = (date: string) => {
    setSelectedDate(date);
    setSelectedArxivId(null);
    setOpenChatOnEnter(false);
    window.location.hash = `#/date/${encodeURIComponent(date)}`;
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleOpenPaper = (paper: PaperDigestEntry, focusChat = false) => {
    setSelectedArxivId(paper.arxiv_id);
    setOpenChatOnEnter(focusChat);
    if (selectedDate) {
      window.location.hash = `#/paper/${encodeURIComponent(selectedDate)}/${encodeURIComponent(paper.arxiv_id)}`;
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleBackToFeed = () => {
    setSelectedArxivId(null);
    setOpenChatOnEnter(false);
    if (selectedDate) {
      window.location.hash = `#/date/${encodeURIComponent(selectedDate)}`;
    } else {
      window.location.hash = '';
    }
  };

  const handleJumpToArxiv = (arxivId: string) => {
    if (!digest) return;
    const found = digest.papers.find((p) => p.arxiv_id === arxivId);
    if (found) {
      handleOpenPaper(found, false);
    }
  };

  const activePaper = useMemo(() => {
    if (!digest || !selectedArxivId) return null;
    return digest.papers.find((p) => p.arxiv_id === selectedArxivId) || null;
  }, [digest, selectedArxivId]);

  const filteredPapers = useMemo(() => {
    if (!digest) return [];
    const q = query.trim().toLowerCase();
    return digest.papers.filter((p) => {
      if (sectionFilter !== 'all' && p.section !== sectionFilter) return false;
      if (minStars > 0 && p.tldr_and_rating.stars < minStars) return false;
      if (openSourceOnly) {
        const os = p.metadata.open_source;
        if (!os.has_code && !os.has_weights && !os.has_project) return false;
      }
      if (q) {
        const hay = [
          p.arxiv_id,
          p.metadata.title_en,
          p.metadata.title_zh,
          p.sub_category,
          p.tags.join(' '),
          p.metadata.authors.join(' '),
          p.metadata.affiliations.join(' '),
          p.tldr_and_rating.tldr,
          p.experiments.hand_models.join(' '),
          p.experiments.simulators.join(' '),
        ]
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [digest, query, sectionFilter, minStars, openSourceOnly]);

  const filterCounts = useMemo(() => {
    const allPapers = digest?.papers || [];
    return {
      all: allPapers.length,
      dexterous: allPapers.filter((p) => p.section === 'dexterous_hands').length,
      expanded: allPapers.filter((p) => p.section === 'expanded_embodied').length,
      shown: filteredPapers.length,
    };
  }, [digest, filteredPapers]);

  return (
    <div className="app-root">
      <TopBar
        dates={indexData?.dates || []}
        selectedDate={selectedDate}
        onSelectDate={handleSelectDate}
        onGoHome={handleBackToFeed}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
        bridgeStatus={bridgeStatus}
        onOpenBridgeSettings={() => setBridgeModalOpen(true)}
        isReadingPaper={Boolean(activePaper)}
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
        ) : !indexData || indexData.dates.length === 0 ? (
          <div className="state-box">
            <BookOpen size={20} />
            <div>
              <strong>暂无每日精读数据</strong>
              <p className="muted-text">
                运行每日调研任务后，精读卡片将自动展示在此处。
              </p>
            </div>
          </div>
        ) : activePaper && digest ? (
          <PaperReader
            paper={activePaper}
            paperDate={digest.date}
            initialOpenChat={openChatOnEnter}
            bridgeStatus={bridgeStatus}
            onBack={handleBackToFeed}
            onOpenBridgeSettings={() => setBridgeModalOpen(true)}
          />
        ) : (
          <div className="feed-layout">
            <DateSidebar
              dates={indexData.dates}
              selectedDate={selectedDate}
              onSelectDate={handleSelectDate}
              totalPapersAll={indexData.total_papers}
            />

            <div className="feed-content">
              {loadingDigest ? (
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
                  <TrendAndSpotlight
                    digest={digest}
                    onJumpToArxiv={handleJumpToArxiv}
                  />

                  <FilterBar
                    query={query}
                    onQueryChange={setQuery}
                    section={sectionFilter}
                    onSectionChange={setSectionFilter}
                    minStars={minStars}
                    onMinStarsChange={setMinStars}
                    openSourceOnly={openSourceOnly}
                    onOpenSourceOnlyChange={setOpenSourceOnly}
                    counts={filterCounts}
                  />

                  {filteredPapers.length === 0 ? (
                    <div className="state-box">
                      <span>没有符合当前筛选条件的论文，请尝试放宽关键词或星级过滤。</span>
                    </div>
                  ) : (
                    <div className="paper-list">
                      {filteredPapers.map((paper) => (
                        <PaperCard
                          key={paper.paper_uid}
                          paper={paper}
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
