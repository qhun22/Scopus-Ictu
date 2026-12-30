import type { TranslationSchema } from "../../i18n/types";
import type { IdentityBasisKind, ReviewHomonymContext } from "../../types/review";

type H = TranslationSchema["homonymGuard"];

function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? `{${key}}`));
}

export function homonymBadgeText(h: H, size: number | undefined): string {
  return fill(h.badge, { count: size ?? 2 });
}

export function homonymBadgeTitle(h: H, size: number | undefined): string {
  return fill(h.badgeTitle, { count: size ?? 2 });
}

/** Text for a reason refused as a formality, with the server's problems. */
export function reasonNotMeaningfulText(h: H, problems: string[] | undefined): string {
  const labels = (problems ?? [])
    .map((p) => (h as Record<string, string>)[`problem${p}`])
    .filter(Boolean);
  return labels.length > 0 ? `${h.reasonNotMeaningful} (${labels.join("; ")})` : h.reasonNotMeaningful;
}

/** Text for an identity basis the server could not verify. */
export function basisProblemText(h: H, problem: string | undefined): string {
  if (!problem) return h.basisRequired;
  return (h as Record<string, string>)[`basisProblem${problem}`] ?? problem;
}

/** Warning card: who else has the same name, and why name / unit / DSpace DOI do not decide. */
export function HomonymWarning({ h, homonym }: { h: H; homonym: ReviewHomonymContext }) {
  if (!homonym.is_homonym_group) return null;
  return (
    <div
      className="rounded-[5px] border border-red-300 bg-red-50/60 px-4 py-3 text-sm text-red-800"
      role="alert"
      data-testid="homonym-warning"
    >
      <p className="font-semibold">{fill(h.warningTitle, { count: homonym.group_size })}</p>
      <p className="mt-1 leading-relaxed">{h.warningBody}</p>
      <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-red-700">{h.namesakesTitle}</p>
      <ul className="mt-1.5 space-y-1.5">
        {homonym.namesakes.map((m) => (
          <li
            key={m.lecturer_id}
            className="rounded-[5px] border border-red-200 bg-white px-3 py-2 text-slate-800"
            data-testid="homonym-namesake"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">{m.full_name}</span>
              <span
                className={`rounded-[5px] border px-1.5 text-xs font-semibold ${
                  m.is_active ? "border-emerald-300 text-emerald-700" : "border-slate-300 text-slate-500"
                }`}
              >
                {m.is_active ? h.statusActive : h.statusInactive}
              </span>
            </div>
            <div className="mt-0.5 text-xs text-slate-600">
              {m.email ?? h.noEmail}
              {(m.department || m.faculty) && <> · {[m.department, m.faculty].filter(Boolean).join(", ")}</>}
            </div>
            <div className="mt-0.5 text-xs text-slate-600">
              {h.approvedIds}:{" "}
              {m.approved_scopus_ids.length > 0 ? (
                <span className="font-mono">{m.approved_scopus_ids.join(", ")}</span>
              ) : (
                h.noApprovedIds
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

const KINDS: IdentityBasisKind[] = ["ORCID_MATCH", "EMAIL_ON_PUBLICATION", "LECTURER_CONFIRMATION"];

/** Structured identity basis: one kind from a closed list plus its verifiable reference. */
export function IdentityBasisFields({
  h,
  homonym,
  kind,
  reference,
  error,
  onKindChange,
  onReferenceChange,
}: {
  h: H;
  homonym: ReviewHomonymContext | undefined;
  kind: IdentityBasisKind | null;
  reference: string;
  error: string | null;
  onKindChange: (kind: IdentityBasisKind) => void;
  onReferenceChange: (value: string) => void;
}) {
  const label: Record<IdentityBasisKind, string> = {
    ORCID_MATCH: h.basisOrcid,
    EMAIL_ON_PUBLICATION: h.basisEmail,
    LECTURER_CONFIRMATION: h.basisConfirm,
  };
  const hint: Record<IdentityBasisKind, string> = {
    ORCID_MATCH: h.basisOrcidHint,
    EMAIL_ON_PUBLICATION: h.basisEmailHint,
    LECTURER_CONFIRMATION: h.basisConfirmHint,
  };
  const placeholder: Record<IdentityBasisKind, string> = {
    ORCID_MATCH: h.placeholderOrcid,
    EMAIL_ON_PUBLICATION: h.placeholderPublication,
    LECTURER_CONFIRMATION: h.placeholderConfirm,
  };
  const unavailable: Partial<Record<IdentityBasisKind, string>> = {};
  if (homonym && !homonym.lecturer_has_orcid) unavailable.ORCID_MATCH = h.basisOrcidUnavailable;
  if (homonym && !homonym.lecturer_has_email) unavailable.EMAIL_ON_PUBLICATION = h.basisEmailUnavailable;

  return (
    <fieldset className="rounded-[5px] border border-slate-300 px-4 py-3" data-testid="identity-basis">
      <legend className="px-1 text-sm font-semibold text-slate-800">
        {h.basisTitle} <span className="text-rose-600">*</span>
      </legend>
      <p className="mb-2 text-xs leading-relaxed text-slate-600">{h.basisIntro}</p>
      <div className="space-y-1.5">
        {KINDS.map((k) => (
          <label
            key={k}
            className={`flex items-start gap-2 text-sm ${unavailable[k] ? "cursor-not-allowed text-slate-400" : "cursor-pointer text-slate-800"}`}
          >
            <input
              type="radio"
              name="identity-basis-kind"
              value={k}
              checked={kind === k}
              disabled={Boolean(unavailable[k])}
              onChange={() => onKindChange(k)}
              className="mt-1"
              data-testid={`identity-basis-${k}`}
            />
            <span>
              {label[k]}
              {unavailable[k] && <span className="block text-xs">({unavailable[k]})</span>}
            </span>
          </label>
        ))}
      </div>
      {kind && (
        <div className="mt-3">
          <label htmlFor="identity-basis-reference" className="mb-1 block text-sm font-medium text-slate-700">
            {h.basisReferenceLabel} <span className="text-rose-600">*</span>
          </label>
          <input
            id="identity-basis-reference"
            type="text"
            value={reference}
            maxLength={1000}
            placeholder={placeholder[kind]}
            onChange={(e) => onReferenceChange(e.target.value)}
            aria-invalid={Boolean(error)}
            className={`h-9 w-full rounded-[5px] border px-2.5 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-[#3A5FC3]/20 ${
              error ? "border-rose-400" : "border-slate-300 focus:border-[#3A5FC3]"
            }`}
            data-testid="identity-basis-reference"
          />
          <p className="mt-1 text-xs leading-relaxed text-slate-500">{hint[kind]}</p>
        </div>
      )}
      {error && (
        <div className="mt-2 text-sm text-rose-600" role="alert" data-testid="identity-basis-error">
          {error}
        </div>
      )}
      <p className="mt-2 text-xs leading-relaxed text-slate-500">{h.notAccepted}</p>
    </fieldset>
  );
}
