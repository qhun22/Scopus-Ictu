import { useMemo, useRef } from "react";
import { Line } from "react-chartjs-2";
import {
  CategoryScale,
  Chart as ChartJS,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
  type ChartOptions,
  type ChartType,
  type Plugin,
  type TooltipPositionerFunction,
} from "chart.js";
import { useI18n } from "../../i18n";
import { buildYearSeries } from "../Dashboard/charts/PublicationsByYearChart";
import InfoTip from "./InfoTip";

ChartJS.register(CategoryScale, LinearScale, LineElement, PointElement, Tooltip);

declare module "chart.js" {
  interface TooltipPositionerMap {
    pubTrendTop: TooltipPositionerFunction<ChartType>;
  }
}

// Keep the one-line tooltip along the top edge so it never hides the lines being read.
Tooltip.positioners.pubTrendTop = function (items) {
  if (!items.length) return false;
  return { x: items[0].element.x, y: this.chart.chartArea.top, xAlign: "center", yAlign: "top" };
};

export interface YearTypeCount {
  year: number;
  count: number;
  /** Stored Document Type value -> count ("" = missing). */
  document_types?: Record<string, number>;
}

interface Props {
  data: YearTypeCount[];
  unknownYear: number;
  selectedYear?: number;
  onSelectYear: (year: number | undefined) => void;
}

const COLORS = { article: "#4F5BD5", conference: "#0F7B5F", total: "#B91C1C", reference: "#8A7A1F" };
const fill = (template: string, values: Record<string, string | number>) =>
  template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ""));

/** Largest "round" level not above the peak, drawn as a dashed reading guide. */
function referenceLevel(peak: number): number | null {
  const steps = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000];
  const level = steps.filter((s) => s <= peak * 0.8).pop();
  return level ?? null;
}

function typeCount(types: Record<string, number> | undefined, name: string): number {
  if (!types) return 0;
  return Object.entries(types).reduce((sum, [key, n]) => (key.trim().toLowerCase() === name ? sum + n : sum), 0);
}

export interface TrendRow { year: number; total: number; article: number; conference: number; other: number; future: boolean }

/** One row per year on a continuous axis (gap years = 0); years after the current one are flagged. */
export function buildTrendRows(data: YearTypeCount[]): TrendRow[] {
  const currentYear = new Date().getFullYear();
  const byYear = new Map(data.map((d) => [d.year, d]));
  const { points } = buildYearSeries(data.map((d) => ({ year: d.year, count: d.count })));
  return points.map((p) => {
    const types = byYear.get(p.year)?.document_types;
    const article = typeCount(types, "article");
    const conference = typeCount(types, "conference paper");
    return { year: p.year, total: p.count, article, conference, other: Math.max(0, p.count - article - conference), future: p.year > currentYear };
  });
}

export default function YearTrendChart({ data, unknownYear, selectedYear, onSelectYear }: Props) {
  const { locale, t } = useI18n();
  const c = t.publicationPortal;
  const nf = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");

  const rows = buildTrendRows(data);
  const labels = rows.map((r) => String(r.year));
  // Every line runs through every year on the axis, so all three series end at the same
  // point. Years after the current one (already recorded, e.g. articles in press) are an
  // incomplete year: that stretch is dashed and its points are open circles, so the drop
  // never reads as a finished year.
  const line = (pick: (r: (typeof rows)[number]) => number) => rows.map(pick);
  const past = rows.filter((r) => !r.future);
  const peak = past.reduce<(typeof rows)[number] | null>((best, r) => (!best || r.total > best.total ? r : best), null);
  const latest = past[past.length - 1] ?? null;
  const highlight = latest && latest.total > 0 ? latest : peak;
  const level = referenceLevel(peak?.total ?? 0);
  const hasFuture = rows.some((r) => r.future && r.total > 0);

  const pointRadius = (year: number, base: number) => (year === selectedYear ? 6 : year === highlight?.year ? 5 : base);
  const futureSegment = { borderDash: (ctx: { p1DataIndex: number }) => (rows[ctx.p1DataIndex]?.future ? [5, 4] : undefined) };
  const series = (label: string, color: string, width: number, pick: (r: TrendRow) => number, radius: (r: TrendRow) => number, hover: number) => ({
    label,
    data: line(pick),
    borderColor: color,
    backgroundColor: color,
    borderWidth: width,
    tension: 0,
    segment: futureSegment,
    pointRadius: rows.map((r) => (r.future ? Math.max(radius(r), 4) : radius(r))),
    pointBackgroundColor: rows.map((r) => (r.future ? "#ffffff" : color)),
    pointBorderColor: color,
    pointBorderWidth: rows.map((r) => (r.future ? 2 : 1)),
    pointHoverRadius: hover,
  });
  const smallPoint = (r: TrendRow) => (r.year === selectedYear ? 4 : 0);
  const chartData = {
    labels,
    datasets: [
      series(c.trendArticle, COLORS.article, 2, (r) => r.article, smallPoint, 4),
      series(c.trendConference, COLORS.conference, 2, (r) => r.conference, smallPoint, 4),
      series(c.trendTotal, COLORS.total, 3, (r) => r.total, (r) => pointRadius(r.year, 0), 5),
    ],
  };

  // Chart.js keeps the plugin object from the first render, so it reads the current
  // values through a ref (locale, filters and data can all change afterwards).
  const overlayState = useRef({ level, highlight, rows, referenceText: "", peakText: "" });
  overlayState.current = {
    level,
    highlight,
    rows,
    referenceText: level !== null ? fill(c.referenceLine, { n: nf(level) }) : "",
    peakText: highlight ? fill(c.peakLabel, { y: highlight.year, n: nf(highlight.total) }) : "",
  };

  // Dashed reading guide, the highlighted latest-year label and the hover guide line.
  const overlay = useMemo<Plugin<"line">>(() => ({
    id: "pubTrendOverlay",
    afterDatasetsDraw(chart) {
      const { level, highlight, rows, referenceText, peakText } = overlayState.current;
      const { ctx, chartArea, scales } = chart;
      const y = scales.y;
      const x = scales.x;
      ctx.save();
      if (level !== null && y) {
        const py = y.getPixelForValue(level);
        ctx.strokeStyle = COLORS.reference;
        ctx.setLineDash([5, 4]);
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(chartArea.left, py);
        ctx.lineTo(chartArea.right, py);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = COLORS.reference;
        ctx.font = "12px Saira, Arial, sans-serif";
        ctx.textBaseline = "bottom";
        ctx.fillText(referenceText, chartArea.left + 6, py - 3);
      }
      if (highlight && x && y) {
        const idx = rows.findIndex((r) => r.year === highlight.year);
        const px = x.getPixelForValue(idx);
        const py = y.getPixelForValue(highlight.total);
        const text = peakText;
        ctx.font = "bold 12px Saira, Arial, sans-serif";
        ctx.fillStyle = COLORS.total;
        ctx.textBaseline = "middle";
        const width = ctx.measureText(text).width;
        const left = Math.max(chartArea.left + 4, px - width - 10);
        ctx.fillText(text, left, Math.max(chartArea.top + 8, py));
      }
      const active = chart.tooltip?.getActiveElements?.() ?? [];
      if (active.length && x) {
        const px = active[0].element.x;
        ctx.strokeStyle = "#94A3B8";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(px, chartArea.top);
        ctx.lineTo(px, chartArea.bottom);
        ctx.stroke();
      }
      ctx.restore();
    },
  }), []);

  const options: ChartOptions<"line"> = {
    responsive: true,
    maintainAspectRatio: false,
    layout: { padding: { top: 8, right: 8 } },
    interaction: { mode: "index", intersect: false },
    onClick: (_event, elements) => {
      const index = elements[0]?.index;
      if (index === undefined) return;
      const year = rows[index]?.year;
      onSelectYear(year === selectedYear ? undefined : year);
    },
    onHover: (event, elements) => {
      const target = event.native?.target as HTMLElement | undefined;
      if (target) target.style.cursor = elements.length ? "pointer" : "default";
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        position: "pubTrendTop",
        displayColors: false,
        backgroundColor: "#ffffff",
        borderColor: "#CBD5E1",
        borderWidth: 1,
        titleColor: "#1E293B",
        bodyColor: "#1E293B",
        padding: 8,
        filter: (_item, index) => index === 0,
        callbacks: {
          title: () => "",
          label: (ctx) => {
            const r = rows[ctx.dataIndex];
            const head = r.future ? `${r.year} (${c.trendFutureShort})` : String(r.year);
            return `${head} · ${c.trendArticle} ${nf(r.article)} · ${c.trendConference} ${nf(r.conference)} · ${c.trendTotal} ${nf(r.total)}`;
          },
        },
      },
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: {
          autoSkip: true,
          autoSkipPadding: 12,
          maxRotation: 0,
          font: (ctx) => ({ size: 12, weight: rows[ctx.index]?.year === highlight?.year || rows[ctx.index]?.year === selectedYear ? "bold" : "normal" }),
          color: (ctx) => (rows[ctx.index]?.year === highlight?.year || rows[ctx.index]?.year === selectedYear ? COLORS.total : "#475569"),
        },
      },
      y: { beginAtZero: true, ticks: { color: "#64748B", precision: 0, font: { size: 12 } }, grid: { color: "#E2E8F0" } },
    },
  };

  const ariaLabel = `${c.byYear}: ${rows.map((r) => `${r.year} ${c.trendTotal} ${r.total}`).join(", ")}`;
  const legend = [
    { label: c.trendArticle, color: COLORS.article, width: 2 },
    { label: c.trendConference, color: COLORS.conference, width: 2 },
    { label: c.trendTotal, color: COLORS.total, width: 3 },
  ];

  return (
    <div className="min-w-0">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <div className="flex items-center gap-1.5">
          <h3 className="text-sm font-semibold text-slate-800">{c.byYear}</h3>
          <InfoTip label={c.moreInfo} text={`${c.yearHint}${hasFuture ? ` ${c.futureNote}` : ""}`} />
        </div>
        <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" aria-hidden="true">
          {legend.map((item) => (
            <li key={item.label} className="flex items-center gap-1.5" style={{ color: item.color }}>
              <span className="inline-block w-4 rounded" style={{ height: item.width, background: item.color }} />
              {item.label}
            </li>
          ))}
          {hasFuture && (
            <li className="flex items-center gap-1.5 text-slate-500">
              <span className="inline-block w-4 border-t-2 border-dashed border-slate-500" />
              {c.trendFuture}
            </li>
          )}
        </ul>
      </div>
      {rows.length ? (
        <div className="relative h-52 lg:h-56">
          <Line data={chartData} options={options} plugins={[overlay]} role="img" aria-label={ariaLabel} />
        </div>
      ) : (
        <p className="py-8 text-center text-sm text-slate-500">—</p>
      )}
      {(selectedYear !== undefined || unknownYear > 0) && (
        <div className="mt-1.5 flex flex-wrap items-baseline justify-between gap-2 text-xs">
          {unknownYear > 0 ? <p className="text-amber-700">{fill(c.unknownYear, { n: nf(unknownYear) })}</p> : <span />}
          {selectedYear !== undefined && (
            <button type="button" onClick={() => onSelectYear(undefined)} className="font-semibold text-brand hover:underline">
              {c.clearYear} ({selectedYear})
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** The chart's numbers as a table; each year button applies the year filter (keyboard path). */
export function YearlyCountsTable({ rows, selectedYear, onSelectYear }: { rows: TrendRow[]; selectedYear?: number; onSelectYear: (year: number | undefined) => void }) {
  const { locale, t } = useI18n();
  const c = t.publicationPortal;
  const nf = (n: number) => n.toLocaleString(locale === "vi" ? "vi-VN" : "en-US");
  // Only years that have publications, newest first (the chart keeps gap years).
  const tableRows = rows.filter((r) => r.total > 0).reverse();
  // Split into up to three side-by-side tables so the panel stays short on wide screens.
  const perColumn = Math.max(6, Math.ceil(tableRows.length / 3));
  const chunks: TrendRow[][] = [];
  for (let i = 0; i < tableRows.length; i += perColumn) chunks.push(tableRows.slice(i, i + perColumn));
  return (
    <div data-testid="yearly-counts">
      <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-3">
        {chunks.map((chunk, index) => (
          <div key={index} className="min-w-0 overflow-x-auto rounded-[5px] border border-slate-200">
            <table className="w-full text-right text-xs tabular-nums">
              <thead className="bg-slate-50 text-slate-700">
                <tr>
                  <th scope="col" className="px-3 py-1.5 text-left font-semibold">{c.colYear}</th>
                  <th scope="col" className="px-3 py-1.5 font-semibold">{c.trendArticle}</th>
                  <th scope="col" className="px-3 py-1.5 font-semibold">{c.trendConference}</th>
                  <th scope="col" className="px-3 py-1.5 font-semibold">{c.trendOther}</th>
                  <th scope="col" className="px-3 py-1.5 font-semibold">{c.trendTotal}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {chunk.map((r) => (
                  <tr key={r.year} className={r.year === selectedYear ? "bg-brand-subtle" : undefined}>
                    <th scope="row" className="px-3 py-1 text-left font-semibold">
                      <button
                        type="button"
                        aria-pressed={r.year === selectedYear}
                        aria-label={fill(c.filterByYear, { y: r.year })}
                        onClick={() => onSelectYear(r.year === selectedYear ? undefined : r.year)}
                        className="text-slate-800 hover:text-brand hover:underline"
                      >
                        {r.year}{r.future ? " *" : ""}
                      </button>
                    </th>
                    <td className="px-3 py-1 text-slate-700">{nf(r.article)}</td>
                    <td className="px-3 py-1 text-slate-700">{nf(r.conference)}</td>
                    <td className="px-3 py-1 text-slate-700">{nf(r.other)}</td>
                    <td className="px-3 py-1 font-semibold text-slate-900">{nf(r.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-slate-500">{c.trendTableNote}</p>
    </div>
  );
}
