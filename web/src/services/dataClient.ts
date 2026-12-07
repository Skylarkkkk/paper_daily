import type { DailyDigest, DigestIndex, FavoritePaperRecord, FavoritesCollection } from '../types';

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

export async function fetchAllDigests(dates: string[]): Promise<DailyDigest[]> {
  const uniqueDates = Array.from(new Set(dates.filter(Boolean)));
  const results = await Promise.all(
    uniqueDates.map(async (d) => {
      try {
        return await fetchDailyDigest(d, false);
      } catch {
        return null;
      }
    })
  );
  return results.filter((d): d is DailyDigest => d !== null);
}

export async function fetchStaticFavorites(): Promise<FavoritePaperRecord[]> {
  const url = `${getBaseUrl()}data/favorites.json`;
  try {
    const resp = await fetch(url, { cache: 'no-cache' });
    if (!resp.ok) return [];
    const data = (await resp.json()) as FavoritesCollection;
    return Array.isArray(data.items) ? data.items : [];
  } catch {
    return [];
  }
}
