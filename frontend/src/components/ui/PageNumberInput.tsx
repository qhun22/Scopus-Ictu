import { useEffect, useState } from "react";

interface PageNumberInputProps {
  value: number;
  max: number;
  disabled?: boolean;
  ariaLabel: string;
  className?: string;
  onChange: (page: number) => void;
}

export default function PageNumberInput({
  value,
  max,
  disabled = false,
  ariaLabel,
  className,
  onChange,
}: PageNumberInputProps) {
  const [draft, setDraft] = useState(String(value));

  useEffect(() => {
    setDraft(String(value));
  }, [value]);

  const commit = () => {
    const parsed = Number.parseInt(draft, 10);
    const page = Number.isFinite(parsed) ? Math.max(1, Math.min(max, parsed)) : value;
    setDraft(String(page));
    if (page !== value) onChange(page);
  };

  return (
    <input
      type="text"
      inputMode="numeric"
      aria-label={ariaLabel}
      value={draft}
      disabled={disabled}
      onChange={(event) => setDraft(event.target.value.replace(/\D/g, ""))}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.currentTarget.blur();
        }
      }}
      className={className}
    />
  );
}
