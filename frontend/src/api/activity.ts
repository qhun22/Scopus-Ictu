import { useSyncExternalStore } from "react";

/**
 * Real network activity of the API client (no timers, no simulated progress).
 * A "batch" starts when the first request begins after an idle period and ends
 * when the last in-flight request settles; progress = settled / started.
 */
export interface NetworkActivity {
  inflight: number;
  started: number;
  settled: number;
}

let snapshot: NetworkActivity = { inflight: 0, started: 0, settled: 0 };
const listeners = new Set<() => void>();

function publish(next: NetworkActivity) {
  snapshot = next;
  listeners.forEach((listener) => listener());
}

export function trackRequest<T>(promise: Promise<T>): Promise<T> {
  const base = snapshot.inflight === 0 ? { started: 0, settled: 0 } : snapshot;
  publish({ inflight: snapshot.inflight + 1, started: base.started + 1, settled: base.settled });
  return promise.finally(() => {
    publish({ inflight: snapshot.inflight - 1, started: snapshot.started, settled: snapshot.settled + 1 });
  });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useNetworkActivity(): NetworkActivity {
  return useSyncExternalStore(subscribe, () => snapshot, () => snapshot);
}
