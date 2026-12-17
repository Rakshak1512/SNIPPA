import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, getClientId, getWebSocketUrl, setPadToken } from '../utils/api.js';

const TYPING_DEBOUNCE_MS = 140;
const TYPING_MAX_WAIT_MS = 280;

export function usePadSync(slug, online, onRemoteFilesChanged) {
  const [pad, setPad] = useState(null);
  const [content, setContent] = useState('');
  const [version, setVersion] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expired, setExpired] = useState(false);
  const [saveStatus, setSaveStatus] = useState('idle'); // 'idle' | 'saving' | 'saved' | 'dirty' | 'conflict' | 'error'
  const [conflict, setConflict] = useState(null);
  const [wsConnected, setWsConnected] = useState(false);

  const clientId = useRef(getClientId());
  const contentRef = useRef('');
  const versionRef = useRef(1);
  const isDirtyRef = useRef(false);
  const debounceTimerRef = useRef(null);
  const maxWaitTimerRef = useRef(null);
  const inFlightRef = useRef(false);
  const onRemoteFilesRef = useRef(onRemoteFilesChanged);

  useEffect(() => {
    onRemoteFilesRef.current = onRemoteFilesChanged;
  }, [onRemoteFilesChanged]);

  const clearSaveTimers = () => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    if (maxWaitTimerRef.current) {
      clearTimeout(maxWaitTimerRef.current);
      maxWaitTimerRef.current = null;
    }
  };

  const loadPad = useCallback(async () => {
    setLoading(true);
    setError(null);
    setExpired(false);
    try {
      const data = await api.getPad(slug);
      setPad(data);
      if (data.unlocked) {
        const nextContent = data.content ?? '';
        const nextVersion = data.version ?? 1;
        setContent(nextContent);
        setVersion(nextVersion);
        contentRef.current = nextContent;
        versionRef.current = nextVersion;
        isDirtyRef.current = false;
        setConflict(null);
        setSaveStatus('saved');
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) {
        setExpired(true);
      } else {
        setError(err.message || 'Could not load pad.');
      }
    } finally {
      setLoading(false);
    }
  }, [slug]);

  useEffect(() => {
    loadPad();
    return () => clearSaveTimers();
  }, [loadPad]);

  const flushSave = useCallback(
    async ({ force = false, overrideContent = null } = {}) => {
      clearSaveTimers();
      if (!pad?.unlocked) return;
      if (!online) {
        setSaveStatus('dirty');
        return;
      }
      if (inFlightRef.current && !force) return;

      const textToSave = overrideContent !== null ? overrideContent : contentRef.current;
      const expectedVersion = versionRef.current;

      inFlightRef.current = true;
      setSaveStatus('saving');

      try {
        const updated = await api.updatePadText(slug, {
          content: textToSave,
          expected_version: expectedVersion,
          force,
        });
        versionRef.current = updated.version;
        setVersion(updated.version);
        setPad((prev) => (prev ? { ...prev, updated_at: updated.updated_at } : prev));
        setConflict(null);

        if (contentRef.current === textToSave) {
          isDirtyRef.current = false;
          setSaveStatus('saved');
        } else {
          // User continued typing while request was in flight
          isDirtyRef.current = true;
          setSaveStatus('dirty');
          debounceTimerRef.current = setTimeout(() => flushSave(), TYPING_DEBOUNCE_MS);
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 409 && err.detail) {
          setSaveStatus('conflict');
          setConflict({
            latestContent: err.detail.latest_content ?? '',
            latestVersion: err.detail.latest_version ?? versionRef.current,
            updatedAt: err.detail.updated_at,
          });
        } else if (err instanceof ApiError && err.status === 401) {
          setPadToken(slug, '');
          loadPad();
        } else if (err instanceof ApiError && err.status === 410) {
          setExpired(true);
        } else {
          setSaveStatus('error');
        }
      } finally {
        inFlightRef.current = false;
      }
    },
    [pad?.unlocked, online, slug, loadPad]
  );

  const handleTextChange = useCallback(
    (nextText) => {
      setContent(nextText);
      contentRef.current = nextText;
      isDirtyRef.current = true;
      setSaveStatus('dirty');

      if (debounceTimerRef.current) clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = setTimeout(() => {
        flushSave();
      }, TYPING_DEBOUNCE_MS);

      if (!maxWaitTimerRef.current) {
        maxWaitTimerRef.current = setTimeout(() => {
          flushSave();
        }, TYPING_MAX_WAIT_MS);
      }
    },
    [flushSave]
  );

  useEffect(() => {
    if (online && isDirtyRef.current && pad?.unlocked && !conflict) {
      flushSave();
    }
  }, [online, pad?.unlocked, conflict, flushSave]);

  const applyRemoteUpdate = useCallback((remoteContent, remoteVersion, remoteUpdatedAt) => {
    if (remoteVersion <= versionRef.current) return;
    if (!isDirtyRef.current) {
      contentRef.current = remoteContent;
      versionRef.current = remoteVersion;
      setContent(remoteContent);
      setVersion(remoteVersion);
      setSaveStatus('saved');
      setPad((prev) => (prev ? { ...prev, updated_at: remoteUpdatedAt || prev.updated_at } : prev));
    } else if (remoteContent !== contentRef.current) {
      setSaveStatus('conflict');
      setConflict({
        latestContent: remoteContent,
        latestVersion: remoteVersion,
        updatedAt: remoteUpdatedAt,
      });
    } else {
      versionRef.current = remoteVersion;
      setVersion(remoteVersion);
      isDirtyRef.current = false;
      setSaveStatus('saved');
    }
  }, []);

  // Real-time WebSocket sync with fast reconnect and polling fallback
  useEffect(() => {
    if (!pad?.unlocked || !online || expired) {
      setWsConnected(false);
      return undefined;
    }

    let ws = null;
    let closed = false;
    let reconnectTimer = null;
    let pingTimer = null;
    let pollTimer = null;
    let socketOpen = false;
    let everOpened = false;
    let wsFailures = 0;
    let lastObservedUsedBytes = pad?.used_bytes ?? 0;
    let lastObservedFileCount = pad?.file_count ?? 0;

    const connect = () => {
      if (closed) return;
      try {
        ws = new WebSocket(getWebSocketUrl(slug));
      } catch {
        socketOpen = false;
        setWsConnected(false);
        return;
      }

      ws.onopen = () => {
        socketOpen = true;
        everOpened = true;
        wsFailures = 0;
        setWsConnected(true);
        pingTimer = setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) ws.send('ping');
        }, 20000);
      };

      ws.onmessage = (evt) => {
        if (evt.data === 'pong') return;
        try {
          const msg = JSON.parse(evt.data);
          if (msg.client_id && msg.client_id === clientId.current) return;
          if (msg.type === 'pad_updated') {
            applyRemoteUpdate(msg.content ?? '', msg.version, msg.updated_at);
          } else if (msg.type === 'file_added' || msg.type === 'file_deleted') {
            onRemoteFilesRef.current?.();
          } else if (msg.type === 'pad_locked') {
            setPadToken(slug, '');
            loadPad();
          } else if (msg.type === 'pad_unlocked_open') {
            loadPad();
          }
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onclose = () => {
        socketOpen = false;
        setWsConnected(false);
        if (pingTimer) clearInterval(pingTimer);
        wsFailures += 1;
        // Stop endless WebSocket retries on serverless backends where WS isn't supported
        if (!closed && (everOpened || wsFailures < 2)) {
          const delay = wsFailures <= 2 ? 1500 : wsFailures <= 5 ? 6000 : 20000;
          reconnectTimer = setTimeout(connect, delay);
        }
      };
    };

    connect();

    pollTimer = setInterval(async () => {
      if (document.visibilityState !== 'visible' || socketOpen) return;
      try {
        const latest = await api.getPad(slug);
        if (!latest.unlocked) {
          setPad(latest);
          return;
        }
        applyRemoteUpdate(latest.content ?? '', latest.version ?? 1, latest.updated_at);
        if (
          latest.used_bytes !== lastObservedUsedBytes ||
          latest.file_count !== lastObservedFileCount
        ) {
          lastObservedUsedBytes = latest.used_bytes;
          lastObservedFileCount = latest.file_count;
          onRemoteFilesRef.current?.();
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 410) {
          setExpired(true);
        }
      }
    }, 3000);

    return () => {
      closed = true;
      socketOpen = false;
      setWsConnected(false);
      if (pingTimer) clearInterval(pingTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (pollTimer) clearInterval(pollTimer);
      if (ws && ws.readyState < WebSocket.CLOSING) ws.close();
    };
  }, [pad?.unlocked, online, expired, slug, applyRemoteUpdate, loadPad]);

  const resolveUseRemote = useCallback(() => {
    if (!conflict) return;
    contentRef.current = conflict.latestContent;
    versionRef.current = conflict.latestVersion;
    isDirtyRef.current = false;
    setContent(conflict.latestContent);
    setVersion(conflict.latestVersion);
    setConflict(null);
    setSaveStatus('saved');
  }, [conflict]);

  const resolveKeepMine = useCallback(() => {
    if (!conflict) return;
    versionRef.current = conflict.latestVersion;
    setVersion(conflict.latestVersion);
    setConflict(null);
    flushSave({ force: true });
  }, [conflict, flushSave]);

  const resolveMergeBoth = useCallback(() => {
    if (!conflict) return;
    const merged = `${conflict.latestContent}\n\n--- Your unsaved edits ---\n${contentRef.current}`.trim();
    contentRef.current = merged;
    versionRef.current = conflict.latestVersion;
    setContent(merged);
    setVersion(conflict.latestVersion);
    setConflict(null);
    flushSave({ force: true, overrideContent: merged });
  }, [conflict, flushSave]);

  return {
    pad,
    setPad,
    content,
    version,
    loading,
    error,
    expired,
    saveStatus,
    conflict,
    wsConnected,
    loadPad,
    handleTextChange,
    flushSave,
    resolveUseRemote,
    resolveKeepMine,
    resolveMergeBoth,
  };
}
