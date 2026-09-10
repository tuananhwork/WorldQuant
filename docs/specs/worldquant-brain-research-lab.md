# WorldQuant Brain Research Lab

`research-lab` là discovery mode mới, chạy song song với autonomous graph cũ.
Mục tiêu của mode này là tạo ra nhiều thesis độc lập trước khi bước vào vòng
repair của một alpha cụ thể.

## Flow

Mỗi turn đi qua cùng một contract:

`opportunity lane -> source artifact -> cited dossier -> thesis card -> source gate -> catalog intent map -> expression probe`

Năm lane hiện tại là:

- `literature_mechanism`: bắt đầu từ cơ chế trong nghiên cứu học thuật.
- `portfolio_gap`: tìm khoảng trống trong các nhóm tín hiệu cross-sectional.
- `catalog_gap`: bắt đầu từ dữ liệu/operator có trong catalog nhưng chưa được khai thác.
- `failure_reversal`: đảo chiều một failure mode thay vì sửa công thức cũ vô hạn.
- `regime_conditioned`: tìm cơ chế chỉ nên tồn tại trong một regime xác định.

Prompt discovery không cho phép FASTEXPR, tên field literal hay operator. LLM
chỉ trả về economic mechanism, conceptual data intents, prediction và
falsifier. Việc map intent sang field và sinh expression được giao cho catalog
và `AlphaGenerator`.

## Independence contract

Một turn chỉ được admit khi:

1. source URI và source artifact SHA-256 chưa xuất hiện trong run;
2. proposal cite claim ID thuộc dossier của chính turn đó;
3. semantic overlap với các thesis đã admit dưới ngưỡng novelty;
4. thesis tạo được canonical hypothesis card và đi qua `ResearchSourceGate`;
5. report ghi lại mechanism signature, intent signature, card hash, source hash
   và expression signatures.

Proposal trùng lặp được retry tối đa bốn lần với feedback nêu rõ conflict. Nếu
không tạo được thesis mới, run fail-fast thay vì ghi một turn giả để đủ số lượng.
Mỗi turn chỉ có một dossier claim; nếu provider bỏ trống hoặc trả sai citation
shape, lab bind về claim duy nhất một cách deterministic và ghi
`citation_repaired=true`. Source gate vẫn phải xác nhận claim liên quan tới
mechanism trước khi turn được admit.

## Chạy thật

```bash
uv run --no-sync python main.py research-lab \
  --topic "cross-sectional equity alpha discovery" \
  --turns 5 \
  --run-id "lab-20260911-independent-5"
```

Lệnh trên fetch source thật với cache tắt cho run, gọi model local theo
`LLM_BASE_URL`/`LLM_MODEL_NAME`, map vào catalog snapshot hiện tại và thử sinh
tối đa hai expression mới mỗi turn. Không có `--no-expressions` mặc định là
chạy đầy đủ tới expression probe; mode này không tự submit alpha.

Report JSON được lưu ở `.local/research_lab_runs/<run-id>.json` và bản
content-addressed ở artifact store. Các trường cần kiểm tra khi audit:

- `independent == true`;
- `source_fetch_count == requested_turns` và `unique_source_count` bằng số đó;
- `unique_mechanism_count` bằng số turn;
- `duplicate_pairs` rỗng;
- `turns[*].source_sha256`, `card_hash`, `mechanism_signature` và
  `expression_signatures` có thể dùng để replay/audit lineage.

`--no-expressions` chỉ dùng cho smoke test rẻ hơn; nó vẫn chạy source, LLM,
thesis card, source gate và field mapping.
