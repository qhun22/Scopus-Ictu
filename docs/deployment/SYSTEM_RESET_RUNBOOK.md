# Runbook: Reset hệ thống (System Reset)

Tài liệu cho người vận hành. Reset xóa toàn bộ dữ liệu nghiệp vụ để nhập lại từ đầu
(ví dụ trước buổi trình diễn). Đây là thao tác phá hủy: chỉ thực hiện khi nhà trường /
quản trị viên đã phê duyệt, trong một khung giờ bảo trì đã thống nhất.

## 1. Cơ chế bảo vệ

| Lớp | Hành vi |
|---|---|
| Cờ `SYSTEM_RESET_ENABLED` | Mặc định `false` trên mọi môi trường (để trống cũng là `false`). Khi tắt: nút Reset ẩn, API trả 410 `SYSTEM_RESET_DISABLED` trước mọi câu SQL. |
| Quyền | Chỉ ADMIN. LECTURER/REVIEWER nhận 403, chưa đăng nhập nhận 401. |
| Xác nhận | Phải gõ đúng `RESET` (chữ hoa). Sai → 422 `RESET_CONFIRMATION_MISMATCH`. |
| Chạy đồng thời | Advisory lock trong giao dịch: yêu cầu thứ hai nhận 409 `SYSTEM_RESET_IN_PROGRESS`; frontend chặn bấm hai lần. |
| Tác vụ đang chạy | Nhập Scopus (RECEIVED/PARSING/VALIDATED), chuẩn hóa công bố hoặc tác giả (`normalization_summary.status` hoặc `normalization_summary.authors.status` = `NORMALIZING`, kể cả khi đợt nhập đã STAGED/APPLIED/CANCELLED), tạo đề xuất (RUNNING), làm giàu đơn vị (RECEIVED/RUNNING) → 409 `SYSTEM_RESET_JOBS_RUNNING`. **Fail-closed:** tác vụ không cập nhật quá 6 giờ vẫn chặn (được đánh dấu "tồn đọng"), vì thời gian không chứng minh được tiến trình đã dừng. Reset không tự đổi trạng thái tác vụ. |
| Kết nối khác giữ khóa | Chờ tối đa 15 giây rồi hủy → 409 `SYSTEM_RESET_BUSY`. |
| Sao lưu bắt buộc | Ghi xong và kiểm tra bản sao lưu rồi mới xóa. Không có thư mục / ghi lỗi → 503 `SYSTEM_RESET_BACKUP_FAILED`, không xóa gì. |
| Schema thay đổi | Mọi bảng phải nằm trong danh sách xóa hoặc giữ của service. Có bảng mới chưa phân loại → 500 `SYSTEM_RESET_SCHEMA_MISMATCH`, không xóa gì. |
| Giao dịch | Toàn bộ trong một giao dịch. Lỗi ở bất kỳ bước nào thì hoàn tác hết. Kiểm tra sau xóa (bảng nghiệp vụ rỗng, không còn tài khoản LECTURER, không còn audit trỏ tới tài khoản đã xóa) phải đạt mới COMMIT. |
| Nhật ký | Mỗi lần reset ghi một sự kiện `SYSTEM_RESET` (bảng đã xóa, số dòng, mã tham chiếu và SHA-256 của bản sao lưu, revision Alembic). Các sự kiện `SYSTEM_RESET` cũ được giữ. |
| Phiên đăng nhập | `auth_version` của mọi tài khoản giữ lại tăng 1: các phiên khác phải đăng nhập lại; người bấm Reset nhận cookie mới và vẫn đăng nhập. |

## 2. Phạm vi

**Xóa (TRUNCATE tường minh, không CASCADE):** scopus_imports, raw_scopus_records,
publications, publication_raw_sources, publication_authors, scopus_authors,
scopus_author_name_variants, organizations, publication_author_affiliations,
publication_author_affiliation_resolutions, publication_author_affiliation_overrides,
affiliation_enrichment_jobs, lecturer_source_snapshots, lecturer_known_publications,
candidate_generation_runs, lecturer_scopus_candidates, lecturer_scopus_candidate_observations,
lecturer_scopus_candidate_evidence, lecturer_scopus_candidate_reviews,
lecturer_scopus_identities, identity_evidence, mapping_reviews, lecturer_primary_scopus_events,
lecturer_publication_exclusion_events, source_contents, source_captures, source_artifacts,
source_analyses, source_records, source_claims, sc_hybrid_contexts, sc_hybrid_events,
sc_hybrid_proposals, sc_hybrid_approvals, sc_hybrid_revocations, sc_hybrid_provenance.

**Xóa bằng DELETE:** lecturers (sau khi gỡ liên kết của tài khoản được giữ).

**Giữ, lọc theo dòng:**

- `users`: giữ ADMIN và REVIEWER (cùng id, mật khẩu, liên kết Google). Xóa LECTURER.
- `user_notifications`: xóa thông báo của tài khoản LECTURER.
- `feedback_reports`, `feedback_comments`: xóa phản hồi và bình luận do LECTURER viết, và
  phản hồi do LECTURER xử lý. Phản hồi của ADMIN/REVIEWER được giữ. Phần bị xóa vẫn nằm
  trong bản sao lưu.
- `audit_events`: giữ `SYSTEM_RESET` và sự kiện tài khoản có người thực hiện và đối tượng
  đều là tài khoản được giữ. Các sự kiện còn lại mô tả dữ liệu đã xóa, vẫn nằm trong bản
  sao lưu.

**Giữ nguyên:** feedback_read_states, feedback_report_seen, sc_hybrid_policies,
source_rule_sets (cấu hình và luật nguồn), alembic_version.

Tài khoản ADMIN/REVIEWER đang liên kết với một hồ sơ giảng viên (`users.lecturer_id`) được
giữ, nhưng **mất liên kết nghiệp vụ** với hồ sơ đó (hồ sơ bị xóa). Nhập lại danh sách giảng
viên **không** tự gắn lại; quản trị viên gắn lại thủ công nếu cần.

Tài khoản LECTURER được tạo lại khi nhập lại danh sách giảng viên (tài khoản đi kèm tệp)
hoặc khi giảng viên đăng nhập Google bằng đúng email trong danh sách. Hồ sơ giảng viên do
quản trị viên thêm tay (không có trong tệp nhập) cần được thêm lại trước khi người đó đăng
nhập; nếu không, đăng nhập Google trả `not_lecturer`.

## 3. Bản sao lưu của reset

- Thư mục: `SYSTEM_RESET_BACKUP_DIR` (đường dẫn tuyệt đối, ngoài Git). Trong
  `compose.prod.yaml` là `/app/data/system_reset_backups` trên volume `ingestion_data`.
  Thư mục được tạo với quyền 0700, tệp với quyền 0600.
- Tệp: `system_reset_<UTC>_<mã>.zip`, kèm `.sha256`. Bên trong có `manifest.json` (định
  dạng, reset_id, thời điểm, người thực hiện, CSDL, phiên bản PostgreSQL, revision Alembic,
  phạm vi, số dòng và SHA-256 từng bảng) và `tables/<bảng>.csv` (COPY từ cùng snapshot với
  lần xóa).
- Tệp được ghi dưới tên `.partial`, fsync, kiểm tra (zip, manifest, SHA-256 và số dòng
  từng bảng) rồi mới đổi tên.
- **Bản sao lưu chứa dữ liệu cá nhân và hash mật khẩu.** Không đưa vào Git, không tải lên
  nơi công khai, không sao chép ra ngoài khi chưa được phép. Việc lưu giữ hay xóa bản sao
  lưu do người vận hành quyết định.
- Một lần reset bị hủy sau bước sao lưu (ví dụ lỗi CSDL) vẫn để lại tệp sao lưu hợp lệ của
  trạng thái chưa đổi.

## 4. Quy trình trên production

Dùng hàm `dc` và `ENV_FILE` như trong `PRODUCTION_RUNBOOK.md`.

0. **Kiểm tra trước khi bật cờ.** Mọi câu SQL chỉ đọc và chạy bằng chính tài khoản ứng
   dụng, không bằng tài khoản quản trị. `<DB_USER>`, `<DB_NAME>` là giá trị trong env-file:

   ```sh
   dc exec db psql -U <DB_USER> -d <DB_NAME>
   ```

   ```sql
   -- a) Tài khoản ứng dụng phải sở hữu mọi bảng. Quyền sở hữu cần cho
   --    ALTER TABLE ... DISABLE/ENABLE TRIGGER, TRUNCATE và LOCK ... ACCESS EXCLUSIVE.
   --    Kết quả phải là 0 dòng.
   select tablename, tableowner from pg_tables
    where schemaname = current_schema() and tableowner <> current_user;
   -- a2) Tài khoản ứng dụng phải sở hữu mọi sequence (TRUNCATE ... RESTART IDENTITY cần
   --     quyền này). Kết quả phải là 0 dòng.
   select c.relname, pg_get_userbyid(c.relowner) from pg_class c
     join pg_namespace n on n.oid = c.relnamespace
    where c.relkind = 'S' and n.nspname = current_schema()
      and c.relowner <> (select oid from pg_roles where rolname = current_user);
   -- b) Không phải superuser, và không thiếu quyền TRUNCATE ở bảng nào. Kết quả phải là: f | 0
   select r.rolsuper,
          (select count(*) from pg_tables t where t.schemaname = current_schema()
            and not has_table_privilege(current_user,
                  format('%I.%I', t.schemaname, t.tablename), 'TRUNCATE'))
     from pg_roles r where r.rolname = current_user;
   -- c) Không có chuẩn hóa đang chạy hoặc tồn đọng. Kết quả phải là 0.
   select count(*) from scopus_imports
    where normalization_summary->>'status' = 'NORMALIZING'
       or normalization_summary->'authors'->>'status' = 'NORMALIZING';
   -- d) Tài khoản staff đang liên kết hồ sơ giảng viên: ghi lại số này,
   --    vì các liên kết sẽ mất sau reset.
   select count(*) from users where role in ('ADMIN', 'REVIEWER') and lecturer_id is not null;
   ```

   ```sh
   # e) Thư mục sao lưu ghi được thật, bởi user của container backend.
   dc exec backend sh -c 'd=/app/data/system_reset_backups; mkdir -p "$d" && f="$d/.write_test" && : > "$f" && rm "$f" && echo writable'
   ```

   Nếu (a), (a2) hoặc (b) không đạt:
   - Dùng tài khoản quản trị để chuyển quyền sở hữu bảng và sequence cho `DB_USER`, theo
     `PRODUCTION_RUNBOOK.md`.
   - **Không cấp SUPERUSER** cho tài khoản ứng dụng để giải quyết vấn đề quyền.
   - Nếu vẫn bấm Reset khi thiếu quyền: reset trả 500 và hoàn tác toàn bộ (không mất dữ
     liệu), nhưng không thực hiện được.

   Sau khi bật cờ (bước 2), `GET /api/v1/system/reset/status` phải trả `running_jobs: []` và
   `stale_jobs: []`. Nếu có tác vụ tồn đọng, xem mục 4a.

1. **Sao lưu toàn cụm độc lập** (ngoài bản sao lưu tự động của reset), **trước mỗi lần reset
   production**, rồi chép bản dump ra **ngoài VPS** qua kênh mã hóa (SSH), kiểm
   `sha256sum -c` sau khi chép:

   ```sh
   set -C
   BACKUP=/srv/scopus-backups/scopus_ictu_pre_reset_$(date -u +%Y%m%dT%H%M%SZ).dump
   dc exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$BACKUP"
   sha256sum "$BACKUP" > "$BACKUP.sha256"
   dc exec -T db pg_restore --list < "$BACKUP" > "$BACKUP.contents"
   ```

2. **Bật cờ:** đặt `SYSTEM_RESET_ENABLED=true` trong env-file của người vận hành, rồi tạo
   lại container backend (`dc up -d backend`). Kiểm tra `GET /api/v1/system/reset/status`
   (đăng nhập ADMIN) trả `enabled: true`, `backup_configured: true`, `running_jobs: []`.
3. **Reset** trên Tổng quan: đối chiếu số liệu trong hộp xác nhận, gõ `RESET`, bấm "Sao
   lưu và reset". Ghi lại mã tham chiếu sao lưu trong thông báo.
4. **Kiểm tra:** Tổng quan về 0; Nhật ký kiểm toán có `SYSTEM_RESET`; tài khoản ADMIN và
   REVIEWER còn đủ; trang Nhập dữ liệu sẵn sàng.
5. **Tắt cờ ngay sau mỗi lần dùng:** đặt lại `SYSTEM_RESET_ENABLED=false` (hoặc xóa dòng),
   rồi tạo lại container backend. Kiểm tra API trả `enabled: false`.

### 4a. Tác vụ đang chạy hoặc tồn đọng chặn reset

Reset không bao giờ tự đổi trạng thái tác vụ và không dừng tiến trình. Người vận hành xử lý:

| Loại (`kind`) | Cách xử lý |
|---|---|
| `scopus_import` | Chờ xong, hoặc hủy đợt nhập (trang Nhập dữ liệu, `POST /imports/{id}/cancel`). |
| `publication_normalization` | Chờ xong, hoặc hủy đợt nhập **khi worker còn chạy**: worker đọc lệnh hủy sau lô đang làm rồi tự ghi trạng thái cuối. Hủy **không** tự sửa `normalization_summary`; nếu worker đã dừng (ví dụ backend khởi động lại giữa chừng), trạng thái `NORMALIZING` ở lại và vẫn chặn reset, xem gạch đầu dòng cuối của mục này. |
| `author_normalization` | Chờ xong, hoặc chạy lại chuẩn hóa tác giả cho đợt nhập đó đến khi hoàn tất. |
| `affiliation_enrichment` | Chờ xong, hoặc hủy job (`POST /affiliations/enrichment/online/{id}/cancel`). |
| `candidate_generation` | Chờ xong. Không có nút hủy. |

- Khởi động lại backend sẽ đánh dấu FAILED cho đợt nhập và job làm giàu bị gián đoạn. Không
  áp dụng cho trạng thái chuẩn hóa hoặc tạo đề xuất.
- Một tác vụ chỉ được đổi trạng thái thủ công trong CSDL khi người vận hành **đã xác minh**
  không còn tiến trình nào có thể ghi: đã dừng mọi container backend, không có script CLI
  nào đang chạy, và đã có bản `pg_dump` (bước 1). Việc này phải được ghi lại. Không làm việc
  này chỉ vì tác vụ đã cũ.

## 5. Khôi phục

### 5a. Từ bản sao lưu của reset (khôi phục dữ liệu ứng dụng)

Khôi phục vào một CSDL **mới, trống**, đã migrate đúng revision trong manifest. Không bao
giờ ghi đè CSDL đang chạy.

```sh
# 1) Kiểm tra tệp (không cần CSDL)
python -m scripts.restore_reset_backup --archive <tệp.zip> --check-only
# 2) Tạo CSDL mới (tên chưa tồn tại), migrate tới revision trong manifest
DB_NAME=<csdl_moi> python -m alembic upgrade <revision>
# 3) Khôi phục (DB_* trỏ tới CSDL mới; tên phải gõ lại đúng)
DB_NAME=<csdl_moi> python -m scripts.restore_reset_backup --archive <tệp.zip> --confirm-database <csdl_moi>
```

Script từ chối (mã thoát 2, không ghi gì) khi: SHA-256 tệp hoặc từng bảng không khớp, tên
CSDL xác nhận sai, revision khác, CSDL đích còn dữ liệu, hoặc thiếu bảng. Nạp theo thứ tự
khóa ngoại trong một giao dịch, đặt lại sequence, rồi đối chiếu số dòng với manifest và
kiểm tra khóa ngoại mồ côi trước khi COMMIT.

Sau khi kiểm tra CSDL mới, việc chuyển ứng dụng sang CSDL đó (hoặc chỉ sao chép phần cần
thiết) là quyết định của người vận hành.

### 5b. Từ bản `pg_dump` toàn cụm

Làm theo mục "Backup and restore verification" trong `PRODUCTION_RUNBOOK.md`: `createdb`
một CSDL mới, `pg_restore --exit-on-error --no-owner --no-privileges`, so sánh số dòng,
revision, sequence và ràng buộc. Không `--clean` lên CSDL đang có dữ liệu.

## 6. Hướng dẫn ngày trình diễn

1. Trước buổi trình diễn: làm mục 4.1 (pg_dump), bật cờ (mục 4.2).
2. Kiểm tra mục 4.0 và không có tác vụ nhập, chuẩn hóa, tạo đề xuất hoặc thu thập đơn vị
   đang chạy hoặc tồn đọng (`running_jobs: []`, `stale_jobs: []`).
3. Reset, ghi lại mã tham chiếu sao lưu.
4. Nhập lại theo thứ tự: danh sách giảng viên → tệp Scopus CSV → chuẩn hóa → thu thập
   đơn vị → tạo đề xuất → rà soát → thống kê → danh sách gộp ID → xuất.
5. Thêm lại các hồ sơ giảng viên do quản trị viên thêm tay (nếu cần đăng nhập Google).
6. Xong thì tắt cờ (mục 4.5).

## 7. Rủi ro và giới hạn đã biết

- Bản sao lưu nằm cùng máy chủ. Nếu mất volume thì mất luôn bản sao lưu; cần sao lưu ra
  ngoài theo chính sách của người vận hành.
- Bản sao lưu chứa dữ liệu cá nhân và hash mật khẩu; cần kiểm soát quyền truy cập thư mục.
  Trước lần reset production đầu tiên, người vận hành ghi lại: nơi giữ bản sao ngoài VPS,
  người giữ, thời hạn lưu và người được phép xóa. Không tự động xóa bản sao lưu.
- Volume production cần đủ dung lượng: mỗi bản sao lưu cỡ vài MB với dữ liệu hiện tại.
- Trạng thái các trigger chống TRUNCATE (`*_forbid_truncate`) được khôi phục đúng như trước
  reset. Trigger đang bị tắt thì vẫn tắt.
- Luồng OAuth Google đầy đủ chưa kiểm thử được trên môi trường cục bộ; chỉ bước tìm và tạo
  tài khoản sau đăng nhập đã được kiểm thử.
- Bảng mới thêm vào schema phải được phân loại trong `system_reset_service.py`, nếu không
  reset sẽ từ chối chạy.
