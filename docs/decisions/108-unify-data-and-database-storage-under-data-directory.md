# Quyết định Kiến trúc 108: Hợp nhất Toàn bộ Dữ liệu, Catalogs và Cơ sở Dữ liệu vào Thư mục data/

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-25  
**Tác giả / Agent:** Lead Orchestrator  
**Mục tiêu:** Di chuyển và chuẩn hóa toàn bộ các tài sản dữ liệu (Data Fields Catalog, Datasets, Operators, User Profile), cơ sở dữ liệu quan hệ (SQLite DB, LangGraph Checkpoints, Research Cache) và cơ sở dữ liệu vector (Qdrant Datafield Catalog) từ thư mục .local/ sang thư mục tập trung data/ tại gốc repository.  
**Nguồn tham chiếu:**
- Yêu cầu người dùng (Session Turn 2026-09-25): 'tải toàn bộ các data có thể useful về thư mục data/... refactor tất cả các thứ liên quan tới data sẽ làm việc tại thư mục data này, không làm việc trong local nữa'
- docs/decisions/02-hybrid-data-catalog.md
- docs/decisions/47-telemetry-and-database-isolation-guard.md
- docs/decisions/57-eliminate-catalog-fallback-to-94-seed-fields.md

**Phạm vi tác động:**
- .gitignore
- src/brain_research/config.py
- src/brain_research/domain/alpha.py
- src/brain_research/adapters/catalog_sync.py
- src/brain_research/adapters/direct_api.py
- src/brain_research/adapters/vector_store.py
- src/brain_research/application/research.py
- src/brain_research/application/research_lab.py
- src/brain_research/persistence/checkpoint.py
- src/brain_research/persistence/runtime.py
- main.py
- tests/unit/test_eliminate_catalog_fallback.py
- tests/unit/test_isolation_guard.py
- tests/unit/test_unit_inference_and_planner_settings.py

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trước đây, hệ thống lưu trữ phân tán các tài nguyên dữ liệu và trạng thái vào thư mục .local/:
1. **Pha trộn giữa Dữ liệu Tài sản và Trạng thái Tạm:** Các danh mục dữ liệu cốt lõi (catalog_snapshot.json, operators_snapshot.json, cơ sở dữ liệu vector Qdrant) bị đặt lẫn lộn với các file nhật ký tạm, file khóa, cache cookie và checkpoint thực thi (checkpoints.sqlite, brain-research.db).
2. **Khó Đóng Gói & Tái Sử Dụng (Portability):** Khi clone repository sang máy khác hoặc môi trường CI/CD, do toàn bộ .local/ bị ignore trong Git, lập trình viên buộc phải có API credentials của WorldQuant Brain và kéo lại hàng ngàn trường dữ liệu từ đầu.
3. **Hardcode Đường Dẫn Phân Tán:** Một số module (domain/alpha.py, vector_store.py, checkpoint.py, một số test cases) hardcode chuỗi .local/artifacts/catalog_snapshot.json hoặc .local/checkpoints.sqlite, gây khó khăn cho việc tùy biến môi trường triển khai.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Cấu trúc Thư mục Chuẩn hóa data/
Tổ chức lại toàn bộ không gian lưu trữ dữ liệu tại root repository theo mô hình phân tầng:
```
data/
├── datasets/                 # 150 datasets metadata và bảng xếp hạng ưu tiên valueScore
│   ├── datasets.json
│   └── datasets_ranking.json
├── fields/                   # Toàn bộ 4,367 data fields phong phú và phân loại
│   ├── catalog_snapshot.json
│   └── fields_by_category.json
├── operators/                # 66 toán tử FASTEXPR kèm cú pháp và arity
│   ├── operators.json
│   └── operators_snapshot.json
├── user/                     # Hồ sơ tài khoản và 91 alpha đã nộp Out-of-Sample
│   ├── profile.json
│   └── submitted_alphas_os.json
├── qdrant_datafield_catalog/ # Vector Store lưu embeddings của 4,367 trường dữ liệu
├── artifacts/                # Content-addressed storage cho research documents và papers
├── brain-research.db         # SQLite database chính thức cho hệ thống
├── checkpoints.sqlite        # SQLite checkpointing cho LangGraph state machine
└── research_cache.sqlite     # Bộ nhớ đệm cache kết quả nghiên cứu
```

### 2.2 Cấu hình Tập trung Settings (src/brain_research/config.py)
- Bổ sung data_root: Path = Path('data')
- Cập nhật mặc định:
  - database_url: str = 'sqlite:///./data/brain-research.db'
  - artifact_root: Path = Path('data/artifacts')
  - checkpoints_path: Path = Path('data/checkpoints.sqlite')
  - vector_store_path: Path = Path('data/qdrant_datafield_catalog')
  - catalog_snapshot_path: Path = Path('data/fields/catalog_snapshot.json')
  - operators_snapshot_path: Path = Path('data/operators/operators_snapshot.json')
  - datasets_snapshot_path: Path = Path('data/datasets/datasets.json')

### 2.3 Cơ chế Fallback Mềm Tương thích Ngược (Graceful Fallback)
Trong quá trình chuyển đổi, các hàm nạp dữ liệu (alpha.py, catalog_sync.py, vector_store.py) sẽ kiểm tra đường dẫn mới tại data/ trước; nếu chưa tìm thấy sẽ tự động fallback sang .local/ tương ứng. Điều này ngăn ngừa bất kỳ sự đứt gãy nào đối với các tiến trình đang thực thi nền.

### 2.4 Cập nhật Quy tắc Kiểm Soát Phiên Bản (.gitignore)
- Bảo lưu toàn bộ file JSON và Markdown trong data/ để repo có sẵn dữ liệu catalog tĩnh.
- Bỏ qua các file nhị phân, database động và vector index nặng:
  *.db*
  *.sqlite*
  data/qdrant_datafield_catalog/
  data/artifacts/

### 2.5 Cập nhật Safety Guard Chống Nhiễm Bẩn Test
Điều chỉnh Safety Guard trong src/brain_research/persistence/runtime.py để chặn pytest kết nối vào cả .local/brain-research.db lẫn data/brain-research.db, bảo đảm an toàn dữ liệu tuyệt đối.

---

## 3. Tiêu chí Chấp thuận (Acceptance Criteria)

1. Mọi cấu hình mặc định trong Settings đều trỏ về các vị trí tương ứng trong data/.
2. Không còn hardcode tĩnh chuỗi .local/artifacts/catalog_snapshot.json trong core domain và persistence.
3. Toàn bộ file cơ sở dữ liệu và vector index hiện hữu được sao chép/di chuyển an toàn sang data/.
4. Test suite (uv run pytest tests/unit -m 'not slow' -q) vượt qua 100%.
5. Bộ kiểm tra cú pháp và kiểu dữ liệu (ruff, compileall, mypy) hoàn toàn sạch lỗi.

---

## 4. Kế hoạch Hoàn tác (Rollback Plan)

Nếu có sự cố phát sinh trong quá trình vận hành, biến môi trường hoặc cấu hình có thể chuyển data_root và artifact_root quay trở lại .local/ ngay lập tức thông qua Settings mà không cần can thiệp logic code.