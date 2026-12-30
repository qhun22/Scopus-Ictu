import { useId, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";

/**
 * Small "i" button that reveals a short explanation on hover, keyboard focus or tap.
 * Used to keep long methodological notes out of the main layout without removing them.
 * Methodology notes are for staff: visitors who are not signed in do not see them.
 */
export default function InfoTip({ text, label, align = "left" }: { text: string; label: string; align?: "left" | "right" }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const { user } = useAuth();
  if (!user) return null;
  return (
    <span className="group relative inline-flex align-middle">
      <button
        type="button"
        aria-label={label}
        aria-describedby={id}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        onBlur={() => setOpen(false)}
        className="inline-flex h-5 w-5 items-center justify-center rounded-full border border-slate-300 text-[11px] font-bold leading-none text-slate-500 hover:border-brand hover:text-brand focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30"
      >
        i
      </button>
      <span
        id={id}
        role="tooltip"
        className={`pointer-events-none absolute top-6 z-30 w-72 max-w-[calc(100vw-2rem)] rounded-[5px] border border-slate-200 bg-white p-2.5 text-xs font-normal leading-5 text-slate-600 shadow-lg ${align === "right" ? "right-0" : "left-0"} ${open ? "block" : "hidden group-hover:block group-focus-within:block"}`}
      >
        {text}
      </span>
    </span>
  );
}
