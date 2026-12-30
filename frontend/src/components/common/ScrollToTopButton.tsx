import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getAppScrollTop, scrollAppTo } from "../../utils/appScroll";
import { useI18n } from "../../i18n";

const SHOW_AFTER_PX = 320;

const floatingButton =
  "fixed right-[26px] z-50 flex h-11 w-11 items-center justify-center rounded-full border border-slate-200 bg-white/95 text-slate-600 shadow-md backdrop-blur transition-all duration-150 hover:scale-105 hover:border-brand/40 hover:text-brand focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 cursor-pointer animate-in fade-in zoom-in-95";

/**
 * Floating "back" and "back to top" buttons, shown once the reader has scrolled down.
 * Follows document scrolling on mobile/tablet and the main scroller on desktop.
 *
 * Shared across every page via `AppLayout` — stacks above the chatbot bubble
 * (`ChatWidget.tsx`, fixed at `bottom-6 right-6`, 48px tall) instead of overlapping it.
 * "Back" only appears on a publication detail page; opened directly, it returns to the list.
 */
export default function ScrollToTopButton() {
  const { t } = useI18n();
  const location = useLocation();
  const navigate = useNavigate();
  const [visible, setVisible] = useState(false);
  const { pathname } = location;
  // "Back" belongs to the publication detail page only (it has no other way back).
  const onDetailPage = /^\/publications\/[^/]+$/.test(pathname);
  const goBack = () => (location.key !== "default" ? navigate(-1) : navigate("/"));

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
    <>
      {onDetailPage && (
        <button
          type="button"
          onClick={goBack}
          className={`${floatingButton} bottom-[136px]`}
          aria-label={t.common.goBack}
          title={t.common.goBack}
          data-testid="floating-back"
        >
          <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 19l-7-7 7-7" />
          </svg>
        </button>
      )}
      <button
        type="button"
        onClick={() => scrollAppTo(0, "smooth")}
        className={`${floatingButton} bottom-20`}
        aria-label={t.common.backToTop}
        title={t.common.backToTop}
      >
        <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 15l7-7 7 7" />
        </svg>
      </button>
    </>
  );
}
