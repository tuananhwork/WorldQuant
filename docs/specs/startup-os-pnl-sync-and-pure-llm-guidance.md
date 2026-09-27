# Đặc tả Kỹ thuật: Khởi Động Tự Đồng Bộ Danh Mục OS PnL và Hướng Dẫn Tối Ưu Fitness Thuần Túy LLM (ADR-118)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Đặc tả kỹ thuật cho Startup Auto-Sync của `sync_os_daily_pnl()` trong `service.py` và bổ sung hướng dẫn định lượng trừu tượng về phân tán tỷ trọng / cân bằng Fitness trong `generation.py`.  
**Nguồn tham chiếu:**
- `docs/decisions/118-startup-os-pnl-sync-and-pure-llm-fitness-distribution-guidance.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Triển Khai

### 1.1. `src/brain_research/application/service.py`
- Trong phương thức `run()`:
  - Ngay sau khi khởi tạo `browser = self._create_browser_adapter(...)`:
    ```python
    if hasattr(browser, "sync_os_daily_pnl"):
        try:
            browser.sync_os_daily_pnl(engine=self.engine)
        except Exception as sync_exc:
            logger.warning("Startup OS daily PnL sync skipped: %s", sync_exc)
    ```

### 1.2. `src/brain_research/application/generation.py`
- Trong `ABSTRACT_MATH_PRIMITIVES` và `DYNAMIC SAFETY AND HYGIENE CONSTRAINTS`:
  - Bổ sung hướng dẫn trừu tượng về phân bổ tỷ trọng: khuyến khích bọc qua các hàm phân nhóm (`group_rank`, `group_neutralize`) thay vì để hàm `scale()` đơn độc ở root nhằm ngăn ngừa lỗi `CONCENTRATED_WEIGHT`.
  - Làm rõ cơ chế Fitness: kết hợp giữa biên độ lợi nhuận và bộ lọc suy giảm thời gian để giữ vòng quay trong khoảng tối ưu $12.5\% - 20.0\%$.
  - Bảo đảm tuyệt đối 100% PURE LLM, không can thiệp biểu thức do LLM sinh ra.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] Khi `AutonomousRunService.run()` được gọi, `sync_os_daily_pnl` tự động thực thi và kiểm tra cache.
- [x] Bảng `known_os_daily_pnl` được nạp đầy đủ danh mục OS.
- [x] Prompt tuân thủ 100% `LLM_PROMPT_RULES.md` và các test case liên quan pass 100%.
