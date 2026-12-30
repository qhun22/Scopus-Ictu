import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { useLocation, useSearchParams } from "react-router-dom";
import {
  LecturerForm,
  LecturerMasterItem,
  LecturerStats,
  LecturerUpdatePayload,
  createLecturer,
  deleteLecturer,
  exportLecturersJson,
  getLecturers,
  mergeLecturer,
  updateLecturer,
} from "../../api/lecturers";
import { ApiError } from "../../api/client";
import { getApiErrorMessage } from "../../api/errors";
import Avatar from "../../components/common/Avatar";
import {
  getUser,
  lockUser,
  removeLecturerAccount,
  resetUserPassword,
  unlockUser,
} from "../../api/users";
import ConfirmModal from "../../components/common/ConfirmModal";
import ModalPortal from "../../components/common/ModalPortal";
import Button, { buttonClass } from "../../components/ui/Button";
import { useAuth } from "../../contexts/AuthContext";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n";
import ScopusIdentitiesSummary, { type ScopusIdentitiesEditorHandle } from "./ScopusIdentitiesSummary";
import ScopusMergeListModal from "./ScopusMergeListModal";
import LecturerPublicationStatistics from "./LecturerPublicationStatistics";

export default function LecturersPage() {
  const toast = useToast();
  const { user: currentUser } = useAuth();
  const { t, getRoleLabel, locale } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const linkedLecturerId = searchParams.get("lecturer_id");
  const openedFromLink = useRef(false);
  const showDetailError = toast.error;

  const getAccountRoleLabel = (role: string): string =>
    role.toUpperCase() === "LECTURER"
      ? (locale === "vi" ? "Giảng viên" : "Lecturer")
      : getRoleLabel(role);

  const [lecturers, setLecturers] = useState<LecturerMasterItem[]>([]);
  const [totalRecords, setTotalRecords] = useState<number>(0);
  const [stats, setStats] = useState<LecturerStats | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [search, setSearch] = useState<string>("");
  const [appliedSearch, setAppliedSearch] = useState<string>("");
  const [page, setPage] = useState<number>(1);
  const [pageInputValue, setPageInputValue] = useState<string>("1");
  const [pageSize, setPageSize] = useState<number>(10);
  const [isExporting, setIsExporting] = useState<boolean>(false);
  const [activeFilter, setActiveFilter] = useState<"all" | "active" | "inactive" | "no_email" | "linked" | "not_linked" | "locked" | "warning" | "manual" | null>("all");

  const totalPages = Math.max(1, Math.ceil(totalRecords / pageSize));
  const hasUnappliedSearch = search !== appliedSearch;
  const isTableLoading = loading;

  // Modal states
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [isDetailModalOpen, setIsDetailModalOpen] = useState(false);
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [selectedLecturer, setSelectedLecturer] = useState<LecturerMasterItem | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [detailAction, setDetailAction] = useState<
    "save" | "lock" | "unlock" | "reset" | "clear" | null
  >(null);
  const [confirmAction, setConfirmAction] = useState<"lock" | "unlock" | "reset" | "clear" | null>(null);

  const closeDetailModal = useCallback(() => {
    setIsDetailModalOpen(false);
    if (linkedLecturerId) {
      setSearchParams((previous) => {
        const next = new URLSearchParams(previous);
        next.delete("lecturer_id");
        return next;
      }, { replace: true });
    }
  }, [linkedLecturerId, setSearchParams]);

  // Form states for Add
  const [addForm, setAddForm] = useState<LecturerForm>({
    full_name: "",
    email: "",
    password: "",
    staff_code: "",
    role: "LECTURER",
    academic_degree: "Thạc sĩ",
    academic_rank: "",
    position: "",
    specialization: "",
    gender: "",
    date_of_birth: "",
    phone: "",
  });
  const [addError, setAddError] = useState<string>("");
  // Track whether the user has manually edited the staff_code field so the
  // email-local-part suggestion never overwrites an intentional edit.
  const [staffCodeTouched, setStaffCodeTouched] = useState<boolean>(false);
  const [staffCodeFieldError, setStaffCodeFieldError] = useState<string>("");

  // Form states for Edit / Detail
  const [editForm, setEditForm] = useState<{
    full_name: string;
    email: string;
    staff_code: string;
    academic_degree: string;
    academic_rank: string;
    position: string;
    specialization: string;
    gender: string;
    date_of_birth: string;
    phone: string;
    orcid: string;
  }>({
    full_name: "",
    email: "",
    staff_code: "",
    academic_degree: "",
    academic_rank: "",
    position: "",
    specialization: "",
    gender: "",
    date_of_birth: "",
    phone: "",
    orcid: "",
  });
  const [editError, setEditError] = useState<string>("");
  const scopusEditorRef = useRef<ScopusIdentitiesEditorHandle>(null);
  const detailFormRef = useRef<HTMLFormElement>(null);
  const [isScopusReasonOpen, setIsScopusReasonOpen] = useState(false);
  const [scopusSaveReason, setScopusSaveReason] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [passwordError, setPasswordError] = useState("");

  // Grant Account states (for unlinked profile in Detail modal)
  const [isAccountExpanded, setIsAccountExpanded] = useState(false);
  const [grantAccount, setGrantAccount] = useState(false);
  const [grantEmail, setGrantEmail] = useState("");
  const [grantPassword, setGrantPassword] = useState("");
  const [grantRole, setGrantRole] = useState("LECTURER");

  const [mergeOpen, setMergeOpen] = useState(false);
  const [mergeEmail, setMergeEmail] = useState("");
  const [mergeReason, setMergeReason] = useState("");
  const [mergeBusy, setMergeBusy] = useState(false);
  const [mergeError, setMergeError] = useState("");

  const isDetailBusy = detailAction !== null || mergeBusy;
  const isCurrentAccount =
    selectedLecturer?.account?.user_id === currentUser?.id;

  const fetchData = async () => {
    setLoading(true);
    try {
      const isFilterMode = activeFilter && activeFilter !== "all";
      // Load all pages when filter or position-sort is needed (position sort is client-side)
      const needAllPages = isFilterMode || !appliedSearch.trim();
      const data = await getLecturers({
        page: needAllPages ? 1 : page,
        page_size: needAllPages ? 200 : pageSize,
        search: appliedSearch.trim() || undefined,
      });

      let allItems = data.items;
      if (needAllPages && data.total > 200) {
        const extraPages = Math.ceil((data.total - 200) / 200);
        const extras = await Promise.all(
          Array.from({ length: extraPages }, (_, i) =>
            getLecturers({
              page: i + 2,
              page_size: 200,
              search: appliedSearch.trim() || undefined,
            })
          )
        );
        allItems = [...data.items, ...extras.flatMap((r) => r.items)];
      }

      setLecturers(allItems);
      setTotalRecords(data.total);
      setStats(data.stats);
      setSelectedLecturer((current) => {
        if (!current) return current;
        return data.items.find((item) => item.id === current.id) ?? current;
      });
    } catch {
      toast.error(
        locale === "vi" ? "Lỗi kết nối" : "Connection Error",
        locale === "vi"
          ? "Không thể tải danh sách giảng viên."
          : "Unable to load lecturers list.",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, [page, pageSize, appliedSearch, activeFilter]);

  useEffect(() => {
    setPageInputValue(String(page));
  }, [page]);

  useEffect(() => {
    if (!isDetailModalOpen) return;

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !isDetailBusy && confirmAction === null && !isScopusReasonOpen) {
        closeDetailModal();
      }
    };

    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [confirmAction, isDetailBusy, isDetailModalOpen, isScopusReasonOpen, closeDetailModal]);

  useLayoutEffect(() => {
    if (!isDetailModalOpen) return;

    // The app scrolls in <main>; locking only body leaves a second scrollbar
    // behind the dialog. Preserve each container's width and restore on close.
    const scrollContainers = [document.documentElement, document.body, document.querySelector("main")]
      .filter((element): element is HTMLElement => element !== null);
    const previousStyles = scrollContainers.map((element) => ({
      element,
      overflowY: element.style.overflowY,
      scrollbarGutter: element.style.scrollbarGutter,
    }));

    for (const element of scrollContainers) {
      if (element.scrollHeight > element.clientHeight) element.style.scrollbarGutter = "stable";
      element.style.overflowY = "hidden";
    }

    return () => {
      for (const { element, overflowY, scrollbarGutter } of previousStyles) {
        element.style.overflowY = overflowY;
        element.style.scrollbarGutter = scrollbarGutter;
      }
    };
  }, [isDetailModalOpen]);

  const handleApplySearch = () => {
    if (search === appliedSearch) return;
    setAppliedSearch(search);
    setPage(1);
  };

  const getErrorCode = (error: unknown): string | undefined => {
    if (!(error instanceof ApiError) || typeof error.body !== "object" || error.body === null) {
      return undefined;
    }
    const code = (error.body as Record<string, unknown>).code;
    return typeof code === "string" ? code : undefined;
  };

  const handleVersionConflict = async () => {
    toast.warning(
      locale === "vi" ? "Dữ liệu đã thay đổi" : "Data has changed",
      locale === "vi" ? "Thông tin giảng viên vừa được cập nhật ở nơi khác. Vui lòng tải lại." : "This lecturer was updated elsewhere. Please reload.",
    );
    setConfirmAction(null);
    closeDetailModal();
    await fetchData();
  };

  // Open Add Modal
  const handleOpenAddModal = () => {
    setAddForm({
      full_name: "",
      email: "",
      password: "",
      staff_code: "",
      role: "LECTURER",
      academic_degree: "Thạc sĩ",
      department: "Khoa CNTT",
    });
    setAddError("");
    setStaffCodeTouched(false);
    setStaffCodeFieldError("");
    setIsAddModalOpen(true);
  };

  // Email-local-part suggestion: copy the part before "@" of the email
  // into the staff_code field as a UX assist. Only acts when the staff_code
  // field has not been manually edited by the user and is currently empty.
  const handleAddEmailChange = (nextEmail: string) => {
    setAddForm((prev) => {
      if (!staffCodeTouched && (!prev.staff_code || prev.staff_code === "")) {
        const suggestion = nextEmail.split("@")[0]?.trim() || "";
        return { ...prev, email: nextEmail, staff_code: suggestion };
      }
      return { ...prev, email: nextEmail };
    });
  };

  const handleAddStaffCodeChange = (next: string) => {
    setStaffCodeTouched(true);
    setStaffCodeFieldError("");
    setAddForm((prev) => ({ ...prev, staff_code: next }));
  };

  // Submit Add Lecturer
  const handleAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!addForm.full_name.trim() || !addForm.email.trim()) {
      setAddError(locale === "vi" ? "Vui lòng nhập đầy đủ các thông tin bắt buộc." : "Please fill in all required fields.");
      return;
    }
    // Password is optional: blank means "create the profile without an account
    // yet" (ADMIN can grant one later, or the lecturer can pick one up via
    // Google Sign-In once their email matches). If given, it must meet the
    // same minimum as every other password in this system.
    const trimmedPassword = (addForm.password || "").trim();
    if (trimmedPassword && trimmedPassword.length < 8) {
      setAddError(locale === "vi" ? "Mật khẩu phải có ít nhất 8 ký tự." : "Password must be at least 8 characters.");
      return;
    }

    setIsSubmitting(true);
    setAddError("");
    setStaffCodeFieldError("");
    try {
      // staff_code is optional: blank/omitted -> stored as NULL on the
      // server. We always send the trimmed value (or null when empty)
      // so the backend receives an explicit null rather than an
      // implicit "field omitted".
      const trimmedStaffCode = (addForm.staff_code || "").trim();
      await createLecturer({
        full_name: addForm.full_name.trim(),
        email: addForm.email.trim(),
        password: trimmedPassword ? trimmedPassword : undefined,
        staff_code: trimmedStaffCode ? trimmedStaffCode : null as unknown as string,
        role: addForm.role,
        academic_degree: addForm.academic_degree,
        academic_rank: (addForm.academic_rank || "").trim() || null,
        position: (addForm.position || "").trim() || null,
        specialization: (addForm.specialization || "").trim() || null,
        gender: addForm.gender || null,
        date_of_birth: addForm.date_of_birth || null,
        phone: (addForm.phone || "").trim() || null,
      });
      toast.success(
        locale === "vi" ? "Thêm thành công" : "Success",
        locale === "vi" ? `Đã thêm giảng viên ${addForm.full_name}` : `Lecturer ${addForm.full_name} has been added.`,
      );
      setIsAddModalOpen(false);
      fetchData();
    } catch (err: any) {
      const code = getErrorCode(err);
      if (code === "STAFF_CODE_ALREADY_EXISTS") {
        setStaffCodeFieldError(
          locale === "vi"
            ? "Mã cán bộ đã được sử dụng bởi giảng viên khác."
            : "This staff code is already in use by another lecturer.",
        );
        return;
      }
      // ApiError (fetch client): show the server's user-facing 4xx detail (e.g. "Email đã được sử dụng.").
      setAddError(getApiErrorMessage(err, locale === "vi" ? "Không thể thêm giảng viên. Vui lòng thử lại." : "Could not add lecturer."));
    } finally {
      setIsSubmitting(false);
    }
  };

  // Open Detail Modal
  const handleOpenDetailModal = useCallback((lec: LecturerMasterItem) => {
    setSelectedLecturer(lec);
    setEditForm({
      full_name: lec.full_name,
      email: lec.institutional_email || "",
      staff_code: lec.staff_code || "",
      academic_degree: lec.academic_degree || "",
      academic_rank: lec.academic_rank || "",
      position: lec.position || "",
      specialization: lec.specialization || "",
      gender: lec.gender || "",
      date_of_birth: lec.date_of_birth || "",
      phone: lec.phone || "",
      orcid: lec.orcid || "",
    });
    setIsAccountExpanded(false);
    setMergeOpen(false);
    setMergeEmail("");
    setMergeReason("");
    setMergeError("");
    setIsScopusReasonOpen(false);
    // Pre-filled so the reason dialog (when it appears) only needs one more
    // click -- e.g. for an ID retained from an earlier JSON import, which is
    // itself the evidence. Still editable; only used if there are changes.
    setScopusSaveReason(t.lecturers.scopus.reasonDefault);
    setGrantAccount(false);
    setGrantEmail(lec.institutional_email || "");
    setGrantPassword("");
    setGrantRole(lec.account?.role || "LECTURER");
    setEditError("");
    setNewPassword("");
    setPasswordError("");
    setShowNewPassword(false);
    setConfirmAction(null);
    setIsDetailModalOpen(true);
  }, [t.lecturers.scopus.reasonDefault]);

  useEffect(() => {
    if (!linkedLecturerId) {
      if (openedFromLink.current) setIsDetailModalOpen(false);
      openedFromLink.current = false;
      return;
    }
    let cancelled = false;
    openedFromLink.current = true;
    // Resolve by UUID through the existing ADMIN-only API, independently of
    // the visible table's search, filters and current page.
    setIsDetailModalOpen(false);
    getLecturers({ search: linkedLecturerId, page: 1, page_size: 1 })
      .then((data) => {
        if (cancelled) return;
        const profile = data.items.find((item) => item.id === linkedLecturerId);
        if (profile) handleOpenDetailModal(profile);
        else showDetailError(t.lecturers.detailLoadErrorTitle, t.lecturers.detailNotFound);
      })
      .catch(() => {
        if (!cancelled) showDetailError(t.lecturers.detailLoadErrorTitle, t.lecturers.detailLoadError);
      });
    return () => { cancelled = true; };
  }, [linkedLecturerId, location.key, handleOpenDetailModal, showDetailError,
    t.lecturers.detailLoadErrorTitle, t.lecturers.detailLoadError, t.lecturers.detailNotFound]);

  // Submit Edit Lecturer (handles both linked user & unlinked master profiles)
  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedLecturer || isDetailBusy) return;
    if (!editForm.full_name.trim()) {
      setEditError(
        locale === "vi"
          ? "Vui lòng nhập họ và tên."
          : "Please enter full name.",
      );
      return;
    }

    if (grantAccount && (!grantPassword || grantPassword.length < 8)) {
      setIsAccountExpanded(true);
      setEditError(
        locale === "vi"
          ? "Mật khẩu cấp mới phải có ít nhất 8 ký tự."
          : "Password must be at least 8 characters.",
      );
      return;
    }

    const scopusEditor = scopusEditorRef.current;
    if (!scopusEditor || !scopusEditor.validate()) return;
    if (scopusEditor.needsReason() && !scopusSaveReason.trim()) {
      setIsScopusReasonOpen(true);
      return;
    }

    setDetailAction("save");
    setEditError("");
    try {
      // staff_code update contract:
      //   * user types a value -> trimmed value is sent (non-null)
      //   * user clears the field -> explicit null is sent so the server
      //     can distinguish "clear" from "omitted/unchanged"
      const trimmedStaffCode = editForm.staff_code.trim();
      const payload: LecturerUpdatePayload = {
        version: selectedLecturer.account?.version ?? selectedLecturer.version,
        full_name: editForm.full_name.trim(),
        email: (grantAccount ? grantEmail.trim() : editForm.email.trim()) || undefined,
        staff_code: trimmedStaffCode ? trimmedStaffCode : null,
        academic_degree: editForm.academic_degree.trim() || null,
        academic_rank: editForm.academic_rank.trim() || null,
        position: editForm.position.trim() || null,
        specialization: editForm.specialization.trim() || null,
        gender: editForm.gender || null,
        date_of_birth: editForm.date_of_birth || null,
        phone: editForm.phone.trim() || null,
        // The server only reads a non-null orcid ("" clears it), so send the string as typed.
        orcid: editForm.orcid.trim(),
        grant_account: grantAccount,
        password: grantAccount ? grantPassword : undefined,
        role: selectedLecturer.account || grantAccount ? grantRole : undefined,
      };
      const updated = await updateLecturer(selectedLecturer.id, payload);
      // The profile and Scopus review APIs commit separately. Keep the new
      // version/account locally so a partial Scopus failure can be retried.
      setSelectedLecturer((current) => {
        if (!current || current.id !== selectedLecturer.id) return current;
        const hasAccount = Boolean(current.account || grantAccount);
        return {
          ...current,
          full_name: updated.display_name,
          institutional_email: updated.email || null,
          version: hasAccount ? current.version : updated.version,
          has_user_account: hasAccount,
          has_warning: updated.has_warning,
          warning_reason: updated.warning_reason,
          account: hasAccount ? {
            user_id: updated.id,
            email: updated.email,
            role: updated.role,
            is_active: updated.is_active,
            version: updated.version,
            avatar_url: updated.avatar_url ?? current.account?.avatar_url ?? null,
            has_password: updated.has_password ?? (grantAccount || Boolean(current.account?.has_password)),
            google_linked: updated.google_linked ?? current.account?.google_linked ?? false,
          } : null,
        };
      });
      if (grantAccount) {
        setGrantAccount(false);
        setGrantPassword("");
      }
      try {
        await scopusEditor.save(scopusSaveReason);
      } catch {
        setEditError(t.lecturers.scopus.profileSavedPartial);
        await fetchData();
        return;
      }
      if (updated.has_warning) {
        toast.warning(
          locale === "vi" ? "Đã lưu, nhưng hồ sơ vẫn còn cảnh báo" : "Saved with a warning",
          updated.warning_reason || (locale === "vi"
            ? "Email đang được sử dụng cho nhiều hồ sơ giảng viên. Vui lòng kiểm tra và cập nhật thông tin nhận diện."
            : "This email is used by multiple lecturer profiles. Review and update the identifying information."),
        );
      } else {
        toast.success(
          locale === "vi" ? "Cập nhật thành công" : "Success",
          locale === "vi" ? `Đã lưu hồ sơ giảng viên ${editForm.full_name}.` : `Lecturer ${editForm.full_name} updated successfully.`,
        );
      }
      closeDetailModal();
      await fetchData();
    } catch (error: unknown) {
      if (getErrorCode(error) === "VERSION_CONFLICT") {
        await handleVersionConflict();
      } else if (getErrorCode(error) === "STAFF_CODE_ALREADY_EXISTS") {
        setEditError(
          locale === "vi"
            ? "Mã cán bộ đã được sử dụng bởi giảng viên khác."
            : "This staff code is already in use by another lecturer.",
        );
      } else {
        toast.error(
          locale === "vi" ? "Không thể lưu thay đổi" : "Could not save changes",
          error instanceof ApiError
            ? error.message
            : locale === "vi" ? "Không thể cập nhật thông tin giảng viên. Vui lòng thử lại." : "Could not update the lecturer. Please try again.",
        );
      }
    } finally {
      setDetailAction(null);
    }
  };

  const requestPasswordReset = () => {
    const password = newPassword.trim();
    if (!password) {
      setPasswordError(locale === "vi" ? "Vui lòng nhập mật khẩu mới." : "Please enter a new password.");
      return;
    }
    if (password.length < 8) {
      setPasswordError(locale === "vi" ? "Mật khẩu mới phải có ít nhất 8 ký tự." : "The new password must be at least 8 characters.");
      return;
    }
    if (isCurrentAccount) {
      toast.warning(
        locale === "vi" ? "Không thể đặt lại mật khẩu" : "Cannot reset password",
        locale === "vi" ? "Không thể đặt lại mật khẩu quản trị viên đang sử dụng từ màn hình quản trị người dùng." : "The password of the administrator currently signed in cannot be reset from user management.",
      );
      return;
    }
    setPasswordError("");
    setConfirmAction("reset");
  };

  const handleSecurityAction = async () => {
    if (!selectedLecturer || !selectedLecturer.account || !confirmAction || isDetailBusy) return;

    const action = confirmAction;
    const userId = selectedLecturer.account.user_id;
    setDetailAction(action);
    try {
      // The detail modal can stay open while the list or another admin updates
      // the account. Read the current User aggregate version immediately before
      // a versioned security mutation instead of submitting a stale list value.
      const currentAccount = await getUser(userId);
      if (action === "clear") {
        await removeLecturerAccount(userId, currentAccount.version);
        setSelectedLecturer((prev) => (prev ? { ...prev, account: null, has_user_account: false } : prev));
        toast.success(
          locale === "vi" ? "Đã xóa tài khoản" : "Account removed",
          locale === "vi" ? `${selectedLecturer.full_name} về trạng thái chưa có tài khoản.` : `${selectedLecturer.full_name} now has no account.`,
        );
      } else if (action === "reset") {
        const result = await resetUserPassword(userId, {
          new_password: newPassword,
          version: currentAccount.version,
        });
        setSelectedLecturer((prev) =>
          prev && prev.account
            ? {
                ...prev,
                account: {
                  ...prev.account,
                  version: result.version,
                  // The reset gives a Google-only account a password, so "Email" appears at once.
                  has_password: true,
                },
              }
            : prev,
        );
        setNewPassword("");
        toast.success(
          locale === "vi" ? "Đã đặt lại mật khẩu" : "Password reset",
          locale === "vi" ? `Mật khẩu của ${selectedLecturer.full_name} đã được cập nhật.` : `The password of ${selectedLecturer.full_name} has been updated.`,
        );
      } else {
        const updated =
          action === "lock"
            ? await lockUser(userId, currentAccount.version)
            : await unlockUser(userId, currentAccount.version);
        setSelectedLecturer((prev) =>
          prev && prev.account
            ? {
                ...prev,
                account: {
                  ...prev.account,
                  is_active: updated.is_active,
                  version: updated.version,
                },
              }
            : prev,
        );
        if (action === "lock") {
          toast.success(
            locale === "vi" ? "Đã khóa tài khoản" : "Account locked",
            locale === "vi" ? `Tài khoản của ${selectedLecturer.full_name} đã bị khóa.` : `The account of ${selectedLecturer.full_name} has been locked.`,
          );
        } else {
          toast.success(locale === "vi" ? "Đã mở khóa tài khoản" : "Account unlocked", locale === "vi" ? `${selectedLecturer.full_name} có thể đăng nhập lại.` : `${selectedLecturer.full_name} can sign in again.`);
        }
      }
      setConfirmAction(null);
      await fetchData();
    } catch (error: unknown) {
      if (getErrorCode(error) === "VERSION_CONFLICT") {
        await handleVersionConflict();
      } else if (getErrorCode(error) === "CANNOT_LOCK_CURRENT_USER") {
        toast.warning(
          locale === "vi" ? "Không thể khóa tài khoản" : "Cannot lock account",
          locale === "vi" ? "Không thể khóa tài khoản đang sử dụng." : "The account currently signed in cannot be locked.",
        );
        setConfirmAction(null);
      } else if (getErrorCode(error) === "CANNOT_RESET_CURRENT_USER") {
        toast.warning(
          locale === "vi" ? "Không thể đặt lại mật khẩu" : "Cannot reset password",
          locale === "vi" ? "Không thể đặt lại mật khẩu quản trị viên đang sử dụng từ màn hình này." : "The password of the administrator currently signed in cannot be reset from this screen.",
        );
        setConfirmAction(null);
      } else {
        toast.error(
          locale === "vi" ? "Không thể thực hiện thao tác" : "Action failed",
          error instanceof ApiError ? error.message : locale === "vi" ? "Vui lòng thử lại sau." : "Please try again later.",
        );
      }
    } finally {
      setDetailAction(null);
    }
  };

  // Open Delete Modal
  const handleOpenDeleteModal = (lec: LecturerMasterItem) => {
    setSelectedLecturer(lec);
    setIsDeleteModalOpen(true);
  };
  void handleOpenDeleteModal;

  // Confirm Delete
  const handleMerge = async () => {
    if (!selectedLecturer || mergeBusy) return;
    const email = mergeEmail.trim();
    const reason = mergeReason.trim();
    if (!email || !reason) {
      setMergeError(locale === "vi" ? "Cần nhập email hồ sơ chính và lý do." : "The kept profile's email and a reason are required.");
      return;
    }
    setMergeBusy(true);
    setMergeError("");
    try {
      const result = await mergeLecturer(selectedLecturer.id, {
        primary_email: email,
        reason,
        version: selectedLecturer.version,
      });
      toast.success(
        locale === "vi" ? "Đã gộp hồ sơ" : "Profiles merged",
        locale === "vi"
          ? `Đã gộp vào ${result.primary_name} (${result.primary_email ?? ""}); đóng ${result.rejected_candidates} đề xuất trùng${result.orcid_moved ? ", chuyển ORCID sang hồ sơ chính" : ""}.`
          : `Merged into ${result.primary_name} (${result.primary_email ?? ""}); closed ${result.rejected_candidates} duplicate proposals${result.orcid_moved ? ", ORCID moved to the kept profile" : ""}.`,
      );
      closeDetailModal();
      await fetchData();
    } catch (error) {
      setMergeError(getApiErrorMessage(error, locale === "vi" ? "Không gộp được hồ sơ." : "Could not merge the profiles."));
    } finally {
      setMergeBusy(false);
    }
  };

  const handleDeleteConfirm = async () => {
    if (!selectedLecturer) return;
    setIsSubmitting(true);
    try {
      await deleteLecturer(selectedLecturer.id);
      toast.success(
        locale === "vi" ? "Xóa thành công" : "Success",
        locale === "vi" ? `Đã xóa giảng viên ${selectedLecturer.full_name}` : `Lecturer ${selectedLecturer.full_name} has been deleted.`,
      );
      setIsDeleteModalOpen(false);
      setSelectedLecturer(null);
      fetchData();
    } catch (err: any) {
      if (err instanceof ApiError && (err.code === "LECTURER_IN_USE" || err.status === 409)) {
        toast.error(
          locale === "vi" ? "Không thể xóa giảng viên" : "Cannot delete lecturer",
          locale === "vi"
            ? (err.detail || "Hồ sơ này đang được liên kết với dữ liệu khác trong hệ thống.")
            : (err.message || "This record is currently in use in the system."),
        );
      } else {
        const msg = getApiErrorMessage(err, locale === "vi" ? "Không thể xóa giảng viên." : "Could not delete lecturer.");
        toast.error(locale === "vi" ? "Không thể xóa giảng viên" : "Cannot delete lecturer", msg);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleFilterCard = (filter: typeof activeFilter) => {
    setActiveFilter((prev) => (prev === filter && filter !== "all" ? "all" : filter));
    setPage(1);
  };

  const POSITION_ORDER: Record<string, number> = {
    "hiệu trưởng": 1,
    "phó hiệu trưởng": 2,
    "hiệu phó": 2,
    "trưởng khoa": 3,
    "phó trưởng khoa": 4,
    "trưởng bộ môn": 5,
    "phó trưởng bộ môn": 6,
    "trưởng phòng": 7,
    "phó trưởng phòng": 8,
  };
  const positionRank = (pos: string | null): number => {
    if (!pos) return 99;
    const normalized = pos.trim().toLowerCase().replace(/\s+/g, " ");
    const exactRank = POSITION_ORDER[normalized];
    if (exactRank !== undefined) return exactRank;
    const matchedPosition = Object.keys(POSITION_ORDER).find((position) =>
      normalized.includes(position),
    );
    return matchedPosition ? POSITION_ORDER[matchedPosition] : 99;
  };

  const filteredLecturers = (activeFilter && activeFilter !== "all"
    ? lecturers.filter((lec) => {
        if (activeFilter === "active") return lec.is_active;
        if (activeFilter === "inactive") return !lec.is_active;
        if (activeFilter === "no_email") return !lec.institutional_email?.trim();
        if (activeFilter === "linked") return lec.account !== null;
        if (activeFilter === "not_linked") return lec.account === null;
        if (activeFilter === "locked") return lec.account !== null && !lec.account.is_active;
        if (activeFilter === "warning") return !!lec.has_warning;
        if (activeFilter === "manual") return !!lec.manually_added;
        return true;
      })
    : lecturers
  ).slice().sort((a, b) => {
    const positionDifference = positionRank(a.position) - positionRank(b.position);
    if (positionDifference !== 0) return positionDifference;
    // Ngay sau chức vụ: trong cùng bậc chức vụ (kể cả bậc "không có chức vụ"),
    // ai đã có tài khoản thì xếp trước.
    const accountDifference = (a.account ? 0 : 1) - (b.account ? 0 : 1);
    if (accountDifference !== 0) return accountDifference;
    return a.full_name.localeCompare(b.full_name, "vi");
  });

  // Slice theo trang khi không ở filter mode (filter mode hiển thị tất cả kết quả lọc)
  const isFilterMode = activeFilter && activeFilter !== "all";
  const pagedLecturers = isFilterMode
    ? filteredLecturers
    : filteredLecturers.slice((page - 1) * pageSize, page * pageSize);

  const [showMergeList, setShowMergeList] = useState(false);

  // Export JSON Handler
  const handleExportJson = async () => {
    setIsExporting(true);
    try {
      const { blob, filename, recordCount } = await exportLecturersJson();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(
        locale === "vi" ? "Xuất dữ liệu thành công" : "Export successful",
        locale === "vi"
          ? `Đã xuất ${recordCount} hồ sơ giảng viên, kèm thông tin tài khoản (nếu có). Tệp không chứa mật khẩu; tài khoản cần được tạo lại thủ công khi tái nhập.`
          : `Exported ${recordCount} lecturer records, with account info (if any). The file does not contain passwords; accounts must be recreated manually on re-import.`,
      );
    } catch (err: any) {
      toast.error(
        locale === "vi" ? "Lỗi xuất dữ liệu" : "Export error",
        err instanceof Error ? err.message : locale === "vi" ? "Không thể xuất tệp JSON." : "Could not export the JSON file.",
      );
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div className="app-page-container space-y-4 sm:space-y-5">
      {/* Page Header */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-800 sm:text-2xl">
            {t.lecturers.title}
          </h1>
          <p className="text-xs text-slate-500 sm:text-sm">
            {t.lecturers.subtitle}
          </p>
        </div>

        <div className="page-action-group page-action-group-3">
          {/* Scopus ID merge-request list */}
          <button
            type="button"
            onClick={() => setShowMergeList(true)}
            className={buttonClass("secondary", "md", true)}
            title={locale === "vi" ? "Giảng viên có nhiều Scopus ID, để đề nghị Scopus gộp" : "Lecturers with several Scopus IDs, to ask Scopus to merge"}
          >
            <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" />
            </svg>
            <span className="truncate">{locale === "vi" ? "Danh sách gộp ID" : "ID merge list"}</span>
          </button>

          {/* Export JSON Button */}
          <button
            type="button"
            disabled={isExporting}
            onClick={handleExportJson}
            className={buttonClass("secondary", "md", true)}
          >
            {isExporting ? (
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-600" />
            ) : (
              <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
              </svg>
            )}
            <span className="truncate">{isExporting ? (locale === "vi" ? "Đang xuất..." : "Exporting...") : (locale === "vi" ? "Xuất JSON" : "Export JSON")}</span>
          </button>

          {/* Add Lecturer Button */}
          <button
            type="button"
            onClick={handleOpenAddModal}
            className={`${buttonClass("primary", "md", true)} col-span-2 sm:col-span-1`}
          >
            <svg className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M12 4v16m8-8H4" />
            </svg>
            <span className="truncate">{locale === "vi" ? "Thêm giảng viên" : "Add Lecturer"}</span>
          </button>
        </div>
      </div>

      {/* KPI Stats Grid - Lecturer-Centric 5 Cards (clickable filters) */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-9 gap-3 sm:gap-4">
        <button
          type="button"
          onClick={() => handleFilterCard("all")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "all"
              ? "border-slate-400 bg-slate-100 ring-2 ring-slate-300"
              : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50"
          }`}
        >
          <span className="text-xs font-medium text-slate-500">
            {locale === "vi" ? "Tổng hồ sơ" : "Total profiles"}
          </span>
          <p className="mt-1 text-2xl font-black text-slate-800">
            {stats ? stats.total_lecturers : totalRecords}
          </p>
        </button>

        <button
          type="button"
          onClick={() => handleFilterCard("active")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "active"
              ? "border-teal-500 bg-teal-50 ring-2 ring-teal-300/50"
              : "border-slate-200/80 bg-white hover:border-teal-200 hover:shadow-sm"
          }`}
          title={locale === "vi" ? "Hồ sơ đang sử dụng" : "Profiles in use"}
        >
          <span className="text-xs font-medium text-teal-600">
            {locale === "vi" ? "Đang công tác" : "Active"}
          </span>
          <p className="mt-1 text-2xl font-black text-teal-600">
            {stats ? (stats.active_lecturers ?? 0) : 0}
          </p>
        </button>
        <button
          type="button"
          onClick={() => handleFilterCard("inactive")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "inactive"
              ? "border-slate-400 bg-slate-50 ring-2 ring-slate-300/50"
              : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50"
          }`}
          title={locale === "vi" ? "Hồ sơ không còn sử dụng: đã nghỉ hưu, không còn trên trang giảng viên của trường hoặc đã gộp vào hồ sơ khác" : "Profiles no longer in use: retired, removed from the faculty directory or merged"}
        >
          <span className="text-xs font-medium text-slate-500">
            {locale === "vi" ? "Ngừng sử dụng" : "Inactive"}
          </span>
          <p className="mt-1 text-2xl font-black text-slate-500">
            {stats ? (stats.inactive_lecturers ?? 0) : 0}
          </p>
        </button>
        <button
          type="button"
          onClick={() => handleFilterCard("no_email")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "no_email"
              ? "border-orange-500 bg-orange-50 ring-2 ring-orange-300/50"
              : "border-slate-200/80 bg-white hover:border-orange-200 hover:shadow-sm"
          }`}
          title={locale === "vi" ? "Chưa có email nên chưa đăng nhập Google và chưa đối chiếu theo email được" : "Without an email the lecturer cannot sign in with Google or be matched by email"}
        >
          <span className="text-xs font-medium text-orange-600">
            {locale === "vi" ? "Chưa có email" : "No email"}
          </span>
          <p className="mt-1 text-2xl font-black text-orange-600">
            {stats ? (stats.missing_email ?? 0) : 0}
          </p>
        </button>
        <button
          type="button"
          onClick={() => handleFilterCard("linked")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "linked"
              ? "border-emerald-500 bg-emerald-50 ring-2 ring-emerald-300/50"
              : "border-slate-200/80 bg-white hover:border-emerald-200 hover:shadow-sm"
          }`}
        >
          <span className="text-xs font-medium text-emerald-600">
            {locale === "vi" ? "Đã có tài khoản" : "Account Linked"}
          </span>
          <p className="mt-1 text-2xl font-black text-emerald-600">
            {stats ? stats.account_linked : 0}
          </p>
        </button>

        <button
          type="button"
          onClick={() => handleFilterCard("not_linked")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "not_linked"
              ? "border-slate-400 bg-slate-50 ring-2 ring-slate-300/50"
              : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50"
          }`}
        >
          <span className="text-xs font-medium text-slate-500">
            {locale === "vi" ? "Chưa có tài khoản" : "No Account"}
          </span>
          <p className="mt-1 text-2xl font-black text-slate-700">
            {stats ? stats.account_not_linked : 0}
          </p>
        </button>

        <button
          type="button"
          onClick={() => handleFilterCard("locked")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "locked"
              ? "border-rose-500 bg-rose-50 ring-2 ring-rose-300/50"
              : "border-slate-200/80 bg-white hover:border-rose-200 hover:shadow-sm"
          }`}
        >
          <span className="text-xs font-medium text-rose-600">
            {locale === "vi" ? "Tài khoản bị khóa" : "Account Locked"}
          </span>
          <p className="mt-1 text-2xl font-black text-rose-600">
            {stats ? stats.account_locked : 0}
          </p>
        </button>

        <button
          type="button"
          onClick={() => handleFilterCard("warning")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all cursor-pointer ${
            activeFilter === "warning"
              ? "border-amber-500 bg-amber-50 ring-2 ring-amber-300/50"
              : "border-slate-200/80 bg-white hover:border-amber-200 hover:shadow-sm"
          }`}
        >
          <span className="text-xs font-medium text-amber-600">
            {locale === "vi" ? "Cảnh báo" : "Warnings"}
          </span>
          <p className="mt-1 text-2xl font-black text-amber-600">
            {stats ? stats.warning_count : "-"}
          </p>
        </button>

        <button
          type="button"
          onClick={() => handleFilterCard("manual")}
          className={`flex flex-col justify-between rounded-[5px] border p-4 shadow-xs text-left transition-all duration-150 active:scale-[0.98] cursor-pointer ${
            activeFilter === "manual"
              ? "border-[#3A5FC3] bg-[#3A5FC3]/5 ring-2 ring-[#3A5FC3]/30"
              : "border-slate-200/80 bg-white hover:border-[#3A5FC3]/40 hover:shadow-sm"
          }`}
          title={locale === "vi" ? "Giảng viên thêm bằng nút \"Thêm giảng viên\"" : "Lecturers added with the Add lecturer button"}
        >
          <span className="text-xs font-medium text-brand">
            {locale === "vi" ? "Đã thêm" : "Added"}
          </span>
          <p className="mt-1 text-2xl font-black text-brand">
            {stats ? (stats.manually_added ?? 0) : 0}
          </p>
        </button>
      </div>

      {/* Filter & Search Bar */}
      <div className="flex flex-col gap-3 rounded-[5px] border border-slate-200/80 bg-white p-3.5 shadow-xs sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1">
          <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-400">
            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
          </div>
          <input
            type="text"
            aria-label={t.common.search}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") handleApplySearch(); }}
            placeholder={t.lecturers.searchPlaceholder}
            className="h-9 w-full rounded-[5px] border border-slate-200 bg-slate-50/50 pl-9 pr-3 text-xs text-slate-800 placeholder:text-slate-400 focus:border-[#3A5FC3] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 sm:text-sm"
          />
        </div>

        {/* Search apply + Active filter badge + Reset */}
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={handleApplySearch}
            disabled={!hasUnappliedSearch || loading}
            className={buttonClass("primary")}
          >
            <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <span>{locale === "vi" ? "Áp dụng" : "Apply"}</span>
          </button>

          {activeFilter && activeFilter !== "all" && (
            <span className="inline-flex h-9 items-center gap-1.5 rounded-[5px] border border-[#3A5FC3]/40 bg-[#3A5FC3]/10 px-3 text-xs font-semibold text-[#3A5FC3]">
              <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M3 4a1 1 0 011-1h16a1 1 0 011 1v2a1 1 0 01-.293.707L13 13.414V19a1 1 0 01-.553.894l-4 2A1 1 0 017 21v-7.586L3.293 6.707A1 1 0 013 6V4z" />
              </svg>
              {activeFilter === "active" && (locale === "vi" ? "Đang công tác" : "Active")}
              {activeFilter === "inactive" && (locale === "vi" ? "Ngừng sử dụng" : "Inactive")}
              {activeFilter === "no_email" && (locale === "vi" ? "Chưa có email" : "No email")}
              {activeFilter === "linked" && (locale === "vi" ? "Đã có tài khoản" : "Account Linked")}
              {activeFilter === "not_linked" && (locale === "vi" ? "Chưa có tài khoản" : "No Account")}
              {activeFilter === "locked" && (locale === "vi" ? "Tài khoản bị khóa" : "Locked")}
              {activeFilter === "warning" && (locale === "vi" ? "Cảnh báo" : "Warnings")}
              {activeFilter === "manual" && (locale === "vi" ? "Đã thêm" : "Added")}
              <button
                type="button"
                onClick={() => setActiveFilter(null)}
                aria-label={locale === "vi" ? "Bỏ lọc" : "Clear filter"}
                className="ml-0.5 rounded-full hover:text-[#2f4ea6] cursor-pointer"
              >
                <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.5" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </span>
          )}
          <button
            type="button"
            onClick={() => {
              setSearch("");
              setAppliedSearch("");
              setActiveFilter(null);
              setPage(1);
            }}
            disabled={!search && !appliedSearch && !activeFilter && !hasUnappliedSearch}
            className={buttonClass("secondary")}
          >
            <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
            <span>{locale === "vi" ? "Đặt lại" : "Reset"}</span>
          </button>
        </div>
      </div>

      {/* Lecturers Table */}
      <div className="overflow-hidden rounded-[5px] border border-slate-200/80 bg-white shadow-xs">
        {/* Phones scroll the table sideways instead of squeezing its columns together. */}
        <div className="relative overflow-x-auto lg:overflow-x-hidden">
          <table
            aria-busy={isTableLoading}
            className="w-full min-w-[960px] table-fixed text-left text-sm lg:min-w-0"
          >
            <colgroup>
              <col className="w-[27%]" />
              <col className="w-[20%]" />
              <col className="w-[10%]" />
              <col className="w-[15%]" />
              <col className="w-[15%]" />
              <col className="w-[13%]" />
            </colgroup>
            <thead className="border-b border-slate-200/80 bg-slate-50 text-slate-600">
              <tr>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{locale === "vi" ? "Giảng viên" : "Lecturer"}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{t.lecturers.colEmail}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 font-medium text-slate-700 whitespace-nowrap">{locale === "vi" ? "Học vị / Học hàm" : "Degree / Rank"}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">{locale === "vi" ? "Tài khoản" : "Account"}</th>
                <th className="border-r border-slate-200/80 px-2.5 py-3.5 text-center font-medium text-slate-700 whitespace-nowrap">{locale === "vi" ? "Trạng thái" : "Status"}</th>
                <th className="sticky right-0 z-[1] whitespace-nowrap border-l border-slate-200/80 bg-slate-50 px-2.5 py-3.5 text-center font-medium text-slate-700">{t.common.actions}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    <div className="flex flex-col items-center justify-center gap-2">
                      <div className="h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]" />
                      <span className="text-xs font-medium">{t.common.loading}</span>
                    </div>
                  </td>
                </tr>
              ) : filteredLecturers.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    <div className="flex flex-col items-center justify-center gap-1.5">
                      <div className="flex h-10 w-10 items-center justify-center rounded-[5px] bg-slate-100/80 border border-slate-200/80 text-slate-400 mb-1">
                        <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M17 20h5v-2a3 3 0 00-5.356-1.857M17 20H7m10 0v-2c0-.656-.126-1.283-.356-1.857M7 20H2v-2a3 3 0 015.356-1.857M7 20v-2c0-.656.126-1.283.356-1.857m0 0a5.002 5.002 0 019.288 0M15 7a3 3 0 11-6 0 3 3 0 016 0z" />
                        </svg>
                      </div>
                      <span className="text-sm font-bold text-slate-700">{t.common.noData}</span>
                    </div>
                  </td>
                </tr>
              ) : (
                pagedLecturers.map((lec) => {
                  const degreeRank = [lec.academic_rank, lec.academic_degree].filter(Boolean).join(" / ") || "-";
                  return (
                    <tr key={lec.id} className="transition-colors duration-300 hover:bg-slate-50/50">
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 align-middle whitespace-nowrap">
                        <div className="flex items-center gap-2.5">
                          <Avatar
                            src={lec.account?.avatar_url}
                            name={lec.full_name}
                            className="h-8 w-8 rounded-full text-xs shadow-xs"
                          />
                          <div className="min-w-0">
                            <span className="block whitespace-normal break-words font-medium leading-tight text-slate-800" title={lec.full_name}>
                              {lec.full_name}
                            </span>
                            <span className="block truncate text-[10px] text-slate-400" title={lec.position || lec.staff_code || "-"}>
                              {lec.position
                                ? lec.position
                                : lec.staff_code || "-"}
                            </span>
                          </div>
                        </div>
                      </td>

                      <td className="max-w-0 border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-700 align-middle whitespace-nowrap">
                        <span className="block truncate" title={lec.institutional_email || "-"}>
                          {lec.institutional_email || "-"}
                        </span>
                      </td>

                      <td className="max-w-0 border-r border-b border-slate-100 px-2.5 py-3.5 font-medium text-slate-700 align-middle whitespace-nowrap">
                        <span className="block truncate" title={degreeRank}>{degreeRank}</span>
                      </td>

                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap">
                        {lec.account ? (
                          <span
                            title={getAccountRoleLabel(lec.account.role)}
                            className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-violet-400 bg-white px-2.5 py-0.5 text-sm font-bold text-violet-700"
                          >
                            {getAccountRoleLabel(lec.account.role)}
                          </span>
                        ) : (
                          <span className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 py-0.5 text-sm font-bold text-slate-500">
                            {locale === "vi" ? "Chưa cấp" : "Not Linked"}
                          </span>
                        )}
                      </td>

                      {/* Status Column: account lock takes precedence over data warnings. */}
                      <td className="border-r border-b border-slate-100 px-2.5 py-3.5 text-center align-middle whitespace-nowrap">
                        {!lec.is_active ? (
                          <span
                            title={lec.merged_into_id
                              ? (locale === "vi" ? `Đã gộp vào ${lec.merged_into_name ?? ""} (${lec.merged_into_email})` : `Merged into ${lec.merged_into_name ?? ""} (${lec.merged_into_email})`)
                              : t.lecturers.profileDisabledHint}
                            className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-400 bg-white px-2.5 py-0.5 text-sm font-bold text-slate-600"
                          >
                            <span>{lec.merged_into_id ? t.lecturers.profileMerged : t.lecturers.profileDisabled}</span>
                          </span>
                        ) : lec.account && !lec.account.is_active ? (
                          <span
                            title={locale === "vi" ? "Tài khoản đang bị khóa" : "Account locked"}
                            className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-rose-300 bg-white px-2.5 py-0.5 text-sm font-bold text-rose-700"
                          >
                            <span>{locale === "vi" ? "Đã khóa" : "Locked"}</span>
                          </span>
                        ) : lec.has_warning ? (
                          <span
                            title={lec.warning_reason || (locale === "vi" ? "Cần rà soát trùng tên" : "Review duplicate")}
                            className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-amber-400 bg-white px-2.5 py-0.5 text-sm font-bold text-amber-700"
                          >
                            <span>{locale === "vi" ? "Cảnh báo" : "Warning"}</span>
                          </span>
                        ) : (
                          <span
                            title={lec.account ? t.lecturers.accountEnabledHint : t.lecturers.profilePresentHint}
                            className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-emerald-400 bg-white px-2.5 py-0.5 text-sm font-bold text-emerald-600"
                          >
                            <span>{lec.account ? t.lecturers.accountEnabled : t.lecturers.profilePresent}</span>
                          </span>
                        )}
                      </td>

                      {/* Actions Column: [Chi tiết] only — delete moved inside detail modal */}
                      <td className="sticky right-0 z-[1] border-l border-b border-slate-100 bg-white px-2.5 py-3.5 text-center align-middle whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => handleOpenDetailModal(lec)}
                          className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 py-0.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 hover:border-slate-400 hover:text-slate-900 transition-colors cursor-pointer"
                        >
                          {locale === "vi" ? "Chi tiết" : "Detail"}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Footer info & Server-Side Pagination Controls */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/50 px-4 py-3 text-sm text-slate-500">
          <div className="flex items-center gap-3">
            <span>
              {activeFilter && activeFilter !== "all" ? (
                <>
                  {locale === "vi" ? "Kết quả lọc:" : "Filtered:"}{" "}
                  <strong>{filteredLecturers.length}</strong>
                  {" "}
                  {locale === "vi" ? "hồ sơ" : "profiles"}
                </>
              ) : (
                <>
                  {t.lecturers.showing} <strong>{pagedLecturers.length}</strong> {t.lecturers.of} {totalRecords} {locale === "vi" ? "hồ sơ" : "profiles"}
                </>
              )}
            </span>

            {/* Page Size Selector — hidden in filter mode */}
            {(!activeFilter || activeFilter === "all") && (
              <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200">
                <span className="text-slate-500">{locale === "vi" ? "Hiển thị:" : "Show:"}</span>
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  className="h-7 rounded-[5px] border border-slate-200 bg-white px-1.5 text-xs font-semibold text-slate-700 focus:border-[#3A5FC3] focus:outline-none cursor-pointer"
                >
                  <option value={10}>10 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={30}>30 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={50}>50 / {locale === "vi" ? "trang" : "page"}</option>
                  <option value={100}>100 / {locale === "vi" ? "trang" : "page"}</option>
                </select>
              </div>
            )}
          </div>

          {/* Pagination — hidden in filter mode */}
          {(!activeFilter || activeFilter === "all") && (
            <nav aria-label={t.lecturers.paginationLabel} className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setPage(page - 1)}
                disabled={isTableLoading || page <= 1}
                className={buttonClass("secondary", "sm")}
              >
                {t.lecturers.previousPage}
              </button>
              <span className="text-slate-400 px-0.5">{locale === "vi" ? "Trang" : "Page"}</span>
              <input
                type="number"
                aria-label={locale === "vi" ? "Đến trang" : "Go to page"}
                min={1}
                max={totalPages}
                value={pageInputValue}
                disabled={isTableLoading}
                onChange={(e) => setPageInputValue(e.target.value)}
                onBlur={(e) => {
                  const val = Math.max(1, Math.min(totalPages, parseInt(e.target.value, 10) || 1));
                  setPage(val);
                  setPageInputValue(String(val));
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    const val = Math.max(1, Math.min(totalPages, parseInt(pageInputValue, 10) || 1));
                    setPage(val);
                    setPageInputValue(String(val));
                    (e.target as HTMLInputElement).blur();
                  }
                  if (e.key === "Escape") {
                    setPageInputValue(String(page));
                    (e.target as HTMLInputElement).blur();
                  }
                }}
                className="h-8 w-14 rounded-[5px] border border-slate-200 bg-white px-2 text-center text-[11px] font-bold text-slate-700 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:opacity-50 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
              />
              <span className="text-slate-400">/ <strong className="text-slate-600">{totalPages}</strong></span>
              <button
                type="button"
                onClick={() => setPage(page + 1)}
                disabled={isTableLoading || page >= totalPages}
                className={buttonClass("secondary", "sm")}
              >
                {t.lecturers.nextPage}
              </button>
            </nav>
          )}
        </div>
      </div>

      {/* ====================================================================== */}
      {showMergeList && <ScopusMergeListModal locale={locale} onClose={() => setShowMergeList(false)} />}

      {/* MODAL 1: THÊM GIẢNG VIÊN */}
      {/* ====================================================================== */}
      {isAddModalOpen && (
        <ModalPortal>
          <div className="fixed inset-x-0 top-16 bottom-0 md:left-[var(--app-sidebar-w)] z-50 flex items-center justify-center overflow-hidden bg-black/60 p-4 modal-backdrop-in transition-[left] duration-200 ease-out">
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="add-lecturer-title"
              className="flex h-full w-full flex-col overflow-hidden rounded-card border border-blue-200 bg-white shadow-2xl modal-panel-in"
            >
              {/* Header */}
              <div className="flex items-center justify-between bg-blue-50 border-b border-blue-100 px-5 py-4 shrink-0">
                <div>
                  <h3 id="add-lecturer-title" className="text-base font-bold text-[#2f4ea6] sm:text-lg">
                    {locale === "vi" ? "Thêm mới Giảng viên" : "Add New Lecturer"}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {locale === "vi"
                      ? "Khởi tạo hồ sơ cán bộ và tài khoản truy cập hệ thống"
                      : "Create lecturer profile and system account"}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={isSubmitting}
                  onClick={() => setIsAddModalOpen(false)}
                  className="rounded-[5px] p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors cursor-pointer disabled:opacity-50"
                  aria-label={t.common.cancel}
                >
                  <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>

              {/* Form Body */}
              <form onSubmit={handleAddSubmit} className="flex min-h-0 flex-1 flex-col text-xs">
                <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-5">
                  {addError && (
                    <div className="rounded-[5px] border border-rose-200 bg-rose-50/90 p-3 text-xs text-rose-700 font-medium">
                      {addError}
                    </div>
                  )}

                  {/* Row 1: Họ tên & Email */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Họ và tên" : "Full Name"} <span className="text-rose-500">*</span>
                      </label>
                      <input
                        type="text"
                        required
                        value={addForm.full_name}
                        onChange={(e) => setAddForm({ ...addForm, full_name: e.target.value })}
                        placeholder={locale === "vi" ? "VD: Nguyễn Văn A" : "e.g. Nguyen Van A"}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Email giảng viên" : "Email"} <span className="text-rose-500">*</span>
                      </label>
                      <input
                        type="email"
                        required
                        value={addForm.email}
                        onChange={(e) => handleAddEmailChange(e.target.value)}
                        placeholder="example@ictu.edu.vn"
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>
                  </div>

                  {/* Row 2: Mật khẩu & Mã cán bộ */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Mật khẩu tài khoản" : "Password"}
                        <span className="ml-1 text-[10px] font-normal text-slate-400">
                          {locale === "vi" ? "(có thể để trống)" : "(optional)"}
                        </span>
                      </label>
                      <input
                        type="password"
                        minLength={8}
                        value={addForm.password}
                        onChange={(e) => setAddForm({ ...addForm, password: e.target.value })}
                        placeholder="••••••••"
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                      <p className="mt-1 text-[11px] text-slate-400">
                        {locale === "vi"
                          ? "Để trống nếu chưa cấp tài khoản - giảng viên có thể tự đăng nhập bằng Google sau, hoặc bạn cấp mật khẩu sau trong trang Chi tiết. Nếu nhập, tối thiểu 8 ký tự."
                          : "Leave blank to skip granting an account now - the lecturer can sign in with Google later, or you can grant a password afterwards from the Detail page. If entered, minimum 8 characters."}
                      </p>
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Mã cán bộ" : "Staff Code"}
                        <span className="ml-1 text-[10px] font-normal text-slate-400">
                          ({locale === "vi" ? "tùy chọn" : "optional"})
                        </span>
                      </label>
                      <input
                        type="text"
                        value={addForm.staff_code ?? ""}
                        onChange={(e) => handleAddStaffCodeChange(e.target.value)}
                        placeholder={addForm.email.split("@")[0] || (locale === "vi" ? "VD: CB00123" : "e.g. CB00123")}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                        aria-invalid={staffCodeFieldError ? "true" : "false"}
                      />
                      {staffCodeFieldError ? (
                        <p className="mt-1 text-[11px] font-medium text-rose-600">{staffCodeFieldError}</p>
                      ) : (
                        <p className="mt-1 text-[11px] text-slate-400">
                          {locale === "vi"
                            ? "Gợi ý từ email. Có thể chỉnh sửa hoặc để trống."
                            : "Suggested from email username. May edit or leave blank."}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Row 3: Vai trò & Học vị */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Vai trò" : "Role"}
                      </label>
                      <select
                        value={addForm.role}
                        onChange={(e) => setAddForm({ ...addForm, role: e.target.value })}
                        className="h-10 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer shadow-2xs"
                      >
                        <option value="LECTURER">{locale === "vi" ? "Giảng viên" : "Lecturer"}</option>
                        <option value="ADMIN">{locale === "vi" ? "Quản trị viên" : "Administrator"}</option>
                        <option value="REVIEWER">{locale === "vi" ? "Người duyệt" : "Reviewer"}</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Học vị" : "Degree"}
                      </label>
                      <select
                        value={addForm.academic_degree}
                        onChange={(e) => setAddForm({ ...addForm, academic_degree: e.target.value })}
                        className="h-10 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer shadow-2xs"
                      >
                        <option value="Cử nhân">{locale === "vi" ? "Cử nhân / Kỹ sư" : "Bachelor / Engineer"}</option>
                        <option value="Thạc sĩ">{locale === "vi" ? "Thạc sĩ" : "Master"}</option>
                        <option value="Tiến sĩ">{locale === "vi" ? "Tiến sĩ" : "Doctor (PhD)"}</option>
                        <option value="TS. GVC">TS. GVC</option>
                        <option value="PGS.TS">PGS.TS</option>
                        <option value="GS.TS">GS.TS</option>
                      </select>
                    </div>
                  </div>

                  {/* Row 4: Học hàm & Chức vụ cán bộ */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Học hàm" : "Academic Rank"}
                      </label>
                      <input
                        type="text"
                        value={addForm.academic_rank ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, academic_rank: e.target.value })}
                        placeholder={locale === "vi" ? "VD: Giáo sư, Phó Giáo sư" : "e.g. Professor, Associate Professor"}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Chức vụ cán bộ" : "Position"}
                      </label>
                      <input
                        type="text"
                        value={addForm.position ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, position: e.target.value })}
                        placeholder={locale === "vi" ? "VD: Hiệu trưởng, Trưởng khoa, Trưởng bộ môn" : "e.g. Rector, Dean, Department Head"}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>
                  </div>

                  {/* Row 5: Chuyên ngành & Giới tính */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Chuyên ngành" : "Specialization"}
                      </label>
                      <input
                        type="text"
                        value={addForm.specialization ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, specialization: e.target.value })}
                        placeholder={locale === "vi" ? "VD: Khoa học máy tính, Kỹ thuật phần mềm" : "e.g. Computer Science, Software Engineering"}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Giới tính" : "Gender"}
                      </label>
                      <select
                        value={addForm.gender ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, gender: e.target.value })}
                        className="h-10 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer shadow-2xs"
                      >
                        <option value="">{locale === "vi" ? "Chưa cập nhật" : "Not specified"}</option>
                        <option value="Nam">{locale === "vi" ? "Nam" : "Male"}</option>
                        <option value="Nữ">{locale === "vi" ? "Nữ" : "Female"}</option>
                        <option value="Khác">{locale === "vi" ? "Khác" : "Other"}</option>
                      </select>
                    </div>
                  </div>

                  {/* Row 6: Ngày sinh & Số điện thoại */}
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Ngày sinh" : "Date of Birth"}
                      </label>
                      <input
                        type="date"
                        value={addForm.date_of_birth ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, date_of_birth: e.target.value })}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1.5">
                        {locale === "vi" ? "Số điện thoại" : "Phone"}
                      </label>
                      <input
                        type="tel"
                        value={addForm.phone ?? ""}
                        onChange={(e) => setAddForm({ ...addForm, phone: e.target.value })}
                        placeholder={locale === "vi" ? "VD: 0912345678" : "e.g. 0912345678"}
                        className="h-10 w-full rounded-[5px] border border-slate-200 px-3.5 text-xs text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 shadow-2xs"
                      />
                    </div>
                  </div>

                </div>

                {/* Footer */}
                <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 bg-slate-50/50 px-5 py-3.5 shrink-0">
                  <button
                    type="button"
                    disabled={isSubmitting}
                    onClick={() => setIsAddModalOpen(false)}
                    className={buttonClass("secondary")}
                  >
                    {t.common.cancel}
                  </button>
                  <button
                    type="submit"
                    disabled={isSubmitting}
                    className={buttonClass("primary")}
                  >
                    {isSubmitting ? (
                      <>
                        <div className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                        <span>{locale === "vi" ? "Đang lưu..." : "Saving..."}</span>
                      </>
                    ) : (
                      <span>{locale === "vi" ? "Tạo giảng viên" : "Create Lecturer"}</span>
                    )}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </ModalPortal>
      )}

      {/* ====================================================================== */}
      {/* MODAL 2: CHI TIẾT & HIỆU CHỈNH GIẢNG VIÊN */}
      {/* ====================================================================== */}
      {isDetailModalOpen && selectedLecturer && (
        <ModalPortal>
          <div className="fixed inset-x-0 top-16 bottom-0 md:left-[var(--app-sidebar-w)] z-50 flex items-center justify-center overflow-hidden bg-black/60 p-4 modal-backdrop-in transition-[left] duration-200 ease-out">
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="lecturer-detail-title"
              className="flex h-full w-full flex-col overflow-hidden rounded-card border border-blue-200 bg-white shadow-2xl modal-panel-in"
            >
              <div className="flex shrink-0 items-start justify-between gap-4 bg-blue-50 border-b border-blue-100 px-4 py-4 sm:px-6">
                <div className="min-w-0">
                  <h3 id="lecturer-detail-title" className="text-base font-bold text-[#2f4ea6] sm:text-lg">
                    {locale === "vi" ? "Chi tiết Hồ sơ Giảng viên" : "Lecturer Profile Details"}
                  </h3>
                  <p className="mt-0.5 break-all text-[14px] font-mono text-slate-400">
                    ID: {selectedLecturer.id}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={isDetailBusy}
                  onClick={closeDetailModal}
                  className="shrink-0 rounded-[5px] p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors cursor-pointer disabled:opacity-50"
                  aria-label={t.common.cancel}
                >
                  <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>

              <form ref={detailFormRef} onSubmit={handleEditSubmit} className="flex min-h-0 flex-1 flex-col text-[14px]">
                <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overflow-x-hidden overscroll-y-contain px-4 py-4 [scrollbar-gutter:stable] [overflow-anchor:none] sm:px-6">
                  {!selectedLecturer.is_active && selectedLecturer.merged_into_id && (
                    <div className="rounded-[5px] border border-slate-300 bg-slate-50 p-3.5 text-[14px] text-slate-700">
                      <strong className="font-bold">{locale === "vi" ? "Hồ sơ đã được gộp" : "Merged profile"}:</strong>{" "}
                      {locale === "vi" ? "hồ sơ này trùng người với " : "this profile duplicates "}
                      <span className="font-semibold">{selectedLecturer.merged_into_name}</span> ({selectedLecturer.merged_into_email}).
                      {locale === "vi" ? " Mọi đề xuất đối sánh và ID Scopus hãy xử lý ở hồ sơ chính." : " Handle proposals and Scopus IDs on the kept profile."}
                    </div>
                  )}

                  {selectedLecturer.is_active && !selectedLecturer.account && (
                    <section className="rounded-[5px] border border-slate-200 bg-white">
                      <button
                        type="button"
                        disabled={isDetailBusy}
                        onClick={() => setMergeOpen((open) => !open)}
                        className="flex w-full items-center justify-between px-3 py-2.5 text-left font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-60 sm:px-4"
                      >
                        <span>{locale === "vi" ? "Hồ sơ này là bản trùng của một hồ sơ khác?" : "Is this a duplicate of another profile?"}</span>
                        <span className="text-brand">{mergeOpen ? (locale === "vi" ? "Thu gọn" : "Collapse") : (locale === "vi" ? "Gộp hồ sơ" : "Merge")}</span>
                      </button>
                      {mergeOpen && (
                        <div className="space-y-3 border-t border-slate-200 px-3 py-3 sm:px-4">
                          <p className="text-slate-600">
                            {locale === "vi"
                              ? "Cùng một người nhập hai lần với hai email? Gộp HỒ SƠ NÀY vào hồ sơ chính: các đề xuất đối sánh đang chờ của hồ sơ này được đóng (kèm lý do), ORCID chuyển sang hồ sơ chính nếu chưa có, và hồ sơ này ngừng hoạt động. Không xóa dữ liệu; không gộp được nếu hồ sơ này đã có tài khoản hoặc ID Scopus đã duyệt."
                              : "Same person imported twice under two emails? Merge THIS profile into the kept one: its pending proposals are closed (with a reason), its ORCID moves to the kept profile if that has none, and this profile becomes inactive. Nothing is deleted; blocked if this profile has an account or approved Scopus IDs."}
                          </p>
                          <div>
                            <label htmlFor="merge-email" className="mb-1 block font-semibold text-slate-700">
                              {locale === "vi" ? "Email hồ sơ chính (giữ lại)" : "Email of the profile to keep"}
                            </label>
                            <input
                              id="merge-email"
                              type="email"
                              value={mergeEmail}
                              disabled={mergeBusy}
                              onChange={(e) => setMergeEmail(e.target.value)}
                              placeholder="nthuong@ictu.edu.vn"
                              className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                            />
                          </div>
                          <div>
                            <label htmlFor="merge-reason" className="mb-1 block font-semibold text-slate-700">
                              {locale === "vi" ? "Lý do / căn cứ" : "Reason / evidence"}
                            </label>
                            <input
                              id="merge-reason"
                              type="text"
                              value={mergeReason}
                              disabled={mergeBusy}
                              onChange={(e) => setMergeReason(e.target.value)}
                              placeholder={locale === "vi" ? "VD: Cùng ORCID trên DSpace, cùng người nhập 2 email" : "e.g. Same ORCID on DSpace, imported under two emails"}
                              className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                            />
                          </div>
                          {mergeError && <p role="alert" className="font-medium text-rose-600">{mergeError}</p>}
                          <Button type="button" variant="danger" onClick={() => void handleMerge()} loading={mergeBusy} disabled={mergeBusy}>
                            {locale === "vi" ? "Gộp hồ sơ này vào hồ sơ chính" : "Merge into the kept profile"}
                          </Button>
                        </div>
                      )}
                    </section>
                  )}

                  {/* Warning Notice Banner */}
                  {selectedLecturer.has_warning && (
                    <div className="rounded-[5px] border border-amber-200 bg-amber-50 p-3.5 text-[14px] text-amber-900 flex items-start gap-2.5">
                      <svg className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                      </svg>
                      <div>
                        <strong className="font-bold">{locale === "vi" ? "Hồ sơ cần được rà soát" : "Profile needs review"}:</strong>{" "}
                        <span>{selectedLecturer.warning_reason || (locale === "vi" ? "Tên giảng viên bị trùng và chưa có đủ thông tin để xác định hồ sơ." : "The lecturer name is duplicated and the profile lacks enough identifying information.")}</span>
                        <p className="mt-1 text-[14px] text-amber-700">
                          {locale === "vi"
                            ? "Vui lòng kiểm tra và cập nhật email hoặc thông tin nhận diện. Cảnh báo sẽ tự động được gỡ bỏ khi dữ liệu không còn trùng."
                            : "Review and update the email or identifying information. The warning will clear automatically once the data is no longer duplicated."}
                        </p>
                      </div>
                    </div>
                  )}

                  <section>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div>
                        <label htmlFor="edit-full-name" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Họ và tên" : "Full Name"} <span className="text-rose-500">*</span>
                        </label>
                        <input
                          id="edit-full-name"
                          type="text"
                          required
                          disabled={isDetailBusy}
                          value={editForm.full_name}
                          onChange={(e) => setEditForm({ ...editForm, full_name: e.target.value })}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-email" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Email đơn vị" : "Institutional Email"}
                        </label>
                        <input
                          id="edit-email"
                          type="email"
                          disabled={isDetailBusy}
                          value={editForm.email}
                          onChange={(e) => setEditForm({ ...editForm, email: e.target.value })}
                          placeholder={selectedLecturer.institutional_email || "example@ictu.edu.vn"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-degree" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Học vị" : "Academic Degree"}
                        </label>
                        <input
                          id="edit-degree"
                          type="text"
                          disabled={isDetailBusy}
                          value={editForm.academic_degree}
                          onChange={(e) => setEditForm({ ...editForm, academic_degree: e.target.value })}
                          placeholder={locale === "vi" ? "VD: Thạc sĩ, Tiến sĩ, Cử nhân" : "e.g. Master's, PhD, Bachelor's"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-rank" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Học hàm" : "Academic Rank"}
                        </label>
                        <input
                          id="edit-rank"
                          type="text"
                          disabled={isDetailBusy}
                          value={editForm.academic_rank}
                          onChange={(e) => setEditForm({ ...editForm, academic_rank: e.target.value })}
                          placeholder={locale === "vi" ? "VD: Giáo sư, Phó Giáo sư" : "e.g. Professor, Associate Professor"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-position" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Chức vụ cán bộ" : "Position"}
                        </label>
                        <input
                          id="edit-position"
                          type="text"
                          disabled={isDetailBusy}
                          value={editForm.position}
                          onChange={(e) => setEditForm({ ...editForm, position: e.target.value })}
                          placeholder={locale === "vi" ? "VD: Hiệu trưởng, Trưởng khoa, Trưởng bộ môn" : "e.g. Rector, Dean, Department Head"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-specialization" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Chuyên ngành" : "Specialization"}
                        </label>
                        <input
                          id="edit-specialization"
                          type="text"
                          disabled={isDetailBusy}
                          value={editForm.specialization}
                          onChange={(e) => setEditForm({ ...editForm, specialization: e.target.value })}
                          placeholder={locale === "vi" ? "VD: Khoa học máy tính, Kỹ thuật phần mềm" : "e.g. Computer Science, Software Engineering"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-gender" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Giới tính" : "Gender"}
                        </label>
                        <select
                          id="edit-gender"
                          disabled={isDetailBusy}
                          value={editForm.gender}
                          onChange={(e) => setEditForm({ ...editForm, gender: e.target.value })}
                          className="h-9 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        >
                          <option value="">{locale === "vi" ? "Chưa cập nhật" : "Not specified"}</option>
                          <option value="Nam">{locale === "vi" ? "Nam" : "Male"}</option>
                          <option value="Nữ">{locale === "vi" ? "Nữ" : "Female"}</option>
                          <option value="Khác">{locale === "vi" ? "Khác" : "Other"}</option>
                        </select>
                      </div>

                      <div>
                        <label htmlFor="edit-dob" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Ngày sinh" : "Date of Birth"}
                        </label>
                        <input
                          id="edit-dob"
                          type="date"
                          disabled={isDetailBusy}
                          value={editForm.date_of_birth}
                          onChange={(e) => setEditForm({ ...editForm, date_of_birth: e.target.value })}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-phone" className="mb-1 block font-semibold text-slate-700">
                          {locale === "vi" ? "Số điện thoại" : "Phone"}
                        </label>
                        <input
                          id="edit-phone"
                          type="tel"
                          disabled={isDetailBusy}
                          value={editForm.phone}
                          onChange={(e) => setEditForm({ ...editForm, phone: e.target.value })}
                          placeholder={locale === "vi" ? "VD: 0912345678" : "e.g. 0912345678"}
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                      </div>

                      <div>
                        <label htmlFor="edit-orcid" className="mb-1 flex items-center gap-2 font-semibold text-slate-700">
                          <span>ORCID</span>
                          {/^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/.test(editForm.orcid.trim()) && (
                            <a
                              href={`https://orcid.org/${editForm.orcid.trim()}`}
                              target="_blank"
                              rel="noreferrer"
                              className="font-normal text-[#3A5FC3] hover:underline"
                            >
                              {locale === "vi" ? "Mở trên orcid.org ↗" : "Open on orcid.org ↗"}
                            </a>
                          )}
                        </label>
                        <input
                          id="edit-orcid"
                          type="text"
                          inputMode="text"
                          maxLength={19}
                          disabled={isDetailBusy}
                          value={editForm.orcid}
                          onChange={(e) => setEditForm({ ...editForm, orcid: e.target.value })}
                          placeholder="0000-0000-0000-0000"
                          className="h-9 w-full rounded-[5px] border border-slate-200 px-3 font-mono text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:bg-slate-50"
                        />
                        <p className="mt-1 text-[13px] text-slate-500">
                          {locale === "vi"
                            ? "Mã định danh nhà khoa học, mỗi người một mã. Nếu báo trùng, rất có thể hồ sơ này bị nhập hai lần."
                            : "Researcher identifier, one per person. A duplicate error usually means this profile was imported twice."}
                        </p>
                      </div>
                    </div>

                    <dl className="mt-3">
                      <dt className="mb-1 font-semibold text-slate-600">{t.approvalQueue.fieldUnit}</dt>
                      <dd className="break-words text-slate-800">
                        {Array.from(new Set([
                          selectedLecturer.faculty?.trim(),
                          selectedLecturer.department?.trim(),
                        ].filter(Boolean))).join(" - ") || t.common.noData}
                      </dd>
                    </dl>

                    {selectedLecturer.profile_url && (
                      <div className="mt-3">
                        <span className="font-semibold text-slate-600 block mb-1">
                          {locale === "vi" ? "Trang hồ sơ nguồn:" : "Source Profile URL:"}
                        </span>
                        <a
                          href={selectedLecturer.profile_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-[#3A5FC3] hover:underline break-all text-[14px] inline-flex items-center gap-1"
                        >
                          <span>{selectedLecturer.profile_url}</span>
                          <svg className="h-3 w-3 inline" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                          </svg>
                        </a>
                      </div>
                    )}

                    <ScopusIdentitiesSummary ref={scopusEditorRef} key={selectedLecturer.id} lecturerId={selectedLecturer.id} disabled={isDetailBusy} />
                    <LecturerPublicationStatistics key={`stats-${selectedLecturer.id}`} lecturerId={selectedLecturer.id} />

                    {editError && <p className="mt-2 text-[14px] font-medium text-rose-600">{editError}</p>}
                  </section>

                  <section
                    aria-labelledby="system-account-heading"
                    className="overflow-hidden rounded-[5px] border border-slate-200 bg-white text-[14px] leading-5"
                    onInvalidCapture={() => {
                      // Reveal required fields before the browser focuses an invalid input.
                      flushSync(() => setIsAccountExpanded(true));
                    }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-4">
                      <h4 id="system-account-heading" className="min-w-0 font-bold text-slate-700">
                        {t.lecturers.account.title}
                      </h4>
                      <button
                        type="button"
                        aria-expanded={isAccountExpanded}
                        aria-controls="system-account-details"
                        onClick={() => setIsAccountExpanded((expanded) => !expanded)}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-[5px] px-2 py-1 font-semibold text-brand hover:bg-brand-subtle focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand"
                      >
                        {isAccountExpanded ? t.lecturers.account.collapse : t.lecturers.account.expand}
                        <svg aria-hidden="true" className={`h-4 w-4 transition-transform ${isAccountExpanded ? "rotate-180" : ""}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                          <path strokeLinecap="round" strokeLinejoin="round" d="m6 9 6 6 6-6" />
                        </svg>
                      </button>
                    </div>
                    <div className="px-3 pb-3 sm:px-4" aria-live="polite">
                      {selectedLecturer.account ? (
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                          <span className="min-w-0 break-all font-semibold text-slate-700">{selectedLecturer.account.email}</span>
                          <span className="text-slate-500">{getAccountRoleLabel(selectedLecturer.account.role)}</span>
                          <span className={`rounded-[5px] border px-2 py-0.5 font-semibold ${selectedLecturer.account.is_active ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700"}`}>
                            {selectedLecturer.account.is_active ? t.lecturers.active : t.lecturers.inactive}
                          </span>
                        </div>
                      ) : (
                        <p className={grantAccount ? "font-medium text-amber-700" : "text-slate-500"}>
                          {grantAccount ? t.lecturers.account.pending : t.lecturers.account.empty}
                        </p>
                      )}
                    </div>

                    <div id="system-account-details" hidden={!isAccountExpanded} className="border-t border-slate-200 px-3 py-3 sm:px-4">
                      {selectedLecturer.account ? (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div className="rounded-[5px] bg-slate-50 p-3">
                              <span className="font-semibold text-slate-500 block text-[14px]">{locale === "vi" ? "Email đăng nhập" : "Login email"}</span>
                              <span className="font-bold text-slate-800 mt-0.5 block">{selectedLecturer.account.email}</span>
                            </div>
                            <div className="rounded-[5px] bg-slate-50 p-3">
                              <label htmlFor="edit-account-role" className="font-semibold text-slate-500 block text-[14px]">
                                {locale === "vi" ? "Vai trò" : "Role"}
                              </label>
                              <select
                                id="edit-account-role"
                                value={grantRole}
                                disabled={isDetailBusy}
                                onChange={(event) => setGrantRole(event.target.value)}
                                className="mt-1 h-8 w-full rounded-[5px] border border-slate-200 bg-white px-2 text-[14px] font-bold text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 disabled:cursor-not-allowed disabled:bg-slate-100"
                              >
                                <option value="LECTURER">{locale === "vi" ? "Giảng viên" : "Lecturer"}</option>
                                <option value="ADMIN">{locale === "vi" ? "Quản trị viên" : "Administrator"}</option>
                                <option value="REVIEWER">{locale === "vi" ? "Người duyệt" : "Reviewer"}</option>
                              </select>
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center justify-between gap-2 rounded-[5px] bg-slate-50 px-3 py-2.5">
                            <span className="font-semibold text-slate-600">{locale === "vi" ? "Phương thức đăng nhập" : "Login method"}</span>
                            <span className="flex flex-wrap justify-end gap-1.5">
                              {selectedLecturer.account?.has_password && (
                                <span className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 py-0.5 text-sm font-semibold text-slate-500">
                                  Email
                                </span>
                              )}
                              {selectedLecturer.account?.google_linked && (
                                <span className="inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border border-slate-300 bg-white px-2.5 py-0.5 text-sm font-semibold text-slate-500">
                                  Google
                                </span>
                              )}
                            </span>
                          </div>

                          <div className="flex flex-wrap items-center justify-between gap-2 rounded-[5px] bg-slate-50 px-3 py-2.5">
                            <span className="font-semibold text-slate-600">{locale === "vi" ? "Trạng thái tài khoản" : "Account status"}</span>
                            {/* Same status label as the "Trạng thái" column of the list. */}
                            <span
                              className={`inline-flex w-32 items-center justify-center whitespace-nowrap rounded-[5px] border px-2.5 py-0.5 text-[14px] font-bold ${
                                selectedLecturer.account.is_active
                                  ? "border-emerald-400 bg-white text-emerald-600"
                                  : "border-rose-300 bg-white text-rose-700"
                              }`}
                            >
                              {selectedLecturer.account.is_active
                                ? (locale === "vi" ? "Hoạt động" : "Active")
                                : (locale === "vi" ? "Đã khóa" : "Locked")}
                            </span>
                          </div>

                          <div>
                            <label htmlFor="new-password" className="mb-1 block font-semibold text-slate-700">
                              {locale === "vi" ? "Mật khẩu mới" : "New password"}
                            </label>
                            <div className="relative">
                              <input
                                id="new-password"
                                type={showNewPassword ? "text" : "password"}
                                minLength={8}
                                autoComplete="new-password"
                                disabled={isDetailBusy || isCurrentAccount}
                                value={newPassword}
                                onChange={(event) => {
                                  setNewPassword(event.target.value);
                                  if (passwordError) setPasswordError("");
                                }}
                                placeholder={locale === "vi" ? "Nhập mật khẩu mới" : "Enter new password"}
                                className={`h-9 w-full rounded-[5px] border px-3 pr-10 text-slate-800 focus:outline-none focus:ring-2 disabled:bg-slate-50 ${
                                  passwordError
                                    ? "border-rose-400 focus:border-rose-500 focus:ring-rose-500/20"
                                    : "border-slate-200 focus:border-[#3A5FC3] focus:ring-[#3A5FC3]/20"
                                }`}
                              />
                              <button
                                type="button"
                                disabled={isDetailBusy || isCurrentAccount}
                                onClick={() => setShowNewPassword((visible) => !visible)}
                                aria-label={
                                  showNewPassword
                                    ? (locale === "vi" ? "Ẩn mật khẩu" : "Hide password")
                                    : (locale === "vi" ? "Hiện mật khẩu" : "Show password")
                                }
                                className="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-slate-400 hover:text-slate-600 disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer"
                              >
                                {showNewPassword ? (
                                  <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M3 3l18 18M10.6 10.6a2 2 0 002.8 2.8M9.9 4.2A10.7 10.7 0 0112 4c5 0 9 4 10 8a11.8 11.8 0 01-2.1 4.1M6.2 6.2A11.8 11.8 0 002 12c1 4 5 8 10 8a10.7 10.7 0 005.1-1.3" />
                                  </svg>
                                ) : (
                                  <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" d="M2.5 12S6 5 12 5s9.5 7 9.5 7S18 19 12 19s-9.5-7-9.5-7z" />
                                    <circle cx="12" cy="12" r="3" strokeWidth="1.8" />
                                  </svg>
                                )}
                              </button>
                            </div>
                            {passwordError && (
                              <p className="mt-1 text-[14px] font-medium text-rose-600">{passwordError}</p>
                            )}
                          </div>

                          {isCurrentAccount && (
                            <p className="mt-2 text-[14px] font-medium text-amber-700">
                              {locale === "vi"
                                ? "Không thể khóa hoặc đặt lại mật khẩu tài khoản đang sử dụng."
                                : "The account currently signed in cannot be locked or have its password reset."}
                            </p>
                          )}

                          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                            <Button
                              type="button"
                              disabled={isDetailBusy || isCurrentAccount}
                              onClick={requestPasswordReset}
                              variant="secondary"
                              className="!text-[14px]"
                            >
                              {locale === "vi" ? "Đặt lại mật khẩu" : "Reset password"}
                            </Button>
                            {selectedLecturer.account.role === "LECTURER" && (
                              <Button
                                type="button"
                                disabled={isDetailBusy || isCurrentAccount}
                                onClick={() => setConfirmAction("clear")}
                                variant="danger"
                                className="!text-[14px]"
                              >
                                {locale === "vi" ? "Reset về chưa có tài khoản" : "Reset to no account"}
                              </Button>
                            )}
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <label className="flex items-center gap-2 cursor-pointer font-semibold text-slate-700">
                            <input
                              type="checkbox"
                              checked={grantAccount}
                              onChange={(e) => setGrantAccount(e.target.checked)}
                              disabled={isDetailBusy}
                              className="h-4 w-4 rounded border-violet-300 text-violet-600 focus:ring-violet-500 cursor-pointer"
                            />
                            <span>{t.lecturers.account.enableGrant}</span>
                          </label>

                          {grantAccount && (
                            <div className="space-y-3">
                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                <div>
                                  <label htmlFor="grant-account-email" className="block font-semibold text-slate-700 mb-1">
                                    {t.lecturers.account.loginEmail} <span className="text-rose-500">*</span>
                                  </label>
                                  <input
                                    id="grant-account-email"
                                    type="email"
                                    required={grantAccount}
                                    disabled={isDetailBusy}
                                    value={grantEmail}
                                    onChange={(e) => setGrantEmail(e.target.value)}
                                    placeholder="example@ictu.edu.vn"
                                    className="h-9 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
                                  />
                                </div>
                                <div>
                                  <label htmlFor="grant-account-password" className="block font-semibold text-slate-700 mb-1">
                                    {t.lecturers.account.initialPassword} <span className="text-rose-500">*</span>
                                  </label>
                                  <input
                                    id="grant-account-password"
                                    type="password"
                                    autoComplete="new-password"
                                    required={grantAccount}
                                    disabled={isDetailBusy}
                                    minLength={8}
                                    value={grantPassword}
                                    onChange={(e) => setGrantPassword(e.target.value)}
                                    placeholder={t.lecturers.account.passwordPlaceholder}
                                    className="h-9 w-full rounded-[5px] border border-slate-200 bg-white px-3 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20"
                                  />
                                </div>
                              </div>
                              <div>
                                <label htmlFor="grant-account-role" className="block font-semibold text-slate-700 mb-1">
                                  {t.lecturers.account.role}
                                </label>
                                <select
                                  id="grant-account-role"
                                  value={grantRole}
                                  disabled={isDetailBusy}
                                  onChange={(e) => setGrantRole(e.target.value)}
                                  className="h-9 w-full rounded-[5px] border border-slate-200 bg-white px-2.5 text-slate-800 focus:border-[#3A5FC3] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 cursor-pointer"
                                >
                                  <option value="LECTURER">{locale === "vi" ? "Giảng viên" : "Lecturer"}</option>
                                  <option value="ADMIN">{locale === "vi" ? "Quản trị viên" : "Administrator"}</option>
                                  <option value="REVIEWER">{locale === "vi" ? "Người duyệt" : "Reviewer"}</option>
                                </select>
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </section>
                </div>

                <div className="flex shrink-0 items-center justify-between gap-2 border-t border-slate-100 bg-white px-4 py-3 sm:px-6">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isDetailBusy}
                      onClick={() => setIsDeleteModalOpen(true)}
                      className={`${buttonClass("danger")} !text-[14px]`}
                    >
                      {locale === "vi" ? "Xóa giảng viên" : "Delete"}
                    </button>
                    {selectedLecturer.account && !isCurrentAccount && (
                      <Button
                        type="button"
                        disabled={isDetailBusy}
                        onClick={() => setConfirmAction(selectedLecturer.account?.is_active ? "lock" : "unlock")}
                        variant={selectedLecturer.account.is_active ? "danger" : "primary"}
                        className="!text-[14px]"
                      >
                        {selectedLecturer.account.is_active
                          ? (locale === "vi" ? "Khóa tài khoản" : "Lock account")
                          : (locale === "vi" ? "Mở khóa tài khoản" : "Unlock account")}
                      </Button>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isDetailBusy}
                      onClick={closeDetailModal}
                      className={`${buttonClass("secondary")} !text-[14px]`}
                    >
                      {t.common.close}
                    </button>
                    <button
                      type="submit"
                      disabled={isDetailBusy}
                      className={`${buttonClass("primary")} !text-[14px]`}
                    >
                      {detailAction === "save" && (
                        <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white border-t-transparent" />
                      )}
                      <span>{detailAction === "save" ? t.common.processing : (locale === "vi" ? "Lưu thay đổi" : "Save changes")}</span>
                    </button>
                  </div>
                </div>
              </form>
            </div>
          </div>
        </ModalPortal>
      )}

      <ConfirmModal
        open={isScopusReasonOpen && isDetailModalOpen}
        title={t.lecturers.scopus.reasonDialogTitle}
        autoFocusConfirm={false}
        variant="primary"
        confirmLabel={t.common.save}
        cancelLabel={t.common.close}
        confirmDisabled={!scopusSaveReason.trim()}
        description={
          <div className="space-y-2 text-[14px]">
            <label htmlFor="scopus-save-reason" className="block font-semibold text-slate-700">
              {t.lecturers.scopus.reasonLabel}
            </label>
            <textarea
              id="scopus-save-reason"
              autoFocus
              aria-required="true"
              rows={3}
              maxLength={4000}
              value={scopusSaveReason}
              onChange={(event) => setScopusSaveReason(event.target.value)}
              placeholder={t.lecturers.scopus.reasonPlaceholder}
              className="block w-full resize-y rounded-[5px] border border-slate-200 bg-white px-3 py-2 text-slate-800 focus:border-brand focus:outline-none"
            />
          </div>
        }
        onCancel={() => {
          setIsScopusReasonOpen(false);
          requestAnimationFrame(() => detailFormRef.current?.querySelector<HTMLButtonElement>('button[type="submit"]')?.focus());
        }}
        onConfirm={() => {
          setIsScopusReasonOpen(false);
          detailFormRef.current?.requestSubmit();
        }}
      />

      <ConfirmModal
        open={confirmAction !== null}
        title={
          confirmAction === "clear"
            ? (locale === "vi" ? "Reset về chưa có tài khoản?" : "Remove the account?")
            : confirmAction === "lock"
            ? (locale === "vi" ? "Khóa tài khoản?" : "Lock account?")
            : confirmAction === "unlock"
              ? (locale === "vi" ? "Mở khóa tài khoản?" : "Unlock account?")
              : (locale === "vi" ? "Đặt lại mật khẩu?" : "Reset password?")
        }
        description={
          confirmAction === "clear"
            ? (locale === "vi"
                ? "Tài khoản đăng nhập của giảng viên này sẽ bị xóa và họ bị đăng xuất; hồ sơ và dữ liệu giữ nguyên, trạng thái về \"Chưa có tài khoản\". Có thể cấp lại sau."
                : "The login account is deleted and the user is signed out; the profile and data stay and return to \"No account\". An account can be granted again later.")
            : confirmAction === "lock"
            ? (locale === "vi"
                ? "Người dùng sẽ không thể đăng nhập cho đến khi tài khoản được mở khóa."
                : "The user will not be able to sign in until the account is unlocked.")
            : confirmAction === "unlock"
              ? (locale === "vi"
                  ? "Người dùng sẽ có thể đăng nhập lại bằng thông tin đăng nhập hiện tại."
                  : "The user will be able to sign in again with their current credentials.")
              : (locale === "vi"
                  ? "Mật khẩu đăng nhập hiện tại của người dùng sẽ không còn hiệu lực."
                  : "The user's current login password will no longer be valid.")
        }
        confirmLabel={
          confirmAction === "clear"
            ? (locale === "vi" ? "Xóa tài khoản" : "Remove account")
            : confirmAction === "lock"
            ? (locale === "vi" ? "Khóa tài khoản" : "Lock account")
            : confirmAction === "unlock"
              ? (locale === "vi" ? "Mở khóa tài khoản" : "Unlock account")
              : (locale === "vi" ? "Đặt lại mật khẩu" : "Reset password")
        }
        variant={confirmAction === "unlock" ? "primary" : "danger"}
        loading={isDetailBusy && detailAction !== "save"}
        onConfirm={handleSecurityAction}
        onCancel={() => {
          if (!isDetailBusy) setConfirmAction(null);
        }}
      />

      {/* ====================================================================== */}
      {/* MODAL 3: XÁC NHẬN XÓA GIẢNG VIÊN (CONFIRM MODAL) */}
      {/* ====================================================================== */}
      <ConfirmModal
        open={isDeleteModalOpen && selectedLecturer !== null}
        title={locale === "vi" ? "Xóa giảng viên?" : "Delete lecturer?"}
        description={
          <span>
            {locale === "vi"
              ? "Hồ sơ giảng viên sẽ bị xóa khỏi dữ liệu hiện tại nếu không có liên kết phụ thuộc. Lịch sử truy vết của hệ thống vẫn được giữ."
              : "The lecturer profile will be removed from active data if no dependencies exist. Audit history will remain intact."}
            {selectedLecturer && (
              <span className="mt-2 block font-semibold text-slate-800">
                {selectedLecturer.full_name} {selectedLecturer.staff_code ? `(${selectedLecturer.staff_code})` : ""}
              </span>
            )}
          </span>
        }
        confirmLabel={locale === "vi" ? "Xóa" : "Delete"}
        cancelLabel={t.common.cancel}
        variant="danger"
        loading={isSubmitting}
        onConfirm={handleDeleteConfirm}
        onCancel={() => {
          if (!isSubmitting) {
            setIsDeleteModalOpen(false);
            setSelectedLecturer(null);
          }
        }}
      />
    </div>
  );
}
