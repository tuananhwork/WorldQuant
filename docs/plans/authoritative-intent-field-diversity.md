# Kế hoạch bounded diversity cho authoritative intent fields

## Vấn đề từ DB

Các live run gần đây đều map cùng một cặp field cho `earnings` và `profitability`: `actual_eps_value_quarterly` và `cashflow_efficiency_rank_derivative`. Hypothesis statement thay đổi, nhưng mapping không đổi; các run sau đó cho metric âm hoặc near-zero. Đây là dấu hiệu field-selection deterministic đang làm research space nghèo, không phải lý do để bỏ semantic/catalog gate.

## Contract sau remediation

- `FieldIntentMapper` chỉ xoay trong candidate fields đã qua metadata/authority gate.
- Lựa chọn phải deterministic theo `card_hash`/`hypothesis_id`, để replay được và không phụ thuộc thứ tự DB.
- Chỉ bounded top candidate pool được xoay; không chọn event/unknown field để “tạo diversity”.
- Mapping status/card hash/hypothesis id phải giữ nguyên parity và được audit.
- Expression gate, unresolved intent, unit/operator checks, duplicate gate và evaluation thresholds giữ nguyên.

## Acceptance

1. Cùng card cho cùng mapping.
2. Hai card lineage khác nhau có thể chọn proxy authoritative khác trong bounded pool nếu pool đủ lớn.
3. Partial/unsupported/unknown metadata vẫn fail-closed.
4. Có test chứng minh không chọn field ngoài pool và không làm thay đổi status/parity.
5. Live run ghi lại mapping mới; alpha chỉ được coi là đạt khi evaluation và submission gates độc lập pass.

## Rollback

Nếu live mapping tạo candidate kém hơn hoặc vi phạm catalog evidence, tắt rotation về candidate đầu tiên bằng một thay đổi nhỏ ở mapper; không hạ quality gates.
