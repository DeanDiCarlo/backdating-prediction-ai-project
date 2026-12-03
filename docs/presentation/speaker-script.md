# FinSight final presentation: speaking script

Eight minutes, nine slides. Each slide has the points to touch on and a script to say close to word for word. The
script is about 1,080 words, which is eight minutes at about 135 words a minute. The speaker split is a suggestion
that follows your roles (Dean: filings and the LLM; Nick: prices, models and evaluation).

| Slide | Speaker | Time | Running total |
| --- | --- | --- | --- |
| 1 Title | Dean | 0:30 | 0:30 |
| 2 Research question | Dean | 0:45 | 1:15 |
| 3 Why it matters | Dean | 0:45 | 2:00 |
| 4 Dataset | Nick | 1:00 | 3:00 |
| 5 Method: one company-date | Dean | 1:00 | 4:00 |
| 6 Method: three models | Nick | 1:00 | 5:00 |
| 7 Results: filing statistics | Nick | 1:00 | 6:00 |
| 8 Results: the LLM | Dean | 1:00 | 7:00 |
| 9 Reflection | Both | 1:00 | 8:00 |

If you run long, cut the fundamentals sentence on slide 7 and the leakage sentence on slide 8.

## Slide 1: Title (Dean, 0:30)

Touch on: the task in one sentence, and that three models are compared.

> Hi, I'm Dean and this is Nick. Our project is FinSight. We asked a simple question: if an AI reads a company's
> SEC filings, does that help pick stocks that beat the S&P 500? To test it, we went back in time. At each past
> date we let a model see only what was public that day, had it pick stocks, and then checked what happened. We
> compared three models: prices only, prices plus simple word counts from the filing, and those plus an LLM's
> reading.

## Slide 2: Research question (Dean, 0:45)

Touch on: "augment, not replace"; the two layers; point-in-time.

> Here is the exact question: can qualitative information from SEC filings improve a point-in-time model's ability
> to pick stocks that beat SPY? Three words matter. First, improve. The text has to add to a numbers-based model
> on the same stocks and dates, not replace it. Second, there are two layers. Do filings matter at all, which we
> test with plain word counts? And does an LLM add anything beyond word counts? Third, point-in-time. Every input
> had to be public before the market opened on the decision day, and the model only learns from outcomes that were
> already known.

## Slide 3: Why it matters (Dean, 0:45)

Touch on: the investor reason; the memory problem; course concepts.

> Why does this matter? For an investor, an AI reading filings is only useful if it knows something the stock
> price doesn't already show. For evaluating generative AI, there's a trap: a model tested on the past may simply
> remember what happened. So our test had to rule that out. This connects to the course through retrieval of
> relevant passages, structured output with citations, baselines scored on identical examples, and leakage
> control. Anyone building an agent that trades on text needs this kind of harness before trusting it.

## Slide 4: Dataset (Nick, 1:00)

Touch on: the four public sources; the counts in the table; say the survivorship number out loud.

> Everything we used is public. The universe is the historical S&P 500, meaning the companies that were actually in
> the index on each date, not today's list. Prices come from Yahoo Finance, annual reports from SEC EDGAR, and
> word lists from the Loughran-McDonald finance dictionary. That gives us 36 quarterly decision dates from 2016 to
> 2024, 561 companies, and about 5,700 annual reports. We train on the early years and test on 24 quarters from
> 2019 to 2024, about 10,400 stock-quarters. One limitation to be upfront about: roughly 10% of the listed
> company-quarters were later acquired or delisted and have no price history in our source. So survivors are
> over-represented, and that flatters every model equally.

## Slide 5: Method, one company-date (Dean, 1:00)

Touch on: walk the five boxes with one example; what the LLM is asked; the citation guardrail.

> Let me walk one example through the system. Take a company on January 3rd, 2023. Step one, was it in the index
> the day before? Step two, we compute price features from closes before that day. Step three, we take the newest
> annual report that was already public. That is the one filed in early 2022, not the one coming a few weeks
> later. Step four, we turn the text into a signal. Step five, a classifier outputs the probability the stock
> beats SPY. The text signal comes in two forms. Word statistics are just counting. The LLM is Qwen 2.5, a 7
> billion parameter model running on my own GPU. It labels each changed risk passage as something that happened,
> something hypothetical, or boilerplate, and it scores revenue, profitability, liquidity and outlook from minus
> two to plus two. Every score must cite a passage, or we throw it away.

## Slide 6: Method, three models (Nick, 1:00)

Touch on: A, B, C build on each other; walk-forward training; rank IC in one sentence; masking.

> These are the three models. A uses eight price features. B adds seven word statistics from the Risk Factors
> section, with no language model. C adds the LLM's reading. Each one contains the one before it, so any gain
> belongs to the new ingredient. For every test quarter we train only on earlier decisions whose results were
> already known. Our main metric is rank IC. We rank stocks by the model's score, rank them by what they actually
> returned against SPY, and take the correlation. Zero is guessing, and about 0.05 is considered good in finance.
> Every model also gets the company's industry. And the LLM reads each filing twice, once with company names and
> years masked, so it can't lean on memory.

## Slide 7: Results, filing statistics (Nick, 1:00)

Touch on: A is near zero; B is a little better; industry explains most of it; portfolio; the Enphase miss.

> First, prices against word counts. In the chart, blue is A and orange is B, and the bars are 95% intervals.
> Prices alone give a rank IC of 0.03 at three months, which we can't tell apart from zero. Adding word statistics
> raises it to 0.044 and helps in 17 of 24 quarters. But once we control for industry, the three-month gain
> disappears and the twelve-month gain shrinks from about 0.06 to 0.016. So the words were mostly telling us what
> industry a company is in. As a portfolio, buying the top fifth returned 19.2% a year against 17.5% for SPY, but
> with more risk, and it beat SPY in only 12 of 24 quarters. That's a coin flip. Adding reported fundamentals
> didn't help either. And here's a miss: in late 2024 the model ranked Enphase 17th out of 454. It then trailed
> SPY by 85 points.

## Slide 8: Results, the LLM (Dean, 1:00)

Touch on: three tests in order; why prompt 1's gain doesn't count; the held-out test is the one that matters.

> Now the LLM, tested three times. Our first prompt asked for one verdict per filing. It showed a small gain, but
> the model gave the identical answer, "worse, severity two", for 82% of filings, so we didn't trust it. Our
> second prompt produced varied answers, but with nine new features the ranking got worse. So we wrote down one
> final test in advance: a single feature, the average MD&A score, on 425 companies the model had never read.
> The result was a gain of 0.002, with an interval that includes zero. No effect. The score on its own has a faint
> relationship with returns, but prices and word counts already cover it. And leaving company names in changed
> almost nothing, so memory isn't driving this.

## Slide 9: Reflection (both, 1:00)

Touch on: what changed since midterm; the direct answer; Nick's human check; limits; what's next.

> **Nick:** Since the midterm we went from 5 stocks, one date and a mock scorer to 561 companies, 36 dates, fitted
> models and almost 10,000 LLM readings. I also reviewed 25 of those readings blind. I agreed with the model's
> direction on 50 of 71 scores, mostly on profitability. But on risk passages I agreed on only 19 of 66. The model
> often read "this could happen" as "this happened".
>
> **Dean:** So our answer is: filing text helps ranking a little, mostly as an industry signal. A small local
> LLM adds nothing measurable on top, and nothing here beats SPY as a portfolio. We would not call any of this a
> trading strategy. Our limits are survivorship bias, one market period, and annual reports that are months old
> when used. Next we'd try a stronger model, fresher filings like quarterly reports, and filings dated after the
> model's training cutoff. Thank you.

## Likely questions

- **Is a negative result a failure?** No. The harness is the contribution: it can tell a real signal from luck, and
  it said no three times, including once on a test fixed in advance.
- **Prompt 1's interval excluded zero. Why not call it a win?** 82% of its answers were identical, it was not the
  pre-set test, and the gain did not appear with boosted trees or on the held-out companies.
- **Did the LLM just remember the outcomes?** Masked and named readings correlate at 0.91 and give the same result.
  The model never saw prices or returns.
- **Was the model trained on SEC filings?** No. Qwen 2.5 7B is a general-purpose open model, used as downloaded with
  no fine-tuning.
- **Why not a bigger model?** It had to fit a 16 GB GPU and run about 10,000 readings. A stronger model is the first
  next step.
- **Why did the portfolio return more than SPY if nothing works?** It took more risk, its Sharpe ratio was slightly
  lower (0.77 against 0.79), and the quarterly difference from SPY, +0.5 points, has an interval of -0.9 to +2.1.
- **What is MD&A?** Management's Discussion and Analysis: the section of the annual report where management explains
  the year's results in their own words.
- **What is rank IC?** The correlation between the model's ranking of stocks and their actual ranking by return
  against SPY, averaged over quarters.
