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
from pptx.enum.shapes import MSO_SHAPE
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


LLM_TESTS = (("llm-masked", "Prompt 1\n100 companies"), ("llm2-masked", "Prompt 2, 9 features\n100 companies"),
             ("llm2-rest-masked", "Prompt 2, 1 feature\n425 held-out companies"))
OVER_B = "12m/logistic/D_industry_text_llm_minus_B_industry_text"


def llm_results():
    return {stem: json.loads((OUT / f"results-{stem}.json").read_text(encoding="utf-8"))["results"] for stem, _ in LLM_TESTS}


def llm_chart(tests):
    figure, axis = plt.subplots(figsize=(6.4, 4.2))
    for at, (stem, label) in enumerate(LLM_TESTS):
        mean, low, high = tests[stem][OVER_B]["rank_ic"]
        axis.bar(at, mean, 0.55, yerr=[[mean - low], [high - mean]], capsize=6, color=f"#{WARM if at == 2 else ACCENT}")
    axis.axhline(0, color="#9AA5B1", linewidth=1)
    axis.set_xticks(range(3), [label for _, label in LLM_TESTS], fontsize=10)
    axis.set_ylabel("12-month rank IC gain over Model B")
    figure.tight_layout()
    figure.savefig(OUT / "deck-llm.png", dpi=200)


def main():
    data = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    results = data["results"]
    charts(results)
    tests = llm_results()
    llm_chart(tests)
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

    def table(page, rows, left, top, width, height, size=15, widths=None):
        shape = page.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(top), Inches(width), Inches(height))
        for column, inches in zip(shape.table.columns, widths or ()):
            column.width = Inches(inches)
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

    def over_b(stem):
        mean, low, high = tests[stem][OVER_B]["rank_ic"]
        return f"{mean:+.3f} ({low:+.3f} to {high:+.3f})"

    def flow(page, steps, top=1.7):
        width, gap = 2.2, 0.275
        for at, (head, body) in enumerate(steps):
            left = 0.6 + at * (width + gap)
            box = page.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(2.3))
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor.from_string("EAF2F8" if at < 4 else "FBEEE6")
            box.line.color.rgb = RGBColor.from_string(ACCENT if at < 4 else WARM)
            frame = box.text_frame
            frame.word_wrap = True
            for index, (text, bold, size) in enumerate(((head, True, 17), (body, False, 14))):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                run = paragraph.add_run()
                run.text, run.font.bold, run.font.size = text, bold, Pt(size)
                run.font.color.rgb = RGBColor.from_string(INK if bold else MUTED)
            if at:
                arrow = page.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(left - gap + 0.03), Inches(top + 1.0),
                                              Inches(gap - 0.06), Inches(0.3))
                arrow.fill.solid()
                arrow.fill.fore_color.rgb = RGBColor.from_string("9AA5B1")
                arrow.line.fill.background()
    rows, quarters = results["12m/logistic/A_quant"]["rows"], results["12m/logistic/A_quant"]["quarters"]

    slide("FinSight: can SEC filing text help pick stocks that beat SPY?", [
        "Dean DiCarlo and Nicholas Stanis",
        "Task:||predict which S&P 500 stocks will beat SPY, using only information that was public on each past decision date",
        "Compared:||a price-only model, the same model plus filing word statistics, and the same model plus a local LLM's reading of the filing",
    ], notes="30 seconds. Name the task and the three-way comparison.")
    slide("Research question", [
        "Question:||can qualitative information from SEC filings improve a point-in-time model's ability to pick stocks that beat SPY?",
        "Augment, not replace:||the text has to add to a quantitative model scored on the same stocks and dates",
        "Two layers:||do filings matter at all (word statistics), and does an LLM add anything over word statistics?",
        "Point-in-time:||every input must have been public before the decision-day market open, and models train only on outcomes already known",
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
    page = slide("Method: one company-date, end to end",
                 notes="Walk one row: a company on 2023-01-03 uses its early-2022 10-K, not the one filed weeks later.")
    flow(page, [("1. Membership", "Was the company in the S&P 500 the day before the decision?"),
                ("2. Prices", "Momentum, volatility, volume and drawdown from closes before the decision"),
                ("3. Filing", "Newest 10-K already public; extract Risk Factors and MD&A"),
                ("4. Text signal", "Word statistics, or a local LLM's cited scores"),
                ("5. Classifier", "Probability the stock beats SPY over 3 or 12 months")])
    frame = page.shapes.add_textbox(Inches(0.6), Inches(4.4), Inches(12.1), Inches(2.8)).text_frame
    frame.word_wrap = True
    for index, (head, tail) in enumerate([
            ("Word statistics:", "negative and uncertain word share, length, similarity to last year's Risk Factors"),
            ("LLM (Qwen 2.5 7B, local GPU):", "labels each changed risk passage as event, hypothetical or boilerplate; scores "
             "revenue, profitability, liquidity and outlook from -2 to +2, each with a cited passage"),
            ("Guardrail:", "a score with no citation, or citing a passage not shown, is dropped as missing")]):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        for text, bold in ((head + " ", True), (tail, False)):
            run = paragraph.add_run()
            run.text, run.font.bold, run.font.size = text, bold, Pt(18)
            run.font.color.rgb = RGBColor.from_string(INK if bold else MUTED)
        paragraph.space_after = Pt(10)
    page = slide("Method: three models, one evaluation", [], notes="2 minutes for slides 5-6.")
    table(page, [["Model", "Inputs", "What it answers"],
                 ["A  Quant", "8 price features", "Baseline to beat"],
                 ["B  Quant + filing stats", "A + 7 Risk Factors statistics, no language model", "Do filings matter at all?"],
                 ["C  Quant + filing stats + LLM", "B + cited LLM reading of the filing", "Does an LLM add anything over word counting?"]],
          0.6, 1.5, 12.1, 2.2, 17)
    frame = page.shapes.add_textbox(Inches(0.6), Inches(4.0), Inches(12.1), Inches(3.2)).text_frame
    frame.word_wrap = True
    for index, line in enumerate([
            "Training: for each test quarter (2019-2024), fit only on earlier decisions whose outcome was already known",
            "Metric: rank IC, the correlation between a model's ranking and realised return versus SPY, per quarter; "
            "plus top-fifth minus bottom-fifth return",
            "Controls: industry indicators in every model; the LLM reads text with company names and years masked, then again with them",
            "Constraint: identical rows for every model; the final LLM test was fixed in writing before its readings were joined to returns"]):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text, paragraph.font.size, paragraph.space_after = line, Pt(19), Pt(10)
        paragraph.font.color.rgb = RGBColor.from_string(INK)
    page = slide("Results: filing statistics add a little, mostly industry", [
        f"Price features alone:||rank IC {ic('3m/logistic/A_quant')} at 3 months; indistinguishable from zero",
        f"Plus filing statistics:||rank IC {ic('3m/logistic/B_quant_text')}, "
        f"better in {results['3m/logistic/B_quant_text_minus_A_quant']['quarters_better']} of {quarters} quarters",
        f"With industry controls:||the gain falls from {gain('3m/logistic/B_quant_text_minus_A_quant'):+.3f} to "
        f"{gain('3m/logistic/B_industry_text_minus_A_industry'):+.3f} at 3 months and from "
        f"{gain('12m/logistic/B_quant_text_minus_A_quant'):+.3f} to {gain('12m/logistic/B_industry_text_minus_A_industry'):+.3f} at 12 months",
        "Beating SPY:||top-fifth portfolio 19.2% a year vs SPY 17.5%, but Sharpe 0.77 vs 0.79 and ahead in only 12 of 24 quarters",
        "Fundamentals:||12 ratios from SEC financials change 12-month rank IC by +0.004 (-0.008 to +0.015)",
        "A miss:||Enphase, 2024Q4. Model B ranked it 17th of 454 for 12 months; it trailed SPY by 85 points",
    ], width=5.6, size=16, notes="1 minute. Blue is A, orange is B. Intervals are a bootstrap over test quarters. The ENPH row is in outputs/sp500/scores.csv.")
    page.shapes.add_picture(str(OUT / "deck-rank-ic.png"), Inches(6.3), Inches(2.0), width=Inches(6.8))
    held = tests["llm2-rest-masked"]["12m/logistic/D_industry_text_llm"]
    page = slide("Results: the LLM reading adds nothing measurable", [
        f"Prompt 1, one verdict per filing:||{over_b('llm-masked')} over B, but Qwen answered 'worse, severity 2' for 82% of filings",
        f"Prompt 2, nine features:||answers now vary between companies; {over_b('llm2-masked')}, so ranking got worse",
        f"Held-out test, fixed in advance:||one feature, the mean MD&A score, on 425 companies not read before "
        f"({held['rows']:,} stock-quarters): {over_b('llm2-rest-masked')}. No effect",
        "The score alone:||12-month rank IC +0.037 (-0.002 to +0.076); prices and word statistics already cover it",
        "Leakage check:||with names and years left in, scores correlate 0.91 with the masked ones and the gain is +0.003",
    ], width=6.3, size=16, notes="1 minute. All gains are 12-month rank IC over Model B, logistic, masked text, industry controls on. "
       "Details: docs/sp500-three-model.md.")
    page.shapes.add_picture(str(OUT / "deck-llm.png"), Inches(7.1), Inches(2.0), width=Inches(5.9))
    slide("Reflection", [
        "Changed since midterm:||from 5 stocks, 1 date and a mock scorer to 561 issuers, 36 dates, fitted models, real filings and 9,660 LLM readings",
        "Answer to the question:||filing text helps ranking a little, mostly as an industry signal; a 7B model's reading adds nothing on top; nothing here beats SPY as a portfolio",
        "Limitation:||survivorship bias, overlapping 12-month windows, one market regime, and annual reports that are months old when used",
        "Human check (Nick, 25 filings, blind):||agreed with the model's direction on 50 of 71 scores, but on only 19 of 66 risk labels; the model said 'already happened' 28 times and he agreed on 4",
        "What we would not claim:||that any of this is a trading strategy",
        "Next experiment:||a stronger model, fresher filings (10-Q, 8-K), and filings dated after the model's training cutoff",
    ], size=20, notes="1 minute.")
    page = slide("Appendix: the nine LLM features", notes="Backup slide for questions; not part of the 8 minutes.")
    table(page, [["#", "Feature", "What it is", "From"],
                 ["1", "Adverse events", "Number of changed risk passages labelled as a bad event that already happened", "Risk Factors"],
                 ["2", "Favorable events", "Number labelled as a good event that already happened", "Risk Factors"],
                 ["3", "Hypothetical", "Number labelled as a company-specific risk that could happen", "Risk Factors"],
                 ["4", "Boilerplate", "Number labelled as generic language any company could file", "Risk Factors"],
                 ["5", "Revenue", "Score from -2 (much worse) to +2 (much better), with a cited passage", "MD&A"],
                 ["6", "Profitability", "Same scale, with a cited passage", "MD&A"],
                 ["7", "Liquidity", "Same scale, with a cited passage", "MD&A"],
                 ["8", "Outlook", "Same scale, with a cited passage", "MD&A"],
                 ["9", "Mean MD&A score", "Average of the scores 5 to 8 that survived the citation check", "MD&A"]],
          0.6, 1.4, 12.1, 4.4, 15, widths=(0.5, 2.3, 7.6, 1.7))
    frame = page.shapes.add_textbox(Inches(0.6), Inches(6.3), Inches(12.1), Inches(0.9)).text_frame
    frame.word_wrap = True
    frame.paragraphs[0].text = ("Prompt 2 used all nine on the first 100 companies. The held-out test, fixed in advance, used only "
                                "number 9. A score with no valid citation is left missing, not set to zero.")
    frame.paragraphs[0].font.size, frame.paragraphs[0].font.color.rgb = Pt(17), RGBColor.from_string(MUTED)
    deck.save(OUT / "finsight-final-presentation.pptx")


if __name__ == "__main__":
    main()
