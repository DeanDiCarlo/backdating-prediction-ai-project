"""A blind human review sample of the held-out LLM readings, and its comparison with the model's answers."""
import csv
import difflib
import json
import random

from finsight.sp500.llm2 import DIMENSIONS

SEED = 20261202
SHARED, EACH = 10, 15  # filings both reviewers score, then filings only one of them scores
RISKS = 3  # risk passages checked per filing
REVIEWERS = ("dean", "nick")
FIELDS = ["item", "accession", "field", "your_answer", "note"]


def sample(folder, packet_path, readings_path):
    """Write one packet and one empty answer sheet per reviewer, plus the model's answers in a separate key file."""
    packets = {row["accession"]: row for row in map(json.loads, packet_path.open(encoding="utf-8"))}
    answers = {row["accession"]: row["answer"] for row in map(json.loads, readings_path.open(encoding="utf-8"))
               if row["variant"] == "masked" and row["answer"] and packets[row["accession"]]["masked"]["mda"]}
    chosen = random.Random(SEED).sample(sorted(answers), SHARED + 2 * EACH)
    folder.mkdir(parents=True, exist_ok=True)
    key = []
    for at, reviewer in enumerate(REVIEWERS):
        mine = chosen[:SHARED] + chosen[SHARED + at * EACH:SHARED + (at + 1) * EACH]
        random.Random(SEED + at).shuffle(mine)
        pages, sheet = [], []
        for item, accession in enumerate(mine, 1):
            shown, answer = packets[accession]["masked"], answers[accession]
            pages.append(f"\n## Item {item}\n\n### Management discussion passages\n")
            pages += [f"**M{n}.** {body}\n" for n, body in enumerate(shown["mda"], 1)]
            for name in DIMENSIONS:
                sheet.append([item, accession, name, "", ""])
                key.append([reviewer, item, accession, name, answer[name]["score"], " ".join(f"M{c}" for c in answer[name]["cite"])])
            if shown["risk"][:RISKS]:
                pages.append("\n### Risk passages that changed since last year\n")
            for n, body in enumerate(shown["risk"][:RISKS], 1):
                pages.append(f"**R{n}.** {body}\n")
                sheet.append([item, accession, f"R{n}", "", ""])
                key.append([reviewer, item, accession, f"R{n}", (answer["risk"] or [None] * RISKS)[n - 1], ""])
        (folder / f"packet-{reviewer}.md").write_text(f"# Review packet for {reviewer}\n" + "\n".join(pages), encoding="utf-8")
        with (folder / f"sheet-{reviewer}.csv").open("w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerows([FIELDS, *sheet])
    with (folder / "key.csv").open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([["reviewer", "item", "accession", "field", "model_answer", "model_cites"], *key])


WORDS = {"better": "1", "worse": "-1", "same": "0", "+1": "1", "+2": "2"}
LABELS = ("adverse_event", "favorable_event", "hypothetical", "boilerplate")


def clean(answer):
    """A reviewer's answer as typed, with words mapped to scores and a misspelled risk label matched to the nearest one."""
    answer = answer.strip().lower()
    return WORDS.get(answer) or next(iter(difflib.get_close_matches(answer, LABELS, 1, 0.8)), answer)


def compare(folder):
    """Agreement between each reviewer and the model, and between the reviewers on the shared filings."""
    model = {(row["reviewer"], row["accession"], row["field"]): row["model_answer"] or "none"
             for row in csv.DictReader((folder / "key.csv").open(encoding="utf-8"))}
    human = {(reviewer, row["accession"], row["field"]): clean(row["your_answer"])
             for reviewer in REVIEWERS for row in csv.DictReader((folder / f"sheet-{reviewer}.csv").open(encoding="utf-8"))
             if row["your_answer"].strip()}
    report = {"answers": len(human)}
    for group, fields in (("mda", DIMENSIONS), ("risk", tuple(f"R{n}" for n in range(1, RISKS + 1)))):
        rows = [(mine, model[where]) for where, mine in human.items() if where[2] in fields]
        both = [(human[("dean", *where[1:])], mine) for where, mine in human.items()
                if where[0] == "nick" and where[2] in fields and ("dean", *where[1:]) in human]
        report[group] = {"answers": len(rows), "exact_agreement_with_model": sum(mine == theirs for mine, theirs in rows),
                         "shared_answers": len(both), "reviewers_agree": sum(a == b for a, b in both)}
        if group == "mda":
            scored = [(int(mine), int(theirs)) for mine, theirs in rows if "none" not in (mine, theirs)]
            report[group] |= {"within_one_point": sum(abs(a - b) <= 1 for a, b in scored),
                              "opposite_sign": sum(a * b < 0 for a, b in scored), "both_scored": len(scored),
                              "same_direction": sum((a > 0) - (a < 0) == (b > 0) - (b < 0) for a, b in scored)}
    (folder / "agreement.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

