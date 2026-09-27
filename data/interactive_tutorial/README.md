# WorldQuant BRAIN Interactive Quant Tutorial Track

27 bài thực hành định lượng tương tác từ cơ bản đến nâng cao kèm gợi ý (hints), biểu thức đáp án chuẩn (formula answers) và giải thích chi tiết cơ chế toán học / tài chính.

| Step | Name | Slug | Goal & Formula Solution | Lesson Document |
| --- | --- | --- | --- | --- |
| 00 | **Hello Quants!** | `hello-quants` | ``-returns`` | [Read Lesson](markdown/step_00_hello-quants.md) |
| 01 | **What is an Alpha?** | `what-alpha` | ``rank(-returns)`` | [Read Lesson](markdown/step_01_what-alpha.md) |
| 02 | **What is an Alpha? (2)** | `what-alpha-2` | ``vwap/close`` | [Read Lesson](markdown/step_02_what-alpha-2.md) |
| 03 | **What's going on in the platform?** | `whats-going-platform` | ``rank(-returns)  # Neutralization: None`` | [Read Lesson](markdown/step_03_whats-going-platform.md) |
| 04 | **What's going on in the platform? (2)** | `whats-going-platform-2` | ``rank(-returns)  # Neutralization: Market, Decay > 5`` | [Read Lesson](markdown/step_04_whats-going-platform-2.md) |
| 05 | **Settings** | `settings` | ``vwap/close`` | [Read Lesson](markdown/step_05_settings.md) |
| 06 | **Finding data fields** | `finding-data-fields` | ``vwap/close`` | [Read Lesson](markdown/step_06_finding-data-fields.md) |
| 07 | **Finding Operators** | `finding-operators` | ``-ts_delta(close,5)`` | [Read Lesson](markdown/step_07_finding-operators.md) |
| 08 | **About Price Volume Alpha** | `about-price-volume-alpha` | ``# DECAY 10  vwap/close`` | [Read Lesson](markdown/step_08_about-price-volume-alpha.md) |
| 09 | **About Close Location Value** | `about-close-location-value` | ``#DECAY 0  clv = ((close-low)-(high-close))/(high-low);  -zscore(clv) * rank(volume)`` | [Read Lesson](markdown/step_09_about-close-location-value.md) |
| 10 | **About Momentum Effect** | `about-momentum-effect` | ``ts_sum(returns>0? 1:0, 252)`` | [Read Lesson](markdown/step_10_about-momentum-effect.md) |
| 11 | **About Logical Operators** | `about-logical-operators` | ``positive_days=ts_sum(returns>0? 1:0, 250);  trade_when(volume>adv20,positive_days,-1)`` | [Read Lesson](markdown/step_11_about-logical-operators.md) |
| 12 | **About Alpha Submit Criteria** | `about-alpha-submit-criteria` | `We encourage you to work through this problem on your own!` | [Read Lesson](markdown/step_12_about-alpha-submit-criteria.md) |
| 13 | **About Fundamental Data** | `about-fundamental-data` | ``equity/assets`` | [Read Lesson](markdown/step_13_about-fundamental-data.md) |
| 14 | **About Combining PV and Fundamental Data** | `about-combining-pv-and-fundamental-data` | ``operating_income/cap`` | [Read Lesson](markdown/step_14_about-combining-pv-and-fundamental-data.md) |
| 15 | **About Combining PV and Fundamental Data (2)** | `about-combining-pv-and-fundamental-data-2` | ``ebitda/enterprise_value`` | [Read Lesson](markdown/step_15_about-combining-pv-and-fundamental-data-2.md) |
| 16 | **About TS & CS Operators** | `about-ts-cs-operators` | ``ts_rank(operating_income/cap,250)`` | [Read Lesson](markdown/step_16_about-ts-cs-operators.md) |
| 17 | **About Universe** | `about-universe` | ``# TOP500  ts_rank(operating_income/cap,250)`` | [Read Lesson](markdown/step_17_about-universe.md) |
| 18 | **Summary: Fundamental Alpha** | `summary-fundamental-alpha` | `Try solving this problem on your own!` | [Read Lesson](markdown/step_18_summary-fundamental-alpha.md) |
| 19 | **About Option Alpha** | `about-option-alpha` | ``ts_rank(implied_volatility_call_120,20)`` | [Read Lesson](markdown/step_19_about-option-alpha.md) |
| 20 | **About Option Alpha (2)** | `about-option-alpha-2` | ``implied_volatility_call_120 - implied_volatility_put_120` or `implied_volatility_call_120 / implied_volatility_put_120`` | [Read Lesson](markdown/step_20_about-option-alpha-2.md) |
| 21 | **About Neutralization** | `about-neutralization` | ``iv_difference = implied_volatility_call_120 - implied_volatility_put_120;  cap_group = bucket(rank(cap),range="0.1,1,0.1");`  `group_neutralize(iv_difference,cap_group)`` | [Read Lesson](markdown/step_21_about-neutralization.md) |
| 22 | **Summary: Option Alpha** | `summary-option-alpha` | `We encourage you to work through this problem on your own!` | [Read Lesson](markdown/step_22_summary-option-alpha.md) |
| 23 | **About Sentiment Alpha** | `about-sentiment-alpha` | ``ts_regression(-scl12_buzz,volume,250)`` | [Read Lesson](markdown/step_23_about-sentiment-alpha.md) |
| 24 | **About News Alpha** | `about-news-alpha` | ``rank(ts_sum(vec_avg(nws12_afterhsz_sl),60)) > 0.5 ? 1: rank(-ts_delta(close, 2))`` | [Read Lesson](markdown/step_24_about-news-alpha.md) |
| 25 | **About Sentiment & News data** | `about-sentiment-news-data` | `We encourage you to work through this problem on your own!` | [Read Lesson](markdown/step_25_about-sentiment-news-data.md) |
| 26 | **Expanding Alpha Ideas** | `expanding-alpha-ideas` | `If you don't have any more Alpha ideas, you can refer to the Alpha examples in the Learn Documentation section, as well as try clicking the "Example" button on the bottom left corner of the simulate window.` | [Read Lesson](markdown/step_26_expanding-alpha-ideas.md) |