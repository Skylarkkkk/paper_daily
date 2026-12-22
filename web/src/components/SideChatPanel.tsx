import {
  memo,
  type MutableRefObject,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  ArrowDown,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Eye,
  FileEdit,
  FilePlus2,
  MessageSquare,
  Radio,
  Search,
  Send,
  ShieldAlert,
  Square,
  Trash2,
  WifiOff,
  X,
} from 'lucide-react';
import type {
  BridgeStatusSummary,
  ChatMessage,
  OfflineSearchHit,
  PaperDigestEntry,
} from '../types';
import {
  clearLocalChat,
  clearRemoteChatHistory,
  getRemoteChatHistory,
  getRemoteNote,
  loadLocalChat,
  loadLocalNote,
  saveLocalChat,
  saveLocalNote,
  saveRemoteNote,
  streamBridgeChat,
} from '../services/bridgeClient';
import {
  buildCopyPrompt,
  buildExportNotesMarkdown,
  buildOfflineSearchResults,
} from '../utils/mathMarkdown';
import { MathMarkdown, StreamingMathMarkdown } from './MathMarkdown';

const QUICK_CHIPS = [
  '推导核心公式',
  '对比 SOTA 与消融',
  '如何迁移到灵巧手',
  '代码复现与硬件门槛',
  '总结潜在局限',
] as const;

const STREAM_FLUSH_INTERVAL_MS = 55;
const AUTO_FOLD_CHAR_THRESHOLD = 1800;

function buildPlainPreview(raw: string, maxLen = 260): string {
  const cleaned = (raw || '')
    .replace(/```[\s\S]*?```/g, ' [代码片段] ')
    .replace(/\$\$[\s\S]*?\$\$/g, ' [公式] ')
    .replace(/\\\[[\s\S]*?\\\]/g, ' [公式] ')
    .replace(/\$[^$\n]+\$/g, ' [式] ')
    .replace(/[#>*`|]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (cleaned.length <= maxLen) return cleaned;
  return `${cleaned.slice(0, maxLen).trimEnd()}…`;
}

interface ChatBubbleItemProps {
  bubbleKey: string;
  index: number;
  role: ChatMessage['role'];
  content: string;
  selectedQuote?: string | null;
  isStreamingBubble: boolean;
  isFolded: boolean;
  canFold: boolean;
  isSavedToNote: boolean;
  onToggleFold: (bubbleKey: string, nextFolded: boolean) => void;
  onAppendToNote: (index: number) => void;
}

const ChatBubbleItem = memo(function ChatBubbleItem({
  bubbleKey,
  index,
  role,
  content,
  selectedQuote,
  isStreamingBubble,
  isFolded,
  canFold,
  isSavedToNote,
  onToggleFold,
  onAppendToNote,
}: ChatBubbleItemProps) {
  const previewText = useMemo(
    () => (isFolded ? buildPlainPreview(content) : ''),
    [isFolded, content]
  );

  return (
    <div className={`chat-bubble chat-bubble--${role}`.trim()}>
      {selectedQuote && (
        <div className="bubble-quote">
          <span className="bubble-quote-label">引用片段</span>
          <p>{selectedQuote}</p>
        </div>
      )}
      {role === 'assistant' ? (
        content ? (
          isFolded ? (
            <div className="folded-reply-wrap">
              <p className="folded-reply-preview">{previewText}</p>
              <button
                type="button"
                className="folded-reply-btn"
                onClick={() => onToggleFold(bubbleKey, false)}
              >
                <ChevronDown size={13} /> 展开完整历史回答（共 {content.length.toLocaleString()} 字）
              </button>
            </div>
          ) : (
            <>
              {isStreamingBubble ? (
                <StreamingMathMarkdown content={content} />
              ) : (
                <MathMarkdown content={content} />
              )}
              {!isStreamingBubble && (
                <div className="bubble-actions-row">
                  {canFold && (
                    <button
                      type="button"
                      className="bubble-fold-btn"
                      onClick={() => onToggleFold(bubbleKey, true)}
                      title="折叠长回答以保持对话列表轻量流畅"
                    >
                      <ChevronUp size={12} /> 收起长回答
                    </button>
                  )}
                  <button
                    type="button"
                    className={`bubble-note-btn ${isSavedToNote ? 'bubble-note-btn--saved' : ''}`}
                    onClick={() => onAppendToNote(index)}
                    title="将本轮问答追加到当前论文的个人笔记"
                  >
                    {isSavedToNote ? (
                      <>
                        <Check size={12} /> 已记入个人笔记
                      </>
                    ) : (
                      <>
                        <FilePlus2 size={12} /> + 记入笔记
                      </>
                    )}
                  </button>
                </div>
              )}
            </>
          )
        ) : (
          <span className="streaming-placeholder">正在生成回答…</span>
        )
      ) : (
        <div className="user-msg-text">{content}</div>
      )}
    </div>
  );
});

interface ChatComposerProps {
  paperId: string;
  isOnline: boolean;
  streaming: boolean;
  selectedQuote: string;
  quoteTick: number;
  copiedPrompt: boolean;
  draftRef: MutableRefObject<string>;
  onClearQuote: () => void;
  onCopyPrompt: (text: string) => void;
  onStopStreaming: () => void;
  onSendMessage: (question: string) => void;
}

const ChatComposer = memo(function ChatComposer({
  paperId,
  isOnline,
  streaming,
  selectedQuote,
  quoteTick,
  copiedPrompt,
  draftRef,
  onClearQuote,
  onCopyPrompt,
  onStopStreaming,
  onSendMessage,
}: ChatComposerProps) {
  const [input, setInput] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const isComposingRef = useRef(false);

  useEffect(() => {
    setInput('');
    draftRef.current = '';
  }, [paperId, draftRef]);

  useEffect(() => {
    if (quoteTick > 0) {
      window.setTimeout(() => {
        textareaRef.current?.focus();
      }, 60);
    }
  }, [quoteTick]);

  const handleChange = (val: string) => {
    draftRef.current = val;
    setInput(val);
  };

  const submitCurrent = () => {
    const trimmed = input.trim();
    if (!trimmed) return;
    if (isOnline && streaming) return;
    draftRef.current = '';
    setInput('');
    onSendMessage(trimmed);
  };

  const lineCount = useMemo(() => {
    if (!input) return 3;
    return Math.min(6, Math.max(3, input.split('\n').length));
  }, [input]);

  return (
    <div className="chat-composer">
      {selectedQuote && (
        <div className="quote-preview-banner">
          <div className="quote-preview-text">
            <span className="quote-preview-tag">划词引用</span>
            <span>{selectedQuote}</span>
          </div>
          <button
            type="button"
            className="quote-remove-btn"
            onClick={onClearQuote}
            aria-label="移除引用片段"
          >
            <X size={13} />
          </button>
        </div>
      )}

      <textarea
        ref={textareaRef}
        value={input}
        onChange={(e) => handleChange(e.target.value)}
        onCompositionStart={() => {
          isComposingRef.current = true;
        }}
        onCompositionEnd={() => {
          isComposingRef.current = false;
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            if (isComposingRef.current || e.nativeEvent.isComposing || e.keyCode === 229) {
              return;
            }
            e.preventDefault();
            submitCurrent();
          }
        }}
        rows={lineCount}
        placeholder={
          isOnline
            ? '输入关于本文公式、实验、灵巧手迁移的问题（Enter 发送，Shift+Enter 换行）…'
            : '离线模式：输入关键词速查本文 7 大模块，或点下方复制完整提问 Prompt…'
        }
      />

      <div className="composer-actions">
        {!isOnline && (
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => onCopyPrompt(input)}
          >
            {copiedPrompt ? <Check size={14} /> : <Copy size={14} />}
            {copiedPrompt ? '已复制' : '复制提问 Prompt'}
          </button>
        )}

        {streaming ? (
          <button
            type="button"
            className="btn-danger btn-sm"
            onClick={onStopStreaming}
          >
            <Square size={13} /> 停止生成
          </button>
        ) : (
          <button
            type="button"
            className="btn-primary btn-sm"
            onClick={submitCurrent}
            disabled={!input.trim()}
          >
            {isOnline ? <Send size={13} /> : <Search size={13} />}
            {isOnline ? '发送提问' : '本地速查'}
          </button>
        )}
      </div>
    </div>
  );
});

interface SideChatPanelProps {
  paper: PaperDigestEntry;
  paperDate: string;
  bridgeStatus: BridgeStatusSummary;
  selectedQuote: string;
  quoteTick: number;
  onClearQuote: () => void;
  onOpenBridgeSettings: () => void;
  onCloseDrawer: () => void;
}

export function SideChatPanel({
  paper,
  paperDate,
  bridgeStatus,
  selectedQuote,
  quoteTick,
  onClearQuote,
  onOpenBridgeSettings,
  onCloseDrawer,
}: SideChatPanelProps) {
  const [subTab, setSubTab] = useState<'chat' | 'notes'>('chat');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [streamStatus, setStreamStatus] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  const [foldOverrideMap, setFoldOverrideMap] = useState<Record<string, boolean>>({});

  // Offline degraded search state
  const [offlineHits, setOfflineHits] = useState<OfflineSearchHit[]>([]);
  const [lastOfflineQuery, setLastOfflineQuery] = useState('');
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  // Notes state
  const [noteContent, setNoteContent] = useState('');
  const [notePreview, setNotePreview] = useState(false);
  const [noteSaveLabel, setNoteSaveLabel] = useState('');
  const [savedBubbleMap, setSavedBubbleMap] = useState<Record<string, boolean>>({});

  const abortRef = useRef<AbortController | null>(null);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const stickToBottomRef = useRef(true);
  const noteDebounceRef = useRef<number | null>(null);
  const skipNextNoteSyncRef = useRef(true);
  const draftRef = useRef('');
  const persistTimerRef = useRef<number | null>(null);

  const messagesRef = useRef<ChatMessage[]>([]);
  messagesRef.current = messages;

  const streamAccRef = useRef('');
  const flushTimerRef = useRef<number | null>(null);
  const scrollRafRef = useRef<number | null>(null);
  const scrollCheckRafRef = useRef<number | null>(null);

  const isOnline = bridgeStatus.state === 'ready';

  const scheduleSaveLocalChat = useCallback((arxivId: string, nextMsgs: ChatMessage[]) => {
    if (persistTimerRef.current !== null) {
      window.clearTimeout(persistTimerRef.current);
    }
    persistTimerRef.current = window.setTimeout(() => {
      persistTimerRef.current = null;
      saveLocalChat(arxivId, nextMsgs);
    }, 0);
  }, []);

  const scrollToBottom = useCallback((smooth = false) => {
    const el = chatScrollRef.current;
    if (!el) return;
    if (smooth && typeof el.scrollTo === 'function') {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    } else {
      el.scrollTop = el.scrollHeight;
    }
    stickToBottomRef.current = true;
    setShowScrollBottom(false);
  }, []);

  const handleChatScroll = useCallback(() => {
    if (scrollCheckRafRef.current !== null) return;
    scrollCheckRafRef.current = window.requestAnimationFrame(() => {
      scrollCheckRafRef.current = null;
      const el = chatScrollRef.current;
      if (!el) return;
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
      const nearBottom = distance <= 90;
      stickToBottomRef.current = nearBottom;
      const nextShow = !nearBottom && el.scrollHeight > el.clientHeight + 80;
      setShowScrollBottom((prev) => (prev === nextShow ? prev : nextShow));
    });
  }, []);

  // Switch to chat tab when Highlight-to-Ask injects a quote
  useEffect(() => {
    if (quoteTick > 0) {
      setSubTab('chat');
    }
  }, [quoteTick]);

  // Load chat history & personal note when switching paper or bridge comes online
  useEffect(() => {
    abortRef.current?.abort();
    if (flushTimerRef.current !== null) {
      window.clearTimeout(flushTimerRef.current);
      flushTimerRef.current = null;
    }
    if (persistTimerRef.current !== null) {
      window.clearTimeout(persistTimerRef.current);
      persistTimerRef.current = null;
    }
    setStreaming(false);
    setStreamStatus('');
    setErrorMsg('');
    setOfflineHits([]);
    setLastOfflineQuery('');
    setFoldOverrideMap({});
    stickToBottomRef.current = true;
    setShowScrollBottom(false);

    const localMsgs = loadLocalChat(paper.arxiv_id);
    setMessages(localMsgs);

    const localNote = loadLocalNote(paper.arxiv_id);
    skipNextNoteSyncRef.current = true;
    setNoteContent(localNote);
    setNoteSaveLabel('');

    let cancelled = false;
    if (isOnline) {
      getRemoteChatHistory(paper.arxiv_id)
        .then((remoteMsgs) => {
          if (cancelled) return;
          if (remoteMsgs.length > 0) {
            setMessages(remoteMsgs);
            scheduleSaveLocalChat(paper.arxiv_id, remoteMsgs);
          }
        })
        .catch(() => {
          // keep local chat silently
        });

      getRemoteNote(paper.arxiv_id)
        .then((remoteNote) => {
          if (cancelled) return;
          if (remoteNote && remoteNote !== localNote) {
            skipNextNoteSyncRef.current = true;
            setNoteContent(remoteNote);
            saveLocalNote(paper.arxiv_id, remoteNote);
          }
        })
        .catch(() => {
          // keep local note silently
        });
    }

    return () => {
      cancelled = true;
    };
  }, [paper.arxiv_id, isOnline, scheduleSaveLocalChat]);

  // Respect user's scroll position: only scroll when pinned near bottom
  useEffect(() => {
    if (subTab !== 'chat' || !chatScrollRef.current || !stickToBottomRef.current) {
      return;
    }
    if (scrollRafRef.current !== null) {
      window.cancelAnimationFrame(scrollRafRef.current);
    }
    scrollRafRef.current = window.requestAnimationFrame(() => {
      scrollRafRef.current = null;
      const el = chatScrollRef.current;
      if (el && stickToBottomRef.current) {
        el.scrollTop = el.scrollHeight;
      }
    });
  }, [messages, streamStatus, offlineHits, subTab]);

  // Cleanup timers on unmount
  useEffect(() => {
    return () => {
      if (flushTimerRef.current !== null) {
        window.clearTimeout(flushTimerRef.current);
      }
      if (persistTimerRef.current !== null) {
        window.clearTimeout(persistTimerRef.current);
      }
      if (scrollRafRef.current !== null) {
        window.cancelAnimationFrame(scrollRafRef.current);
      }
      if (scrollCheckRafRef.current !== null) {
        window.cancelAnimationFrame(scrollCheckRafRef.current);
      }
    };
  }, []);

  // Debounced note auto-save
  useEffect(() => {
    if (skipNextNoteSyncRef.current) {
      skipNextNoteSyncRef.current = false;
      return;
    }
    setNoteSaveLabel('保存中…');
    if (noteDebounceRef.current) {
      window.clearTimeout(noteDebounceRef.current);
    }
    noteDebounceRef.current = window.setTimeout(() => {
      saveLocalNote(paper.arxiv_id, noteContent);
      if (isOnline) {
        saveRemoteNote(paper.arxiv_id, noteContent)
          .then(() => setNoteSaveLabel('已同步到本机 Bridge'))
          .catch(() => setNoteSaveLabel('已保存到本地浏览器'));
      } else {
        setNoteSaveLabel('已保存到本地浏览器');
      }
    }, 600);

    return () => {
      if (noteDebounceRef.current) {
        window.clearTimeout(noteDebounceRef.current);
      }
    };
  }, [noteContent, paper.arxiv_id, isOnline]);

  const handleStopStreaming = useCallback(() => {
    if (flushTimerRef.current !== null) {
      window.clearTimeout(flushTimerRef.current);
      flushTimerRef.current = null;
    }
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setStreamStatus('已停止生成');
  }, []);

  const handleClearChat = async () => {
    if (streaming) handleStopStreaming();
    setMessages([]);
    setOfflineHits([]);
    setLastOfflineQuery('');
    setErrorMsg('');
    setFoldOverrideMap({});
    setShowScrollBottom(false);
    clearLocalChat(paper.arxiv_id);
    if (isOnline) {
      try {
        await clearRemoteChatHistory(paper.arxiv_id);
      } catch {
        // ignore
      }
    }
  };

  const handleCopyPrompt = useCallback(
    async (customQuestion?: string) => {
      const q = (customQuestion ?? draftRef.current) || lastOfflineQuery;
      const prompt = buildCopyPrompt(paper, q, selectedQuote);
      try {
        await navigator.clipboard.writeText(prompt);
        setCopiedPrompt(true);
        window.setTimeout(() => setCopiedPrompt(false), 1800);
      } catch {
        // ignore
      }
    },
    [paper, lastOfflineQuery, selectedQuote]
  );

  const handleToggleFold = useCallback((bubbleKey: string, nextFolded: boolean) => {
    setFoldOverrideMap((prev) => ({
      ...prev,
      [bubbleKey]: !nextFolded,
    }));
  }, []);

  const handleAppendReplyToNote = useCallback((assistantIndex: number) => {
    const currentMsgs = messagesRef.current;
    const assistantMsg = currentMsgs[assistantIndex];
    if (!assistantMsg || assistantMsg.role !== 'assistant' || !assistantMsg.content.trim()) {
      return;
    }
    let userMsg: ChatMessage | null = null;
    for (let i = assistantIndex - 1; i >= 0; i -= 1) {
      if (currentMsgs[i].role === 'user') {
        userMsg = currentMsgs[i];
        break;
      }
    }
    const blockLines: string[] = [];
    if (userMsg) {
      blockLines.push(`### Q: ${userMsg.content.trim()}`);
      if (userMsg.selected_quote) {
        blockLines.push(`> 引用：${userMsg.selected_quote.trim().replace(/\n/g, '\n> ')}`);
      }
    } else {
      blockLines.push('### Side Chat 摘录');
    }
    blockLines.push('', assistantMsg.content.trim());
    const snippet = blockLines.join('\n');

    setNoteContent((prev) => {
      const trimmed = prev.trim();
      return trimmed ? `${trimmed}\n\n---\n\n${snippet}` : snippet;
    });

    const bubbleKey = String(assistantMsg.id ?? assistantIndex);
    setSavedBubbleMap((prev) => ({ ...prev, [bubbleKey]: true }));
    window.setTimeout(() => {
      setSavedBubbleMap((prev) => ({ ...prev, [bubbleKey]: false }));
    }, 2000);
  }, []);

  const handleSend = useCallback(
    async (rawQuestion: string) => {
      const question = rawQuestion.trim();
      if (!question) return;

      setErrorMsg('');

      // Offline graceful degradation: local 7-module keyword search + copy prompt
      if (!isOnline) {
        const hits = buildOfflineSearchResults(paper, question);
        setOfflineHits(hits);
        setLastOfflineQuery(question);
        return;
      }

      if (streaming) return;

      const quoteToSend = selectedQuote.trim();
      const userMsg: ChatMessage = {
        role: 'user',
        content: question,
        selected_quote: quoteToSend || null,
        created_at: new Date().toISOString(),
      };
      const assistantPlaceholder: ChatMessage = {
        role: 'assistant',
        content: '',
        created_at: new Date().toISOString(),
      };

      const nextBase = [...messagesRef.current, userMsg];
      stickToBottomRef.current = true;
      setShowScrollBottom(false);
      setMessages([...nextBase, assistantPlaceholder]);
      scheduleSaveLocalChat(paper.arxiv_id, nextBase);
      if (quoteToSend) onClearQuote();

      const controller = new AbortController();
      abortRef.current = controller;
      setStreaming(true);
      setStreamStatus('正在连接本机 agy…');

      streamAccRef.current = '';
      const flushAccumulated = () => {
        flushTimerRef.current = null;
        const latestText = streamAccRef.current;
        setMessages((prev) => {
          if (prev.length === 0 || prev[prev.length - 1].role !== 'assistant') {
            return prev;
          }
          if (prev[prev.length - 1].content === latestText) {
            return prev;
          }
          const copy = [...prev];
          copy[copy.length - 1] = {
            ...copy[copy.length - 1],
            content: latestText,
          };
          return copy;
        });
      };

      const scheduleFlush = () => {
        if (flushTimerRef.current === null) {
          flushTimerRef.current = window.setTimeout(flushAccumulated, STREAM_FLUSH_INTERVAL_MS);
        }
      };

      try {
        await streamBridgeChat(
          {
            arxiv_id: paper.arxiv_id,
            paper_date: paperDate,
            question,
            selected_quote: quoteToSend,
            paper_digest: paper,
            fetch_full_text: true,
            use_cli_session: false,
          },
          {
            onStatus: (status) => {
              setStreamStatus(status);
            },
            onDelta: (text) => {
              if (!streamAccRef.current) {
                setStreamStatus('');
              }
              streamAccRef.current += text;
              scheduleFlush();
            },
            onDone: (payload) => {
              if (flushTimerRef.current !== null) {
                window.clearTimeout(flushTimerRef.current);
                flushTimerRef.current = null;
              }
              const finalAssistant: ChatMessage = payload.assistant_message || {
                role: 'assistant',
                content: streamAccRef.current,
                created_at: new Date().toISOString(),
              };
              const finalUser: ChatMessage = payload.user_message || userMsg;
              setMessages((prev) => {
                const withoutLastTwo = prev.slice(0, Math.max(0, prev.length - 2));
                const updated = [...withoutLastTwo, finalUser, finalAssistant];
                scheduleSaveLocalChat(paper.arxiv_id, updated);
                return updated;
              });
            },
            onError: (err) => {
              setErrorMsg(err);
            },
          },
          controller.signal
        );
      } catch (err) {
        if (flushTimerRef.current !== null) {
          window.clearTimeout(flushTimerRef.current);
          flushTimerRef.current = null;
        }
        if ((err as Error).name !== 'AbortError') {
          const msg = err instanceof Error ? err.message : String(err);
          setErrorMsg(msg);
        }
        const partial = streamAccRef.current;
        setMessages((prev) => {
          let base = prev;
          if (partial && base.length > 0 && base[base.length - 1].role === 'assistant') {
            base = [...base];
            base[base.length - 1] = {
              ...base[base.length - 1],
              content: partial,
            };
          }
          const updated = base.filter(
            (m, idx) => !(idx === base.length - 1 && m.role === 'assistant' && !m.content.trim())
          );
          scheduleSaveLocalChat(paper.arxiv_id, updated);
          return updated;
        });
      } finally {
        if (flushTimerRef.current !== null) {
          window.clearTimeout(flushTimerRef.current);
          flushTimerRef.current = null;
        }
        abortRef.current = null;
        setStreaming(false);
        setStreamStatus('');
      }
    },
    [
      isOnline,
      streaming,
      paper,
      paperDate,
      selectedQuote,
      onClearQuote,
      scheduleSaveLocalChat,
    ]
  );

  const handleExportNotes = () => {
    const md = buildExportNotesMarkdown(paper, noteContent, messages);
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${paper.arxiv_id}-notes.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  // Track which assistant messages belong to the oldest collapsed history vs the newest 2 turns
  const assistantIndices: number[] = [];
  for (let i = 0; i < messages.length; i += 1) {
    if (messages[i].role === 'assistant') {
      assistantIndices.push(i);
    }
  }
  const keepExpandedThresholdIdx =
    assistantIndices.length > 2
      ? assistantIndices[assistantIndices.length - 2]
      : 0;

  return (
    <div className="sidechat-container">
      <div className="sidechat-header">
        <button
          type="button"
          className={`sidechat-status-pill ${
            bridgeStatus.state === 'ready'
              ? 'sidechat-status-pill--ready'
              : bridgeStatus.state === 'unauthorized'
                ? 'sidechat-status-pill--warn'
                : 'sidechat-status-pill--offline'
          }`}
          onClick={onOpenBridgeSettings}
          title={bridgeStatus.message}
        >
          {bridgeStatus.state === 'ready' ? (
            <>
              <Radio size={13} /> 在线 · 已连本机 agy
            </>
          ) : bridgeStatus.state === 'unauthorized' ? (
            <>
              <ShieldAlert size={13} /> Token 鉴权失败 · 点击配置
            </>
          ) : (
            <>
              <WifiOff size={13} /> 离线速查模式 · 点击配置 Bridge
            </>
          )}
        </button>

        <button
          type="button"
          className="icon-btn mobile-drawer-close"
          onClick={onCloseDrawer}
          aria-label="关闭 Side Chat 抽屉"
        >
          <X size={16} />
        </button>
      </div>

      <div className="sidechat-tabs">
        <button
          type="button"
          className={`sidechat-tab ${subTab === 'chat' ? 'sidechat-tab--active' : ''}`}
          onClick={() => setSubTab('chat')}
        >
          <MessageSquare size={14} /> 对话问答
        </button>
        <button
          type="button"
          className={`sidechat-tab ${subTab === 'notes' ? 'sidechat-tab--active' : ''}`}
          onClick={() => setSubTab('notes')}
        >
          <FileEdit size={14} /> 个人笔记
        </button>

        {subTab === 'chat' && messages.length > 0 && (
          <button
            type="button"
            className="sidechat-clear-btn"
            onClick={handleClearChat}
            title="清空当前论文对话"
          >
            <Trash2 size={13} /> 清空
          </button>
        )}
      </div>

      {subTab === 'chat' ? (
        <div className="sidechat-body">
          <div className="quick-chips-bar">
            {QUICK_CHIPS.map((chip) => (
              <button
                key={chip}
                type="button"
                className="quick-chip"
                onClick={() => handleSend(chip)}
                disabled={streaming}
              >
                {chip}
              </button>
            ))}
          </div>

          <div className="chat-scroll-stage">
            <div
              className="chat-messages"
              ref={chatScrollRef}
              onScroll={handleChatScroll}
            >
              {!isOnline && (
                <div className="offline-banner">
                  <div className="offline-banner-title">
                    <Search size={14} /> 离线模式：本地 7 大模块速查 + Prompt 生成
                  </div>
                  <p>
                    当前未连接本机 Bridge，输入问题或点击上方快捷芯片将即时在本文 7 大精读模块中检索相关段落，也可一键复制带论文编号与选中引文的完整提问 Prompt。
                  </p>
                  <div className="offline-banner-actions">
                    <button
                      type="button"
                      className="btn-secondary btn-xs"
                      onClick={() => handleCopyPrompt()}
                    >
                      {copiedPrompt ? <Check size={12} /> : <Copy size={12} />}
                      {copiedPrompt ? '已复制完整 Prompt' : '复制提问 Prompt'}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-xs"
                      onClick={onOpenBridgeSettings}
                    >
                      配置本机 Bridge
                    </button>
                  </div>
                </div>
              )}

              {!isOnline && lastOfflineQuery && (
                <div className="offline-results">
                  <div className="offline-results-head">
                    <span>本地检索：「{lastOfflineQuery}」</span>
                    <button
                      type="button"
                      className="btn-ghost btn-xs"
                      onClick={() => handleCopyPrompt(lastOfflineQuery)}
                    >
                      <Copy size={12} /> 复制此题 Prompt
                    </button>
                  </div>
                  {offlineHits.length > 0 ? (
                    offlineHits.map((hit, idx) => (
                      <div key={idx} className="offline-hit-card">
                        <div className="offline-hit-meta">
                          <span className="offline-hit-mod">{hit.moduleLabel}</span>
                          <span className="offline-hit-field">{hit.fieldLabel}</span>
                        </div>
                        <MathMarkdown content={hit.snippet} />
                      </div>
                    ))
                  ) : (
                    <p className="muted-text" style={{ fontSize: '0.84rem' }}>
                      本地 7 大模块中未直接匹配到关键词，可点击「复制此题 Prompt」交给外部模型深挖。
                    </p>
                  )}
                </div>
              )}

              {messages.length === 0 && isOnline && (
                <div className="chat-empty-state">
                  <p>已连接到本机 `agy`，可直接针对这篇论文提问，或在左侧正文划词引用追问。</p>
                  <p className="muted-text">支持 LaTeX 公式渲染、SSE 实时流式输出与按论文持久化。</p>
                </div>
              )}

              {messages.map((msg, idx) => {
                const keyStr = String(msg.id ?? idx);
                const isStreamingBubble = streaming && idx === messages.length - 1;
                const canFold =
                  !isStreamingBubble &&
                  msg.role === 'assistant' &&
                  msg.content.length > AUTO_FOLD_CHAR_THRESHOLD;
                const defaultFolded = canFold && idx < keepExpandedThresholdIdx;
                const overrideExpanded = foldOverrideMap[keyStr];
                const isFolded =
                  canFold &&
                  (overrideExpanded !== undefined ? !overrideExpanded : defaultFolded);

                return (
                  <ChatBubbleItem
                    key={keyStr}
                    bubbleKey={keyStr}
                    index={idx}
                    role={msg.role}
                    content={msg.content}
                    selectedQuote={msg.selected_quote}
                    isStreamingBubble={isStreamingBubble}
                    isFolded={isFolded}
                    canFold={canFold}
                    isSavedToNote={Boolean(savedBubbleMap[keyStr])}
                    onToggleFold={handleToggleFold}
                    onAppendToNote={handleAppendReplyToNote}
                  />
                );
              })}

              {streamStatus && (
                <div className="stream-status-line">{streamStatus}</div>
              )}

              {errorMsg && <div className="chat-error-box">{errorMsg}</div>}
            </div>

            {showScrollBottom && (
              <button
                type="button"
                className="chat-scroll-bottom-btn"
                onClick={() => scrollToBottom(true)}
                title="回到底部查看最新回答"
              >
                <ArrowDown size={13} /> 回到底部
              </button>
            )}
          </div>

          <ChatComposer
            paperId={paper.arxiv_id}
            isOnline={isOnline}
            streaming={streaming}
            selectedQuote={selectedQuote}
            quoteTick={quoteTick}
            copiedPrompt={copiedPrompt}
            draftRef={draftRef}
            onClearQuote={onClearQuote}
            onCopyPrompt={handleCopyPrompt}
            onStopStreaming={handleStopStreaming}
            onSendMessage={handleSend}
          />
        </div>
      ) : (
        <div className="notes-pane">
          <div className="notes-toolbar">
            <div className="notes-toolbar-left">
              <button
                type="button"
                className={`btn-ghost btn-xs ${!notePreview ? 'btn-ghost--active' : ''}`}
                onClick={() => setNotePreview(false)}
              >
                <FileEdit size={13} /> 编辑
              </button>
              <button
                type="button"
                className={`btn-ghost btn-xs ${notePreview ? 'btn-ghost--active' : ''}`}
                onClick={() => setNotePreview(true)}
              >
                <Eye size={13} /> 预览
              </button>
              {noteSaveLabel && (
                <span className="note-save-status">{noteSaveLabel}</span>
              )}
            </div>

            <button
              type="button"
              className="btn-secondary btn-xs"
              onClick={handleExportNotes}
            >
              <Download size={13} /> 导出 Markdown 笔记
            </button>
          </div>

          {notePreview ? (
            <div className="notes-preview-box">
              {noteContent.trim() ? (
                <MathMarkdown content={noteContent} />
              ) : (
                <p className="muted-text">暂无笔记内容，点击「编辑」开始记录（支持 Markdown 与 LaTeX 公式）。</p>
              )}
            </div>
          ) : (
            <textarea
              className="notes-textarea"
              value={noteContent}
              onChange={(e) => setNoteContent(e.target.value)}
              placeholder={`在此记录对 ${paper.arxiv_id} 的精读笔记、复现思路或待验证假设…\n\n支持 Markdown 与 $LaTeX$ 公式，输入后自动保存。`}
            />
          )}
        </div>
      )}
    </div>
  );
}
