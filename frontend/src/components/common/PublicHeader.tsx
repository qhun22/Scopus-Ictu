import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../contexts/AuthContext";
import { useI18n } from "../../i18n";
import LanguageSwitcher from "./LanguageSwitcher";

/**
 * Full-width header for visitors who are not signed in: brand, VI/EN and one
 * sign-in action. Hiding the sidebar is presentation
 * only — every protected route and API keeps its own authorization.
 */
export default function PublicHeader() {
  const { isLoading } = useAuth();
  const { locale, t } = useI18n();
  const navigate = useNavigate();
  const [logoSrc, setLogoSrc] = useState("/assets/ictu.png");

  return (
    <header className="sticky top-0 z-30 w-full shrink-0 border-b border-slate-200/80 bg-white/95 backdrop-blur">
      <div className="mx-auto flex h-16 w-full items-center justify-between gap-3 px-3.5 sm:px-5 lg:px-8 2xl:px-12">
        <div className="flex min-w-0 items-center">
          <Link to="/" className="flex min-w-0 items-center gap-2.5" aria-label="Scopus ICTU">
            <img
              src={logoSrc}
              alt="Logo ICTU"
              onError={() => {
                if (logoSrc === "/assets/ictu.png") setLogoSrc("/logoictu.png");
              }}
              className="h-9 w-9 shrink-0 object-contain"
            />
            <span className="flex min-w-0 flex-col">
              <span className="text-[16px] font-bold uppercase leading-none text-[#3A5FC3] sm:text-[17px]">
                SCOPUS ICTU
              </span>
              <span className="mt-1 hidden truncate text-[12px] font-medium leading-none text-slate-400 min-[400px]:block">
                {locale === "en" ? "Scopus Portal" : "Cổng thông tin Scopus"}
              </span>
            </span>
          </Link>
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <LanguageSwitcher />
          {isLoading ? (
            <div className="h-10 w-24 animate-pulse rounded-[5px] bg-slate-100" aria-hidden="true" />
          ) : (
            <button
              type="button"
              onClick={() => navigate("/login")}
              className="flex h-10 shrink-0 cursor-pointer items-center gap-1.5 rounded-[5px] border border-brand bg-brand px-3 text-xs font-semibold text-white shadow-xs transition-colors hover:border-brand-hover hover:bg-brand-hover focus:outline-none sm:gap-2 sm:px-4 sm:text-sm"
            >
              <svg className="hidden h-4 w-4 shrink-0 min-[360px]:block" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 3h4a2 2 0 012 2v14a2 2 0 01-2 2h-4m-5-4l5-5m0 0l-5-5m5 5H3" />
              </svg>
              <span className="whitespace-nowrap">{t.header.login}</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
