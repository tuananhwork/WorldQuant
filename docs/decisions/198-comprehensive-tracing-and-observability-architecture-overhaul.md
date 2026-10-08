# Quyết định Kiến trúc 198: Cải Tổ Toàn Diện Kiến Trúc Viễn Trắc & Giám Sát Langfuse (Comprehensive Tracing and Observability Architecture Overhaul)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Khắc phục triệt để các khoảng trống quan sát (observability blindspots) và ô nhiễm dữ liệu viễn trắc (telemetry bloat) được phát hiện qua kiểm toán trace `957277db97de148e88d37f1b2016d2b2` và trace đối chứng `3cf0b960bd2b707e3171c9649b095ec4`: (1) Khử ô nhiễm Root Trace Metadata và chặn rò rỉ thuộc tính biến thể lá; (2) Bổ sung đầy đủ thông tin In-Sample vào node `evaluate` (returns, pnl, composite_score, rejection_reasons, chi tiết checks sàn và batch_summary); (3) Tích hợp tính toán và hiển thị Self-Correlation thời gian thực tại node `evaluate`; (4) Cắt tỉa 80% payload thừa ở node `analyze` và `expression_agent`; (5) Làm giàu Metadata tra cứu cho `simulate_alpha` (alpha_id, platform_url) và `data_cartographer_agent`; (6) Chuẩn hóa Bảng Scores của trace trên Langfuse.  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/reports/2026-10-08-audit-trace-957277db-observability-gap-report.md  
- docs/decisions/167-eager-span-ingestion-and-telemetry-hierarchy.md  
- docs/decisions/169-output-schema-leaning-and-dead-narrative-pruning.md  
- docs/decisions/191-compact-robustness-telemetry-subspans.md  
- Trace Langfuse: `957277db97de148e88d37f1b2016d2b2` (35 simulations, 129 observations)  
- Trace Langfuse: `3cf0b960bd2b707e3171c9649b095ec4` (222 simulations, 734 observations)  

**Phạm vi tác động:**  
- `src/brain_research/application/tracing.py`  
- `src/brain_research/graph/nodes/evaluation_nodes.py`  
- `src/brain_research/graph/nodes/cartography_nodes.py`  
- `src/brain_research/graph/nodes/expression_nodes.py`  
- `src/brain_research/graph/nodes/decision_nodes.py`  
- `src/brain_research/graph/nodes/decision_promotion.py`  
- `tests/unit/test_tracing_observability_adr198.py`  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán dữ liệu thực nghiệm trace **`957277db97de148e88d37f1b2016d2b2`** (Run ID: `run-894c5bac-4011-42bd-ae26-cec12d51b811`) phát hiện các điểm nghẽn nghiêm trọng về năng lực quan sát (Observability):

1. **Điểm mù nặng tại Node `evaluate` & `evaluate_alpha`:**
   - Khi ứng viên có kết quả mô phỏng xuất sắc (Sharpe 1.75, Fitness 1.11, PnL $7.02M, Returns 14.2%), span output của `evaluate_alpha` chỉ ghi mỗi 3 số (`sharpe`, `fitness`, `turnover`), **hoàn toàn giấu nhẹm `returns` và `pnl`**.
   - Output của `evaluate_alpha` chỉ báo `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT` mà không hiển thị chi tiết các check nào đã PASS (Sharpe, Fitness, Sub-universe) và check nào bị FAIL.
   - Node `evaluate` (AGENT) nuốt chửng trường `rejection_reasons` (chỉ thấy chữ `REJECTED` mà không biết lý do tại sao) và chỉ ghi đè kết quả của 1 ứng viên cuối cùng trong batch, làm mù kết quả của 3 ứng viên còn lại trong lô.
   - Trường `self_correlation` tại node eval luôn luôn là `null` vì chỉ đợi sàn tính (đang PENDING) mà không tự tính cục bộ.
2. **Ô nhiễm nghiêm trọng ở Root Trace Metadata (Leaked Leaf Attributes):**
   - Root Trace Metadata bị phình to tới **66 keys**, trong đó bị rò rỉ toàn bộ các thuộc tính lá của biến thể con cuối cùng: `variant_id: candidatepk-...-opt-s1v0-decay-5`, `test_index: 2`, `optimizer_step: 2`, `operation_key: sim-opt-run-...`.
   - Điều này làm người vận hành hiểu sai bức tranh tổng thể của toàn bộ Run.
3. **Lãng phí dung lượng và trùng lặp dữ liệu (Telemetry Bloat):**
   - Node `analyze` trả về output khổng lồ tới **8.2 KB**, trong đó `diagnostic_report` lặp lại `diagnostic_summary` và `failure_context`. Trường `failure_category` lưu nguyên biểu thức dài 267 ký tự thay vì lưu mã lỗi.
   - Node `expression_agent` lặp lại biểu thức 4 lần trong cùng một output payload và nhồi nhét cả hợp đồng `allocation_contract` (1.6 KB) cùng 7 danh sách rỗng (`[]`) vào metadata của LLM generation span.
4. **Thiếu khả năng tra cứu (Indexing Blindspots) tại `simulate_alpha` & `data_cartographer_agent`:**
   - Span `simulate_alpha` không đưa `alpha_id` vào Metadata (chỉ có trong output), khiến không thể tìm kiếm trên Langfuse theo `metadata.alpha_id`.
   - Node `data_cartographer_agent` chỉ trả về vỏn vẹn `{"status": "RUNNING"}`, không hiển thị các trường dữ liệu và intent đã được ánh xạ.
5. **Lỗi kiểu dữ liệu trong Bảng Scores của Trace:**
   - Score `evaluation_verdict` đăng ký kiểu `CATEGORICAL` nhưng lại ghi số `0` thay vì chuỗi `"REJECTED"`.
   - Bảng Scores hoàn toàn bỏ sót điểm số lợi nhuận `returns` và điểm tổng hợp `composite_score`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Khử Ô Nhiễm và Phân Tầng Metadata Gốc (Trace Root Cleansing)
1. **Cô lập Scope của `propagate_attributes` (`src/brain_research/application/tracing.py`):**
   - Chỉ cho phép lan truyền các thuộc tính bất biến của Run: `run_id`, `version`, `release`, `environment`, `iteration_limit`, `adapter_mode`, `theme`.
   - Ngăn chặn triệt để việc các sub-spans của `optimizer`, `robustness`, `simulation` ghi đè các trường lá (`variant_id`, `test_index`, `optimizer_step`, `worker_idx`, `candidate_id`) lên Root Trace Metadata.
2. **Bổ sung Metadata tổng kết Run:**
   - Tại biên kết thúc (`run_boundary`), Root Trace Metadata được cập nhật các chỉ số tổng hợp: `total_simulations`, `total_candidates`, `passed_candidates_count`, `run_verdict`.

### B. Chuẩn Hóa Toàn Diện Node `evaluate` & Span `evaluate_alpha:*`
1. **Làm giàu Output của Span `evaluate_alpha` (`evaluation_nodes.py:660-670`):**
   - Bổ sung đầy đủ:
     - `returns`: Lợi nhuận hàng năm thực tế (ví dụ: `0.1420`).
     - `pnl`: Lợi nhuận danh mục thực tế (ví dụ: `7023850`).
     - `composite_score`: Điểm tổng hợp đa mục tiêu dùng để xếp hạng.
     - `checks_summary`: Danh sách các checks cụ thể có trạng thái (`{'LOW_SHARPE': 'PASS', 'CONCENTRATED_WEIGHT': 'FAIL', ...}`).
     - `units_warning`: Cảnh báo đơn vị nếu có từ WorldQuant Brain.
     - `policy_deltas`: Khoảng cách thặng dư/thiếu hụt so với ngưỡng chính sách (`{'sharpe_delta': +0.50, 'fitness_delta': +0.11}`).
2. **Chữa lỗi mù Batch ở Node `evaluate` (AGENT Span, `evaluation_nodes.py:830-845`):**
   - Đưa `rejection_reasons` của best candidate lên tầng cao nhất của output.
   - Thêm trường `batch_overview`: Bảng tóm tắt kết quả của toàn bộ các candidates trong batch (không chỉ riêng 1 candidate cuối cùng).
   - Đưa `candidate_id` của best candidate vào Metadata của node `evaluate`.

### C. Tích Hợp Tính Toán & Hiển Thị Self-Correlation Thời Gian Thực
1. **Tính tương quan cục bộ thời gian thực (`Real-Time Local Self-Correlation`):**
   - Tại node `evaluate` (`src/brain_research/graph/nodes/evaluation_nodes.py`):
   - Ngay khi nhận được kết quả mô phỏng có chuỗi PnL (`daily_pnl` hoặc `returns_series`), nếu sàn trả về check `SELF_CORRELATION` là `PENDING`:
   - Node `evaluate` lập tức nạp kho vector từ `known_os_daily_pnl` và gọi `check_signal_correlation` cục bộ.
   - Hiển thị giá trị tương quan Spearman thực tế (ví dụ: `"self_correlation": 0.1842`, `"self_correlation_status": "DECORRELATED"`) trực tiếp vào output của span `evaluate_alpha` và node `evaluate` thay vì để giá trị rỗng `null`.

### D. Cắt Tỉa Telemetry Bloat (Lean Observation Payload)
1. **Tinh giản Node `analyze` (`evaluation_nodes.py:890-930`):**
   - Cắt bỏ `diagnostic_report` khổng lồ (3.8 KB); hợp nhất thành một bản ghi cô đọng `diagnostic_summary` (<500 ký tự).
   - Sửa lỗi `failure_category`: Chỉ lưu tên mã lỗi (ví dụ `CONCENTRATED_WEIGHT`), cấm dump biểu thức alpha vào trường này.
2. **Khử trùng lặp tại Node `expression_agent` & `llm:GeneratedAlphaBatch`:**
   - Xóa bỏ việc lặp lại biểu thức 4 lần; chỉ lưu danh sách `candidate_ids` và `expressions` trong output.
   - Trong metadata của Generation: Lọc bỏ toàn bộ các key danh sách rỗng (`[]`), loại bỏ `allocation_contract` cồng kềnh (1.6 KB) ra khỏi metadata, chỉ lưu `allocation_id` và `theme`.

### E. Làm Giàu Metadata Tra Cứu (Fast Indexing)
1. **Làm giàu Metadata cho `simulate_alpha`:**
   - Đưa `alpha_id` (ví dụ `3qVVwMXe`) và `platform_url` (`https://platform.worldquantbrain.com/alphas/{id}`) vào Metadata để cho phép người dùng click trực tiếp từ Langfuse sang WorldQuant Brain.
2. **Làm giàu Metadata cho `data_cartographer_agent`:**
   - Đưa `opportunity_id`, `selected_theme`, `target_categories`, `fields_count` vào Output và Metadata.

### F. Chuẩn Hóa Bảng Scores Trên Langfuse
- Sửa lỗi `evaluation_verdict`: Ghi chuỗi phân loại chuẩn (`"PASSED"` hoặc `"REJECTED"`).
- Bổ sung các Scores định lượng còn thiếu:
  - `returns`: Lợi nhuận hàng năm (Numeric).
  - `composite_score`: Điểm xếp hạng đa mục tiêu (Numeric).
  - `primary_failure_reason`: Mã lỗi chính (Categorical: `CONCENTRATED_WEIGHT`, `LOW_FITNESS`, v.v.) để phục vụ lọc trace trên giao diện Langfuse.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

1. **Tác động tích cực:**
   - Giảm hơn 50% kích thước dữ liệu viễn trắc (payload bytes) gửi lên Langfuse API, giảm thiểu nguy cơ nghẽn mạng I/O telemetry.
   - Người vận hành có thể nắm bắt 100% nguyên nhân thất bại ngay trên giao diện danh sách trace mà không cần mở sâu từng log.
   - Cho phép click 1-click từ Langfuse sang thẳng Alpha trên WorldQuant Brain Dashboard.
   - Loại bỏ hoàn toàn điểm mù về Self-Correlation trong các vòng lặp nghiên cứu.
2. **Rủi ro & Biện pháp giảm thiểu:**
   - *Rủi ro tương thích ngược:* Các công cụ phân tích trace cũ có thể phụ thuộc vào cấu trúc output cũ.  
     *Biện pháp:* Giữ nguyên các trường output cốt lõi (`passed`, `verdict`, `sharpe`, `fitness`, `turnover`), chỉ bổ sung thêm các trường mới mà không xóa bỏ trường chuẩn.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test TDD (`tests/unit/test_tracing_observability_adr198.py`):**
   - Kiểm chứng span `evaluate_alpha` chứa đầy đủ `returns`, `pnl`, `composite_score`, và `checks_summary`.
   - Kiểm chứng node `evaluate` tính toán và hiển thị `self_correlation` cục bộ khi simulation trả về chuỗi PnL.
   - Kiểm chứng Root Trace Metadata không chứa các thuộc tính lá (`variant_id`, `optimizer_step`).
   - Kiểm chứng output của `analyze` không vượt quá 2,000 ký tự và `failure_category` là mã enum hợp lệ.
2. **Kiểm tra viễn trắc thực tế (Mock / Probe Verification):**
   - Chạy thử nghiệm một iteration mô phỏng và xác nhận trên Langfuse:
     - Bảng Scores có đầy đủ `returns`, `composite_score`, và `evaluation_verdict` hiển thị chuỗi `"REJECTED"`.
     - Span `simulate_alpha` có metadata `alpha_id` và `platform_url`.
3. **Chất lượng mã:**
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
