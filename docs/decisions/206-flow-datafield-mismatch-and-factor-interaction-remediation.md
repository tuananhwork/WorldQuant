# Quyết định Kiến trúc 206: Khắc Phục Lệch Tần Số Dữ Liệu, Bẫy Nhân Phân Vị và Bổ Sung Nhánh REMAP_FIELDS

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-09  
**Tác giả / Agent:** Codex / Claude  
**Mục tiêu:** Khắc phục triệt để 4 điểm gãy logic luồng khiến LLM sinh alpha kém chất lượng sau nhiều lần chạy được phát hiện từ kiểm toán full trace `a3bf80f6a8e51e7554c208c4f403e69a`:
1. **Lệch đơn vị/tần số (Quarterly vs Annual & Frequency Mismatch):** Cartographer làm giàu `DataCartographyContract` với `field_specifications` chi tiết (`cadence`, `unit`, `subuniverse_suitability`).
2. **Bẫy nhân phân vị (Rank Multiplication Trap) & Mù thông tin quy mô:** Generator Prompt tiêm động Factor Interaction Directives: cấm trừ EPS Quý cho EPS Năm nếu chưa scale; cấm nhân `multiply(group_rank, group_rank)` đối với tín hiệu liên tục để chống `CONCENTRATED_WEIGHT`; yêu cầu làm mượt hoặc điều kiện hóa thanh khoản (`trade_when`) với trường quyền chọn thưa trên TOP3000.
3. **Nhánh điều hướng `REMAP_FIELDS`:** Bổ sung `StrategicDecisionType.REMAP_FIELDS` cho Strategist và cập nhật router `_route_after_research_decision` quay lại `data_cartographer_agent` để thay thế trường thưa/lỗi mà không phải vứt bỏ giả thuyết tốt.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-09-fix-flow-datafield-mismatch-and-interaction-directing.md`
- `docs/decisions/205-llm-schema-streamlining-and-token-efficiency-remediation.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/llm_contracts/cartography/`
- `src/brain_research/llm_contracts/generation/`
- `src/brain_research/llm_contracts/strategist/`
- `src/brain_research/agents/data_cartographer/`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/autonomous.py`

---

## 1. Bối Cảnh & Vấn Đề Thực Tế (Context & Problem Statement)

Kiểm toán toàn diện trace thực tế `a3bf80f6a8e51e7554c208c4f403e69a` chỉ ra 4 nguyên nhân gốc rễ khiến chất lượng alpha chưa bứt phá lên Sharpe 1.25 và Fitness 1.00:
1. **Lệch Đơn Vị Đo Lường Nghiêm Trọng (Quarterly vs Annual):** Cartographer map `actual_eps_value_quarterly` ($0.50 Quý) và `anl4_afv4_eps_mean` ($2.00 Năm), nhưng xuất ra danh sách chuỗi phẳng không có chú thích đơn vị hay chu kỳ. LLM Generator tự ý trừ đại số hai trường này, tạo ra tín hiệu âm thô thiển bóp méo 100% xếp hạng.
2. **Điểm Mù Độ Thưa Dữ Liệu TOP3000:** Dữ liệu Quyền chọn (`implied_volatility_call_30/90`) chỉ thanh khoản ở nhóm 1.000 cổ phiếu lớn, nhưng bị ép chạy trên `TOP3000`. Khi tính `group_rank`, 2.000 cổ phiếu Small-Cap thiếu dữ liệu kéo sập chỉ số `SUB_UNIVERSE_SHARPE`.
3. **Bẫy Nhân Phân Vị (Rank Multiplication):** LLM diễn giải yêu cầu tương tác nhân tố bằng phép `multiply(group_rank, group_rank)`, làm bẹp dúm phân phối về 0 và gây lỗi vi phạm `CONCENTRATED_WEIGHT` của sàn.
4. **Thiếu Nhánh Điều Hướng REMAP_FIELDS:** Khi Strategist phát hiện một trường dữ liệu (như Options IV) gây sập Sub-Universe Sharpe, đồ thị LangGraph chỉ có 2 thái cực: ép Modeler sửa công thức trên tập trường cũ (`DEEP_REFINE`) hoặc bỏ hết làm lại từ đầu (`NEW_HYPOTHESIS`). Hoàn toàn thiếu nhánh quay lại Cartographer để đổi trường dữ liệu.

---

## 2. Quyết Định Kiến Trúc (Architectural Decision)

### 2.1. Làm Giàu Metadata Trường Dữ Liệu tại Data Cartographer
1. Định nghĩa `FieldSpecification(StrictContractModel)` trong `cartography/schemas.py`:
   `name: str`, `cadence: str` (`QUARTERLY`, `ANNUAL`, `DAILY`), `unit: str`, `subuniverse_suitability: str`.
2. `DataCartographyContract` bổ sung `field_specifications: dict[str, FieldSpecification]`.
3. `DataCartographerAgent` tự động trích xuất metadata từ `catalog.fields` để suy diễn chính xác chu kỳ và độ phù hợp vũ trụ cho từng trường được chọn.

### 2.2. Tiêm Động Factor Interaction Directives vào Generation Prompt
1. `AlphaGenerationInput` nhận `field_specifications: dict[str, Any]`.
2. `GENERATION_SYSTEM_PROMPT` và user prompt được bổ sung các quy tắc:
   - **Scale & Horizon Synchronization Rule:** Bắt buộc chuẩn hóa tỷ lệ trước khi so sánh các đại lượng lệch chu kỳ (ví dụ EPS Quý và EPS Năm: dùng tỷ lệ hoặc chia độ lệch chuẩn, cấm trừ thô).
   - **Anti-Concentration Multiplication Rule:** Cấm dùng `multiply(group_rank, group_rank)` đối với các nhân tố liên tục; dùng tổ hợp cộng `add(rank_A, rank_B)` hoặc kích hoạt chế độ `trade_when`.
   - **Sub-Universe Liquidity Protection:** Với các trường thưa ngoài TOP1000, bắt buộc điều kiện hóa bằng `adv20` hoặc làm mượt qua `ts_decay_linear(10 đến 20)`.

### 2.3. Bổ Sung Nhánh Chiến Lược `REMAP_FIELDS` Trong Đồ Thị LangGraph
1. `StrategicDecisionType` bổ sung giá trị `REMAP_FIELDS = "REMAP_FIELDS"`.
2. `SynthesisReflectionDecision` bổ sung `quarantined_concept_fields: list[str]`.
3. Trong `decision_nodes.py`: Khi Strategist chọn `REMAP_FIELDS`, đưa các trường gây lỗi vào `quarantined_fields`, giữ nguyên giả thuyết hiện tại.
4. Trong `persistence_nodes.py` & `autonomous.py`: Khi `research_decision == "REMAP_FIELDS"`, chuyển hướng sang `"data_cartographer_agent"`.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] `DataCartographyContract` cung cấp đầy đủ `field_specifications` với chu kỳ và đơn vị.
- [ ] Generator User Prompt hiển thị rõ ràng tần số (QUARTERLY vs ANNUAL) và quy tắc tương tác nhân tố.
- [ ] `StrategicDecisionType` hỗ trợ `REMAP_FIELDS` và đồ thị LangGraph điều hướng thành công về `data_cartographer_agent`.
- [ ] Các unit tests mới pass 100%, linter ruff và compileall sạch sẽ.
