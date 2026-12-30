import { useState } from "react";
import { Link } from "react-router-dom";
import {
  applyCrawIngestion,
  CrawIngestionPreview,
  generateCandidates,
  GenerationRunResult,
  previewCrawIngestion,
} from "../../api/matching";
import { ApiError } from "../../api/client";
import Button from "../../components/ui/Button";
import { useSingleFlight } from "../../components/common/useSingleFlight";
import { useToast } from "../../contexts/ToastContext";
import { useI18n } from "../../i18n/I18nContext";

type Locale = "vi" | "en";

const UP_TO_DATE: Record<Locale, string> = {
  vi: "Dữ liệu đã được cập nhật đầy đủ theo bộ Craw hiện tại. Không có dữ liệu mới cần bổ sung.",
  en: "Data is already fully up to date with the current Craw set. There is no new data to add.",
};

const BLOCKED_LABEL: Record<string, Record<Locale, string>> = {
  CRAW_SOURCE_NOT_CONFIGURED: {
    vi: "Máy chủ chưa được cấu hình thư mục dữ liệu Craw, nên chưa dùng được chức năng nâng cao này. Việc này không ảnh hưởng đến công bố đã biết đã nhập trước đó; bước 2 vẫn sử dụng bình thường.",
    en: "No Craw data directory is configured on the server, so this advanced option is not available. This does not affect known publications imported earlier; step 2 still works normally.",
  },
  CRAW_SOURCE_DIR_MISSING: {
    vi: "Không tìm thấy thư mục kho lưu trữ ICTU đã cấu hình. Vui lòng liên hệ quản trị viên kỹ thuật.",
    en: "The configured ICTU archive directory does not exist. Please contact a system administrator.",
  },
  CRAW_SOURCE_FILES_MISSING: {
    vi: "Thiếu tệp dữ liệu trong kho lưu trữ ICTU. Vui lòng liên hệ quản trị viên kỹ thuật.",
    en: "Required ICTU archive data files are missing. Please contact a system administrator.",
  },
};
const ERROR_LABEL: Record<string, Record<Locale, string>> = {
  PREVIEW_STALE: {
    vi: "Dữ liệu đã thay đổi kể từ lần xem trước. Vui lòng bấm \"Xem trước dữ liệu\" lại.",
    en: "The data changed since the preview. Please preview again.",
  },
  CRAW_APPLY_IN_PROGRESS: {
    vi: "Hệ thống đang xử lý một yêu cầu bổ sung dữ liệu khác. Vui lòng đợi rồi thử lại.",
    en: "Another data update is already in progress. Please wait and try again.",
  },
  CRAW_APPLY_FAILED: {
    vi: "Không thể hoàn tất việc bổ sung dữ liệu. Không có thay đổi nào được lưu.",
    en: "The data update could not be completed. Nothing was saved.",
  },
};

// The server reports blocking problems as English sentences; show them in the UI language.
const BLOCKING_PATTERNS: Array<[RegExp, (n: string) => string]> = [
  [/^(\d+) Craw links do not resolve to a lecturer\/publication record$/, (n) => `${n} liên kết trong kho lưu trữ không khớp được với giảng viên/công bố nào`],
  [/^(\d+) lecturers are unmapped$/, (n) => `${n} giảng viên trong kho lưu trữ chưa có hồ sơ tương ứng trong hệ thống`],
  [/^(\d+) lecturers are ambiguous$/, (n) => `${n} giảng viên khớp với nhiều hồ sơ (không rõ ràng)`],
  [/^(\d+) invalid records$/, (n) => `${n} bản ghi không hợp lệ (thường do chưa có hồ sơ giảng viên tương ứng)`],
  [/^(\d+) conflicts$/, (n) => `${n} xung đột dữ liệu`],
];

function translateBlocking(message: string, locale: Locale): string {
  if (locale !== "vi") return message;
  for (const [pattern, render] of BLOCKING_PATTERNS) {
    const match = pattern.exec(message);
    if (match) return render(match[1]);
  }
  return message;
}

function Card({ title, children, testId }: { title: string; children: React.ReactNode; testId?: string }) {
  return (
    <section className="rounded-[5px] border border-slate-200/80 bg-white p-4 shadow-xs sm:p-5" data-testid={testId}>
      <h2 className="mb-3 text-base font-bold text-slate-800">{title}</h2>
      {children}
    </section>
  );
}

export default function MatchingTab({ locale }: { locale: Locale }) {
  const vi = locale === "vi";
  const toast = useToast();
  const { t } = useI18n();
  const fmt = (n: number | null | undefined) => (n ?? 0).toLocaleString(vi ? "vi-VN" : "en-US");

  const [generating, setGenerating] = useState(false);
  const [generationResult, setGenerationResult] = useState<GenerationRunResult | null>(null);
  const [generationMessage, setGenerationMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const [preview, setPreview] = useState<CrawIngestionPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [applying, setApplying] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [crawMessage, setCrawMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const explain = (error: unknown): string => {
    if (error instanceof ApiError) {
      return (error.code && ERROR_LABEL[error.code]?.[locale]) || error.detail || error.message;
    }
    return vi ? "Đã xảy ra lỗi không xác định. Vui lòng thử lại." : "An unknown error occurred. Please try again.";
  };

  const runGenerate = useSingleFlight(async () => {
    setGenerating(true);
    setGenerationMessage(null);
    try {
      const result = await generateCandidates();
      setGenerationResult(result);
      const text = t.normalization.matchingRunSummary
        .replace("{total}", fmt(result.candidate_roots))
        .replace("{names}", fmt(result.name_candidates))
        .replace("{publications}", fmt(result.craw_assisted_candidates));
      toast.success(vi ? "Đã tạo xong danh sách đề xuất" : "Proposed pairs ready", text);
      setGenerationMessage({ kind: "ok", text });
    } catch (error) {
      setGenerationMessage({ kind: "error", text: explain(error) });
    } finally {
      setGenerating(false);
    }
  });

  const runPreview = useSingleFlight(async () => {
    setPreviewing(true);
    setCrawMessage(null);
    setConfirmed(false);
    try {
      setPreview(await previewCrawIngestion());
    } catch (error) {
      setPreview(null);
      setCrawMessage({ kind: "error", text: explain(error) });
    } finally {
      setPreviewing(false);
    }
  });

  const runApply = useSingleFlight(async () => {
    if (!preview || !preview.can_apply || !confirmed) return;
    setApplying(true);
    setCrawMessage(null);
    try {
      const done = await applyCrawIngestion(preview.fingerprint);
      if (done.result.snapshots_created === 0 && done.result.known_publications_created === 0) {
        // Same Craw set applied again: nothing new was written, so do not report "added 0".
        toast.info(vi ? "Không có dữ liệu mới" : "No new data", UP_TO_DATE[locale]);
        setCrawMessage({ kind: "ok", text: UP_TO_DATE[locale] });
      } else {
        const text = vi
          ? `Đã bổ sung: ${fmt(done.result.snapshots_created)} hồ sơ nguồn giảng viên mới, ${fmt(done.result.known_publications_created)} liên kết giảng viên – công bố mới.`
          : `Added: ${fmt(done.result.snapshots_created)} new lecturer source profiles, ${fmt(done.result.known_publications_created)} new lecturer–publication links.`;
        toast.success(vi ? "Đã bổ sung dữ liệu công bố" : "Publication data added", text);
        setCrawMessage({ kind: "ok", text });
      }
      setPreview(null);
      setConfirmed(false);
    } catch (error) {
      const text = explain(error);
      setCrawMessage({ kind: "error", text });
      if (error instanceof ApiError && error.code === "PREVIEW_STALE") setPreview(null);
    } finally {
      setApplying(false);
    }
  });

  // Decided by what the server reports on preview, never assumed: once CRAW_SOURCE_DIR is
  // configured the normal preview/confirm flow below is shown again unchanged.
  const notConfigured = preview?.blocked_reason === "CRAW_SOURCE_NOT_CONFIGURED";
  const otherBlocking = (preview?.blocking ?? []).filter((b) => b !== preview?.blocked_reason);
  const sourceCount = preview?.preview.source_lecturer_count;
  const mappedCount = preview?.preview.mapped_lecturer_count;
  const unmappedCount = preview?.preview.unmapped_lecturer_count;
  // Everything in the current Craw set is already stored: nothing to confirm.
  const upToDate = Boolean(preview?.can_apply)
    && preview?.preview.snapshots_to_create === 0
    && preview?.preview.known_publications_to_create === 0;

  return (
    <div className="space-y-4" data-testid="matching-tab">
      <Card
        title={vi ? "1. Nguồn công bố đối chiếu từ ICTU" : "1. ICTU reference publication sources"}
        testId="craw-ingest-card"
      >
        <p className="mb-2 text-sm leading-relaxed text-slate-600" data-testid="known-publication-source-note">
          {vi
            ? "Hệ thống dùng các công bố đã biết của giảng viên (nhập từ kho lưu trữ ICTU) làm bằng chứng hỗ trợ khi đối sánh với tác giả Scopus ở bước 2. Dữ liệu này không tự xác nhận danh tính tác giả Scopus - việc xác nhận do người rà soát thực hiện."
            : "The system uses lecturers' known publications (imported from the ICTU archive) as supporting evidence when matching against Scopus authors in step 2. This data does not confirm a Scopus author identity on its own - confirmation is done by a reviewer."}
        </p>
        <p className="mb-3 text-sm leading-relaxed text-slate-600">
          {vi
            ? "Để cập nhật công bố đã biết, nhập danh sách giảng viên (tệp JSON có trường known_publications) tại "
            : "To update known publications, import a lecturer list (a JSON file with a known_publications field) on the "}
          <Link to="/imports" className="font-medium text-[#3A5FC3] hover:underline" data-testid="known-publication-import-link">
            {vi ? "Nhập dữ liệu → Thêm giảng viên" : "Data import → Add lecturers"}
          </Link>
          {vi ? "." : " page."}
        </p>

        <details className="border-t border-slate-100 pt-2" data-testid="craw-advanced">
          <summary className="cursor-pointer select-none text-sm font-medium text-slate-500 hover:text-slate-700">
            {vi ? "Bổ sung từ bộ dữ liệu Craw (nâng cao)" : "Add from a Craw dataset (advanced)"}
          </summary>
          <div className="mt-3">
            <p className="mb-3 text-sm leading-relaxed text-slate-600">
              {vi
                ? "Đọc bộ dữ liệu Craw (thu thập từ kho lưu trữ ICTU) đặt sẵn trên máy chủ để bổ sung công bố đã biết cho những giảng viên đã có hồ sơ (ghép qua đường dẫn trang hồ sơ ICTU của từng người). Luôn xem trước trước khi xác nhận."
                : "Reads a Craw dataset (collected from the ICTU archive) placed on the server to add known publications for lecturers who already have a profile (matched through each person's ICTU profile page URL). Always preview before confirming."}
            </p>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Button type="button" variant="secondary" className="w-48" onClick={runPreview} disabled={previewing || applying} data-testid="craw-preview-btn">
                {previewing ? (vi ? "Đang tính toán..." : "Computing...") : vi ? "Xem trước dữ liệu" : "Preview data"}
              </Button>
              <span className="text-sm text-slate-500">
                {vi ? "Chỉ xem trước, chưa ghi dữ liệu nào vào hệ thống." : "Preview only - nothing is saved yet."}
              </span>
            </div>

            {crawMessage && (
              <p className={`mb-3 text-sm font-medium ${crawMessage.kind === "ok" ? "text-emerald-700" : "text-rose-600"}`} role="status" data-testid="craw-message">
                {crawMessage.text}
              </p>
            )}

            {preview && (
              <div className="space-y-3 text-sm text-slate-700" data-testid="craw-preview">
                {notConfigured ? (
                  <p className="rounded-[5px] border border-slate-200 bg-slate-50 p-2.5 leading-relaxed text-slate-600" data-testid="craw-not-configured">
                    {BLOCKED_LABEL.CRAW_SOURCE_NOT_CONFIGURED[locale]}
                  </p>
                ) : (
                  <>
                    {preview.blocked_reason && (
                      <p className="rounded-[5px] border border-amber-200 bg-amber-50 p-2 font-medium text-amber-800" data-testid="craw-blocked">
                        {BLOCKED_LABEL[preview.blocked_reason]?.[locale] ?? translateBlocking(preview.blocked_reason, locale)}
                      </p>
                    )}
                    {otherBlocking.length > 0 && (
                      <ul className="space-y-0.5 text-amber-700">
                        {otherBlocking.map((b, i) => (
                          <li key={i}>• {translateBlocking(b, locale)}</li>
                        ))}
                      </ul>
                    )}
                  </>
                )}
                {sourceCount !== undefined && (
                  <>
                    <ul className="grid gap-x-6 gap-y-0.5 sm:grid-cols-2" data-testid="craw-preview-stats">
                      <li>{vi ? "Giảng viên có trong kho lưu trữ" : "Lecturers in the archive"}: <b>{fmt(sourceCount)}</b></li>
                      <li>{vi ? "Đã tìm thấy hồ sơ tương ứng" : "Matched to a profile"}: <b>{fmt(mappedCount)}</b></li>
                      <li>{vi ? "Chưa tìm thấy hồ sơ tương ứng" : "No matching profile found"}: <b>{fmt(unmappedCount)}</b></li>
                      <li>{vi ? "Liên kết giảng viên – công bố trong nguồn" : "Lecturer–publication links in the source"}: <b>{fmt(preview.preview.source_publication_attribution_count)}</b></li>
                      <li>{vi ? "Hồ sơ nguồn giảng viên mới" : "New lecturer source profiles"}: <b>{fmt(preview.preview.snapshots_to_create)}</b></li>
                      <li>{vi ? "Hồ sơ nguồn giảng viên đã có" : "Lecturer source profiles already stored"}: <b>{fmt(preview.preview.snapshots_already_present)}</b></li>
                      <li>{vi ? "Liên kết giảng viên – công bố mới (sau chống trùng)" : "New lecturer–publication links (after de-duplication)"}: <b>{fmt(preview.preview.known_publications_to_create)}</b></li>
                      <li>{vi ? "Liên kết giảng viên – công bố đã có" : "Lecturer–publication links already stored"}: <b>{fmt(preview.preview.known_publications_already_present)}</b></li>
                      {preview.preview.source_urls_collapsed_into_existing_record > 0 && (
                        <li>{vi ? "Liên kết nguồn gộp vào bản ghi trùng trong cùng hồ sơ" : "Source links merged into a duplicate in the same profile"}: <b>{fmt(preview.preview.source_urls_collapsed_into_existing_record)}</b></li>
                      )}
                    </ul>
                    <p className="text-xs leading-relaxed text-slate-500">
                      {vi
                        ? "Hồ sơ nguồn: mỗi trang hồ sơ giảng viên trên kho lưu trữ là một bản ghi. Liên kết giảng viên – công bố: mỗi công bố được ghi nhận cho từng giảng viên; nhiều đường dẫn nguồn trỏ tới cùng một công bố của một giảng viên chỉ được lưu một lần."
                        : "Source profile: one record per lecturer profile page in the archive. Lecturer–publication link: one row per publication per lecturer; several source URLs pointing at the same publication of one lecturer are stored once."}
                    </p>
                    {unmappedCount !== undefined && unmappedCount > 0 && (
                      <p className="rounded-[5px] border border-slate-200 bg-slate-50 p-2.5 leading-relaxed text-slate-600">
                        {vi
                          ? `${fmt(unmappedCount)} giảng viên trong kho lưu trữ chưa tìm thấy hồ sơ tương ứng trong danh sách giảng viên của hệ thống. Vui lòng kiểm tra xem danh sách giảng viên ICTU đã được nhập đầy đủ hay chưa (mục Nhập dữ liệu → Thêm giảng viên).`
                          : `${fmt(unmappedCount)} lecturers in the archive have no matching profile in the system's lecturer list. Please check whether the ICTU lecturer list has been fully imported (Data import → Add lecturers).`}
                      </p>
                    )}
                    {sourceCount !== undefined && sourceCount > 0 && unmappedCount === 0 && (
                      <p className="rounded-[5px] border border-emerald-200 bg-emerald-50 p-2.5 leading-relaxed text-emerald-800">
                        {vi
                          ? `Trong dữ liệu công bố từ kho lưu trữ ICTU, có ${fmt(sourceCount)} giảng viên được ghi nhận có liên kết công bố. Cả ${fmt(sourceCount)} hồ sơ đã tìm thấy trong danh sách giảng viên của hệ thống.`
                          : `In the ICTU archive data, ${fmt(sourceCount)} lecturers have linked publications. All ${fmt(sourceCount)} profiles were found in the system's lecturer list.`}
                      </p>
                    )}
                  </>
                )}

                {upToDate && (
                  <p className="rounded-[5px] border border-slate-200 bg-slate-50 p-2.5 leading-relaxed text-slate-600" data-testid="craw-up-to-date">
                    {UP_TO_DATE[locale]}
                  </p>
                )}

                {!notConfigured && !upToDate && (
                  <>
                    <label className="flex items-start gap-2 rounded-[5px] border border-slate-200 bg-slate-50 p-2.5">
                      <input
                        type="checkbox"
                        className="mt-0.5"
                        checked={confirmed}
                        disabled={!preview.can_apply || applying}
                        onChange={(e) => setConfirmed(e.target.checked)}
                        data-testid="craw-confirm"
                      />
                      <span>
                        {vi
                          ? "Tôi đã xem kết quả ở trên. Tôi hiểu rằng việc bổ sung dữ liệu này không tự tạo hay xác nhận liên kết giữa giảng viên và tác giả Scopus."
                          : "I have reviewed the result above. I understand this does not create or confirm any link between a lecturer and a Scopus author."}
                      </span>
                    </label>
                    <Button
                      type="button"
                      variant="primary"
                      className="w-48"
                      onClick={runApply}
                      disabled={!preview.can_apply || !confirmed || applying}
                      data-testid="craw-apply-btn"
                    >
                      {applying ? (vi ? "Đang bổ sung dữ liệu..." : "Adding data...") : vi ? "Xác nhận bổ sung" : "Confirm addition"}
                    </Button>
                  </>
                )}
              </div>
            )}
          </div>
        </details>
      </Card>

      <Card
        title={vi ? "2. Tìm giảng viên có thể tương ứng với tác giả Scopus" : "2. Find lecturers who may match a Scopus author"}
        testId="generate-candidates-card"
      >
        <p className="mb-3 text-sm leading-relaxed text-slate-600">
          {vi
            ? "Hệ thống so sánh tên giảng viên với tên tác giả trên Scopus, kết hợp thông tin công bố đã biết (nếu có từ bước 1), để tạo ra danh sách các cặp giảng viên - tác giả Scopus cần người xét duyệt kiểm tra. Đây chỉ là đề xuất, chưa phải danh tính đã được xác nhận. Có thể chạy lại nhiều lần một cách an toàn: không ghi đè quyết định mà REVIEWER đã duyệt hoặc từ chối trước đó, không tự động nâng một đề xuất lên trạng thái đã xác nhận."
            : "The system compares lecturer names with Scopus author names, combined with known publication evidence (from step 1, if any), to produce a list of lecturer-Scopus author pairs for a reviewer to check. These are proposals only, not confirmed identities. It is safe to re-run at any time: it never overwrites a REVIEWER's prior accept/reject decision, and never auto-promotes a proposal to confirmed."}
        </p>
        <Button type="button" variant="primary" className="w-48" onClick={runGenerate} disabled={generating} data-testid="generate-candidates-btn">
          {generating ? (vi ? "Đang tìm kiếm..." : "Searching...") : vi ? "Tạo danh sách đề xuất" : "Create proposed pairs"}
        </Button>

        {generationMessage && (
          <p className={`mt-3 text-sm font-medium ${generationMessage.kind === "ok" ? "text-emerald-700" : "text-rose-600"}`} role="status" data-testid="generate-message">
            {generationMessage.text}
          </p>
        )}

        {generationResult && (
          <>
            <ul className="mt-3 grid gap-x-6 gap-y-0.5 text-sm text-slate-700 sm:grid-cols-2" data-testid="generate-result-stats">
              <li>{t.normalization.matchingRunPairs}: <b>{fmt(generationResult.candidate_roots)}</b></li>
              <li>{vi ? "Từ đối chiếu tên" : "From name matching"}: <b>{fmt(generationResult.name_candidates)}</b></li>
              <li>{vi ? "Từ kho lưu trữ ICTU (bổ sung)" : "From the ICTU archive (added)"}: <b>{fmt(generationResult.craw_assisted_candidates)}</b></li>
              <li>{t.normalization.matchingUnattributedPositions}: <b>{fmt(generationResult.craw_unattributed)}</b></li>
            </ul>
            {generationResult.candidate_roots > 0 ? (
              <p className="mt-3 rounded-[5px] border border-emerald-200 bg-emerald-50 p-2.5 text-sm leading-relaxed text-emerald-800">
                {vi
                  ? "Bước tiếp theo: xem và xét duyệt các cặp được đề xuất trong mục Duyệt đối sánh."
                  : "Next step: review the proposed pairs in the Review queue."}
              </p>
            ) : (
              <p className="mt-3 rounded-[5px] border border-slate-200 bg-slate-50 p-2.5 text-sm leading-relaxed text-slate-600">
                {vi
                  ? "Chưa tìm thấy cặp giảng viên - tác giả Scopus nào phù hợp để đề xuất. Điều này có thể do tên giảng viên và tên tác giả Scopus không đủ tương đồng, hoặc dữ liệu công bố liên quan còn hạn chế. Bạn vẫn có thể tra cứu công bố và đơn vị tác giả bình thường mà không cần bước này."
                  : "No matching lecturer-Scopus author pairs were found to propose. This may be because lecturer and Scopus author names are not similar enough, or because related publication data is limited. You can still browse publications and author affiliations normally without this step."}
              </p>
            )}
          </>
        )}
      </Card>
    </div>
  );
}
