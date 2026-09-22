# Quyết định Kiến trúc 70: Chuyển Dịch Sang Hệ Thống Harness Thuần LLM Quyết Định Tiến Hóa Alpha (Pure-LLM Dual-Agent Evolution Harness Architecture)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Bãi bỏ toàn bộ cây quyết định `if-else` thủ công trong `decision_nodes.py`. Thiết lập mô hình tiến hóa Alpha thuần nhận thức 2 tầng (Dual-Agent Cognitive Loop: LLM Strategist / SynthesisReflection -> LLM Modeler / AlphaRefiner) — nơi hệ thống đóng vai trò duy nhất là bộ khung điều phối kỹ thuật (Harness), trao 100% quyền quyết định chiến lược và cấu trúc toán học tiến hóa Alpha cho LLM.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/69-alpha-conviction-amplification-and-anti-dilution-prompting.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:**
- `src/brain_research/domain/models.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `docs/decisions/README.md`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Sự Bất Cập Của Cây Quyết Định Thủ Công (Procedural If-Else Tree)**:
   - `decision_nodes.py` hiện tại chứa hơn 800 dòng code Python lồng ghép hàng chục điều kiện cơ học (`if cand_pnl_val > 1000000`, `if refinement_depth < max_depth`, `if detect_stagnation...`).
   - Cây quyết định này chỉ nhìn thấy các con số rời rạc mà không có trực giác tài chính, dẫn đến việc điều phối cứng nhắc, không thích ứng được với bản chất kinh tế đa dạng của các nhóm nhân tố (Option, Volume Shock, Fundamental Revisions).
2. **Nguyên Lý Nền Tảng: Hệ Thống Chỉ Đóng Vai Trò Harness**:
   - Hệ thống (Python Platform) phải lùi lại, đóng vai trò thuần túy là **Bộ khung thực thi (Harness)**: Quản lý máy trạng thái, kết nối API WorldQuant Brain, kiểm tra an toàn ngân sách, xác thực cú pháp AST tĩnh, và khử trùng lặp ngữ nghĩa.
   - Toàn bộ năng lực tư duy chiến lược, chẩn đoán điểm nghẽn, lựa chọn ứng viên để phát triển tiếp, và sửa đổi công thức phải do **front-line LLM tự quyết định 100%**.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Mô Hình Dual-Agent Cognitive Evolution Loop (Strategist $
ightarrow$ Modeler)
Tách biệt hoàn toàn pha **Tư Duy Chiến Lược (Reflection & Strategy)** khỏi pha **Hiện Thực Hóa Toán Học (Mathematical Modeling)**:

```
[Kết Quả Mô Phỏng & Toàn Bộ Lịch Sử Thử Nghiệm]
                       │
                       ▼
┌─────────────────────────────────────────────────────────────┐
│ 🧠 1. LLM STRATEGIST (SynthesisReflectionAgent)             │
├─────────────────────────────────────────────────────────────┤
│ • Tiếp nhận: Full Scorecard, Failed Checks, Lineage History │
│ • Suy luận: Phân tích cơ chế kinh tế & nguyên nhân gốc rễ   │
│ • Ra quyết định chiến lược (Pydantic Structured Output):    │
│   - Quyết định: DEEP_REFINE, PIVOT, JUMP, PROMOTE, ABANDON  │
│   - Chọn Target Candidate để phát triển (hỗ trợ Rollback)   │
│   - Chỉ lệnh chiến lược chi tiết cho Modeler                │
│   - Danh mục bẫy toán học cần tránh (Forbidden Motifs)      │
└──────────────────────────────┬──────────────────────────────┘
                               │
                               ▼ (Truyền Structured Directive)
┌─────────────────────────────────────────────────────────────┐
│ ⚙️ 2. LLM MODELER (AlphaRefinerAgent)                       │
├─────────────────────────────────────────────────────────────┤
│ • Tiếp nhận: Chỉ lệnh Chiến lược cụ thể từ LLM Strategist   │
│ • Thiết kế: 3–4 biểu thức FASTEXPR sắc bén, độc lập         │
└──────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ 🛡️ 3. PURE HARNESS (Python Compiler & Safety Guardrails)    │
├─────────────────────────────────────────────────────────────┤
│ • ExpressionCompiler: Kiểm tra cú pháp AST tĩnh             │
│ • Semantic Deduplication: Kiểm tra AST Fingerprint chống trùng│
│ • Hard Resource Caps: Bảo vệ trần ngân sách & Duration      │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 Bãi Bỏ Cây Quyết Định If-Else Trong `decision_nodes.py`
* Thay thế toàn bộ các nhánh điều hướng cứng nhắc bằng việc gọi trực tiếp `SynthesisReflectionAgent`.
* Máy trạng thái LangGraph chỉ làm nhiệm vụ thực thi quyết định mà LLM Strategist đưa ra.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Zero Procedural If-Else in Decision Routing)**: Toàn bộ việc lựa chọn hướng tiến hóa (`DEEP_REFINE`, `EXPLORATION_JUMP`, `NEW_HYPOTHESIS`, `PROMOTE`, `ABANDON`) do LLM Strategist quyết định.
2. **AC-2 (100% LLM Prompt Rules Compliance)**: Toàn bộ prompt của Strategist và Modeler là 100% Pure Standard English, không hardcode công thức mẫu.
3. **AC-3 (Deterministic Harness Invariance)**: Compiler AST và Semantic Deduplicator đóng vai trò chốt chặn kỹ thuật tĩnh, đảm bảo 0% lỗi cú pháp và 0% trùng lặp.
4. **AC-4 (Test Suite Pass Rate 100%)**: Toàn bộ unit tests và linter checks đạt 100% pass rate (`pytest`, `ruff`).
