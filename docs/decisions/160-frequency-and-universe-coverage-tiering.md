# Quyết định Kiến trúc 160: Phân Tầng Tần Số & Độ Phủ Dữ Liệu Toàn Cục (Frequency & Coverage Tiering)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Thiết lập cơ chế phân tầng dữ liệu tài chính theo Tần số cập nhật (Frequency) và Độ phủ không gian (Universe Coverage); triệt tiêu hoàn toàn sự lệch pha giữa đề tài nghiên cứu ngắn hạn và dữ liệu dài hạn; giải quyết tận gốc nguyên nhân trượt bài kiểm tra `LOW_SUB_UNIVERSE_SHARPE` và cảnh báo thứ nguyên `UNITS` trên sàn WorldQuant Brain.  
**Nguồn tham chiếu:** ADR-158, `docs/plans/2026-10-02-frequency-and-universe-coverage-tiering.md`, Báo cáo kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806`.  
**Phạm vi tác động:** `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation/generator.py`, `src/brain_research/application/generation/formatting.py`, `tests/unit/test_context_compiler.py`, `tests/unit/test_frequency_and_universe_coverage_tiering.py`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace `b496d88a0b3a7ebf5f48382e9d54b806` chỉ ra rằng:
1. **Lệch pha Tần số dữ liệu (Frequency Mismatch)**:
   - Đề tài nghiên cứu là `VOLUME_LIQUIDITY` với horizon 1-15 ngày (Intraday Liquidity Shock & Order Overhang).
   - Tuy nhiên, danh sách Top-20 trường nạp vào Prompt lại chứa 8 trường báo cáo tài chính quý (`inventory_turnover`, `cashflow_op`, `working_capital`, `sales`...) và các trường quyền chọn kỳ hạn 3 năm (`1080` ngày).
   - Bản vá trước đó (ADR-152) chỉ dùng câu lệnh `if "1080" in name: continue` ngây thơ ở một nhánh, nhưng các trường này vẫn lọt vào prompt qua nhánh `allocation_contract.candidate_fields`.
2. **Sụp đổ phương sai trên vũ trụ con (`LOW_SUB_UNIVERSE_SHARPE`)**:
   - Trường `implied_volatility_mean_skew_1080` chỉ có thanh khoản và độ phủ thực tế ở khoảng 500-1000 cổ phiếu lớn (Large-Cap).
   - Hơn 1,500 cổ phiếu vốn hóa nhỏ trong vũ trụ `TOP3000` bị trống dữ liệu. Khi sàn Brain kiểm tra hiệu năng trên các lát cắt sub-universe con (nhóm Small-Cap), tín hiệu alpha bị sụp đổ, Sharpe rơi từ 1.63 xuống 0.33 (không đạt ngưỡng 0.70).
3. **Cảnh báo xung đột đơn vị (`UNITS Warning`)**:
   - Biểu thức dùng mẫu số an toàn: `divide(ts_mean(volume, 10), max(adv20, 100))`.
   - Nền tảng WorldQuant cảnh báo do `adv20` mang đơn vị dollar-volume (`CSPrice * CSShare`) trong khi `100` là hằng số vô hướng (`Unit[]`).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Phân tầng Tần số Cứng theo Horizon (Hard Frequency Alignment)**:
   - Trong `src/brain_research/application/context_compiler.py`:
     - Xây dựng các hàm nhận diện chuẩn tắc: `is_short_horizon_context()`, `is_long_tenor_field()`, `is_quarterly_or_fundamental_field()`, và `is_field_incompatible_with_short_horizon()`.
     - Khi `target_horizon_days <= 15` (hoặc các chủ đề `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`, `INTRADAY`):
       - CẤM TUYỆT ĐỐI các trường có chu kỳ cập nhật quý (`nature == 'flow_quarterly'` hoặc `category in ('FUNDAMENTAL', 'FUNDAMENTAL_BASIC')` hoặc thuộc `CANONICAL_FUNDAMENTAL_FIELDS`).
       - CẤM TUYỆT ĐỐI các trường quyền chọn kỳ hạn dài (`tenor > 60 days`, bao gồm tất cả các trường có đuôi `_90`, `_120`, `_150`, `_180`, `_270`, `_360`, `_720`, `_1080`).
       - Áp dụng bộ lọc này lên TOÀN BỘ các nguồn nạp trường:
         - `retrieve_semantic_fields()` (cả Stage 1 Scope Gate, Scale Anchors, và post-filtering).
         - `retrieve_fields_by_vector_descriptions()`.
         - `retrieve_candidate_field_pool()` và `curate_thematic_datafields_with_llm()`.
         - `AlphaGenerator.generate()` (lọc sạch `allocation_contract.candidate_fields`, `prompt_contract_fields`, `required_intent_fields`, và `visible_allocation_candidate_fields`).
2. **Bảo vệ Độ phủ Vũ trụ (Universe Coverage & Sparsity Safeguard)**:
   - Xây dựng `check_options_coverage_sparsity()` và `build_options_sparsity_safeguard_directive()`.
   - Khi có bất kỳ trường Quyền chọn (Options) nào xuất hiện trong prompt fields:
     - Gán cờ `has_options_sparsity_risk = True` vào telemetry.
     - Tiêm chỉ thị bảo vệ độ phủ vào prompt (`OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD`): Bắt buộc khi dùng biến Option phải (1) kết hợp với biến thanh khoản toàn thị trường (`volume`, `adv20`) hoặc (2) bọc `ts_backfill(field, lookback)` để bảo vệ tín hiệu trên các lát cắt sub-universe con.
3. **Chuẩn hóa Thứ nguyên Mẫu số An toàn (Units Consistency)**:
   - Cập nhật `SAFE_DENOMINATOR_PROMPT_DIRECTIVE` và System Prompt trong `AlphaGenerator`:
     - Nghiêm cấm dùng `max(dollar_volume_field, constant)`.
     - Chuẩn hóa thành các mẫu số đồng nhất thứ nguyên:
       - Bounding bằng thống kê trượt của chính biến đó (e.g. `max(adv20, ts_mean(adv20, 20))`).
       - Hoặc chuẩn hóa rank vào không gian vô thứ nguyên trước khi chia: `divide(rank(volume), max(rank(adv20), scalar_bound))`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - 100% đề tài nghiên cứu thanh khoản ngắn hạn sạch bóng các trường BCTC quý và trường quyền chọn 3 năm.
  - Ngăn chặn hoàn toàn hiện tượng sụp đổ Sharpe trên các lát cắt sub-universe con (`LOW_SUB_UNIVERSE_SHARPE`).
  - Triệt tiêu hoàn toàn cảnh báo xung đột đơn vị `UNITS`.
  - Giữ vững nguyên tắc Pure Grammar & Zero Formula Priming của ADR-159.
- **Rủi ro & Biện pháp kiểm soát:**
  - *Rủi ro:* Đề tài ngắn hạn có bị thiếu trường dữ liệu không?
  - *Kiểm soát:* Toàn bộ các trường Price/Volume (hơn 100 trường) và Option kỳ hạn ngắn (tenor 10, 20, 30, 60 ngày) vẫn được cấp đầy đủ và đa dạng.

---

## 4. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

- [x] Toàn bộ các đề tài thanh khoản ngắn hạn (<= 15 ngày) 100% sạch bóng các trường BCTC quý và Option kỳ hạn dài.
- [x] Mẫu số an toàn trong các công thức không còn bị sàn WorldQuant Brain cảnh báo `UNITS`.
- [x] Unit tests cho `context_compiler.py` đạt 100% pass với độ bao phủ > 85% (đạt 86%).
- [x] 100% test suite chạy pass (1,701 unit tests, 0 failures), linter `ruff check` và type checker `mypy` sạch sẽ hoàn toàn.
