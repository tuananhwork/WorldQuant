# Đặc tả Kỹ thuật: Hệ thống Sinh Giả thiết Nghiên cứu Động (LLM-Driven Hypothesis Formulation) và Hợp đồng Bác bỏ Định lượng (Falsifiable Contract)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Đặc tả kiến trúc kỹ thuật chuyển dịch toàn diện từ cơ chế ghép chuỗi template tĩnh sang quy trình tổng hợp giả thuyết định lượng bằng LLM (LLM-driven formulation), thiết lập hợp đồng bác bỏ định lượng (Falsifiable Contract) có khả năng kiểm chứng khoa học, nâng trạng thái giả thuyết từ `EXPLORATION_ONLY` lên `ACTIVE` và chuẩn hóa luồng chuyển giao dữ liệu (handoff contract) trong đồ thị LangGraph.  
**Nguồn tham chiếu:**
- Bằng chứng kiểm toán thực nghiệm: `audit-trace-probe-01`, `run-audit-hyp-01`, `run-audit-hyp-03`, `run-audit-hyp-04` trên Langfuse REST API.
- Báo cáo kiểm toán: Trích xuất trực tiếp từ `.local/checkpoints.sqlite` và span `hypothesis_agent` / `research_agent`.
- Triển khai hiện tại: `src/brain_research/graph/autonomous.py`, `src/brain_research/application/service.py`, `src/brain_research/application/research.py`, `src/brain_research/domain/models.py`.  
**Assumption:**
- Proxy LLM nội bộ tại `http://127.0.0.1:8317/v1` đáp ứng tốt các yêu cầu structured completion JSON schema (`response_format: {"type": "json_schema", ...}`).
- Dữ liệu thực từ arXiv, FRED và SEC EDGAR tiếp tục được thu thập đầy đủ qua `research_agent`.  
**Câu hỏi mở:** Có nên cho phép LLM đề xuất thêm các toán tử mới dựa trên cơ chế kinh tế của bài báo ngoài danh mục toán tử hiện tại không? (Tạm thời: Chỉ chọn trong danh mục toán tử đã kiểm định của catalog).  
**Người/agent tạo:** Agent 3 (Langfuse Audit & Observability Specialist)  
**Change log:** 2026-09-07 — Khởi tạo đặc tả kỹ thuật chuyển đổi sang LLM-Driven Hypothesis và Falsifiable Contract.

---

## 1. Phạm vi & Khái quát Vấn đề

### 1.1. Hiện trạng Phát hiện từ Kiểm toán Thực tế
1. **Giả thuyết bị gán chuỗi tĩnh (Hardcoded Static Template)**:
   - Dù `research_agent` cào được bài báo arXiv học thuật mới nhất tháng 9/2026, nhưng `service.py` và `autonomous.py` lại bỏ qua toàn bộ nội dung học thuật này và gán giả thiết bằng câu văn tĩnh:
     `"Find a bounded cross-sectional signal exploiting high-quality capital efficiency & profitability spread without look-ahead."`
   - ID giả thuyết luôn bị khóa ở giá trị băm cố định: `hyp-dd5f88dff921`.
   - LLM hoàn toàn không được gọi tại bước xây dựng giả thuyết (`hypothesis_agent`).
2. **Kẹt ở trạng thái `EXPLORATION_ONLY`**:
   - Khi `service.py` gọi `build_packet`, tham số `contract` bị bỏ qua (`contract=None`), dẫn đến `falsification_criteria = []` (rỗng).
   - Biểu thức logic `has_falsifiable_contract` luôn trả về `False`, khiến giả thiết không bao giờ được nâng cấp thành `ACTIVE`.
3. **Đứt gãy chuỗi giá trị nghiên cứu (Research Value Chain Disconnect)**:
   - Không có sự liên kết ngữ nghĩa giữa bài báo khoa học $	o$ giả thuyết kinh tế $	o$ kế hoạch thử nghiệm $	o$ biểu thức FASTEXPR.

---

## 2. Đặc tả Schema & Hợp đồng Dữ liệu Mới

### 2.1. Cấu trúc Mô hình Phản hồi của LLM (`HypothesisFormulation`)
Định nghĩa Pydantic schema cho kết quả suy luận của LLM tại `src/brain_research/domain/models.py`:

```python
class FalsificationMetricThreshold(StrictModel):
    metric: str = Field(..., description="Tên chỉ số định lượng (ví dụ: sharpe, turnover, fitness, max_drawdown)")
    operator: str = Field(..., description="Toán tử so sánh: '<', '>', '<=', '>='")
    threshold: float = Field(..., description="Giá trị ngưỡng định lượng bác bỏ")
    rationale: str = Field(..., description="Lý giải kinh tế tại sao vi phạm ngưỡng này dẫn đến việc bác bỏ giả thuyết")

class HypothesisFormulation(StrictModel):
    """Mô hình đầu ra có cấu trúc khi LLM sinh giả thuyết kinh tế từ research packet."""
    title: str = Field(..., min_length=10, max_length=128, description="Tiêu đề giả thuyết ngắn gọn, chuyên nghiệp")
    statement: str = Field(..., min_length=30, max_length=1024, description="Phát biểu giả thuyết kinh tế sắc bén, độc bản, nêu rõ anomaly và cơ chế sinh alpha")
    rationale: str = Field(..., min_length=50, max_length=2048, description="Cơ chế kinh tế tài chính giải thích tại sao bất thường giá này tồn tại và có thể khai thác")
    target_proxies: list[str] = Field(..., min_items=1, max_items=10, description="Các nhân tố đại diện/trường dữ liệu kỳ vọng phản ánh cơ chế")
    expected_direction: ExpectedDirection = Field(..., description="Kỳ vọng tác động: 'positive' hoặc 'negative'")
    holding_horizon_days: int = Field(default=20, ge=1, le=250, description="Khung thời gian nắm giữ tín hiệu tối ưu theo ngày")
    falsification_criteria: list[FalsificationMetricThreshold] = Field(
        ..., min_items=2, max_items=5,
        description="Các tiêu chí định lượng bắt buộc để kiểm chứng và bác bỏ giả thuyết"
    )
```

### 2.2. Hợp đồng Bác bỏ Định lượng (`HypothesisContract`)
Mỗi giả thuyết sinh ra bắt buộc phải tự động tạo kèm một `HypothesisContract` chứa đầy đủ 4 thành tố:
1. **Cơ chế kinh tế (`mechanism`)**: Không rỗng, trích xuất từ phân tích của LLM.
2. **Chiều tác động (`expected_direction`)**: Định danh rõ ràng (`POSITIVE` hoặc `NEGATIVE`).
3. **Chân trời thời gian (`horizon`)**: Định lượng bằng đối tượng `Horizon(value=N, unit=DAYS)`.
4. **Tiêu chí kiểm chứng bác bỏ (`falsification_criteria`)**: Tối thiểu 2 tiêu chí ràng buộc (ví dụ: $Sharpe < 1.25$, $Turnover > 0.70$, hoặc $Train/Test Sharpe Gap > 0.50$).

Khi 4 thành tố trên đều có giá trị hợp lệ:
$$	ext{has_falsifiable_contract} equiv 	ext{True}$$
Trạng thái của `ResearchHypothesis` lập tức được khởi tạo là **`HypothesisStatus.ACTIVE`**.

---

## 3. Quy trình Triển khai tại các Node LangGraph

### 3.1. Handoff từ `research_agent` sang `hypothesis_agent`
- `research_agent` hoàn tất việc thu thập nguồn (arXiv, FRED, SEC EDGAR) và đóng gói vào `ResearchPacket`.
- `ResearchPacket` chứa đầy đủ các trích dẫn học thuật (`claims`), tóm tắt bài báo (`hypothesis_payload`), các chỉ số vĩ mô và doanh nghiệp.
- Toàn bộ gói `ResearchPacket` này được truyền làm đầu vào nguyên vẹn cho `hypothesis_agent`.

### 3.2. Logic Xử lý trong `hypothesis_agent`
1. **Xây dựng Prompt Ngữ cảnh (Context-Rich Prompt)**:
   - Inject nội dung 3 bài báo arXiv (Tiêu đề, Tác giả, Abstract).
   - Inject dữ liệu vĩ mô FRED (ví dụ: độ dốc đường cong lợi suất T10Y2Y).
   - Inject dữ liệu báo cáo tài chính SEC EDGAR.
   - Inject danh mục trường dữ liệu khả dụng từ `BrainCatalog`.
2. **Gọi LLM Structured Completion**:
   - Sử dụng `OpenAICompatibleClient.complete_json()` với schema `HypothesisFormulation`.
   - Thiết lập `temperature = 0.5` để đảm bảo tính chặt chẽ về mặt kinh tế học tài chính.
3. **Khởi tạo và Đăng ký Giả thuyết**:
   - Tạo định danh duy nhất: `hyp_id = f"hyp-{uuid.uuid4().hex[:12]}"`.
   - Khởi tạo `ResearchHypothesis` với `status = HypothesisStatus.ACTIVE`.
   - Ghi nhận vào `state["current_hypothesis"]` và `state["hypotheses"]`.
   - Đăng ký vào bộ nhớ dài hạn `ResearchMemory`.

### 3.3. Handoff sang `planner_agent` và `expression_agent`
- `planner_agent` nhận `current_hypothesis` chứa cơ chế kinh tế và các trường `target_proxies`.
- `planner_agent` lập `ExperimentPlan` bám sát `target_proxies` và `falsification_criteria`.
- `expression_agent` sinh biểu thức FASTEXPR dựa trên đúng giả thuyết kinh tế sắc bén này, chấm dứt tình trạng sinh vu vơ các công thức decay giá cổ điển.

---

## 4. Tiêu chí Nghiệm thu Kỹ thuật (Acceptance Criteria)

1. **Tính Độc bản & Ngữ nghĩa (Novelty & Semantic Quality)**:
   - Các lượt chạy khác nhau hoặc với các bài báo khác nhau phải sinh ra các câu `statement` khác nhau hoàn toàn; không còn câu văn tĩnh *"Find a bounded cross-sectional signal exploiting high-quality capital efficiency..."*.
   - `hypothesis_id` không được trùng lặp (`!= hyp-dd5f88dff921`).
2. **Trạng thái Giả thuyết (Hypothesis Status Gate)**:
   - Thuộc tính `has_falsifiable_contract` của `ResearchPacket` và `ResearchHypothesis` phải đạt giá trị `True`.
   - Giá trị hiển thị trên Langfuse span của `hypothesis_agent` phải là `hypothesis_status: "ACTIVE"`.
3. **Hợp đồng Bác bỏ (Falsification Criteria)**:
   - Danh sách `falsification_criteria` phải có ít nhất 2 điều kiện định lượng kiểm chứng được.
4. **Không phát sinh lỗi hồi quy (No Regression)**:
   - Đảm bảo 100% test suite đơn vị hiện hữu vượt qua kiểm thử: `uv run pytest tests/unit -m "not slow" -q`.
   - Kiểu dữ liệu kiểm tra nghiêm ngặt đạt chuẩn: `uv run mypy src/brain_research main.py` và `uv run ruff check src tests main.py`.
