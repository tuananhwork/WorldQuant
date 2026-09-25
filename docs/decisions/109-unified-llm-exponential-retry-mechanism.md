# Quyết định Kiến trúc 109: Hợp nhất Cơ chế Retry Hàm mũ Tập trung cho Toàn bộ LLM Nodes

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-25  
**Tác giả / Agent:** Lead Orchestrator  
**Mục tiêu:** Hợp nhất toàn bộ cơ chế retry khi gọi LLM trên mọi nodes trong hệ thống về một cơ chế dùng chung duy nhất (Single Source of Truth), loại bỏ xử lý riêng lẻ phân tán, cho phép thử lại tối đa 5 lần theo hàm mũ (exponential backoff).  

**Nguồn tham chiếu:**
- Yêu cầu người dùng (Session Turn 2026-09-25): 'refactor: toàn bộ LLM nodes trong toàn repo dùng chung 1 cơ chế retry, không quản lý riêng lẻ nữa. cho phép retry 5 lần theo cơ chế hàm mũ'
- docs/decisions/31-llm-driven-hypothesis-and-falsifiable-contract.md
- docs/decisions/51-llm-temperature-standardization-and-token-overflow-guardrail.md
- docs/decisions/63-pure-llm-semantic-dedup-research-engine.md
- docs/decisions/70-pure-llm-dual-agent-evolution-harness.md
- docs/decisions/85-streamline-env-variables-and-elevate-production-defaults-in-settings.md

**Phạm vi tác động:**
- `src/brain_research/config.py`
- `src/brain_research/application/llm.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/application/analysis.py`
- `src/brain_research/application/research_lab.py`
- `tests/unit/test_unified_llm_exponential_retry.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trước khi thực hiện quyết định này, việc xử lý lỗi và retry khi gọi LLM trong hệ thống bị phân mảnh ở nhiều tầng khác nhau:
1. **Phân mảnh xử lý retry ở từng LLM Node riêng biệt:**
   - Tại `hypothesis_agent`: Thực hiện try-catch lồng nhau cục bộ (`ResearchHypothesisBatch` -> `HypothesisFormulation`) để thử lại thủ công khi gặp `LLMContractError` hoặc `ValidationError`.
   - Tại `research_decision` / `alpha_agent`: Chạy vòng lặp `while attempts < max_repair_attempts` (mặc định 2 lần) riêng lẻ cho việc sửa lỗi cú pháp (`SyntaxRepairResponse`), đồng thời fallback sang `refine_candidate_with_llm`.
   - Tại `expression_agent` và `research_agent`: Không có cơ chế retry ở cấp node mà lập tức đánh dấu lỗi hoặc fail-closed ngay khi cuộc gọi `complete_json` đầu tiên thất bại.
   - Tại `analyze`: Lập tức fallback sang tổng hợp suy luận heuristic nếu `FindingSynthesizer` ném ngoại lệ.
   - Tại `research_lab`: Sử dụng vòng lặp retry `max_proposal_attempts` riêng lẻ.
2. **Cấu hình Retry ở Tầng HTTP Client quá thấp và thiếu hỗ trợ lỗi cú pháp:**
   - Trong `Settings` (`config.py`), `llm_max_retries` chỉ mặc định là 2 (tổng 3 lần gọi).
   - Hàm `_post_with_retries` trong `llm.py` chỉ retry các lỗi HTTP tạm thời (`429`, `5xx`, `httpx.HTTPError`), nhưng nếu HTTP trả về 200 mà phần body bị lỗi parse JSON (`JSONDecodeError`) hoặc sai cấu trúc schema Pydantic (`ValidationError`), `complete_json` lập tức ném `LLMContractError` mà không hề retry.
   - Thời gian backoff `_bounded_backoff` bị giới hạn cứng tại `min(2**attempt, 4)` (tối đa chỉ 4 giây), chưa phản ánh đúng cơ chế hàm mũ linh hoạt cho 5 lần retry.

---

## 2. Quyết định Kỹ thuật (Technical Decision)

### 2.1 Hợp nhất Cơ chế Retry vào `OpenAICompatibleClient` (Single Source of Truth)
Toàn bộ các cuộc gọi LLM trong hệ thống đều đi qua phương thức `complete_json` của `OpenAICompatibleClient` (hoặc đối tượng tương thích). Do đó:
- Chuyển toàn bộ logic retry về **tầng lõi `OpenAICompatibleClient.complete_json`** và `_post_with_retries`.
- Cấu hình mặc định toàn hệ sinh thái nâng lên **5 lần retry** (`llm_max_retries = 5`, tương ứng tối đa 6 lần thử cho mỗi thao tác sinh LLM).
- Mở rộng phạm vi retry tự động:
  - **Lỗi mạng & hạ tầng:** `httpx.HTTPError`, `httpx.ConnectError`, `httpx.ReadTimeout`, `httpx.RemoteProtocolError`.
  - **Mã lỗi HTTP từ Provider:** `429` (Rate Limit, tôn trọng header `Retry-After`), `500`, `502`, `503`, `504`.
  - **Fallback tương thích schema:** Tự động fallback từ `json_schema` sang `json_object` khi gặp lỗi `400` hoặc `422`.
  - **Lỗi định dạng đầu ra:** Tự động thử lại khi gặp `LLMContractError`, `json.JSONDecodeError`, hoặc `pydantic.ValidationError` (nội dung trả về bị cắt cụt hoặc không thỏa mãn response model).

### 2.2 Công thức Hàm mũ Exponential Backoff Chuẩn hóa
Khoảng thời gian chờ giữa các lần thử $i$ (với $i = 0, 1, 2, 3, 4$ tương ứng với 5 lần retry sau lần gọi ban đầu):
$$	ext{delay} = min(	ext{max_backoff}, 	ext{initial_backoff} 	imes 2^{	ext{attempt}}) + 	ext{jitter}$$
- `initial_backoff`: Mặc định 1.0 giây.
- `max_backoff`: Trần bảo vệ 32.0 giây.
- `jitter`: Độ lệch ngẫu nhiên nhỏ (0.1s - 0.5s) để chống bão request đồng thời (thundering herd).
- **Cơ chế Fast Test Mode:** Khi phát hiện môi trường kiểm thử (`"PYTEST_CURRENT_TEST" in os.environ` hoặc tham số `fast_test_mode=True`), khoảng thời gian chờ được ép về $le 0.001$ giây để đảm bảo toàn bộ unit test chạy nhanh chóng mà không bị nghẽn thời gian.

### 2.3 Loại bỏ các Vòng lặp Retry Phân mảnh ở Từng Node
- Xóa bỏ các khối try-catch lồng nhau chắp vá và các vòng lặp retry cục bộ ở các node (`hypothesis_agent`, `alpha_agent`, v.v.).
- Tất cả các node tin cậy hoàn toàn vào hợp đồng `complete_json` đã được bọc cơ chế retry 5 lần theo hàm mũ.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

1. **Độ Bền & Tính Ổn Định Vượt Trội:** Tỷ lệ ngắt quãng do lỗi mạng chập chờn, proxy reload, hay rate limit 429 giảm thiểu tối đa khi chạy vòng lặp nghiên cứu dài hạn.
2. **Khắc Phục Lỗi Đầu Ra Của LLM:** Nhiều trường hợp LLM sinh JSON thiếu dấu ngoặc đóng hoặc bỏ sót trường do suy luận ngắt ngang sẽ được tự động giải quyết ngay trong lần retry tiếp theo.
3. **Bảo Tồn Chi Phí & Ngân Sách:** Giới hạn 5 lần retry có trần thời gian ngăn chặn tình trạng kẹt vòng lặp vô hạn.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. `Settings.llm_max_retries` có giá trị mặc định là `5`.
2. `OpenAICompatibleClient` thực hiện retry tối đa 5 lần (tổng 6 attempts) với exponential backoff khi gặp lỗi HTTP `429`, `5xx`, lỗi mạng `httpx.HTTPError`, hoặc lỗi định dạng JSON/Pydantic validation.
3. Toàn bộ unit tests mới trong `tests/unit/test_unified_llm_exponential_retry.py` vượt qua 100%.
4. Toàn bộ các kiểm tra chất lượng (`pytest`, `ruff`, `mypy`) chạy sạch sẽ.
