import { useSyncExternalStore } from "react";

import type { BootstrapData } from "../types/api";

/**
 * The latest answer from GET /bootstrap, shared by the sign-in gate (which
 * asks for it) and the chat list, library and account menu (which show it).
 *
 * Asking once for everything, instead of each part of the page asking on
 * its own, means a server that has gone to sleep is woken once, not five
 * times over in parallel.
 */
export interface StartupSnapshot {
  data: BootstrapData | null;
  /** When data arrived (ms since epoch); 0 before the first answer. */
  receivedAt: number;
  /** Whether the server answered the last time it was asked. */
  reachable: boolean;
}

let snapshot: StartupSnapshot = { data: null, receivedAt: 0, reachable: true };
const listeners = new Set<() => void>();

function emit(next: StartupSnapshot) {
  snapshot = next;
  for (const listener of listeners) listener();
}

export function publishStartup(data: BootstrapData) {
  emit({ data, receivedAt: Date.now(), reachable: true });
}

export function publishUnreachable() {
  emit({ ...snapshot, reachable: false });
}

export function clearStartup() {
  emit({ data: null, receivedAt: 0, reachable: true });
}

export function readStartup(): StartupSnapshot {
  return snapshot;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useStartup(): StartupSnapshot {
  return useSyncExternalStore(subscribe, readStartup, readStartup);
}
