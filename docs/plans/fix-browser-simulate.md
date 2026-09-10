# Kế hoạch sửa browser_simulate và telemetry

- Trạng thái: DRAFT — implementation plan
- Ngày cập nhật: 2026-09-10
- Mục tiêu: Chuẩn hóa trạng thái graph/external simulation và tăng khả năng audit Langfuse mà không thay đổi auth hoặc anti-bot safeguards.
- Nguồn tham chiếu: ba Langfuse traces 75e79efb924cab2c83d334149b55d227, a46bd699ba97936125b0024dd07825cb, 1a3e45a3bce14e10b3b4f47888b41aee; tracing.py; autonomous.py; workflow.py; models.py; AI_DOCUMENT_RULES.md.
- Giả định: SimulationResult đã có execution_mode và error_code; GraphState là dict contract backward-compatible; correlation chỉ capture khi source có giá trị.
- Câu hỏi mở: adapter nào chịu trách nhiệm cuối cùng cho browser/UI post-action verification; có cần migration state hay chỉ telemetry field?
- Người/agent tạo: DeepSeek Harness audit agent
- Change log: 2026-09-10 — tạo kế hoạch từ audit ba Langfuse traces.

## Phạm vi

### Trong phạm vi
- Tách graph_status khỏi simulation_status; không dùng RUNNING cho hai nghĩa.
- Xuất execution_mode: SIMULATED, REAL, UNKNOWN_EXTERNAL_RESULT trong Langfuse.
- Xuất typed error_code và reason cho UNKNOWN_EXTERNAL_RESULT.
- Metric-quality gate/flag cho SUCCEEDED nhưng fitness thiếu và metrics số toàn 0.
- Capture portfolio_correlation/self_correlation và values/checks dùng cho CONCENTRATED_WEIGHT.
- Kiểm tra, bảo toàn identity/post-action verification hiện có.
- Không bypass CAPTCHA, MFA, consent, rate limits hoặc anti-bot safeguards.

### Ngoài phạm vi
- Không đổi auth/session/cookie renewal, policy thresholds hoặc pass/fail thresholds.
- Không đổi Direct API/browser polling protocol nếu chưa có contract evidence.
- Không đổi candidate ID double dash trong slice này; chỉ sửa khi chứng minh backward-compatible.

## Contract thực hiện

1. Node output bổ sung graph_status và simulation_status; giữ status cũ cho persistence/backward compatibility.
2. execution_mode lấy từ typed SimulationResult, không suy diễn từ external_id.
3. UNKNOWN_EXTERNAL_RESULT xuất error_code/reason khi source có; không đoán nguyên nhân khi thiếu.
4. Success + fitness null + mọi numeric metrics bằng 0 phải có metrics_quality hoặc metrics_extraction_suspect; không coi là metric-complete.
5. Evaluate telemetry xuất correlation numeric và raw checks khi source tồn tại.
6. Giữ identity check, evidence refs và mọi anti-bot/auth gate.

## Acceptance criteria

- Mỗi browser simulation observation có graph_status, simulation_status, execution_mode.
- UNKNOWN observations có error_code/reason khi adapter cung cấp; không log secrets.
- All-zero/null metrics có quality flag hoặc rejection rõ ràng.
- Evaluate telemetry có portfolio/self correlation và checks khi dữ liệu tồn tại.
- Identity verification và UNKNOWN-to-reconcile route không thay đổi.
- Candidate ID double dash được giữ nguyên vì chưa có evidence an toàn để đổi.
- Ruff và compileall trên files sửa exit code 0.

## Dependencies
- SimulationResult.execution_mode/error_code, ExternalOperationStatus, GraphState serialization, evaluation scorecard/risk summary/check payloads.

## Rủi ro và giảm thiểu
- Backward compatibility: giữ status cũ, chỉ bổ sung fields.
- False-positive metric flag: chỉ flag khi fitness thiếu và mọi numeric metrics hiện có bằng 0.
- Information leakage: chỉ log typed error/reason và numeric checks; không log cookies/headers/raw auth.
- Anti-bot: auth/anti-bot exceptions tiếp tục halt/gate.

## Rollback / stop conditions
- Rollback nếu mất execution_mode, error_code, evidence_refs, identity check hoặc route UNKNOWN-to-reconcile.
- Dừng nếu ruff/compileall fail không sửa được trong surgical diff.
- Dừng nếu downstream không chấp nhận fields mới; chuyển fields mới vào metadata tương thích.
- Không rollback auth/anti-bot safeguards hiện hữu.

## Kế hoạch kiểm chứng
1. Sửa tracing extraction, sau đó graph output/status ở autonomous/workflow.
2. Capture correlation và typed unknown reason chỉ từ source hiện có.
3. Chạy uv run ruff check trên các file sửa.
4. Chạy uv run python -m compileall -q trên các file sửa.
5. Audit diff và xác nhận candidate ID double dash vẫn giữ nguyên.