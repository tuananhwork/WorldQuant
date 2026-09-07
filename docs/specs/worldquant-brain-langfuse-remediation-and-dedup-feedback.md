# Đặc tả Kỹ thuật: Khắc phục Langfuse Observability và Cơ chế Phản hồi Tránh Trùng lặp Động (Adaptive Deduplication Feedback Loop)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Định nghĩa đặc tả kỹ thuật chi tiết nhằm chuẩn hóa độ tin cậy của tầng Observability (Langfuse v3) và thiết lập cơ chế vòng lặp phản hồi tiêu cực (Negative Feedback Loop) tại bước Deduplication để giải phóng điểm nghẽn, đảm bảo pipeline luôn tiến vào bước mô phỏng (simulation).  
**Nguồn tham chiếu:**
- Bằng chứng thực tế từ Trace Langfuse: `90c964ca27f30dcde63bc6d4769d363a` (Run ID: `audit-trace-probe-01`).
- Triển khai hiện hành: `src/brain_research/application/tracing.py`, `src/brain_research/application/llm.py`, `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/state.py`.
- Quyết định kiến trúc: `docs/decisions/worldquant-brain-langfuse-remediation-and-dedup-feedback.md`.  
**Assumption:**
- Langfuse service v3 hoạt động ổn định trên port 3000 với cặp key xác thực `pk-lf-smoke` / `sk-lf-smoke`.
- Proxy LLM tuân thủ giao thức OpenAI-compatible endpoint `/chat/completions` nhưng có thể trả về `total_tokens` tính gộp cache context.
- Đồ thị LangGraph vận hành theo cơ chế delta state updates giữa các node.  
**Câu hỏi mở:** Có nên ghi nhận thêm định danh máy trạm (hostname/machine_id) vào `user_id` của Trace khi chạy trong môi trường CI/CD không?  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Khởi tạo bản đặc tả kỹ thuật đầu tiên dựa trên kết quả audit thực nghiệm.

---

## 1. Phạm vi & Tổng quan Vấn đề

Từ kết quả kiểm tra thực tế trên trace `90c964ca27f30dcde63bc6d4769d363a` của chu trình `audit-trace-probe-01`, hệ thống xuất hiện hai nhóm khiếm khuyết chính:
1. **Khiếm khuyết dữ liệu Observability (Langfuse)**:
   - Thiếu metadata định danh tại Root Trace: `user_id=None`, `release=None`, `version=None`.
   - Root Observation `worldquant:autonomous_run` bị rỗng đầu ra: `output=None`.
   - 19 Spans/Agents xuất hiện trường vô nghĩa: `output.status: null` do hàm bóc tách dữ liệu áp đặt mặc định lên các node chỉ trả về delta state.
   - Lệch logic tính toán Token Usage: `input (prompt) + output (completion) != total` do proxy LLM gửi số tích lũy/cache.
2. **Điểm nghẽn Logic Nghiệp vụ (Deduplication Bottleneck)**:
   - Các biểu thức FASTEXPR do LLM sinh ra bị trùng lặp 100% với cơ sở dữ liệu lịch sử (`is_duplicate: true`).
   - Do thiếu cơ chế phản hồi (Feedback Loop), các lượt thử lại (retry) trong cùng một chu trình vẫn sinh ra đúng biểu thức đó, dẫn đến việc ngắt chu trình và hoàn toàn không thể kích hoạt các bước kiểm thử hạ tầng downstream (`simulation`, `evaluation`, `submission`).

---

## 2. Đặc tả Kỹ thuật Chuẩn hóa Langfuse Observability

### 2.1. Cập nhật Metadata Root Trace & Root Observation Payload
Tại `LangfuseTracer.trace_run()` trong `src/brain_research/application/tracing.py`:
- **Định danh Người dùng (`user_id`)**:
  - Nguồn trích xuất: Ưu tiên `os.getenv("AUTH_USER")` $	o$ `os.getenv("USER")` $	o$ `"worldquant-agent-worker"`.
  - Phải được truyền trực tiếp vào tham số `user_id` của `propagate_attributes` và metadata của span gốc.
- **Phiên bản Mã nguồn (`release`)**:
  - Nguồn trích xuất: Ưu tiên `os.getenv("APP_RELEASE")` $	o$ Git short SHA (lấy qua `git rev-parse --short HEAD`) $	o$ fallback version trong `pyproject.toml`.
  - Phải được truyền vào tham số `release` của `propagate_attributes`.
- **Phiên bản Hệ thống (`version`)**:
  - Gán nhãn phiên bản workflow: `runtime-2026-09-07` hoặc lấy từ cấu hình `settings.policy_version`.
- **Cập nhật Đầu ra Root Observation**:
  - Trước khi thoát context manager (`obs_cm.__exit__`), nếu `obs` hợp lệ, phải cập nhật tường minh `output`:
    ```python
    obs.update(output={"status": final_status or "COMPLETED", "persisted": True})
    ```

### 2.2. Xóa bỏ `output.status = null` trên 19 Spans
Tại hàm trích xuất tóm tắt `_extract_node_output_summary(name, result)` trong `src/brain_research/application/tracing.py`:
- **Nguyên nhân gốc rễ**: Dòng lệnh `output = {"status": result.get("status")}` gây ra lỗi vì các node LangGraph thông thường chỉ return delta state (như `{"catalog": ...}`, `{"candidate_batch": ...}`) mà không chứa trường `status`.
- **Quy tắc trích xuất mới**:
  1. Khởi tạo `output: dict[str, Any] = {}`.
  2. Chỉ bổ sung trường `"status"` vào `output` nếu `result.get("status")` không phải là `None`.
  3. Nếu node hoàn thành bình thường mà không có `status` cụ thể, ghi nhận cờ thực thi: `"node_status": "SUCCESS"`.
  4. Trích xuất đúng cấu trúc dữ liệu thực tế:
     - `research_agent`: Trích xuất `topic` từ `packet.get("topic")` hoặc `state.get("topic")`.
     - `hypothesis_agent`: Trích xuất `contract_complete` thông qua kiểm tra trường falsifiable hypothesis thực tế.

### 2.3. Chuẩn hóa Hạch toán Token Usage trong LLM Client
Tại `src/brain_research/application/llm.py`:
- **Công thức chuẩn hóa bắt buộc**:
  $$total_tokens = prompt_tokens + completion_tokens$$
- **Cập nhật Usage Details**:
  ```python
  prompt_tok = int(self._last_usage.get("prompt_tokens", 0) or self._last_usage.get("input_tokens", 0))
  completion_tok = int(self._last_usage.get("completion_tokens", 0) or self._last_usage.get("output_tokens", 0))
  normalized_total = prompt_tok + completion_tok

  usage_details = {
      "input": prompt_tok,
      "output": completion_tok,
      "total": normalized_total,
  }
  generation_obs.update(
      output=content,
      usage_details=usage_details,
  )
  ```

---

## 3. Đặc tả Kỹ thuật Cơ chế Phản hồi Tránh Trùng lặp Động (Adaptive Deduplication)

### 3.1. Bổ sung Trạng thái Đồ thị (Graph State Schema)
Mở rộng `GraphState` trong `src/brain_research/graph/state.py`:
- `excluded_expressions: list[str] = Field(default_factory=list)`: Danh sách các biểu thức FASTEXPR đã bị từ chối hoặc phát hiện trùng lặp trong run hiện tại.
- `excluded_fingerprints: set[str] = Field(default_factory=set)`: Tập hợp băm fingerprint của các biểu thức trùng.
- `dedup_consecutive_failures: int = Field(default=0)`: Số lần trùng lặp liên tiếp của chu trình.
- `dynamic_temperature: float = Field(default=0.6)`: Mức nhiệt độ sinh của LLM được điều chỉnh động.

### 3.2. Thu thập Phản hồi Tiêu cực tại Node `dedupe`
Tại node `dedupe` (`src/brain_research/graph/autonomous.py`):
1. Khi phát hiện candidate có `status == "DUPLICATE"`:
   - Ghi nhận `expr = candidate.get("expression")` vào `state["excluded_expressions"]`.
   - Ghi nhận `fp = candidate.get("fingerprint")` vào `state["excluded_fingerprints"]`.
   - Tăng `state["dedup_consecutive_failures"] += 1`.
2. Truyền delta state cập nhật trở lại bộ nhớ đồ thị để lượt sinh kế tiếp thừa hưởng ngay lập tức.

### 3.3. Nhồi Ràng buộc Phủ định vào Prompt Assembly (`expression_agent`)
Tại `src/brain_research/application/generation.py` / `alpha_agent.py`:
- Khi `state.get("excluded_expressions")` có dữ liệu, đưa khối chỉ dẫn sau vào phần System/Developer Instruction với độ ưu tiên cao nhất:
  ```markdown
  ### STRICT NEGATIVE CONSTRAINTS (DUPLICATE REJECTION BLACKLIST)
  The following expressions were ALREADY DISCOVERED or PRODUCED IN PREVIOUS RUNS.
  You MUST NOT generate these exact formulas or trivial permutations of them:
  - {excluded_expression_1}
  - {excluded_expression_2}
  - ...
  Failure to provide novel structural expressions will result in immediate rejection.
  ```

### 3.4. Thang Nhiệt độ Động (Dynamic Temperature Scaling)
Khi `dedup_consecutive_failures > 0`, mức nhiệt độ sinh hạt nhân được co giãn tự động:
- Lần sinh 1 (Mặc định): $T = 0.60$
- Lần sinh 2 (Sau 1 lần duplicate): $T = 0.75$
- Lần sinh 3 (Sau 2 lần duplicate): $T = 0.85$
- Lần sinh $ge 4$: $T = 0.95$ kèm theo ép buộc đổi Subspace (chuyển đổi nhóm trường dữ liệu).

### 3.5. Ép buộc Đổi Phân vùng Dữ liệu & Toán tử (Subspace/Operator Forcing)
Khi `dedup_consecutive_failures >= 2`:
- **Data Field Forcing**: Cấm sử dụng các trường dữ liệu xuất hiện trong `excluded_expressions` (ví dụ cấm `anl4_capex_std`, `anl4_ebitda_std`, `adv20`). Ép LLM lựa chọn các trường từ các category khác (như `analyst`, `fundamental`, `model`, `options`).
- **Operator Archetype Forcing**: Ép buộc chuyển đổi Archetype sinh: Nếu biểu thức trùng thuộc loại `Time-Series Decay`, ép chuyển sang `Cross-Sectional Rank Interaction` hoặc `Regime Switching Filter` (`trade_when`).

---

## 4. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Observability Verification**:
   - Trace Root có đầy đủ `user_id`, `release` (Git SHA), `version`.
   - Root Observation kết thúc với `output != None`.
   - Toàn bộ 19 Spans không còn xuất hiện `output.status: null`.
   - Mọi generation span có $total = input + output$.
2. **Deduplication Resilience Verification**:
   - Chạy kiểm thử chu trình nghiên cứu với database lịch sử đã chứa sẵn fingerprint cũ.
   - Khi gặp duplicate ở lần 1, lượt sinh 2 phải đưa biểu thức cũ vào prompt blacklist và tăng temperature.
   - Ít nhất 1 candidate alpha vượt qua bước `dedupe` thành công và tiến vào `simulation` trong tối đa 3 vòng lặp.
   - Không còn hiện tượng đứt luồng sớm do trùng lặp 100%.
