# Kế hoạch Khắc phục Prompt/Context LLM & Data Flow (Iteration 4)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-17  
**Mục tiêu:** Sửa đổi triệt me các điểm đứt gãy giữa Giả thuyết và Trường dữ liệu (Hypothesis-Field Disconnect), nâng cấp `FieldIntentMapper` để loại bỏ trường Currency/Metadata mã hóa, mở rộng proxy mapping cho từ khóa Analyst & Price Target, và ngăn chặn việc thu hẹp `Allowed fields` xuống 2 trường cố định trong `generation.py`.  
**Nguồn tham chiếu:**
- `docs/reports/iter4_audit_report.md`
- `docs/specs/prompt_context_audit_run4.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Giả định (Assumptions):**
- Giữ nguyên kiến trúc LangGraph và hợp đồng GraphState.
- Các sửa đổi tập trung vào `pipeline_contracts.py` và `generation.py`.

**Người/Agent thực hiện:** Implementation Agent

---

## 1. Phạm vi Sửa đổi (Scope)

### 1.1 Cải tiến `FieldIntentMapper` tại `pipeline_contracts.py`
- Lỗi 1: `_candidates` ghép nối các trường chuỗi mã/tiền tệ (như `anl4_fs_detail_estimates_basic_af_v4_nd_currency`) vào danh sách candidate proxy do trùng từ khóa ngầm trong description.
- Giải pháp 1: Lọc bỏ các trường phi số (non-numeric, string, currency code) khỏi danh sách candidate proxy của các chỉ báo tài chính.
- Lỗi 2: Thiếu proxy mapping phê duyệt (`_approved_proxy_names`) cho các khái niệm Analyst Revision & Target Price (`target_price`, `revision_velocity`, `disagreement`, `dispersion`, `surprise`, `earnings_drift`).
- Giải pháp 2: Thêm định nghĩa proxy chuẩn cho các khái niệm này tới các trường catalog thực sự (`target_price_mean`, `sales_estimate_dispersion`, `eps_estimate_value`, `analyst_revision_rank_derivative`, `anl4_detailrecv4_est`, `anl4_buy`, `eps_previous_estimate_value`, `pretax_income_stddev`).

### 1.2 Mở rộng `Allowed fields` và Khắc phục Thu hẹp Scope tại `generation.py`
- Lỗi: Khi `prompt_contract_fields` có dữ liệu, `_select_prompt_fields` loại bỏ toàn bộ các trường catalog thuộc category/keywords của giả thuyết, chỉ giữ lại đúng các trường của intent contract (thường chỉ có 2 trường).
- Giải pháp: Đảm bảo `prompt_fields` luôn bao gồm đầy đủ cả trường intent contract lẫn các trường catalog có coverage cao khớp với `target_categories` và `target_field_keywords` (lên tới 20 trường), tạo palette phong phú cho LLM.

### 1.3 Nâng cấp Chỉ thị `SEMANTIC INTENT CONTRACT`
- Lỗi: Prompt bắt buộc 100% biểu thức phải kết hợp tất cả các required intents ngay cả khi intent mapper chỉ tìm thấy 2 trường nhiễu.
- Giải pháp: Chuyển chỉ thị thành hướng dẫn linh hoạt tuân thủ `LLM_PROMPT_RULES.md`: *"Construct FASTEXPR candidate expressions incorporating the target economic intents using catalog-supported fields. Combine complementary factors where economically appropriate."*

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria) & Kiểm thử

1. `FieldIntentMapper` không bao giờ chọn `anl4_fs_detail_estimates_basic_af_v4_nd_currency` làm candidate proxy.
2. Từ khóa `target_price`, `disagreement`, `dispersion` được map tới các trường numeric thực sự (`sales_estimate_dispersion`, `eps_estimate_value`, `analyst_revision_rank_derivative`...).
3. `Allowed fields` trong prompt của `expression_agent` chứa ít nhất 7-15 trường catalog phù hợp với giả thuyết.
4. Tất cả unit tests pass 100% (`uv run pytest tests/unit -m "not slow" -q`).

---

## 3. Kế hoạch Hoàn tác (Rollback / Stop Conditions)

Nếu có lỗi regression trong unit tests, revert commit và khôi phục trạng thái an toàn.
