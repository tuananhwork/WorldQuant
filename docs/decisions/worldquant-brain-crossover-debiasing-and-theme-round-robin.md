# Quyết định Kiến trúc: Tách biệt Pool Lai ghép Crossover và Xoay tua Đa dạng hóa Theme & Data Field

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-06  
**Mục tiêu:** Xóa bỏ triệt để hiện tượng lây nhiễm bias từ các alpha đã nộp (submitted alphas) vào cơ chế lai ghép di truyền AST Crossover; đồng thời xóa bỏ hardcoded hypothesis Price/Volume trong service, thiết lập cơ chế xoay tua Theme (Round-Robin / Multi-Armed Bandit) và ràng buộc tối thiểu 50% Data Fields ngoài nhóm Price/Volume.  
**Nguồn tham chiếu:**
- `src/brain_research/graph/autonomous.py` (Lines 1810-1875)
- `src/brain_research/domain/memory.py` (Lines 1141-1235)
- `src/brain_research/application/service.py` (Lines 278-290, 473-480)
- `src/brain_research/application/manager.py` (`ResearchOpportunityEngine`, `FactorTheme`)
- `docs/decisions/worldquant-brain-remediation-and-crossover-enhancements.md`
- Báo cáo Audit nhận định "Vấn đề 4: Cơ chế Lai ghép vô tình lây nhiễm bias cũ"
- `docs/dev_rules/AI_DOCUMENT_RULES.md`

**Assumption:**
1. Các alpha đã nộp vào WorldQuant Brain (OS stage) là các tín hiệu đã bão hòa (saturated in portfolio), chỉ có giá trị dùng làm mốc chặn tương quan (`known_correlations`), tuyệt đối không được dùng làm vật liệu di truyền trong pool `promising_alphas`.
2. Hệ thống đã có sẵn enum `FactorTheme` và `ResearchOpportunityEngine` hỗ trợ 7 chủ đề định lượng chuẩn mực.

**Người/agent ra quyết định:** DeepSeek Harness Supervisor & Architecture Board  
**Change log:** 2026-09-06 — Khởi tạo quyết định kiến trúc sau audit.

---

## 1. Bối cảnh & Lý do Ra Quyết định

1. **Lỗi lây nhiễm bias trong AST Crossover (`autonomous.py` & `memory.py`):**
   - Tại `autonomous.py` (dòng 1817-1834), khi candidate đạt near-pass (`Sharpe >= 1.0`), sau khi đã thử parametric tuning (`has_tried_param`), hệ thống fallback lấy một biểu thức từ `current.research_memory.promising_alphas` để làm `parent_b` thực hiện lai ghép AST (`ASTGeneticEngine.crossover`).
   - Tuy nhiên, trong `memory.py` (dòng 1213-1215), hàm `hydrate_from_submitted_alphas` tự động nạp toàn bộ danh sách 28-31 alpha đã nộp từ DB (`submission_store.list_submitted()`) vào `self.promising_alphas`.
   - Hậu quả: Các alpha đã submit vốn đã bão hòa trên WorldQuant Brain. Việc lai ghép AST với alpha cũ vô tình cấy ghép các cây con (AST subtrees) cũ vào candidate mới, làm tăng vọt tương quan danh mục (`self_correlation >= 0.70`) và khiến candidate mới bị loại bỏ vì bão hòa portfolio.

2. **Thiên kiến cố hữu tại khâu Khám phá Ý tưởng (`service.py`):**
   - Tại `service.py` (dòng 477), hàm `_build_research_packet` bị hardcode chuỗi hypothesis:
     `"Find a bounded cross-sectional price/volume signal without look-ahead."`
   - Hậu quả: Toàn bộ chu trình nghiên cứu bị khóa chặt vào nhóm Price/Volume ngay từ seed packet khởi đầu, bỏ rơi các chủ đề định lượng có alpha capacity cao như Analyst Consensus, Quality/Accruals, Volatility Risk.

---

## 2. Quyết định Kiến trúc (Decisions)

### Quyết định 1: Tách biệt Triệt để Submitted Alphas khỏi Pool Lai ghép `promising_alphas`
1. **Làm sạch `hydrate_from_submitted_alphas`:**
   - Trong `src/brain_research/domain/memory.py`, loại bỏ hoàn toàn việc append các biểu thức alpha đã submit vào `self.promising_alphas`.
   - Submitted alphas chỉ được lưu vào `known_correlations` (phục vụ lọc tương quan tự thân) và `findings` (tri thức định tính).
   - Thuộc tính `promising_alphas` chỉ chứa các candidate đạt chuẩn cao sinh ra **trong chính phiên nghiên cứu hiện tại (in-session)** thông qua `record_successful_alpha`.

2. **Kiểm duyệt Tương quan và Theme-matching cho Crossover Fallback:**
   - Trong `src/brain_research/graph/autonomous.py`, khi fallback chọn `parent_b` từ `promising_alphas`:
     - Bắt buộc lọc loại trừ các alpha có trong `known_correlations` với độ tương quan cao (`max_correlation >= 0.70`).
     - Ưu tiên chọn alpha có cùng `FactorTheme` với hypothesis hiện tại.
     - Sau khi lai ghép, kiểm tra fingerprint của các con lai (offspring), loại bỏ con lai nếu trùng lặp cấu trúc với portfolio đã submit.

### Quyết định 2: Xóa Hardcode Hypothesis và Triển khai Cơ chế Xoay tua Theme (Round-Robin / MAB)
1. **Xóa bỏ hardcode trong `service.py`:**
   - Thay thế chuỗi hardcode `"Find a bounded cross-sectional price/volume signal..."` tại `service.py:477` bằng cơ chế sinh hypothesis động theo Theme.
2. **Cơ chế Xoay tua Theme (`select_next_research_theme`):**
   - Tích hợp bộ chọn Theme xoay tua giữa 7 `FactorTheme`: `ANALYST_SENTIMENT`, `QUALITY_PROFITABILITY`, `VOLATILITY_RISK`, `FUNDAMENTAL_VALUATION`, `MACRO_CROSS_ASSET`, `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`.
   - Hỗ trợ chế độ `round_robin` (xoay tua đều) và `mab` (Multi-Armed Bandit / UCB1 dựa trên tỷ lệ bão hòa và thất bại ghi nhận trong `FactorCartography`).

### Quyết định 3: Ràng buộc Hạn ngạch Trường Dữ liệu Phi Giá (>= 50% Non-Price/Volume Quota)
1. Khi lấy mẫu danh mục trường dữ liệu (`DataFieldCatalog`) cho Alpha Generator, bắt buộc tỷ lệ trường thuộc nhóm phi giá (Fundamental, Quality, Sentiment, Risk) phải đạt tối thiểu **50%** trong mỗi batch.
2. Ngăn chặn LLM chỉ sử dụng các trường quen thuộc như `close`, `open`, `volume`, buộc mô hình phải kết hợp các tín hiệu đặc thù theo Theme.

---

## 3. Tác động Hệ thống & Module bị Ảnh hưởng

- `src/brain_research/domain/memory.py`: Sửa `hydrate_from_submitted_alphas`.
- `src/brain_research/graph/autonomous.py`: Tinh chỉnh logic fallback crossover và lọc con lai.
- `src/brain_research/application/service.py`: Xóa hardcode hypothesis, nạp theme động.
- `src/brain_research/application/manager.py`: Bổ sung `select_next_research_theme` và bộ lọc 50% non-price fields.
- Các file test: `test_submitted_memory_hydration.py`, `test_analyze_and_crossover_enhancements.py`, thêm test suite mới.

---

## 4. Kế hoạch Kiểm chứng và Rollback

- **Kiểm chứng TDD:** Chạy toàn bộ test suite hồi quy (`uv run pytest tests/unit -m "not slow"`, `uv run pytest -q`), kiểm tra lint (`uv run ruff check src tests main.py`), type check (`uv run mypy src/brain_research main.py`).
- **Rollback:** Nếu cần rollback, các thay đổi đều có cờ fallback tương thích, không làm biến dạng schema cơ sở dữ liệu SQLite/PostgreSQL.
