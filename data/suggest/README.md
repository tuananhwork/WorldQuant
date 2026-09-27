# WorldQuant BRAIN Platform Suggestions & Templates

Các biểu thức Alpha gợi ý, mẫu FastExpr và tóm tắt trường dữ liệu chuẩn từ WorldQuant BRAIN API.

## Curated Alpha Examples

- **Alpha**:
  ```
  /*
 HYPOTHESIS: If the operating income of a company is currently higher than its past 1 year history, buy the company's stock and vice-versa.
 
 IMPLEMENTATION: Using ts_rank to identify current performance of the company compared to its own history, using the fundamental data field "operating_income".
 
 HINT TO IMPROVE THE ALPHA: Rather than comparing the value directly, can calculating a ratio that includes stock market moves, improve the signal?
 */
 
 ts_rank(operating_income,252)
  ```
