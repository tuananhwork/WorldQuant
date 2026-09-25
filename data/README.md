# WorldQuant BRAIN Data Directory

Thư mục này lưu trữ toàn bộ dữ liệu metadata, catalog, datasets, operators và thông tin người dùng được tải và đồng bộ trực tiếp từ WorldQuant BRAIN API (`https://api.worldquantbrain.com`).

> **Mục tiêu**: Chuẩn bị nền tảng dữ liệu tập trung tại `data/` để phục vụ refactor toàn bộ pipeline nghiên cứu alpha, tách biệt dữ liệu tham chiếu khỏi thư mục `.local/`.

---

## 1. Cấu trúc thư mục

```
data/
├── datasets/
│   ├── datasets.json            # Toàn bộ 150 bộ dữ liệu từ WorldQuant BRAIN API (/data-sets)
│   └── datasets_ranking.json    # 150 bộ dữ liệu được xếp hạng theo valueScore & alphaCount (độ uncrowded)
├── fields/
│   ├── catalog_snapshot.json    # Toàn bộ 4,367 data fields (Fundamental, Analyst, Price Volume...)
│   └── fields_by_category.json  # Phân loại và thống kê số lượng fields theo từng Category
├── operators/
│   ├── operators.json           # 66 toán tử định lượng từ /operators
│   └── operators_snapshot.json  # Snapshot chuẩn hóa kèm sha256 checksum và metadata
├── user/
│   ├── profile.json             # Hồ sơ tài khoản người dùng (/users/self)
│   └── submitted_alphas_os.json # 91 alpha đã nộp đang chạy Out-Of-Sample (/users/self/alphas?stage=OS)
└── README.md                    # Tài liệu hướng dẫn cấu trúc và sử dụng dữ liệu
```

---

## 2. Chi tiết các tệp dữ liệu

### 2.1 `data/datasets/`
* **`datasets.json`**:
  - **Nguồn**: `GET /data-sets` (phân trang limit=50, tổng cộng 150 datasets).
  - **Thuộc tính**: `id`, `name`, `description`, `category`, `subcategory`, `coverage`, `dateCoverage`, `valueScore`, `userCount`, `alphaCount`, `fieldCount`, `researchPapers`, `dateUpdated`.
* **`datasets_ranking.json`**:
  - Dữ liệu 150 datasets được sắp xếp theo mức độ ưu tiên khai thác: `valueScore` cao nhất và `alphaCount` thấp nhất (tối đa hóa tiềm năng sinh alpha, giảm thiểu cạnh tranh/tự tương quan).

### 2.2 `data/fields/`
* **`catalog_snapshot.json`**:
  - **Nguồn**: `GET /data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000`
  - Bao gồm 4,367 trường dữ liệu phong phú với đầy đủ mô tả tài chính, kiểu dữ liệu (`MATRIX` / `VECTOR`), độ phủ (`coverage`), và crowding metrics (`userCount`, `alphaCount`).
* **`fields_by_category.json`**:
  - Thống kê phân bổ theo 7 danh mục chính:
    - **Fundamental**: 1,652 fields
    - **Analyst**: 1,324 fields
    - **News**: 996 fields
    - **Price Volume**: 195 fields
    - **Option**: 138 fields
    - **Model**: 40 fields
    - **Social Media**: 22 fields

### 2.3 `data/operators/`
* **`operators.json` & `operators_snapshot.json`**:
  - **Nguồn**: `GET /operators`
  - Danh mục 66 toán tử tích hợp sẵn trong WorldQuant BRAIN:
    - Time Series (`ts_decay_linear`, `ts_corr`, `ts_rank`...)
    - Cross Sectional (`rank`, `scale`, `zscore`...)
    - Group / Neutralization (`group_neutralize`, `group_rank`...)
    - Arithmetic & Logical (`add`, `multiply`, `if_else`...)
  - Mỗi toán tử có định nghĩa, số lượng đối số (`min_args`, `max_args`), mô tả chức năng và link tài liệu nội bộ.

### 2.4 `data/user/`
* **`profile.json`**:
  - Thông tin tài khoản, cấp độ Genius, quyền hạn và phân quyền hệ thống.
* **`submitted_alphas_os.json`**:
  - 91 alpha đã nộp đang trong giai đoạn Out-Of-Sample (OS) tracking.
  - Chứa toàn bộ thông số thiết lập (`universe`, `decay`, `neutralization`, biểu thức `regular`), ngày nộp và chỉ số In-Sample.

---

## 3. Lưu ý quan trọng cho bước Refactor kế tiếp
* Thư mục `data/` là tài sản dữ liệu tĩnh/bán tĩnh của dự án, được version hóa hoặc đồng bộ định kỳ.
* Không can thiệp sửa đổi trực tiếp vào luồng code `src/` trong lượt này theo đúng yêu cầu người dùng.
