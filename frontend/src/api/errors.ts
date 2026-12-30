/** Safe helpers for the backend's stable `{ detail, code }` error contract. */

import { ApiError } from "./client";
import { pickLang } from "../utils/uiLocale";

const CODE_MESSAGES: Readonly<Record<string, readonly [vi: string, en: string]>> = {
  INVALID_CREDENTIALS: ["Email hoặc mật khẩu không đúng.", "Incorrect email or password."],
  TOO_MANY_LOGIN_ATTEMPTS: [
    "Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau ít phút.",
    "Too many failed sign-in attempts. Please try again in a few minutes.",
  ],
  ACCOUNT_LOCKED: ["Tài khoản đang bị khóa.", "This account is locked."],
  PASSWORD_RESET_BY_ADMIN: [
    "Thông tin đăng nhập đã được quản trị viên thay đổi.",
    "Your sign-in details were changed by an administrator.",
  ],
  SESSION_REVOKED: [
    "Phiên đăng nhập đã thay đổi. Vui lòng đăng nhập lại.",
    "Your session has changed. Please sign in again.",
  ],
  VERSION_CONFLICT: [
    "Dữ liệu đã thay đổi. Vui lòng tải lại thông tin mới nhất.",
    "The data has changed. Please reload the latest version.",
  ],
  CANNOT_LOCK_CURRENT_USER: ["Không thể khóa tài khoản đang sử dụng.", "You cannot lock the account you are using."],
  CANNOT_RESET_CURRENT_USER: [
    "Không thể đặt lại mật khẩu quản trị viên đang sử dụng từ màn hình này.",
    "You cannot reset the password of the administrator account you are using from this screen.",
  ],
  SYSTEM_RESET_DISABLED: ["Chức năng đặt lại hệ thống đang tắt.", "System reset is disabled."],
  SYSTEM_RESET_IN_PROGRESS: [
    "Một yêu cầu reset khác đang chạy. Chưa có dữ liệu nào bị xóa.",
    "Another reset is already running. Nothing has been deleted.",
  ],
  SYSTEM_RESET_JOBS_RUNNING: [
    "Đang có tác vụ nhập, chuẩn hóa, đối sánh hoặc thu thập đơn vị chưa kết thúc (kể cả tác vụ tồn đọng lâu). Đợi tác vụ xong hoặc hủy tác vụ rồi thử lại; chưa có dữ liệu nào bị xóa.",
    "An import, normalization, matching or affiliation job has not finished (including long-stalled ones). Wait for it to finish or cancel it, then try again; nothing has been deleted.",
  ],
  SYSTEM_RESET_BACKUP_FAILED: [
    "Không tạo được bản sao lưu trước khi reset nên đã dừng. Chưa có dữ liệu nào bị xóa.",
    "The backup required before a reset could not be written, so the reset stopped. Nothing has been deleted.",
  ],
};

export function getApiErrorCode(error: unknown): string | undefined {
  return error instanceof ApiError ? error.code : undefined;
}

export function getApiErrorDetail(error: unknown): string | undefined {
  return error instanceof ApiError ? error.detail : undefined;
}

export function hasApiErrorCode(error: unknown, code: string): boolean {
  return getApiErrorCode(error) === code;
}

export function getApiErrorMessage(
  error: unknown,
  fallbackMessage = pickLang("Có lỗi xảy ra. Vui lòng thử lại sau.", "Something went wrong. Please try again later."),
): string {
  if (error instanceof ApiError) {
    if (error.code && CODE_MESSAGES[error.code]) {
      const [vi, en] = CODE_MESSAGES[error.code];
      return pickLang(vi, en);
    }

    if (error.status === 401) {
      return pickLang("Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.", "Your session has expired. Please sign in again.");
    }
    if (error.status === 403) {
      return pickLang("Bạn không có quyền thực hiện thao tác này.", "You do not have permission to do this.");
    }
    if (error.status === 404) {
      return pickLang("Không tìm thấy dữ liệu yêu cầu.", "The requested data was not found.");
    }
    if (error.status >= 500) {
      return pickLang("Máy chủ đang gặp sự cố. Vui lòng thử lại sau.", "The server is having problems. Please try again later.");
    }

    // Validation/business details from 4xx responses are intended for users;
    // server-side 5xx details are deliberately hidden above.
    if (error.status >= 400 && error.status < 500 && error.detail) {
      return error.detail;
    }
  }

  if (error instanceof Error) {
    if (error.name === "TypeError" && error.message.includes("fetch")) {
      return pickLang(
        "Không thể kết nối đến máy chủ. Vui lòng kiểm tra lại kết nối mạng.",
        "Cannot reach the server. Please check your network connection.",
      );
    }
  }

  return fallbackMessage;
}
