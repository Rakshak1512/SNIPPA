import { useEffect, useState } from 'react';

const listeners = new Set();
let sharedNow = Date.now();
let sharedTimer = null;

function subscribe(cb) {
  listeners.add(cb);
  if (!sharedTimer && typeof window !== 'undefined') {
    sharedNow = Date.now();
    sharedTimer = setInterval(() => {
      sharedNow = Date.now();
      listeners.forEach((fn) => fn(sharedNow));
    }, 1000);
  }
  return () => {
    listeners.delete(cb);
    if (listeners.size === 0 && sharedTimer) {
      clearInterval(sharedTimer);
      sharedTimer = null;
    }
  };
}

export function useNowTick(intervalMs = 1000) {
  const [nowMs, setNowMs] = useState(() => sharedNow || Date.now());

  useEffect(() => {
    if (!intervalMs || intervalMs <= 0) return undefined;
    if (intervalMs === 1000) {
      setNowMs(Date.now());
      return subscribe(setNowMs);
    }
    const id = setInterval(() => setNowMs(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);

  return nowMs;
}
