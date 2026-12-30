import { lazy } from "react";
import { Navigate, Route, Routes, useMatch } from "react-router-dom";

import { AuthProvider } from "./contexts/AuthContext";
import { NotificationProvider } from "./contexts/NotificationContext";
import { FeedbackUnreadProvider } from "./contexts/FeedbackUnreadContext";
import { ToastProvider } from "./contexts/ToastContext";
import { PageVisitProvider } from "./contexts/PageVisitContext";
import { I18nProvider } from "./i18n";
import ProtectedRoute from "./components/ProtectedRoute";
import RoleRoute from "./components/auth/RoleRoute";
import AppLayout from "./layouts/AppLayout";
import LoginPage from "./pages/Login";
import HomePage from "./pages/Home";
import ChatWidget from "./components/chat/ChatWidget";
import NotFoundPage from "./pages/NotFound";
const DashboardPage = lazy(() => import("./pages/Dashboard"));
const LecturersPage = lazy(() => import("./pages/Lecturers"));
const ImportsPage = lazy(() => import("./pages/Imports"));
const NormalizationPage = lazy(() => import("./pages/Normalization"));
const PublicationsPage = lazy(() => import("./pages/Publications"));
const PublicationDetailPage = lazy(() => import("./pages/Publications/Detail"));
const ApprovalQueuePage = lazy(() => import("./pages/ApprovalQueue"));
const AuditLogsPage = lazy(() => import("./pages/AuditLogs"));
const ReviewHistoryPage = lazy(() => import("./pages/ReviewHistory"));
const ProfilePage = lazy(() => import("./pages/Profile"));
const IdentityPage = lazy(() => import("./pages/Identity"));
const MyPublicationsPage = lazy(() => import("./pages/MyPublications"));
const SearchPage = lazy(() => import("./pages/Search"));
const GuidePage = lazy(() => import("./pages/Guide"));
const ReportIssuePage = lazy(() => import("./pages/ReportIssue"));
const FeedbackReportsPage = lazy(() => import("./pages/FeedbackReports"));

export default function App() {
  const isLoginPage = useMatch("/login");

  return (
    <I18nProvider>
      <ToastProvider>
        <AuthProvider>
          <NotificationProvider>
          <FeedbackUnreadProvider>
            <PageVisitProvider>
            <>
            <Routes>
          {/* Public Routes */}
          <Route path="/login" element={<LoginPage />} />
          <Route element={<AppLayout />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/home" element={<HomePage />} />
            <Route path="/publications" element={<PublicationsPage />} />
            <Route path="/publications/:eid" element={<PublicationDetailPage />} />
          </Route>

          {/* Authenticated Application Shell */}
          <Route element={<ProtectedRoute />}>
            <Route element={<AppLayout />}>
              {/* Any logged-in role (author lookup and the guide are not offered to visitors) */}
              <Route path="/search" element={<SearchPage />} />
              <Route path="/guide" element={<GuidePage />} />
              <Route path="/report-issue" element={<ReportIssuePage />} />

              {/* Lecturer Routes */}
              <Route element={<RoleRoute allowedRoles={["LECTURER"]} />}>
                <Route
                  path="/profile"
                  element={<ProfilePage />}
                />
                <Route
                  path="/my-publications"
                  element={<MyPublicationsPage />}
                />
                <Route
                  path="/identity"
                  element={<IdentityPage />}
                />
              </Route>

              {/* Reviewer Routes */}
              <Route element={<RoleRoute allowedRoles={["REVIEWER", "ADMIN"]} />}>
                <Route path="/reviews" element={<ApprovalQueuePage />} />
                <Route
                  path="/review-history"
                  element={<ReviewHistoryPage />}
                />
                <Route path="/feedback-reports" element={<FeedbackReportsPage />} />
              </Route>

              {/* Admin Routes */}
              <Route element={<RoleRoute allowedRoles={["ADMIN"]} />}>
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/imports" element={<ImportsPage />} />
                <Route path="/normalization" element={<Navigate to="/normalization/publications" replace />} />
                <Route path="/normalization/:tab" element={<NormalizationPage />} />
                <Route path="/lecturers" element={<LecturersPage />} />
                <Route path="/audit-logs" element={<AuditLogsPage />} />
                {/* Trang tác vụ chưa phát triển: ẩn khỏi menu, link cũ chuyển về Dashboard. */}
              </Route>
            </Route>
          </Route>

          {/* Catch-all route: any unmatched path (logged in or not) gets a
              proper 404 page instead of a silent redirect. */}
          <Route element={<AppLayout />}>
            <Route path="*" element={<NotFoundPage />} />
          </Route>
            </Routes>
            {!isLoginPage && <ChatWidget />}
            </>
            </PageVisitProvider>
          </FeedbackUnreadProvider>
          </NotificationProvider>
        </AuthProvider>
      </ToastProvider>
    </I18nProvider>
  );
}
