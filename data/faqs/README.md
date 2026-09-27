# WorldQuant BRAIN Official FAQs Guide

Tổng hợp 173 câu hỏi & trả lời chính thức từ WorldQuant BRAIN hỗ trợ giải quyết thắc mắc về tiêu chí Alpha, tương quan (Correlation), kiểm thử Sub-universe, cấu trúc dữ liệu, và nguyên tắc vận hành.

## Danh mục: Introduction (1 câu hỏi)

### Q: What's BRAIN platform all about?
[{"type": "TEXT", "value": "
BRAIN platform is a web-based tool for backtesting trading ideas. An Alpha is a concrete trading idea that can be simulated historically.

", "id": "73953f06-29ac-4322-9ab9-043392a17969"}, {"type": "IMAGE", "value": 1, "id": "dc952500-0187-4133-b933-2669ba60e59d"}]

## Danh mục: Operators (12 câu hỏi)

### Q: What is the difference between crossover and mixing signals?
[{"type": "TEXT", "value": "
If there are different components of an Alpha say, and when used in combination, the positions taken by one part is reduced/changed due to the inverse positions taken by another part, it would be cross-over. Mixing would be if you combine two completely different ideas just to improve the performance. But we recommend not doing it at Alpha level. Mixing might also lead to cross-over. Expression Operators

", "id": "948cd92b-c090-46bf-a226-730836b57b01"}]

### Q: Can you explain what decay is again?
[{"type": "TEXT", "value": "
 Combine today's Alpha value with previous days' values, decay is a smoothing operation.\u00a0 A linear decay will transform the Alpha vector into one that is the average of the Alpha values over the last X days. It is used to reduce turnover. It smoothens the changes in your position across days. 

", "id": "dd6af972-86b7-44ec-a78d-094ef6702a80"}]

### Q: Is the delay days in trading days or calendar days?
[{"type": "TEXT", "value": "
 Delay days is in trading days. 

", "id": "dfef9b50-941b-493a-9afd-589bd61af9c3"}]

### Q: Is there a scenario where delay-1 can be more useful than delay-0?
[{"type": "TEXT", "value": "
 Delay-1 work on longer duration signals and don\u2019t have to deal with intra-day noise. Delay-0 tends to have higher turnover and is more expensive to trade. Both have application to different trading scenarios. 

", "id": "9eb733cf-5eda-479d-a9f3-871cc90f5f2c"}]

### Q: Why would we want to use delay-1 while delay 0 has better performance?
[{"type": "TEXT", "value": "
 Delay 0 has better performance but that performance comes at a cost - transaction cost. Delay 1 has lower transaction cost and can make same or more PNL at a lower performance level. It depends on the Alpha author - does he/she have a better understanding of market microstructure to better use short term signals. 

", "id": "0114d49d-ffe5-422a-bd97-d26f7e67e173"}]

### Q: Do you recommend greater decays in Alpha or do normally shorter decays lead to better Alphas?
[{"type": "TEXT", "value": "
It depends on the idea. Your final turnover must be <= 40%. Large decays smooth the signal. But all smoothing leads to some information loss from the signal. 

", "id": "2099bef0-7a93-4a7d-ab8a-fc7415f4a481"}]

### Q: I have made some Alphas where I am getting a Sharpe ratio of above 2.9 but my turnover tends to close to 90%, Can you please suggest me ways to reduce it?
[{"type": "TEXT", "value": "
You should try to keep turnover below 40% in your Alphas. One of the ways to reduce turnover is to use Decay simulation setting. If your Alpha is changing very rapidly, using a decay setting equal to N days would average out the Alpha over N days, and reduce the daily turnover. However, the performance could change substantially.
Another way could be to use "Rank" function on your Alpha.

", "id": "e6d0e8c5-6085-4c72-8c5a-2cc51e03fcde"}]

### Q: What is the operation truncate used for?
[{"type": "TEXT", "value": "
 In order to avoid\u00a0investing or betting on one\u00a0single stock heavily and thus exorbitantly,\u00a0we had an Alpha operation called \u201cTruncate\u201d. Say truncate is settled\u00a0at 10%, when a stock position\u00a0moves over 10%, this operation\u00a0would cut its position to 10%. 

", "id": "801f4cfa-8757-4bad-9458-fd0d1c6e2a2c"}]

### Q: Could you explain more about the Rank function? Why it is between 0 and 1? And how to use the return of this function?
[{"type": "TEXT", "value": "
Let's say you have a vector of values. Rank will sort them and assign uniformly values between 0 and 1 based on its rank in the list. So the values of the resultant vector (i.e. Alpha weights for each instrument) will be in decimal \u2013 kind of like percentage. Depending on the rank of weight corresponding to each instrument, investment will be allocated to the vector (long and short) and a PnL will be generated. You could say Rank defines depth of investment allocated for each instrument (be it long or short). 

", "id": "9a2a0f71-b2e3-4637-9695-be26c393b377"}]

### Q: Booksize - long and short should be equal at end of day?
[{"type": "TEXT", "value": "
 When we neutralize, money allotted for going long and short will be equal at the end of the day. I.e. The total investment (Booksize) will be split in half (one half for long and other half for short). 

", "id": "1cc81509-f631-4228-b344-ca41a7f39287"}]

### Q: What's the use of Rank(x)
[{"type": "TEXT", "value": "
Rank is useful in evenly distributing the Alpha values based on their relative values. This helps in removing outliers which might lead to weight concentration only on a few stocks. By taking rank you can ensure that there is not a lot of money on a single stock.

", "id": "151d0822-66a5-4d41-aa0e-83bdceb6cc14"}]

### Q: I want to know how scale(x, scale=1, longscale=1, shortscale=1) function can be used? What does it mean by the definition given in the BRAIN platform document?
(((scale(x, scale=1, longscale=1, shortscale=1)-Scale Alpha x so that its Book size is 1, i.e., the sum of abs(x) over all instruments is 1. To scale to a different book size, say 1000, use scale(x, scale =1000, longscale=1, shortscale=1) * 1000)))
[{"type": "TEXT", "value": "
Let\u2019s take an example: suppose close data comprises of 4 close prices(for 4 tickers on 1 date). ie. close=(1, 8, 4, 7)
If close is scaled, the each element of close will be divided by the row's summation. ie. 1+8+4+7=20
Therefore scale(close)=(1/20, 8/20, 4/20, 7/20)
This can be multiplied by a quantity or left as it is.
 Scaling is done for normalization of data.

", "id": "d73a7537-b951-4fdd-9093-aecb259aaec8"}]

## Danh mục: Correlation (5 câu hỏi)

### Q: Can a user check correlation among his own Alphas?
[{"type": "TEXT", "value": "
To check the correlation of your own alphas use the 'Alpha to list' and 'Alpha lists' tools available on Alphas page and Simulate page in the right upper corner.

", "id": "0f3c0ff6-b275-467b-9b18-4b20769b04b1"}]

### Q: When we improve an idea, we want to check its correlation with the original idea ASAP.
[{"type": "TEXT", "value": "
In order to do so, please use the 'Alpha to list' and 'Alpha lists' tools available on Alphas page and Simulate page in the right upper corner. You can also use 'Generate Self Correlation' button to see the top 5 alphas submitted by you before.

", "id": "8dac732b-ac14-4dd1-8581-f648a2d67c24"}]

### Q: How do I know whether a group of my submitted Alphas are highly correlated?
[{"type": "TEXT", "value": "
Please use the 'Alpha to list' and 'Alpha lists' tools available on Alphas page and Simulate page in the right upper corner.

", "id": "b0202c44-5eeb-4103-8eca-8fa1f29f37a1"}]

### Q: Is correlation being tested with all user’s Alphas or just with my Alphas? What is the correlation in out-sample testing webpage.
[{"type": "TEXT", "value": "
 It is tested and compared with your own Alphas until you become a Consultant. Then the whole alpha pool will be used to measure the correlation. 

", "id": "295f42fa-2239-48c1-bca1-13f3d863b03e"}]

### Q: I have an Alpha expression which is showing GOOD Sharpe for both delay1 and delay 0; so i want to know are they correlated to each other?
[{"type": "TEXT", "value": "
 Correlation here doesn't mean correlation of formulas, but correlation of PnL graphs and hence can be found by comparing the PnL graphs of the 2 Alphas(one with delay 0 and other delay 1). 

", "id": "d2fcd103-51b9-470e-add3-0c23dd0ed263"}]

## Danh mục: Universe (7 câu hỏi)

### Q: Are the stocks from a US stock index?
[{"type": "TEXT", "value": "
No. BRAIN platform only trades liquid stocks. BRAIN platform provides standard universes like TOP3000, TOP2000, and TOP1000 etc. The TOP-N universes are comprised of N stocks of the region with the highest average dollar volume over the past 3 months. For example, in the top liquid universes, TOP3000 is a set of 3000 stocks with highest liquidity in 3-months period.

", "id": "431a8e81-592f-476f-92b2-fbfcaa11d8eb"}]

### Q: How can I invest in a financial entity of a universe by only looking at one chart only since the only chart I get every time when I submit my Alpha is the Russel’s index chart?
[{"type": "TEXT", "value": "
Russell 3000, mentioned in the Help documentation and videos, is an index that consists of a pool of stocks. Our universes also consists of a pool of stocks, not necessarily the same as Russel's and hence does not exactly mirror the Russel. It just mimics the dips in which market has crashed(which effected almost all stocks at that time). It isn't the Russel index itself. Also, please note that we donot disclose the origin/documentation/raws of our stock's dataset.
This research is based on pattern recognition of the performance of a universe of top liquid stocks and not on performance of a certain stock or a particular collection of stocks. This is why we neutralize the portfolio before testing/submitting an Alpha.

", "id": "9d2b3c3d-92fa-4ef7-84bf-1ccc3e441cbd"}]

### Q: How can I make a single stock Alpha?
[{"type": "TEXT", "value": "
No, you cannot make a single stock Alpha in BRAIN platform. We are working on statistical arbitrage. With the development of information technology, information processing, automatic trading, etc., the market is always close to 100% efficiency but is never at 100%. We seek to arbitrage profit from this inefficiency.

It is difficult to predict one stock\u2019s future return. But if we bet on a lot of stocks every day and if accuracy is positive, then we can expect to make money statistically. One stock error because of noisy data will not hurt the whole performance. The process of betting many stocks every day is called statistical arbitrage, which is what BRAIN platform does.

Statistical arbitrages are also called Alphas. A good StatArb model usually involves a large number of securities and may have short holding periods, with positive returns expected in the long run.

", "id": "b1f6354c-b7af-44d6-b4fe-0e28ef30987c"}]

### Q: Can we design Alpha's targeting specific stocks, rather than just Top 2000, Top 3000, etc.?
[{"type": "TEXT", "value": "
 No. You can customize your Alphas to sectors (sub-industry) but can't pick individual stocks. 

", "id": "b885f5fb-9832-4a4b-b709-ce23c9fa51c9"}]

### Q: If I use universe 3000, do I trade all the 3000 equities? Can I choose some of the 3000?
[{"type": "TEXT", "value": "
 Yes if universe TOP3000 is chosen then approximately 3000 stocks are traded. You can choose some of the 3000 by assigning NAN values to the ones you not want to be chosen, but there should be a logical reason behind such Alpha assignment. 

", "id": "224a2ca4-45fa-492e-81cd-af4e54c6119f"}]

### Q: Can you please explain Universes top 2000, top 500, etc.?
[{"type": "TEXT", "value": "
 Universe is the vector (or basket) of instruments that are the most liquid in the market. Top 500 will be the top 500 volume based instruments. Top 2000 is a basket of 2000 most liquid stocks in the instruments in the market. TOP500 is therefore a subset of TOP2000. Same definition applies for the rest of the universes \u2013 TOP1000, TOP3000, etc. 

", "id": "89492821-6e78-4502-9c84-92c9212f26a7"}]

### Q: I would like to know if all the indices we are working on are Russell indices? I am not sure about the indices below 2000, are they a subset of Russell-3000?
[{"type": "TEXT", "value": "
Russell 3000, mentioned in the BRAIN platform documentation and videos, is an index that consists of a pool of stocks. Our universes also consists of a pool of stocks, not necessarily the same as Russel's and hence does not exactly mirror the Russel. It just mimics the dips in which market has crashed(which effected almost all stocks at that time). It isn't the Russel index itself.
This research is based on pattern recognition of the performance of a universe of top liquid stocks and not on performance of a certain stock or a particular collection of stocks. This is why we neutralize the portfolio before testing/submitting an Alpha.

", "id": "aeb7f29d-1351-49b9-8a07-0af6da62629b"}]

## Danh mục: My Alphas (8 câu hỏi)

### Q: Can you give meaningful names to your Alphas?
[{"type": "TEXT", "value": "
 Yes, you can give meaningful names to your Alphas. You need to go to the My Alphas page and click on the Alpha Id to rename it. 

", "id": "05930ed8-d460-4a05-bfed-7af83386530b"}]

### Q: I want to ask that will the quantity of the Alpha become one of standards in assessing candidate's performance. In other words, do I need to delete my Alphas which perform not well?
[{"type": "TEXT", "value": "
It is not required for you to delete your poor performing Alphas, we understand that it takes some time and effort to get familiarize with BRAIN platform and make good Alphas. Good luck and keep trying out new ideas.

", "id": "e042fe27-9cda-4064-9adf-c3ecb7b5e7d5"}]

### Q: Can you group “logically similar” Alphas together in the My Alphas table? Currently you can sort by Date Created and some other fields but I want to be able to indicate that a given group of expressions are different versions of the same basic idea and group them together for visual clarity.
[{"type": "TEXT", "value": "
Yes, you can do it by using Alpha lists feature of BRAIN platform. It provides a feature to group a list of different alphas for visual clarify and comparison

", "id": "2901ebe6-aa52-47cc-91a3-ef4fb62e2308"}]

### Q: If the author can add tags/notes (may be name simulations instead of numbers) to each simulation in 'Alphas' page. It will be very useful to search for Alphas. For example one could use a tag name #factor. One can simply try these factors by copying them instead of typing every time. If this facility is already available, please let me know.
[{"type": "TEXT", "value": "
Thanks for your good suggestion. Currently, the name region of each Alpha can be editable if you click it. Please try to rename your Alpha. Filters can be used by name parameter, so you can search the Alpha easily.

", "id": "adf23b7a-c66c-45de-bbe9-ebe092ea2e70"}]

### Q: What do in sample and out sample mean? And are their neutralizations the same?
[{"type": "TEXT", "value": "
 

In-Sample - This section has a summary of the performance of Alphas  up to the date they were first simulated on. I.e. In-sample performance  of an Alpha is the performance obtained from back testing on historical  data. This is the performance you see on the results page when  simulating an Alpha.
 

Out-Sample - Out sample performance of an Alpha is the performance after  its date of submission. It is the \u2018real world\u2019 performance on Alpha.  The \u2018Out-Sample\u2019 tab shows the performance over various time periods.  For selected Alphas we run out of sample simulations, the results are  shown here. The data displayed for these Alphas are - Name, Test Date,  Sharpe over various periods(e.g.: Sharpe30 is for 1 month and Sharpe 360  is for a year), Total Out Sample Sharpe, Correlation Stats (with your  own Alphas, threshold being 0.5 to 0.7) and Rating (on a scale from 0 to  100).

The Neutralization setting for your in-sample and out-sample Alphas are the same.\u00a0

", "id": "7b76d654-d5de-4335-ade7-fce3a409306d"}]

### Q: Why are all my Alphas being named anonymous?
[{"type": "TEXT", "value": "

In BRAIN platform, all the Alphas are automatically marked 'anonymous' until you explicitly rename them from the Alphas tab.

", "id": "8a04688f-a323-4598-b547-f08769140c31"}]

### Q: I am not very clear about the data construction of Out-sample. Do you mind tell me some specific things of Out-sample data?
[{"type": "TEXT", "value": "
Instead of a fixed start and end date for In Sample (IS) simulation, the 5 year IS simulation starts 6 years before and ends 1 year before the present date. This is a rolling 5 year window which changes every day. The most recent year of data is hidden and used for scoring and testing. Statistics shown in the OS Tab of My Alphas page will be populated as data becomes available by each passing day. 

Keeping the last year\u2019s data hidden completely leads to higher confidence in the OS performance of alphas and their scores. It will also protect against selection bias, and may help expedite usage of research consultant alphas in production strategies.

", "id": "999ebd8b-2297-40a9-9d5e-e1d8ec1c1104"}]

### Q: Why do my Alphas in out sample show NA, is it negligible or is there some other issue?
[{"type": "TEXT", "value": "
  

Users will not be able to see all OS statistics shortly after the first OS simulation is done. They will have to wait for these statistics to be calculated as new data becomes available daily on a rolling basis. For example, the Sharpe125 field will be populated only after 125 trading days have elapsed since the alpha was submitted for OS Testing

", "id": "eaf41841-4502-4f68-a889-7ea991f9db10"}]

## Danh mục: Career Opportunity (5 câu hỏi)

### Q: Can a quant have a part-time internet based consultant position permanently? Or if one doesn't get promoted for full time, it means you are out of the position?
[{"type": "TEXT", "value": "
 Since this is new, there is no precedence.\u00a0 If someone is effective as a  part time Quant and wants to stay that way, it may be a good win-win  for all. 

", "id": "e4274a8d-724b-4171-84b1-043076f78991"}]

### Q: Do we need programming experience as well?
[{"type": "TEXT", "value": "
 Not necessary, but general concepts will be helpful. We wanted to remove the programming barrier in this process. 

", "id": "a27d4e4d-51e2-4219-b60e-4e8205708f9d"}]

### Q: I am well versed in Java, C, and C++.  Is there a way that I can use those languages ?
[{"type": "TEXT", "value": "

For BRAIN platform, you can make alphas only in Expression mode. Full time Quants typically use C++ but we wanted to remove the CS barrier for this.

", "id": "d956a549-3c60-4d4f-bdc9-a254d8c475df"}]

### Q: Do we need to have a deep financial knowledge about market to come up with ideas for alpha? What should be approach to generate an alpha?
[{"type": "TEXT", "value": "
Financial knowledge is helpful but not necessary to have deep knowledge. Here are some Suggested Readings. Deep financial knowledge isn't necessary but would certainly help. There is a spectrum of approaches from pure statistical analysis to pure market intuition. In general, try to come up with some intuition from market research (on whatever level) and then refine your idea using the data. Sometimes a failed alpha will give you the idea for a successful one.

", "id": "b815f65b-6d80-4fee-a045-cce87fcb02e3"}]

### Q: I missed the latest webinar. Is there another one coming up or can I view a recording of the same?
[{"type": "TEXT", "value": "
Please refer to Events page on BRAIN platform menu. We will update training records on it.

", "id": "99afcb51-cc16-40bf-a6e9-cf4edc0ef120"}]

## Danh mục: Alpha Performance (18 câu hỏi)

### Q: How can I pick up a good expression? What’s the threshold for each ratio, such as turnover ratio, max drawdown?
[{"type": "TEXT", "value": "
  Please refer the Alpha Performance\u00a0to find the latest info. 

", "id": "cc905e0f-4798-4efb-81f4-96386fad87a0"}]

### Q: The simulation is ranked by five levels, Spectacular, Excellent, Good, Average, Inferior. What are the criteria that an Alpha must satisfy?
[{"type": "TEXT", "value": "
 

There is an internal threshold which is configurable in terms of Sharpe.

However, the levels given above are another measurement independent of this.

", "id": "a6f9d5e0-7d02-4835-9f48-9ab28a231c9b"}]

### Q: Where's the Alpha output vector generated?
[{"type": "TEXT", "value": "
BRAIN platform does not show the contents of the Alpha vector in the simulation result page.

", "id": "3ed7c66e-76f9-4a7a-8fc2-370d6fbe15ec"}]

### Q: What are the characteristics of a good Alpha? How can I maximize my result?
[{"type": "TEXT", "value": "

Originality of idea is essential. The Alpha should be robust. An Alpha should have a minimum Sharpe of 2.00 for delay 0 Alphas and 1.25 for delay 1 Alphas to be eligible for Out of Sample testing. Along with having a minimum Sharpe, the alpha must fulfil the Fitness criteria. Also make sure the Returns are high and Turnover is less than 40% and Drawdown should be kept to a minimum. It\u2019s not just about PnL, but also about the impact. Robust performance in liquid universes is needed. OS Sharpe, as well as the drop in performance of IS vs. OS Sharpe are important

Alphas with good performance are valuable to us. If you see an Alpha in the Out-Sample tab, you can be sure it is valuable.

Think of ideas in arbitrage view. Try different operations (decay, neutralization, etc.). Try new formulas instead of changing one formula. Don\u2019t try putting together nonsensical expressions. E.g.: ***adv20 + close***, which is essentially volume + price which doesn\u2019t make sense.

Do not over-fit parameters. Doing this hurts performance

*Note: Over-fitting here refers to changing the Alpha expression slightly in a nonsensical way, just to get a good IS Sharpe; e.g.: slightly changing the constants in the expression, changing the power of a parameter from 2 to 2.5, static flip sign of some sectors etc. This shouldn\u2019t be done since it will inevitably fail the OS test constraints.*

", "id": "f1423c3e-627f-4790-84ab-a354922bafe1"}]

### Q: I have felt a lack of information on the fitness of an Alpha. There has been a scant info in the help vids and the documents. If you can help out with the parameters that affect and change the fitness of an Alpha, I could improve the quality of my Alphas substantially.
[{"type": "TEXT", "value": "
The fitness of an Alpha is a function of return, turnover and Sharpe. Good Alphas have high fitness. So please make sure the return and Sharpe are high and the turnover is low.
 Return: ***Annual Return = annualized PnL / Size***. It signifies the amount you made or lost during the period observed and is expressed in %
 Turnover: It signifies how often one trades. ***Daily Turnover=Trading_volume / 2 * Size***. Good Alphas have low turnover (Less than 40% is better).
 Sharpe: ***Sharpe = Avg(return)/Std_dev(return)*** over the observed time period. An Alpha should have a minimum Sharpe of 2 for delay 0 Alphas and around 1.25 for delay 1 Alphas to be eligible for Out of Sample testing.

", "id": "f6eeeb61-2142-403c-9915-36e677799583"}]

### Q: When you are developing your own Alphas, which measures do you look at to optimize?  It's very difficult to consider optimizing 10 different things at the same time, right?
[{"type": "TEXT", "value": "
Keep turnover less than 40%. Try to keep ***Avg ret/ Drawdown ratio >1*** and sharp ratio consistent and above 1.25 in delay1, there is no one optimization function as such. In case you want to streamline your efforts, it is a good idea to develop a personal optimization function taking into account all parameters like Sharpe, return, turnover etc.

", "id": "c27325c7-8156-4e0c-b14d-3bfc5c5b94cd"}]

### Q: I want to smooth the PnL curve such that the sudden fluctuations in curve are minimized. What factors shall I focus on to do so?
[{"type": "TEXT", "value": "
 

There can be some reasons for sudden jumps.

1) Because the Alpha values are frequently  changing from NAN to non-NAN or vice versa. You can use backfill  function to take care of this.\u00a0
 2) The other reason is that the Alpha values change rapidly from time to  time. Thus decay or taking average in Alpha formula can help you in  making the curve smoother.
 3) It also may be because of too much money on one stock and if the  stock value has a jump then the PNL will also have a jump in it. To  tackle this you can set stock weight in sim settings to non-zero value  between 0 and 1, preferably less than 0.1.

", "id": "42fe4708-9426-405e-8edc-5a038a6d0007"}]

### Q: I always get a max draw down in initial years why is this happening?
[{"type": "TEXT", "value": "
  

It is probably because in some years, markets were more volatile than normal. Please make sure that you don't bet in the direction of market and always use the neutralization operation. If still your drawdown is very high, then you might consider modifying your idea or its implementation.

The max draw down occurs in which year, depends on the idea itself. If you are implementing an idea, which did not fare well in a specific year and your Alpha would lose money in that year. If you try to implement a different idea, then you might get worst performance in some another year. It is also possible that some ideas, actually perform better in a volatile period than in other years. 

", "id": "eb249e0e-852f-4072-8ba2-bfd2ed3e6dd0"}]

### Q: Is it necessary to have turnover <40% for the Alpha to be evaluated?
[{"type": "TEXT", "value": "
  It is not necessary, but it is advisable. High turnover Alphas are hard  to trade in the real world where transaction costs are involved. \u00a0I  think you should focus on Alphas with decent Sharpe (>2.5) and  reasonable turnover (< 40%). And you should always remember to keep  trying out new ideas. 

", "id": "d791e51d-9215-4e6c-9132-1fc332372b0c"}]

### Q: Which parameter among results is valued most in BRAIN platform by WorldQuant?
[{"type": "TEXT", "value": "
It is a combination. For example, a very good Sharpe with low turnover is not the standard constraints that your Alphas have to meet. There are several factors that we consider. You will see more in the training.

", "id": "ac37815e-e5ef-4116-b008-55877ec34d37"}]

### Q: Do you measure risk of the Alpha just by the drawdown or are there other indicators? Is turnover one of them?
[{"type": "TEXT", "value": "
 All the performance parameters (IR, return, drawdown, margin, turnover)  all are important. You have to optimize all. (Mean Ret)/ (max  Drawdown)>1 is good. 

", "id": "5c392eed-541a-41e6-af2b-9b0077156111"}]

### Q: What does the grey line in PnL graph indicate?
[{"type": "TEXT", "value": "
 Sharpe is indicated by the grey\u00a0line along with the cumulative profits graph if you\u00a0turn it on.\u00a0 

", "id": "144bcf01-0c75-4e50-9538-97eb8f36c7c5"}]

### Q: What is transaction cost? And is it important?
[{"type": "TEXT", "value": "
 Transaction cost is the amount of money one need to pay to the broker to  provide the trade. T-cost should be kept to a minimum and strongly  affected by the Turnover of alpha. Thus it is a good practice\u00a0to keep  the Turnover as small as possible when developing alphas. 

", "id": "09da0533-e66e-4713-9f52-b361e553ef8d"}]

### Q: What is the full expression of PnL?
[{"type": "TEXT", "value": "
 

Profit and Loss (PnL) is the money that  the positions and trades generate (which means it is the amount of money  you lost or made during the year), expressed in dollars.

***daily_PnL = sum of (position * daily_return)***

(the daily return is per instrument ***(today\u2019s close / yesterday\u2019s close) \u2013 1.0)***

", "id": "735a8f77-93a2-453e-9f15-46a50dc3b5d5"}]

### Q: Is the PNL shown for all 2000 stocks together or individual stocks?
[{"type": "TEXT", "value": "
 All the results (PnL, Sharpe, etc.) of all 2000 stocks together. The  cumulative PnL graph shows PnL of all shares in selected Universe  against time period. 

", "id": "b489809e-44c1-470f-84c5-f95a6abdffad"}]

### Q: Does positive PnL mean a profit?
[{"type": "TEXT", "value": "
 Yes, it does not include transaction costs, which is why Turnover is  also important.\u00a0 For example, high PnL with high turnover may result in  much lower gain or even loss based on the full cost. 

", "id": "a9bb5b54-53b3-434b-93ab-a3891522ad81"}]

### Q: Does the simulation include trading costs?
[{"type": "TEXT", "value": "
 No. But turnover is a good proxy to judge transaction cost. 

", "id": "7150d838-347e-446e-bf8a-173d234b4c23"}]

### Q: Could you please throw some light on meta score and meta alpha count?
[{"type": "TEXT", "value": "
 

The Meta Score looks at each user's alpha  pool as a whole and assigns a score based on the Sharpe of the  combination, the average turnover of the alphas in your alpha pool and  correlation.

You should keep the following points in your mind while developing alphas:

- Spend time improving the signal,  lowering the turnover to the appropriate range for the delay and  ensuring the idea is unique enough.
- Submitting alphas with noise, variation of the same idea or fitting the data will not really help in improving the meta score.
- Diversifying the alpha pool by developing lesser correlated ideas (self-correlation<= 0.5)\u00a0 will improve your meta score.
- Develop alphas with high sharpe and try to keep the turnover less than 50%.
Meta Score will increase as you add value  to the pool where value comes from signals (alphas) that are different  (low self correlations) and performance is high. Meta alpha count is the  number of alphas that are included in the meta for calculating the meta  score.\u00a0We apply few tests on the entire pool of your submitted alphas  to filter them\u00a0for meta scoring. Based on these tests, the alphas are  selected for meta\u00a0scores. Metas can include the un-scored alphas too.\u00a0

", "id": "fbcce9eb-4729-44e7-b26c-3c0ffb15b48d"}]

## Danh mục: Brain and Alphas (16 câu hỏi)

### Q: What is the difference between crossover and mixing signals?
[{"type": "TEXT", "value": "
Answer: If there are different components of an Alpha say, and when used in combination, the positions taken by one part is reduced/changed due to the inverse positions taken by another part, it would be cross-over. Mixing would be if you combine two completely different ideas just to improve the performance. But we recommend not doing it at Alpha level. Mixing might also lead to cross-over.

", "id": "e1e24b5e-f691-4931-8acc-ec7ca4888dd5"}]

### Q: I tried to code the Alpha based on the paper or books recommended by WorldQuant, but they performed much poorer than my improvised one. How can I improve from the academic results?
[{"type": "TEXT", "value": "
Academic results are just to be used as a guiding light or a place to start your Alpha research. Exact implementation of the model mentioned in the paper may not be efficient because of many reasons. Implement the idea in the papers in their most elementary form and then improve them by filtering or weighing based on factors, better implementation of the model etc.

", "id": "2ce6615e-8541-4a1b-b456-9ab419dd78ab"}]

### Q: Does BRAIN platform work with every browser?
[{"type": "TEXT", "value": "
Answer: Officially supported desktop browsers:

- Internet Explorer 9 and above

- Firefox 3.6 and above

- Chrome

Safari 5.1 and above, and most versions of Opera, while not officially supported, may work fairly well. All desktop OSs that can run a supported browser are supported. There is partial support for mobile devices including Android and iOS (no guarantees here). If it doesn\u2019t work on a particular browser, please report it to  support@worldquantbrain.com 

", "id": "eec2751d-0d88-42d5-9745-cf180b97105d"}]

### Q: How do you get each stock position from expression result?
[{"type": "TEXT", "value": "
 Below figure shows the sequence of operations/ transformations that are applied on an Alpha: 

", "id": "ae903d9a-55e1-4ffa-9e3b-4377b6946ed2"}, {"type": "IMAGE", "value": 25, "id": "35d44cde-7bc9-4944-b7f0-ec9d582e36e7"}]

### Q: I am wondering if it is possible to abort a running simulation?
[{"type": "TEXT", "value": "
 We have a cancel simulation button that appears after simulating an alpha. 

", "id": "ac354378-4269-4e6d-9380-e887e235111c"}]

### Q: When I type into the expression box, I see some suggestions. Do they come from my own history or from all users’ history?
[{"type": "TEXT", "value": "
 The textbox contains available data and operators: it provides the corresponding expression when you are typing. 

", "id": "140435ff-f65f-4c7c-9250-0b0f7e72b458"}]

### Q: Where is my profile? How can I change my password?
[{"type": "TEXT", "value": "
 You can view your profile at My Account\u00a0and change your password at\u00a0Change Password. 

", "id": "277d2304-c74f-4f75-92eb-79d86805f34f"}]

### Q: Even after searching a lot, I am unable to find out more information about stock weights. Can you please provide more information about the same?
[{"type": "TEXT", "value": "

Alpha value for a stock represents the weight of that particular stock in the complete portfolio. This is how it works:

1) You use an Alpha expression to assign Alpha values for each stock in the universe.
2) Operations like neutralization, decay are then applied on these Alpha values as specified by the user.
3) These new Alpha values assigned to each stock are then converted to the amount of money allocated to a stock by scaling it to booksize.

This stock weight is thus nothing but the weight of the stock in the overall portfolio.

Let me give you a simple example, when Alpha = close.
Suppose you have a universe, with just 5 stocks (A, B, C, D,E) and on a particular date (20100104) they have the following close prices (in USD):

Instruments: A B C D E

close: 6 5 2 8 4

Now, you want to use the value of these close prices to calculate Alpha weights on the next trading day. You first start with the Alpha expression, which is Alpha = close. So you first make a vector of "close". i.e. (6, 5, 2, 8, 4). [Note: If your expression were Alpha = 1 / close, you'd have made a vector of "1 / close", i.e. (1/6, 1/5, 1/2, 1/8, 1/4) = (0.167, 0.2, 0.5, 0.125, 0.25). ]

Now you have the vector (6, 5, 2, 8, 4), this is not a vector of weights. A vector of weights needs to be normalized to 1. So we divide each element by the sum (= 25), so the sum of the elements equals 1.
So the new vector is: (6 / 25, 5 / 25, 2 / 25, 8 / 25, 4 / 25) = (0.24, 0.20, 0.08, 0.32, 0.16). The sum of this vector is 1. And this is our portfolio. We multiply this by the booksize (20 Million), and we get the amount of money we want to bet on each of the stocks.

This was the case when we have set Neutralization = "None". But this makes our strategy ride on market-risk. So, we select Neutralization = "Market". In this case again, we start out by creating a vector of "close" = (6, 5, 2, 8, 4).
Now we make it "mean-neutral", i.e subtract the mean (= 5) from each of the elements, making the sum of the vector = 0.
So the mean-neutral vector is: (1, 0, -3, 3, -1). You can see the sum of the elements is zero.

Now, in order to normalize, we need to ignore the sign and make the sum of elements = 1. So we calculate the sum of absolute values (= 1 + 0 + 3 + 3 + 1 = 8). Now we divide each element by this sum, giving us (1 / 8, 0 / 8, -3 / 8, 3 / 8, -1 / 8) = (+0.125, 0, -0.375, +0.375, -0.125).
Now this is a normalized mean-neutral vector of weights. We multiply this by the booksize of 20 Million USD to get the amount we want to invest on each of the stocks, where a positive sign indicates taking long position and negative sign indicates taking short position. Also, since the positive values add up to +0.5 and the negative values add up to -0.5, we end up investing 10 Million in long and 10 Million in short positions, making the strategy dollar neutral as required.

", "id": "e75b4aad-5659-402a-baab-de6bab08b1ad"}]

### Q: Once we have got the weights of the stocks from the Alpha expression after normalization and all , what is the next step? How do we get the days profit and loss just by the weights assigned by the Alpha expression?
[{"type": "TEXT", "value": "

Suppose you have 3 stocks in your universe - A, B, C.

And for a particular day you have the normalized weights for each of these stocks. Say, weight_A = 0.2, weight_B = 0.3 and weight_C = 0.5.
Now the amount of money I have got to invest is called the "booksize". Suppose my booksize is 100 USD. So I calculate the money I want to invest in each of the stocks:

money_A = 0.2 * 100 USD = 20 USD
money_B = 0.3 * 100 USD = 30 USD
money_C = 0.5 * 100 USD = 50 USD

Now, I buy 20 USD worth of stock A, 30 USD worth of stock B and 50 USD worth of stock C. Now I have a portfolio, which is worth a total of 100 USD.
I keep this portfolio for one full day, and sell it the next day in the simulation period. Now in one day, the prices of stocks A, B and C have changed. So the total value of my portfolio has also changed, say from 100 USD to 105 USD. So, I have made a profit of 5 USD on that day.
Now I again calculate the Alpha values for the stocks, and again calculate weights, and again buy 100 USD worth of portfolio. [Note: In BRAIN platform, we use constant booksize for all the days, regardless of whether your portfolio makes money or loses money.]
The booksize used by BRAIN platform is 20 Million USD for the US based stocks.

This is repeated for each day in the simulation period to calculate and plot the cumulative PnL.

", "id": "a310d1ba-1f7a-47b7-a140-323b870e8063"}]

### Q: Aren’t we supposed to focus on short term trading? Why is the time interval of several years? Is that just for demonstration purposes?
[{"type": "TEXT", "value": "
Such time frames are for simulation purposes and it helps us conceptualize what would have happened if this Alpha was put into a strategy during that time period with daily activity, for daily frequency trading.

", "id": "4003558b-404c-40ea-b9ca-5cf265dea278"}]

### Q: Could you please explain statistical arbitrage?
[{"type": "TEXT", "value": "
It is like betting on the law of large numbers. Assuming you win 51% of the number of times you bet which stock will perform better, you will make money on average, thereby exploiting the arbitrage in a statistical way.

", "id": "a9339008-b7a2-4ac3-972c-c0d40748a575"}]

### Q: I use R and MATLAB for simulations. Is there any way in which I can use R or MATALB for Alphas?
[{"type": "TEXT", "value": "
Good question but BRAIN platform is available with direct Expressions.

", "id": "685c3d43-3893-411d-92d6-5e2c702928b1"}]

### Q: How would we know what the weights that are being given to each stock everyday are and how the weights are changing every day?
[{"type": "TEXT", "value": "
 You won't have visibility into specific equities as an Alpha is designed to create overall strategy that can be applied in a weighted fashion across the portfolio. 

", "id": "4bd62c3e-66c3-4f41-be86-d76d609db360"}]

### Q: Is BRAIN platform doing high-frequency trade? And is it doing intraday trade?
[{"type": "TEXT", "value": "
Our Alpha is daily rebalanced and daily simulated instead. Strictly speaking, we are mainly doing daily rebalance middle frequency Alpha research. \u201cLow\u201d or \u201cHigh\u201d frequency depends on the audience. To mutual fund, weekly rebalance is \u201chigh\u201d. For the real high frequency trading firms, daily rebalance is \u201clow\u201d. We are definitely not the common referred \u201cHFT\u201d whose advantage is mainly on execution speed.

", "id": "84dcc682-3179-4468-82d9-25c9460507d7"}]

### Q: Would it be possible to provide an API so that I can use OAuth or something similar to send an Alpha to the server, and get a json style response on how well it performed, so that I could then parse it and adjust my algorithm automatically?
[{"type": "TEXT", "value": "
I am afraid BRAIN platform cannot support API to send an Alpha to server. Your suggestion is appreciated. We will forward to develop team for further discussion.

", "id": "2ce85870-2e18-4b88-b0fe-5c9f701299f4"}]

### Q: What's the actual definition of signal? How much Sharpe increasing could be reached when improving the signal?
[{"type": "TEXT", "value": "
 Signal is a loosely defined term and so does not have any rigorous definition as such. In our talk we call any elementary model which on backtest shows a glimmer of a possible Alpha as signal. Filtering, weighing with different factors, improving the basic expressions of the signal etc. can help you achieve good performance improvement over the signal. 

", "id": "d860a368-8222-4423-99b0-0283f1a1a6dd"}]

## Danh mục: Data API (28 câu hỏi)

### Q: Where can I access the list of all variables(e.g. close, open) and functions(e.g. min, max)?
[{"type": "TEXT", "value": "
In Available Datasets and Available Operators sections in BRAIN platform, you can see all available variables and operators. Furthermore, Alpha Examples page shows you how to use these data and functions in expressions.

", "id": "438d4ab4-d897-4dd8-94d2-6ffc2a93a757"}]

### Q: What does NaN mean? Is it equal to zero?
[{"type": "TEXT", "value": "
NaN stands for **Not a Number**. It is used to indicate results of \u2018invalid\u2019 operations like division by zero or if some data is corrupt or unavailable. If Alpha = NaN for some stock, then it means no position is taken on that stock. While if Alpha = 0 for some stock, then after operations like decay, neutralization etc. Alpha may have a non-zero value, resulting in some position being taken on the stock. In a variety of situations, if there is no Alpha value for an instrument, the Alpha is set to NaN. E.g.: if there is bad or missing data, the value is set to invalid.

", "id": "9b3968d7-4f41-4489-8ec9-9fd19c2237e4"}]

### Q: How often does the data cache get refreshed?
[{"type": "TEXT", "value": "
The data gets refreshed every week. Once it is refreshed, you will be able to work with the most recently available data.

", "id": "d01cb502-5291-4991-99f8-72365b227d29"}]

### Q: I feel there are limited financial ratios, EBITDA, ROE, ROA, etc.  Is there any other financial ratio provided, or do we have to calculate it by ourselves?
[{"type": "TEXT", "value": "
All the data series that are available currently are listed on the Help page. More are going to be released in the coming months.

", "id": "541ce43d-2679-4088-97c3-adff334cf807"}]

### Q: I wonder what's the underlying of the return variable for the Alpha expression? I mean, which stock's return is THE RETURN? By the way, is there any way to change the default underlying asset? Say I want use my Alpha to trade hi-tech companies like Google and Apple, but not retail companies like Walmart.
[{"type": "TEXT", "value": "
BRAIN platform doesn't calculate returns for individual stocks or a user defined subset of instruments (stocks/contracts). Instead it calculates returns for a universe of liquid instruments. BRAIN platform gives you the option to choose from different universes (please read the FAQ for more details). Eg: If you choose USTOP3000 stocks, BRAIN platform will evaluate the expression for the top 3000 liquid stocks in the US region. Unfortunately, you cannot work with a subset of the universe or specify the industry/sub-industry. All you can do in this case is change the Universe settings using the Settings panel.
This is done by BRAIN platform to ensure that you make a robust Alpha model that is not biased to some stocks. This is a method of ensuring that your Alpha is market/industry/sub-industry neutralized.

", "id": "e24054e6-6581-47b5-886b-e952f4054343"}]

### Q: Is there some way I could download the data for the equity/future etc. and then work on it in Matlab etc. and then upload just the Alpha. I am unable to get the data.
[{"type": "TEXT", "value": "
I am sorry but there is no way you can download data for equity/future at your end and upload the Alpha on the site.

", "id": "894d66ca-3c28-4037-a118-6be77c6c8083"}]

### Q: Is today's closing price equal to tomorrow's opening price?
[{"type": "TEXT", "value": "
Quite commonly, a security's opening price will not be identical to its closing price. This is due to after-hours trading and to changes in investor valuations or expectations of the security occurring outside of trading hours. Nasdaq uses an approach called the "opening cross," to decide on a price level that would serve as the best opening price, given the orders that have accumulated overnight.
Note: This information was found in investopedia.com.

", "id": "0cd26180-6bfb-4726-8aaa-1cf65d1fe794"}]

### Q: Is the volume vector weighted (i.e. a ratio of the traded volume of that instrument to the TOTAL volume traded on that particular day) or does it give the absolute value?
    In case it gives the absolute value, how do I sum up all the volumes to get the total volume of trade on that day?
[{"type": "TEXT", "value": "
  You can use group_sum operator to sum up the volume of all stocks in a group, when the group is market, you can get the total volume of trade on that day.

", "id": "d10b15c7-a1ce-4865-a923-db3ffa54614f"}]

### Q: Is there a way to use beta(risk)? Basically how to get the market data?
[{"type": "TEXT", "value": "
You can use group_sum or the group_mean operator to calculate the total returns or the mean returns of the instruments in a specific group, and when the group is market, the output is just the market data.

", "id": "3c41104e-20a7-444d-9ec4-e35accf277e3"}]

### Q: What is the difference between returns and return_assets?
[{"type": "TEXT", "value": "
Returns here indicates daily return for each equity which evaluates the percentage difference between today and ytd's close prices. Return_assets here indicates Return on assets(ROA) which gives you an idea of how total assets are managed to generate profit. And it is calculated by net income/ total assets.

", "id": "7c7c428f-5401-4311-99d9-35ac3cb9aa63"}]

### Q: First, what the difference between debt and liabilities defined in your system? and what is the difference between cashflow_sales and cashflow_operations? It seems that cashflow_operation has included cashflow_sales?
    Second, how to get the past values of some data. For example, cashflow is said to be quarterly cashflow. So, should the value of cashflow in the last quarter be written as ts_delay(cashflow,1) or as ts_delay(cashflow, 256/4)?
    Similarly, is the data, such as eps, bookvalue_ps, debt, asset, operating_income, calculated daily or yearly? For example, to get the value of assets last year, is it be written as ts_delay(asset,1) or as ts_delay(asset, 256)?
    Last, how can I get the data of  issued shares (Shares outstanding plus treasury share) in BRAIN platform?
[{"type": "TEXT", "value": "
(1) Debt vs Liability
Liability means more than debt. For instance, deferred income tax, unearned rev blanks are also included in calculating liability.
(2). Cashflow_sales vs Cashflow_Operation
Cashflow_Operation is the cash flow provided by operations. Operation activities include not only sales activity but also the production and delivery of the company's product as well as collecting payment from its customers. This could include purchasing raw materials, building inventory, advertising, and shipping the product. Hence, Cashflow_sales is a part of Cashflow_Operation since it only provides cash flow generated by sales activity.
(3). You could use ts_delay(fundamental data, 60) to get last quarter\u2019s value since we could have 20 as work day for one month.
(4). Same question. This should be ts_delay(asset, 250). You could keep simple parameter like 20/60/250 to save your time rather than fit for parameter like 20 to 22.
(5). All available data are provided in the guide document and help section.

", "id": "ee363b0b-c57c-428e-9d6d-9a065e5a3896"}]

### Q: I could not find info about put/call ratios in the guide. It is possible to do that?
[{"type": "TEXT", "value": "
 By now this data is available for consultants only.

", "id": "43760f44-38f1-485b-8a36-c11f1d450bed"}]

### Q: Is there an example on the use of Quarterly statements like how are they taken into consideration for example, last quarter ending just today, or quarters represent fixed times of the year. Also, I am having doubts on how to use January trend effect.
[{"type": "TEXT", "value": "
Quarterly data means the data is released approximately once a quarter by the concerned authority. The data field will hold the latest available value for that index and will get updated when the next data value is released. The consecutive releases are not exactly equal to a quarter of a year as the release dates are not fixed.
January trend cannot be used by writing an expression. I would suggest that January trend is more of a beta than an Alpha as it bets on the trend of the overall market and thus should be avoided as betting on the market is risky. Neutralization is done so that the effect of the market can be negated as much as possible and hence I would suggest not trying to capture the January trend as all the strategies are to be market neutral.

", "id": "3e9df47e-6e1e-4ea5-8ab4-683e50f022fc"}]

### Q: What is the use of volume?
[{"type": "TEXT", "value": "
 Volume signifies how many trades have taken place for that stock. You could try google-searching "Use of volume in stock market predictions" to understand how you can use it. There are many technical indicators based on volume that you can model your Alphas around. 

", "id": "71095950-fbf3-4927-bbeb-1a7fca43d251"}]

### Q: Is option included in instruments?
[{"type": "TEXT", "value": "
 For the participants of WorldQuant Challenge this data is not available. After you become the Consultant there will be more opportunities to develop alphas. 

", "id": "799cf501-1a90-4401-8668-c5f93ce7ea51"}]

### Q: Explain vwap in detail.
[{"type": "TEXT", "value": "
 Volume-weighted average price (VWAP) is the ratio of the value traded to total volume traded over a particular time horizon (usually one day). It is a measure of the average price a stock trades at over the trading horizon. Please visit http://en.wikipedia.org/wiki/Volume-weighted_average_price for more details. All our enlisted data can be google-searched for more information and tips on how to use them. 

", "id": "e172c690-2dc0-4095-851e-777ea1ce5de5"}]

### Q: Define liquidity.
[{"type": "TEXT", "value": "
 Liquidity in finance actually means volume of trade. Definition in www.investopedia.com \u2013 Liquidity is the degree to which an asset or security can be bought or sold in the market without affecting the asset's price. Liquidity is characterized by a high level of trading activity. Assets that can be easily bought or sold are known as liquid assets. 

", "id": "ae485bf8-86d5-4018-8c5e-f6f8a90b911f"}]

### Q: In what way are we expected to use the fundamental data such as sales, cogs etc., as these don't change daily?
[{"type": "TEXT", "value": "
 You're right, some of that data will only be released quarterly, but technical data (equity related) will change regularly, so you can use a combination of data relationships. 

", "id": "fd75d70b-3fbb-450c-9f14-cac838641dd7"}]

### Q: Could you re-explain the term sharesout?
[{"type": "TEXT", "value": "
 Sharesout refers to the number of shares available for purchase on the market. Please visit http://en.wikipedia.org/wiki/Shares_outstanding for more details. 

", "id": "2badb885-4383-4d13-8c1c-5d80d3eed2a0"}]

### Q: I want to calculate EV according to the definition given here: http://en.wikipedia.org/wiki/Enterprise_value
[{"type": "TEXT", "value": "
Enterprise value could be calculated as market cap plus debt, minority interest and preferred shares, minus total cash and cash equivalents. Data like minority interest is not currently available in BRAIN platform and might be added in the near future.

", "id": "7aab685c-b643-4744-b181-8acb3bcccd0f"}]

### Q: How's adv20 calculated?
[{"type": "TEXT", "value": "
 adv20 = ts_delay(ts_mean(volume,20),1)

", "id": "639128b5-616d-48fd-81ec-2dbc533b43ee"}]

### Q: What is the difference between covariance and correlation?
[{"type": "TEXT", "value": "
 

Answer: A Mathematical answer can be found here : https://en.wikipedia.org/wiki/Covariance_and_correlation

A statistical one is shown here:http://surveymethodsaddicts.blogspot.sg/2008/09/what-is-difference-between-correlation.html

", "id": "a3b13fee-f056-48be-b591-11c2485752c3"}]

### Q: What is the difference between Short term debt and current liabilities?
[{"type": "TEXT", "value": "
 Short term debt is given here:\u00a0\u00a0http://www.investopedia.com/terms/s/shorttermdebt.asp
And explanation for current liabilities is given -\u00a0http://www.investopedia.com/terms/c/currentliabilities.asp
Current liabilities appear on the company's balance sheet and include short term debt, accounts payable, accrued liabilities and other debts. 

", "id": "cd7d54bf-b885-4f5d-b86c-e42003e01c9c"}]

### Q: I wish to use working capital in my Alpha . In the current assets, there is no provision to remove cash from it. Where is the cash equivalent /cash fundamental data?
[{"type": "TEXT", "value": "
Other fundamental data such as cash & cash equivalents are not available currently and will be added in the next update in BRAIN platform. All available items have been concluded in BRAIN platform help page, and please utilize those to facilitate your Alpha idea first.

", "id": "9b6eefe6-b0ab-473e-8bb7-131c49f5db19"}]

### Q: What reasons can cause a huge difference between the ROE and ROA of a company?
[{"type": "TEXT", "value": "
Return on equity(ROE) helps investors gauge how their investments are generating income, while return on assets(ROA) helps investors measure how management is using its assets or resouces to generate more income. Though the two are measuring different management effectiveness, they are also closely related with the Dupont identity.
Since ROE, which euals net income divided by shareholders' equity, has unavailable items in BRAIN platform(we could support common equity currently), you could try to facilitate your Alpha ideas on ROA first. Other fundamental items might be added in the near future.

", "id": "d09b0122-0cb5-4f86-92ac-f92cd2c3294e"}]

### Q: I was reading about the use of p/e ratio in predicting the returns but i don't know how to calculate the earnings for the full year and also is the price and the close are same.
[{"type": "TEXT", "value": "
 You can use the quarterly data also for calculating the p/e ratio. If you want to use annual data then you can approximate it based on the values of data of previous quarters and access values at delays of quarter to do so.\u00a0

Also the p in p/e ratio does represent the close price but you may also use some other measure here which can replace p and improve your idea and make it unique. 

", "id": "b8e20087-686d-4265-bd30-0e5a99b5797a"}]

### Q: The term eps - is it for one day or for a year?
[{"type": "TEXT", "value": "
 The fundamental data is updated once a quarter or once a year. It can also be updated more often when revisions occur. 

", "id": "c6e2852d-2e6d-43f0-a89c-01c8643e72fa"}]

### Q: What is dividend yield?
[{"type": "TEXT", "value": "
 Dividend yield is a financial ratio that shows how much a company pays out in dividends each year relative to its share price. In the absence of any capital gains, the dividend yield is the return on investment for a stock. Dividend yield is calculated as :
The ratio of Dividend per share to price of each share.

Investopedia explains 'Dividend Yield' as:

Dividend yield is a way to measure how much cash flow you are getting for each dollar invested in an equity position - in other words, how much "bang for your buck" you are getting from dividends. Investors who require a minimum stream of cash flow from their investment portfolio can secure this cash flow by investing in stocks paying relatively high, stable dividend yields.

To better explain the concept, refer to this dividend yield example: If two companies both pay annual dividends of $1 per share, but ABC company's stock is trading at $20 while XYZ company's stock is trading at $40, then ABC has a dividend yield of 5% while XYZ is only yielding 2.5%. Thus, assuming all other factors are equivalent, an investor looking to supplement his or her income would likely prefer ABC's stock over that of XYZ.

Wikipedia and Investopedia have very good explanations for financial terms. 

", "id": "1e9a7c4c-3ab2-451f-80b3-cc5cf438fcef"}]

## Danh mục: Operators and Functions API (16 câu hỏi)

### Q: Is there any existing function to implement moving average calculation?
[{"type": "TEXT", "value": "
Sum, Sum_i and Call_i among others can be used to construct various moving averages. To calculate exponential moving average, please use the ts_decay_exp_window(x,d,factor=1) function.

", "id": "79cc5d79-08b8-438c-a501-fe38d58fff8f"}]

### Q: Is it possible to construct an Alpha with 3 conditions? e.g.
if (close>x) then a;
if (close>y) then b;
otherwise c;
[{"type": "TEXT", "value": "

Yes, you can use the conditional operator, *<condition> ? <expr_true> : <expr_false>*, to create nested conditions in your Alpha expression.
For example:
* close > x ? a : close > y ? b : c*

", "id": "6d60b530-3ae8-445f-9d48-3b5f9195f130"}]

### Q: Explain skewness.
[{"type": "TEXT", "value": "
In probability theory and statistics, skewness is a measure of the asymmetry of the probability distribution of a real-valued random variable about its mean. The skewness value can be positive or negative, or even undefined. Please refer http://en.wikipedia.org/wiki/Skewness for details on skewness. 

", "id": "82b87c59-7380-4f84-9346-9b77f21af252"}]

### Q: I can find only a few mathematic functions and cumulate APIs here, are there any more resources can help us know much more about the Brain platform system and the RF tactics.
[{"type": "TEXT", "value": "
All the functions and data available for use on Brain platform are given in the 'Available Data and Operators' section. Please refer our Examples in 'Alpha Tutorials' section to learn how to use them. We are working on releasing more functions, datasets and asset classes soon. We will also be releasing the Help Documentation that will cover Alpha research, more examples and illustrations. We will keep you updated on the same.

Until then, please feel free to send us a ticket if you have suggestions on how to improve Brain platform(eg: for a particular function/new features/etc. to be added) or technical issues faced while using Brain platform.

", "id": "ff247b42-0bb8-4606-b47e-4d83c399955d"}]

### Q: The programming does not provide a function for exponential calculation. Would you please add exponential function in as there is logarithm function?
[{"type": "TEXT", "value": "
 We have an exponentiation operator ( ^ ), which you can use. For example if you want to calculate " e (Euler's Constant) to the power x " you may use: (2.71828 ^ x), in your expression. 

", "id": "0be909d3-4d05-463a-9b1e-14f9b9615730"}]

### Q: Please explain Decay and Delay in detail.
[{"type": "TEXT", "value": "
Delay determines when your strategy takes positions on stocks, that is at what time during the day does it decide to buy and sell.
Delay = 1 means that positions are taken in the morning just before market open, i.e. your code is run every day just before market open and can use data (like open, close, high, low) up to the previous day.
When Delay = 0, the positions are taken in the evening just before the market closes, i.e. your code is run every day just before market closes and can use data up to that day itself.

Since Delay 0, uses more recent information it is likely that a Delay 0 strategy would have better performance than a similar Delay 1 strategy, however this may not always be the case.

Decay is an operation that is applied to your Alpha's output.Decay, is used to "smooth" or average out your Alpha values. For example if you set Decay = 5, then your Alpha value is calculated using weighted sum of previous 5 day's Alpha values:
Alpha_modified = (5*Alpha[today] + 4*Alpha[today-1] + ... + 1*Alpha[today-4]) / 15

", "id": "59f272ee-8e2f-4fae-a583-6d15da24f556"}]

### Q: Can you please explain the actual effect of this function Pasteurize(x) on an array?
[{"type": "TEXT", "value": "

**Pasteurize(x)** takes an array as input and replaces all the values which are INF in it by NAN. It means that if your Alpha is 1/returns and if returns are 0 for a day then it will give INF value to the stock and as it is not advisable to give high weightage to only one stock pasteurize(Alpha) can and should be used to replace that INF values by NAN values. A NAN value implies that no weight will be given to that stock. Please note that Alpha=NAN is different from Alpha=0 as a 0 Alpha value can be affected by operations like decay and neutralization and thus end up with non-zero value, but a NAN Alpha value will remain NAN even after the operations.

The other important feature of pasteurize - is to set NaN to the instruments that are not in the Universe defined by Settings. Imagine, that instrument **x** at some point of time belongs not to TOP 1000 but to TOP 2000 Universe. Then **pasteurize(x)** will set NaN to this instrument. This feature might be very useful when you are working with group operators that doesn't imply pasteurization as operator may be using all available instruments instead of those defined by Settings.

", "id": "b4855f64-335c-4740-a34e-4a8d8b53603e"}]

### Q: I am unable to use the IndNeutralise option. Could you please raise an example of y in IndNeutralize(x, y)?
[{"type": "TEXT", "value": "
Suppose you want to neutralize returns over industry, then you can use: IndNeutralize(returns, industry)
If you want to neutralize over sector you can use: IndNeutralize(returns, sector) .. etc. 

", "id": "d92166e2-ed2c-4ba2-a381-96b1eaf355fb"}]

### Q: What is the meaning of x and y in min(x,y)?
[{"type": "TEXT", "value": "
Min(x,y) calculates parallel minimum of vectors x and y (similar to the pmin function in R). This takes 2 vectors as arguments and returns a single vector giving the \u2018parallel\u2019 minima of the vectors. The first element of the result is the minimum of the first elements of all the arguments, the second element of the result is the minimum of the second elements of all the arguments and so on. eg: min(0.5*(open+close), high)
This expression takes the parallel Minimum of vectors high and the vector resulting from halving the sum of vectors open and close.

", "id": "bb34f172-7043-4dde-a4bd-6cb04ad50a6e"}]

### Q: Is it necessary for Alpha expressions to be one liner unconditioned? Depending on previous performance, can be have different sets of Alpha expressions for different performances and if yes , how to write those type of conditional Alpha expressions in the Brain platform simulator.
[{"type": "TEXT", "value": "

You can like conditional Alpha expression using the conditional operator <condition>?<expr_true>:<expr_false>. It can be used to define if..else.. like constructs.
For example:
close > open ? 0.5*(high - low) : vwap - close
this is equivalent to
if (close > open) then
 Alpha = 0.5 * (high - low)
else
 Alpha = vwap - close.

You can combine multiple conditional operators, if you want nested conditions. For example:
close > open ? (high / low > 1.25 ? close - open : 0.5 * (high - low) ) : vwap - close
this is equivalent to:
if (close > open) then
 if (high / low > 1.25) then
 Alpha = close - open
 else
 Alpha = 0.5 * (high - low)
else
 Alpha = vwap - close

", "id": "f0c84356-33f4-4363-9ccd-f937ad8819db"}]

### Q: Could you give me the exact formula which defines ts_moment command?
[{"type": "TEXT", "value": "
 

The function ts_moment(x, d, k=0) calculates the kth central moment of the vector x, over the last n days. It is calculated as follows:
Let m = mean of x over last n days = (x[date] + x[date-1] + ... + x[date - (n-1)]) / n
Now ts_moment(x, d, k=0) = mean of (x - m)^k over the last n days = ( (x[date] - m)^k + (x[date-1] - m)^k +... + (x[date - (n-1)] - m)^k ) / n

Observe: Setting k = 2, gives variance of x over last n days. Setting k = 3, gives skewness of x over the last n days and so on. Kth Central Moment is just a generalized concept.

", "id": "edef720c-dde0-4dad-b2a2-2cc4feb734e7"}]

### Q: Difference between delay and decay in terms of no of days?
[{"type": "TEXT", "value": "
ts_delay(close,5) means the close price 5 day ago. Whereas ts_decay_linear(close,5) is the time averaged value of the close price over the last 5 days.

", "id": "47660af6-d685-4fd3-8471-af61ad01fbaa"}]

### Q: Can you go through the concept of delay again with an example?
[{"type": "TEXT", "value": "
If Alpha=-returns and it is delay 1, then the Alpha vector is dependent on yesterday's return. If the delay is et to 0, then the Alpha vector is dependent on today\u2019s return too.

", "id": "e056f32e-f5f5-4844-800f-191ff0f04f49"}]

### Q: Could you please explain Smoothing Factor in Exponential Decay Function? Was that the bigger the smoothing factor is the faster the variable decay?
[{"type": "TEXT", "value": "

Exponential decay function over the past d days, where facctor is the smoothing factor.

ts_decay_exp_window(x, d, factor = 1) = (x[date] + x[date - 1] * factor + \u2026 + x[date \u2013 (d - 1)] * (factor ^ (d \u2013 1))) / (1 + factor + \u2026 + factor ^ (d - 1))

From this definition, it is clear that 0 < factor < 1. For if 'factor' was greater than 1, then more weight would be assigned to older values than the newer ones. For example, x[today - 1] would be assigned more weight than x[today], which means more recent information is given less weight, and this is probably not what you'd like.

If you decrease 'factor' (bring it closer to 0) then the function would decay faster, assigning much less weight to older value. If you increase 'factor' (bring it closer to 1) then the function would decay slowly. Setting factor = 1, would mean no decay, all terms would be assigned equal weights and it would be like taking a simple arithmetic mean of all the values.

", "id": "3bd11bbf-7e80-4c27-a5eb-27399cc813bf"}]

### Q: What is Risk Neutral Skewness?
[{"type": "TEXT", "value": "
 Risk-Neutral Skewness: Evidence from Stock Options is a paper which explains the basic meaning of what is implied by the term risk neutral skewness. 

", "id": "21d21cd6-a859-478e-9f84-511813c796d4"}]

### Q: I found that if the f factor in the ts_decay_exp_window  is a fractional number, then the pnl of Alpha (ts_decay_exp_window(Close,5,2/13)) will be 0. When substitute 2/13 to 0.15, it become normal. I think this is a bug in the BRAIN platform
[{"type": "TEXT", "value": "
No, it's not a bug. Subexpressions are not allowed while using BRAIN platform functions. eg: expressions like ts_delay(close,2+1), ts_decay_exp_window(Close,13,2/13) etc give 0 PnL.
We will add the subexpression feature in the next release of BRAIN platform!
Until then, please evaluate and use constants instead.

", "id": "6ccbb438-e720-452c-809d-cf2eeee416b1"}]

## Danh mục: Alpha Expressions (12 câu hỏi)

### Q: What does -1*Alpha imply?
[{"type": "TEXT", "value": "
The final Alpha values (after neutralization etc.) indicate what proportions of the investment pool should be used to go long on (for +ve values) or short on (-ve values) various tickers. Thus it is fairly straightforward to figure out how various manipulations will affect Alpha weights. -1*Alpha would use the exact same amount of capital to go long on a ticker as Alpha would use to go short on the same ticker.

", "id": "01c98081-f499-43ed-ba1e-7fcb60aa16e1"}]

### Q: I want to compute Parabolic SAR value for Alphas. But how to set first SAR value in BRAIN platform? So I can use general formula to get next SAR value.
[{"type": "TEXT", "value": "
I am afraid we cannot provide Parabolic SAR value because price and volume in BRAIN platform are all raw data for each stock. Common technical indicators are mathematic formula, so you can find their explanation and corresponding interpretation in websites like Stock Charts, Incredible Charts, etc. I hope it can help you implement Parabolic SAR using stockcharts.com- parabolic sar.

", "id": "77d44f03-3fa0-486b-98c7-898e80bba1c2"}]

### Q: Let's say I believe that stocks A and B will go up while C will go down. So I go long A and B and short C. How do I write the expression for the same?
[{"type": "TEXT", "value": "
You model your belief in mathematical terms - for example you think A and B will go up because they were down yesterday and C will go down because it was up yesterday - then you can use the -ts_delta(close,1) expression to model it. Here the negative sign indicates mean reversion. Mean reversion means that whatever goes up must come down, and whatever goes down must come back up \u2013 ie. Their values always tend to mean.

", "id": "55f51100-9097-4aea-978a-c3b460140f2c"}]

### Q: I wanted to request extra study material (if possible) regarding the Alpha generation and how to get higher Sharpe for generated Alphas.
[{"type": "TEXT", "value": "
 Alpha research is a very broad field and you can apply ideas from various backgrounds to achieve a good signal. You can refer to various papers and articles available over net concerning to alpha research. You can search for papers at SSRN site. You could also start with some technical indicators to get some idea and stockcharts.com is a very good starting point for this.

If the idea is good, the alpha Sharpe will be high. A good idea is an idea which is robust and which performs well consistently over all the years. As such an alpha will have less standard deviation it will have a higher Sharpe ratio and will be considered a good alpha. Thus try to make alphas which work in all situations. 

", "id": "79cdf882-f02a-4065-9b1d-bad845ff3c01"}]

### Q: Define instruments
[{"type": "TEXT", "value": "
 Instrument is a financial term for tradable security (stocks, futures, currencies, bonds, ETFs, options, etc). Please refer\u00a0Financial Instruments wiki for more details. 

", "id": "d3505526-749c-45b6-a37b-f47bec2bd8ae"}]

### Q: How the technical indicator and the market indicators are different from each other and which one of them we can use to make Alphas?
[{"type": "TEXT", "value": "
 The\u00a0technical indicators\u00a0that are generally aimed at specific stocks. It can also be used on\u00a0market indexes. However, there is also a series of indicators, which were formulated specifically for gauging the direction of the major market indexes and are not used to analyze individual securities.\u00a0

The main difference between market indicators and technical indicators is that market indicators are not plotted on the same chart as a security but are plotted on a chart by themselves. The market indicators do not reflect just one security but a large array of securities in the market and vary from measuring market sentiment to the current\u00a0volatility\u00a0in the market.

You can use both technical and market indicators to make Alphas. 

", "id": "6226ef9b-e72d-46ca-94d3-1bf7ef5eb9f9"}]

### Q: Could you give me references on Active Portfolio Management?
[{"type": "TEXT", "value": "
 

Please look up the following:

A Quantitative Approach for Producing Superior Returns and Controlling Risk by Richard Grinold and Ronald Kahn

Wiki - Market efficiency; Technical indicators; Stat-arb

Paper - Fama, G. and French, K. (1992) \u2018The cross-section of expected stock return\u2019, Journal of Finance, 47, June, pp. 427-65

", "id": "71a56385-d97b-491b-9468-7065f64932e8"}]

### Q: Define intraday Alpha
[{"type": "TEXT", "value": "
 It\u2019s an Alpha that processes market data during the day(intraday trading) and comes up with trading suggestions while the market is open during the day. 

", "id": "2c52acb4-8c8f-4d72-acc4-a11deb0cf5f7"}]

### Q: An Alpha expression is executed on each instrument and assigns weight to the instrument, right?
[{"type": "TEXT", "value": "
 Yes, the expression creates a weighted vector of instruments. Instrument here could be stocks or future contracts. 

", "id": "09ae9d99-594f-444b-b526-ca1ce908411d"}]

### Q: Are Alphas one line or full codes?
[{"type": "TEXT", "value": "
An Alpha is basically a mathematic trading model. It is a very generic term and can be realized as a flow chart, formula, code in Python, C++, R, etc. In BRAIN platform, they can be represented in the form of expressions.

", "id": "98d26a67-59f9-41f9-a41e-e29d69eb4120"}]

### Q: Can we decide how much to use on short selling?
[{"type": "TEXT", "value": "
Your portfolio is a net dollar hedge portfolio. So, you long and short the same amount. Ie. If 20 million dollars is your Booksize, 10 million is allotted for going long; the other 10 million is allotted for going short (i.e. Short selling). But you can vary the amount of going long/short for each instrument (stock/contract) \u2013 that is done by your Alpha model. This depends on the weight of each instrument \u2013 ranking or assigning a percentage value to result helps BRAIN platform to assess how much weight should be given while going long/short.

", "id": "09ea2b5d-2093-4ce3-ba80-5bfbd73713a9"}]

### Q: Why am I getting "0" PnL for Alpha = ts_decay_exp_window(close, 5, 1)- ts_decay_exp_window(close, 20, 1). This should not be the case.  I am trying MACD oscillator.
[{"type": "TEXT", "value": "
 ts_decay_exp_window (close, 5, 1) and  ts_decay_exp_window p(close, 20, 1) are highly correlated with each other and that's why on subtraction, you are getting 0 PnL. If smoothing factor=1, then correlation would be infinite. Try lowering it to 0.5. It should be <1.
You will get a PnL graph for  ts_decay_exp_window (close, 5, 0.5) -  ts_decay_exp_window p(close, 20, 0.5)

", "id": "fd28f16c-c7ab-451c-9622-3fa1343bd401"}]

## Danh mục: Neutralization (12 câu hỏi)

### Q: Is it necessary to use 'no' neutralization in simulation settings while testing Alphas? I am generally able to get good Alphas only for sub-industry neutralization.
[{"type": "TEXT", "value": "
 Market neutralizations determine which groups are used for neutralization of Alpha values \u2013all tickers that belong to the same sub-industry, or industry, or simply use the entire universe as one group for this purpose. We recommend long/short 1:1 to make sure it is market neutral. Setting neutralization = none is long only which is harder to get good Sharpe and easier to get highly correlated (since they all have betas). 

", "id": "fdca3177-d9ce-47f7-ae91-c278e377b19e"}]

### Q: Do not consider risk when constructing portfolio?
[{"type": "TEXT", "value": "
 Operations like decay and neutralization help in reducing the risk by smoothing the Alpha values and making the portfolio market neutral. 

", "id": "66c4d901-87dd-4dc1-b7b9-1b24bcf48dd7"}]

### Q: What’s the difference between the three market neutralization methods? How do you decide which one is better?
[{"type": "TEXT", "value": "
 Market neutralizations determine which groups are used for neutralization of Alpha values \u2013all tickers that belong to the same sub-industry, or industry, or simply use the entire universe as one group for this purpose. As for the second question, the correct choice depends on the logic / formula used by the Alpha so there is no specific answer. The results should indicate what to go with. 

", "id": "5042c718-8da7-44b3-9b3d-746afabc31f8"}]

### Q: When Alpha expression “1” is entered, it returns nothing for every universe. How does one get rid of the NaNs?
[{"type": "TEXT", "value": "
 If you look in the Settings dropdown (hover over the gear-shaped icon on the right of the top navigation bar to see this), you'll note that the default neutralization settings is \u201csubindustry\u201d. This is why you are seeing NaNs when you use "1" as your expression - the neutralization operation ensures that no position is in fact taken at any point. If you change this setting to "none", you will see the expected results. 

", "id": "cda3b0a9-ff79-4384-9468-bd655dcc8db9"}]

### Q: According to CAPM, R[i]= B(R[m]) +Alpha is this the same Alpha that we are trying to calculate here? Is it related to Long-Short Market Neutral Strategies that we ignore the beta and just concentrate on Alpha or something else?
[{"type": "TEXT", "value": "
WorldQuant's definition of Alpha is quite different from what you may have studied (the one related to CAPM).
In BRAIN platform, an 'Alpha' refers to a mathematical model or strategy, written as an expression, which places different bets (weights) on different instruments (stocks), and is expected to be profitable in the long run.
In simple terms, it creates a vector of weights, with each weight corresponding to one of the stocks in the selected universe. These weights may or may not be market neutralized, as per your neutralization setting (market, industry, sub-industry or none).This creates a portfolio for each day in the simulation period, which can then be used to calculate that day's PnL.
'Alpha' is just a symbolic name and should not be confused with the common definition of Alpha which says that it is a measure of excess or abnormal returns over and above the returns predicted by a strategy (like CAPM).

", "id": "6221dfe1-d1d8-421e-9044-1f1a2cf38666"}]

### Q: I was testing BRAIN platform with the Alpha=close*sharesout, with the default settings of universe, etc. To my surprise it gave me POOR result and a negative Sharpe ratio. This is not how Russell 3000 behaved for the past 5 years if you could please look into the anomaly.
[{"type": "TEXT", "value": "
Neutralization of default setting is market. In this case, all stocks weights are made to long or short by market neutralization. So please modify the setting to "None". Please note that the resultant Sharpe and performance will not be good because of the significant dips in the PnL.

", "id": "896be2bc-6e9b-46c7-8586-622a293eb5f8"}]

### Q: Could you please explain me the working of neutralization option? I'm not clear with the option and why we have to keep it none before using.
[{"type": "TEXT", "value": "
 Neutralization option is really helpful in reducing the risk. Neutralization is done by subtracting the mean of Alpha values of a group from each of the Alpha values for that particular group. After neutralization the values are long and short equal and hence they are more resistant to market crisis situations as there is no bias towards long or short side.

Neutralization is an operation in which the raw Alpha values are put into various groups, followed by normalization (the mean is subtracted from each value) within each group. The group can be the entire market. Or the groups could be made using other classifications like industry or sub-industry (based on SIC and NAICS codes). This is done so as not to bet in the direction of the chosen group, but only relative stock future return. As a consequence of neutralization, the entire portfolio carries neutral position (half long, half short). Doing this will guard the portfolio from market shocks and eliminate some kinds of false signals.\u00a0

I understand that this would raise questions like 'What\u2019s the difference between the three market neutralization methods? How do you decide which one is better?'
Market neutralizations determine which groups are used for neutralization of Alpha values \u2013all tickers that belong to the same sub-industry, or industry, or simply use the entire universe as one group for this purpose. As for the second question, the correct choice depends on the logic / formula used by the Alpha so there is no specific answer. The results should indicate what to go with.

", "id": "5224968d-1dcc-414f-8136-0a9b30e57129"}]

### Q: Can you explain neutralization in lay-man terms?
[{"type": "TEXT", "value": "
Neutralization is a way to go neutral in $ sense, ie. Allotting the same amount of dollars in long (buying the stocks) and short (selling the stocks). Hence your total investment(called the Booksize in BRAIN platform) will be split down the middle \u2013 half for short and half for long. That way, when the entire markets goes up or down, you are less exposed to risk.

", "id": "5b2e36bf-137c-4cd1-a50c-9f9974b9c729"}]

### Q: I know neutralization is subtracting from an array its average, but how does neutralization affects our sharp ratio? Does neutralization decides whether or not to sell in this day?
[{"type": "TEXT", "value": "
 Neutralization is actually a risk control mechanism. By neutralizing with respect to a group (sub-industry, industry, market), you are trading spreads within the group and not having any exposure to the group itself. So, sometimes, it can help improve performance. Like sub-industry neutralized Alphas give better performance than other Alphas in most cases. 

", "id": "50707171-9471-4c06-8e2b-172f9e2914c3"}]

### Q: "If the user specifies Neutralization, the ‘raw’ values (i.e., the values of the expression) are not used directly, and that operation is applied to calculate the final values." It is very hard for me to understand this sentence; could you please give me an example?
[{"type": "TEXT", "value": "
Suppose you make an Alpha without specifying neutralization and it wants to buy $100 of Google and to buy $50 of Microsoft. Neutralization says that we have to be long-short neutral to the market as a whole. Now if market neutralization is set for the same Alpha, it would take the average ($75) and subtract from each position, so the final position would be to buy $25 of Google and to sell short $25 of Microsoft.

Let's say you have an Alpha signal which gives weight to all the instruments (according to your Alpha idea) and applies industry neutralization. By industry neutralizing, BRAIN platform separates each industry and reduces the average of the weights from all the instruments in that industry. You can do the same for sub-industry too.

", "id": "489efb1b-683b-44e2-8468-5c80cf17fc25"}]

### Q: Does neutralization always reduce standard deviation of returns?
[{"type": "TEXT", "value": "
 Standard deviation of return is a measure of risk. Typically neutralization always reduces risk. 

", "id": "d0c18b63-6d08-41e0-925d-d613df718ab2"}]

### Q: Will good Alpha be developed without neutralization?
[{"type": "TEXT", "value": "
 Its possible but not recommended because not neutralizing exposes the model to the market. 

", "id": "4c4b2897-1628-48d9-93c1-e7a06e7c7250"}]

## Danh mục: Consultant Submission Criteria FAQs (4 câu hỏi)

### Q: Do alphas backtested over a 10-year period have priority when used to calculate payout or increasing weight or a higher Discretionary Payment over alphas that are backtested over a 5-year period? Since an alpha backtested over 10 years is harder than 5 years would I receive a larger payout per alpha submitted under the new rule?
[{"type": "TEXT", "value": "
No. Previously, the production system (after you submitted an alpha) always simulated your alphas over 10 years even though you submitted the alpha in a 5 year simulation system. Thus, nothing has changed from the production perspective. The new submission rule makes the alpha simulation on cloud closer to the test run internally on consultants\u2019 alphas and hence will greatly improve the PROD rate of each consultant\u2019s alphas. Therefore, while you are seeing a different simulation period, the overall process for testing has not changed, so there is no change in the payout either.

", "id": "f17d39ec-b753-4078-ba4b-79b99f938077"}]

### Q: How is the growth rate factor affected when applied to the new rules? The number of my alphas will likely reduce dramatically in the first 1-2 months after releasing new rules. Would my payout be reduced?
[{"type": "TEXT", "value": "
No. We expect some difficulties for consultants at the beginning when they are familiarizing themselves with the new (more demanding) rule of submission, however, we know each and every research consultant is intelligent and resourceful and we have no doubt that each of you will adapt quickly. This change is essential for the continued growth and progress of BRAIN as we concentrate more on quality.
 Additionally, with the introduction of new Fast Expression simulation will increase the number of simulations at a higher order hence the total number of submission will be expected to grow over time. At the beginning, however, a short-time decline in the number of submissions is expected to be observed.
As all consultants are influenced in the same way, the payout is expected to be stable.

", "id": "4fa14470-c3b5-46d7-b231-5504676a449c"}]

### Q: How is Prod rate affected? Is it possible for an alpha to be PROD_DECM when all subuniverse, weight, correlation in 10 years had been checked during alpha’s simulation?
[{"type": "TEXT", "value": "
 The PROD rate is expected to greatly improve as the new submission rule becomes closer to the production test. There is always a possibility that an alpha passing all the initial submission tests may fail the production test, but we anticipate that percentage to be much lower than it is currently. Such a failure is more likely to occur if the volatility of the alpha is high around the testing period especially for the alpha that barely passed the threshold. 

", "id": "5987ba31-b9a5-4e34-b72c-f52d271d1965"}]

### Q: What is ISladder test and how is it constructed?
[{"type": "TEXT", "value": "
The ISLadder test is a proprietary internal test created by WorldQuant, which contains thresholds that are computed analytically based on statistical significant tests to reduce the possibility of false positive random signals and ensure that alphas with a high degree of these false positive random signals do not enter into p

", "id": "e69f62f0-4ffd-42b9-bf76-fc8f8e915f14"}]

## Danh mục: OS and IS Sharpe (20 câu hỏi)

### Q: How is the Alpha submitted for out-of-sample testing?
[{"type": "TEXT", "value": "
 You can submit alpha by pressing the Submit button if passes the performance criteria described in\u00a0Alpha Performance 

", "id": "f679c4d5-b00b-41c1-ab67-8ccbbfec8b10"}]

### Q: For Alphas that get selected for Out- Sample testing, how soon can I see statistics?
[{"type": "TEXT", "value": "
You can see the statistics in about a weeks\u2019 time, because it is done over the weekend.

", "id": "5b0aaf36-6808-460e-8830-63964c736a51"}]

### Q: How does the universe affect IR of an Alpha?
[{"type": "TEXT", "value": "
 Answer: Information Ratio (IR) of bigger universes should be better than smaller ones. But this is not always true. Some Alphas perform better for large stocks, for reasons such as:
a) Data of large stocks is cleaner. I.e. Data has fewer jumps.
b) Behaviors of big stocks are different from small ones. 

", "id": "919246d6-bc30-4fa2-8d8f-5adba42d4def"}]

### Q: I have been trying out new Alphas since a couple of months with over 109 submissions. A couple of weeks back, BRAIN platform got updated and I tried my favorite Alphas on the new version. I was astonished and disappointed to see the result as the Alphas with about 50% return and a Sharpe ratio of about 2 were now showing return in 10-20% and a Sharpe ratio of 0.3 to 0.4 and their outcomes are now completely different from what it was before. The conditions were absolutely same! In fact an example Alpha shown in the video example in the help tab, was an average Alpha( sharesout*close) but while running it on the BRAIN platform with the conditions mentioned in the example shows poor Alpha with extremely poor results.
[{"type": "TEXT", "value": "

BRAIN platform has been upgraded to support Futures simulation and is free from some of the bugs the previous version had. However, we have made sure the performance of Alphas doesn't vary significantly from version to version.
It is possible, that the simulation period might have changed in the new version, causing some Alphas to perform poorly which were performing good earlier.
For example, if you look at the Alpha from the examples page (sharesout * close) its period of simulation is from (1st Quarter, 2009 to 3rd Quarter 2013), now if you run this Alpha in the current version of BRAIN platform, the performance is definitely poorer, but if you look at the performance just in the above simulation window, it would be essentially the same.
Good Alphas should perform well irrespective of the simulation period, any Alpha performing very good in one period but extremely bad in another, is probably over-fitted for that period and won't perform well when tested out of sample.

BRAIN platform has updated from 1.0 version to 2.0 version. We increase the measurement level of in-sample performance grade of an Alpha as below. But the result of video example is made in BRAIN platform 1.0 version.

We apologize for the inconvenience caused. The video example will be updated to adapt our new BRAIN platform. For the updated table of performance values for delay 1 and delay 0 Alphas, please refer to Alpha Performance.

", "id": "da51c634-a2cf-4ec1-8a6f-1ad2c6fe6ac7"}]

### Q: If I change the value of decay from 1 to 5 for the same expression, does it mean I tried to over-fit the parameters?
[{"type": "TEXT", "value": "
 

Changing the decay from 1 to 5 is okay, but not say, changing it from 5 to 6. There is no 'exact' definition, but you should keep in mind that it is not over-fitting if it makes sense to you. If you think increasing the decay would help your Alpha's performance then you should increase it. But trying to choose between decay=5 and decay=6 is probably over-fitting.

To add to the above answer you should always check how reliable your parameters are by doing a sensitivity analysis over the parameter just to ensure that the current parameter value is not over-fitted as it may be the case that at some random parameter value the Alpha suddenly starts working which may not work in out of sample.

", "id": "e70abd05-74b9-4f70-960f-fb41b72fd2b0"}]

### Q: Can we see the ranking or rating of our Alphas in Out sample test?
[{"type": "TEXT", "value": "
 You can sort by kinds of performance filed in OS testing such as OS Sharpe, Turnover and so on.\u00a0 Currently we have not provided total ranking for Alphas. 

", "id": "3a9264db-3852-463e-a1bc-0e804a683f6b"}]

### Q: When the BRAIN platform was upgraded, many of my Alphas got low performance than what they were performing before upgrade. This will be an advantage for those who created Alphas before and disadvantage to the others. Is there any system to check this anomaly?
[{"type": "TEXT", "value": "
The performance of Alpha does not change with different BRAIN platform versions. However, the period of simulation might change. For example, the period of In-Sample simulation is from Feb, 2008 to Mar, 2013. This period might change in a different BRAIN platform version, but your Alpha's performance for the same period would never change. If you do see a significant difference in performance across different BRAIN platform version (but observing during the same period), please let us know the concerned Alpha.

", "id": "c39545e1-8d26-4803-9d87-1026e2bda3f7"}]

### Q: Recently, when I attended a Webinar, the speaker said that using too many if-else conditions would lower performance. Why is that?
[{"type": "TEXT", "value": "
 Combining too many Alpha conditions and using too many if-else statements would cause over-fitting since you\u2019re giving too much weight on a few instruments by focusing on very particular conditions. Over-fitted Alphas may perform well for history data(IS), but will have bad performance during OS test and, that's what matters the most. 

", "id": "bc0fb899-4285-45f1-af6b-e830488cbdbc"}]

### Q: I am curious how to evaluate my OS Alphas? For the OS Sharpe, above which level, the Alpha will be considered as a "good" one?
[{"type": "TEXT", "value": "
 The criterion for entering an Alpha into Out of Sample testing is that the Sharpe ratio should exceed a certain threshold.\u00a0Correlation is also important to understand the idea. We already have thousands of Alphas. If your Alpha's correlations with existing models are too high (>0.7, for example), your model will probably not add value. From the correlation you can also understand the nature and category of your Alphas. So keep your OS Alpha with high Sharpe and low correlation is helpful. 

", "id": "00dc6fab-d4ef-4ec2-8bad-54dbc75c861f"}]

### Q: By back testing or simulating for last 2-5 years, are we considering a portfolio to behave similar to as it did back then?
[{"type": "TEXT", "value": "
 We believe that past performance will be at least some indication of future performance.\u00a0 It will NOT be exactly indicative, especially if your Alpha parameters are overfitted; that's why we do out-of-sample testing.\u00a0 But it's all we have to go on. 

", "id": "80003cd8-a1de-4e59-a21e-b50c4f14daf8"}]

### Q: How does information ratio help in making good Alphas?
[{"type": "TEXT", "value": "
 Information ratio (IR) can be used as a metric to define the quality of your Alpha. The higher information ratio, the higher the quality of the Alpha .

", "id": "a27a34a2-e724-4f94-9088-2411a91e67e9"}]

### Q: How heavily is originality of idea weighted vs trading/technical understanding?
[{"type": "TEXT", "value": "
 Both are heavily weighted--we do perform correlation tests to check for originality of idea. It\u2019s best to move on to a new Alpha idea than sticking with the same idea and trying to improve it. Over-improving an idea will result in overfitting of Alpha signal \u2013 which will result in poor OS Sharpe. 

", "id": "508f7c1b-ff85-4696-b816-10e75807e946"}]

### Q: How I can get performance for out of sample data?
[{"type": "TEXT", "value": "
 

Certain Alphas based on successful performance will be testing with out of sample data

", "id": "7f1278f4-4f87-4891-b357-cc24448c1c7c"}]

### Q: How can I increase Sharpe ratio?
[{"type": "TEXT", "value": "
 Sharpe is a function of returns and volatility. Improving your model to increase the returns or decrease the volatility will improve Sharpe. You can also try different operations, like Sub Industry neutralization, or changing the parameters or adding a couple of conditions (but not too many, as it will result in Over-fitting). 

", "id": "d61d3816-071f-42bb-84e9-98a1e25bf4da"}]

### Q: I can insert two Alpha expressions using a condition expression?
[{"type": "TEXT", "value": "
 Yes, but beware that too many conditions would result in overfitting (as explained before) and therefore, poor OS Sharpe. 

", "id": "ffafba82-7b8a-4d96-8d0a-9d92f0b04049"}]

### Q: I got some well-performing Alphas, but they are hard to explain or tell some reasons behind that. Is that ok?
[{"type": "TEXT", "value": "
 It is better to have a reasonable idea behind an Alpha. If you can't explain the idea behind your Alpha but it performs well in In-Sample as well as in Out-Sample, then it is still valuable to us. The longer the testing period, the more confidence we can have in that Alpha. 

", "id": "04a9bacd-d581-449e-8b1b-ef3136e16c4f"}]

### Q: Why is my Alpha still showing N/A. It’s been so long my Alpha with 3.5+ sharp is showing N/A. And what does mean a new high in out of sample ?
[{"type": "TEXT", "value": "
 

Out of sample stats are available only after an Alpha has made a 'new high', in out sample.

In-Sample High: When you run a simulation, you see a cumulative PnL graph on the results page. This graph records your Alpha's performance in the In-Sample period which is from Apr 9, 2008 to Mar 8, 2013 (For 5 year simulation).

Now, the highest point in the PnL graph is your In-Sample 'high'. Let's say this In-Sample high occurs on Mar 1, 2013, at a PnL of 7.5 Million.

Out-Sample PnL: Now, suppose your Alpha gets selected for Out-Sample testing. The Out-Sample simulation begins just after the In-Sample ends, that is Mar 9, 2013, and goes on till today. Now, your PnL continues from where it left off, and Out-Sample PnL is also added to it. And we have an In-Sample + Out-Sample PnL performance of your Alpha.

Out-Sample High or New High in Out-Sample: Now, we look for a 'new high' in the Out-Sample period. That is, we look for a point in the Out-Sample portion of the performance(on or after Mar 9, 2013), where it crosses the In-Sample 'high' (7.5 Million in this example). Suppose it crosses this 7.5 Million mark on Apr 10, 2013. It means, that your Alpha has made its 'First New High' in Out-Sample on Apr 10, 2013. And now your OSSharpe ratio calculation can begin.

OS Sharpe Calculation: Sharpe30 would be the Sharpe ratio of your Alpha, for the first 30 days after Apr 10, 2013. That is, first 30 days after the 'First New High'.

OSSharpe would be the cumulative Sharpe ratio of your Alpha after the First New High, till today.

New High Occurring Late: In case, if your Alpha makes its First New High very late into the Out-Sample period. That is, suppose the Alpha in the above example, crosses the 7.5 Million mark on May 1, 2014 instead of Apr 10, 2013. Then there would be only around 50 trading days after May 1, 2014 till July 2014. So your Sharpe30 and Sharpe45 values could be calculated after the first new high, but Sharpe60, Sharpe85,etc could not be calculated, and you would have to wait for them even longer.

No New High: It could also happen that your Alpha does not make a new high at all. For example, if the above Alpha keeps going down in Out-Sample, and doesn't cross the In-Sample high mark of 7.5 Million till July 2014. It means that its First New High has not occurred till date. And its SharpeXX values and OSSharpe value would not get calculated.

Alphas are checked for New Highs every 2-3 weeks. If a new high has occurred then its OSSharpe values are calculated and displayed on the Out-Sample tab.

", "id": "ff0e6ccf-0842-4359-937c-1665dac4e4e0"}]

### Q: Why not use mixed-signal method to improve sharp ratio and return?
[{"type": "TEXT", "value": "
 

We have good tools to do that internally and hence we don\u2019t recommend doing it at the Alpha level.

", "id": "8cbab490-404a-4de5-bbd2-90be85ff34dc"}]

### Q: How to combine Alpha signals more effectively to reach a 1 + 1> 2 result?
[{"type": "TEXT", "value": "
 Don\u2019t combine signals based on backtest. You may want to look at signals which complement each other at the idea level together. 

", "id": "0d7d6be2-bf69-4941-becf-582ed349549b"}]

### Q: Can you please throw some light on the OS-Tests being performed on the Alphas. I see most of my Alphas have failed OS -Test. Unless I know what tests my Alphas go through I won't be able to improve them. Also does failing OS-Test affect chances of part/full time opportunity ?
[{"type": "TEXT", "value": "
 

Status\u00a0represents your Alpha's current status whether it is IS-FAIL, OSTEST-PASS, OSTEST-PENDING, OSTEST-FAIL etc.\u00a0
If you simulate an Alpha, but it does not cross the Sharpe threshold then it is marked as IS-FAIL and is not considered for OS testing. If your Alpha does cross the threshold, then it is moved to OS tab and the status is changed to OSTEST-PENDING.

There are a variety of OS tests conducted on an Alpha, to check whether it is worthy or not. A few of these tests are:

SelfCorr: Checks the correlation of your Alpha with the rest of your OS Alphas. If an Alpha is uncorrelated, then it passes this test. Otherwise, only one out of a group of highly correlated Alphas passes the test.

ISSharpe\u00a0&\u00a0OSSharpe\u00a0Ladder tests: The ladder tests are there to determine whether the performance of an Alpha is "significant" or not. That is, whether it is possible to get the same performance from a random noise signal or not. If your Alpha's performance beats the performance of the purely random signal by some threshold, then your Alpha passes the ladder test, and we can be confident that it is indeed an Alpha and not just noise.

Kindly note few important points:

- A status of OSTEST-DECM means that the alphas have failed out sample testing and will no longer be tested. Such alphas will not receive any scores.
- A status of OSTEST-PENDING means that few tests have already been done on your alpha while few are still pending. On the other hand, OSTEST-FAIL implies that it has failed at least one of the tests in out sample testing. In both the cases, the alpha is eligible for scoring.
", "id": "6279421d-0dcb-4df6-874c-377eab5557db"}]

## Danh mục: IQC 2019 (9 câu hỏi)

### Q: What is the IQC scoring metrics?
[{"type": "TEXT", "value": "

Scoring of alphas in a team is based on Merged PNL: team\u2019s alphas are combined based on their PnL.

- Scoring will based on the IS and OS performance of alphas (50/50 weightage each):
- Participants will see scores based on IS-test results in the leaderboard

- After the end of stage all alphas submitted during the stage will be OS-tested.

- Based on final scores top teams from each country will be selected to move to stage 2.

", "id": "cb6994ed-3a53-4403-9aa7-c112d7a8066e"}]

### Q: Is the leaderboard score the final score and rank for Stage 1? If not, is there an additional testing used for final evaluation at the end of Stage 1?
[{"type": "TEXT", "value": "
  

As it is described above there is public score which everyone can see any time and there is a private score which will be revealed in the end of the stage . Each of these scores will have 50% weight for Stage 1 evaluation.

", "id": "49d03e84-77ec-414e-87b9-a1a1cdd1d3d5"}]

### Q: How can I explain the case where my score decrease after submitting a new alpha?
[{"type": "TEXT", "value": "
 As the scoring is based on merged PnL of all submitted alphas, the score can decrease if this new alpha is not helping the pool. For example if you submit low Sharpe ratio and high turnover alpha most likely your score will decrease. 

", "id": "14405983-19dc-4db2-bea7-2da34556a2ae"}]

### Q: Does it mean that the score may decrease when we submit multiple alphas if performance falls?
[{"type": "TEXT", "value": "
  Since the IQC score is based on merged PnL, it evaluates the performance (Sharpe, Turnover, etc.) when we distribute PnL with equal weight to each alpha. It is rare for performance to decrease after merging various signals, unless you submit multiple alphas that all have losses at a specific time. So in general, if you submit more alphas, the chances of final score decreasing is minimal due to diversification.   

", "id": "9659494c-25f3-4d6a-ae63-e937b3e4c1e0"}]

### Q: After I submit an alpha, how much time does it take for it to be reflected as the score on leaderboard?
[{"type": "TEXT", "value": "

Up to 1 hour.

", "id": "69b1dfe2-0e59-485f-8075-05a9bdaaef36"}]

### Q: If it takes up to 1 hour for submitted alpha to be reflected on the score, how come sometimes testing status still shows N/A 1 day after submission? Is it server delay?
[{"type": "TEXT", "value": "
The IQC score displayed on the leaderboard depends only on IS performance so it is updated more frequently. The testing status of each alpha is based on OS performance, hence the alpha test result is updated less frequently.

", "id": "2c03634c-6c4b-45a3-8dc2-afd44fdc531a"}]

### Q: Is there a way to check each score of an Alpha aside from the team score?
[{"type": "TEXT", "value": "
No, you can\u2019t check score for each Alpha since it is not defined. IQC Scoring algorithm is based only on merged PnL of the team\u2019s Alpha pool.

", "id": "acc25f0f-69a5-4ca5-bb7f-ffab452afc32"}]

### Q: If “Testing status” in My Alphas show as “N/A”, does it mean it has not been evaluated yet?
[{"type": "TEXT", "value": "
  

Yes, this means the alpha has not yet been tested. 

", "id": "335fe9e7-cdf9-41d3-86d7-d81815fadf2b"}]

### Q: Would it be beneficial to develop alphas for a long time and submit all on the last day of IQC Stage 1?
[{"type": "TEXT", "value": "
If you submit alpha earlier, you can test the idea for a longer period, so it may be more beneficial. There is also a possibility that a lot of registrants will submit alphas on the last day so BRAIN platform simulation speed may be slower than usual.

", "id": "e524ea3a-18ff-4b79-8ae4-44dd2f5991c1"}]
