# Đặc tả kỹ thuật: Khắc phục Toán tử Densify, Phân loại Lỗi Simulation & Xử lý Graceful Orphaned Experiments

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Đặc tả chi tiết kỹ thuật cho 3 cải tiến quan trọng trong pipeline nghiên cứu alpha WorldQuant BRAIN: (1) Chuẩn hóa hợp đồng toán tử 'densify' và bổ sung quy tắc kiểm tra AST Unit tĩnh; (2) Phân định chuẩn mực mã lỗi Simulation giữa lỗi cú pháp/unit phía server và lỗi timeout kết nối; (3) Xử lý dứt điểm cảnh báo rác từ các bản ghi thực nghiệm mồ côi (orphaned experiments) và cung cấp công cụ dọn dẹp cơ sở dữ liệu.  
**Nguồn tham chiếu:**
- `src/brain_research/domain/alpha.py` (ExpressionCompiler, AST parser & validator)
- `src/brain_research/domain/unit_validation.py` (Unit validation facade)
- `src/brain_research/domain/catalog_data.py` (Operators and Fields Catalog)
- `src/brain_research/adapters/direct_api.py` (Simulation Polling & Error Handling)
- `src/brain_research/graph/autonomous.py` (Autonomous Multi-fidelity Workflow)
- `src/brain_research/persistence/runtime.py` (Research Memory & Experiment Storage)
- `docs/decisions/worldquant-brain-densify-unit-validation-and-simulation-error-resilience.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Assumption:**
- WorldQuant BRAIN backend quy định toán tử `densify(group)` chỉ chấp nhận vector phân nhóm rời rạc (`Unit[Group:1]`) như `subindustry`, `sector`, `exchange`, `country`, `market`.
- Dữ liệu tài chính ma trận liên tục (fundamental continuous matrices như `pe`, `fn_accrued_liab`, `close`) khi cần lấp đầy dữ liệu thiếu bắt buộc phải sử dụng `ts_backfill(x, d)` hoặc `group_backfill(x, group)`.
- Phản hồi HTTP 400 hoặc `status='ERROR'` từ WorldQuant API là lỗi tất định (deterministic failure) của candidate, không mang tính bất định về hạ tầng như timeout.
**Câu hỏi mở:**
- Khi dọn dẹp `ExperimentRecord` mồ côi, hệ thống nên xóa cứng (hard delete) hay đánh dấu cờ `is_orphaned=True` để bảo toàn tính toàn vẹn chuỗi thời gian phân tích? (Đặc tả chọn hỗ trợ cả hai: filter graceful khi nạp và CLI purge dọn dẹp triệt để).
**Người/agent tạo:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
**Change log:** 2026-09-07 — Khởi tạo đặc tả kỹ thuật toàn diện cho 3 vấn đề trọng tâm của pipeline.

---

## 1. Phạm vi & Mục tiêu Kỹ thuật

Tài liệu này đặc tả cấu trúc dữ liệu, thuật toán kiểm tra AST, quy trình chuyển trạng thái hữu hạn (FSM) và schema dọn dẹp cơ sở dữ liệu cho 3 hạng mục:

1. **Vấn đề 1: Chuẩn hóa Toán tử 'densify' & Static AST Unit Validation**
   - Sửa đổi `catalog_data.py`: `densify(group)` với `Unit[Group:1]`, ví dụ `densify(subindustry)`.
   - Bổ sung chỉ dẫn prompt: Bắt buộc dùng `ts_backfill(x, d)` / `group_backfill(x, group)` cho fundamental data.
   - Bổ sung chốt chặn AST Static Validation: Từ chối `densify(<continuous_matrix>)` ngay từ local, tiết kiệm quota API.

2. **Vấn đề 2: Phân định Lỗi Simulation & Loop Resilience**
   - Tách biệt Server Error (`status='ERROR'`/400) khỏi Timeout hạ tầng.
   - Chuyển trạng thái candidate -> `REJECTED_EARLY` / `FAILED`, lưu chi tiết thông báo lỗi vào memory phản hồi.
   - Cho phép Autonomous Loop tiếp tục xử lý các candidate tiếp theo mà không bị kẹt ở `UNKNOWN_EXTERNAL_RESULT` hay `NEEDS_REVIEW`.

3. **Vấn đề 3: Graceful Memory Loading & Database Orphan Sanitizer**
   - `load_research_memory()`: Khử cảnh báo log spam khi `outerjoin` thiếu `CandidateRecord`.
   - Gán cấu trúc fallback chuẩn mực (`expression="UNKNOWN"`, `is_orphaned=True`).
   - Cung cấp migration & CLI command: `purge_orphaned_experiments()` dọn dẹp sạch cơ sở dữ liệu.

---

## 2. Đặc tả Chi tiết Hạng mục 1: Hợp đồng Toán tử 'densify' & AST Unit Validation

### 2.1. Bản chất Kỹ thuật của Toán tử 'densify'
- Trong hệ thống WorldQuant BRAIN FastExpr, `densify` là toán tử chuyển đổi ma trận nhóm thưa (sparse group classification) thành ma trận dày (dense cross-sectional mask).
- **Đầu vào hợp lệ:** Biến định danh nhóm rời rạc có đơn vị ngữ nghĩa `Unit[Group:1]` (thuộc danh mục Classification/Group như `subindustry`, `sector`, `industry`, `exchange`, `country`, `market`).
- **Đầu vào không hợp lệ:** Biến số thực liên tục có đơn vị ma trận `Unit[]`, `USD`, `Ratio`, `Percent` (như `pe`, `fn_accrued_liab`, `close`, `returns`, `volume`).
- **Quy tắc lấp đầy dữ liệu ma trận (Fundamental Backfill Rule):**
  - Lấp đầy theo chuỗi thời gian (time-series forward fill): Sử dụng `ts_backfill(x, d)` với số ngày nhìn lại `d`.
  - Lấp đầy theo nhóm chéo (cross-sectional group backfill): Sử dụng `group_backfill(x, group)`.

### 2.2. Sửa đổi Metadata Catalog & Context Compiler
1. **Cập nhật `src/brain_research/domain/catalog_data.py`:**
```python
# Sửa đổi bản ghi densify:
{
    "name": "densify",
    "category": "Grouping",
    "min_args": 1,
    "max_args": 1,
    "signature": "densify(group)",
    "description": (
        "Densifies sparse group classification vectors into full cross-sectional group masks. "
        "Contract: Input must be a group identifier (Unit[Group:1], e.g., subindustry, sector, exchange). "
        "For forward-filling continuous fundamental or matrix fields, use ts_backfill(x, d) or group_backfill(x, group)."
    ),
    "example": "densify(subindustry)",
    "input_units": ["Group"],
    "output_unit": "Group",
}
```

2. **Cập nhật Prompt Context Compiler (`src/brain_research/application/context_compiler.py` & `generation.py`):**
- Thêm quy tắc tường minh trong Operator Guidance:
  > *"CRITICAL OPERATOR CONTRACT: 'densify(group)' ONLY accepts discrete group classification fields (e.g. subindustry, sector, exchange) with Unit[Group:1]. NEVER use densify() on continuous financial fields (pe, fn_accrued_liab, close). To backfill fundamental or sparse financial matrices, ALWAYS use 'ts_backfill(x, d)' or 'group_backfill(x, group)'."*

### 2.3. Quy tắc Kiểm tra Đơn vị AST Tĩnh (AST Unit Validation Rule)
Tại `src/brain_research/domain/alpha.py` trong hàm `_validate_cached` và `unit_validation.py`:
- Bổ sung quy tắc kiểm tra ngữ nghĩa cho toán tử `densify`:

```python
if token.value == "densify":
    if len(arguments) != 1:
        raise _semantic_failure(
            operator="densify",
            rule_code="ARITY_MISMATCH",
            message="operator 'densify' requires exactly 1 group operand",
            remediation="Use densify(group) where group is a categorical classification field.",
        )
    arg = arguments[0]
    arg_field = _single_field(arg.text)
    if arg_field is not None:
        field_meta = metadata.get(arg_field, ("unknown", (), None, None, None, None, None))
        field_type = str(field_meta[0] or "").lower()
        field_unit = str(field_meta[6] or "").lower()
        is_group_field = (
            field_type in {"group", "classification"}
            or "group" in field_unit
            or arg_field in {"subindustry", "sector", "industry", "exchange", "country", "market"}
        )
        if not is_group_field:
            raise _semantic_failure(
                field=arg_field,
                operator="densify",
                rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                message=(
                    f"operator 'densify' requires a group classification field (Unit[Group:1]), "
                    f"got continuous matrix field '{arg_field}' (type={field_type}, unit={field_unit})"
                ),
                remediation=(
                    f"Use 'ts_backfill({arg_field}, 250)' or 'group_backfill({arg_field}, subindustry)' "
                    f"for matrix backfilling, or pass a group field like 'densify(subindustry)'."
                ),
            )
```

---

## 3. Đặc tả Chi tiết Hạng mục 2: Phân định Lỗi Simulation & Loop Resilience

### 3.1. Phân loại Lỗi (Error Taxonomy)

| Loại lỗi | Nguyên nhân kích hoạt | Phân loại trạng thái | Hành vi hệ thống |
|---|---|---|---|
| **Server Rejection / Compile Error** | Server trả `status='ERROR'`, `FAILED`, HTTP 400 (Incompatible unit, syntax error, unknown token, runtime math error) | `ExternalOperationStatus.FAILED`<br>`CandidateStatus.REJECTED_EARLY` | Đánh dấu candidate thất bại, ghi nhận chi tiết lỗi vào reflection memory, cho phép autonomous loop chuyển tiếp ngay sang candidate kế tiếp. |
| **Timeout Kết nối / Bất định** | Quá deadline polling (`BrowserOperationTimeoutError`), đứt kết nối mạng giữa chừng, HTTP 504 | `ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT`<br>`RunStatus.UNKNOWN_EXTERNAL_RESULT` | Khóa luồng tự động để chờ Reconcile hoặc can thiệp thủ công, tuyệt đối không retry mù để tránh trùng lặp lệnh submit. |
| **Hết Quota / Giới hạn Tốc độ** | HTTP 429 hoặc cạn kiệt daily simulation quota | `RunStatus.RATE_LIMITED` | Tạm dừng (backoff) hoặc hoãn lại đến ngày giao dịch tiếp theo. |
| **Dừng Khẩn cấp / Pause** | Kích hoạt cờ `emergency_stop` hoặc `pause` | `RunStatus.BLOCKED` / `PAUSED` | Dừng an toàn tại ranh giới task. |

### 3.2. Chuyển đổi Trạng thái FSM (State Machine Contract)

1. **Khởi tạo & AST Guard:**
   - Candidate được sinh ra -> Gửi qua AST Validator.
   - Nếu vi phạm (ví dụ: `densify(pe)`) -> Đánh dấu ngay `CandidateStatus.REJECTED_EARLY`, không gửi request lên WorldQuant API, bảo toàn 100% quota.
2. **Gửi Simulation lên Server:**
   - Nếu server trả về `status='ERROR'` (ví dụ: lỗi biên dịch cú pháp hoặc đơn vị từ sàn):
     - `SimulationResult.status = ExternalOperationStatus.FAILED`
     - `Candidate.status = CandidateStatus.REJECTED_EARLY`
     - Ghi nhận thông báo lỗi vào feedback memory cho LLM phản tư (Reflection Loop).
     - **Quy trình Graph:** Giữ `RunStatus.RUNNING` và router chuyển sang candidate tiếp theo trong batch, không dừng run ở `UNKNOWN_EXTERNAL_RESULT`.
3. **Sự cố Timeout / Rớt mạng:**
   - Nếu hết hạn deadline mà server không phản hồi terminal status:
     - `SimulationResult.status = ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT`
     - `RunStatus.UNKNOWN_EXTERNAL_RESULT`
     - Tạm dừng để chạy probe reconcile hoặc yêu cầu human review.

---

## 4. Đặc tả Chi tiết Hạng mục 3: Graceful Memory Loading & Database Orphan Sanitizer

### 4.1. Hiện trạng & Nguyên nhân
- Khi cơ sở dữ liệu trải qua các đợt xóa dọn dẹp candidate cũ (prune / purge), các bản ghi `ExperimentRecord` có thể bị mất liên kết tới `CandidateRecord` tương ứng (`outerjoin` trả về `CandidateRecord is None`).
- Hàm `load_research_memory()` trong `src/brain_research/persistence/runtime.py` phát ra hàng nghìn dòng `logger.warning("Missing candidate join for historical experiment...")` gây ô nhiễm log nghiêm trọng và làm chậm chu kỳ đọc memory.

### 4.2. Hợp đồng Nạp Memory Dịu dàng (Graceful Fallback Contract)
Tại `load_research_memory()`:
1. Thay thế `logger.warning` bằng xử lý im lặng (`logger.debug`).
2. Khởi tạo đối tượng `cand_dict` fallback chuẩn xác với thuộc tính `is_orphaned: True`:

```python
if cand_rec is not None:
    cand_dict = {
        "candidate_id": cand_rec.candidate_id,
        "expression": cand_rec.expression,
        "fingerprint": cand_rec.fingerprint,
        "status": cand_rec.status,
        "lineage": cand_rec.lineage or [],
        "is_orphaned": False,
    }
else:
    logger.debug(
        "Orphaned experiment record encountered: experiment_id=%s, candidate_id=%s",
        exp_rec.experiment_id,
        exp_rec.candidate_id,
    )
    cand_dict = {
        "candidate_id": exp_rec.candidate_id,
        "expression": "UNKNOWN",
        "fingerprint": f"fp-orphan-{exp_rec.candidate_id}",
        "status": "ORPHANED",
        "lineage": [],
        "is_orphaned": True,
    }
```

### 4.3. Công cụ Dọn dẹp DB: Migration & Sanitizer CLI
1. **Hàm Sanitizer trong Repository (`src/brain_research/persistence/runtime.py`):**
```python
def purge_orphaned_experiments(self) -> int:
    """Xóa bỏ các bản ghi ExperimentRecord không còn tồn tại trong bảng CandidateRecord."""
    with Session(self.engine) as session:
        subquery = select(CandidateRecord.candidate_id)
        stmt = delete(ExperimentRecord).where(
            ExperimentRecord.candidate_id.not_in(subquery)
        )
        result = session.execute(stmt)
        session.commit()
        return int(result.rowcount or 0)
```

2. **Lệnh CLI trong `main.py`:**
```bash
# Kiểm tra và dọn dẹp các bản ghi mồ côi
uv run python main.py prune-orphaned-experiments --dry-run
uv run python main.py prune-orphaned-experiments --confirm
```

---

## 5. Tiêu chí Chấp nhận (Acceptance Criteria)

1. **AC-1 (Densify AST Rule):** Biểu thức `densify(pe)` hoặc `densify(fn_accrued_liab)` phải bị chặn ngay tại `ExpressionCompiler.validate()` với mã lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`. Biểu thức `densify(subindustry)` hoặc `ts_backfill(pe, 250)` phải vượt qua static validation thành công.
2. **AC-2 (Catalog & Prompt Accuracy):** Catalog và context compiler hiển thị đúng signature `densify(group)`, ví dụ `densify(subindustry)`, và chỉ dẫn rõ ràng việc dùng `ts_backfill` cho continuous matrices.
3. **AC-3 (Error Classification):** Khi API trả về `status='ERROR'`, candidate được gán trạng thái `REJECTED_EARLY` / `FAILED`, Run trạng thái `RUNNING` và Autonomous loop tự động chạy tiếp candidate sau. Chỉ khi timeout thực sự mới gán `UNKNOWN_EXTERNAL_RESULT`.
4. **AC-4 (Graceful Memory & DB Cleanup):** `load_research_memory()` không phát sinh bất kỳ dòng log warning nào khi gặp bản ghi orphaned. Lệnh `prune-orphaned-experiments` dọn dẹp chính xác các bản ghi mồ côi trong cơ sở dữ liệu.

---

## 6. Rủi ro & Phương án Giảm thiểu

| Rủi ro | Mức độ | Phương án Giảm thiểu |
|---|---|---|
| Chặn nhầm trường nhóm mới chưa được gắn nhãn `group` trong catalog | Trung bình | Bổ sung fallback kiểm tra tên trường (`subindustry`, `sector`, `industry`, `exchange`, `country`, `market`) và mở rộng danh sách nhóm trong catalog sync. |
| Xóa nhầm dữ liệu experiment đang cần để phân tích lịch sử | Thấp | Cung cấp cờ `--dry-run` hiển thị số lượng bản ghi trước khi xóa; mặc định `load_research_memory()` chỉ cô lập chứ không ép buộc xóa. |

---

## 7. Điều kiện Rollback & Dừng khẩn cấp
- Nếu quy tắc AST Unit từ chối sai các toán tử phân nhóm hợp lệ trong môi trường production, có thể khôi phục lại logic kiểm tra qua biến cờ cấu hình `WQB_STRICT_UNIT_VALIDATION=false`.
- Nếu quá trình dọn dẹp cơ sở dữ liệu gặp lỗi khóa bảng (table lock) trên SQLite/Postgres, transaction tự động rollback toàn bộ và giữ nguyên trạng thái cũ.
