# Quyết định Kiến trúc 214: Deprecate Frontend UI và Tập Trung Toàn Diện vào Core Alpha Research Engine

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-13  
**Tác giả / Agent:** Claude Code (Core Architecture & Operating Decision)  
**Mục tiêu:** Chính thức đóng băng và đánh dấu deprecated phân hệ Frontend Dashboard (`ui/`), tập trung 100% nguồn lực kỹ thuật, kiểm thử và hạ tầng vào Core Alpha Research Engine (`src/brain_research/`).  
**Nguồn tham chiếu:** `CLAUDE.md`, `ui/`, `src/brain_research/`, ADR-210, ADR-211, ADR-212, ADR-213.  
**Phạm vi tác động:** `CLAUDE.md`, `ui/`, CI/CD pipeline, quy trình phát triển và kiểm thử.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. Hệ thống WorldQuant BRAIN Alpha Factory là một nền tảng nghiên cứu định lượng tự hành (autonomous research platform), tập trung giải quyết các bài toán cốt lõi:
   - Khám phá giả thuyết và lập bản đồ không gian dữ liệu (DataCartographer & Catalog Explorer).
   - Suy luận và biên dịch biểu thức FASTEXPR (Alpha Modeler & AST Stabilizer).
   - Phân tích tương quan, tối ưu hóa danh mục, kiểm thử độ bền vững (In-Sample / Out-of-Sample evaluation).
   - Giao tiếp bảo mật với sàn WorldQuant thông qua Direct API và CLI control plane.
2. Trước đây, phân hệ Web UI (`ui/`) sử dụng Vite, React 19, TypeScript và Tailwind CSS được duy trì để trực quan hoá đồ thị DAG và số liệu simulation. Tuy nhiên, việc duy trì UI gây phân tán nguồn lực phát triển:
   - Các công cụ CLI (`main.py`) đã cung cấp đầy đủ khả năng quản trị, giám sát hàng đợi, chẩn đoán sự cố (`status`, `queue`, `report`, `doctor`, `probe`).
   - Tầng telemetry đã được chuyển giao cho Langfuse REST API và SQLite/PostgreSQL checkpointing.
   - Việc build, lint và test UI trong CI/CD làm tăng thời gian phản hồi (feedback loop) mà không đóng góp trực tiếp vào chất lượng sinh alpha.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chính thức Deprecate Frontend UI (`ui/`):**
   - Đánh dấu trạng thái `[DEPRECATED]` cho thư mục `ui/` và các bundle tĩnh liên quan (`src/brain_research/ui_dist/`).
   - Đóng băng phát triển tính năng mới trên giao diện web. Không refactor hoặc bổ sung components mới vào `ui/`.
2. **Tập trung 100% vào Core Engine (`src/brain_research/`):**
   - Mọi hoạt động phát triển, thiết kế kiến trúc, TDD và refactoring chỉ tập trung vào:
     - 22 nodes của LangGraph DAG tự hành.
     - Hệ thống LLM Contracts (`src/brain_research/llm_contracts/`).
     - Bộ phân tích cú pháp AST, kiểm soát độ bền vững toán học (`domain/ast/`).
     - Tối ưu hoá truy xuất dữ liệu Vector Catalog và bộ nhớ ngữ cảnh.
3. **Ảnh hưởng tới CI/CD Pipeline:**
   - Các kiểm tra chất lượng (Linter, Type Checking, Unit Tests, Integration Tests) tập trung tuyệt đối vào backend Python (`uv`, `ruff`, `mypy`, `pytest`).
   - Loại bỏ hoặc tách rời bước build UI ra khỏi critical path của CI để tối ưu hóa thời gian chạy pipeline.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tối ưu hóa chu kỳ phát triển và thời gian chạy kiểm thử CI/CD (giảm tải việc cài đặt node_modules và build frontend).
  - Tăng độ tập trung vào tính đúng đắn và hiệu năng của thuật toán lượng hóa.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro:* Người dùng muốn quan sát đồ thị trực quan qua trình duyệt.
  - *Giảm thiểu:* `main.py report`, `main.py export-report`, và Langfuse Dashboard qua web browser cung cấp đầy đủ thông tin chi tiết và đồ thị định lượng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `CLAUDE.md` phản ánh rõ trạng thái `[DEPRECATED]` của `ui/`.
2. Kế hoạch CI/CD tập trung vào bộ kiểm tra cốt lõi: `ruff`, `mypy`, `pytest` (Python 3.14 + uv + Postgres 17).
3. Tài liệu kiến trúc và hướng dẫn vận hành ưu tiên giao diện dòng lệnh `main.py` và telemetry Langfuse.
