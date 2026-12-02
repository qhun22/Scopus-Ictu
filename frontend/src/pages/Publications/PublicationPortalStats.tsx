import { Bar } from "react-chartjs-2";
import { BarElement, CategoryScale, Chart as ChartJS, LinearScale, Tooltip, type ChartOptions } from "chart.js";
import { Link } from "react-router-dom";
import { useI18n } from "../../i18n";
import type { ExplorationStatistics } from "../../types/publication";
import { formatTimestamp } from "../../utils/dateTime";
import { buildYearSeries } from "../Dashboard/charts/PublicationsByYearChart";
import { PublicationStatistics } from "./PublicationExploration";

ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip);

const card = "min-w-0 rounded-[5px] border border-slate-200 bg-white p-4";
const fill = (template: string, values: Record<string, string | number>) =>
  template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ""));

interface Props {
  value: ExplorationStatistics;
  filtered: boolean;
  selectedYear?: number;
  onSelectYear: (year: number | undefined) => void;
  /** Faceted per-year counts (every filter except year) from `/publications/filters`. */
  yearFacet?: { counts: Array<{ year: number; count: number }>; unknown: number } | null;
}

/**
 * Overview of the publications currently matched by the list filters. Every figure comes
 * from the list API's `exploration_statistics` for the same filter set (nothing hardcoded).
 */
export default function PublicationPortalStats({ value, filtered, selectedYear, onSelectYear, yearFacet }: Props) {
  const { locale, t } = useI18n();
  const c = t.publicationPortal;
  const nf = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");
  const total = value.total_publications;
  const pct = (n: number) => (total > 0 ? `${((n / total) * 100).toFixed(1)}%` : "0%");

  // ── Year series (gap years shown as 0, unknown year kept out of the axis). With a year
  //    selected, the faceted counts keep every year visible so another one can be picked;
  //    without one, both sources describe the same set. ──
  const yearEntries = Object.entries(value.publication_count_by_year ?? {});
  const useFacet = selectedYear !== undefined && !!yearFacet;
  const unknownYear = useFacet
    ? yearFacet.unknown
    : yearEntries.filter(([y]) => !/^\d{4}$/.test(y)).reduce((s, [, n]) => s + n, 0);
  const { points } = buildYearSeries(
    useFacet
      ? yearFacet.counts
      : yearEntries.filter(([y]) => /^\d{4}$/.test(y)).map(([y, n]) => ({ year: Number(y), count: n })),
  );
  const chartData = {
    labels: points.map((p) => String(p.year)),
    datasets: [{
      label: c.publicationsUnit,
      data: points.map((p) => p.count),
      backgroundColor: points.map((p) => (selectedYear === undefined || p.year === selectedYear ? "#3A5FC3" : "#C7D2EE")),
      borderRadius: 3,
      maxBarThickness: 28,
    }],
  };
  const options: ChartOptions<"bar"> = {
    responsive: true,
    maintainAspectRatio: false,
    // Whole column is clickable, so short bars (1-5 publications) are still easy to pick.
    interaction: { mode: "index", intersect: false },
    onClick: (_event, elements) => {
      const index = elements[0]?.index;
      if (index === undefined) return;
      const year = points[index]?.year;
      onSelectYear(year === selectedYear ? undefined : year);
    },
    onHover: (event, elements) => {
      const target = event.native?.target as HTMLElement | undefined;
      if (target) target.style.cursor = elements.length ? "pointer" : "default";
    },
    plugins: {
      legend: { display: false },
      tooltip: { callbacks: { label: (ctx) => `${nf(ctx.parsed.y ?? 0)} ${c.publicationsUnit}` } },
    },
    scales: {
      x: { grid: { display: false }, ticks: { color: "#475569", autoSkip: true, maxRotation: 0, font: { size: 11 } } },
      y: { beginAtZero: true, ticks: { color: "#64748b", precision: 0, font: { size: 11 } }, grid: { color: "#e2e8f0" } },
    },
  };
  const chartLabel = `${c.byYear}: ${points.map((p) => `${p.year} ${p.count}`).join(", ")}`;

  // ── Categories (Document Type axis) and Source Type (separate axis) ──
  const categories = Object.entries(value.publication_categories ?? {}).filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1]);
  const sourceTypes = Object.entries(value.source_types ?? {}).sort((a, b) =>
    a[0] === "UNKNOWN" ? 1 : b[0] === "UNKNOWN" ? -1 : b[1] - a[1]);
  const top = value.top_lecturers ?? [];

  return (
    <section className="min-w-0 space-y-3" aria-labelledby="pub-overview-title" data-testid="publication-overview">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h2 id="pub-overview-title" className="text-base font-bold text-slate-800">{c.overviewTitle}</h2>
          <p className="text-sm text-slate-600" data-testid="overview-scope">
            {fill(filtered ? c.scopeFiltered : c.scopeAll, { n: nf(total) })}
          </p>
        </div>
        {value.data_updated_at && (
          <p className="text-xs text-slate-500" title={c.updatedHint} data-testid="overview-updated">
            {c.updatedAt}: <span className="font-semibold text-slate-700">{formatTimestamp(value.data_updated_at)}</span>
          </p>
        )}
      </div>

      <div className="grid min-w-0 gap-3 lg:grid-cols-2 2xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)]">
        {/* Publications by year */}
        <div className={`${card} lg:col-span-2 2xl:col-span-1`}>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-800">{c.byYear}</h3>
            {selectedYear !== undefined && (
              <button type="button" onClick={() => onSelectYear(undefined)} className="text-xs font-semibold text-brand hover:underline">
                {c.clearYear} ({selectedYear})
              </button>
            )}
          </div>
          {points.length ? (
            <div className="relative h-48 sm:h-56">
              <Bar data={chartData} options={options} role="img" aria-label={chartLabel} />
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-slate-500">—</p>
          )}
          <p className="mt-2 text-xs text-slate-500">{c.yearHint}{useFacet ? ` ${c.yearFacetNote}` : ""}</p>
          {unknownYear > 0 && <p className="mt-1 text-xs text-amber-700">{fill(c.unknownYear, { n: nf(unknownYear) })}</p>}
          {/* Keyboard/screen-reader path to the same year filter as the chart bars. */}
          <details className="mt-2 text-xs text-slate-600">
            <summary className="cursor-pointer select-none font-semibold text-slate-600">{c.filterByYear.replace(" {y}", "")}</summary>
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {points.filter((p) => p.count > 0).map((p) => (
                <li key={p.year}>
                  <button
                    type="button"
                    aria-pressed={selectedYear === p.year}
                    aria-label={fill(c.filterByYear, { y: p.year })}
                    onClick={() => onSelectYear(selectedYear === p.year ? undefined : p.year)}
                    className={`rounded-[5px] border px-2 py-0.5 tabular-nums ${selectedYear === p.year ? "border-brand bg-brand text-white" : "border-slate-200 bg-white text-slate-700 hover:border-slate-400"}`}
                  >
                    {p.year} · {nf(p.count)}
                  </button>
                </li>
              ))}
            </ul>
          </details>
        </div>

        {/* Categories + Source Type */}
        <div className={card}>
          <h3 className="text-sm font-semibold text-slate-800">{c.categories}</h3>
          <p className="mb-3 text-xs text-slate-500">{c.documentTypeAxis}</p>
          <ul className="space-y-2" data-testid="overview-categories">
            {categories.map(([key, n]) => (
              <li key={key} className="text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 break-words text-slate-700">{t.publicationExploration.categoryLabels[key] ?? key}</span>
                  <span className="shrink-0 tabular-nums"><b className="text-slate-800">{nf(n)}</b> <span className="text-xs text-slate-500">{pct(n)}</span></span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-slate-100" aria-hidden="true">
                  <div className={`h-1.5 rounded-full ${key === "ARTICLE_UNSPECIFIED" || key === "OTHER_UNKNOWN" ? "bg-slate-400" : "bg-brand"}`} style={{ width: pct(n) }} />
                </div>
              </li>
            ))}
          </ul>
          {(value.publication_categories?.ARTICLE_UNSPECIFIED ?? 0) > 0 && (
            <p className="mt-3 rounded-[5px] bg-slate-50 p-2 text-xs leading-5 text-slate-600">{c.articleNote}</p>
          )}
          <h4 className="mt-4 text-sm font-semibold text-slate-800">{c.sourceTypes}</h4>
          <dl className="mt-1 space-y-1 text-sm" data-testid="overview-source-types">
            {sourceTypes.map(([key, n]) => (
              <div key={key} className="flex justify-between gap-3">
                <dt className="min-w-0 break-words text-slate-700">{c.sourceTypeLabels[key] ?? key}</dt>
                <dd className="shrink-0 font-semibold tabular-nums text-slate-800">{nf(n)}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-xs leading-5 text-slate-500">{c.sourceTypeUnknownNote}</p>
        </div>

        {/* Top lecturers (approved links only) */}
        <div className={card}>
          <h3 className="text-sm font-semibold text-slate-800">{c.topLecturers}</h3>
          {top.length ? (
            <ol className="mt-3 space-y-2" data-testid="overview-top-lecturers">
              {top.map((lecturer, index) => (
                <li key={lecturer.lecturer_id} className="flex items-start gap-2.5 text-sm">
                  <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">{index + 1}</span>
                  <div className="min-w-0 flex-1">
                    <Link to={`/search?q=${encodeURIComponent(lecturer.full_name)}`} className="break-words font-semibold text-slate-800 hover:text-brand hover:underline">
                      {lecturer.full_name}
                    </Link>
                    {lecturer.faculty && <p className="truncate text-xs text-slate-500" title={lecturer.faculty}>{lecturer.faculty}</p>}
                  </div>
                  <span className="shrink-0 tabular-nums"><b className="text-slate-800">{nf(lecturer.publication_count)}</b></span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mt-3 text-sm text-slate-500">{c.topEmpty}</p>
          )}
          <p className="mt-3 text-xs leading-5 text-slate-500">{c.topLecturersNote}</p>
        </div>
      </div>

      <div className="grid min-w-0 gap-3 lg:grid-cols-2">
        <details className={`${card} text-sm`}>
          <summary className="cursor-pointer select-none font-semibold text-slate-800">{c.positionsToggle}</summary>
          <div className="mt-3"><PublicationStatistics value={value} /></div>
        </details>
        <details className={`${card} text-sm`} data-testid="overview-method">
          <summary className="cursor-pointer select-none font-semibold text-slate-800">{c.method}</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-slate-600">
            {c.methodItems.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </details>
      </div>
    </section>
  );
}
