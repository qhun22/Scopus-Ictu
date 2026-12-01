import React, { useLayoutEffect, useState } from "react";
import { lockAppScroll } from "../../utils/appScroll";
import { NavLink } from "react-router-dom";
import { useAuth } from "../../contexts/AuthContext";
import { useFeedbackUnread } from "../../contexts/FeedbackUnreadContext";
import { useI18n } from "../../i18n";

interface SidebarProps {
  isCollapsed: boolean;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

interface NavItem {
  to: string;
  label: string;
  badge?: string;
  dot?: boolean;
  requiresAuth?: boolean;
  icon: (active: boolean) => React.ReactNode;
}

interface NavGroup {
  heading?: string;
  items: NavItem[];
}

// ─── Icon helpers ──────────────────────────────────────────────
const ic = (active: boolean, path: string) => (
  <svg
    className={`h-5 w-5 flex-shrink-0 ${active ? "text-[#3A5FC3]" : "text-slate-400"}`}
    fill="none"
    stroke="currentColor"
    viewBox="0 0 24 24"
  >
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d={path} />
  </svg>
);

const ICONS = {
  home: (a: boolean) => ic(a, "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6"),
  dashboard: (a: boolean) => ic(a, "M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z"),
  imports: (a: boolean) => ic(a, "M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M9 19l3 3m0 0l3-3m-3 3V10"),
  normalization: (a: boolean) => ic(a, "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"),
  normalizationAuthors: (a: boolean) => ic(a, "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"),
  normalizationAffiliations: (a: boolean) => ic(a, "M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4"),
  normalizationMatching: (a: boolean) => ic(a, "M8 7h12m0 0l-4-4m4 4l-4 4M16 17H4m0 0l4 4m-4-4l4-4"),
  lecturers: (a: boolean) => ic(a, "M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z"),
  publications: (a: boolean) => ic(a, "M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253"),
  reviews: (a: boolean) => ic(a, "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4"),
  reviewHistory: (a: boolean) => ic(a, "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"),
  auditLogs: (a: boolean) => ic(a, "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"),
  tasks: (a: boolean) => ic(a, "M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"),
  profile: (a: boolean) => ic(a, "M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"),
  myPublications: (a: boolean) => ic(a, "M5 5a2 2 0 012-2h10a2 2 0 012 2v16l-7-3.5L5 21V5z"),
  identity: (a: boolean) => ic(a, "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"),
  search: (a: boolean) => ic(a, "M21 21l-4.35-4.35M17 10a7 7 0 11-14 0 7 7 0 0114 0z"),
  guide: (a: boolean) => ic(a, "M8.228 9c.549-1.165 2.03-2 3.772-2 2.21 0 4 1.343 4 3 0 1.4-1.278 2.575-3.006 2.907-.542.104-.994.54-.994 1.093m0 3h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"),
  feedback: (a: boolean) => ic(a, "M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z"),
};


// ─── Group heading ──────────────────────────────────────────────
function GroupHeading({ label, collapsed }: { label: string; collapsed: boolean }) {
  if (collapsed) {
    return <div className="mx-3 my-2 border-t border-slate-100" />;
  }
  return (
    <div className="mx-3 mb-1 mt-4 first:mt-2">
      <p className="px-1 text-[10px] font-bold uppercase tracking-widest text-slate-400">
        {label}
      </p>
    </div>
  );
}

export default function Sidebar({ isCollapsed, isMobileOpen, onCloseMobile }: SidebarProps) {
  useLayoutEffect(() => {
    if (isMobileOpen) return lockAppScroll();
  }, [isMobileOpen]);
  const { user, isLoading } = useAuth();
  const { hasUnread: feedbackUnread } = useFeedbackUnread();
  const { t, locale } = useI18n();
  const [logoSrc, setLogoSrc] = useState("/assets/ictu.png");

  const role = user?.role?.toUpperCase() || "GUEST";

  // ── ADMIN nav groups ──────────────────────────────────────────
  // "Trang chủ" IS the Tổng quan/Dashboard page for ADMIN — there is no
  // separate generic home screen to duplicate it, so this first slot links
  // straight to /dashboard instead of the shared /home page other roles use.
  const adminGroups: NavGroup[] = [
    {
      items: [{ to: "/dashboard", label: t.nav.home, icon: ICONS.home }],
    },
    {
      heading: t.nav.groupWorkflow,
      items: [
        { to: "/imports",       label: t.nav.imports,       icon: ICONS.imports },
        { to: "/normalization/publications",  label: t.nav.normalizationPublications,  icon: ICONS.normalization },
        { to: "/normalization/authors",       label: t.nav.normalizationAuthors,       icon: ICONS.normalizationAuthors },
        { to: "/normalization/affiliations",  label: t.nav.normalizationAffiliations,  icon: ICONS.normalizationAffiliations },
        { to: "/normalization/matching",      label: t.nav.normalizationMatching,      icon: ICONS.normalizationMatching },
        { to: "/reviews",       label: t.nav.reviews,        icon: ICONS.reviews },
        { to: "/lecturers",     label: t.nav.lecturers,      icon: ICONS.lecturers },
        { to: "/review-history",label: t.nav.reviewHistory,  icon: ICONS.reviewHistory },
      ],
    },
    {
      heading: t.nav.groupLookup,
      items: [
        { to: "/publications",  label: t.nav.publications,   icon: ICONS.publications },
        { to: "/search",        label: t.nav.search,         icon: ICONS.search },
      ],
    },
    {
      heading: t.nav.groupHelp,
      items: [
        { to: "/feedback-reports", label: t.nav.feedback, dot: feedbackUnread, icon: ICONS.feedback },
        { to: "/guide", label: t.nav.guide, icon: ICONS.guide },
        { to: "/audit-logs", label: t.nav.auditLogs, icon: ICONS.auditLogs },
      ],
    },
  ];

  // ── REVIEWER nav groups ────────────────────────────────────────
  const reviewerGroups: NavGroup[] = [
    {
      items: [{ to: "/home", label: t.nav.home, icon: ICONS.home }],
    },
    {
      heading: t.nav.groupWorkflow,
      items: [
        { to: "/reviews",        label: t.nav.reviews,       icon: ICONS.reviews },
        { to: "/review-history", label: t.nav.reviewHistory, icon: ICONS.reviewHistory },
      ],
    },
    {
      heading: t.nav.groupLookup,
      items: [
        { to: "/publications", label: t.nav.publications, icon: ICONS.publications },
        { to: "/search",       label: t.nav.search,        icon: ICONS.search },
      ],
    },
    {
      heading: t.nav.groupHelp,
      items: [
        { to: "/feedback-reports", label: t.nav.feedback, dot: feedbackUnread, icon: ICONS.feedback },
        { to: "/guide", label: t.nav.guide, icon: ICONS.guide },
      ],
    },
  ];

  // ── LECTURER nav groups ────────────────────────────────────────
  const lecturerGroups: NavGroup[] = [
    {
      items: [{ to: "/", label: t.nav.home, icon: ICONS.home }],
    },
    {
      heading: t.nav.groupLookup,
      items: [
        { to: "/publications",     label: t.nav.publications,    icon: ICONS.publications },
        { to: "/search",           label: t.nav.search,          icon: ICONS.search },
      ],
    },
    {
      items: [
        { to: "/my-publications",  label: t.nav.myPublications,  icon: ICONS.myPublications, requiresAuth: true },
        { to: "/identity",         label: t.nav.identity,        icon: ICONS.identity, requiresAuth: true },
        { to: "/profile",          label: t.nav.profile,         icon: ICONS.profile, requiresAuth: true },
      ],
    },
    {
      heading: t.nav.groupHelp,
      items: [
        { to: "/report-issue", label: t.nav.feedback, dot: feedbackUnread, icon: ICONS.feedback, requiresAuth: true },
        { to: "/guide", label: t.nav.guide, icon: ICONS.guide },
      ],
    },
  ];

  // ── GUEST nav groups ───────────────────────────────────────────
  // Only the routes a signed-out visitor can actually use (CLAUDE.md: public
  // routes "/", "/search", "/publications", "/publications/:eid", "/guide").
  // Deliberately its own group, not a fallback shared with LECTURER — an
  // account-scoped item (My Publications, Identity, Profile, Report Issue)
  // must never even render disabled for a visitor who has no account to log
  // into for those pages.
  const guestGroups: NavGroup[] = [
    {
      items: [{ to: "/", label: t.nav.home, icon: ICONS.home }],
    },
    {
      heading: t.nav.groupLookup,
      items: [
        { to: "/publications", label: t.nav.publications, icon: ICONS.publications },
        { to: "/search",       label: t.nav.search,        icon: ICONS.search },
      ],
    },
    {
      heading: t.nav.groupHelp,
      items: [
        { to: "/guide", label: t.nav.guide, icon: ICONS.guide },
      ],
    },
  ];

  const groups =
    role === "ADMIN" ? adminGroups
      : role === "REVIEWER" ? reviewerGroups
      : role === "GUEST" ? guestGroups
      : lecturerGroups;

  // ── Render a single NavLink ────────────────────────────────────
  const renderLink = (item: NavItem, isMobile = false) => {
    if (item.requiresAuth && !user) {
      return (
        <button
          key={item.to}
          type="button"
          disabled
          title={`${item.label} - ${t.nav.loginRequired}`}
          className={`relative flex w-full cursor-not-allowed items-center gap-3 rounded-[5px] px-3.5 py-2.5 text-left text-sm font-semibold text-slate-600 opacity-50 ${
            isCollapsed && !isMobile ? "justify-center px-2" : ""
          }`}
        >
          <span className="relative inline-flex flex-shrink-0">{item.icon(false)}</span>
          {(!isCollapsed || isMobile) && (
            <span className="flex-1 truncate">{item.label}</span>
          )}
        </button>
      );
    }

    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.to === "/home"}
        onClick={isMobile ? onCloseMobile : undefined}
        title={isCollapsed && !isMobile ? item.label : undefined}
        className={({ isActive }) =>
          `group relative flex items-center gap-3 rounded-[5px] px-3.5 py-2.5 text-sm font-semibold transition-all ${
            isActive
              ? "bg-[#3A5FC3]/10 text-[#3A5FC3] shadow-xs"
              : "text-slate-600 hover:bg-slate-100/80 hover:text-slate-900"
          } ${isCollapsed && !isMobile ? "justify-center px-2" : ""}`
        }
      >
        {({ isActive }) => (
          <>
            {isActive && (
              <span className="absolute left-0 top-2 bottom-2 w-1 rounded-r bg-[#3A5FC3]" />
            )}
            <span className="relative inline-flex flex-shrink-0">
              {item.icon(isActive)}
              {item.dot && (
                <span
                  className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-red-500 ring-2 ring-white"
                  aria-label="Có cập nhật mới"
                />
              )}
            </span>
            {(!isCollapsed || isMobile) && (
              <span className="flex-1 truncate">{item.label}</span>
            )}
            {item.dot && (!isCollapsed || isMobile) && (
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-red-500" aria-hidden="true" />
            )}
          </>
        )}
      </NavLink>
    );
  };

  // ── Render all groups ─────────────────────────────────────────
  // The initial session check hasn't resolved yet (`AuthContext.tsx` starts
  // both `user` and `isLoading` from scratch on every load) — `role` reads
  // as GUEST whether or not a real session is about to come back, so a
  // signed-in Lecturer/Reviewer/Admin reloading a public route (the Guest
  // routes are not behind ProtectedRoute) would otherwise see the Guest-only
  // menu flash before snapping to their real one. Show neither menu yet.
  const renderGroups = (isMobile = false) => {
    if (isLoading) {
      return (
        <nav className="flex-1 overflow-y-auto px-3 py-2" aria-hidden="true">
          <div className="space-y-0.5">
            {[0, 1, 2, 3].map((i) => (
              <div
                key={i}
                className={`flex h-10 animate-pulse items-center gap-3 rounded-[5px] px-3.5 ${
                  isCollapsed && !isMobile ? "justify-center px-2" : ""
                }`}
              >
                <span className="h-5 w-5 shrink-0 rounded bg-slate-100" />
                {(!isCollapsed || isMobile) && <span className="h-3 w-24 rounded bg-slate-100" />}
              </div>
            ))}
          </div>
        </nav>
      );
    }
    return (
    <nav className="flex-1 overflow-y-auto py-2 [&::-webkit-scrollbar]:hidden [-ms-overflow-style:none] [scrollbar-width:none]">
      {groups.map((group, gi) => (
        <div key={gi}>
          {group.heading && (
            <GroupHeading label={group.heading} collapsed={isCollapsed && !isMobile} />
          )}
          <div className="space-y-0.5 px-3">
            {group.items.map((item) => renderLink(item, isMobile))}
          </div>
        </div>
      ))}
    </nav>
    );
  };

  return (
    <>
      {/* ── Desktop / Tablet sidebar ─────────────────────────────── */}
      <aside
        className={`fixed top-0 bottom-0 left-0 z-40 hidden flex-col border-r border-slate-200/80 bg-white transition-all duration-200 ease-out md:flex ${
          isCollapsed ? "w-20" : "w-52"
        }`}
      >
        {/* Brand */}
        <div className="flex h-16 items-center border-b border-slate-200/80 px-4">
          <div className="flex items-center gap-3 overflow-hidden">
            <img
              src={logoSrc}
              alt="Logo ICTU"
              onError={() => {
                if (logoSrc === "/assets/ictu.png") setLogoSrc("/logoictu.png");
              }}
              className="h-9 w-9 flex-shrink-0 object-contain"
            />
            {!isCollapsed && (
              <div className="flex flex-col truncate">
                <span className="text-[17px] font-bold leading-none tracking-normal text-[#3A5FC3] uppercase">
                  SCOPUS ICTU
                </span>
                <span className="mt-1 text-[12px] font-medium leading-none text-slate-400 truncate">
                  {locale === "en" ? "Scopus Portal" : "Cổng thông tin Scopus"}
                </span>
              </div>
            )}
          </div>
        </div>

        {/* Nav groups */}
        <div className="flex flex-1 flex-col overflow-hidden">
          {renderGroups(false)}
        </div>

        {/* Footer */}
        <div className="border-t border-slate-200/80 px-3 py-3">
          <div
            className={`flex items-center text-xs text-slate-500 ${
              isCollapsed ? "justify-center" : "justify-between"
            }`}
          >
            {!isCollapsed && <span className="font-semibold text-slate-600">{t.nav.version}</span>}
            <span className="text-[11px] font-bold text-slate-700">
              M4
            </span>
          </div>
        </div>
      </aside>

      {/* ── Mobile drawer ────────────────────────────────────────── */}
      {isMobileOpen && (
        <div className="fixed inset-0 z-50 md:hidden">
          <div
            onClick={onCloseMobile}
            className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs transition-opacity animate-in fade-in duration-200"
            aria-hidden="true"
          />
          <div className="fixed inset-y-0 left-0 flex w-72 flex-col bg-white shadow-2xl transition-transform animate-in slide-in-from-left duration-200">
            {/* Drawer header */}
            <div className="flex h-16 items-center justify-between border-b border-slate-200/80 px-4">
              <div className="flex items-center gap-3">
                <img src={logoSrc} alt="Logo ICTU" className="h-9 w-9 object-contain" />
                <div className="flex flex-col">
                  <span className="text-[17px] font-bold leading-none tracking-normal text-[#3A5FC3] uppercase">
                    SCOPUS ICTU
                  </span>
                  <span className="mt-1 text-[12px] font-medium leading-none text-slate-400">
                    {locale === "en" ? "Scopus Portal" : "Cổng thông tin Scopus"}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={onCloseMobile}
                className="flex h-8 w-8 items-center justify-center rounded-[5px] text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none"
                aria-label="Đóng menu"
              >
                <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            {/* Mobile nav groups */}
            <div className="flex flex-1 flex-col overflow-hidden">
              {renderGroups(true)}
            </div>

            <div className="border-t border-slate-200/80 px-4 py-3">
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span className="font-semibold text-slate-600">Hệ thống Scopus ICTU</span>
                <span className="text-[11px] font-bold text-slate-700">
                  M4
                </span>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
