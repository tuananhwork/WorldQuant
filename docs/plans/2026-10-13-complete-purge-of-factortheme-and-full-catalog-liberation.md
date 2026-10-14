# Kế Hoạch Triển Khai: Thanh Lọc Triệt Để FactorTheme & Khai Phóng 100% Không Gian 4,367 Trường Dữ Liệu (ADR-213)

**Ngày lập:** 2026-10-13  
**Trạng thái:** APPROVED  
**Tác giả:** AI Agent  
**Tham chiếu:** `docs/decisions/213-complete-purge-of-factortheme-and-full-catalog-liberation.md`, `docs/dev_rules/LLM_PROMPT_RULES.md`, `docs/dev_rules/CODEBASE_DESIGN_RULES.md`.

---

## 1. Bối Cảnh & Mục Tiêu Cốt Lõi (Context & Core Objectives)

Mặc dù hệ thống đã có nhiều cải tiến hướng tới Pure LLM, việc kiểm toán thực tế phát hiện 3 điểm nghẽn kiến trúc lớn khiến hệ thống chưa thể tự do khai phá alpha mới:
1. **Tồn dư 2 Enums Theme cứng (`FactorTheme` 7 themes & `InvestmentThemeEnum` 8 themes):**
   - Vẫn được định nghĩa và import tại hơn 12 files trong `src/brain_research/`.
   - `ThemeBanditEngine` và `THEME_GUIDANCE_CATALOG` áp đặt lệnh ép buộc (`MANDATE`) bắt LLM phải viết giả thuyết xoay quanh 1 trong 8 theme cứng, kèm các từ khóa định sẵn.
2. **Bẫy sụp đổ Vector Store từ 4,367 trường xuống 101 trường (`vector_store.py:75`):**
   - Khi Qdrant Client gặp khóa tiến trình (do có worker chạy ngầm), nó chuyển sang in-memory nhưng lại gọi `default_catalog()` (chỉ có 101 trường seed) thay vì `resolve_active_catalog()` (4,367 trường).
3. **Bẫy `get_catalog_subset` (`domain/catalog_data.py:1686`):**
   - Hàm chọn trường này duyệt qua mảng tĩnh `BRAIN_FIELDS_CATALOG` (101 trường), làm mù 4,266 trường còn lại đối với các truy vấn lọc trường.

### Mục tiêu cụ thể:
1. **Khai tử triệt để các ràng buộc của `FactorTheme` & `InvestmentThemeEnum`:**
   - Chuyển `research_topic`, `theme`, `anomaly_name` sang kiểu chuỗi tự do (`str`), cho phép LLM tự do sáng tạo mọi chủ đề tài chính, hành vi hay vi cấu trúc thị trường.
   - Thay thế `ThemeBanditEngine` bằng cơ chế **Dataset & Concept Novelty Explorer** (dựa trên tần suất khai thác của 14 Datasets và độ mới lạ ngữ nghĩa embedding $1 - \cos$).
2. **Khai phóng 100% không gian 4,367 trường dữ liệu:**
   - Cập nhật `vector_store.py:75` để nạp `resolve_active_catalog()` khi fallback in-memory, đảm bảo luôn có đủ 4,367 trường vector.
   - Cập nhật `get_catalog_subset()` để lấy trường từ `resolve_active_catalog()`.
   - Dỡ bỏ các từ khóa gò bó trong `THEME_GUIDANCE_CATALOG`.

---

## 2. Kiến Trúc Mục Tiêu (Target Flow-First Architecture)

```
┌────────────────────────────────────────────────────────────────────────┐
│             PURE DATA-DRIVEN & FULL 4,367 CATALOG ARCHITECTURE         │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │
      ┌────────────────────────────┼────────────────────────────┐
      ▼                            ▼                            ▼
┌──────────────────┐      ┌──────────────────┐      ┌──────────────────┐
│ [1] UNBOUNDED    │      │ [2] FULL 4,367   │      │ [3] DATASET      │
│ LLM TOPICS       │      │ CATALOG GROUNDING│      │ NOVELTY ENGINE   │
├──────────────────┤      ├──────────────────┤      ├──────────────────┤
│• LLM tự đề xuất  │      │• Qdrant Vector   │      │• Phân bổ đề tài  │
│  anomaly name &  │      │  Store nạp đủ    │      │  dựa trên mức độ │
│  economic thesis │      │  4,367 trường.   │      │  ít khai thác của│
│  tự do (str).    │      │• get_catalog_    │      │  14 Datasets thực│
│• Không ép theo   │      │  subset nạp đủ   │      │  tế & Semantic   │
│  8 theme cứng.   │      │  4,367 trường.   │      │  Embedding $1-cos│
└──────────────────┘      └──────────────────┘      └──────────────────┘
```

---

## 3. Các Bước Triển Khai Cụ Thể (Phased Execution)

### Bước 1: Khai phóng toàn diện 4,367 trường dữ liệu
- Tại `src/brain_research/adapters/vector_store.py`:
  - Trong nhánh fallback in-memory (dòng 75), thay `catalog=default_catalog()` bằng `catalog=resolve_active_catalog()`.
- Tại `src/brain_research/domain/catalog_data.py`:
  - Trong `get_catalog_subset()`, lấy danh sách trường từ `resolve_active_catalog()` thay vì mảng tĩnh `BRAIN_FIELDS_CATALOG`.
- Tại `src/brain_research/agents/data_cartographer/agent.py`:
  - Trong hàm fallback `_synthesize_fallback_contract()`, chọn các trường có độ phủ cao đa dạng từ catalog thực tế thay vì mảng 5 trường cứng.

### Bước 2: Tự do hóa chủ đề giả thuyết trong `hypothesis_nodes.py` & `theme_diversification.py`
- Tại `src/brain_research/graph/nodes/hypothesis_nodes.py`:
  - Loại bỏ mệnh lệnh ép buộc `MANDATE: ... under the investment theme '{active_theme.value.upper()}'`.
  - Thay bằng hướng dẫn mở: Cho phép LLM tự do lựa chọn đề tài và cơ chế kinh tế bất đối xứng thông tin, miễn là nhắm vào cổ phiếu thuộc vũ trụ chỉ định.
- Tại `src/brain_research/application/theme_diversification.py`:
  - Mở rộng `ThemeBanditEngine` chấp nhận bất kỳ chuỗi `topic: str` tự do.
  - Loại bỏ các từ khóa cứng hạn chế việc lọc trường.

### Bước 3: Tương thích ngược an toàn cho `FactorTheme`
- Biến đổi `FactorTheme` và `InvestmentThemeEnum` thành các hằng số alias/StrEnum mở rộng thuần túy tương thích ngược, không dùng làm rào cản chặn lọc dữ liệu.
- Trong `thematic_research.py`, `service.py`, `manager.py`, xử lý linh hoạt mọi `theme: str` tự do.

### Bước 4: Kiểm chứng chất lượng & TDD
- Tạo test suite kiểm chứng `tests/unit/test_full_catalog_and_topic_liberation_adr213.py`.
- Chạy toàn bộ test suite để đảm bảo không có bất kỳ hồi quy nào.
