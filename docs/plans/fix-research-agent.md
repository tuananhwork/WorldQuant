# Kế hoạch nâng cấp research_agent

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-10  
**Mục tiêu:** Cải thiện tính liên quan, đa dạng, khả năng truy nguyên và vòng phản hồi của nguồn nghiên cứu trước khi nuôi hypothesis_agent.
**Nguồn tham chiếu:** Ba Langfuse traces được giao; src/brain_research/agents/research_agent.py; src/brain_research/application/research.py; src/brain_research/application/thematic_research.py; docs/dev_rules/AI_DOCUMENT_RULES.md.
**Giả định:** Chỉ sử dụng nguồn allowlist; rejection history truyền được qua graph state; abstract/category arXiv chỉ là provenance.
**Câu hỏi mở:** Cần xác minh mapping category arXiv với taxonomy field Brain và ngưỡng theo theme hay lineage.
**Người/agent tạo:** delegated audit agent  
**Change log:** 2026-09-10 — tạo kế hoạch từ bằng chứng ba traces.

## Phạm vi

- Sửa topic-to-theme mapping cho market-neutral price signal.
- Trích category và keyword abstract để điền target_categories và target_field_keywords.
- Adaptive source selection theo rejection history; từ hai thất bại phải chuyển theme.
- Chỉ dùng FRED cho MACRO_CROSS_ASSET; theme khác dùng arXiv source thứ hai khác category.
- Truyền rejection reasons từ evaluation đến crawl kế tiếp.
- Ghi claim preview 300 ký tự đầu vào Langfuse.

## Phụ thuộc và hợp đồng

1. build_thematic_sources nhận theme, hypothesis, pagination và allowlist; URI qua SourceCollector.
2. ResearchPacketBuilder giữ manifest, hash, dates và leakage checks; preview chỉ observability.
3. Graph/provider có rejection history, không ghi credential/PII.
4. FRED URI chỉ sinh khi theme là MACRO_CROSS_ASSET.

## Kế hoạch thực hiện

### 1. Topic-to-theme mapping
- Map market-neutral, cross-sectional, price signal sang PRICE_MOMENTUM_REVERSAL hoặc alpha/cross-sectional fallback.
- Không chọn ANALYST_SENTIMENT nếu topic không có analyst/sentiment.
- Acceptance: audit topic không sinh query sentiment/analyst.

### 2. Metadata từ arXiv
- Parse category terms và keyword title/abstract, loại stopwords.
- Điền metadata có provenance; không bịa khi thiếu.
- Acceptance: Atom entry có dữ liệu thì category/keyword không rỗng; claim tham chiếu hash.

### 3. Adaptive source selection
- Nhận rejection history theo theme/lineage.
- Theme có ít nhất 2 rejection thì chọn theme thay thế chưa thử.
- Acceptance: count 0–1 giữ theme; count >=2 switch deterministic.

### 4. Phân loại nguồn
- FRED chỉ xuất cho MACRO_CROSS_ASSET.
- Theme khác có source arXiv thứ hai khác category, không duplicate URI.

### 5. Feedback loop
- Bổ sung rejection_reasons và theme history vào provider contract.
- Forward từ evaluate đến research_manager và crawl kế tiếp.
- Acceptance: reason được dùng khi chọn query tiếp theo; API cũ tương thích.

### 6. Claim preview
- Ghi claim_previews tối đa 300 ký tự mỗi claim vào trace output.
- Redact dữ liệu nhạy cảm; không thay packet claim.

## Tiêu chí nghiệm thu tổng thể

- Unit tests cho mapping, extraction, switching, FRED gating, feedback và preview.
- ruff và compileall exit code 0.
- Không source ngoài allowlist/PDF; leakage policy vẫn hoạt động.
- Ba trace regression không dùng cùng nguồn mặc định khi theme/history khác.

## Rủi ro

- Query hẹp trả ít entry: giữ partial/degraded, không bịa claim.
- Category-to-field mapping sai: cần provenance và fallback trung tính.
- History nhiễu: chỉ switch ở ngưỡng >=2.
- Preview tăng trace size: giới hạn 300 ký tự.
- Provider contract ảnh hưởng caller: tham số tùy chọn, test tương thích.

## Điều kiện rollback / dừng

- Dừng nếu source ngoài allowlist, hash/leakage bị bỏ qua, hoặc fallback không được đánh dấu.
- Rollback source selection nếu fetch failure tăng hoặc non-macro sinh FRED.
- Rollback extraction nếu metadata thiếu citation hoặc field không có trong catalog.
- Không production khi tests, ruff hoặc compileall thất bại.

## Ngoài phạm vi

- Không thay toàn bộ ResearchPacketBuilder/SourceCollector.
- Không đưa công thức alpha mẫu vào prompt.
- Không đổi evaluation policy hoặc submit WorldQuant.
