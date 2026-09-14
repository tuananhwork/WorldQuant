# Quy trình Kiến trúc: Research Quality Gate, Evidence Dossier Seam và Quyền Từ chối của Hypothesis Planner (Research Validator & Hypothesis Refusal Architecture)

- **Trạng thái**: PROPOSED / Sẵn sàng Triển khai
- **Ngày cập nhật**: 2026-09-14
- **Mục tiêu**: Thiết lập chốt kiểm soát chất lượng nghiên cứu (`Research Validator`) đứng giữa `Research Agent` và `Hypothesis Agent`; tuyệt đối cấm sinh giả thuyết trực tiếp từ `ResearchPacket` thô; chuẩn hóa `Evidence Dossier` làm giao thức trung gian duy nhất; và trao quyền từ chối sinh giả thuyết (`INSUFFICIENT_EVIDENCE`) cho `Hypothesis Planner` để kích hoạt luồng khôi phục nghiên cứu mục tiêu (`Research Recovery`).
- **Nguồn tham chiếu**:
  - `docs/decisions/40-hypothesis-system-overhaul-and-multi-source-diversity.md`
  - `docs/decisions/58-multi-hypothesis-funnel-and-evolutionary-refinement-pipeline.md`
  - `docs/specs/worldquant-brain-lean-research-and-hypothesis-pipeline.md`
  - `docs/specs/worldquant-brain-llm-driven-hypothesis-and-falsifiable-contract.md`
  - `src/brain_research/application/hypothesis_planning.py`
  - `src/brain_research/application/pipeline_contracts.py`
  - `src/brain_research/graph/autonomous.py`
- **Assumptions**:
  - `ResearchAgent` cào dữ liệu từ các nguồn uy tín (arXiv, FRED, SEC, OECD) nhưng chất lượng văn bản thô có tính bất định cao (nhiễu, thiếu claim định lượng, hoặc không tương thích với data catalog).
  - Đưa thông tin thô chưa qua lọc vào LLM Hypothesis Agent làm tăng nguy cơ sinh "hallucinated / dummy hypotheses", lãng phí token và tài nguyên simulation trên sàn WorldQuant Brain.
  - Phân định rõ ràng trách nhiệm giữa thu thập (Research), kiểm định chất lượng (Validator), đóng gói bối cảnh (Dossier), và lập luận giả thuyết kinh tế (Hypothesis Planner).
- **Câu hỏi mở**:
  - Ngưỡng tối thiểu số lượng `claims` hợp lệ và độ tươi dữ liệu (`as_of` timestamp) ở bước `Research Validator` là bao nhiêu để vừa đảm bảo chất lượng vừa không làm nghẽn pipeline?
  - Cần tối đa bao nhiêu vòng lặp `Research Retry` trước khi chuyển trạng thái sang `EXHAUSTED` và kích hoạt xoay vòng chủ đề (theme rotation)?
- **Người/agent tạo**: Agent / Architect
- **Change log**: 2026-09-14 — Khởi tạo văn bản đề xuất kiến trúc Research Validator, Evidence Dossier Seam, Hypothesis Refusal và Research Recovery.

---

## 1. Bối cảnh & Vấn đề Kỹ thuật Hiện tại (Current State Assessment)

### 1.1 Vấn đề Rác đầu vào & Bắt buộc Sinh Giả thuyết (Forced Generation Dilemma)
1. **Thiếu Chốt Kiểm soát Chất lượng Nghiên cứu Thô**:
   - Hiện tại, `ResearchAgent` thu thập dữ liệu và trả về `ResearchPacket`. Packet này được chuyển trực tiếp tới `hypothesis_agent`.
   - Mặc dù hệ thống có `ResearchSourceGate` ở tầng downstream, nhưng ở bước tiếp nhận ban đầu, `hypothesis_agent` vẫn đọc các trường văn bản thô từ `ResearchPacket`. Khi dữ liệu cào nghèo nàn hoặc chứa thông tin nhiễu, không có lớp lọc ngăn chặn trước khi gọi LLM.
2. **Hypothesis Agent bị Ép Sinh Giả thuyết (Forced Hypothesis Generation)**:
   - Trong luồng hiện tại, ngoại trừ trường hợp `ResearchPacket is None`, `hypothesis_agent` bắt buộc phải sinh ra một `ResearchHypothesis` (thông qua LLM hoặc fallback logic).
   - Khi bằng chứng cào được không đủ cơ sở kinh tế hoặc không thể ánh xạ sang các trường dữ liệu trong catalog, việc ép LLM sinh giả thuyết dẫn đến các "giả thuyết ngụy tạo / lặp lại" (tautological / hallucinated hypotheses). Các giả thuyết này sau đó đi qua toàn bộ pipeline (Expression, AST Validation, Simulation) gây lãng phí lớn tài nguyên tính toán và quota API.
3. **Thiếu Luồng Khôi phục Nghiên cứu Mục tiêu (Targeted Research Recovery)**:
   - Khi giả thuyết không sinh được hoặc bị từ chối downstream, hệ thống không có phản hồi ngược (feedback loop) để chỉ rõ "đang thiếu bằng chứng gì" nhằm yêu cầu `ResearchAgent` đi cào bổ sung đúng trường thông tin còn thiếu.

---

## 2. Kiến trúc Đề xuất (Proposed Architecture & Design)

### 2.1 Sơ đồ Luồng Công việc Tổng thể (LangGraph Pipeline Topology)

```
                    ┌─────────────────────────┐
                    │      Research Agent     │
                    └────────────┬────────────┘
                                 │ Raw ResearchPacket
                                 ▼
                    ┌─────────────────────────┐
                    │    Research Validator   │
                    └────────────┬────────────┘
                                 │
                   ┌─────────────┴─────────────┐
                   │                           │
                [PASS]                      [FAIL]
                   │                           │
                   ▼                           ▼
    ┌──────────────────────────────┐ ┌──────────────────────────┐
    │  Materialize Evidence Dossier│ │    Failure Diagnosis     │
    └──────────────┬───────────────┘ └─────────────┬────────────┘
                   │ Compact Dossier               │ Actionable Failure Reason
                   ▼                               ▼
    ┌──────────────────────────────┐ ┌──────────────────────────┐
    │      Hypothesis Planner      │ │      Research Retry      │
    └──────────────┬───────────────┘ └─────────────┬────────────┘
                   │                               │
        ┌──────────┴──────────┐                    │ Re-query / Strategy Shift
        │                     │                    │
   [GENERATE]       [INSUFFICIENT_EVIDENCE]        │
        │                     │                    │
        ▼                     └─────────┐          │
┌───────────────┐                       ▼          ▼
│  Expression   │            ┌──────────────────────────┐
│     Agent     │            │    Research Recovery     │ (Check max_retries:
└───────────────┘            └─────────────┬────────────┘  if exceeded -> EXHAUSTED)
                                           │ Targeted Search Gap
                                           └───────► (Loop back to Validator)
```

---

## 3. Nguyên tắc & Quy định Kiến trúc Chi tiết

### 3.1 Quy tắc Bắt buộc: "Không Sinh Giả thuyết từ Raw Research"
- **Định nghĩa Raw Research**: Chuỗi văn bản thô, HTML rác, đoạn LaTeX chưa lọc, disclaimer, metadata chưa kiểm duyệt trong `ResearchPacket`.
- **Nguyên tắc cô lập (Context Isolation)**:
  - `Hypothesis Planner` **TUYỆT ĐỐI KHÔNG** tiếp nhận `ResearchPacket` thô.
  - Thành phần duy nhất mà `Hypothesis Planner` được phép đọc là `Evidence Dossier` — một cấu trúc dữ liệu bất biến, nhỏ gọn, các claim đã được gán `claim_id` cố định (`claim-1`, `claim-2`), có `content_hash` và `as_of` timestamp hợp lệ.

### 3.2 Trách nhiệm & Tiêu chí Đánh giá của `Research Validator`
Node `Research Validator` nằm ở vị trí trung gian giữa `Research Agent` và `Hypothesis Planner`, thực hiện kiểm tra khắt khe theo các tiêu chí:

1. **Claim Quantifiability & Density**: Packet phải chứa tối thiểu $N \ge 1$ claim định lượng rõ ràng với `source_tier` nằm trong danh mục uy tín (`official-macro`, `academic-arxiv`, `sec-filing`, `oecd`).
2. **Catalog & Data Field Alignment**: Các từ khóa/thực thể trong packet phải có khả năng ánh xạ tối thiểu sang danh mục trường dữ liệu (data fields) trong catalog của hệ thống (Equity / Macro / Analyst).
3. **Temporal Hygiene & Non-Tautology**: Dữ liệu cào không được cũ quá thời hạn quy định và không được trùng lặp hoàn toàn với các cơ chế đã bị bác bỏ trong `ResearchMemory`.

**Kết quả của Validator**:
- `PASS`: Chuyển packet sang hàm `build_evidence_dossier()` để tạo `Evidence Dossier` chuẩn hóa và đẩy sang `Hypothesis Planner`.
- `FAIL`: Chuyển sang `Failure Diagnosis` kèm lý do lỗi cụ thể (`INSUFFICIENT_CLAIMS`, `UNCATALOGED_ENTITIES`, `EXPIRED_SOURCE`).

### 3.3 Vòng lặp Khôi phục Nghiên cứu (`Failure Diagnosis` & `Research Retry`)
Khi `Research Validator` trả về `FAIL`:
1. **Failure Diagnosis**: Phân tích lý do thất bại của packet.
2. **Research Retry**: Điều chỉnh chiến lược tìm kiếm (mở rộng keyword, đổi provider từ arXiv sang FRED/SEC, hoặc xoay chiều chủ đề).
3. **Kiểm tra Giới hạn Retries (`MAX_RESEARCH_RETRIES`)**:
   - Nếu `research_retry_count < MAX_RETRIES` (mặc định = 3): Đẩy request tìm kiếm lại sang `Research Agent` / `Research Validator`.
   - Nếu vượt quá giới hạn: Đánh nhãn trạng thái `EXHAUSTED`, ghi nhận audit log và kết thúc vòng lặp an toàn (`persist_memory` / chuyển theme kế tiếp).

### 3.4 Quyền Từ chối của Hypothesis Planner (`INSUFFICIENT_EVIDENCE`)
`Hypothesis Planner` được trao quyền chủ động từ chối phát hành giả thuyết khi bằng chứng trong `Evidence Dossier` không đủ sức thuyết phục về mặt logic kinh tế.

**Hai đầu ra chính của `Hypothesis Planner`**:
1. `GENERATE`: Khi bối cảnh kinh tế hợp lý, có mối quan hệ nhân quả rõ ràng, và trích dẫn đầy đủ `supporting_claim_ids`. Trả về `CanonicalHypothesisCard` + `ResearchHypothesis`.
2. `INSUFFICIENT_EVIDENCE`: Khi bằng chứng trong Dossier còn mơ hồ, mâu thuẫn hoặc thiếu mối liên kết nhân quả. Trả về `ResearchGapRequest` nêu rõ các thông tin còn thiếu (ví dụ: "Cần bằng chứng về độ trễ phản ứng của lợi nhuận với Analyst Revisions").

**Luồng `Research Recovery`**:
- Tiếp nhận `ResearchGapRequest` từ `Hypothesis Planner`.
- Kích hoạt truy vấn tìm kiếm mục tiêu (Targeted Research Query) chỉ tập trung vào khoảng trống thông tin được chỉ định.
- Kết quả cào bổ sung được chuyển lại `Research Validator` để thẩm định lại.

---

## 4. Ảnh hưởng tới Contracts và LangGraph State

### 4.1 Cập nhật GraphState Model (`src/brain_research/graph/state.py`)
Bổ sung các trường thông tin theo dõi luồng Validator và Refusal:
- `research_validation_result`: `dict[str, Any] | None` — Lưu kết quả kiểm định chất lượng research (`status`: PASS/FAIL/EXHAUSTED, `reason`, `claims_count`).
- `evidence_dossier`: `dict[str, Any] | None` — Payload JSON đại diện cho `EvidenceDossier`.
- `hypothesis_plan_action`: `str | None` — `"GENERATE"` hoặc `"INSUFFICIENT_EVIDENCE"`.
- `research_gap_requests`: `list[dict[str, Any]]` — Danh sách yêu cầu bổ sung bằng chứng.
- `research_retry_count`: `int` — Số lần retry cào lại nghiên cứu (mặc định 0).

### 4.2 Cập nhật Pipeline Contracts (`src/brain_research/application/pipeline_contracts.py`)
- Định nghĩa class `ResearchValidator`:
  ```python
  class ResearchValidationResult(StrictModel):
      status: Literal["PASS", "FAIL", "EXHAUSTED"]
      reason: str
      validated_claims_count: int = 0
      missing_requirements: list[str] = Field(default_factory=list)

  class ResearchValidator:
      def validate(self, packet: ResearchPacket | None, catalog: DataCatalog | None) -> ResearchValidationResult:
          ...
  ```
- Định nghĩa class `HypothesisPlannerResult`:
  ```python
  class HypothesisPlannerResult(StrictModel):
      action: Literal["GENERATE", "INSUFFICIENT_EVIDENCE"]
      hypothesis: ResearchHypothesis | None = None
      card: CanonicalHypothesisCard | None = None
      gap_request: ResearchGapRequest | None = None
      reason: str = ""
  ```

---

## 5. Ưu điểm, Rủi ro & Chiến lược Giảm thiểu (Trade-offs & Mitigation)

| Tiêu chí | Trước khi Tái cấu trúc | Sau khi Tái cấu trúc (Kiến trúc Mới) |
|---|---|---|
| **Lọc Rác Đầu vào** | Không có (Raw packet đi thẳng vào prompt) | `Research Validator` lọc khắt তীরে ngay từ đầu |
| **Quyền của Hypothesis** | Bắt buộc sinh hypothesis (nguy cơ hallucination) | Có quyền trả về `INSUFFICIENT_EVIDENCE` và yêu cầu bổ sung bằng chứng |
| **Bảo vệ LLM Context** | Prompt chứa rác nhị phân / HTML thô | Cấm Raw Research; chỉ dùng `Evidence Dossier` chuẩn hóa |
| **Tiết kiệm Chi phí** | Lãng phí token & simulation quota cho rác | Dừng sớm ngay từ bước Validator / Refusal nếu thiếu bằng chứng |
| **Tính Truy xuất Lineage** | Mơ hồ, khó kiểm chứng claim | 100% Hypothesis phải trích dẫn ID claim từ Dossier |

### Rủi ro & Cách Giảm thiểu:
1. **Rủi ro Nghẽn lặp (Infinite Retry Loop)**:
   - *Giảm thiểu*: Ép trần `MAX_RESEARCH_RETRIES = 3`. Khi vượt quá, hệ thống đánh nhãn `EXHAUSTED`, ghi nhận audit log và kết thúc vòng lặp an toàn để chuyển sang chủ đề khác.
2. **Rủi ro Validator Quá Khắt khe (Over-strict Validation)**:
   - *Giảm thiểu*: Cấu hình tiêu chí linh hoạt dựa trên `ResearchGoal` và nguồn dữ liệu; hỗ trợ các quy tắc kiểm tra nới lỏng theo từng cấp độ (`source_tier`).

---

## 6. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. **Chốt kiểm duyệt**: 100% `ResearchPacket` phải qua `Research Validator` trước khi sinh `Evidence Dossier`. Không có packet thô nào đi trực tiếp tới `Hypothesis Planner`.
2. **Cấm Raw Research**: `Hypothesis Planner` từ chối xử lý nếu không có `Evidence Dossier` được đóng gói hợp lệ.
3. **Quyền Từ chối**: Khi `Evidence Dossier` thiếu các yếu tố cốt lõi (cơ chế kinh tế hoặc từ khóa tương thích catalog), `Hypothesis Planner` trả về `INSUFFICIENT_EVIDENCE` và kích hoạt luồng `Research Recovery`.
4. **Giới hạn Lặp**: Luồng `Research Retry` tuân thủ đúng giới hạn `MAX_RESEARCH_RETRIES` và không bao giờ gây lặp vô tận.
5. **Kiểm thử**: Tất cả các unit test và integration test đạt 100% pass rate (`uv run pytest tests/unit -m "not slow" -q`).
