# Intermediate Pack - Understand Results [1/2]

> **Category**: Getting Started | **Last Modified**: 2026-09-18T01:08:08.426704-04:00

.summary-card {
    background: #f7f9fb;
    border: 1px solid #eaecf0;
    border-radius: 8px;
    padding: 16px;
    width: fit-content;
    max-width: 760px;
  }
  .summary-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
  }
  .summary-icon {
    font-size: 14px;
    color: #704e9c;
  }
  .summary-label {
    font-size: 13px;
    font-weight: 600;
    color: #222733;
  }
  .summary-body {
    font-size: 13px;
    line-height: 140%;
    color: #222733;
    margin: 0;
  }


  

    ✨
    Summary
  


  

    This article explains how to read BRAIN simulation results and judge whether an Alpha is genuinely strong rather than just occasionally profitable. It focuses on the key performance metrics—Sharpe, turnover, fitness, returns, drawdown, and margin—and explains how common failures can guide further improvement.

This Intermediate guide aims to further your understanding of the Alphas you have simulated. The documentation will provide you with an in-depth understanding of commonly used operators and get you up to speed to improve your ability to create a high-performing Alpha.

## Understanding Your Results

**Cumulative PnL Chart**

![Cumulative PnL Chart](https://api.worldquantbrain.com/content/images/GwEgi_phuPYB7VPoAsMSdEiuEcA=/424/original/Intermediate_Results_1_Graphs.png)

If you’ve followed the examples in the Starter pack, chances are you’ve ended up with the first 2 graphs. What both graphs have in common is that they have multiple periods of significant losses, producing a graph with high fluctuations. This means that your simulated portfolio could lose a large percentage of its value in one day, and that wouldn’t be ideal. Rather, a good Alpha should produce a steadily rising PnL chart (3rd graph) with few fluctuations and no major drawdown.

**In-sample (IS) Summary**

In-sample simulation uses data over a 5-year timeframe, and tests out how well your Alpha performs in the historical period. After the simulation, you will see the IS Summary row with 6 metrics: Sharpe, Turnover, Fitness, Returns, Drawdown, and Margin.

![pic_155.png](https://api.worldquantbrain.com/content/images/KKvc6QqVmU1sEaOO6Wg6MsnBDc0=/243/original/pic_155.png)

**Sharpe**

This ratio measures the excess return (or risk premium) per unit of deviation of returns of an Alpha. It takes the mean of the PnL divided by the standard deviation of the PnL. The higher the Sharpe Ratio or Information Ratio (IR), the more consistent the Alpha’s returns are potentially likely to be, and consistency is an ideal trait. The passing requirement for Sharpe on BRAIN is to be above 1.25 for Delay 1 Alphas, above 2.0 for Delay 0 Alphas.

**Turnover**

Turnover of an Alpha is metric that measures the simulated daily trading activity, i.e., how often the Alpha trades. It can be defined as the ratio of value traded to book size. The higher the turnover, the more often a trade occurs. Since trading incurs transaction costs, reducing turnover is generally an ideal trait. The passing requirement for turnover on BRAIN is to be between 1% and 70%.

**Fitness**

Fitness of an Alpha is a function of Returns, Turnover & Sharpe. Fitness is defined as:

Good Alphas generally have high fitness. You can seek to improve the performance of your Alphas by increasing Sharpe (or returns) and reducing turnover. The passing requirement for fitness on BRAIN is to be greater than 1.0 for Delay 1 Alphas, above 1.5 for Delay 0 Alphas.

**Returns**

Returns is the amount made or lost by the Alpha during a defined period and is expressed in percentages. BRAIN defines returns as:

**Drawdown**

Drawdown of an Alpha is the largest reduction in simulated PnL during a given period, expressed as a percentage. It is calculated as follows:

**Margin**

Margin is the simulated profit per dollar traded of an Alpha; calculated as:

## Passing IS Stage and Troubleshooting

![pic2.png](https://api.worldquantbrain.com/content/images/lzw_pauL0IDC-LmLZSajF_zIzpA=/240/original/pic2.png)

- One of the most common challenges users face is Low Sharpe, and users commonly see that their Sharpe ratio is below the specified cutoff. How do you get a higher Sharpe? We suggest that you can either increase you Alpha return or reduce your volatility. Read more here.
- Another challenge is the weight test that measures the capital concentration in each stock. You might see these error messages in your IS tests: “Maximum weight on an instrument is greater than 10%” OR “Weight is too strongly concentrated” OR “Too few instruments are assigned weight.” Common fixes to this include: Adding range-normalized functions such as rank, setting truncation at 0.1, and using ts_backfill. Read more here.
- Another difficulty is that the Sub-universe Sharpe is not above cutoff. This means that the Sharpe in the sub-universe must be higher than at least one threshold. There are 2 thresholds that scale down Sharpe with sub-universe size.

![threshold main.PNG](https://api.worldquantbrain.com/content/images/9_dK9gcR2tOpkDKpj8bImpzlH0Q=/195/original/threshold_main.PNG)

Thus, you can try to improve the Sub-Universe Sharpe by increasing the Universe of instruments (i.e. selecting Top3000).

## Common Error Messages

**Syntax error in expression.**

Check your spelling of the data fields and operators and ensure that your expression is logical. The tokens (operators and keywords) allowed in your Alpha expression can be found in the Available Market Data and Available Operators pages. Alpha expressions also accept integers and floating point numbers.

**Incompatible unit for input at index 0, expected "Unit[]", found "Unit[CSPrice:1]"**

Unit warnings are provided for reference in simple cases and do not prevent submission. Usually, this warning appears when data fields having two different units are added or multiplied. E.g. if you add "close" to "cap". "close" has units of price but "cap" has units of price*shares. You can safely ignore these warnings if you're sure the Alpha correctly handles data units.
