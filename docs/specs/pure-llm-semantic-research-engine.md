# Đặc tả Kỹ thuật — Động Cơ Nghiên Cứu Định Lượng Thuần LLM và Vòng Lặp Khử Trùng Lặp Ngữ Nghĩa

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Mục tiêu:** Quy định cấu trúc dữ liệu, hợp đồng giao tiếp (contracts), thuật toán tính tương đồng ngữ nghĩa vector, và quy trình điều phối vòng lặp phản hồi trực giao cho phân hệ nghiên cứu định lượng tự động thuần LLM.  
**Nguồn tham chiếu:**
- `docs/decisions/63-pure-llm-semantic-dedup-research-engine.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `src/brain_research/domain/memory.py`
- `src/brain_research/adapters/vector_store.py`
**Assumption:**
- Hệ thống sử dụng mô hình nhúng ngữ nghĩa (Dense Sentence Embedding) kết hợp thuật toán Cosine Similarity để so khớp ý tưởng nghiên cứu với các thực thể trong Database.
- Toàn bộ prompt giao tiếp với LLM tuân thủ 100% tiếng Anh kỹ thuật và không chứa bất kỳ công thức mẫu (sample alpha) nào.
**Câu hỏi mở:** Ngưỡng Cosine Similarity tối ưu cho phép giữa 0.75 và 0.82 có cần điều chỉnh động theo từng Factor Theme hay không.  
**Người/agent tạo:** Prime Quant Architect  
**Change log:** 2026-09-21 — Khởi tạo đặc tả kỹ thuật cho động cơ Pure-LLM Research.

---

## 1. Phạm vi & Hợp đồng Dữ liệu (Scope & Data Contracts)

### 1.1. Model Dữ liệu Đầu ra của LLM Research Generator
LLM sinh ra đối tượng `LLMResearchIdea` theo schema JSON nghiêm ngặt:

```python
class LLMResearchIdea(StrictModel):
    anomaly_name: str = Field(
        description="Concise academic title of the market anomaly or quantitative factor thesis"
    )
    factor_category: str = Field(
        description="Factor category (e.g., FUNDAMENTAL_EFFICIENCY, ANALYST_SENTIMENT, ORDER_FLOW, VOLATILITY_SKEW)"
    )
    economic_rationale: str = Field(
        description="Economic intuition explaining why this mispricing persists"
    )
    market_mechanism: str = Field(
        description="Specific behavioral, structural, or liquidity mechanism driving the signal"
    )
    expected_direction: Literal["POSITIVE", "NEGATIVE"] = Field(
        default="POSITIVE",
        description="Expected directional return relationship with the formulated signal"
    )
    target_categories: list[str] = Field(
        default_factory=list,
        description="Target WorldQuant catalog categories (e.g. ['FUNDAMENTAL', 'ANALYST'])"
    )
    target_field_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords representing underlying financial measurements"
    )
    target_data_descriptions: list[str] = Field(
        default_factory=list,
        description="Natural language descriptions of required data fields for vector catalog lookup"
    )
    holding_horizon_days: int = Field(
        default=20,
        ge=1,
        le=252,
        description="Expected holding horizon in trading days"
    )
    falsification_criteria: list[str] = Field(
        default_factory=list,
        description="Empirical conditions under which the economic hypothesis is rejected"
    )
```

---

## 2. Thuật toán So khớp Ngữ nghĩa Đa tầng (Dual-Band Deduplication)

### 2.1. Vector Representation (Dense Embedding)
Mỗi ý tưởng nghiên cứu $i$ được biểu diễn thành chuỗi văn bản đặc trưng:
$$	ext{Signature}(i) = 	ext{anomaly\_name} \mathbin{\Vert} 	ext{economic\_rationale} \mathbin{\Vert} 	ext{market\_mechanism}$$

Vector nhúng $ec{v}_i \in \mathbb{R}^d$ được tính toán qua `compute_dense_embedding(Signature(i))` hoặc mô hình Transformer cục bộ.

### 2.2. Cosine Similarity Formula
Độ tương đồng ngữ nghĩa giữa ý tưởng ứng viên $C$ và một nghiên cứu lịch sử $H_k$ trong Database được xác định bởi:
$$	ext{Sim}(C, H_k) = rac{ec{v}_C \cdot ec{v}_{H_k}}{\|ec{v}_C\|_2 \|ec{v}_{H_k}\|_2}$$

Điểm tương đồng cực đại đối với toàn bộ tập lịch sử $\mathcal{H} = \{H_1, H_2, \dots, H_N\}$:
$$S_{max}(C) = \max_{H_k \in \mathcal{H}} 	ext{Sim}(C, H_k)$$

### 2.3. Quy tắc Đánh giá Trùng lặp
- **Trường hợp 1: $S_{max}(C) \le 0.78$** $\implies$ Ý tưởng đạt chuẩn **UNIQUE (Trực giao)**. Tiếp tục chuyển sang bước Feasibility Mapping và nạp vào LangGraph.
- **Trường hợp 2: $S_{max}(C) > 0.78$** $\implies$ Ý tưởng bị đánh giá **COLLISION (Trùng lặp)**. Kích hoạt vòng lặp phản hồi trực giao.

---

## 3. Vòng lặp Phản hồi Trực giao (Orthogonal Feedback Loop)

Khi phát hiện trùng lặp, hệ thống xây dựng payload phản hồi định lượng gửi lại cho LLM (với tối đa `max_retries = 4`):

```python
class OrthogonalFeedbackPayload(StrictModel):
    attempt: int
    max_retries: int
    max_similarity: float
    matched_anomaly_name: str
    matched_economic_rationale: str
    rejected_mechanisms: list[str]
    suggested_alternative_themes: list[str]
```

**Prompt Directive Mẫu (100% tiếng Anh chuẩn, không sample alpha):**
```
ORTHOGONAL QUANTITATIVE RESEARCH DIRECTIVE:
The previously generated research idea collided with existing database research (cosine similarity: {sim:.2f} > 0.78).
- Colliding Prior Thesis: '{matched_anomaly_name}'
- Colliding Mechanism: '{matched_mechanism}'

TASK: Formulate a distinct, structurally orthogonal research hypothesis.
Negative Constraints: Do NOT reuse mechanisms based on [{rejected_mechanisms}].
Explore under-researched alternative categories: [{suggested_alternative_themes}].
```

---

## 4. Ánh xạ Trường Dữ liệu Catalog (Catalog Feasibility Gate)

Sau khi ý tưởng đạt chuẩn Unique:
1. Hệ thống sử dụng `target_data_descriptions` và `target_field_keywords` để truy vấn vector store nội bộ (`search_vector_datafields`).
2. Lọc ra danh sách 15–20 trường dữ liệu có thật trong Catalog của WorldQuant (4,367 fields) có điểm liên quan ngữ nghĩa cao nhất.
3. Tạo đối tượng `ResearchPacket` hoàn chỉnh với các trường:
   - `claims`: Các luận điểm kinh tế được trích xuất từ rationale.
   - `target_categories`: Nhóm dữ liệu đã được xác thực trong catalog.
   - `target_field_keywords`: Danh sách trường dữ liệu thực tế.
   - `evidence_quality`: `SYNTHETIC_LLM_DEDUPLICATED`.

---

## 5. Kế hoạch Kiểm chứng & Tiêu chí Nghiệm thu (Verification & Acceptance)

1. **Unit Test Vector Deduplication:**
   - Tạo 2 ý tưởng tương tự nhau về ngữ nghĩa (ví dụ: PEAD vs Earnings Surprise Momentum) $\implies$ Hệ thống phải nhận diện $S > 0.78$ và từ chối.
   - Tạo 2 ý tưởng trực giao (ví dụ: Cash Flow Capex Efficiency vs Option Implied Volatility Skew) $\implies$ Hệ thống nhận diện $S < 0.70$ và chấp thuận.
2. **Unit Test Feedback Loop:**
   - Xác nhận vòng lặp thử lại tối đa 4 lần và truyền đúng negative constraints.
3. **Integration Test LangGraph:**
   - `_research_agent` khởi tạo `ResearchPacket` từ LLM thành công mà không gọi mạng ngoài, chuyển trơn tru sang `hypothesis_agent` và `expression_agent`.
