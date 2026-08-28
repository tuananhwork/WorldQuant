# Đặc tả Kỹ thuật — WorldQuant BRAIN Pipeline Visualizer & Management Dashboard

**Trạng thái:** DRAFT — Đặc tả Kiến trúc Giao diện, Hợp đồng API & Trực quan hóa Đồ thị

**Ngôn ngữ tài liệu:** Tiếng Việt

**Tài liệu liên quan:** 
- docs/prds/worldquant-brain-ui-dashboard.md
- docs/prds/worldquant-brain-alpha.md
- docs/specs/worldquant-brain-system-architecture.md
- docs/specs/worldquant-brain-alpha-state-contract.md
- docs/specs/worldquant-brain-alpha-adapter-contracts.md

**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Quy định kiến trúc kỹ thuật chi tiết của hệ thống Frontend, định nghĩa các hợp đồng API REST, giao thức Server-Sent Events (SSE), cấu trúc dữ liệu cho đồ thị React Flow và các thành phần giao diện quản trị.
**Nguồn tham chiếu:** Kiến trúc LangGraph trong src/brain_research/graph/autonomous.py, FastAPI control plane trong src/brain_research/api.py, và mô hình dữ liệu trong src/brain_research/domain/models.py.
**Assumption:** 
- Frontend được phát triển bằng TypeScript + React/Next.js sử dụng thư viện @xyflow/react để vẽ DAG.
- Backend FastAPI mở rộng thêm các endpoints SSE và query dữ liệu hỗ trợ giao diện mà không làm thay đổi logic nghiệp vụ cốt lõi.
**Câu hỏi mở:**
- Sử dụng SSE (Server-Sent Events) đơn hướng hay WebSocket hai chiều. Đề xuất: SSE là tối ưu vì luồng cập nhật tiến trình chỉ truyền 1 chiều từ server -> client, còn các lệnh điều khiển dùng chuẩn REST POST.
**Người/agent tạo:** AI Assistant
**Change log:**
- 2026-08-27 — Khởi tạo tài liệu đặc tả kỹ thuật cho UI Dashboard & Visualizer.

---

## 1. Kiến trúc Tổng thể Hệ thống Frontend & Giao tiếp

```text
+-----------------------------------------------------------------------------+
|                            TRINH DUYET (FRONTEND)                           |
|  - Next.js 15 / React 19 + TypeScript                                       |
|  - State Management: TanStack Query (Server State) + Zustand (UI State)     |
|  - Graph Canvas: @xyflow/react (React Flow)                                 |
|  - Visual Charts: Apache ECharts + TradingView Lightweight Charts           |
|  - Styling & Component: Tailwind CSS + shadcn/ui                            |
+----------------------+-------------------------------+----------------------+
                       | HTTP REST (Controls & Query)  ^ Server-Sent Events (SSE)
                       v                               | (Real-time Transitions)
+------------------------------------------------------+----------------------+
|                            BACKEND (FASTAPI API)                            |
|  - FastAPI Control Plane (src/brain_research/api.py)                        |
|  - Real-time Event Broadcaster (Async Queue / InMemory PubSub)              |
|  - DomainStateRepository & Audit Query (src/brain_research/persistence/)    |
+--------------------------------------+--------------------------------------+
                                       |
+--------------------------------------v--------------------------------------+
|                    TIEN TRINH THUC THI (LANGGRAPH RUNTIME)                  |
|  - Autonomous Graph Nodes & Traced State Transitions                         |
|  - Checkpointer (PostgreSQL / SQLite)                                       |
+-----------------------------------------------------------------------------+
```

---

## 2. Hợp đồng API REST (REST API Contracts)

### 2.1. Đồ thị & Cấu trúc Workflow
- **`GET /api/workflow/graph`**
  - **Mục tiêu:** Trả về cấu trúc tĩnh của LangGraph (danh sách nodes, vị trí bố cục layout, và danh sách edges) để khởi tạo canvas React Flow.
  - **Response Schema:**
```json
{
  "nodes": [
    { "id": "load_policy", "type": "policyNode", "label": "Load Policy", "layer": 0 },
    { "id": "load_catalog", "type": "catalogNode", "label": "Load Catalog", "layer": 1 },
    { "id": "research_agent", "type": "agentNode", "label": "Research Agent", "layer": 2 },
    { "id": "research_manager", "type": "managerNode", "label": "Research Manager", "layer": 3 },
    { "id": "hypothesis_agent", "type": "agentNode", "label": "Hypothesis Agent", "layer": 4 },
    { "id": "planner_agent", "type": "plannerNode", "label": "Planner Agent", "layer": 5 },
    { "id": "expression_agent", "type": "agentNode", "label": "Expression Generator", "layer": 6 },
    { "id": "static_validate", "type": "validationNode", "label": "AST Validation", "layer": 7 },
    { "id": "dedupe", "type": "validationNode", "label": "Deduplication", "layer": 8 },
    { "id": "browser_simulate", "type": "simulationNode", "label": "BRAIN Simulation", "layer": 9 },
    { "id": "evaluate", "type": "evaluationNode", "label": "Quant Evaluation", "layer": 10 },
    { "id": "analyze", "type": "analysisNode", "label": "Experiment Analysis", "layer": 11 },
    { "id": "research_decision", "type": "decisionNode", "label": "Research Decision", "layer": 12 },
    { "id": "submit_preflight", "type": "safetyNode", "label": "Submit Preflight", "layer": 13 },
    { "id": "browser_submit", "type": "submissionNode", "label": "Submit Alpha", "layer": 14 },
    { "id": "reconcile", "type": "safetyNode", "label": "Reconciliation", "layer": 15 },
    { "id": "persist_memory", "type": "storageNode", "label": "Persist Memory", "layer": 16 }
  ],
  "edges": [
    { "id": "e_start_policy", "source": "__start__", "target": "load_policy" },
    { "id": "e_policy_catalog", "source": "load_policy", "target": "load_catalog" },
    { "id": "e_catalog_research", "source": "load_catalog", "target": "research_agent" },
    { "id": "e_research_manager", "source": "research_agent", "target": "research_manager" },
    { "id": "e_manager_hypo", "source": "research_manager", "target": "hypothesis_agent" },
    { "id": "e_hypo_planner", "source": "hypothesis_agent", "target": "planner_agent" },
    { "id": "e_planner_expr", "source": "planner_agent", "target": "expression_agent" },
    { "id": "e_expr_validate", "source": "expression_agent", "target": "static_validate" },
    { "id": "e_validate_dedupe", "source": "static_validate", "target": "dedupe" },
    { "id": "e_dedupe_simulate", "source": "dedupe", "target": "browser_simulate" },
    { "id": "e_simulate_evaluate", "source": "browser_simulate", "target": "evaluate" },
    { "id": "e_evaluate_analyze", "source": "evaluate", "target": "analyze" },
    { "id": "e_analyze_decision", "source": "analyze", "target": "research_decision" },
    { "id": "e_decision_preflight", "source": "research_decision", "target": "submit_preflight" },
    { "id": "e_decision_mutate", "source": "research_decision", "target": "static_validate", "style": "dashed", "animated": true },
    { "id": "e_decision_hypo", "source": "research_decision", "target": "hypothesis_agent", "style": "dashed", "animated": true },
    { "id": "e_preflight_submit", "source": "submit_preflight", "target": "browser_submit" },
    { "id": "e_submit_reconcile", "source": "browser_submit", "target": "reconcile" },
    { "id": "e_reconcile_persist", "source": "reconcile", "target": "persist_memory" },
    { "id": "e_persist_end", "source": "persist_memory", "target": "__end__" }
  ]
}
```

### 2.2. Trực quan hóa Phả hệ Alpha (Alpha Lineage)
- **`GET /api/runs/{run_id}/lineage/{candidate_id}`**
  - **Mục tiêu:** Lấy toàn bộ cây gia phả tiến hóa của một Alpha cụ thể.
  - **Response Schema:**
```json
{
  "candidate_id": "cand-9f8a2b-v3",
  "hypothesis_id": "hyp-momentum-volatility-gap",
  "root_candidate_id": "cand-9f8a2b",
  "current_expression": "ts_rank(close / ts_mean(close, 20), 10)",
  "lineage_path": ["cand-9f8a2b", "plan-opt-window-12", "cand-9f8a2b-v2", "plan-add-norm", "cand-9f8a2b-v3"],
  "history": [
    {
      "version": 1,
      "candidate_id": "cand-9f8a2b",
      "expression": "close / ts_mean(close, 20)",
      "sharpe": 1.15,
      "fitness": 0.85,
      "status": "EVALUATED",
      "rejection_reasons": ["LOW_SHARPE"]
    },
    {
      "version": 2,
      "candidate_id": "cand-9f8a2b-v2",
      "expression": "ts_rank(close / ts_mean(close, 20), 5)",
      "sharpe": 1.42,
      "fitness": 1.10,
      "status": "EVALUATED",
      "rejection_reasons": ["HIGH_TURNOVER"]
    },
    {
      "version": 3,
      "candidate_id": "cand-9f8a2b-v3",
      "expression": "ts_rank(close / ts_mean(close, 20), 10)",
      "sharpe": 1.88,
      "fitness": 1.65,
      "status": "VALIDATED",
      "rejection_reasons": []
    }
  ]
}
```

### 2.3. Kho Tri thức & Bài học Nghiên cứu
- **`GET /api/memory/findings`**
  - **Query Params:** `limit=50`, `category=rejection|opportunity`
  - **Response Schema:**
```json
{
  "total_findings": 12,
  "findings": [
    {
      "finding_id": "find-01",
      "hypothesis_id": "hyp-reversal-volume",
      "observation": "Toan tu ts_rank ket hop truong volume tren Universe TOP3000 gay Turnover > 85%",
      "recommendation": "Tang tham so lookback cua ts_rank tu 5 len >= 20 ngay hoac su dung group_rank",
      "created_at": "2026-08-27T10:15:00Z",
      "evidence_count": 8
    }
  ]
}
```

### 2.4. Danh mục Đầu tư & Ma trận Tương quan
- **`GET /api/portfolio/summary`**
  - **Response Schema:**
```json
{
  "total_alphas": 5,
  "alphas": [
    { "alpha_id": "alpha-001", "name": "Short-term Reversal Vol", "sharpe": 1.92, "turnover": 0.35, "weight": 0.25 },
    { "alpha_id": "alpha-002", "name": "Analyst Sentiment Gap", "sharpe": 2.10, "turnover": 0.18, "weight": 0.35 }
  ],
  "correlation_matrix": {
    "labels": ["alpha-001", "alpha-002"],
    "matrix": [
      [1.0, 0.12],
      [0.12, 1.0]
    ]
  }
}
```

---

## 3. Giao thức Sự kiện Thời gian thực (Server-Sent Events - SSE)

Endpoint: **`GET /api/runs/{run_id}/stream`**

### 3.1. Cấu trúc Gói tin Event
Mỗi sự kiện truyền qua SSE tuân theo định dạng chuẩn:
```text
event: <EVENT_TYPE>
data: <JSON_PAYLOAD>
```

### 3.2. Các Loại Sự kiện Chi tiết

#### 1. `node_start` — Node bắt đầu thực thi
```json
{
  "event": "node_start",
  "run_id": "run-20260827-01",
  "iteration_id": "iter-001",
  "node": "browser_simulate",
  "timestamp": "2026-08-27T14:30:00.123Z",
  "input_summary": {
    "candidate_id": "cand-9f8a2b",
    "expression": "ts_rank(close / ts_mean(close, 20), 10)"
  }
}
```

#### 2. `node_complete` — Node hoàn thành thành công
```json
{
  "event": "node_complete",
  "run_id": "run-20260827-01",
  "iteration_id": "iter-001",
  "node": "browser_simulate",
  "duration_ms": 1420,
  "status": "SUCCEEDED",
  "audit_event": {
    "stage": "browser_simulate",
    "event": "SIMULATION_COMPLETED",
    "event_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
  },
  "metrics": {
    "sharpe": 1.88,
    "fitness": 1.65,
    "turnover": 0.28,
    "margin": 0.0015
  }
}
```

#### 3. `node_blocked` — Node bị chặn bởi chính sách / lỗi
```json
{
  "event": "node_blocked",
  "run_id": "run-20260827-01",
  "iteration_id": "iter-001",
  "node": "static_validate",
  "reason": "INVALID_OPERATOR",
  "details": "Toan tu ts_custom_unknown khong nam trong danh muc BrainCatalog",
  "status": "BLOCKED"
}
```

#### 4. `quota_update` — Cập nhật hạn ngạch hệ thống
```json
{
  "event": "quota_update",
  "daily_simulations_used": 42,
  "daily_simulations_limit": 100,
  "duration_budget_seconds_left": 14200
}
```

---

## 4. Đặc tả Thành phần Giao diện (React Flow Canvas)

### 4.1. Phân loại Custom Node Types
Trong React Flow, mỗi node trong LangGraph được ánh xạ thành một Custom Component riêng:

1. **`PolicyNode`**: Hiển thị cấu hình chính sách, trạng thái `AUTONOMOUS_SUBMIT_ENABLED`.
2. **`AgentNode`**: Hiển thị tác nhân LLM sinh biểu thức / trích xuất ý tưởng (kèm tên model và token usage).
3. **`ValidationNode`**: Hiển thị trạng thái kiểm tra AST cú pháp, check trùng lặp fingerprint.
4. **`SimulationNode`**: Hiển thị trạng thái giao tiếp Direct API, thanh loading khi đang polling server WorldQuant.
5. **`EvaluationNode`**: Hiển thị mini-badge các chỉ số Sharpe, Fitness, Turnover và nhãn Pass/Fail.
6. **`DecisionNode`**: Thể hiện các nhánh rẽ: Mutate, Refine Hypothesis, Promote hay Terminate.

### 4.2. Trạng thái Màu sắc & Hiệu ứng (Design Tokens)

| Trạng thái | Viền & Nền (Border / Background) | Icon & Badge | Hiệu ứng Animation |
| :--- | :--- | :--- | :--- |
| **IDLE** | Border: `zinc-700`, Bg: `zinc-900` | Dot xám | Tĩnh |
| **RUNNING** | Border: `blue-500`, Bg: `blue-950/40` | Spinner xanh | Viền phát sáng nhấp nháy (`pulse`) |
| **SUCCEEDED** | Border: `emerald-500`, Bg: `emerald-950/40` | Checkmark xanh lá | Tĩnh |
| **BLOCKED / FAILED** | Border: `rose-500`, Bg: `rose-950/40` | X-mark đỏ | Tĩnh |
| **RATE_LIMITED** | Border: `amber-500`, Bg: `amber-950/40` | Đồng hồ vàng | Tĩnh |

---

## 5. Thiết kế Bảo mật & Kiểm soát Rủi ro (Security Controls)

1. **Nguyên tắc Không phơi nhiễm Secret (Zero Secret Exposure):**
   - Không có bất kỳ API nào trả về `WORLDQUANT_PASSWORD`, `WORLDQUANT_COOKIE` hay `OPENAI_API_KEY`.
   - Toàn bộ log và state payload hiển thị trên UI đều được xử lý qua hàm `redact_state()` ở backend trước khi gửi đi.
2. **Xác nhận 2 bước cho Tác vụ Nguy hiểm (Two-step Modal Confirmation):**
   - **Emergency Stop:** Yêu cầu bấm xác nhận trên Dialog Modal đỏ với cảnh báo rõ ràng.
   - **Policy Approval (Bật quyền Submit):** Yêu cầu gõ chữ xác nhận hoặc toggle có cảnh báo tác động tài khoản thật.
3. **Tự động Phục hồi Kết nối (Resilient SSE Client):**
   - Client tự động thử lại (Exponential Backoff từ 1s đến 30s) khi ngắt kết nối.
   - Khi kết nối lại, client gọi `GET /runs/{run_id}` để đồng bộ toàn vẹn state hiện tại trước khi tiếp tục nhận stream.

---

## 6. Tiêu chí Chấp thuận Kỹ thuật (Technical Acceptance Criteria)

- [ ] **TAC-1 (Type Safety):** 100% mã nguồn TypeScript của UI không có lỗi Type Check (`tsc --noEmit` pass không cảnh báo).
- [ ] **TAC-2 (SSE Performance):** Trình duyệt render mượt mà 60 FPS khi nhận 10 sự kiện SSE/giây mà không gây giật lag canvas React Flow.
- [ ] **TAC-3 (State Synchronization):** Dữ liệu hiển thị trên Node Drawer khớp 100% với JSON trong bảng `RunRecord.state_json` tại backend.
- [ ] **TAC-4 (Audit Hash Traceability):** Mọi sự kiện `node_complete` hiển thị trên UI đều có thể copy mã băm SHA-256 để đối chiếu với database.
