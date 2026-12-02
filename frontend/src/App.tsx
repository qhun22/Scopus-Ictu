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
import DashboardPage from "./pages/Dashboard";
import LecturersPage from "./pages/Lecturers";
import ImportsPage from "./pages/Imports";
import NormalizationPage from "./pages/Normalization";
import PublicationsPage from "./pages/Publications";
import PublicationDetailPage from "./pages/Publications/Detail";
import ApprovalQueuePage from "./pages/ApprovalQueue";
import AuditLogsPage from "./pages/AuditLogs";
import ReviewHistoryPage from "./pages/ReviewHistory";
import ProfilePage from "./pages/Profile";
import IdentityPage from "./pages/Identity";
import MyPublicationsPage from "./pages/MyPublications";
import SearchPage from "./pages/Search";
import ChatWidget from "./components/chat/ChatWidget";
import GuidePage from "./pages/Guide";
import ReportIssuePage from "./pages/ReportIssue";
import FeedbackReportsPage from "./pages/FeedbackReports";
import NotFoundPage from "./pages/NotFound";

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
