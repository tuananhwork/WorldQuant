# KẾ HOẠCH HÀNH ĐỘNG: NÂNG CẤP BỘ LỌC DỮ LIỆU ĐA TẦNG (2-STAGE DATAFIELD CURATION), NỚI LỎNG INTENT MAPPING VÀ GIẢI PHÓNG VÒNG ĐỜI REFINEMENT

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-28  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để 4 bất cập kỹ thuật đã được xác thực qua Báo cáo kiểm toán `docs/reports/2026-09-28-audit-datafields-theme-selection-and-refinement-bottlenecks.md`:
1. Chuyển `required_intent_fields` từ ràng buộc bắt buộc (Hard Mandatory) sang gợi ý ưu tiên mềm (Soft Prompt Guidance).
2. Xây dựng cơ chế lựa chọn Datafields 2 tầng linh hoạt: Top-K Category Candidate Pool + Node LLM Data Architect (`llm:SelectThematicDatafields`) để gạn lọc 12–18 trường tối ưu nhất.
3. Giải phóng logic Refinement: Loại bỏ `parent_fields.issubset` cơ học trong `alpha_agent.py`, cho phép tự do hoán đổi `grouping_fields` và conditioning fields.
4. Cân bằng tỷ trọng danh mục trường: 70–80% Trường cơ bản (Raw Fields) và 20–30% Trường phái sinh (Derivative Fields).

**Tài liệu tham chiếu:**
- `docs/reports/2026-09-28-audit-datafields-theme-selection-and-refinement-bottlenecks.md`
- `src/brain_research/application/generation.py`
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/graph/nodes/decision_nodes.py`

**Giả định (Assumptions):**
- Mọi trường dữ liệu đưa vào đều phải vượt qua Stage 1 Scope Gate (`USA`, `TOP3000`, `delay=1`, `is_event=False`).
- Node LLM Data Architect sử dụng cấu hình model tốc độ cao (`temperature=0.0`, strict schema) với độ trễ < 1.0 giây.

**Câu hỏi mở (Open Questions):**
- Node LLM Data Architect nên được tích hợp trực tiếp bên trong `context_compiler.py` hay tạo thành một LangGraph Node độc lập? (Khuyến nghị: Tích hợp như một service callable trong `context_compiler.py` và `generation.py` để tương thích cả LangGraph lẫn CLI/Lab runs).

**Lịch sử thay đổi (Changelog):**
- 2026-09-28: Khởi tạo kế hoạch khắc phục 4 bất cập với kiến trúc 2-Stage Datafield Curation và gỡ bỏ `issubset` gate.

---

## I. KIẾN TRÚC VÀ CÁC THAY ĐỔI CỐT LÕI

### Giai đoạn 1: Nới lỏng Intent Mapping & Chuyển sang Soft Preference Prompt (Bất cập 1)
* **File mục tiêu**: `src/brain_research/application/generation.py`
* **Thay đổi chi tiết**:
  1. Loại bỏ logic xem `required_intent_fields` là điều kiện lọc cú pháp cứng:
     - Không gán `intent_map_is_authoritative` làm điều kiện loại trừ các trường khác ngoài danh sách intent.
  2. Bổ sung block gợi ý mềm trong System/User Prompt của `GeneratedAlphaBatch`:
     ```text
     RECOMMENDED INTENT GUIDANCE:
     The economic hypothesis suggests focusing on concepts related to: [intent_field_1, intent_field_2].
     Use these fields if they directly express the anomaly, but you are free to combine any allowed fields from the catalog.
     ```
  3. Cho phép LLM chủ động chọn trường đại diện tốt nhất cho intent mà không ép buộc phải có đủ 100% tên trường trong từng expression đơn lẻ.

---

### Giai đoạn 2: Xây dựng Cơ chế 2-Stage Datafield Curation (Bất cập 2 & 4)
* **File mục tiêu**: `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation.py`
* **Kiến trúc luồng xử lý**:

```
[Hypothesis & Research Packet]
              │
              ▼
  Stage 1: Multi-Category Vector Retrieval (Candidate Pool ~ 30-45 fields)
  - Quét qua tất cả Target Categories có trong Giả thuyết (Fundamental, Analyst, Option, Price Volume, Model).
  - Trích xuất Top-8 đến 10 trường cho mỗi Category thông qua Hybrid Vector/BM25 Search.
  - Áp dụng trần tỷ trọng: Đảm bảo ít nhất 70% Candidate Pool là Raw Market & Accounting Fields.
              │
              ▼
  Stage 2: LLM Data Architect (`llm:SelectThematicDatafields`)
  - Nhận input: Hypothesis Statement, Target Universe & Candidate Pool (Tên trường, Phân loại, Mô tả, Update Frequency).
  - LLM Data Architect phân loại và lựa chọn 12-18 trường theo Schema:
    {
      "selected_fields": ["close", "vwap", "volume", "adv20", "parkinson_volatility_20", "subindustry"],
      "field_roles": [
        {"field": "vwap", "role": "CORE_PRICE_ANCHOR"},
        {"field": "volume", "role": "EXHAUSTION_SIGNAL"},
        {"field": "parkinson_volatility_20", "role": "REGIME_RISK_NORMALIZATION"}
      ],
      "recommended_grouping_fields": ["subindustry", "industry"]
    }
              │
              ▼
[Expression Generator: Nhận danh sách 12-18 trường tinh túy nhất]
```

* **Lợi ích**:
  - Không bị phụ thuộc vào trần fix cứng của từng Category.
  - LLM tự động ghép cặp đúng các trường có tính chất bổ trợ ngữ nghĩa kinh tế.
  - Loại bỏ hoàn toàn hiện tượng tranh chấp chỗ (*Field Starvation*).

---

### Giai đoạn 3: Giải phóng Vòng đời Refinement trong `AlphaAgent` (Bất cập 3)
* **File mục tiêu**: `src/brain_research/agents/alpha_agent.py`
* **Thay đổi chi tiết**:
  1. **Xóa bỏ triệt để đoạn mã kiểm tra `parent_fields.issubset`** tại:
     - `refine_candidate_with_llm` (dòng ~1621)
     - `refine_with_strategic_directive` (dòng ~2580)
  2. **Thay thế bằng cơ chế Kiểm soát Kế thừa Mềm (Soft Lineage Anchor)**:
     - Chỉ yêu cầu biểu thức con giữ lại **ít nhất 1 trường tín hiệu kinh tế cốt lõi** (*Core Signal Field*, ví dụ: `close`, `vwap`, `sales`, `debt`, `volume`...) hoặc giữ lại cấu trúc toán tử lõi.
     - **Cho phép tự do 100% đối với Grouping Fields**: LLM hoàn toàn được quyền đổi từ `pv13_..._sector` sang `subindustry`, `industry` theo đúng chỉ thị của Strategist.
     - Cho phép thêm các trường chuẩn hóa rủi ro mới (`parkinson_volatility`, `implied_volatility_skew`, `ts_decay_linear`).

---

## II. KẾ HOẠCH TRIỂN KHAI THEO QUY TRÌNH TDD (RED-GREEN-REFACTOR)

### Bước 1: Viết Unit Tests kiểm chứng lỗi (Red Phase)
- **Test 1 (`tests/unit/test_field_intent_soft_preference.py`)**: Kiểm tra rằng khi `required_intent_fields` chứa `earnings_per_share_maximum`, generator không ép biểu thức phải chứa trường này nếu giả thuyết thuần về `operating_income/sales`.
- **Test 2 (`tests/unit/test_two_stage_datafield_curation.py`)**: Kiểm tra bộ lọc 2 tầng lấy được đầy đủ các trường từ nhiều Category khác nhau (bao gồm cả Options Skew lẫn Fundamental) mà không bị nghẽn ở quota 20 fields.
- **Test 3 (`tests/unit/test_refinement_grouping_field_switch.py`)**: Kiểm tra khi Strategist yêu cầu đổi từ `pv13_sector` sang `subindustry`, `refine_with_strategic_directive` chấp nhận và compile thành công candidate con thay vì trả về danh sách rỗng.

### Bước 2: Cập nhật mã nguồn ứng dụng (Green Phase)
- Triển khai code trong `src/brain_research/agents/alpha_agent.py`, `context_compiler.py`, `generation.py`.
- Chạy toàn bộ test suite để đạt trạng thái PASS:
  ```bash
  uv run pytest tests/unit -m "not slow" -q
  ```

### Bước 3: Tối ưu & Tái cấu trúc (Refactor Phase)
- Đảm bảo kiểm tra kiểu tĩnh strictly: `uv run mypy src/brain_research`
- Đảm bảo linting sạch sẽ: `uv run ruff check src tests`

---

## III. TIÊU CHÍ NGHIỆM THU (ACCEPTANCE CRITERIA)

1. **Khả năng kế thừa Refine**: Tỷ lệ Refine thành công khi Strategist chỉ đạo đổi Grouping Field đạt **100%** (không còn tình trạng `REFINEMENT_PRODUCED_NO_CANDIDATES` do lỗi `issubset`).
2. **Độ phủ đa Category**: Với các giả thuyết đa nhân tố (Fundamental + Option Skew + Beta), danh sách prompt fields của LLM luôn chứa ít nhất 1-2 trường đại diện cho mỗi Category mục tiêu.
3. **Chất lượng biểu thức**: Biểu thức sinh ra tập trung vào nhân tố kinh tế chính, không bị nhồi nhét các trường intent không liên quan.
4. **Độ ổn định hệ thống**: 100% test fast unit test pass, coverage $\ge 80\%$, ruff & mypy hoàn toàn sạch lỗi.
