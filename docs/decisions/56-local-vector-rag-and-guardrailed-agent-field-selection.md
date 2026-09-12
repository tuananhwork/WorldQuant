# Quyết định Kiến trúc 56: Nâng cấp Cơ chế Chọn Datafields bằng Local Dense Vector RAG, Bảo vệ Group Anchor và Agent Reranking có Ràng buộc (Guardrails)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-12  
**Tác giả / Agent:** Prime Agent (`architecture-lead`)  
**Phạm vi tác động:** `src/brain_research/application/context_compiler.py`, `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/application/generation.py`, `src/brain_research/agents/alpha_agent.py`, `src/brain_research/domain/catalog_data.py`

---

## 1. Bối cảnh & Lý do thay đổi (Context & Drivers)

Trong cơ chế hiện tại, việc trích xuất danh sách trường dữ liệu (`selected_prompt_fields`) dựa chủ yếu vào sự kết hợp giữa **Lọc cứng Metadata (Hard Scope Gate)**, **Từ điển Ánh xạ Ý niệm Kinh tế (Static Proxy Dictionary & Theme Taxonomy Mapping)**, và **Chấm điểm BM25/Lexical Overlap + RRF**. 

Dù cơ chế hiện tại hoạt động ổn định và chính xác về mặt kỹ thuật, việc kiểm toán hệ thống cho thấy 2 hạn chế lớn:

1. **Phụ thuộc vào Từ điển Rules Thủ công (Static Proxy Dictionary Overhead)**:
   - Các giả thuyết kinh tế trừu tượng (ví dụ: *"Capital efficiency and asset utilization divergence"* hay *"Analyst earnings revision momentum"*) yêu cầu hệ thống phải duy trì các bảng ánh xạ tĩnh `APPROVED_PROXIES` và `THEME_CATEGORY_MAPPING` để dẫn đường cho BM25.
   - Khi có các thuật ngữ hoặc khái niệm kinh tế mới xuất hiện trong bài báo nghiên cứu ngoại vi, BM25 thuần túy không nhận diện được quan hệ ngữ nghĩa tiềm ẩn (implicit semantic equivalence) giữa giả thuyết và tên/mô tả của datafield.

2. **Thiếu Khả năng Lý luận Ngữ cảnh khi Chọn Trường (Contextual Field Reasoning)**:
   - Thuật toán RRF hiện tại sắp xếp danh sách trường dựa trên điểm Overlap/Rank cố định mà không đánh giá được sự phối hợp tổng thể giữa các trường trong cùng một bộ tín hiệu (Alpha Signal Set).

**Giải pháp phê duyệt**: Chuyển đổi kiến trúc chọn datafields sang mô hình **Local Dense Vector RAG kết hợp Agent Reranking**, nhưng được bọc kín bởi **Hard Metadata Scope Gate**, **Bảo vệ Group Anchor** và **Stem Deduplication** để loại bỏ triệt để các rủi ro làm hỏng AST Validator hay làm tăng tỷ lệ Candidate Duplicate.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Hệ thống thống nhất phê duyệt **Mô hình 3 Tầng Hybrid (Hybrid 3-Stage Pipeline)** để chọn Datafields theo Giả thuyết Nghiên cứu:

```
[Hypothesis Packet & Mechanism]
              │
              ▼
┌──────────────────────────────────────────────────────────────┐
│ Giai đoạn 1: Scope Gate & Hybrid Retrieval (Dense + Sparse)   │
│ 1. Hard Scope Gate: Lọc Region, Delay, Universe, License,    │
│    Coverage Threshold & Excluded Fields Decoupling.          │
│ 2. Local Dense Vector Search: Embed(Hypothesis) qua Local    │
│    Text Embedding (như BGE-M3 / E5) truy vấn Vector DB.       │
│ 3. Sparse BM25 Search: Tìm exact tokens & Group catalog names. │
│ 4. Reciprocal Rank Fusion (RRF): Tổng hợp Dense + Sparse      │
│    tạo Candidate Pool Top-50 fields.                         │
└──────────────────────────────┬───────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│ Giai đoạn 2: Quota, Stem Dedup & Anchor Injection            │
│ 1. Mandatory Group Gate: Ép buộc chèn Top 2 Group Fields     │
│    (subindustry / sector) để bảo toàn tương thích Unit/AST. │
│ 2. Canonical Fundamental Anchor: Giữ tối thiểu 2 trường      │
│    nền tảng chuẩn hóa (ROIC, ROA, Sales, PE...).              │
│ 3. Metric Stem Deduplication: Giới hạn tối đa 2 biến thể    │
│    trên cùng một gốc Metric Stem (`_metric_stem`).            │
└──────────────────────────────┬───────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│ Giai đoạn 3: Guardrailed Agent Reranker                      │
│ 1. Input: Top 30-40 Processed Fields + Hypothesis Context.    │
│ 2. LLM Reranking Agent: Đánh giá logic kinh tế & độ hữu ích. │
│ 3. Structured Output Constraint: Bắt buộc tuân thủ hạn ngạch  │
│    Theme (Alt Data >= 50% cho Alt Theme, PV >= 60% cho PV).  │
│ 4. Final Selection: Trả về Top 15-25 datafields tối ưu nhất.  │
└──────────────────────────────────────────────────────────────┘
```

---

## 3. Quy tắc Kỹ thuật & Cấu trúc Hợp đồng (Technical & Safety Rules)

### Quy tắc 1: Bảo toàn Hard Metadata Scope Gate (Phát biểu Quyết định 36 & 49)
- Bộ truy vấn Vector DB tuyệt đối **KHÔNG** được tự động loại bỏ các tiêu chuẩn cứng (Region, Delay, Universe, License, Min Coverage).
- Nếu Vector Search trả về field vi phạm `universe` hoặc `license`, field đó sẽ bị loại lập tức tại Giai đoạn 1 trước khi đưa vào Pool Reranking.

### Quy tắc 2: Bảo vệ Trường Nhóm (Group Fields Protection Guarantee)
- Do mô hình Dense Vector Embedding thường chấm điểm similarity thấp cho các trường nhóm (`subindustry`, `industry`, `sector`) so với các giả thuyết tài chính phức tạp, Giai đoạn 2 **bắt buộc phải tiêm (inject) ít nhất 1–2 Group Fields** vào tập ứng viên gửi cho Agent Reranker.
- Điều này bảo đảm không xảy ra vi phạm AST Unit Mismatch khi Alpha Agent sinh biểu thức neutralization hoặc group rank.

### Quy tắc 3: Khử trùng lặp theo Stem (Stem Deduplication)
- Trước khi truyền sang Agent Reranker, tập candidate phải qua hàm lọc `_metric_stem()`.
- Không cho phép quá 2 field trùng Metric Stem (ví dụ: `anl1_capex`, `anl2_capex`, `anl3_capex`) xuất hiện đồng thời trong Top-$K$, ưu tiên giữ lại các Canonical Fundamental Fields.

### Quy tắc 4: Thẩm định Agent Reranker bằng Schema Chặt chẽ (Structured Output Reranking)
- Agent Reranker hoạt động dưới hợp đồng JSON Schema nghiêm ngặt (`SemanticFieldSelection`).
- Phải đảm bảo tỷ lệ phân bổ trường (Thematic-Adaptive Quotas):
  * **Alternative Theme**: Fields dữ liệu thay thế $\ge 50\%$, Price/Volume $\ge 20\%$, Group $\ge 15\%$ (max 2), Fundamental Anchor $\ge 15\%$.
  * **Pure Price/Volume Theme**: Price/Volume $\ge 60\%$, Group $\ge 20\%$, Fundamental Anchor $\ge 15\%$, Alt Data $\le 10\%$.

---

## 4. Tác động Hệ thống & Quản trị Rủi ro (System Impact & Mitigation)

| Rủi ro / Điểm nghẽn | Mức độ | Cơ chế Kiểm soát & Khắc phục |
| :--- | :--- | :--- |
| **Độ trễ Local Embedding & Vector DB** | Trung bình | Sử dụng Local Embedding Model mỏng nhẹ (như `bge-small-en-v1.5` hoặc `all-MiniLM-L6-v2`) kết hợp In-Memory / Local Vector Index (Chroma/FAISS/sqlite-vss) với thời gian query $< 20	ext{ms}$. |
| **Bất định kết quả Rerank (Nondeterminism)** | Thấp | Thiết lập `temperature = 0.0` cho Agent Reranker và áp dụng bộ đệm (Deterministic Caching) cho cùng một `hypothesis_hash`. |
| **Bỏ sót Group Fields** | Cao | Bắt buộc tiêm (Inject) Group Fields ở Giai đoạn 2 trước khi Rerank. |
| **Phát sinh Chi phí LLM API** | Thấp | Agent Reranker chỉ nhận Top 30 candidate fields rút gọn (chỉ gồm `name`, `category`, `description` ngắn), giúp tiết kiệm $80\%$ token footprint. |

---

## 5. Tiêu chuẩn Nghiệm thu & Kiểm thử (Acceptance Criteria)

1. **Unit Test Coverage ($\ge 80\%$)**:
   - `test_local_vector_rag_field_retrieval.py`: Kiểm thử việc kết hợp Dense Vector Search và BM25 cho kết quả RRF chính xác.
   - `test_group_field_injection_guarantee.py`: Đảm bảo luôn có ít nhất 1 Group Field trong kết quả cuối cùng dù Vector DB không xếp hạng cao.
   - `test_agent_reranker_schema_and_quotas.py`: Đảm bảo Agent Reranker tuân thủ JSON Schema và phân bổ hạn ngạch đúng theo chủ đề.

2. **Kiểm tra An toàn Pipeline**:
   - Chạy toàn bộ test suite hiện tại (`uv run pytest tests/unit -m "not slow" -q`) đảm bảo không làm vỡ các hợp đồng preflight và AST Validator.

---

## 6. Nhật ký Thay đổi (Changelog)

- **2026-09-12**: Phê duyệt thiết kế Quyết định Kiến trúc 56. Thiết lập Mô hình 3 Tầng Hybrid (Dense-Sparse Vector RAG + Group Anchor Injection + Guardrailed Agent Reranker).
