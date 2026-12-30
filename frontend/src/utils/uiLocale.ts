/**
 * Current UI language for code that runs outside React components (error maps, class
 * components, toasts raised from contexts). Reads the same storage key as I18nContext.
 */
export function uiLocale(): "vi" | "en" {
  try {
    return localStorage.getItem("locale") === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

/** The Vietnamese or English text, whichever language the UI is in right now. */
export function pickLang(vi: string, en: string): string {
  return uiLocale() === "en" ? en : vi;
}
