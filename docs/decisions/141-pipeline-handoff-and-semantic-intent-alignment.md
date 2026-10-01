# Quyết định Kiến trúc 141: Đồng Bộ Hóa Ngữ Nghĩa Đa Tầng, Khử Thiên Kiến Prompt và Chuẩn Hóa Chuỗi Handoff Tiền Mô Phỏng

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để 4 điểm gãy luồng và các vi phạm Dev Rules phát hiện qua kiểm toán chi tiết từng bước tiền mô phỏng của `worldquant:iteration-1`:
1. **Khử thiên kiến trong System Prompt của `hypothesis_nodes.py` (Dòng 1328-1330):** Xóa bỏ câu lệnh ép buộc `explicitly combine ... with dynamic market catalysts (analyst revision velocity)` - nguồn cơn định hướng LLM sinh các biểu thức lai tạp kỳ dị ("Frankenstein Expressions"); thay thế bằng chỉ dẫn trung lập tuân thủ 100% `docs/dev_rules/LLM_PROMPT_RULES.md`.
2. **Bảo toàn chuẩn hóa cho các giả thuyết phụ (`extra_hypotheses`) trong `hypothesis_nodes.py` (Dòng 1388-1415):** Áp dụng bắt buộc `normalize_hypothesis_formulation` và `_reconcile_formulation_intents` cho toàn bộ các phần tử trong `batch_res.hypotheses[1:]` trước khi đưa vào `hypothesis_queue`, chống lỗi `UNSUPPORTED_DATA` ở các vòng sau.
3. **Khắc phục bẫy trùng trường và ưu tiên sai lệch trong `FieldIntentMapper` (`pipeline_contracts.py`):** Đưa điểm tương đồng ngữ nghĩa `score` lên trước `coverage` trong sắp xếp `proxies`, áp dụng hiệu chuẩn `eff_cov = 0.90` cho `CANONICAL_FUNDAMENTAL_FIELDS`, phân bổ đa dạng trường dữ liệu độc lập cho từng intent trong cùng một card (`bound_field_names` tracking), và loại bỏ hardcode `analyst_revision_rank_derivative` trong category keywords.
4. **Khắc phục mâu thuẫn chỉ dẫn mẫu số trong `generation.py` (Dòng 3245) và lỗi Logic/Pydantic trong `planning_nodes.py` (Dòng 88-96, 174-191):** Cấm hướng dẫn dùng rank làm mẫu số; sửa lỗi extra field `"statement"` trên `ResearchPacket` khi pivot; sửa công thức tính đếm trùng và logic ngắt sớm `is_unsupported` trong `planner_agent`.

**Nguồn tham chiếu:**
- `docs/plans/2026-09-30-pipeline-handoff-and-semantic-alignment.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`
- `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`
- `docs/decisions/139-remediation-for-trace-f1402f52-quarantine-fallback-and-ast-hardening.md`
- `tests/unit/test_pipeline_handoff_adr140.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/application/generation.py`
- `tests/unit/test_pipeline_handoff_adr140.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán từng bước tiền mô phỏng trong chuỗi thực thi `worldquant:iteration-1` (`load_catalog` $\rightarrow$ `research_agent` $\rightarrow$ `research_manager` $\rightarrow$ `hypothesis_agent` $\rightarrow$ `planner_agent` $\rightarrow$ `expression_agent` $\rightarrow$ `static_validate` $\rightarrow$ `dedupe`) phát hiện 4 điểm nghẽn và vi phạm tiêu chuẩn:
1. **Vi phạm `LLM_PROMPT_RULES.md` (Ép khuôn biểu thức lai tạp):** Dòng 1328-1330 trong `hypothesis_nodes.py` dùng câu lệnh ép buộc `explicitly combine ... with dynamic market catalysts (analyst revision velocity)`, tước đi sự sáng tạo tự do của LLM và ép 100% giả thuyết cơ bản phải ghép với biến phái sinh phân tích.
2. **Gãy chuỗi chuẩn hóa hàng đợi giả thuyết:** Tại dòng 1388-1415 trong `hypothesis_nodes.py`, khi LLM trả về batch nhiều giả thuyết, các giả thuyết phụ `[1:]` bị đẩy thẳng vào `hypothesis_queue` mà không qua bước chuẩn hóa ngữ nghĩa và làm sạch intent (`_reconcile_formulation_intents`), dẫn tới việc các giả thuyết này bị loại bỏ oan ở các vòng sau.
3. **Bẫy gom trường trùng lặp trong `FieldIntentMapper`:** Do `proxies.sort` ưu tiên `coverage` trước điểm tương đồng ngữ nghĩa `score` (item[2]), trường dự báo phân tích có coverage cao (`anl4_*_cfo_median`) luôn thắng các trường BCTC cơ bản (`cashflow_op`). Thêm vào đó, việc thiếu cơ chế tránh trường đã chọn giữa các intent trong cùng một card khiến nhiều intent kinh tế độc lập (`free_cash_flow` và `operating_cash_flow`) bị ép map vào cùng 1 trường duy nhất.
4. **Mâu thuẫn rào chắn mẫu số và lỗi logic Pydantic:** Prompt ở `generation.py:3245` gợi ý dùng `rank normalization` làm mẫu số dù `rank` tiệm cận 0 gây nổ trọng số danh mục. Đồng thời, `planning_nodes.py` truyền thừa trường `statement` vào model `ResearchPacket` và đếm trùng lỗi `missing_intents`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khử Thiên Kiến Prompt trong `hypothesis_nodes.py`:**
   - Thay thế câu lệnh ép buộc tại dòng 1328-1330 bằng chỉ thị kinh tế trung lập: *"Multi-Horizon Signal Dynamics: When evaluating fundamental corporate disclosures, assess whether the economic anomaly operates as a structural multi-day factor or requires complementary liquidity or factor-conditioning to enhance timing. Ensure each factor dimension maintains an independent economic rationale without forcing unnatural factor coupling."*
2. **Bảo Toàn Chuẩn Hóa Toàn Diện cho `hypothesis_queue`:**
   - Trong `hypothesis_nodes.py`, duyệt qua mọi phần tử `extra_f` trong `batch_res.hypotheses[1:]`, bắt buộc chạy qua `normalize_hypothesis_formulation` và `_reconcile_formulation_intents` trước khi đóng gói thành `ResearchHypothesis` và đưa vào `extra_hypotheses_to_enqueue`.
3. **Chuẩn Hóa Ánh Xạ Đa Dạng và Tách Biệt Trường trong `FieldIntentMapper`:**
   - Trong `pipeline_contracts.py`: Đưa điểm tương đồng ngữ nghĩa `item[2]` (score) lên trước `coverage` khi sort `proxies`. Áp dụng `eff_cov = 0.90` cho `CANONICAL_FUNDAMENTAL_FIELDS` nếu coverage $\ge 0.50$.
   - Trong `FieldIntentMapper.map`: Duy trì tập `used_fields_in_card`. Khi chọn trường cho intent tiếp theo, ưu tiên chọn trường chưa nằm trong `used_fields_in_card` để mỗi intent đại diện cho một chiều dữ liệu độc lập.
   - Loại bỏ hardcode `analyst_revision_rank_derivative` khỏi `category_keywords["analyst"]`.
   - Nới lỏng ngưỡng chấp nhận proxy dự phòng xuống `0.65` khi không có exact match.
4. **Chuẩn Hóa Chỉ Dẫn Mẫu Số An Toàn và Tinh Gọn Logic Planning:**
   - Trong `generation.py:3245`: Cấm hướng dẫn dùng `rank` làm mẫu số; hướng dẫn rõ ràng việc dùng hằng số chặn dưới dương: `add(abs(denom), eps)` hoặc `max(abs(denom), eps)` với `eps > 0`.
   - Trong `planning_nodes.py`: Bỏ trường `"statement"` khỏi update của `ResearchPacket`; đồng bộ `"target_intents": list(pivoted.required_intents)` cho cả `updated_hyp`; sửa công thức đếm không đếm trùng `missing_intents` và `unsupported_bindings`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giải phóng hoàn toàn tư duy của LLM khi sinh giả thuyết, không còn bị ép buộc ghép biến phái sinh thưa thớt vào giả thuyết cơ bản.
  - Các giả thuyết phụ trong hàng đợi được bảo vệ toàn vẹn, sẵn sàng được khai phá ở các vòng tiếp theo mà không bị kẹt ở cổng kiểm tra.
  - Mỗi intent trong giả thuyết được gắn với một trường dữ liệu độc lập, khôi phục bản chất đa nhân tố thực thụ của Alpha.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro:* Việc nới lỏng ngưỡng proxy có thể chấp nhận trường có độ khớp ngữ nghĩa thấp hơn.
  - *Giảm thiểu:* Ưu tiên trường exact match trước, sau đó đến approved proxies; chỉ dùng category fallback khi thực sự không có trường nào khác.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_pipeline_handoff_adr140.py` đạt 100% PASS.
- `uv run ruff check src tests main.py` đạt chuẩn, zero warnings/errors.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
- Cập nhật dòng thời gian Quyết định Kiến trúc trong `docs/decisions/README.md`.
