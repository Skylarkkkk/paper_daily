import type {
  BridgeChatDoneEvent,
  BridgeChatRequest,
  BridgeDigestStatus,
  BridgeHealthResponse,
  BridgeSettings,
  BridgeStatusSummary,
  ChatMessage,
  FavoritePaperRecord,
  FavoritesCollection,
  PaperDigestEntry,
} from '../types';

const STORAGE_BRIDGE_URL = 'eph_bridge_url';
const STORAGE_BRIDGE_TOKEN = 'eph_bridge_token';
const DEFAULT_BRIDGE_URL = 'http://127.0.0.1:8765';

export function loadBridgeSettings(): BridgeSettings {
  try {
    const baseUrl = (localStorage.getItem(STORAGE_BRIDGE_URL) || DEFAULT_BRIDGE_URL).trim();
    const token = localStorage.getItem(STORAGE_BRIDGE_TOKEN) || '';
    return {
      baseUrl: normalizeBaseUrl(baseUrl || DEFAULT_BRIDGE_URL),
      token,
    };
  } catch {
    return { baseUrl: DEFAULT_BRIDGE_URL, token: '' };
  }
}

export function saveBridgeSettings(settings: BridgeSettings): BridgeSettings {
  const cleaned: BridgeSettings = {
    baseUrl: normalizeBaseUrl(settings.baseUrl || DEFAULT_BRIDGE_URL),
    token: settings.token.trim(),
  };
  try {
    localStorage.setItem(STORAGE_BRIDGE_URL, cleaned.baseUrl);
    localStorage.setItem(STORAGE_BRIDGE_TOKEN, cleaned.token);
  } catch {
    // ignore storage quota / private browsing errors
  }
  return cleaned;
}

export function normalizeBaseUrl(url: string): string {
  return url.trim().replace(/\/+$/, '') || DEFAULT_BRIDGE_URL;
}

function buildAuthHeaders(token: string, extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) };
  if (token.trim()) {
    headers['X-Bridge-Token'] = token.trim();
  }
  return headers;
}

export async function fetchBridgeHealth(baseUrl?: string): Promise<BridgeHealthResponse> {
  const settings = loadBridgeSettings();
  const root = normalizeBaseUrl(baseUrl ?? settings.baseUrl);
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 3500);
  try {
    const resp = await fetch(`${root}/api/health`, {
      method: 'GET',
      signal: controller.signal,
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    return (await resp.json()) as BridgeHealthResponse;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function testBridgeConnection(
  baseUrl?: string,
  token?: string
): Promise<BridgeStatusSummary> {
  const settings = loadBridgeSettings();
  const root = normalizeBaseUrl(baseUrl ?? settings.baseUrl);
  const tok = token ?? settings.token;

  let health: BridgeHealthResponse;
  try {
    health = await fetchBridgeHealth(root);
  } catch {
    return {
      state: 'offline',
      health: null,
      message: '未检测到本机 Bridge 服务（离线或地址不可达）',
    };
  }

  try {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 3500);
    try {
      const resp = await fetch(`${root}/api/auth-check`, {
        method: 'GET',
        headers: buildAuthHeaders(tok),
        signal: controller.signal,
      });
      if (resp.status === 401) {
        return {
          state: 'unauthorized',
          health,
          message: 'Bridge 在线，但 X-Bridge-Token 鉴权失败 (401)',
        };
      }
      if (!resp.ok) {
        return {
          state: 'offline',
          health,
          message: `Bridge 鉴权接口返回异常状态 (${resp.status})`,
        };
      }
    } finally {
      window.clearTimeout(timer);
    }

    const cliLabel = health.cli_available
      ? `本机 agy 已就绪${health.cli_version ? ` (${health.cli_version})` : ''}`
      : 'Bridge 已连接（注意：本机 agy CLI 暂未检测到）';

    return {
      state: 'ready',
      health,
      message: cliLabel,
    };
  } catch {
    return {
      state: 'offline',
      health,
      message: 'Bridge 连通性检查中断，请确认 CORS 或本机服务状态',
    };
  }
}

export async function getRemoteChatHistory(arxivId: string): Promise<ChatMessage[]> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/chat/${encodeURIComponent(arxivId)}`, {
    method: 'GET',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`读取远端对话失败 (${resp.status})`);
  }
  const data = (await resp.json()) as { messages?: ChatMessage[] } | ChatMessage[];
  if (Array.isArray(data)) return data;
  return Array.isArray(data.messages) ? data.messages : [];
}

export async function clearRemoteChatHistory(arxivId: string): Promise<void> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/chat/${encodeURIComponent(arxivId)}`, {
    method: 'DELETE',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`清空远端对话失败 (${resp.status})`);
  }
}

export async function getRemoteNote(arxivId: string): Promise<string> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/notes/${encodeURIComponent(arxivId)}`, {
    method: 'GET',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`读取远端笔记失败 (${resp.status})`);
  }
  const data = (await resp.json()) as { content?: string };
  return typeof data.content === 'string' ? data.content : '';
}

export async function saveRemoteNote(arxivId: string, content: string): Promise<void> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/notes/${encodeURIComponent(arxivId)}`, {
    method: 'PUT',
    headers: buildAuthHeaders(token, { 'Content-Type': 'application/json' }),
    body: JSON.stringify({ content }),
  });
  if (!resp.ok) {
    throw new Error(`保存远端笔记失败 (${resp.status})`);
  }
}

export interface StreamChatCallbacks {
  onStatus?: (statusText: string) => void;
  onMeta?: (meta: Record<string, unknown>) => void;
  onDelta?: (text: string) => void;
  onDone?: (payload: BridgeChatDoneEvent) => void;
  onError?: (errorMessage: string) => void;
}

export async function streamBridgeChat(
  payload: BridgeChatRequest,
  callbacks: StreamChatCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/chat`, {
    method: 'POST',
    headers: buildAuthHeaders(token, {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    }),
    body: JSON.stringify(payload),
    signal,
  });

  if (resp.status === 401) {
    throw new Error('Bridge Token 鉴权失败 (401)，请在「本机 Bridge 设置」中检查 X-Bridge-Token。');
  }
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errJson = (await resp.json()) as { detail?: string; error?: string };
      detail = errJson.detail || errJson.error || detail;
    } catch {
      // ignore parse error
    }
    throw new Error(`Bridge 对话请求失败：${detail}`);
  }

  if (!resp.body) {
    throw new Error('Bridge 响应未返回可读流');
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatchEvent = (rawBlock: string) => {
    const lines = rawBlock.split(/\r?\n/);
    let eventName = 'message';
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(':')) continue;
      if (line.startsWith('event:')) {
        eventName = line.slice('event:'.length).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice('data:'.length).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join('\n');
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(rawData) as Record<string, unknown>;
    } catch {
      parsed = { text: rawData };
    }

    if (eventName === 'status') {
      const msg =
        (typeof parsed.message === 'string' && parsed.message) ||
        (typeof parsed.status === 'string' && parsed.status) ||
        (typeof parsed.text === 'string' && parsed.text) ||
        '思考中…';
      callbacks.onStatus?.(msg);
    } else if (eventName === 'meta') {
      callbacks.onMeta?.(parsed);
    } else if (eventName === 'delta') {
      if (typeof parsed.text === 'string') {
        callbacks.onDelta?.(parsed.text);
      }
    } else if (eventName === 'done') {
      callbacks.onDone?.(parsed as unknown as BridgeChatDoneEvent);
    } else if (eventName === 'error') {
      const errMsg =
        (typeof parsed.error === 'string' && parsed.error) ||
        (typeof parsed.message === 'string' && parsed.message) ||
        '流式生成发生未知错误';
      callbacks.onError?.(errMsg);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex: number;
    while ((sepIndex = buffer.search(/\r?\n\r?\n/)) !== -1) {
      const block = buffer.slice(0, sepIndex);
      const match = buffer.slice(sepIndex).match(/^\r?\n\r?\n/);
      buffer = buffer.slice(sepIndex + (match ? match[0].length : 2));
      if (block.trim()) {
        dispatchEvent(block);
      }
    }
  }

  if (buffer.trim()) {
    dispatchEvent(buffer);
  }
}

export async function triggerBridgeDigest(
  date: string | null = null,
  dryRun = false
): Promise<BridgeDigestStatus> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/trigger-digest`, {
    method: 'POST',
    headers: buildAuthHeaders(token, { 'Content-Type': 'application/json' }),
    body: JSON.stringify({ date, dry_run: dryRun }),
  });
  if (resp.status === 401) {
    throw new Error('Token 鉴权失败 (401)');
  }
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const data = (await resp.json()) as { detail?: string; error?: string };
      detail = data.detail || data.error || detail;
    } catch {
      // ignore
    }
    throw new Error(`触发失败：${detail}`);
  }
  return (await resp.json()) as BridgeDigestStatus;
}

export async function getBridgeDigestStatus(): Promise<BridgeDigestStatus> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/digest-status`, {
    method: 'GET',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`查询任务状态失败 (${resp.status})`);
  }
  return (await resp.json()) as BridgeDigestStatus;
}

// Local persistence helpers for offline & fast initial hydration
export function loadLocalChat(arxivId: string): ChatMessage[] {
  try {
    const raw = localStorage.getItem(`eph_chat_${arxivId}`);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as ChatMessage[]) : [];
  } catch {
    return [];
  }
}

export function saveLocalChat(arxivId: string, messages: ChatMessage[]): void {
  try {
    localStorage.setItem(`eph_chat_${arxivId}`, JSON.stringify(messages));
  } catch {
    // ignore
  }
}

export function clearLocalChat(arxivId: string): void {
  try {
    localStorage.removeItem(`eph_chat_${arxivId}`);
  } catch {
    // ignore
  }
}

export function loadLocalNote(arxivId: string): string {
  try {
    return localStorage.getItem(`eph_note_${arxivId}`) || '';
  } catch {
    return '';
  }
}

export function saveLocalNote(arxivId: string, content: string): void {
  try {
    localStorage.setItem(`eph_note_${arxivId}`, content);
  } catch {
    // ignore
  }
}

const STORAGE_FAVORITES_KEY = 'eph_favorites_v1';

export function loadLocalFavorites(): FavoritePaperRecord[] {
  try {
    const raw = localStorage.getItem(STORAGE_FAVORITES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as FavoritePaperRecord[]) : [];
  } catch {
    return [];
  }
}

export function saveLocalFavorites(items: FavoritePaperRecord[]): void {
  try {
    localStorage.setItem(STORAGE_FAVORITES_KEY, JSON.stringify(items));
  } catch {
    // ignore
  }
}

export async function getRemoteFavorites(): Promise<FavoritePaperRecord[]> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/favorites`, {
    method: 'GET',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`读取收藏夹失败 (${resp.status})`);
  }
  const data = (await resp.json()) as FavoritesCollection;
  return Array.isArray(data.items) ? data.items : [];
}

export async function saveRemoteFavorite(
  paper: PaperDigestEntry,
  originDate: string
): Promise<FavoritePaperRecord[]> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/favorites`, {
    method: 'POST',
    headers: buildAuthHeaders(token, { 'Content-Type': 'application/json' }),
    body: JSON.stringify({ origin_date: originDate, paper }),
  });
  if (!resp.ok) {
    throw new Error(`同步收藏失败 (${resp.status})`);
  }
  const data = (await resp.json()) as FavoritesCollection;
  return Array.isArray(data.items) ? data.items : [];
}

export async function deleteRemoteFavorite(arxivId: string): Promise<FavoritePaperRecord[]> {
  const { baseUrl, token } = loadBridgeSettings();
  const resp = await fetch(`${baseUrl}/api/favorites/${encodeURIComponent(arxivId)}`, {
    method: 'DELETE',
    headers: buildAuthHeaders(token),
  });
  if (!resp.ok) {
    throw new Error(`取消收藏失败 (${resp.status})`);
  }
  const data = (await resp.json()) as FavoritesCollection;
  return Array.isArray(data.items) ? data.items : [];
}
