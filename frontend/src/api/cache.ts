import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { errorMessage, request } from "./client";

import { useI18n } from "../i18n";
import { localizeError } from "../i18n/errors";

export const papersKey = "/api/papers";
export const savedItemsKey = "/api/collections/items";
const feedTTL = 5 * 60_000;

interface Snapshot<T> {
  data?: T;
  revision: number;
}
interface Entry {
  snapshot: Snapshot<unknown>;
  expires: number;
  pending?: Promise<void>;
  listeners: Set<() => void>;
}

const entries = new Map<string, Entry>();
const empty: Snapshot<unknown> = { revision: 0 };

function entryFor(key: string) {
  let entry = entries.get(key);
  if (!entry) {
    // Bound discovery/search history without evicting mounted or in-flight queries.
    if (entries.size >= 100) {
      for (const [url, row] of entries) {
        if (url.startsWith("/api/discover/") && !row.listeners.size && !row.pending) {
          entries.delete(url);
          break;
        }
      }
    }
    entry = { snapshot: empty, expires: 0, listeners: new Set() };
    entries.set(key, entry);
  }
  return entry;
}

export function getCached<T>(key: string): T | undefined {
  return entries.get(key)?.snapshot.data as T | undefined;
}

export function setCached<T>(key: string, data: T) {
  const entry = entryFor(key);
  entry.pending = undefined;
  entry.expires = key === "/api/skills" ? Infinity : key.startsWith("/api/discover/") ? Date.now() + feedTTL : 0;
  if (JSON.stringify(entry.snapshot.data) === JSON.stringify(data)) return;
  entry.snapshot = { ...entry.snapshot, data };
  entry.listeners.forEach(notify => notify());
}

export function invalidateCache(prefix: string) {
  for (const [key, entry] of entries) {
    if (!key.startsWith(prefix)) continue;
    entry.expires = 0;
    entry.pending = undefined;
    entry.snapshot = { data: entry.snapshot.data, revision: entry.snapshot.revision + 1 };
    entry.listeners.forEach(notify => notify());
  }
}

export function loadCached(key: string): Promise<void> {
  const entry = entryFor(key);
  if (entry.expires > Date.now()) return Promise.resolve();
  if (entry.pending) return entry.pending;
  const pending = request(key).then(data => {
    if (entry.pending === pending) setCached(key, data);
  }).finally(() => {
    if (entry.pending === pending) entry.pending = undefined;
  });
  entry.pending = pending;
  return pending;
}

export function useCachedQuery<T>(key: string, delay = 0) {
  const { locale } = useI18n();
  const subscribe = useCallback((notify: () => void) => {
    const entry = entryFor(key);
    entry.listeners.add(notify);
    return () => { entry.listeners.delete(notify); };
  }, [key]);
  const snapshot = useSyncExternalStore(subscribe, () => entries.get(key)?.snapshot ?? empty);
  const { revision } = snapshot;
  const [failure, setFailure] = useState<{ key: string; revision: number; message: string }>();
  useEffect(() => {
    let active = true;
    const sync = () => loadCached(key).catch(e => {
      if (active) setFailure({ key, revision, message: errorMessage(e) });
    });
    setFailure(undefined);
    const timer = delay ? window.setTimeout(sync, delay) : undefined;
    if (!delay) void sync();
    return () => { active = false; window.clearTimeout(timer); };
  }, [key, revision, delay]);
  const error = failure?.key === key && failure.revision === revision ? localizeError(failure.message, locale) : "";
  return { data: snapshot.data as T | undefined, error, retry: () => invalidateCache(key) };
}
