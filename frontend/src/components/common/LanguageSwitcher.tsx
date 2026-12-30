import { useI18n } from "../../i18n";

/** VI | EN switcher shared by the signed-in header and the public guest header. */
export default function LanguageSwitcher() {
  const { locale, setLocale, isLanguageSwitching } = useI18n();
  return (
    <div
      className="flex h-10 items-center gap-0.5 sm:gap-1 rounded-[5px] border border-slate-200 bg-white p-0.5 sm:p-1 shadow-2xs"
      role="group"
      aria-label="Language selector"
    >
      <button
        type="button"
        disabled={isLanguageSwitching || locale === "vi"}
        onClick={() => setLocale("vi")}
        className={`flex h-full items-center justify-center rounded-[5px] px-2 min-[360px]:px-2.5 sm:px-3 text-xs transition-all ${
          locale === "vi"
            ? "bg-[#3A5FC3] text-white font-bold shadow-xs cursor-default"
            : "text-slate-600 hover:text-slate-900 font-semibold hover:bg-slate-50 cursor-pointer"
        } ${isLanguageSwitching ? "opacity-60 cursor-not-allowed" : ""}`}
        title="Tiếng Việt"
        aria-label={locale === "vi" ? "Tiếng Việt (đang chọn)" : "Switch to Vietnamese"}
      >
        VI
      </button>
      <span className="text-slate-300 select-none text-xs">|</span>
      <button
        type="button"
        disabled={isLanguageSwitching || locale === "en"}
        onClick={() => setLocale("en")}
        className={`flex h-full items-center justify-center rounded-[5px] px-2 min-[360px]:px-2.5 sm:px-3 text-xs transition-all ${
          locale === "en"
            ? "bg-[#3A5FC3] text-white font-bold shadow-xs cursor-default"
            : "text-slate-600 hover:text-slate-900 font-semibold hover:bg-slate-50 cursor-pointer"
        } ${isLanguageSwitching ? "opacity-60 cursor-not-allowed" : ""}`}
        title="English"
        aria-label={locale === "en" ? "English (selected)" : "Chuyển sang tiếng Anh"}
      >
        EN
      </button>
    </div>
  );
}
