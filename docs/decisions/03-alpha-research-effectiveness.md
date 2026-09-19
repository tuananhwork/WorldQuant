# Quyết định Kiến trúc 03: Nâng Cao Hiệu Quả Alpha Research

**Trạng thái:** PROPOSED
**Ngày cập nhật:** 2026-09-03
**Mục tiêu:** Thiết lập boundary để proxy, empirical evidence, hypothesis reasoning và memory không bị trộn.
**Nguồn tham chiếu:** ../plans/alpha-research-effectiveness.md; ../prds/worldquant-brain-alpha.md; ../dev_rules/AI_DOCUMENT_RULES.md
**Assumption:** Có thể mở rộng typed state/model additive và giữ compatibility cho fixture.
**Câu hỏi mở:** Cần probe account để chốt ngưỡng/metric authoritative và regime schema.
**Người/agent tạo:** Codex
**Change log:** 2026-09-03 — decision record dự thảo trước implementation.

## Bối cảnh và vấn đề thực tế

Hệ thống có closed-loop, memory, mutation và readiness nhưng còn rủi ro proxy fitness, train fallback thành test, hypothesis thiếu falsifiable contract, semantic validation phân tán, retrieval thiếu scope và compaction mất lineage.

## Phương án

1. Giữ heuristic hiện tại: ít thay đổi nhưng không giải quyết reliability.
2. Dùng LLM tự quyết định: linh hoạt nhưng khó audit.
3. Typed contracts + fail-closed gates + heuristic chỉ cho exploration.

## Quyết định chốt

Chọn phương án 3. Mọi implementation phải giữ tách biệt: exploration proxy != authoritative evidence != promotion certification.

Hypothesis phải có cấu trúc falsifiable. Semantic rule phải trả diagnostic. Memory retrieval phải contextual. Selection phải cost/uncertainty/diversity aware. Graph phải có audit trail.

## Tác động kiến trúc

Ảnh hưởng dự kiến: domain models/evaluation/alpha/memory, application research/generation/planner, graph state/autonomous, persistence và tests. Thay đổi additive, không bật live submit.

## Kế hoạch kiểm chứng

Contract tests, no-leakage tests, semantic invalid tests, deterministic replay tests, full suite và static checks.

## Rollback/stop condition

Dừng và revert nếu authoritative evidence bị hạ cấp thành proxy, test lấy từ train khi yêu cầu distinct, secret/provenance leak, hoặc regression không giải thích được.
