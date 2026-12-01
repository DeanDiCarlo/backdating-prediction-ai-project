"""Write a self-contained replay with local citation links."""
import json


def render(path, title, mode, entries, *, heading_extra=""):
    from html import escape

    payload = json.dumps(entries).replace("<", "\\u003c")
    path.write_text(f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>
body {{ font: 1rem/1.55 system-ui,sans-serif; margin: 3rem auto; padding: 0 1rem; max-width: 64rem; color: #173047 }}
select {{ padding: .45rem; margin: .25rem .75rem .25rem 0; max-width: 100% }}
article {{ padding: .75rem 1.25rem; margin: 1rem 0; background: #edf4f7; border-left: 4px solid #176c65 }}
a {{ color: #125b68 }} :target {{ outline: 2px solid #176c65 }}
</style>
<h1>{escape(title)}</h1><p>{escape(mode)}</p>{heading_extra}
<label>Company <select id="company"></select></label>
<label>Cutoff <select id="cutoff"></select></label>
<label>Case and method <select id="case"></select></label>
<main id="replay"></main>
<script id="data" type="application/json">{payload}</script>
<script>
const entries = JSON.parse(document.getElementById('data').textContent);
const [company, cutoff, caseSelect, replay] = ['company','cutoff','case','replay'].map(id => document.getElementById(id));
const fill = (select, values) => select.replaceChildren(...values.map(([id, label]) => new Option(label, id)));
const unique = values => [...new Set(values)].map(value => [value, value]);
function add(parent, tag, content) {{
  const node = document.createElement(tag);
  node.textContent = content;
  parent.append(node);
  return node;
}}
function show() {{
  replay.replaceChildren();
  const entry = entries[caseSelect.value];
  if (!entry) return;
  add(replay, 'h2', entry.question);
  add(replay, 'p', entry.answer?.status ?? entry.error ?? 'No answer recorded');
  for (const claim of entry.answer?.claims ?? []) {{
    const p = add(replay, 'p', claim.text + ' ');
    for (const citation of claim.citations) {{
      add(p, 'a', citation).href = '#source-' + citation;
      p.append(' ');
    }}
  }}
  add(replay, 'h3', 'Source passages');
  for (const [id, passage] of Object.entries(entry.passages)) {{
    const card = add(replay, 'article', '');
    card.id = 'source-' + id;
    add(card, 'strong', [id, passage.accession_number, passage.form, passage.report_period, passage.section].join(' · '));
    add(card, 'p', 'First eligible open ' + passage.first_eligible_at);
    if (passage.pages) add(card, 'p', 'PDF pages ' + passage.pages.join('–'));
    if (passage.locator) add(card, 'p', JSON.stringify(passage.locator));
    add(card, 'p', passage.text);
  }}
}}
function cases() {{
  fill(caseSelect, entries.flatMap((entry, i) => entry.ticker === company.value && entry.cutoff === cutoff.value
    ? [[i, entry.id + ' · ' + entry.method]] : []));
  show();
}}
function dates() {{
  fill(cutoff, unique(entries.filter(e => e.ticker === company.value).map(e => e.cutoff)));
  cases();
}}
fill(company, unique(entries.map(e => e.ticker)));
company.onchange = dates;
cutoff.onchange = cases;
caseSelect.onchange = show;
dates();
</script></html>
""", encoding="utf-8")
