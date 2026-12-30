import { pickLang } from "../../utils/uiLocale";
import React, { useEffect, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { getApiErrorCode, getApiErrorMessage } from "../../api/errors";
import { useAuth } from "../../contexts/AuthContext";
import { useToast } from "../../contexts/ToastContext";
import PageLoadingBar from "../../components/PageLoadingBar";

const API_BASE_URL: string = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";

const GOOGLE_ERROR_MESSAGES: Record<string, readonly [vi: string, en: string]> = {
  denied: [
    "Bạn đã hủy đăng nhập bằng Google.",
    "You cancelled signing in with Google.",
  ],
  domain: [
    "Chỉ tài khoản Google @ictu.edu.vn mới được phép đăng nhập.",
    "Only @ictu.edu.vn Google accounts may sign in.",
  ],
  not_lecturer: [
    "Email này chưa có trong danh sách giảng viên của hệ thống. Vui lòng liên hệ quản trị viên.",
    "This email is not in the system's lecturer list. Please contact an administrator.",
  ],
  email_unverified: [
    "Email Google chưa được xác minh.",
    "The Google email address is not verified.",
  ],
  locked: [
    "Tài khoản đang bị khóa. Vui lòng liên hệ quản trị viên.",
    "This account is locked. Please contact an administrator.",
  ],
  state: [
    "Phiên đăng nhập Google đã hết hạn. Vui lòng thử lại.",
    "The Google sign-in session has expired. Please try again.",
  ],
  token_exchange: [
    "Không thể xác thực với Google. Vui lòng thử lại.",
    "Could not authenticate with Google. Please try again.",
  ],
  userinfo: [
    "Không lấy được thông tin tài khoản Google. Vui lòng thử lại.",
    "Could not read the Google account information. Please try again.",
  ],
  network: [
    "Không thể kết nối tới Google. Vui lòng thử lại.",
    "Cannot reach Google. Please try again.",
  ],
  database: [
    "Máy chủ đang gặp sự cố. Vui lòng thử lại sau.",
    "The server is having problems. Please try again later.",
  ],
  conflict: [
    "Có xung đột khi tạo tài khoản. Vui lòng thử lại.",
    "There was a conflict creating the account. Please try again.",
  ],
  missing_code: [
    "Thiếu thông tin xác thực từ Google. Vui lòng thử lại.",
    "Google did not return the sign-in details. Please try again.",
  ],
};

export default function LoginPage() {
  const navigate = useNavigate();
  const { login, isAuthenticated, isLoading: isAuthLoading } = useAuth();
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const [form, setForm] = useState({
    email: "",
    password: "",
  });
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [logoSrc, setLogoSrc] = useState("/logoictu.png");
  const [logoLoaded, setLogoLoaded] = useState(false);

  useEffect(() => {
    const googleError = searchParams.get("google_error");
    if (!googleError) return;
    const known = GOOGLE_ERROR_MESSAGES[googleError];
    toast.error(
      pickLang("Không thể đăng nhập bằng Google", "Could not sign in with Google"),
      known
        ? pickLang(known[0], known[1])
        : pickLang("Đăng nhập bằng Google thất bại. Vui lòng thử lại.", "Google sign-in failed. Please try again."),
    );
    const next = new URLSearchParams(searchParams);
    next.delete("google_error");
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Redirect if already authenticated
  if (isAuthenticated && !isAuthLoading && !loading) {
    return <Navigate to="/home" replace />;
  }

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target;
    setForm((prev) => ({ ...prev, [name]: value }));
    if (errors[name as keyof typeof errors]) {
      setErrors((prev) => ({ ...prev, [name]: undefined }));
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (loading) return;

    const trimmedEmail = form.email.trim();
    const newErrors: { email?: string; password?: string } = {};

    if (!trimmedEmail) {
      newErrors.email = "Vui lòng nhập email.";
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      newErrors.email = "Email không đúng định dạng.";
    }
    // Password accounts are created by ADMIN with any address (D-09); only Google sign-in is
    // limited to the school domain, and that check lives on the server.

    if (!form.password) {
      newErrors.password = "Vui lòng nhập mật khẩu.";
    }

    if (Object.keys(newErrors).length > 0) {
      setErrors(newErrors);
      return;
    }

    setErrors({});
    setLoading(true);

    try {
      await login({
        email: trimmedEmail,
        password: form.password,
      });


      navigate("/home", { replace: true });
      toast.success("Đăng nhập thành công", "Chào mừng bạn quay lại.");
    } catch (err: unknown) {
      const errorCode = getApiErrorCode(err);

      if (err instanceof ApiError) {
        if (errorCode === "ACCOUNT_LOCKED") {
          toast.error(
            "Tài khoản đang bị khóa",
            "Vui lòng liên hệ quản trị viên để được hỗ trợ.",
          );
        } else if (errorCode === "PASSWORD_RESET_BY_ADMIN") {
          toast.warning(
            "Mật khẩu đã được thay đổi",
            "Quản trị viên đã cập nhật thông tin đăng nhập của bạn. Vui lòng liên hệ quản trị viên để nhận mật khẩu mới.",
          );
        } else if (errorCode === "SESSION_REVOKED") {
          toast.warning("Phiên đăng nhập đã thay đổi", "Vui lòng đăng nhập lại.");
        } else if (errorCode === "TOO_MANY_LOGIN_ATTEMPTS") {
          toast.warning(
            "Tạm thời chưa thể đăng nhập",
            err.detail ?? getApiErrorMessage(err),
          );
        } else if (errorCode === "INVALID_CREDENTIALS" || err.status === 401) {
          toast.error("Đăng nhập thất bại", "Email hoặc mật khẩu không đúng.");
        } else if (err.status === 403) {
          toast.error(
            "Không thể đăng nhập",
            "Tài khoản của bạn hiện không có quyền truy cập hệ thống.",
          );
        } else if (err.status >= 500) {
          toast.error(
            "Có lỗi xảy ra",
            "Máy chủ đang gặp sự cố. Vui lòng thử lại sau.",
          );
        } else {
          toast.error(
            "Không thể đăng nhập",
            getApiErrorMessage(err, "Không thể hoàn tất đăng nhập. Vui lòng thử lại."),
          );
        }
      } else {
        toast.error(
          "Không thể kết nối",
          "Không thể kết nối đến máy chủ. Vui lòng kiểm tra kết nối mạng và thử lại.",
        );
      }
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleClick = () => {
    const origin = encodeURIComponent(window.location.origin);
    window.location.href = `${API_BASE_URL}/api/v1/auth/google/login?origin=${origin}`;
  };

  return (
    <>
      <PageLoadingBar showOverlay={false} />
      <main className="flex min-h-[100dvh] items-stretch justify-center overflow-x-hidden bg-white sm:items-center sm:bg-[#eef2f7] sm:px-6 sm:py-10">
      {/* Phone: the white form fills the whole screen; larger screens: a centred card. */}
      <div className="flex w-full max-w-[960px] flex-col justify-center overflow-hidden bg-white sm:block sm:rounded-[5px] sm:border sm:border-slate-200/80 sm:shadow-[0_20px_50px_rgba(15,23,42,0.06)]">
        <div className="grid grid-cols-1 md:grid-cols-2">
          {/* Cột trái: Branding ICTU */}
          <section className="flex flex-col items-center justify-center bg-white px-6 sm:bg-[#fbfcfe] pb-0 pt-6 text-center md:border-r md:border-slate-200/80 md:px-8 md:py-14">
            <div className="relative flex h-16 w-16 items-center justify-center sm:h-28 sm:w-28">
              {!logoLoaded && (
                <div className="absolute inset-0 rounded-full bg-slate-200 shadow-md ring-4 ring-white animate-pulse" />
              )}
              <img
                src={logoSrc}
                alt="Logo Đại học Công nghệ Thông tin & Truyền thông"
                onLoad={() => setLogoLoaded(true)}
                onError={() => {
                  setLogoLoaded(false);
                  if (logoSrc === "/logoictu.png") {
                    setLogoSrc("/assets/logoictu.png");
                  } else if (logoSrc === "/assets/logoictu.png") {
                    setLogoSrc("/assets/ictu.png");
                  } else {
                    setLogoLoaded(true);
                  }
                }}
                className={`h-16 w-16 rounded-full bg-white object-contain sm:h-28 sm:w-28 shadow-md ring-4 ring-white transition-opacity duration-500 ${logoLoaded ? "opacity-100" : "opacity-0"}`}
              />
            </div>

            {/* Phone: logo only. Desktop: the university name stays on one line. */}
            <p className="mt-7 hidden whitespace-nowrap text-[clamp(0.55rem,1.1vw,0.75rem)] font-semibold uppercase leading-relaxed tracking-[0.02em] text-[#334155] md:block">
              ĐẠI HỌC CÔNG NGHỆ THÔNG TIN & TRUYỀN THÔNG THÁI NGUYÊN
            </p>

            <h1 className="brand-title mt-3 hidden font-black uppercase tracking-wide text-[#3A5FC3] md:block">
              CỔNG THÔNG TIN SCOPUS ICTU
            </h1>
          </section>

          {/* Cột phải: Form Đăng nhập */}
          <section className="flex flex-col justify-center bg-white px-5 pb-6 pt-4 sm:p-10 md:p-12">
            <h2 className="text-center text-xl font-bold uppercase tracking-tight text-slate-800 sm:text-2xl md:text-[26px]">
              ĐĂNG NHẬP TÀI KHOẢN
            </h2>

            <form noValidate onSubmit={handleSubmit} className="mt-4 space-y-3 sm:mt-7 sm:space-y-5">
              {/* Trường 1: Email */}
              <div>
                <label
                  htmlFor="email"
                  className="mb-1.5 block text-sm font-semibold text-slate-700 sm:mb-2"
                >
                  Email
                </label>
                <div className="relative">
                  <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3.5 text-slate-400">
                    {/* User Icon */}
                    <svg
                      className="h-5 w-5"
                      fill="none"
                      stroke="currentColor"
                      viewBox="0 0 24 24"
                      xmlns="http://www.w3.org/2000/svg"
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth="1.8"
                        d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"
                      />
                    </svg>
                  </div>
                  <input
                    id="email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    required
                    disabled={loading}
                    value={form.email}
                    onChange={handleChange}
                    placeholder="Nhập địa chỉ email"
                    className={`h-12 w-full rounded-[5px] border ${
                      errors.email
                        ? "border-rose-400 focus:border-rose-500 focus:ring-rose-500/20"
                        : "border-slate-200 focus:border-[#3A5FC3] focus:ring-[#3A5FC3]/20"
                    } bg-white pl-11 pr-4 text-sm text-slate-800 placeholder:text-slate-400 transition-all focus:outline-none focus:ring-2 disabled:bg-slate-50 disabled:text-slate-400 sm:text-base`}
                  />
                </div>
                <div className="min-h-5 overflow-hidden">
                  <p
                    className={`validation-message text-xs font-medium text-rose-500 ${
                      errors.email ? "validation-message-visible" : ""
                    }`}
                  >
                    {errors.email || "\u00a0"}
                  </p>
                </div>
              </div>

              {/* Trường 2: Mật khẩu */}
              <div>
                <label
                  htmlFor="password"
                  className="mb-1.5 block text-sm font-semibold text-slate-700 sm:mb-2"
                >
                  Mật khẩu
                </label>
                <div className="relative">
                  <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3.5 text-slate-400">
                    {/* Lock Icon */}
                    <svg
                      className="h-5 w-5"
                      fill="none"
                      stroke="currentColor"
                      viewBox="0 0 24 24"
                      xmlns="http://www.w3.org/2000/svg"
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth="1.8"
                        d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z"
                      />
                    </svg>
                  </div>
                  <input
                    id="password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    required
                    disabled={loading}
                    value={form.password}
                    onChange={handleChange}
                    placeholder="••••••••"
                    className={`h-12 w-full rounded-[5px] border ${
                      errors.password
                        ? "border-rose-400 focus:border-rose-500 focus:ring-rose-500/20"
                        : "border-slate-200 focus:border-[#3A5FC3] focus:ring-[#3A5FC3]/20"
                    } bg-white pl-11 pr-12 text-sm text-slate-800 placeholder:text-slate-400 transition-all focus:outline-none focus:ring-2 disabled:bg-slate-50 disabled:text-slate-400 sm:text-base`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-slate-400 transition-colors hover:text-slate-600 focus:outline-none"
                    aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                    aria-pressed={showPassword}
                    disabled={loading}
                  >
                    {showPassword ? (
                      <EyeOff className="h-5 w-5" strokeWidth={1.8} aria-hidden="true" />
                    ) : (
                      <Eye className="h-5 w-5" strokeWidth={1.8} aria-hidden="true" />
                    )}
                  </button>
                </div>
                <div className="min-h-5 overflow-hidden">
                  <p
                    className={`validation-message text-xs font-medium text-rose-500 ${
                      errors.password ? "validation-message-visible" : ""
                    }`}
                  >
                    {errors.password || "\u00a0"}
                  </p>
                </div>
              </div>

              {/* Nút Đăng nhập */}
              <div className="pt-2">
                <button
                  type="submit"
                  disabled={loading}
                  className="flex h-12 w-full cursor-pointer items-center justify-center gap-2 rounded-[5px] bg-[#3A5FC3] text-base font-bold text-white shadow-sm transition-all duration-200 hover:bg-[#2f4ea6] focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/40 disabled:cursor-not-allowed disabled:opacity-70"
                >
                  {loading && (
                    <svg
                      className="h-5 w-5 animate-spin text-white"
                      xmlns="http://www.w3.org/2000/svg"
                      fill="none"
                      viewBox="0 0 24 24"
                    >
                      <circle
                        className="opacity-25"
                        cx="12"
                        cy="12"
                        r="10"
                        stroke="currentColor"
                        strokeWidth="4"
                      />
                      <path
                        className="opacity-75"
                        fill="currentColor"
                        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                      />
                    </svg>
                  )}
                  <span>{loading ? "Đang xử lý..." : "Đăng nhập"}</span>
                </button>
              </div>

              {/* Phân cách "HOẶC" */}
              <div className="relative my-2 flex items-center justify-center sm:my-4">
                <div className="absolute inset-0 flex items-center">
                  <div className="w-full border-t border-slate-200" />
                </div>
                <div className="relative bg-white px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  HOẶC
                </div>
              </div>

              {/* Nút Đăng nhập bằng Google */}
              <button
                type="button"
                onClick={handleGoogleClick}
                className="flex h-12 w-full cursor-pointer items-center justify-center gap-3 rounded-[5px] border border-slate-200 bg-white text-sm font-medium text-slate-700 shadow-sm transition-all duration-200 hover:bg-slate-50 sm:text-base"
              >
                {/* Google Multi-Color SVG Icon */}
                <svg className="h-5 w-5" viewBox="0 0 24 24">
                  <path
                    fill="#4285F4"
                    d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                  />
                  <path
                    fill="#34A853"
                    d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                  />
                  <path
                    fill="#FBBC05"
                    d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                  />
                  <path
                    fill="#EA4335"
                    d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                  />
                </svg>
                <span>Đăng nhập bằng Google</span>
              </button>
            </form>
          </section>
        </div>
      </div>
      </main>
    </>
  );
}
