import { useEffect, useRef, useState } from "react";
import { useNetworkActivity } from "../api/activity";
import { useAuth } from "../contexts/AuthContext";
import { useI18n } from "../i18n";

/** Wait this long before showing the top bar, so instant responses do not flash it. */
const SHOW_DELAY_MS = 150;
/** Keep the completed (100%) bar briefly so the end of the load is visible. */
const HIDE_AFTER_MS = 250;

interface PageLoadingBarProps {
  /** Full-page overlay while the base data (the session check) is loading. */
  showOverlay?: boolean;
  /** Leave room for the signed-in sidebar; the public layout has none. */
  offsetSidebar?: boolean;
}

/**
 * Loading indicators driven only by real API traffic:
 * - top bar: visible while requests are in flight, width = settled / started;
 * - overlay: only while the session check (base data) is still running.
 * Each content box shows its own loading state for its own data.
 */
export default function PageLoadingBar({ showOverlay = true, offsetSidebar = true }: PageLoadingBarProps) {
  const { inflight, started, settled } = useNetworkActivity();
  const { isLoading: sessionLoading } = useAuth();
  const { t } = useI18n();

  const progress = started > 0 ? Math.round(10 + (85 * settled) / started) : 10;
  const [barVisible, setBarVisible] = useState(false);
  const [barDone, setBarDone] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    window.clearTimeout(timer.current);
    if (inflight > 0) {
      setBarDone(false);
      timer.current = window.setTimeout(() => setBarVisible(true), barVisible ? 0 : SHOW_DELAY_MS);
    } else if (barVisible) {
      setBarDone(true);
      timer.current = window.setTimeout(() => {
        setBarVisible(false);
        setBarDone(false);
      }, HIDE_AFTER_MS);
    }
    return () => window.clearTimeout(timer.current);
  }, [inflight, barVisible]);

  const barWidth = barDone ? 100 : progress;

  return (
    <>
      {barVisible && (
        <div
          aria-hidden="true"
          data-testid="network-progress"
          className="pointer-events-none fixed inset-x-0 top-0 z-[100] h-[3px] bg-[#3A5FC3]/10"
        >
          <div
            className="h-full bg-[#3A5FC3] transition-[width] duration-200 ease-out"
            style={{ width: `${barWidth}%` }}
          />
        </div>
      )}

      {showOverlay && sessionLoading && (
        <div
          aria-label={t.common.loading}
          aria-live="polite"
          aria-busy="true"
          data-testid="first-visit-loading"
          className={`pointer-events-none fixed inset-x-0 top-16 bottom-0 z-30 flex items-center justify-center bg-[#f4f6fb]/80 px-4 backdrop-blur-[1px] ${
            offsetSidebar ? "md:left-[var(--app-sidebar-w)]" : ""
          }`}
        >
          <div className="w-full max-w-sm text-center">
            <div className="mx-auto h-10 w-10 animate-spin rounded-full border-4 border-slate-200 border-t-[#3A5FC3]" />
            <p className="mt-4 text-sm font-semibold text-slate-700">{t.common.loading}</p>
          </div>
        </div>
      )}
    </>
  );
}
