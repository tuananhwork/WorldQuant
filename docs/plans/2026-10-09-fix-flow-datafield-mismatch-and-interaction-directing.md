# Kế Hoạch Triển Khai: Khắc Phục Điểm Gãy Lệch Tần Số Dữ Liệu, Bẫy Nhân Phân Vị và Bổ Sung Nhánh REMAP_FIELDS (ADR-206)

**Trạng thái:** PROPOSED  
**Ngày tạo:** 2026-10-09  
**Mục tiêu:** Khắc phục triệt để 4 điểm gãy logic luồng khiến LLM sinh alpha kém chất lượng được phát hiện từ cuộc kiểm toán toàn diện trace `a3bf80f6a8e51e7554c208c4f403e69a`:
1. **Lệch đơn vị/tần số (Quarterly vs Annual & Frequency Mismatch):** Cartographer làm giàu `DataCartographyContract` với metadata chi tiết (`field_cadence`, `field_unit`, `subuniverse_suitability`).
2. **Bẫy nhân phân vị (Rank Multiplication Trap) & Mù thông tin quy mô:** Generator Prompt tiêm động quy tắc tương tác nhân tố (Factor Interaction Directives): cấm trừ EPS Quý cho EPS Năm nếu chưa scale; cấm nhân `multiply(group_rank, group_rank)` đối với tín hiệu liên tục để chống `CONCENTRATED_WEIGHT`; yêu cầu làm mượt hoặc điều kiện hóa thanh khoản (`trade_when`) với trường quyền chọn thưa trên TOP3000.
3. **Nhánh điều hướng `REMAP_FIELDS`:** Bổ sung `StrategicDecisionType.REMAP_FIELDS` cho Strategist và cập nhật router `_route_after_research_decision` quay lại `data_cartographer_agent` để thay thế trường thưa/lỗi mà không phải vứt bỏ giả thuyết tốt.

---

## 1. Các Giai Đoạn Triển Khai Chi Tiết

### Giai đoạn 1: Làm Giàu Metadata Dữ Liệu tại Data Cartographer
- **Files tác động:**
  - `src/brain_research/llm_contracts/cartography/schemas.py`
  - `src/brain_research/llm_contracts/cartography/tools.py`
  - `src/brain_research/agents/data_cartographer/agent.py`
- **Hành động:**
  1. Thêm model `FieldSpecification(StrictContractModel)` trong `cartography/schemas.py`:
     - `name: str`
     - `cadence: str` (`QUARTERLY`, `ANNUAL`, `DAILY`)
     - `unit: str` (`DOLLAR_PER_SHARE`, `CURRENCY`, `RATIO`, `VOLATILITY_POINT`, `PERCENT`, `UNKNOWN`)
     - `is_event: bool = False`
     - `subuniverse_suitability: str` (`UNIVERSAL_TOP3000`, `LARGE_CAP_ONLY`, `HIGH_LIQUIDITY_ONLY`)
  2. Bổ sung trường `field_specifications: dict[str, FieldSpecification]` vào `DataCartographyContract`.
  3. Cập nhật `InspectSpecsTool` và `DataCartographerAgent` tự động trích xuất metadata từ `catalog.fields` (bao gồm `unit`, `data_type`, `is_event`, tên trường) để phân loại chu kỳ (ví dụ trường bắt đầu bằng `anl4_` hoặc chứa `eps_mean` là Annual; `_quarterly` hoặc `sales`/`assets` là Quarterly; `implied_volatility` là Daily / Large-Cap only).

### Giai đoạn 2: Cập Nhật Prompt & Directive Tương Tác Nhân Tố tại Expression Generator
- **Files tác động:**
  - `src/brain_research/llm_contracts/generation/prompts.py`
  - `src/brain_research/llm_contracts/generation/schemas.py`
  - `src/brain_research/application/generation/generator.py`
- **Hành động:**
  1. Bổ sung `field_specifications: dict[str, Any]` vào `AlphaGenerationInput`.
  2. Cập nhật `GENERATION_SYSTEM_PROMPT` và `build_generation_user_prompt`:
     - **Scale & Horizon Synchronization Rule:** Bắt buộc chuẩn hóa tỷ lệ trước khi so sánh các đại lượng lệch chu kỳ (ví dụ EPS Quý và EPS Năm: dùng tỷ lệ `divide(actual_eps, close)` hoặc chia cho độ lệch chuẩn `eps_std`, cấm trừ thô trực tiếp).
     - **Anti-Concentration Multiplication Rule:** Cấm dùng `multiply(group_rank, group_rank)` để gộp các nhân tố liên tục vì làm bẹp phân phối gây lỗi `CONCENTRATED_WEIGHT`; bắt buộc dùng tổ hợp cộng có trọng số `add(rank_A, rank_B)` hoặc kích hoạt chế độ `trade_when`.
     - **Sub-Universe Liquidity Protection:** Với các trường phái sinh/quyền chọn có độ thưa ngoài TOP1000, bắt buộc điều kiện hóa bằng `adv20` hoặc làm mượt qua `ts_decay_linear(10 đến 20)` để bảo vệ `SUB_UNIVERSE_SHARPE`.

### Giai đoạn 3: Bổ Sung Quyết Định Chiến Lược `REMAP_FIELDS` và Điều Hướng Graph
- **Files tác động:**
  - `src/brain_research/llm_contracts/strategist/schemas.py`
  - `src/brain_research/llm_contracts/strategist/prompts.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
  - `src/brain_research/graph/autonomous.py`
- **Hành động:**
  1. Thêm `REMAP_FIELDS = "REMAP_FIELDS"` vào `StrategicDecisionType`.
  2. Bổ sung `quarantined_concept_fields: list[str]` vào `SynthesisReflectionDecision`.
  3. Cập nhật `STRATEGIST_SYSTEM_PROMPT`: Cho phép Strategist chọn `REMAP_FIELDS` khi phát hiện một trường dữ liệu (như Options IV) gây sập Sub-Universe Sharpe hoặc không tương thích vũ trụ.
  4. Trong `decision_nodes.py`: Xử lý khi `chosen == StrategicDecisionType.REMAP_FIELDS`, đưa các trường gây lỗi vào `quarantined_fields`, giữ nguyên giả thuyết hiện tại, và thiết lập `output["research_decision"] = "REMAP_FIELDS"`.
  5. Trong `persistence_nodes.py` (`_route_after_research_decision`): Khi `decision_value == "REMAP_FIELDS"`, chuyển hướng sang `"data_cartographer_agent"`.
  6. Trong `autonomous.py`: Đăng ký edge `"data_cartographer_agent"` trong conditional edges của `research_decision`.

### Giai đoạn 4: Viết Tests & Kiểm Chứng Toàn Diện (TDD)
- **Files tác động:**
  - `tests/unit/test_cartographer_field_specifications.py`
  - `tests/unit/test_generator_factor_interaction_directives.py`
  - `tests/unit/test_strategist_remap_fields_routing.py`
- **Hành động:**
  - Viết 3 test suites mới kiểm chứng cả 3 khả năng trên.
  - Chạy toàn bộ test suites hiện có bảo đảm không hồi quy.
