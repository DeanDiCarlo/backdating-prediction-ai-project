"""Build the nine-slide final presentation from outputs/sp500/results.json.

Usage: python -m scripts.presentation.sp500_deck  (needs python-pptx and matplotlib)
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

OUT = Path("outputs/sp500")
INK, MUTED, ACCENT, WARM = "1F2933", "52606D", "1D6FA5", "C0562B"
NAMES = {"A_quant": "A  quant", "B_quant_text": "B  quant + filing stats",
         "A_industry": "A  + industry", "B_industry_text": "B  + industry"}


def charts(results):
    plt.rcParams.update({"font.size": 13, "axes.spines.top": False, "axes.spines.right": False})
    figure, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for axis, months in zip(axes, ("3m", "12m")):
        for at, (key, label) in enumerate(NAMES.items()):
            mean, low, high = results[f"{months}/logistic/{key}"]["rank_ic"]
            axis.errorbar(at, mean, yerr=[[mean - low], [high - mean]], fmt="o", capsize=5, markersize=9,
                          color=f"#{WARM if key.startswith('B') else ACCENT}")
        axis.axhline(0, color="#9AA5B1", linewidth=1)
        axis.set_xticks(range(4), ["A", "B", "A + industry", "B + industry"], fontsize=11)
        axis.set_title(f"{months[:-1]}-month horizon")
    axes[0].set_ylabel("Rank IC (mean, 95% interval)")
    figure.tight_layout()
    figure.savefig(OUT / "deck-rank-ic.png", dpi=200)
    figure, axis = plt.subplots(figsize=(6.2, 4.2))
    for at, months in enumerate(("3m", "12m")):
        for shift, (pair, color, label) in enumerate((("B_quant_text_minus_A_quant", ACCENT, "No industry control"),
                                                       ("B_industry_text_minus_A_industry", WARM, "With industry control"))):
            mean, low, high = results[f"{months}/logistic/{pair}"]["rank_ic"]
            axis.bar(at + (shift - 0.5) * 0.36, mean, 0.34, yerr=[[mean - low], [high - mean]], capsize=5,
                     color=f"#{color}", label=label if at == 0 else None)
    axis.axhline(0, color="#9AA5B1", linewidth=1)
    axis.set_xticks([0, 1], ["3 months", "12 months"])
    axis.set_ylabel("Rank IC gain of B over A")
    axis.legend(frameon=False)
    figure.tight_layout()
    figure.savefig(OUT / "deck-gain.png", dpi=200)


def main():
    data = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    results = data["results"]
    charts(results)
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)

    def slide(title, bullets=(), *, notes="", width=12.1, size=22):
        page = deck.slides.add_slide(deck.slide_layouts[6])
        box = page.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(12.1), Inches(1.0)).text_frame
        box.word_wrap = True
        run = box.paragraphs[0].add_run()
        run.text, run.font.size, run.font.bold, run.font.color.rgb = title, Pt(34), True, RGBColor.from_string(INK)
        if bullets:
            frame = page.shapes.add_textbox(Inches(0.6), Inches(1.9), Inches(width), Inches(5.2)).text_frame
            frame.word_wrap = True
            for index, item in enumerate(bullets):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                head, _, tail = item.partition("||")
                first = paragraph.add_run()
                first.text, first.font.bold = (head + " ") if tail else head, bool(tail)
                first.font.size, first.font.color.rgb = Pt(size), RGBColor.from_string(INK)
                if tail:
                    rest = paragraph.add_run()
                    rest.text, rest.font.size, rest.font.color.rgb = tail, Pt(size), RGBColor.from_string(MUTED)
                paragraph.space_after = Pt(12)
        page.notes_slide.notes_text_frame.text = notes
        return page

    def table(page, rows, left, top, width, height, size=15):
        shape = page.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(top), Inches(width), Inches(height))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                cell = shape.table.cell(r, c)
                cell.text = str(value)
                for paragraph in cell.text_frame.paragraphs:
                    paragraph.font.size, paragraph.font.bold = Pt(size), r == 0

    def ic(key):
        mean, low, high = results[key]["rank_ic"]
        return f"{mean:+.3f} ({low:+.3f} to {high:+.3f})"

    gain = lambda key: results[key]["rank_ic"][0]
    rows, quarters = results["12m/logistic/A_quant"]["rows"], results["12m/logistic/A_quant"]["quarters"]

    slide("FinSight: do SEC filings improve stock picks?", [
        "Dean DiCarlo and Nicholas Stanis",
        "Task:||predict which S&P 500 stocks beat the market, using only information that was public on each past decision date",
        "Compared:||a price-only model, the same model plus filing word statistics, and the same model plus a local LLM's reading of the filing",
    ], notes="30 seconds. Name the task and the three-way comparison.")
    slide("Research question", [
        "Question:||across S&P 500 companies, does annual-report text improve the prediction of which stocks beat SPY, beyond what price features already predict?",
        "Incremental, not standalone:||the text has to add to a quantitative baseline scored on the same stocks and dates",
        "Two layers:||do filings matter at all (word statistics), and does an LLM add anything over word statistics?",
        "Constraint:||every input must have been public before the decision-day market open",
    ], notes="State the question as incremental value.")
    slide("Why it matters, and the course connection", [
        "For an investor:||an LLM reading filings is only useful if it knows something prices do not already show",
        "For evaluating generative AI:||an LLM tested on the past may simply remember what happened; the test has to rule that out",
        "Course concepts:||retrieval of relevant passages, structured generation with citations, baselines on identical examples, and leakage control",
        "Who uses it:||anyone building an agent that trades on text needs this harness before trusting a signal",
    ], notes="Slides 2-3 together: 1.5 minutes.")
    page = slide("Dataset", [
        "Sources:||public S&P 500 constituent history, Yahoo Finance daily prices, SEC EDGAR 10-K filings, Loughran-McDonald word lists",
        "Filters:||members on each date, all price features present, an annual report public before the decision",
        "Bias:||about 10% of constituent-quarters were later acquired or delisted and have no price history here, so survivors are over-represented",
        "Licensing and privacy:||all sources are public; no personal data; raw downloads are not redistributed in the repository",
    ], width=6.9, size=19, notes="1 minute. Say the survivorship number out loud.")
    table(page, [["Item", "Count"], ["Quarterly decisions, 2016-2024", "36"], ["Listed constituent-quarters", "18,165"],
                 ["Resolved to prices and filings", "16,138"], ["Used by every model", f"{data['rows_modeled']:,}"],
                 ["Issuers / 10-K filings", "561 / 5,747"], ["Test quarters / test rows", f"{quarters} / {rows:,}"]],
          7.8, 2.0, 5.0, 3.6)
    page = slide("Method: one company-date, end to end", [
        "1. Membership:||is the company in the S&P 500 on the day before the decision?",
        "2. Prices:||momentum, volatility, volume and drawdown from closes before the decision",
        "3. Filing:||newest 10-K already public; extract Risk Factors",
        "4a. Word statistics:||negative and uncertain word share, length, similarity to last year",
        "4b. LLM:||shown up to 8 changed passages; returns worse / same / better, severity, and passage citations",
        "5. Classifier:||probability the stock beats SPY over 3 or 12 months",
    ], size=20, notes="Walk one row: e.g. a company on 2023-01-03 uses its early-2022 10-K, not the one filed weeks later.")
    page = slide("Method: three models, one evaluation", [], notes="2 minutes for slides 5-6.")
    table(page, [["Model", "Inputs", "What it answers"],
                 ["A  Quant", "8 price features", "Baseline to beat"],
                 ["B  Quant + filing stats", "A + 7 Risk Factors statistics, no language model", "Do filings matter at all?"],
                 ["C  Quant + LLM", "A + cited LLM reading of changed passages", "Does an LLM add anything over B?"]],
          0.6, 1.5, 12.1, 2.2, 17)
    frame = page.shapes.add_textbox(Inches(0.6), Inches(4.0), Inches(12.1), Inches(3.2)).text_frame
    frame.word_wrap = True
    for index, line in enumerate([
            "Training: for each test quarter (2019-2024), fit only on earlier decisions whose outcome was already known",
            "Metric: rank IC, the correlation between a model's ranking and realised return versus SPY, per quarter; "
            "plus top-fifth minus bottom-fifth return",
            "Controls: industry indicators in both models; for the LLM, a rerun with company names and years masked",
            "Constraint: identical rows for every model; LLM answers that cite a passage not shown are discarded"]):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text, paragraph.font.size, paragraph.space_after = line, Pt(19), Pt(10)
        paragraph.font.color.rgb = RGBColor.from_string(INK)
    page = slide("Results: filing statistics add a little", [
        f"Same {rows:,} stock-quarters, {quarters} test quarters, logistic model",
        f"Price features alone:||rank IC {ic('3m/logistic/A_quant')} at 3 months; indistinguishable from zero",
        f"Plus filing statistics:||rank IC {ic('3m/logistic/B_quant_text')} at 3 months, "
        f"better in {results['3m/logistic/B_quant_text_minus_A_quant']['quarters_better']} of {quarters} quarters",
        "Top minus bottom fifth:||no return spread is distinguishable from zero for any model",
        "Model C:||next slide; scored on a 100-company subset",
    ], width=5.6, size=17, notes="1 minute. Blue is A, orange is B. Intervals are a bootstrap over test quarters.")
    page.shapes.add_picture(str(OUT / "deck-rank-ic.png"), Inches(6.3), Inches(2.0), width=Inches(6.8))
    page = slide("Results: mostly industry, and one miss", [
        f"Industry control:||the gain of B over A falls from {gain('3m/logistic/B_quant_text_minus_A_quant'):+.3f} to "
        f"{gain('3m/logistic/B_industry_text_minus_A_industry'):+.3f} at 3 months and from "
        f"{gain('12m/logistic/B_quant_text_minus_A_quant'):+.3f} to {gain('12m/logistic/B_industry_text_minus_A_industry'):+.3f} at 12 months",
        "Model C (LLM):||100 companies, 1,953 test stock-quarters, masked text. Gain over A is +0.001 at 3 months and +0.013 at 12 months (logistic); boosted trees show none",
        "Why so little:||Qwen 7B answered 'worse, severity 2' for 82% of filings",
        "Second prompt:||per-passage risk labels and cited MD&A scores. Answers now vary, but the gain over A is -0.035 at 3 months and -0.032 at 12 months",
        "Leakage check:||named and masked readings agree on 96% of filings, so names and years do not drive it",
        "A miss:||Enphase (ENPH), 2024Q4. Model B ranked it in the top 2% on volatility, drawdown and industry; it trailed SPY by 85 points",
    ], width=6.4, size=16, notes="1 minute. LLM numbers: docs/sp500-three-model.md, Results for C and Results for the second prompt. The ENPH row is in outputs/sp500/scores.csv.")
    page.shapes.add_picture(str(OUT / "deck-gain.png"), Inches(7.2), Inches(2.0), width=Inches(5.8))
    slide("Reflection", [
        "Changed since midterm:||from 5 stocks, 1 date and a mock scorer to 561 issuers, 36 dates, fitted models and real filings",
        "Limitation:||survivorship bias, overlapping 12-month windows, one market regime, and an LLM that may remember 2019-2024",
        "What we would not claim:||that any of this is a trading strategy",
        "Held-out test:||one feature, the mean MD&A score, fixed in advance and read on 425 other companies (7,735 test stock-quarters). 12-month gain over B is +0.002 (-0.000 to +0.004): no effect",
        "Next experiment:||a stronger model, fresher filings (10-Q, 8-K), and filings dated after the model's training cutoff",
    ], notes="1 minute.")
    deck.save(OUT / "finsight-final-presentation.pptx")


if __name__ == "__main__":
    main()
