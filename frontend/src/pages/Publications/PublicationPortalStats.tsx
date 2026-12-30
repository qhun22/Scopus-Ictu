import { useRef, useState } from "react";
import { Doughnut } from "react-chartjs-2";
import { ArcElement, Chart as ChartJS, Tooltip, type ChartOptions, type TooltipModel } from "chart.js";
import { useI18n } from "../../i18n";
import type { ExplorationStatistics } from "../../types/publication";
import InfoTip from "./InfoTip";
import { PublicationStatistics } from "./PublicationExploration";
import YearTrendChart, { YearlyCountsTable, buildTrendRows, type YearTypeCount } from "./YearTrendChart";

ChartJS.register(ArcElement, Tooltip);

const card = "min-w-0 rounded-[5px] border border-slate-200 bg-white p-4";
const fill = (template: string, values: Record<string, string | number>) =>
  template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ""));

/** Place the HTML tooltip just outside the ring, on the side of the hovered slice. */
function placeDonutTooltip(
  el: HTMLDivElement | null,
  area: { left: number; right: number; top: number; bottom: number },
  tooltip: TooltipModel<"doughnut">,
  describe: (index: number) => { label: string; value: string },
) {
  if (!el) return;
  const item = tooltip.dataPoints?.[0];
  if (tooltip.opacity === 0 || !item) {
    el.style.opacity = "0";
    return;
  }
  const { label, value } = describe(item.dataIndex);
  const swatch = el.querySelector<HTMLElement>('[data-tip="swatch"]');
  const labelEl = el.querySelector<HTMLElement>('[data-tip="label"]');
  const valueEl = el.querySelector<HTMLElement>('[data-tip="value"]');
  if (swatch) swatch.style.background = String(tooltip.labelColors?.[0]?.backgroundColor ?? "#64748B");
  if (labelEl) labelEl.textContent = label;
  if (valueEl) valueEl.textContent = value;
  const cx = (area.left + area.right) / 2;
  const cy = (area.top + area.bottom) / 2;
  const radius = Math.min(area.right - area.left, area.bottom - area.top) / 2;
  const dx = tooltip.caretX - cx;
  const dy = tooltip.caretY - cy;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const shift = (u: number) => (u < -0.35 ? "-100%" : u > 0.35 ? "0%" : "-50%");
  const left = cx + ux * (radius + 6);
  el.style.left = `${left}px`;
  el.style.top = `${cy + uy * (radius + 6)}px`;
  el.style.transform = `translate(${shift(ux)}, ${shift(uy)})`;
  // Narrow screens: no room beside the ring, so put it above the ring instead (never over the centre).
  const margin = 8;
  const outside = (r: DOMRect) => r.left < margin || r.right > window.innerWidth - margin;
  if (outside(el.getBoundingClientRect())) {
    el.style.left = `${cx}px`;
    el.style.top = `${area.top - 6}px`;
    el.style.transform = "translate(-50%, -100%)";
    const rect = el.getBoundingClientRect();
    const overflow = rect.left < margin ? margin - rect.left : rect.right > window.innerWidth - margin ? window.innerWidth - margin - rect.right : 0;
    if (overflow) el.style.left = `${cx + overflow}px`;
  }
  el.style.opacity = "1";
}

// Colour bound to the category (not its rank). "Unspecified"/"unknown" groups stay grey so they
// never read as a confirmed category.
const CATEGORY_COLOR: Record<string, string> = {
  CONFERENCE_PAPER: "#3A5FC3",
  JOURNAL_ARTICLE: "#0F7B5F",
  ARTICLE_UNSPECIFIED: "#94A3B8",
  REVIEW: "#BA7517",
  BOOK_CHAPTER: "#1D9E75",
  BOOK: "#0E7490",
  OTHER_UNKNOWN: "#CBD5E1",
};

type Panel = "years" | "positions" | "details";

interface Props {
  value: ExplorationStatistics;
  selectedYear?: number;
  onSelectYear: (year: number | undefined) => void;
  /** Faceted per-year counts (every filter except year) from `/publications/filters`. */
  yearFacet?: { counts: YearTypeCount[]; unknown: number } | null;
}

/**
 * Statistics of the publications currently matched by the list filters. Every figure comes
 * from the list API's `exploration_statistics` (or the faceted year counts) for the same
 * filter set; nothing is hardcoded.
 */
export default function PublicationPortalStats({ value, selectedYear, onSelectYear, yearFacet }: Props) {
  const { locale, t } = useI18n();
  const c = t.publicationPortal;
  const nf = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");
  const total = value.total_publications;
  const pct = (n: number) => (total > 0 ? `${((n / total) * 100).toFixed(1)}%` : "0%");
  const [panel, setPanel] = useState<Panel | null>(null);
  const donutTip = useRef<HTMLDivElement>(null);

  // ── Year trend: faceted counts keep every year visible while one is selected ──
  const fallbackYears = Object.entries(value.publication_count_by_year ?? {})
    .filter(([y]) => /^\d{4}$/.test(y))
    .map(([y, n]) => ({ year: Number(y), count: n }));
  const yearData = yearFacet?.counts ?? fallbackYears;
  const unknownYear = yearFacet
    ? yearFacet.unknown
    : Object.entries(value.publication_count_by_year ?? {}).filter(([y]) => !/^\d{4}$/.test(y)).reduce((s, [, n]) => s + n, 0);

  // ── Categories (Document Type axis) and Source Type (separate axis) ──
  const categories = Object.entries(value.publication_categories ?? {}).filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1]);
  const categoryLabel = (key: string) => t.publicationExploration.categoryLabels[key] ?? key;
  const sourceTypes = Object.entries(value.source_types ?? {}).sort((a, b) =>
    a[0] === "UNKNOWN" ? 1 : b[0] === "UNKNOWN" ? -1 : b[1] - a[1]);
  const hasArticleUnspecified = (value.publication_categories?.ARTICLE_UNSPECIFIED ?? 0) > 0;

  const donutData = {
    labels: categories.map(([key]) => categoryLabel(key)),
    datasets: [{
      data: categories.map(([, n]) => n),
      backgroundColor: categories.map(([key]) => CATEGORY_COLOR[key] ?? "#64748B"),
      borderColor: "#ffffff",
      borderWidth: 2,
    }],
  };
  const donutOptions: ChartOptions<"doughnut"> = {
    responsive: true,
    maintainAspectRatio: false,
    cutout: "68%",
    plugins: {
      legend: { display: false },
      // The canvas is only 144px wide: a canvas tooltip would be clipped and cover the centre
      // total. Render it as HTML just outside the ring, next to the hovered slice instead.
      tooltip: { enabled: false, external: ({ chart, tooltip }) => placeDonutTooltip(donutTip.current, chart.chartArea, tooltip, (i) => ({
        label: categoryLabel(categories[i]?.[0] ?? ""),
        value: `${nf(categories[i]?.[1] ?? 0)} ${c.publicationsUnit} (${pct(categories[i]?.[1] ?? 0)})`,
      })) },
    },
  };

  const panels: { key: Panel; label: string }[] = [
    { key: "years", label: c.yearlyCounts },
    { key: "positions", label: c.positionsToggle },
    { key: "details", label: c.detailsToggle },
  ];

  return (
    <section className="min-w-0 space-y-3" aria-label={c.statsRegion} data-testid="publication-overview">
      <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
        {/* Publications by year */}
        <div className={card} data-testid="year-trend">
          <YearTrendChart data={yearData} unknownYear={unknownYear} selectedYear={selectedYear} onSelectYear={onSelectYear} />
        </div>

        {/* Categories: donut + exact counts */}
        <div className={`${card} flex flex-col`}>
          <div className="mb-3 flex items-center gap-1.5">
            <h3 className="text-sm font-semibold text-slate-800">{c.categories}</h3>
            <InfoTip label={c.moreInfo} align="right" text={`${c.documentTypeAxis}${hasArticleUnspecified ? ` ${c.articleNote}` : ""}`} />
          </div>
          {categories.length ? (
            <div className="flex min-w-0 flex-1 flex-col items-center gap-4 sm:flex-row lg:flex-col xl:flex-row">
              <div className="relative h-36 w-36 shrink-0">
                <Doughnut data={donutData} options={donutOptions} aria-label={`${c.categories}: ${categories.map(([k, n]) => `${categoryLabel(k)} ${n}`).join(", ")}`} role="img" />
                <div
                  ref={donutTip}
                  aria-hidden="true"
                  className="pointer-events-none absolute z-20 w-max max-w-[15rem] rounded-[5px] border border-slate-200 bg-white px-2.5 py-1.5 text-xs leading-5 text-slate-800 shadow-md"
                  style={{ opacity: 0 }}
                >
                  <div className="flex items-start gap-1.5 font-semibold">
                    <span data-tip="swatch" className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-sm" />
                    <span data-tip="label" className="break-words" />
                  </div>
                  <div data-tip="value" className="pl-4 tabular-nums text-slate-600" />
                </div>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-2xl font-bold tabular-nums text-slate-800">{nf(total)}</span>
                  <span className="text-xs text-slate-500">{c.publicationsUnit}</span>
                </div>
              </div>
              <ul className="w-full min-w-0 flex-1 space-y-1.5 text-sm" data-testid="overview-categories">
                {categories.map(([key, n]) => (
                  <li key={key} className="flex items-baseline gap-2">
                    <span className="mt-1 h-2.5 w-2.5 shrink-0 self-start rounded-sm" style={{ background: CATEGORY_COLOR[key] ?? "#64748B" }} aria-hidden="true" />
                    <span className="min-w-0 flex-1 break-words leading-5 text-slate-700">{categoryLabel(key)}</span>
                    <b className="shrink-0 tabular-nums text-slate-800">{nf(n)}</b>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-slate-500">—</p>
          )}
        </div>
      </div>

      {/* Supplementary statistics: one row of toggles, one independent panel below. */}
      <div className="min-w-0 rounded-[5px] border border-slate-200 bg-white">
        <div className="flex flex-wrap items-center gap-1 p-1.5" role="group" aria-label={c.moreStats}>
          {panels.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-expanded={panel === key}
              aria-controls="pub-stats-panel"
              onClick={() => setPanel(panel === key ? null : key)}
              className={`inline-flex h-8 items-center gap-1.5 rounded-[4px] px-3 text-sm font-medium transition-colors ${panel === key ? "bg-brand-subtle text-brand" : "text-slate-600 hover:bg-slate-50 hover:text-slate-800"}`}
              data-testid={`stats-toggle-${key}`}
            >
              <span aria-hidden="true" className={`text-[10px] transition-transform ${panel === key ? "rotate-90" : ""}`}>▶</span>
              {label}
            </button>
          ))}
        </div>
        {panel && (
          <div id="pub-stats-panel" className="border-t border-slate-100 p-4 text-sm" data-testid={`stats-panel-${panel}`}>
            {panel === "years" && (
              <YearlyCountsTable rows={buildTrendRows(yearData)} selectedYear={selectedYear} onSelectYear={onSelectYear} />
            )}
            {panel === "positions" && <PublicationStatistics value={value} positionsOnly />}
            {panel === "details" && (
              <div className="grid gap-5 md:grid-cols-2">
                <div>
                  <h4 className="mb-1 font-semibold text-slate-800">{c.categories}</h4>
                  <p className="mb-2 text-xs text-slate-500">{c.documentTypeAxis}</p>
                  <dl className="space-y-1">
                    {categories.map(([key, n]) => (
                      <div key={key} className="flex justify-between gap-3">
                        <dt className="min-w-0 break-words text-slate-700">{categoryLabel(key)}</dt>
                        <dd className="shrink-0 tabular-nums"><b className="text-slate-800">{nf(n)}</b> <span className="text-xs text-slate-500">{pct(n)}</span></dd>
                      </div>
                    ))}
                  </dl>
                  {hasArticleUnspecified && <p className="mt-2 text-xs leading-5 text-slate-500">{c.articleNote}</p>}
                </div>
                <div>
                  <h4 className="mb-1 font-semibold text-slate-800">{c.sourceTypes}</h4>
                  <dl className="space-y-1" data-testid="overview-source-types">
                    {sourceTypes.map(([key, n]) => (
                      <div key={key} className="flex justify-between gap-3">
                        <dt className="min-w-0 break-words text-slate-700">{c.sourceTypeLabels[key] ?? key}</dt>
                        <dd className="shrink-0 font-semibold tabular-nums text-slate-800">{nf(n)}</dd>
                      </div>
                    ))}
                  </dl>
                  <p className="mt-2 text-xs leading-5 text-slate-500">{c.sourceTypeUnknownNote}</p>
                  {unknownYear > 0 && <p className="mt-2 text-xs text-amber-700">{fill(c.unknownYear, { n: nf(unknownYear) })}</p>}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

/**
 * Same footprint as the loaded overview (year chart, category donut, toggle row),
 * shown only while its real statistics request is in flight — no layout jump.
 */
export function PublicationPortalStatsSkeleton({ label }: { label: string }) {
  const bar = "animate-pulse rounded bg-slate-200/80";
  return (
    <section className="min-w-0 space-y-3" role="status" aria-busy="true" aria-label={label} data-testid="publication-overview-loading">
      <span className="sr-only">{label}</span>
      <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]" aria-hidden="true">
        <div className={card}>
          <div className="mb-3 flex items-center justify-between gap-3">
            <span className={`${bar} h-4 w-40`} />
            <span className={`${bar} h-3 w-48`} />
          </div>
          <div className={`${bar} h-52 w-full lg:h-56`} />
        </div>
        <div className={`${card} flex flex-col`}>
          <span className={`${bar} mb-3 h-4 w-36`} />
          <div className="flex min-w-0 flex-1 flex-col items-center gap-4 sm:flex-row lg:flex-col xl:flex-row">
            <span className="h-36 w-36 shrink-0 animate-pulse rounded-full border-[18px] border-slate-200/80" />
            <div className="w-full min-w-0 flex-1 space-y-2.5">
              {[0, 1, 2, 3, 4].map((i) => <span key={i} className={`${bar} block h-3.5 w-full`} />)}
            </div>
          </div>
        </div>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-2 rounded-[5px] border border-slate-200 bg-white p-2.5" aria-hidden="true">
        {[28, 24, 32].map((w) => <span key={w} className={`${bar} h-5`} style={{ width: `${w * 4}px` }} />)}
      </div>
    </section>
  );
}
