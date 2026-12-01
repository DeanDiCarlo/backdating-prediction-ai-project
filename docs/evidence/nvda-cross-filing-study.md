# FinSight cross-filing study

The study tests whether combining keyword and semantic search, then reranking, improves retrieval of the evidence needed to answer historical filing questions. It uses one company, three filings, two decision cutoffs, and 18 question–cutoff cases. The portfolio pilot is a separate experiment.

## Corpus and frozen evaluation

| Filing | Report period | First eligible regular open (ET) | Accession |
| --- | --- | --- | --- |
| FY2021 10-K | January 31, 2021 | March 1, 2021, 9:30 a.m. | 0001045810-21-000010 |
| FY2022 Q3 10-Q | October 31, 2021 | November 22, 2021, 9:30 a.m. | 0001045810-21-000163 |
| FY2022 10-K | January 30, 2022 | March 18, 2022, 9:30 a.m. | 0001045810-22-000036 |

Official EDGAR HTML requests returned HTTP 403 for the new filings. The corpus uses accession-matched EDGAR Online PDF renderings. The manifest records source URLs, SEC index links, SHA-256 hashes, section boundaries, and PDF page ranges. This is a three-filing research corpus. Other public disclosures may have existed by a given cutoff. PDF extraction can join or split words, especially in tables and around line breaks.

The benchmark was frozen before ranking. Gold evidence is grouped by required fact and includes alternative source spans where the same disclosure occurs in more than one section. A result receives full evidence credit if at least one span in every required group appears in the top five. Six unanswerable cases are excluded from the evidence-coverage denominator and included in answer review. A first regular market open after SEC acceptance is the project’s availability convention.

## Architecture

```mermaid
flowchart LR
    A[Verified filing PDFs] --> B[MD&A and Risk Factors with page locators]
    B --> C[Filter chunks by historical cutoff]
    C --> D[BM25 keyword ranking]
    C --> E[MiniLM semantic ranking]
    D --> F[Reciprocal-rank fusion]
    E --> F
    F --> G[Cross-encoder reranking]
    G --> H[Top five passages]
    H --> I[Local Qwen cited answer or abstention]
    I --> J[Check citation identity and eligibility]
    J --> K[Contributor judgment of support and correctness]
```

The benchmark also measures the keyword, semantic, and fusion-only rankings. The two single-retriever baselines and the reranked pipeline each generate an answer from their own top five results.

## Measured retrieval results

| Method | Single-filing cases | Cross-filing cases | All answerable cases |
| --- | ---: | ---: | ---: |
| BM25 | 6/6 | 2/6 | 8/12 |
| MiniLM | 4/6 | 3/6 | 7/12 |
| Reciprocal-rank fusion | 5/6 | 4/6 | 9/12 |
| Fusion + cross-encoder reranker | 6/6 | 4/6 | 10/12 |

All 72 recorded rankings passed the historical eligibility check. Fusion increased cross-filing coverage over either individual retriever. Reranking added one successful single-filing case compared with fusion alone, with no additional cross-filing successes in aggregate. These are descriptive results on a small, purpose-built benchmark. Evidence coverage and answer quality are separate measures.

## Local generation results

The reported benchmark ran all 54 requests on the local RTX 3080 Ti using llama.cpp b6653. CPU setup trials are retained separately. The benchmark used the same model, prompt, decoding parameters, and five-passage budget across methods.

| Retrieval method | Structurally valid responses | Abstentions on unanswerable cases | Rejected responses |
| --- | ---: | ---: | --- |
| BM25 | 17/18 | 3/6 | 1 invalid passage ID |
| MiniLM | 15/18 | 2/6 | 1 invalid passage ID, 2 output limits |
| Fusion + reranker | 13/18 | 1/6 | 2 invalid passage IDs, 3 output limits |

The reranked Arm replay retrieved the quarterly description of a pending acquisition and the later annual disclosure of termination. The generated March answer nevertheless attributed termination to the 10-Q. Its cited passage P3 was from the 10-K and passed the structural citation check. The replay shows the certified filing identity alongside the recorded model text so the attribution error is visible.

Contributor review is pending for all responses. The table reports validation and abstention counts. Correct, fully supported answer rates and claim-support rates remain pending. The offline retrieval rerun reproduced all 72 full ranked lists.

## Run and review

Run from the repository root with the project's retrieval dependencies, pypdf, and the verified filing PDFs in `outputs/study/raw`. The corpus script contains the accepted source hashes. Use the saved model snapshots from `outputs/presentation/hf`.

```sh
.venv/bin/python -m scripts.study.retrieval prepare
.venv/bin/python -m scripts.study.retrieval freeze
HF_HUB_OFFLINE=1 HF_HOME="$PWD/outputs/presentation/hf" .venv/bin/python -m scripts.study.retrieval retrieve
.venv/bin/python -m pytest -q
```

The answer runner starts a local loopback llama.cpp server. Use b6653 and the official Qwen2.5-1.5B-Instruct Q4_K_M GGUF with the SHA-256 recorded by the runner. Download the public executables and weights before an offline run. The project virtualenv's PyTorch library directory provides OpenMP for the Linux CPU build on this host.

```sh
LD_LIBRARY_PATH="$PWD/.venv/lib/python3.14/site-packages/torch/lib" .venv/bin/python -m scripts.study.generate
.venv/bin/python -m scripts.study.report
```

Use a separate output directory and the Windows b6653 CUDA executable with `--windows-cuda` for CUDA under WSL. Copy `corpus.json`, `frozen-benchmark.json`, `retrieval.json`, and `raw/` into that directory first. The run keeps the initial response per case and method. It records schema or citation failures as outcomes and can resume from completed responses.

The review packet lists responses by anonymous ID with the question, expected answer, and exact evidence. The primary sheet covers all 54 answers, and the secondary sheet covers 18 answers across a six-case sample. Write 1 in the correctness column only when the answer addresses every required part with supported claims, or when the model appropriately abstains. Record separately the number of supported factual claims, total factual claims, reviewer name, and any unresolved issues. Use the method key after review, then regenerate the report. Read the scorecard for completed denominators. Opening `replay.html` in a browser gives an offline January/March example with clickable source passages.

## GitHub issue alignment

- [#2](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/2) gains a larger, locally generated extension of the filing-grounded case. Human claim and citation review is still required.
- [#9](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/9) and [#10](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/10) are already closed. The new corpus and benchmark extend their ingestion and retrieval evidence.
- [#12](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/12) gains an architecture diagram for the evaluated path, concrete results, and an offline replay. The report and contributor sign-off remain separate deliverables.
- [#14](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/14) gains local inference, structured responses, and citation validation. Production of a numeric investment signal and broader matched ticker-date coverage remain open.
- [#11](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/11) remains the downstream matched SPY, quant-only, and quant-plus-GenAI portfolio test. The existing five-stock equal-weight comparison evaluates the momentum rule.

### Single-cutoff CLI

Install Python 3.12 and run `python -m pip install ".[dev,study]"`. Use Linux or WSL for live inference. The CLI accepts the three accession-verified PDFs in `--raw`, a local llama.cpp b6653 server executable in `--binary`, and the official Qwen2.5-1.5B-Instruct Q4_K_M GGUF in `--model`. Put the pinned [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) and [cross-encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/tree/233902d25c440f23af6f7d6e94d2946bac0bee0a) snapshots in the standard Hugging Face cache under `HF_HOME`. The CLI checks the model weights and filing hashes before retrieval or generation.

```sh
export HF_HOME="$PWD/outputs/presentation/hf"
python -m finsight demo --study nvda-arm --cutoff 2022-03-21T09:30:00-04:00 --live --output outputs/arm-march
```

The default llama.cpp path uses CPU inference. If its Linux build needs OpenMP, include the installed PyTorch `lib` directory in `LD_LIBRARY_PATH`. For Windows CUDA from WSL, use `--windows-cuda --binary /mnt/c/path/to/llama-server.exe` with its companion DLLs and `curl.exe` on the Windows path. Each CLI run writes to a new directory. If you already have the saved NVIDIA Arm research run, open its `replay.html` directly for the presentation fallback.
