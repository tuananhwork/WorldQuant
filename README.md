# WorldQuant Brain Alpha Factory

Nền tảng tự hành nghiên cứu và phát triển tín hiệu định lượng (Alpha) cho WorldQuant BRAIN dựa trên Python 3.14 và LangGraph:
**Research & Data Cartography → Expression Generation → AST Validation → Screening Sim & Eval → Full Simulation → Evaluation → Strategist Decision → Post-IS Optimization → Robustness → Promotion → Reconcile → Gated Submit**

Hệ thống tích hợp kiến trúc LangGraph DAG 22 nodes tự hành, vòng lặp học hỏi tự hoàn thiện (Self-Improving Feedback Loop), bộ nhớ phát hiện định lượng dài hạn (Findings Memory), tối ưu hóa đa mục tiêu Pareto (Post-IS Optimizer), kiểm thử độ bền đa kịch bản (Robustness Suite), quản lý tương quan danh mục (Portfolio Correlation), dual-persistence (PostgreSQL / SQLite), Web Dashboard thời gian thực và hệ thống ngắt mạch khẩn cấp (Emergency Stop & Soft Pause).

---

## Tính năng cốt lõi

- **Research Agent**: Thu thập dữ liệu từ các nguồn nghiên cứu được phê duyệt (arXiv, SEC, NBER, OECD, St. Louis FRED, WQ Platform...), gắn thẻ metadata chống look-ahead / data leakage, băm nội dung nguồn và xuất research packet có trích dẫn đầy đủ.
- **Alpha Agent & FASTEXPR Compiler**: Chuyển đổi giả thuyết định lượng thành biểu thức FASTEXPR, đối chiếu catalog trường dữ liệu và toán tử, thẩm định cú pháp AST tĩnh, tính fingerprint băm cấu trúc và loại bỏ alpha trùng lặp.
- **Simulation & Direct API / CDP Adapter**: Hỗ trợ cả Direct API và Headless Chrome/CDP thông qua phiên trình duyệt đã xác thực. Tự động kiểm tra trạng thái sau thao tác, phân định rõ ràng giữa `SIMULATED`, `REAL` và `UNKNOWN_EXTERNAL_RESULT`, không retry mù khi timeout.
- **Evaluation Agent & Multi-Metric Policy**: Đánh giá đa chiều theo policy có phiên bản: Sharpe ratio, fitness, turnover, correlation với danh mục hiện có, khoảng cách Sharpe giữa tập train và test (`is/os` Sharpe gap).
- **Self-Improving Memory & Portfolio Manager**: Tự động lưu lại các pattern thành công/thất bại vào bộ nhớ dài hạn (`findings`) để làm cơ sở điều chỉnh prompt cho các vòng lặp tiếp theo.
- **Dual Persistence & Checkpointing**: Quản lý trạng thái đồ thị qua LangGraph Checkpointer (SQLite `.local/checkpoints.sqlite` cho local hoặc PostgreSQL cho Docker/production), mô hình dữ liệu SQLAlchemy 2.0 và Alembic migrations.
- **Web UI Dashboard**: Giao diện trực quan hiện đại (React, TypeScript, Tailwind CSS, Vite) tích hợp sẵn trong FastAPI: theo dõi luồng đồ thị DAG, biểu đồ telemetry, SSE realtime stream, truy vết phả hệ alpha (lineage tree), catalog explorer và bảng điều khiển an toàn.
- **Quan sát & Giám sát (Langfuse Tracing)**: Hỗ trợ tích hợp sâu Langfuse để trace chi tiết toàn bộ các lời gọi LLM, agent reasoning và kết quả tool execution.
- **Cơ chế kiểm soát an toàn kép**:
  - `emergency-stop`: Ngắt mạch cứng tức thời toàn bộ tiến trình và hủy các tác vụ nền.
  - `pause` / `resume`: Dừng mềm việc khởi tạo các tương tác bên ngoài mới, cho phép các tác vụ đang chạy hoàn tất và reconcile an toàn.
  - Live Submit Gate: Mặc định tắt hoàn toàn (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`), yêu cầu quota dương, kết quả simulation đạt chuẩn, policy approval và submit approval tường minh.

---

## Yêu cầu môi trường & Cài đặt

Dự án yêu cầu **Python >= 3.14** và trình quản lý gói **uv**.

```bash
# 1. Cài đặt và đồng bộ dependencies
uv sync --frozen --extra dev

# 2. Cấu hình biến môi trường
cp .env.example .env
# Chỉnh sửa .env: đặt LLM_API_KEY_FILE tới file cấu hình của local CLIProxyAPI (http://127.0.0.1:8317/v1)
# Đặt quyền bảo mật cho file cấu hình: chmod 600 .env

# 3. Kiểm tra chẩn đoán hệ thống
uv run python main.py doctor
```

---

## Kiểm thử & Chất lượng mã nguồn

Tuân thủ quy chuẩn TDD (Test-Driven Development, coverage >= 80%):

```bash
# Chạy nhanh unit tests (bỏ qua slow tests)
uv run pytest tests/unit -m "not slow" -q

# Chạy toàn bộ test suite
uv run pytest -q

# Kiểm tra độ phủ test (coverage)
uv run pytest --cov=src --cov-report=term-missing

# Linting toàn repo (.claude được tự động exclude trong pyproject.toml)
uv run ruff check .

# Type checking nghiêm ngặt với mypy
uv run mypy src/brain_research main.py
```

---

## Vận hành qua CLI (`main.py`)

`main.py` cung cấp đầy đủ các lệnh vận hành và giám sát:

### 1. Thực thi nghiên cứu (Research Runs)
```bash
# Chạy nghiên cứu đơn lẻ hoặc theo vòng lặp có giới hạn
uv run python main.py run --loop --max-iterations 10

# Chạy worker tự hành nền (Continuous Bounded Worker)
RESEARCH_LOOP_ENABLED=true uv run python main.py worker
```

### 2. Quản lý dừng / khẩn cấp (Emergency & Pause Controls)
```bash
# Kích hoạt ngắt mạch khẩn cấp (ngừng toàn bộ tiến trình)
uv run python main.py emergency-stop

# Gỡ bỏ ngắt mạch khẩn cấp
uv run python main.py clear-emergency-stop

# Tạm dừng mềm (không nhận job mới, chờ job hiện tại settle)
uv run python main.py pause

# Tiếp tục hoạt động sau khi pause
uv run python main.py resume
```

### 3. Báo cáo, Trạng thái & Hàng đợi
```bash
# Xem trạng thái tổng thể
uv run python main.py status

# Xem hàng đợi của một run cụ thể
uv run python main.py queue --run-id <run-id>

# Xem báo cáo chi tiết từ database projection
uv run python main.py report --run-id <run-id>

# Xuất báo cáo ra file (JSON/MD, không ghi đè file có sẵn)
uv run python main.py export-report --run-id <run-id> --output report.json
```

### 4. Quản lý Cổng phê duyệt & Tiền kiểm tra (Safety Approvals & Pre-Check)
```bash
# Phê duyệt chính sách cục bộ cho submit tự hành
uv run python main.py approve-policy --confirm

# Tiền kiểm tra điều kiện nộp bài (IS checks & Self-Correlation) trước khi submit
uv run python main.py check-submit <alpha-id>

# Phê duyệt thủ công một alpha cụ thể để submit
uv run python main.py approve-submit <alpha-id>
```

### 5. Quản lý Data Catalog & Probes
```bash
# Kiểm tra phiên bản / delta dữ liệu và toán tử mới trên platform
uv run python main.py catalog check --check-operators

# Đồng bộ snapshot metadata giàu thông tin cho trường dữ liệu và toán tử
uv run python main.py catalog sync --delay 2.1
# Chỉ đồng bộ 66 toán tử không cần quét data fields
uv run python main.py catalog sync --operators-only
# Ép buộc làm mới danh mục toán tử từ API /operators
uv run python main.py catalog sync --force-operators

# Kiểm tra live contract probe với endpoint bên ngoài
uv run python main.py probe --live
```

### 6. Bảo trì Cơ sở Dữ liệu & Checkpoints
```bash
# Dọn dẹp checkpoint SQLite cũ và tối ưu dung lượng đĩa (vacuum)
uv run python main.py prune-checkpoints --older-than-days 7

# Dọn dẹp bản ghi thực nghiệm mồ côi (orphaned experiments) khỏi cơ sở dữ liệu
uv run python main.py prune-orphaned-experiments --dry-run
uv run python main.py prune-orphaned-experiments --confirm
```

---

## Web Dashboard & REST API

Hệ thống tích hợp sẵn giao diện Dashboard hiện đại tại cổng 8000:

```bash
# Khởi động Web API & Dashboard UI
uv run uvicorn brain_research.api:app --reload
```

Truy cập trình duyệt tại: `http://127.0.0.1:8000` (hoặc `http://127.0.0.1:8000/ui`).

### Tính năng Web UI:
- **Workflow DAG Visualizer**: Hiển thị trạng thái các nút trong LangGraph pipeline.
- **Realtime SSE Stream**: Theo dõi tiến độ từng run theo thời gian thực tại `/api/runs/{run_id}/stream`.
- **Alpha Lineage Explorer**: Truy vết từ tài liệu trích dẫn nguồn đến biểu thức alpha, kết quả mô phỏng và đánh giá.
- **Catalog Explorer**: Tìm kiếm và lọc hàng nghìn dataset fields và operators.
- **Portfolio & Findings Analytics**: Theo dõi ma trận tương quan và các bài học định lượng đã tích lũy.

### Build giao diện UI từ mã nguồn:
```bash
cd ui
npm install
npm run build
cd ..
```
*(Bản build được đóng gói trực tiếp vào `src/brain_research/ui_dist` và phục vụ bởi FastAPI)*.

---

## Chạy với Docker & PostgreSQL

```bash
# Khởi động PostgreSQL 17 và FastAPI backend
docker compose up --build -d

# Kiểm tra trạng thái dịch vụ
docker compose ps
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz

# Chạy migrations cơ sở dữ liệu nếu cần
uv run alembic upgrade head

# Chạy container autonomous worker (profile riêng biệt)
RESEARCH_LOOP_ENABLED=true docker compose --profile worker up --build -d worker
```

### Tích hợp Langfuse Observability Stack (Tùy chọn)

Dự án cung cấp cấu hình đầy đủ cho Langfuse (ClickHouse, MinIO, Redis, PostgreSQL, Langfuse Worker & Web UI):

```bash
docker compose -f docker-compose.langfuse.yml up -d
```

Truy cập Langfuse Web UI tại: `http://127.0.0.1:3000`.

---

## Cấu trúc thư mục dự án

```
.
├── src/brain_research/             # Mã nguồn ứng dụng chính
│   ├── adapters/                   # Browser CDP, Direct API, Live Probe
│   ├── agents/                     # Research, Alpha (Modeler, Strategist), Data Cartographer, Evaluation
│   ├── application/                # LLM client, generation, analysis, optimizer, robustness, tracing
│   ├── benchmark/                  # Memory findings, portfolio metrics, protocols
│   ├── domain/                     # Expressions, AST compiler/stabilizers, policy, catalog, models
│   ├── graph/                      # LangGraph autonomous DAG, workflow builder, state, nodes/
│   ├── persistence/                # SQLAlchemy models, SQLite & Postgres checkpointers
│   ├── ui_dist/                    # Bản build production của Web Dashboard
│   ├── api.py                      # FastAPI routes, SSE streaming, control endpoints
│   └── config.py                   # Pydantic settings loader và policy config
├── ui/                             # Mã nguồn giao diện Web (React, Vite, Tailwind CSS)
├── tests/                          # Bộ kiểm thử (unit, acceptance, contract, fixtures)
│   ├── unit/                       # Unit tests cô lập (đáp ứng tiêu chuẩn TDD)
│   ├── acceptance/                 # Acceptance tests theo luồng workflow
│   └── fixtures/                   # Dữ liệu mẫu kiểm thử hợp đồng (không phải data thật WQ)
├── migrations/                     # Kịch bản di chuyển cơ sở dữ liệu (Alembic)
├── scripts/                        # Script tiện ích (prune_checkpoints, etc.)
├── docs/                           # Tài liệu kỹ thuật dự án (PRDs, specs, decisions)
├── .claude/                        # Vendored ECC tooling (v2.2.0, không chỉnh sửa)
├── main.py                         # CLI entrypoint toàn diện của hệ thống
├── docker-compose.yml              # Cấu hình Docker cho Postgres, API và Worker
├── docker-compose.langfuse.yml     # Cấu hình Docker cho cụm Langfuse Tracing
└── pyproject.toml                  # Cấu hình dependencies (Python 3.14, uv, ruff, mypy, pytest)
```

---

## Nguyên tắc An toàn & Tuân thủ (Safety Gates)

1. **Opt-in Submission**: Việc nộp alpha thật lên WorldQuant hoàn toàn bị khóa theo mặc định (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`). Chỉ được mở khi quota dương, hợp đồng write API được xác thực và có policy approval.
2. **Không Bypass Bot/Auth**: Hệ thống tuyệt đối không tự động vượt CAPTCHA, MFA, xác thực bổ sung hoặc vi phạm rate-limit. Khi phát hiện màn hình đăng nhập hoặc thử thách bảo mật, hệ thống sẽ dừng lại và chuyển trạng thái sang `HUMAN_REVIEW`.
3. **Reconciliation trước Write**: Mọi hành động submit đều yêu cầu xác thực kết quả mô phỏng, đối chiếu ID alpha đã sinh, khóa chống trùng lặp (idempotency key) và xác nhận emergency stop ở trạng thái thông suốt.
