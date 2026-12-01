import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getAppScrollTop, scrollAppTo } from "../../utils/appScroll";
import { useI18n } from "../../i18n";

const SHOW_AFTER_PX = 320;

/**
 * Follow document scrolling on mobile/tablet and the main scroller on desktop.
 *
 * Shared across every page via `AppLayout` — stacks just above the chatbot
 * bubble (`ChatWidget.tsx`, fixed at `bottom-6 right-6`, 44px tall) instead
 * of overlapping it.
 */
export default function ScrollToTopButton() {
  const { t } = useI18n();
  const { pathname } = useLocation();
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = document.querySelector<HTMLElement>("[data-app-scroll]");
    const onScroll = () => setVisible(getAppScrollTop() > SHOW_AFTER_PX);
    onScroll();
    el?.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      el?.removeEventListener("scroll", onScroll);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [pathname]);

  if (!visible) return null;

  return (
    <button
      type="button"
      onClick={() => scrollAppTo(0, "smooth")}
      className="fixed bottom-20 right-6 z-50 flex h-11 w-11 items-center justify-center rounded-full bg-brand text-white shadow-lg transition-all duration-150 hover:scale-105 hover:bg-brand-hover focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 cursor-pointer animate-in fade-in zoom-in-95"
      aria-label={t.common.backToTop}
      title={t.common.backToTop}
    >
      <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 15l7-7 7 7" />
      </svg>
    </button>
  );
}
