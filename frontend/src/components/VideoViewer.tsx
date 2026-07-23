import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { api } from '../lib/api';
import type { VideoAvailability } from '../lib/types';

interface ActiveVideo {
  id: number;
  url: string;
}

interface VideoViewerCtx {
  /** Register video ids so their availability gets fetched (batched, deduped). */
  request: (ids: number[]) => void;
  /** Availability map; components re-render as entries resolve. */
  map: Record<number, VideoAvailability>;
  /** Open the in-app player for a video (no-op if it isn't available). */
  open: (id: number) => void;
}

const noop = () => {};
const VideoViewerContext = createContext<VideoViewerCtx>({ request: noop, map: {}, open: noop });

/** Access the video viewer. Safe outside a provider (returns inert defaults). */
export function useVideoViewer(): VideoViewerCtx {
  return useContext(VideoViewerContext);
}

export function VideoViewerProvider({ children }: { children: ReactNode }) {
  const [map, setMap] = useState<Record<number, VideoAvailability>>({});
  const [active, setActive] = useState<ActiveVideo | null>(null);

  const mapRef = useRef(map);
  mapRef.current = map;
  const requested = useRef<Set<number>>(new Set()); // ids already fetched / in-flight
  const pending = useRef<Set<number>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const flush = useCallback(async () => {
    timer.current = null;
    const ids = Array.from(pending.current);
    pending.current.clear();
    if (!ids.length) return;
    try {
      const res = await api.post<{ items: Record<string, VideoAvailability> }>(
        '/videos/stream-urls',
        { video_ids: ids }
      );
      const items = res.data.items ?? {};
      setMap((m) => {
        const next = { ...m };
        for (const id of ids) {
          const it = items[String(id)];
          next[id] = it ?? { available: false, url: null };
        }
        return next;
      });
    } catch {
      // On failure, mark as unavailable so we simply don't offer "View".
      setMap((m) => {
        const next = { ...m };
        for (const id of ids) if (next[id] === undefined) next[id] = { available: false, url: null };
        return next;
      });
    }
  }, []);

  const request = useCallback(
    (ids: number[]) => {
      let added = false;
      for (const raw of ids) {
        const id = Number(raw);
        if (!Number.isFinite(id) || id <= 0) continue;
        if (requested.current.has(id)) continue;
        requested.current.add(id);
        pending.current.add(id);
        added = true;
      }
      if (added && timer.current == null) timer.current = setTimeout(flush, 60);
    },
    [flush]
  );

  const open = useCallback((id: number) => {
    const entry = mapRef.current[id];
    if (entry?.available && entry.url) setActive({ id, url: entry.url });
  }, []);

  return (
    <VideoViewerContext.Provider value={{ request, map, open }}>
      {children}
      {active && <VideoModal active={active} onClose={() => setActive(null)} />}
    </VideoViewerContext.Provider>
  );
}

function VideoModal({ active, onClose }: { active: ActiveVideo; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="video-overlay" onMouseDown={onClose}>
      <div className="video-card" onMouseDown={(e) => e.stopPropagation()}>
        <div className="video-card-head">
          <span className="video-card-title">Video #{active.id}</span>
          <button className="video-card-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>
        <video
          className="video-el"
          src={active.url}
          controls
          autoPlay
          playsInline
          preload="metadata"
        />
        <div className="video-card-foot">
          <a href={active.url} target="_blank" rel="noreferrer" className="faint">
            Open in new tab ↗
          </a>
        </div>
      </div>
    </div>
  );
}

/** Small inline "View" affordance shown when a video is playable. */
export function ViewVideoButton({
  id,
  variant = 'chip',
}: {
  id: number;
  variant?: 'chip' | 'inline';
}) {
  const { map, open } = useVideoViewer();
  if (!map[id]?.available) return null;
  return (
    <button
      type="button"
      className={variant === 'chip' ? 'view-video-chip' : 'view-video-inline'}
      onClick={() => open(id)}
      title={`Play video #${id}`}
    >
      <PlayIcon />
      View
    </button>
  );
}

export function PlayIcon() {
  return (
    <svg viewBox="0 0 24 24" width="1em" height="1em" fill="currentColor" aria-hidden="true">
      <path d="M8 5v14l11-7z" />
    </svg>
  );
}
