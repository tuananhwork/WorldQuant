# Parameters in the Simulation results

> **Category**: Interpreting Results | **Last Modified**: 2026-09-18T01:08:25.382865-04:00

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
  


  

    This article explains the main metrics shown on the simulation results page and why each one matters when evaluating an Alpha. It connects return, Sharpe, IR, fitness, turnover, margin, drawdown, PnL, self-correlation, and Alpha status to the broader question of whether a signal is stable, useful, and worth submitting.



In the Simulation result page, you will find a ratings panel in the Stats tab of Results that says Spectacular, Excellent, Good, Average or Needs Improvement depending on your Alpha’s Fitness as shown below:

| Label | Fitness for Delay 1 | Fitness for Delay 0 |
| --- | --- | --- |
| Spectacular | > 2.5 | > 3.25 |
| Excellent | > 2 | > 2.6 |
| Good | > 1.5 | > 1.95 |
| Average | > 1 | > 1.3 |
| Needs Improvement | <= 1 | <= 1.3 |

## Return

Return is the gain or loss of a security or portfolio in a particular period. Return consists of the income received plus capital gains, relative to the amount of the investment. In BRAIN, return = annualized PnL / half of book size.

## Sharpe and IR

Information ratio (IR) measures the prediction ability of a model. In BRAIN, it is defined as *the ratio of a portfolio’s mean daily* *returns** to the volatility of those returns:*

where PnL is the daily profit and loss, in dollars.

Sharpe is the annualized version of the IR statistic, i.e. Sharpe = sqrt (252)*IR ≈ 15.8*IR; where 252 is the average number of trading days (days the markets are open) in the USA in a year.

Sharpe or IR measures the returns of an Alpha while attempting to identify its consistency. The higher the IR, the more consistent the Alpha’s returns are, and consistency is an ideal trait. High Sharpe (or IR) is more desirable than just high return.

*Note: Sharpe and* *IR* *may be defined somewhat differently elsewhere than in* BRAIN*.*

## Fitness

Fitness of an Alpha is a function of Returns, Turnover and Sharpe:

Good Alphas have high fitness. You can optimize the performance of your Alphas by **increasing Sharpe (or returns) and reducing turnover**. Improving one factor normally has an adverse impact on the other factor. As you work on optimizing your Alpha, an improvement in its fitness is an indication that your changes are having a positive impact.

## Cumulative PnL Chart

**Cumulative PnL Chart:** A graph (shown below) of an Alpha’s performance (PnL) over entire simulation. This graph can be zoomed in by clicking and dragging below the plot area. Start and end dates for PnL plotting can also be changed here. Clicking the Sharpe Ratio in dropdown menu at the upper right from PnL graph displays the Sharpe ratio graph (Sharpe over time). Make sure that the PnL graph has an upward trend, the Sharpe is high and the Drawdown is kept to a minimum.

![Cumulative PnL](https://api.worldquantbrain.com/content/images/q9drQriu1gSqBNnw2eoWE6U88VY=/9/original/Cumulative_PnL.png)

## IS Summary

**IS Summary:** Scrolling down to the Stats block (shown below) of the simulation results shows various metrics about the Alpha's performance.

![IS_Result.PNG](https://api.worldquantbrain.com/content/images/Mo8HCP_leffAynw_hsX6NAj4XKc=/260/original/IS_Result.PNG)

**Year:** The year on which the data was simulated. The last row shows the Alpha’s performance over all years.

**Long/Short Count:** The number of instruments in long or short positions, respectively.

**Sharpe**: Sharpe = IR * Sqrt(252), where IR = Avg(PnL)/Std_dev(PnL) over the observed time period.

**Fitness** is defined in the Alpha Performance help page: Fitness = Sharpe * sqrt(abs(Returns) / max(Turnover, 0.125)).

**Returns:** The return on capital traded: Annual Return = Annualized PnL / Half of Book Size. It signifies the amount you made or lost during the period observed and is expressed in %. Book size refers to the amount of capital (money) used to trade during the simulation. Book size is constant and is set to $20 million every day throughout the simulation. Profit is not reinvested, and losses are replaced by cash injection into the portfolio. BRAIN assumes you have $10 million and will invest in assets up to $20 million. This is called leverage. Performance (like Returns, Sharpe) is computed on a base of $10 million.

**Turnover:** Turnover signifies how often one trades. It can be defined as the ratio of value traded to book size. Daily Turnover = Dollar trading volume/Book size. Good Alphas have low turnover, since low turnover means lower transaction costs.

**Margin:** The profit per dollar traded; calculated as PnL divided by total dollars traded for a given time period.

**PnL**: Profit and Loss (PnL) is the money that the positions and trades generate (which means it is the amount of money you lost or made during the year), expressed in dollars.

daily_PnL = sum of (size of position * daily_return) for all instruments, where the daily return per instrument = (today’s close / yesterday’s close) – 1.0.

**Drawdown** - the largest reduction in PnL during a time period, expressed as a percentage. It is calculated as follows: find the largest peak to trough drawdown in PnL, and divide its dollar amount by half of book size ($1

## Self-Correlation

**Generate Self Correlation:** Clicking the Down Arrow button in a Self Correlation row will produce a table with the performance statistics of up to the 5 most correlated Alphas you submitted that qualified for OS testing. This information is meant to help the user ensure they have a diverse set of Alphas. This information can also be accessed by clicking on the Alpha in the Alphas page.

![Correlation](https://api.worldquantbrain.com/content/images/6nYq2R2YwLwHF4Vx5OySMgMjbXo=/39/original/Correlation.PNG)

## IS, Semi-OS & OS

The rolling 5-year In-Sample simulation period begins seven years ago and ends two years ago, updating daily. Using simulation settings, you can divide your In-Sample (IS) period into a Train and Test period. The Train period can be utilized to develop your Alphas and SuperAlphas, while the Test period is ideal for validating them. An Alpha developed based on the simulation results of training period and performs well in both periods is likely a strong candidate for submission and may have avoided overfitting.

The latest two years of data, the Semi-OS, are hidden for scoring and testing purposes. Consultants have access to a 10-year In-sample period, instead of 5-year.

Keeping the last 2 years of data hidden leads to higher confidence in the Out-Sample (OS) performance of Alphas and their scores. Statistics shown in the OS Tab of **My Alphas** page will be populated as data becomes available by each passing day.

![IS, Semi OS and OS](https://api.worldquantbrain.com/content/images/GBxJv7oA55p6vNjbyby5-t8lTIw=/290/original/image_2.png)

## Alpha Statuses

- Following successful simulation, the Alpha is labeled as "UNSUBMITTED."
- Upon submission, the Alpha is assigned the "ACTIVE" status.
- For consultants, ACTIVE Alphas are qualified to accumulate weight and are eligible to contribute to the consultants' quarterly payments, as further described in their respective consulting or service agreements. This ACTIVE status will be kept until the dataset they rely upon is decommissioned or if WorldQuant otherwise decommissions an Alpha, in its discretion.
- In case the dataset in no longer available or there is prolonged underperformance of the Alpha in the Out-Sample period, the Alpha's status is revised to "DECOMMISSIONED".
- Decommissioned Alphas do not accrue weight and are not eligible to contribute to your quarterly payment.

![Alpha Lifecycle](https://api.worldquantbrain.com/content/images/YmSm8cBVOMDvyDAQbW2aqo7AiaU=/279/original/lifecycle_alpha_latest.png.jpg)
