import type { DailyDigest, DigestIndex } from '../types';

const digestCache = new Map<string, DailyDigest>();

function getBaseUrl(): string {
  const base = import.meta.env.BASE_URL || '/';
  return base.endsWith('/') ? base : `${base}/`;
}

export async function fetchDigestIndex(): Promise<DigestIndex> {
  const url = `${getBaseUrl()}data/index.json`;
  const resp = await fetch(url, { cache: 'no-cache' });
  if (!resp.ok) {
    throw new Error(`无法加载日期索引 (${resp.status} ${resp.statusText})`);
  }
  return (await resp.json()) as DigestIndex;
}

export async function fetchDailyDigest(date: string, forceRefresh = false): Promise<DailyDigest> {
  if (!forceRefresh && digestCache.has(date)) {
    return digestCache.get(date)!;
  }
  const url = `${getBaseUrl()}data/digests/${encodeURIComponent(date)}.json`;
  const resp = await fetch(url, { cache: 'no-cache' });
  if (!resp.ok) {
    throw new Error(`无法加载 ${date} 的日报数据 (${resp.status} ${resp.statusText})`);
  }
  const data = (await resp.json()) as DailyDigest;
  digestCache.set(date, data);
  return data;
}
