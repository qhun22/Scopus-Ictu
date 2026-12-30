/**
 * Shared "loading" indicator: spinner on top, label underneath.
 * Render it only while a real request is in flight (never on a timer).
 */
export default function LoadingState({
  label,
  size = "md",
  className = "",
}: {
  label: string;
  size?: "sm" | "md";
  className?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center gap-2 text-slate-400 ${className}`}
    >
      <span
        aria-hidden="true"
        className={`${size === "sm" ? "h-5 w-5" : "h-6 w-6"} animate-spin rounded-full border-2 border-slate-200 border-t-[#3A5FC3]`}
      />
      <span className={`${size === "sm" ? "text-xs" : "text-sm"} font-medium`}>{label}</span>
    </div>
  );
}
