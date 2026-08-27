# Đề xuất nguồn cho Research Agent

**Trạng thái:** IMPLEMENTED — bounded allowlist và provenance tier đã nối vào collector
**Ngôn ngữ:** Tiếng Việt
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Đề xuất allowlist nguồn cho Research Agent và quy tắc provenance,
as-of date, citation và chống look-ahead.
**Nguồn tham chiếu:** tài liệu BRAIN chính thức, arXiv/NBER và API dữ liệu chính
thức được liệt kê ở cuối tài liệu.
**Assumption:** các nguồn có thể thay đổi URL, schema, rate limit hoặc terms;
collector phải kiểm tra lại trước khi bật.
**Câu hỏi mở:** phạm vi license, quota và category nguồn nào được account cho
phép sử dụng.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chuyển sang `docs/research/` và tách khỏi feature
folder legacy.
2026-08-27 — đồng bộ research packet example với Pydantic domain model.

## Chiến lược nguồn theo tầng

### Tầng A — Tài liệu WorldQuant chính thức

- Learn/documentation của BRAIN: data category, dataset, field, operator,
  neutralization, decay, delay và alpha examples.
- Catalog/settings lấy trực tiếp từ account qua browser ở thời điểm chạy.
- Đây là nguồn chuẩn cho expression language và khả năng thực tế của account;
  không dùng blog bên ngoài để suy đoán field/operator.

### Tầng B — Nghiên cứu học thuật và working paper

- arXiv nhóm quantitative finance để discovery paper và phương pháp.
- NBER working papers về financial economics, asset pricing, macro/market
  microstructure.
- SSRN hoặc repository của trường/tác giả để bổ sung working paper; phải lưu
  phiên bản, ngày công bố và link bản gốc.
- Research Agent chỉ biến paper thành hypothesis có thể kiểm chứng; không copy
  nguyên văn công thức vào candidate nếu chưa map được sang field/operator BRAIN.

### Tầng C — Dữ liệu và filing chính thức

- SEC EDGAR/data.sec.gov cho filing và XBRL của doanh nghiệp Mỹ.
- FRED và các nguồn ngân hàng trung ương/cơ quan thống kê chính thức cho chuỗi
  macro.
- World Bank/OECD hoặc nguồn thống kê chính thức tương ứng khi cần biến vĩ mô.
- Chỉ dùng dữ liệu có timestamp/as-of rõ ràng; không dùng release sửa đổi sau
  thời điểm backtest nếu pipeline không tái lập được revision history.

### Tầng D — Discovery, không phải evidence chính

- Search engine, blog, newsletter, video, forum và social media chỉ dùng để tìm
  keyword/paper/field mới.
- Mọi claim từ tầng D phải được Research Agent truy ngược về tài liệu tầng A/B/C
  hoặc đánh dấu `UNVERIFIED` và không được dùng làm evidence chính.

## Research packet bắt buộc

```yaml
packet_id: ...
source_manifest:
  - sha256-of-source-artifact
artifact_refs:
  - artifact://source-snapshot
claims:
  - claim_id: ...
    text: ...
    source_ids: [source-1]
    source_tier: worldquant-official|academic-paper|official-filing|official-macro
    as_of: ...
    published_at: ...
    leakage_checked: true
    leakage_reasons: []
hypothesis: ...
formula_patterns: []
created_at: ...
```

Đây là shape của `ResearchPacket`/`ResearchClaim` hiện tại. `SourceArtifact`
giữ `uri`, `tier`, `retrieved_at`, `content_type`, `sha256`, `byte_size`,
`publication_date`, `snapshot_ref` và text snapshot trước khi builder tạo packet.

## Quy tắc chống look-ahead và hallucination

- Không cho Research Agent dùng ngày hiện tại để viết lại lịch sử.
- Tách `published_at`, `retrieved_at`, `as_of` và `backtest_period`.
- Câu nào không có nguồn phải ghi rõ `ASSUMPTION`.
- Paper nói về một biến không có nghĩa là BRAIN có field tương ứng; cần bước
  catalog mapping độc lập.
- LLM knowledge không được xem là nguồn. Mọi claim dùng để sinh alpha phải có
  source reference hoặc bị đánh dấu chưa kiểm chứng.

## Bắt đầu với catalog nhỏ, mở rộng theo coverage

Không chạy mọi nguồn và mọi field cùng lúc. Phase đầu chọn một tập nhỏ có chất
lượng, đo tỷ lệ packet -> candidate -> simulation -> submit, sau đó mở rộng
theo category/region/universe dựa trên quota và kết quả.

## Tham chiếu ban đầu

- [WorldQuant BRAIN Alpha Examples](https://worldquantbrain.com/alpha-examples)
- [WorldQuant BRAIN Learn documentation](https://platform.worldquantbrain.com/learn/documentation/)
- [NBER Financial Economics papers](https://www.nber.org/papers?facet=topics%3AFinancial+Economics)
- [SEC Developer Resources](https://www.sec.gov/about/developer-resources)
- [EDGAR API Development Toolkit](https://api.edgarfiling.sec.gov/resources)

Các URL chỉ là allowlist khởi đầu; implementation phải kiểm tra robots/terms,
rate limit, response schema và quyền truy cập trước khi bật collector.

Implementation hiện nhận `RESEARCH_ALLOWED_HOSTS` tối đa 64 hostname, phân loại
claim theo `worldquant-official`, `academic-paper`, `official-filing`,
`official-macro` hoặc `public-allowlisted`; mọi source vẫn phải qua allowlist,
DNS private-network, redirect, size và leakage checks trước khi vào packet.
