---
name: cli-anything-supersearch
description: Collect bounded public search evidence with SuperSearch and report the URLs and coverage of each selected source.
---

Use SuperSearch for public lookups. Confirm the query can be sent to each selected public service. Keep credentials and private context out of it.

SuperSearch 0.13.0 writes a versioned JSON receipt for the `search` command. It needs no API key for Hacker News and arXiv.

```sh
supersearch search 'Python 3.13 free threading' --sources hn,arxiv --max-per-source 2 --deadline 10
```

In nanobot, use `run_cli_app` with name `supersearch`, `json: false`, and separate arguments for each word or flag and its value. Pass the query itself as a single argument. Keep the working directory within the configured workspace. The CLI emits JSON without a top-level `--json` flag. Use the structured `search` command for this workflow.

Use the receipt's source statuses, URLs, and retrieval time. State any incomplete coverage before listing results, and open relevant primary sources before making claims. An unavailable receipt (exit 3) contains no usable retrieval evidence. See the [versioned receipt schema](https://github.com/hermes-labs-ai/supersearch/blob/v0.13.0/docs/search-receipt-v1.schema.json).
