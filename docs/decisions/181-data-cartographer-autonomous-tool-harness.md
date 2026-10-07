# Quyết định Kiến trúc 181: Thiết lập Môi trường Tự hành Khám phá Trường Dữ liệu và Trao Quyền Tuyệt đối cho LLM qua Tool-Calling (Autonomous DataCartographer Tool Harness)

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Chuyển đổi căn bản kiến trúc lựa chọn trường dữ liệu từ cơ chế "Hệ thống Python phỏng đoán và mớm sẵn danh sách trường thụ động (Passive RAG)" sang cơ chế "Nhà nghiên cứu Định lượng Tự hành tự trang bị công cụ tìm kiếm và tự do khám phá kho dữ liệu (Autonomous DataCartographer Agent Harness)": (1) Tạo môi trường ReAct Harness không giới hạn ngân sách LLM; (2) Trang bị 4 công cụ tìm kiếm và kiểm tra chuyên biệt (Semantic Vector Search, Exact Term Search, Dataset Catalog Explorer, Field Specs Inspector); (3) Loại bỏ hoàn toàn hàng loạt mã heuristic cắt cụt trường phức tạp trong Python; (4) Chuẩn hóa Output Schema thành Bản hợp đồng Bản đồ Dữ liệu (Data Cartography Contract) bảo đảm 100% khái niệm kinh tế của Giả thuyết đều có trường dữ liệu tương ứng.  
**Nguồn tham chiếu:**
- docs/dev_rules/LLM_PROMPT_RULES.md
- docs/dev_rules/CLAUDE.md
- docs/decisions/173-decoupled-research-manager-dataset-sampler-and-planner-pass-through.md
- docs/decisions/175-eliminate-legacy-field-truncation-and-enforce-vfr-primacy.md
- docs/decisions/178-eliminate-keyword-priority-and-enforce-dataset-level-diversity-quota.md
- docs/decisions/179-stratified-atomic-vfr-allocation-and-concept-coverage-guarantee.md
- Forensic trace audits: 3991531d52f9d428426aa383c29d4308 và 5fbfbd123cef8e93e7131ba6c5962a9a
**Phạm vi tác động:**
- src/brain_research/agents/data_cartographer/ (Package mới)
- src/brain_research/application/data_cartography.py
- src/brain_research/graph/nodes/cartography_nodes.py
- src/brain_research/graph/autonomous.py
- src/brain_research/graph/state.py

---

## Changelog

| Ngày | Người thực hiện | Thay đổi |
|---|---|---|
| 2026-10-07 | Lead Quantitative Architect | Khởi tạo tài liệu kiến trúc thiết lập Autonomous DataCartographer Tool Harness |

---

## 1. Bối cảnh & Điểm Gãy Bản Chất (Context & Forensic Findings)

### 1.1. Hiện tượng thực tế qua các Trace vừa chạy
Dù hệ thống đã trải qua nhiều lần sửa đổi thuật toán gom trường bằng code Python (từ regex di sản đến Vector RAG phân tầng), việc lựa chọn trường dữ liệu gửi vào prompt cho LLM vẫn liên tục gặp phải tình trạng lệch pha:
- Giả thuyết đòi hỏi: Cumulative price run-up, Implied volatility skew, Abnormal trading volume, Call open interest, và Analyst revisions.
- Nhưng danh sách trường gửi vào GeneratedAlphaBatch chỉ có: forward_price_20, implied_volatility_mean_skew_20, cap, sharesout (thiếu sạch Volume, Open Interest và Analyst).

### 1.2. Root Cause Kiến trúc: Sự Bất lực của Passive Heuristics
1. **Bẫy "Đoán mò thay cho LLM" (The Passive RAG Trap)**:
   - Toàn bộ logic chọn trường trước đây đều chạy bằng code Python tĩnh trước khi gọi LLM sinh biểu thức. Code Python cố gắng "đoán" xem 8 đến 20 trường nào là tốt nhất dựa trên điểm số cosine similarity của một câu văn dài.
   - Khi mô hình embedding bị phân tâm bởi các từ ngữ hoa mỹ trong câu mô tả (như "average equity shares"), vector bị kéo lệch tâm sang sharesout và loại bỏ volume.
2. **Nghịch lý Trần Cứng và Lọc Ngầm (Rigid Caps vs Latent Filtering)**:
   - Mã Python đặt trần tìm kiếm quá hẹp (top_k=8), sau đó áp hàng loạt bộ lọc (tenor > 60 ngày, coverage < 0.65). Khi các ứng viên đầu bảng bị lọc sạch, danh sách trả về bị rỗng ở các khái niệm trọng tâm.
3. **Kết luận Định lượng**:
   - Không thể giải quyết bài toán ngữ nghĩa tài chính phức tạp bằng các thuật toán Python cố định.
   - **Giải pháp dứt điểm duy nhất**: Phải chuyển giao toàn bộ quyền tìm kiếm, đánh giá và lựa chọn trường dữ liệu cho chính **LLM (Reasoning Agent)** thông qua cơ chế **Tool-Calling Harness**.

---

## 2. Quyết định Kiến trúc: Thiết lập DataCartographer Harness

Chúng ta thiết lập một node tự hành chuyên trách mới trong đồ thị LangGraph mang tên **DataCartographerAgent** (nằm ngay sau hypothesis_agent và đứng trước expression_agent):

```
[hypothesis_agent: Sinh giả thuyết kinh tế đa biến]
                     ↓
[DataCartographerAgent: Tự do duyệt kho dữ liệu qua Tool-Calling]
   ├── Tool 1: find_fields_by_semantic_concept (Tìm ý niệm trừu tượng)
   ├── Tool 2: search_fields_by_exact_terms    (Bắt chính xác tên biến BM25)
   ├── Tool 3: explore_dataset_catalog         (Duyệt kho dataset cấp phát)
   └── Tool 4: inspect_field_specs             (Kiểm tra kỹ thuật/coverage)
                     ↓
      (Chốt Data Cartography Contract)
                     ↓
[expression_agent: Nhận đúng 100% nguyên liệu -> Sinh biểu thức sắc bén]
```

### 2.1. Bộ Công Cụ (Tools Catalog) Được Trang Bị Cho Agent

Agent được cung cấp 4 công cụ chuyên biệt để tương tác với kho 4,367 trường dữ liệu:

1. **find_fields_by_semantic_concept(concept_query: str, category: Optional[str], min_coverage: float = 0.65, top_k: int = 8)**:
   - Sử dụng mô hình vector search đối với các khái niệm kinh tế trừu tượng (như "analyst earnings forecast dispersion", "downside tail risk hedging").
   - Cho phép LLM tách nhỏ giả thuyết và tìm kiếm độc lập từng khái niệm.
2. **search_fields_by_exact_terms(terms: str, category: Optional[str], limit: int = 10)**:
   - Sử dụng SQLite FTS5 / BM25 để bắt chính xác các trường định danh kỹ thuật (như "volume", "adv20", "pcr_oi", "close", "cap").
   - Triệt tiêu 100% hiện tượng lệch tâm vector khi tìm kiếm các biến số cơ bản.
3. **explore_dataset_catalog(dataset_id: str, limit: int = 15)**:
   - Cho phép LLM duyệt trực tiếp danh mục trường của các Dataset được Research Manager cấp phát (ví dụ: analyst4, fundamental2, option8).
4. **inspect_field_specs(field_names: list[str])**:
   - Trả về thông số chi tiết của danh sách trường: coverage, delay, data_type (matrix/vector), nature, update_frequency, unit, is_event.
   - Giúp LLM kiểm tra tính tương thích thứ nguyên và loại bỏ rủi ro trước khi chốt hợp đồng.

### 2.2. Ngân Sách Không Giới Hạn & Vòng Lặp Khám Phá (Unbounded Budget & ReAct Loop)

- **Unbounded Budget Policy**: Không giới hạn số lượng token và số lượt tool-calling cho bước này vì đây là khâu cốt lõi quyết định chất lượng alpha.
- **Trần bảo vệ vòng lặp (Safety Loop Cap)**: Đặt trần kỹ thuật tối đa **6 rounds tool-calling**. Nếu sau 6 rounds mà Agent chưa chốt, hệ thống tự động tổng hợp các trường được inspect có điểm phù hợp cao nhất để tránh treo tiến trình.

---

## 3. Ranh Giới Ngữ Cảnh và Cấu Trúc Dữ Liệu (Contracts & Schemas)

### 3.1. Context Truyền Vào Cho DataCartographerAgent (Input Payload)
Context gửi cho Agent phải tuyệt đối sạch, 100% tiếng Anh kỹ thuật định lượng, tuân thủ LLM_PROMPT_RULES.md:

```json
{
  "research_hypothesis": {
    "title": "Option-Validated Analyst Consensus Revision Drift",
    "statement": "In the US TOP3000 universe, equities exhibiting strong upward sell-side consensus earnings revisions...",
    "economic_mechanism": "Sell-side analysts adjust annual consensus earnings forecasts with sluggishness...",
    "target_atomic_concepts": [
      "Current sell-side consensus earnings per share forecast",
      "Prior period consensus earnings per share forecast",
      "Twenty-day implied volatility skew",
      "Daily equity trading volume",
      "Total common shares outstanding",
      "Market capitalization"
    ],
    "holding_horizon_days": 15
  },
  "allocation_contract": {
    "allocated_datasets": ["analyst4", "option8", "pv1"],
    "target_categories": ["Analyst", "Option", "Price Volume"]
  },
  "runtime_environment": {
    "target_universe": "TOP3000",
    "market_delay": 1,
    "min_required_coverage": 0.65
  },
  "empirical_saturation_feedback": {
    "saturated_field_clusters": ["adv20 + volume + parkinson_volatility_10 (Tested 3 times, Sharpe <= 0.20)"]
  }
}
```

### 3.2. Cấu Trúc Dữ Liệu Đầu Ra (Output Schema Contract)
Sau khi kết thúc quá trình khám phá bằng tool, Agent phải trả về một JSON object có cấu trúc nghiêm ngặt (Pydantic model DataCartographyContract):

```json
{
  "cartography_status": "COMPLETED",
  "reasoning_summary": "Comprehensive coverage of all 3 hypothesis pillars with balanced liquidity and tail risk controls.",
  "mapped_concepts": [
    {
      "concept_name": "Analyst Consensus Earnings Revisions",
      "selected_fields": [
        "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
        "eps_previous_estimate_value"
      ],
      "rationale": "Captures current consensus mean alongside prior estimate to compute revision velocity."
    },
    {
      "concept_name": "Implied Volatility Tail Skew",
      "selected_fields": [
        "implied_volatility_mean_skew_20"
      ],
      "rationale": "Measures 20-day options skew to confirm market makers are not bidding up downside protection."
    },
    {
      "concept_name": "Trading Volume & Normalization",
      "selected_fields": [
        "volume",
        "sharesout",
        "cap"
      ],
      "rationale": "Provides raw trading turnover normalized by capital base."
    }
  ],
  "final_selected_fields": [
    "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
    "eps_previous_estimate_value",
    "implied_volatility_mean_skew_20",
    "volume",
    "sharesout",
    "cap"
  ],
  "suggested_grouping_field": "subindustry"
}
```

---

## 4. Tác Động Hệ Thống & Kế Hoạch Nghiệm Thu (Impact & Verification)

### 4.1. Lợi ích Đột phá:
1. **Khớp 100% với Giả thuyết**: Do chính LLM tự suy luận và tự tra cứu trường theo từng khái niệm, chấm dứt hoàn toàn tình trạng thiếu hụt biến số.
2. **Đơn giản hóa Triệt để Mã Nguồn**: Loại bỏ hàng nghìn dòng code heuristic, regex cắt cụt và so khớp chuỗi trong context_compiler.py và fields.py.
3. **Mở rộng Vô hạn**: Tự động tương thích với bất kỳ dataset mới nào trong tương lai.

### 4.2. Tiêu chí Nghiệm thu:
1. Có bộ unit test độc lập kiểm chứng cả 4 tools hoạt động chính xác với BrainCatalog.
2. Mocking ReAct loop xác nhận Agent tự động gọi tool nhiều vòng và trả về đúng schema DataCartographyContract.
3. Đo lường trên thực tế: 100% các khái niệm trong giả thuyết đều có trường dữ liệu tương ứng trong final_selected_fields.
