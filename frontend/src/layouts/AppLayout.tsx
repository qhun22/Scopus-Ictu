import { Suspense, useEffect, useLayoutEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import Header from "../components/common/Header";
import PublicHeader from "../components/common/PublicHeader";
import Sidebar from "../components/common/Sidebar";
import ScrollToTopButton from "../components/common/ScrollToTopButton";
import PageLoadingBar from "../components/PageLoadingBar";
import { useAuth } from "../contexts/AuthContext";
import { scrollAppTo } from "../utils/appScroll";

export default function AppLayout() {
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const location = useLocation();
  const { user } = useAuth();
  // Visitors who are not signed in get the full-width public portal (no sidebar).
  // Presentation only: protected routes and APIs keep their own authorization.
  const isPublic = !user;

  // Reset scroll position of the content area on every pathname change
  // (useLayoutEffect runs synchronously before paint, so the new route
  // never flashes at the old scroll offset). Deliberately keyed on
  // pathname only — changing just `?tab=`/search params must not
  // reset scroll, since that would jump the user while switching tabs.
  useLayoutEffect(() => {
    setIsMobileMenuOpen(false);
    scrollAppTo(0);
  }, [location.pathname]);

  useEffect(() => {
    const previous = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    return () => { window.history.scrollRestoration = previous; };
  }, []);

  // Exposes the current (desktop) sidebar width as a CSS var on <body> so
  // content-area overlays (modal backdrops, loading overlays) rendered via
  // a portal to document.body can size themselves to the content region
  // only — below the header, right of the sidebar — instead of the full
  // viewport, without prop-drilling this state through every page.
  useEffect(() => {
    document.body.style.setProperty("--app-sidebar-w", isSidebarCollapsed ? "5rem" : "13rem");
  }, [isSidebarCollapsed]);

  if (isPublic) {
    // Header, content and footer share ONE scroll container so their left and
    // right edges line up exactly (the scrollbar never sits beside the header only).
    return (
      <div className="app-shell app-viewport flex flex-col overflow-x-hidden bg-[#f4f6fb] text-slate-800 antialiased font-['Saira',Arial,sans-serif]">
        <main
          data-app-scroll
          className="app-main-scroll relative flex min-h-0 w-full min-w-0 flex-1 flex-col overflow-y-auto overflow-x-hidden"
        >
          <PublicHeader />
          <PageLoadingBar offsetSidebar={false} />
          <div key={location.pathname} className="page-fade-in mx-auto w-full flex-1 px-3.5 py-3.5 sm:p-5 lg:px-8 lg:py-6 2xl:px-12">
            <Suspense fallback={<div className="p-6 text-sm text-slate-500" />}>
              <Outlet />
            </Suspense>
          </div>
          <footer className="border-t border-slate-200/80 bg-white">
            <div className="mx-auto w-full px-3.5 py-4 text-center text-xs text-slate-500 sm:px-5 lg:px-8 2xl:px-12">
              Copyright © {new Date().getFullYear()}{" "}
              <a
                href="https://www.ictu.edu.vn/"
                target="_blank"
                rel="noopener noreferrer"
                className="font-semibold text-brand hover:underline"
              >
                ICTU
              </a>
            </div>
          </footer>
        </main>
        <ScrollToTopButton />
      </div>
    );
  }

  return (
    <div className="app-shell app-viewport overflow-x-hidden bg-[#f4f6fb] text-slate-800 antialiased font-['Saira',Arial,sans-serif]">
      {/* Role-aware Sidebar */}
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileMenuOpen}
        onCloseMobile={() => setIsMobileMenuOpen(false)}
      />

      {/* Main Content Area */}
      <div
        className={`app-viewport flex min-w-0 min-h-0 flex-1 flex-col transition-[padding-left] duration-200 ease-out ${
          isSidebarCollapsed ? "md:pl-20" : "md:pl-52"
        }`}
      >
        {/* Top Header */}
        <Header
          onToggleMobileMenu={() => setIsMobileMenuOpen((prev) => !prev)}
          isSidebarCollapsed={isSidebarCollapsed}
          onToggleSidebarCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
        />

        {/* Dynamic Page Content */}
        <main
          data-app-scroll
          className={`app-main-scroll relative flex-1 min-h-0 min-w-0 w-full overflow-y-auto overflow-x-hidden p-3.5 sm:p-5 lg:p-6 ${
            location.pathname === "/normalization/publications" ? "app-main-publications" : ""
          }`}
        >
          <PageLoadingBar />
          <div key={location.pathname} className="page-fade-in w-full">
            <Suspense fallback={<div className="p-6 text-sm text-slate-500" />}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>

      <ScrollToTopButton />
    </div>
  );
}
