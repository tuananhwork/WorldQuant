# Kế hoạch nâng cấp expression_agent

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-11  
**Mục tiêu:** Loại bỏ prompt priming và magic defaults khỏi FASTEXPR generation, đồng thời bổ sung các cổng kiểm tra diversity, semantic validity và hypothesis fidelity sau bước biên dịch.

## Nguồn tham chiếu
- docs/dev_rules/LLM_PROMPT_RULES.md
- Audit Langfuse traces: 75e79efb924cab2c83d334149b55d227, a46bd699ba97936125b0024dd07825cb, 1a3e45a3bce14e10b3b4f47888b41aee
- src/brain_research/application/generation.py
- src/brain_research/application/context_compiler.py
- src/brain_research/agents/alpha_agent.py

## Phạm vi
- Prompt assembly cho expression generation và các context/retrieval path có thể đưa formula_patterns hoặc exact expressions vào LLM context.
- Operator rendering chỉ phát signature/arity động từ catalog, không serialize numeric defaults.
- Generation post-processing: AST topology/field-category diversity, semantic/economic validity và expression-level hypothesis fidelity.
- Không thay đổi ownership của SA5 đối với semantic field retrieval/field selection; chỉ thêm contract kiểm tra coverage và tiêu thụ metadata đã chọn.

## Giả định
- ExpressionCompiler là nguồn xác thực FASTEXPR syntax/operator contracts.
- Catalog field/operator metadata hiện hành có category, name và arity/signature.
- Hypothesis, mechanism và target keywords là context tin cậy được truyền vào generation.
- Diversity/semantic gates phải fail closed cho candidate không đủ thông tin, nhưng không làm thay đổi retrieval algorithm của SA5.

## Acceptance criteria
1. Không còn exact sample formulas, denominator guard examples, formula blacklist, decorrelation directives hoặc raw formula_patterns trong system/user prompt gửi LLM.
2. De-correlation feedback chỉ dùng AST fingerprints/abstract descriptors và correlation metadata; không chứa expression text.
3. Prompt operator contracts chỉ nêu operator name và arity/signature từ catalog; không render các default literals như 0.01, 1.0, 3, 5.
4. Prompt giữ selected_prompt_fields động; generation ghi nhận target-concept coverage và loại/đánh dấu batch thiếu coverage.
5. Có metric/gate diversity dựa trên AST topology và field categories, không chỉ string uniqueness.
6. Sau STATIC_VALID có semantic/economic validation tối thiểu: độ sâu AST, lookback/horizon tương thích, field/operator category hợp lệ, và các biểu thức rỗng/constant-risk bị loại.
7. Có expression-level hypothesis fidelity check dựa trên target concepts/selected fields; kết quả được ghi trong usage/rejections.
8. Các đường dẫn context/retrieval không đưa ResearchPacket.formula_patterns vào query, prompt fields hoặc prompt body.
9. Các lệnh ruff và compileall mục tiêu hoàn tất với exit code 0.

## Kế hoạch thực hiện
1. Cập nhật context compiler để bỏ formula patterns, thay exact correlation text bằng fingerprint/descriptors, và render operator signatures không default literals. Dependency: catalog API.
2. Cập nhật generation prompt để generic/structure-agnostic; bỏ archetype/cross-dataset mandate và formula examples. Dependency: bước 1.
3. Bổ sung các helper gate trong alpha/generation cho AST topology, field categories, semantic validity và hypothesis fidelity. Dependency: ExpressionCompiler.
4. Chạy lint/compileall; kiểm tra prompt strings bằng grep và unit smoke tests nếu có.

## Rủi ro
- Gate quá chặt có thể làm giảm số candidate hợp lệ; cần ghi rõ rejection reason và fallback không được đưa sample formulas.
- Catalog thiếu metadata có thể làm semantic gate không quyết định được; khi đó dùng trạng thái UNKNOWN, không suy diễn pass.
- Việc bỏ formula patterns có thể làm giảm decorrelation signal; fingerprint abstract descriptor vẫn giữ thông tin topology.

## Điều kiện rollback / dừng
- Dừng nếu compiler hiện tại không cung cấp AST/operator metadata cần thiết và phải mở rộng contract trước.
- Rollback riêng commit thay đổi prompt/gates nếu tỷ lệ candidate hợp lệ giảm mạnh hoặc test contract hiện hữu fail; không khôi phục exact formulas/raw formula patterns vào prompt.

## Ngoài phạm vi
- Không sửa retrieval ranking/semantic field selection logic thuộc SA5.
- Không thay đổi schema ResearchPacket.formula_patterns hoặc xóa dữ liệu lưu trữ lịch sử; chỉ cấm sử dụng chúng trong prompt/query generation paths.
- Không thay đổi simulation/submission policy.

## Câu hỏi mở
- Ngưỡng diversity/semantic gate production nên được hiệu chỉnh bằng EvaluationPolicy sau khi có baseline mới (TBD).

## Người/agent tạo
- DeepSeek Harness delegated audit agent

## Change log
- 2026-09-11 — Tạo kế hoạch remediation từ audit Langfuse và yêu cầu phối hợp SA5.
