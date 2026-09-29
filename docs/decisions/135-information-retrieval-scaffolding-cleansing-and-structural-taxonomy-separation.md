# Quyết định Kiến trúc 135: Lọc Sạch Từ Khóa Môi Trường Mô Phỏng (IR Scaffolding Cleansing) và Tách Rời Tuyệt Đối Cấu Trúc Phân Ngành (Structural Taxonomy Separation)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Information Retrieval Specialist  
**Mục tiêu:** Giải quyết triệt để và chuẩn mực hiện tượng thiên lệch từ vựng (Lexical False Match) dẫn đến việc trường phân cụm Revere (`pv13_h_min10_top3000_sector`) chiếm đoạt vị trí của các phân loại chuẩn (`subindustry`, `industry`, `sector`) phát hiện qua Observation `3602a440432ae195` (Trace `c3eadcbab9a649b42ca2f1391ac381aa`). Triển khai 3 trụ cột thiết kế chuẩn Information Retrieval & Quantitative Taxonomy: (1) Lọc sạch Stopwords môi trường mô phỏng (`top3000`, `universe`, `equities`, `us`...) khỏi câu truy vấn nhân tố kinh tế; (2) Đặt phân tầng phân loại chuẩn GICS (`subindustry` Tier 1, `industry` Tier 2, `sector` Tier 3, `market` Tier 4) làm tiêu chí sắp xếp hàng đầu trong bộ chọn trường phân nhóm; (3) Cố định phân tầng GICS chuẩn trong khe `Grouping Classification` của cấu trúc Prompt Slot.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-29-ir-scaffolding-cleansing-and-taxonomy-separation.md`
- `docs/decisions/130-dynamic-opportunity-slot-based-field-curation-and-horizon-health-checks.md`
- Kiểm toán thực nghiệm Observation `3602a440432ae195` trong Trace: `c3eadcbab9a649b42ca2f1391ac381aa`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/application/context_compiler.py`
- `src/brain_research/application/generation.py`
- `tests/unit/test_taxonomy_and_scaffolding_cleansing.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong Observation `3602a440432ae195` của Trace `c3eadcbab9a649b42ca2f1391ac381aa`:
- Toàn bộ 3 biểu thức do LLM sinh ra đều sử dụng `pv13_h_min10_top3000_sector` làm khóa phân nhóm duy nhất trong `group_neutralize` và `group_rank`.
- Khi mô phỏng trên WorldQuant Brain, cả 3 biểu thức đều thất bại nặng nề vì vi phạm `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`.
- **Phân tích bản chất kỹ thuật:**
  1. Câu giả thuyết của LLM chứa: `"Within the US TOP3000 universe, equities..."`.
  2. Thuật toán BM25 token hóa các từ `top3000`, `universe`, `sector` thành các từ khóa tìm kiếm tài chính.
  3. Trường `pv13_h_min10_top3000_sector` của FactSet tình cờ chứa 2 token `top3000` và `sector` trong tên, nên được cộng điểm trùng lặp giả mạo (`-len(query & tokens) = -2`), vượt qua `subindustry` (trùng 0 token) và `sector` (trùng 1 token).
  4. Hậu quả: `pv13_h_min10_top3000_sector` chiếm mất slot phân nhóm duy nhất trong 20 fields gửi vào prompt, tước đoạt hoàn toàn các trường phân ngành chuẩn GICS (`subindustry`, `industry`).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Lọc Sạch Stopwords Môi Trường Mô Phỏng (`DOMAIN_SCAFFOLDING_STOPWORDS`)
- Định nghĩa tập `DOMAIN_SCAFFOLDING_STOPWORDS` trong `src/brain_research/application/context_compiler.py`:
  ```python
  DOMAIN_SCAFFOLDING_STOPWORDS: frozenset[str] = frozenset({
      "top3000", "top2000", "top1000", "top500", "top200", "top100",
      "universe", "universes", "equities", "equity", "stock", "stocks",
      "security", "securities", "holding", "holdings", "horizon", "horizons",
      "day", "days", "cross", "sectional", "cross_sectional", "cross_sectional_equities",
      "us", "usa", "united", "states", "delay", "delays", "region", "regions",
      "market_neutral", "instrument", "instrument_type", "parameter", "parameters",
  })
  ```
- Khi tính `query`:
  ```python
  query = tokens(" ".join(query_parts)) - COMMON_STOPWORDS - DOMAIN_SCAFFOLDING_STOPWORDS
  ```
- **Tác dụng:** Loại bỏ hoàn toàn các từ khóa thiết lập môi trường, ngăn chặn hiện tượng trường vendor ăn điểm giả mạo do trùng tên universe.

### 2.2. Ưu Tiên Tuyệt Đối Phân Tầng Chuẩn GICS Trong Bộ Chọn Trường Phân Nhóm
- Trong `retrieve_semantic_fields()` (`context_compiler.py`):
- Thay đổi thứ tự sắp xếp của `all_group_fields`:
  ```python
  all_group_fields = sorted(
      [name for name in available if is_group(name)],
      key=lambda n: (
          _group_tier.get(n.lower(), 10),  # Ưu tiên cấp 1: subindustry (1) -> industry (2) -> sector (3) -> market (4)
          -score_field(n),                 # Ưu tiên cấp 2: Chất lượng dữ liệu & độ phủ
          -len(query & tokens(n)),         # Ưu tiên cấp 3: Trùng khớp từ khóa ngữ nghĩa
          n,
      ),
  )
  ```
- **Tác dụng:** Đảm bảo `subindustry` và `industry` luôn đứng ở vị trí số 1 và số 2 khi hệ thống cần chọn trường phân nhóm, các phân cụm thực nghiệm vendor (`pv13_*`, `tier=10`) không bao giờ có thể chen chân chiếm chỗ.

### 2.3. Cố Định Phân Tầng Chuẩn Trong Cấu Trúc Slot (`Functional Structural Slots`)
- Trong `_format_prompt_fields()` (`generation.py`):
- Khe `Grouping Classification` được neo giữ chắc chắn bởi hệ thống phân cấp chuẩn GICS của thị trường Mỹ:
  ```python
  canonical_groupings = ["subindustry", "industry", "sector", "market"]
  # Bảo đảm các chuẩn phân loại cốt lõi luôn có mặt trong khe Grouping
  slot_groupings = [g for g in canonical_groupings if g in available_catalog_names] or ["subindustry", "industry", "sector", "market"]
  ```
- **Tác dụng:** LLM luôn được định hướng sử dụng các phân vùng chuẩn tắc nhất (`subindustry` và `industry`), triệt tiêu các lỗi `LOW_SUB_UNIVERSE_SHARPE` và `CONCENTRATED_WEIGHT`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Ngăn chặn lỗi cấu trúc:** Không còn bất kỳ trường hợp nào biểu thức bị ép dùng các phân cụm Revere dị biệt `pv13_*` làm nhóm ngành.
- **Tính tổng quát:** Giữ nguyên tính tự do khám phá: nếu một bài toán thực sự nghiên cứu mạng lưới đồ thị chuỗi cung ứng Revere, các trường dữ liệu quan hệ đó vẫn được chọn vào nhóm Feature Signals bình thường.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. **Unit Test TDD (`tests/unit/test_taxonomy_and_scaffolding_cleansing.py`):**
   - Test 1: Kiểm chứng `DOMAIN_SCAFFOLDING_STOPWORDS` loại bỏ các từ `top3000`, `universe`, `equities` khỏi `query`.
   - Test 2: Kiểm chứng `subindustry` luôn đứng đầu danh sách `all_group_fields` ngay cả khi câu truy vấn có chứa chữ `top3000` và `sector`.
   - Test 3: Kiểm chứng `_format_prompt_fields()` luôn hiển thị `subindustry, industry, sector, market` trong `Grouping Classification`.
2. **Linter & Syntax:** `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py` exit code 0.
