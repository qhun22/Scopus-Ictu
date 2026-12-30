# Scopus-Ictu

Đồ án tốt nghiệp của em: hệ thống **đối soát công bố khoa học Scopus với dữ liệu giảng viên ICTU**
(Trường Đại học Công nghệ Thông tin và Truyền thông - Đại học Thái Nguyên).

Sinh viên thực hiện: **Trương Quang Huy (qhun22)**

## Đồ án làm gì

Hiện tại muốn biết một giảng viên của trường có bao nhiêu bài báo Scopus thì thường phải tra tay:
xuất file CSV từ Scopus, rồi dò từng tên tác giả với danh sách giảng viên. Cách này rất dễ sai vì:

- Một người có thể có nhiều Scopus Author ID.
- Tên tiếng Việt bị viết theo nhiều kiểu (có dấu, không dấu, đảo họ tên...).
- Có nhiều giảng viên trùng tên nhau.
- Đơn vị (affiliation) ghi trên bài báo không thống nhất.

Hệ thống của em gom dữ liệu từ 2 nguồn (danh sách giảng viên ICTU và file xuất từ Scopus), chuẩn hóa lại,
tự gợi ý bài báo nào thuộc giảng viên nào kèm độ tin cậy, sau đó cho người duyệt xác nhận hoặc từ chối.
Mọi thao tác đều được lưu lịch sử để kiểm tra lại được.

## Chức năng chính

- **Đăng nhập và phân quyền:** 3 vai trò Quản trị viên (ADMIN), Người duyệt (REVIEWER) và Giảng viên (LECTURER).
  Đăng nhập bằng JWT lưu trong cookie, có thêm đăng nhập Google cho email `@ictu.edu.vn`.
- **Quản lý tài khoản:** sửa hồ sơ, đổi vai trò, khóa/mở khóa, đặt lại mật khẩu, có thông báo và nhật ký cho từng tài khoản.
- **Danh sách giảng viên:** import, hoàn tác (rollback), lưu nguồn gốc từng bản ghi, phát hiện trùng tên.
- **Import file CSV Scopus:** kiểm tra trùng file bằng SHA-256, xem tiến độ, hủy giữa chừng, xem lịch sử, xóa an toàn.
- **Chuẩn hóa công bố:** gộp bài trùng theo mã EID, giữ lại nguồn gốc dòng dữ liệu thô.
- **Ghép tác giả với giảng viên:** sinh các cặp ứng viên, chấm điểm độ tin cậy (so khớp tên mờ, email, đơn vị, mã giảng viên).
- **Duyệt kết quả ghép:** hàng chờ duyệt, lịch sử duyệt, xử lý riêng các trường hợp trùng tên (bắt buộc có căn cứ phân biệt).
- **Đối soát đơn vị (affiliation):** xử lý tài khoản giảng viên chưa liên kết, gộp nhiều Scopus ID về một người.
- **Trang "Công bố của tôi":** giảng viên tự xem danh sách bài báo của mình và gửi phản hồi nếu thấy sai.
- **Dashboard và báo cáo:** thống kê, biểu đồ, tìm kiếm, nhật ký hệ thống (audit log).
- **Chatbot hỗ trợ (tùy chọn):** trả lời câu hỏi về hệ thống. Có thể dùng Claude hoặc Gemini, dữ liệu cá nhân được che trước khi gửi đi.

## Công nghệ sử dụng

| Phần | Công nghệ |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Cơ sở dữ liệu | PostgreSQL |
| Xử lý dữ liệu | pandas, rapidfuzz (so khớp tên mờ) |
| Frontend | React, TypeScript, Vite, Tailwind CSS, Ant Design, Chart.js |
| Kiểm thử | pytest (unit + integration) |
| Triển khai | Docker Compose, Nginx, Cloudflare Tunnel, GitHub Actions |

## Cấu trúc thư mục

```
Scopus-Ictu/
├─ backend/
│  ├─ app/
│  │  ├─ api/v1/        các API endpoint
│  │  ├─ core/          cấu hình, bảo mật
│  │  ├─ models/        bảng CSDL (SQLAlchemy)
│  │  ├─ schemas/       kiểu dữ liệu vào/ra (Pydantic)
│  │  └─ services/      xử lý nghiệp vụ: parser, normalization, matching, chatbot...
│  ├─ alembic/          migration CSDL
│  ├─ scripts/          script tạo tài khoản demo, chạy thử, benchmark
│  └─ tests/            unit test và integration test
├─ frontend/
│  └─ src/pages/        các trang: Dashboard, Imports, Lecturers, Publications, ApprovalQueue...
├─ data/                chỉ có schema và chỗ để dữ liệu, không có dữ liệu thật
├─ deploy/              cấu hình Nginx và Cloudflare Tunnel mẫu
├─ docs/                tài liệu triển khai
└─ compose*.yaml        chạy bằng Docker
```

## Cách chạy thử

### 1. Chuẩn bị

- Python 3.11 trở lên
- Node.js 20 trở lên
- PostgreSQL (hoặc dùng Docker)

### 2. Backend

```bash
cd backend
cp .env.example .env        # sửa lại user/mật khẩu PostgreSQL và SECRET_KEY
python -m pip install -e ".[dev]"
python -m alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Tạo tài khoản demo:

```bash
DEMO_USER_PASSWORD=matkhau_cua_ban python -m scripts.seed_demo_users
```

### 3. Frontend

```bash
cd frontend
npm ci
npm run dev
```

Mở trình duyệt vào `http://localhost:5173`.

### 4. Hoặc chạy bằng Docker

```bash
docker compose -f compose.yaml -f compose.local.yaml up --build
```

## Chạy test

```bash
cd backend
python -m pytest -q
```

Test chạy trên một CSDL riêng, không đụng vào CSDL đang dùng để phát triển
(xem `backend/tests/conftest.py`). Trên CI thì đặt `ENVIRONMENT=test` và `TEST_DATABASE_URL`.

## Về dữ liệu

Repo **không chứa dữ liệu thật** của giảng viên hay file xuất từ Scopus. Trong repo chỉ có:

- Schema của bộ dữ liệu (`data/lecturers/schema/`, `data/source_claims/schema/`).
- Dữ liệu test giả lập (email dạng `example.invalid`).

File `.env`, mật khẩu, dữ liệu thật đều nằm trong `.gitignore`.

## Triển khai lên VPS

Các bước cài trên Linux/VPS, cấu hình Nginx, HTTPS, sao lưu và khôi phục em ghi trong
[docs/deployment/PRODUCTION_RUNBOOK.md](docs/deployment/PRODUCTION_RUNBOOK.md).

## Ghi chú

- Migration CSDL chỉ thêm mới, không sửa lại migration cũ.
- Đây là sản phẩm phục vụ đồ án tốt nghiệp, chưa phải bản phát hành chính thức của trường.
