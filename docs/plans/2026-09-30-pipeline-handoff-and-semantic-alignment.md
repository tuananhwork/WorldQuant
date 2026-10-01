# Kế hoạch Đồng Bộ Hóa Ngữ Nghĩa Đa Tầng và Khử Điểm Gãy Chuỗi Chuyển Tiếp (Research -> Hypothesis -> Planner -> Expression)

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để 4 điểm gãy luồng và vi phạm Dev Rules phát hiện qua kiểm toán chi tiết từng bước tiền mô phỏng của `worldquant:iteration-1`:
  1. **Khử thiên kiến trong System Prompt của `hypothesis_nodes.py` (Dòng 1328-1330):** Xóa bỏ câu lệnh ép buộc `explicitly combine ... with dynamic market catalysts (analyst revision velocity)` - nguồn cơn định hướng LLM sinh các biểu thức lai tạp kỳ dị ("Frankenstein Expressions"); thay thế bằng chỉ dẫn trung lập tuân thủ 100% `docs/dev_rules/LLM_PROMPT_RULES.md`.
  2. **Bảo toàn chuẩn hóa cho các giả thuyết phụ (`extra_hypotheses`) trong `hypothesis_nodes.py` (Dòng 1388-1415):** Áp dụng bắt buộc `normalize_hypothesis_formulation` và `_reconcile_formulation_intents` cho toàn bộ các phần tử trong `batch_res.hypotheses[1:]` trước khi đưa vào `hypothesis_queue`, chống lỗi `UNSUPPORTED_DATA` ở các vòng sau.
  3. **Khắc phục bẫy trùng trường và ưu tiên sai lệch trong `FieldIntentMapper` (`pipeline_contracts.py`):** Đưa điểm tương đồng ngữ nghĩa `score` lên trước `coverage` trong sắp xếp `proxies`, áp dụng hiệu chuẩn `eff_cov = 0.90` cho `CANONICAL_FUNDAMENTAL_FIELDS`, phân bổ đa dạng trường dữ liệu độc lập cho từng intent trong cùng một card (`bound_field_names` tracking), và loại bỏ hardcode `analyst_revision_rank_derivative` trong category keywords.
  4. **Khắc phục mâu thuẫn chỉ dẫn mẫu số trong `generation.py` (Dòng 3245) và lỗi Logic/Pydantic trong `planning_nodes.py` (Dòng 88-96, 174-191):** Cấm hướng dẫn dùng rank làm mẫu số; sửa lỗi extra field `"statement"` trên `ResearchPacket` khi pivot; sửa công thức tính đếm trùng và logic ngắt sớm `is_unsupported` trong `planner_agent`.
- **Nguồn tham chiếu:**
  - Quy tắc phát triển: `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CLAUDE.md`
  - Quyết định kiến trúc: `docs/decisions/137-llm-prompt-context-purification-and-cross-node-datafield-coherence.md`, `docs/decisions/138-cross-node-intent-preservation-and-post-eval-routing-integrity.md`, `docs/decisions/139-remediation-for-trace-f1402f52-quarantine-fallback-and-ast-hardening.md`
  - Mã nguồn liên quan:
    - `src/brain_research/graph/nodes/hypothesis_nodes.py`
    - `src/brain_research/graph/nodes/planning_nodes.py`
    - `src/brain_research/application/pipeline_contracts.py`
    - `src/brain_research/application/generation.py`
- **Assumption:**
  - Không phá vỡ các hợp đồng schema Pydantic cốt lõi (`CanonicalHypothesisCard`, `ResearchPacket`, `ResearchHypothesis`).
  - Đảm bảo 100% tiếng Anh trong prompt theo `docs/dev_rules/LLM_PROMPT_RULES.md`.
  - Tuân thủ quy trình TDD Red-Green-Refactor.
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch giải quyết triệt để 4 điểm gãy chuỗi tiền mô phỏng.

---

## 1. Phân Tích Kỹ Thuật Chi Tiết & Giải Pháp Mã Nguồn

### 1. Khử Thiên Kiến Ép Khuôn trong `hypothesis_nodes.py` (Vi phạm `LLM_PROMPT_RULES.md`)
- **Vấn đề:** Dòng 1328-1330 trong `hypothesis_nodes.py` đang dùng câu lệnh ép buộc:
  > *"When evaluating slow fundamental quality disclosures (earnings, book value, capital expenditures), explicitly combine structural corporate quality anchors with dynamic market catalysts (analyst revision velocity, order flow, or short-term momentum)..."*
  Chỉ thị này vi phạm trực tiếp nguyên tắc *Generic & Creative Exploration* trong `LLM_PROMPT_RULES.md`, ép LLM luôn phải lôi kéo biến `analyst_revision` vào mọi bài toán fundamental.
- **Giải pháp:** Sửa thành chỉ dẫn trung lập:
  > *"Multi-Horizon Signal Dynamics: When evaluating fundamental corporate disclosures, assess whether the economic anomaly operates as a structural multi-day factor or requires complementary liquidity or factor-conditioning to enhance timing. Ensure each factor dimension maintains an independent economic rationale without forcing unnatural factor coupling."*

### 2. Chuẩn Hóa và Reconcile Toàn Bộ Giả Thuyết Phụ trong `hypothesis_queue`
- **Vấn đề:** Dòng 1388-1415 trong `hypothesis_nodes.py` chỉ xử lý `normalize_hypothesis_formulation` và `_reconcile_formulation_intents` cho phần tử đầu tiên `batch_res.hypotheses[0]`, bỏ rơi các phần tử `[1:]`.
- **Giải pháp:** Bổ sung vòng lặp chuẩn hóa:
  ```python
  for extra_f in batch_res.hypotheses[1:]:
      try:
          norm_extra = normalize_hypothesis_formulation(
              extra_f, build_evidence_dossier(current_packet)
          )
          norm_extra = _reconcile_formulation_intents(norm_extra, current.catalog)
          extra_h, _ = _build_hypothesis_from_formulation(
              norm_extra,
              goal_id=goal.goal_id,
              packet=current_packet,
              tags=[active_theme.value, "llm_formulated_hypothesis"],
              policy=current.policy,
              valid_categories=valid_catalog_categories,
              allow_active=current_packet.sufficient_for_promotion,
          )
          extra_hypotheses_to_enqueue.append(extra_h.model_dump(mode="json"))
      except Exception as exc:
          logger.warning("Failed to normalize extra formulation: %s", exc)
  ```

### 3. Phá Vỡ Bẫy Trùng Trường & Nâng Cao Chất Lượng Khớp Ngữ Nghĩa trong `FieldIntentMapper`
- **Vấn đề:**
  - `proxies.sort` đặt `coverage` trước điểm khớp ngữ nghĩa `item[2]`. Các trường dự báo broker có coverage cao luôn thắng các trường BCTC gốc dù BCTC khớp trực tiếp hơn.
  - Không theo dõi các trường đã dùng (`already_bound_fields`) giữa các intent trong cùng một card, khiến `free_cash_flow` và `operating_cash_flow` bị gán chung vào đúng một trường duy nhất `anl4_fs_detail_estimates_advanced_af_nd_cfo_median`.
  - Hardcode `analyst_revision_rank_derivative` trong `category_keywords["analyst"]` (dòng 817).
  - Dòng 886 lọc cứng `score >= 0.85`, vứt bỏ toàn bộ các proxy dự phòng có điểm 0.60-0.70.
- **Giải pháp:**
  - Đưa `item[2]` (score) lên trước `coverage`. Áp dụng `eff_cov = 0.90` cho `CANONICAL_FUNDAMENTAL_FIELDS` nếu coverage $\ge 0.50$.
  - Trong `FieldIntentMapper.map`: Duy trì tập `used_fields_in_card`. Khi chọn trường cho intent tiếp theo, ưu tiên chọn trường chưa nằm trong `used_fields_in_card` để mỗi intent đại diện cho một chiều dữ liệu độc lập.
  - Xóa bỏ chuỗi hardcode `analyst_revision_rank_derivative`.
  - Nới lỏng dòng 886: chấp nhận các proxy có `score >= 0.65` khi không có exact match.

### 4. Sửa Đổi Chỉ Dẫn Mẫu Số trong `generation.py` & Sửa Lỗi Logic trong `planning_nodes.py`
- **Vấn đề:**
  - `generation.py:3245` gợi ý *"cross-sectional rank normalization"* làm phương thức bảo vệ mẫu số, trong khi rank không ngăn được mẫu số tiệm cận 0 và gây lỗi `CONCENTRATED_WEIGHT`.
  - `planning_nodes.py:91` cập nhật `"statement": pivoted.statement` vào `ResearchPacket` (vi phạm StrictModel extra="forbid").
  - `planning_nodes.py:174-191` đếm x2 intent bị thiếu (`missing_intents` + `unsupported_bindings`), và `elif intent_map.status == IntentMapStatus.UNSUPPORTED` phủ định logic `> 0.5`.
- **Giải pháp:**
  - Trong `generation.py:3245`: Sửa prompt thành: *"Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using positive offset bounding like add(abs(denom), eps) or max(abs(denom), eps) where eps is a positive constant (e.g. 0.001 or 1.0). Never rely on unconstrained rank as a standalone denominator."*
  - Trong `planning_nodes.py:88-96`: Bỏ `"statement"` khỏi update của `ResearchPacket`, cập nhật `"target_intents": list(pivoted.required_intents)` cho cả `updated_hyp`.
  - Trong `planning_nodes.py:174-191`: Tính `unresolved_intents_count = len(missing_intents) + len(unresolved_intents)`. Đặt `is_unsupported = True` khi tỷ lệ $> 0.5$ hoặc 100% intent bị thiếu.

---

## 2. Kế Hoạch Triển Khai (3 Giai Đoạn)

### Giai đoạn 1: Lập Kế hoạch & Tài liệu Quyết định Kiến trúc (Docs-First)
- Tạo `docs/plans/2026-09-30-pipeline-handoff-and-semantic-alignment.md`.
- Tạo `docs/decisions/140-pipeline-handoff-and-semantic-intent-alignment.md` (ADR-140) và ghi nhận vào `docs/decisions/README.md`.

### Giai đoạn 2: Viết Kiểm Thử Đơn Vị TDD (Red Phase)
- Tạo file `tests/unit/test_pipeline_handoff_adr140.py` kiểm chứng:
  1. System Prompt của `hypothesis_nodes.py` không chứa câu lệnh ép buộc `explicitly combine`.
  2. Các giả thuyết phụ trong `hypothesis_queue` được chuẩn hóa và reconcile đầy đủ.
  3. `FieldIntentMapper.map` ánh xạ các intent độc lập sang các trường phân biệt (không bị dồn vào 1 trường duy nhất).
  4. `FieldIntentMapper._candidates` ưu tiên Semantic Score trước Coverage.
  5. `planning_nodes.py` pivot sovereign không văng lỗi extra field `statement` trên `ResearchPacket`.
  6. Prompt của `generation.py` không xúi giục dùng `rank normalization` làm mẫu số.

### Giai đoạn 3: Hiện Thực Hóa Mã Nguồn & Xác Nhận (Green & Refactor)
- Cập nhật 4 files mã nguồn:
  - `src/brain_research/graph/nodes/hypothesis_nodes.py`
  - `src/brain_research/graph/nodes/planning_nodes.py`
  - `src/brain_research/application/pipeline_contracts.py`
  - `src/brain_research/application/generation.py`
- Chạy `uv run pytest tests/unit/test_pipeline_handoff_adr140.py -v` (đạt 100% PASS).
- Chạy toàn bộ kiểm tra hồi quy: `ruff check` và `compileall`.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] Toàn bộ 4 module được cập nhật chính xác, không thừa thiếu mã nguồn.
- [ ] Test suite `tests/unit/test_pipeline_handoff_adr140.py` đạt 100% PASS.
- [ ] `uv run ruff check src tests main.py` báo `All checks passed!`.
- [ ] `uv run python -m compileall -q src tests main.py` đạt chuẩn 100%.
- [ ] Bảng Timeline tại `docs/decisions/README.md` được cập nhật đồng bộ với ADR-140.
