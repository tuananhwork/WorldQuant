# Quyết định Kiến trúc 97: Tái Thiết Lập Hợp Đồng Cấp Phát Và Đồng Bộ Giả Thuyết Mới Cho Research Manager (Allocation Contract Reset & Manager Hypothesis Switching)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Lead Quantitative Architect & Distributed Systems Team  
**Mục tiêu:** Khắc phục triệt để 2 lỗi điều phối trạng thái và rò rỉ trường dữ liệu giữa các chu kỳ nghiên cứu được phát hiện qua kiểm toán trace `d9ca7d924d1c40b60e829e88569d9de7`:
1. Xóa bỏ hiện tượng đóng băng hợp đồng cấp phát (`Frozen Allocation Contract`) trong `research_nodes.py`, `hypothesis_nodes.py`, và `planning_nodes.py`: Khi bước vào đề tài mới (`NEW_HYPOTHESIS`), hợp đồng cấp phát bắt buộc phải được tái hiện thực hóa (`_materialize_allocation_contract`) từ gói nghiên cứu mới thay vì giữ nguyên các trường dữ liệu tĩnh cũ.
2. Chuẩn hóa bộ chọn lọc khớp khái niệm trong `_resolve_catalog_fields` (`generation.py`): Chặn đứng các trường hợp khớp từ vựng tham lam xuyên danh mục (ví dụ từ khóa thanh khoản `turnover` bị khớp nhầm sang doanh thu kế toán `fnd6_..._saleq` Sales/Turnover hoặc `spread` bị khớp sang `debt_basis_spread`).
3. Khắc phục cơ chế cấp phát của `ResearchManager.allocate()` (`manager.py`): Khi nhận gói nghiên cứu mới (`ResearchPacket`) từ `research_agent` sau quyết định `NEW_HYPOTHESIS`, quản lý nghiên cứu phải ưu tiên cấp phát cho đề tài mới (`EXPLORE_NEW_HYPOTHESIS`) thay vì tiếp tục cướp quyền để chạy tiếp giả thuyết cũ chưa cạn ngân sách.

**Nguồn tham chiếu:**
- Audit Report Trace `d9ca7d924d1c40b60e829e88569d9de7` (`.local/trace_d9ca7d92.json`)
- `docs/decisions/90-preserve-pure-llm-research-packet-in-manager-and-hypothesis-formulation.md`
- `docs/decisions/94-resolve-execution-flow-conflicts-and-eliminate-queue-pollution.md`
- `docs/decisions/96-trace-semantic-audit-remediation-and-momentum-preservation.md`
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/application/generation.py`

**Phạm vi tác động:**
- `src/brain_research/application/manager.py`
- `src/brain_research/graph/nodes/research_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_nodes.py`
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/application/generation.py`
- `tests/unit/test_queue_pollution_and_decision_routing.py`

**Assumption:**
- Mỗi chu kỳ `NEW_HYPOTHESIS` là một khởi đầu nghiên cứu độc lập về chủ đề kinh tế, do đó toàn bộ hợp đồng cấp phát (`allocation_contract`), danh mục trường ứng viên và mục tiêu cấp phát phải tương thích 100% với gói nghiên cứu mới.
- Quản lý nghiên cứu `ResearchManager` cần ưu tiên tính thời sự của gói nghiên cứu mới sinh hơn là tiếp tục tận dụng ngân sách còn dư của các giả thuyết cũ đã bị Strategist đánh giá là bế tắc thực nghiệm.

**Câu hỏi mở:** Có nên tự động gán nhãn `HypothesisStatus.ABANDONED` cho toàn bộ giả thuyết cũ khi Strategist chọn `NEW_HYPOTHESIS` hay không.

**Change log:**
- 2026-09-24: Khởi tạo quyết định kiến trúc 97 xử lý triệt để lỗi Frozen Allocation Contract và cướp quyền cấp phát của Research Manager.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán chuyên sâu trace `d9ca7d924d1c40b60e829e88569d9de7`, mặc dù chu kỳ 2 đã đạt thành tựu đột phá khi sinh ra Alpha đạt **Sharpe 1.36, Drawdown 3.34% và PnL $3.06M**, hai lỗi điều phối nghiêm trọng đã bị phát hiện:
1. **Rò rỉ trường ảo do hợp đồng cấp phát bị đóng băng (Frozen Allocation Contract Leakage):**
   - Biểu thức `allocation_contract = current.allocation_contract or _materialize_allocation_contract(...)` tại `research_nodes.py:234` đã vô tình đóng băng hợp đồng của chu kỳ 1 cho toàn bộ vòng đời của Run.
   - Hậu quả: Sang chu kỳ 2 (đề tài vi cấu trúc thanh khoản), prompt của `GeneratedAlphaBatch` vẫn bị chèn hợp đồng cũ chứa các trường doanh thu kế toán `fnd6_cptmfmq_saleq` và nợ `debt_basis_spread_variable_rate`.
2. **Khớp từ vựng tham lam (Greedy Keyword Matching) trong `_resolve_catalog_fields`:**
   - Hàm phân giải trường tìm từ khóa `turnover` (vốn là thanh khoản giao dịch) lại khớp với mô tả `Sales/Turnover (Net)` của các trường kế toán `fnd6_..._saleq`.
   - Tìm từ khóa `spread` (vốn là bid-ask spread) lại khớp với `debt_basis_spread_variable_rate` (chênh lệch lãi suất nợ vay).
3. **Research Manager cướp quyền điều phối (Allocation Hijack):**
   - Khi Strategist ra quyết định `NEW_HYPOTHESIS` và `research_agent` đã sinh `ResearchPacket` mới, node `research_manager` gọi `allocate()`.
   - Hàm `allocate()` duyệt `scorecards` của các giả thuyết cũ, thấy giả thuyết ở chu kỳ 1 mới chạy được 4 thí nghiệm (chưa hết hạn mức) nên lập tức trả về `action=CONTINUE` trên giả thuyết cũ, cướp mất quyền khám phá của gói nghiên cứu mới sinh.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Tái Hiện Thực Hóa Hợp Đồng Cấp Phát Khi Sang Chu Kỳ Mới
- Trong `src/brain_research/graph/nodes/research_nodes.py`: Khi hành động phân bổ là `EXPLORE_NEW_HYPOTHESIS` hoặc quyết định nghiên cứu là `NEW_HYPOTHESIS`, bắt buộc gọi `_materialize_allocation_contract(alloc, current.catalog)` mới, xóa bỏ hoàn toàn hợp đồng cũ.
- Trong `src/brain_research/graph/nodes/hypothesis_nodes.py`: Khi phát hiện cờ pivot hoặc phân bổ là `EXPLORE_NEW_HYPOTHESIS`, tái lập `allocation_contract` mới.
- Trong `src/brain_research/graph/nodes/planning_nodes.py`: Sử dụng `current.allocation_contract` hiện tại làm nguồn chân lý duy nhất cho kế hoạch thử nghiệm, không merge chồng chéo với hợp đồng cũ trong tham số plan.

### 2.2. Khử Khớp Xuyên Danh Mục (Cross-Category False Positive Prevention)
Trong `src/brain_research/application/generation.py` (`_resolve_catalog_fields`):
- Bổ sung rào chắn ngữ nghĩa:
  - Khi từ khóa là `turnover` (giao dịch), bỏ qua các trường thuộc danh mục `FUNDAMENTAL` hoặc có chứa `sale`.
  - Khi từ khóa là `spread` (thanh khoản), bỏ qua các trường thuộc danh mục `FUNDAMENTAL` hoặc có chứa `debt`.
- Ràng buộc khớp theo ranh giới từ nguyên vẹn (`word`) trên mô tả trường, chấm dứt việc tìm kiếm chuỗi con tùy tiện.

### 2.3. Ưu Tiên Gói Nghiên Cứu Mới Trong `ResearchManager.allocate()`
Trong `src/brain_research/application/manager.py`:
- Khi tham số `packet` mang một `packet_id` mới chưa từng xuất hiện trong danh sách các giả thuyết hiện hữu (`known_packet_ids`), hệ thống xác định đây là đợt khám phá đề tài mới (`is_fresh_packet_exploration = True`).
- Danh sách `actionable_cards` của các giả thuyết cũ lập tức bị bỏ qua, nhường quyền tuyệt đối cho nhánh khám phá cơ hội mới (`EXPLORE_NEW_HYPOTHESIS`) dựa trên gói nghiên cứu mới.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. `test_manager_prioritizes_fresh_packet_over_old_active_hypotheses`: Đảm bảo `ResearchManager.allocate()` chuyển sang `EXPLORE_NEW_HYPOTHESIS` khi có packet mới dù giả thuyết cũ chưa cạn ngân sách. (**PASSED**)
2. Kiểm tra `_resolve_catalog_fields` với từ khóa `['liquidity', 'imbalance', 'turnover', 'order_flow', 'depth', 'spread']`: Không còn rò rỉ các trường kế toán `fnd6_..._saleq` hay `debt_basis_spread`. (**PASSED**)
3. Toàn bộ 38 unit tests liên quan đạt 100% PASSED; `ruff check` và `compileall` đạt 0 lỗi. (**PASSED**)
