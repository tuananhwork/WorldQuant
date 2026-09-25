# Báo Cáo Kiểm Toán Logic Tổng Thể Hệ Thống Alpha Research — Run 81c57cd5 & Cross-Run Flow

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Kiểm toán toàn diện luồng logic Research → Hypothesis → Generate → Validate → Simulate → Evaluate → Submit → Synthesis trên lượt chạy thực tế `run-81c57cd5-71a9-4f67-98c4-554575fe5275` và đối chiếu cơ sở dữ liệu các lượt chạy trước (`run-56ca7c39`, `run-d53f8cac`, `run-cf1559d6`, `run-9e0577f5`), xác định các điểm nghẽn, lỗi luồng state, tính độc lập của Research và hiệu quả sinh Alpha để nộp lên WorldQuant BRAIN API.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `data/brain-research.db` (bảng `runs`, `iterations`, `audit_events`, `candidates`, `evaluations`, `simulations`, `submission_operations`)
- `src/brain_research/agents/research_agent.py`
- `src/brain_research/application/service.py`
- `src/brain_research/application/research_synthesis.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/agents/evaluation_agent.py`
**Assumption:**
- Dữ liệu trong database SQLite và audit events ghi nhận chính xác 100% các quyết định và trạng thái runtime của hệ thống.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Auditor 1 (Logic Specialist)  
**Change log:** 2026-09-25 — Khởi tạo báo cáo kiểm toán logic chi tiết dựa trên runtime evidence từ DB, logs và mã nguồn.

---

## 1. Tóm tắt Thực trạng Lượt chạy Trọng tâm (Run 81c57cd5)

Trong lượt chạy `run-81c57cd5-71a9-4f67-98c4-554575fe5275`:
- **Trạng thái kết thúc:** `BLOCKED` ngay tại `iteration-1`.
- **Node dừng:** `research_agent` -> `persist_memory`.
- **Chuỗi Audit Event:**
  1. `[2026-09-25 17:39:01.059928] node=load_policy type=POLICY_LOADED` (Thành công)
  2. `[2026-09-25 17:39:01.215800] node=load_catalog type=CATALOG_LOADED` (4367 fields, 66 operators)
  3. `[2026-09-25 17:39:02.325663] node=research_agent type=RESEARCH_BLOCKED` (`reason="NO_PACKET"`)
  4. `[2026-09-25 17:39:03.045748] node=persist_memory type=MEMORY_PERSISTED` (`status="BLOCKED"`)
- **Runtime Log:** `Pure LLM research synthesis failed: LLM provider returned an unusable response`.

---

## 2. Chi tiết Các Phát hiện Kiểm toán (Findings)

### Finding 1: Thiếu Cơ chế Retry Bọc Ngoài / Fallback Resilient Khi LLM Synthesis Thất bại Cục bộ
- **Evidence:** 
  - Tại `src/brain_research/agents/research_agent.py` dòng 165-178: Khi `synthesize_pure_llm_packet` gặp ngoại lệ (`LLMContractError`), node chỉ ghi log `logger.warning(...)` và trả về `None`.
  - Hậu quả tại dòng 239: Do `packet is None`, `resolve_packet` trả về `None`, dẫn đến `research_node` sinh audit event `RESEARCH_BLOCKED (NO_PACKET)` và chuyển thẳng sang trạng thái kết thúc `RunStatus.BLOCKED`.
- **Issue:** Một lỗi phản hồi đơn lẻ (transient network glitch, json parse mismatch cục bộ 1 lần) làm sập toàn bộ vòng lặp nghiên cứu thay vì retry tạo idea mới với prompt tinh chỉnh hoặc thử lại tối đa N lần.
- **Root Cause:** `synthesize_pure_llm_packet` và `research_node` chưa có vòng lặp retry bảo vệ (resilience wrapper) với exponential backoff / alternate temperature cho bước tổng hợp nghiên cứu pure LLM.
- **Impact:** Khiến cả pipeline dừng ngay từ iteration 1, gây lãng phí chu kỳ và giảm tính tự hành (zero resilience).
- **Recommended Fix:** Thêm cơ chế retry nội bộ (ví dụ 3 lần thử) trong `synthesize_pure_llm_packet` và xử lý graceful recovery nếu provider gặp lỗi format tạm thời.

---

### Finding 2: Vòng lặp Loop Dừng Sớm Khi Gặp Trạng Thái `COMPLETED_WITHOUT_SUBMISSION`
- **Evidence:**
  - Trong `src/brain_research/application/service.py` dòng 188-198:
    ```python
    if result.status in {
        RunStatus.PAUSED,
        RunStatus.BLOCKED,
        RunStatus.NEEDS_REVIEW,
        RunStatus.UNKNOWN_EXTERNAL_RESULT,
        RunStatus.RATE_LIMITED,
        RunStatus.AUTH_REQUIRED,
        RunStatus.FAILED,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION,
    }:
        break
    ```
- **Issue:** Khi một iteration hoàn thành bình thường nhưng không có candidate nào vượt qua ngưỡng nộp (status là `COMPLETED_WITHOUT_SUBMISSION`), lệnh `break` ngay lập tức kết thúc toàn bộ `run_loop` dù người dùng cấu hình `--max-iterations 1000`.
- **Root Cause:** Cấu hình điều kiện thoát vòng lặp xem `COMPLETED_WITHOUT_SUBMISSION` là lỗi/dừng sớm thay vì tiếp tục bước sang iteration tiếp theo để khám phá không gian alpha mới.
- **Impact:** Vòng lặp `run_loop` chỉ chạy được đúng 1 iteration rồi dừng, triệt tiêu hoàn toàn khả năng tìm kiếm liên tục nhiều alpha đạt chuẩn để nộp.
- **Recommended Fix:** Loại bỏ `RunStatus.COMPLETED_WITHOUT_SUBMISSION` khỏi danh sách các trạng thái ngắt `break` trong `service.py`, cho phép vòng lặp tiếp tục sang các iteration tiếp theo cho đến khi đạt `iteration_limit`, hết quota hoặc gặp stop/pause.

---

### Finding 3: Khử Thiên kiến Group Neutralization Thừa Thãi Dẫn Đến Lỗi `CONCENTRATED_WEIGHT` và Sharpe Thấp
- **Evidence:**
  - Trong `run-56ca7c39` (DB table `candidates` và `evaluations`): Hàng loạt biểu thức sinh ra có dạng `group_neutralize(..., pv13_h_min10_top3000_sector)` hoặc `group_rank(..., pv13_h_min10_top3000_sector)`.
  - Kết quả kiểm tra WorldQuant: 100% bị từ chối với lý do `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE` và Sharpe < 0.4.
  - Trong khi đó, các alpha nộp thành công (`KPNLK96g`, `2rwpaOJZ`, `VkaG7d6V`, `9qjXelAx`, `pwRPN2aj`, `VkadG6OG`) đều sử dụng `industry` hoặc `subindustry` chuẩn của BRAIN, hoặc để hệ thống tự động trung hòa thông qua `settings.neutralization = 'SUBINDUSTRY'`.
- **Issue:** LLM trong `alpha_agent` bị gán các trường nhóm không chuẩn (`pv13_h_min10_top3000_sector`) làm đối số nhóm trong các toán tử nhóm, tạo ra các phân bổ nhóm rỗng hoặc thưa thớt (sparse weights), gây lệch trọng số nghiêm trọng.
- **Root Cause:** Catalog vector/retrieval trả về các trường nhóm đặc thù thay vì ưu tiên các nhóm phân ngành chuẩn (`subindustry`, `industry`, `sector`) trong toán tử `group_rank` / `group_neutralize` / `group_zscore`.
- **Impact:** Hàng chục alpha tiềm năng bị trượt kiểm tra phân bổ trọng số (concentration risk) và sub-universe sharpe.
- **Recommended Fix:** 
  1. Chuẩn hóa nhóm phân ngành trong prompt và catalog: Ràng buộc các toán tử nhóm (`group_*`) chỉ sử dụng `subindustry`, `industry`, `sector` hoặc `market`.
  2. Bổ sung rule hướng dẫn trong FASTEXPR AST / prompt validation nhằm ngăn chặn việc truyền các matrix đặc thù vào tham số group.

---

### Finding 4: Tính Độc Lập và Đa Dạng Chủ Đề Nghiên Cứu (Research Independence) Giữa Các Iteration
- **Evidence:**
  - Trong `src/brain_research/application/service.py`: `run_loop` xoay vòng `simulation_settings` qua `select_optimal_universe` nhưng chủ đề `theme` nếu không chỉ định sẽ xoay vòng qua các `FactorTheme` định nghĩa sẵn.
  - Trong `research_synthesis.py`: `SemanticResearchDeduplicator` đã so sánh cosine similarity (ngưỡng 0.78) với lịch sử `ResearchMemory` để ép LLM sinh ý tưởng trực giao (orthogonal).
- **Issue:** Nếu `theme` cố định hoặc không được cập nhật linh hoạt giữa các iteration, generator có xu hướng lặp lại các nhóm từ khóa tài chính tương tự nhau nếu bộ nhớ ngắn hạn bị reset theo từng process.
- **Root Cause:** Bộ nhớ `ResearchMemory` được nạp từ database, nhưng cần đảm bảo nạp toàn bộ các `research_hypotheses` và `research_findings` của tất cả các run trước đó để tăng cường tính đa dạng.
- **Impact:** Một số iteration khám phá lại các biến thể của cùng một chủ đề (ví dụ lặp lại momentum kết hợp EPS).
- **Recommended Fix:** Đảm bảo `ResearchMemory` đồng bộ đầy đủ các findings/hypotheses từ database khi khởi động iteration, tự động luân chuyển chủ đề kinh tế định lượng đa dạng (Earnings Quality, Microstructure, Capital Allocation, Short Interest, Supply Chain, Intangible Capital, Options Surface).

---

## 3. Kết luận và Khuyến nghị Triển khai
1. Sửa `service.py`: Cho phép `run_loop` tiếp tục chạy qua `COMPLETED_WITHOUT_SUBMISSION` để hoàn thành chu kỳ tìm kiếm tự hành.
2. Thêm retry & resilience cho `synthesize_pure_llm_packet` trong `research_agent.py` và `research_synthesis.py`.
3. Tinh chỉnh dynamic prompt và validation trong `generation.py` / `alpha_agent.py` để bảo đảm các toán tử nhóm sử dụng `subindustry` / `industry` chuẩn.
