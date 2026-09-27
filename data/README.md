# WorldQuant BRAIN Data Directory

Thư mục này lưu trữ toàn bộ dữ liệu metadata, catalog, datasets, operators, tài liệu hướng dẫn (tutorials), bài học định lượng tương tác (interactive tracks), video courses, FAQs, các bài báo nghiên cứu học thuật (research papers) và thông tin tài khoản được tải và đồng bộ trực tiếp từ WorldQuant BRAIN API (`https://api.worldquantbrain.com`).

---

## 1. Cấu trúc tổng thể thư mục `data/`

```
data/
├── tutorials/                       # 7 khóa học & 27 tài liệu hướng dẫn chính thức (Platform Documentation)
│   ├── tutorials_catalog.json       # Danh mục 7 khóa học và chỉ mục toàn bộ các trang tài liệu
│   ├── pages/                       # 27 tệp JSON cấu trúc gốc từng trang tài liệu
│   ├── markdown/                    # 27 tệp Markdown chuẩn hóa được phân cấp theo chuyên đề
│   │   ├── discover-brain/          # Khởi đầu với BRAIN, Starter Pack, kiểm tra kết quả backtest
│   │   ├── create-alphas/           # Cách xây dựng Alpha, thiết lập simulation, ngữ pháp FastExpr
│   │   ├── examples/                # 19 Alpha mẫu cho người mới, mẫu cho Bronze & Silver
│   │   ├── interpret-results/       # Tiêu chuẩn nộp Alpha, phân tích chỉ số, vượt qua Sub-universe test
│   │   ├── understanding-data/      # Data Explorer, Vector Data, Group Data, Implied Volatility
│   │   ├── advanced-topics/         # Neutralization nâng cao, Delay-0 (D0) trading
│   │   └── regions-and-universes/   # Nghiên cứu thị trường và đặc thù khu vực (China Region...)
│   └── README.md                    # Mục lục chi tiết và liên kết đọc tài liệu Markdown
│
├── interactive_tutorial/            # 27 bài thực hành định lượng tương tác (Interactive Quant Track)
│   ├── steps.json                   # Danh mục 27 bước thực hành: nhiệm vụ (task), gợi ý (hint), đáp án (formula answer)
│   ├── summary.json                 # Tiến độ và trạng thái học tập của tài khoản
│   ├── pages/                       # 27 tệp JSON chi tiết nội dung giải thích lý thuyết tài chính & cơ chế toán học
│   ├── markdown/                    # 27 tệp Markdown từng bài học với đầy đủ bảng biểu, đồ thị, bài toán
│   └── README.md                    # Bảng tổng hợp 27 bài thực hành kèm biểu thức đáp án chuẩn
│
├── video_courses/                   # 16 khóa học Video định lượng (Video Courses Curriculum)
│   ├── video_courses.json           # 64 bài giảng video kèm YouTube UID, mô tả khái niệm, bản ghi (transcripts)
│   └── README.md                    # Mục lục video phân theo chuyên đề (Quantcepts, Operators, Risk Neutralization...)
│
├── faqs/                            # 173 câu hỏi & giải đáp chính thức (Official FAQs)
│   ├── faqs.json                    # Dữ liệu gốc FAQs phân loại theo 15 danh mục
│   └── README.md                    # Tài liệu giải đáp chi tiết: tương quan (Correlation), tiêu chí Sharpe, Universe, nghề nghiệp...
│
├── research_papers/                 # Các bài báo khoa học và nghiên cứu định lượng gắn liền với Datasets
│   ├── dataset_research_papers.json # 26 nghiên cứu học thuật liên kết với từng bộ dữ liệu WorldQuant
│   └── README.md                    # Tổng hợp bài báo, tác giả, tóm tắt và đường dẫn truy cập
│
├── suggest/                         # Gợi ý biểu thức và mẫu Alpha chuẩn từ hệ thống
│   ├── suggest_examples.json        # Các biểu thức Alpha mẫu do BRAIN gợi ý
│   ├── data_fields_summary.json     # Tóm tắt 4,545 data fields
│   └── README.md                    # Hướng dẫn sử dụng biểu thức gợi ý
│
├── competitions/                    # Cuộc thi định lượng và phân hạng người dùng
│   ├── competitions.json            # Thông tin các cuộc thi (IQC, ARC, PAC, HCAC)
│   ├── competition_levels.json      # 11 cấp bậc xếp hạng (Bronze, Silver, Gold, Platinum...)
│   └── README.md                    # Tiêu chuẩn tính điểm và điều kiện nộp
│
├── platform_meta/                   # Cấu hình và thành tựu nền tảng
│   ├── achievements.json            # 14 thành tựu (Achievements) và điểm thưởng
│   ├── data_categories.json         # 7 danh mục dữ liệu chính và phân loại
│   ├── configuration.json           # Cấu hình hệ thống BRAIN API
│   └── README.md
│
├── datasets/                        # 150 bộ dữ liệu WorldQuant BRAIN
│   ├── datasets.json                # Metadata chi tiết 150 datasets (/data-sets)
│   └── datasets_ranking.json        # Xếp hạng datasets theo valueScore & uncrowded metric
│
├── fields/                          # 4,367 data fields
│   ├── catalog_snapshot.json        # Snapshot toàn bộ 4,367 data fields (USA/EQUITY/Delay 1)
│   └── fields_by_category.json      # Thống kê phân bổ fields theo 7 nhóm chính
│
├── operators/                       # 66 toán tử định lượng
│   ├── operators.json               # Danh mục toán tử kèm định nghĩa toán học, số lượng đối số
│   └── operators_snapshot.json      # Snapshot chuẩn hóa kèm sha256 checksum
│
└── user/                            # Hồ sơ người dùng
    ├── profile.json                 # Thông tin tài khoản, cấp độ Genius
    └── submitted_alphas_os.json     # Danh sách alpha đã nộp đang chạy Out-Of-Sample (OS)
```

---

## 2. Chi tiết các nguồn tài nguyên mới được bổ sung

### 2.1 Tutorials & Documentation (`data/tutorials/`)
- **27 trang tài liệu chính thức** được tải trực tiếp từ endpoint `/tutorial-pages/{pageId}` và chuyển đổi sang định dạng Markdown chuẩn hóa.
- **Nội dung nổi bật**:
  - `19-alpha-examples.md`: 19 biểu thức Alpha nền tảng thuộc nhiều trường phái (Price Reversion, Momentum, Analyst Estimate, Fundamentals).
  - `simulation-settings.md`: Hướng dẫn chuyên sâu về việc chọn Universe (`TOP3000`, `TOP2000`, `TOP500`), Delay (`1` vs `0`), Decay, Neutralization (`MARKET`, `INDUSTRY`, `SUBINDUSTRY`), Truncation.
  - `alpha-submission.md`: Toàn bộ các tiêu chí kiểm thử bắt buộc trước khi nộp Alpha (Sharpe $\ge 1.25$, Fitness $\ge 1.0$, Turnover $1\% - 70\%$, Margin $\ge 10\text{ bps}$, Sub-universe Sharpe $\ge 0.5$).
  - `how-pass-sub-universe-test.md`: Kỹ thuật xử lý lỗi tập con vũ trụ (Sub-universe failure) bằng Group Neutralization hoặc giới hạn Universe.
  - `vector-datafields.md` & `group-data-fields.md`: Hướng dẫn sử dụng toán tử Vector (`vec_avg`, `vec_sum`, `vec_max`) và Group operators (`group_rank`, `group_neutralize`).

### 2.2 Interactive Quant Tutorial Track (`data/interactive_tutorial/`)
- **27 bài học tương tác** với đầy đủ:
  - Yêu cầu bài toán (Task).
  - Gợi ý tư duy tài chính (Hint).
  - **Biểu thức đáp án chính xác (Formula Solution)** từ WorldQuant.
  - Giải thích toán học và ý nghĩa kinh tế đằng sau từng công thức (Mean Reversion, Momentum, Volume Interaction, Accounting Ratios, Implied Volatility Smile, Sentiment Analysis).

### 2.3 Video Courses Curriculum (`data/video_courses/`)
- **16 khóa học với 64 video bài giảng** bao gồm:
  - Series **Quantcepts** do Nitish Maini (Chief Strategy Officer - CSO của WorldQuant) trực tiếp giảng dạy.
  - Các chuyên đề về Market Neutrality, Factor Risks, Options Implied Volatility, Sentiment Data, Supply Chain Data.
  - Toàn bộ YouTube UID và liên kết xem trực tiếp.

### 2.4 FAQs Guide (`data/faqs/`)
- **173 câu hỏi & trả lời** được phân loại thành 15 chủ đề:
  - **Correlation**: Cách kiểm tra tự tương quan với portfolio của chính mình và hệ thống BRAIN.
  - **Performance**: Bí quyết tối ưu Sharpe, giảm Turnover, kéo dài PnL, tăng Fitness.
  - **Sub-universe & Universe**: Giải thích cơ chế lọc cổ phiếu và rủi ro thanh khoản.
  - **Data & Operators**: Điểm khác biệt giữa các toán tử, cách tránh Lookahead Bias.

### 2.5 Dataset Research Papers (`data/research_papers/`)
- **26 nghiên cứu học thuật** (Academic Papers) gắn liền với các bộ dữ liệu trên WorldQuant BRAIN, giải thích cơ sở lý thuyết tài chính thực nghiệm (như *Cross-Firm Information Flows*, *Cash Flows vs Profits*, *Disagreement in Option Market*, *Supply Chain Following*).

---

## 3. Ý nghĩa đối với Alpha Research Pipeline của dự án
1. **Làm giàu tri thức cho LLM Agents**: Các tệp Markdown trong `tutorials/`, `interactive_tutorial/`, `faqs/` và `research_papers/` đóng vai trò là kho tri thức phong phú phục vụ Research Agent, Alpha Agent và Evaluation Agent (thông qua RAG hoặc domain injection).
2. **Loại bỏ phỏng đoán công thức**: Cung cấp hàng chục mẫu biểu thức chuẩn mực, cú pháp toán tử chính xác và các pattern đã được WorldQuant chứng minh hiệu quả.
3. **Cải thiện tỷ lệ vượt qua Safety Gates**: Nắm vững các tiêu chí kiểm thử nền tảng giúp hệ thống tự động loại bỏ các Alpha có nguy cơ fail `LOW_SUB_UNIVERSE_SHARPE`, `CONCENTRATED_WEIGHT`, hay `HIGH_TURNOVER` ngay từ bước Preflight.
