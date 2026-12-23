# complete-extract

Pull every record out of an awkward paginated API, and say so when that cannot be shown.

The usual loop (page until an error or a short page) fails quietly: it returns part of the data and looks
finished. That matters whenever the output is used to prove that nothing is missing.

## Benchmark

A fictional parcel-tracking API, with one fault switched on at a time. "Silent loss" means records are missing
and the result claims to be complete.

| scenario | usual loop | this extractor |
|---|---|---|
| small data, no fault | 100.0%, says complete | 100.0%, says complete |
| result window (6,000 records) | 16.7%, says complete (silent loss) | 100.0%, says complete |
| rate limits and server errors | 75.0%, says complete (silent loss) | 100.0%, says complete |
| short pages | 49.9%, says complete (silent loss) | 100.0%, says complete |
| records deleted during the run | 94.7%, says complete (silent loss) | 100.0%, says complete |
| indivisible burst | 13.3%, says complete (silent loss) | 93.3%, says incomplete |
| status filter silently ignored | 13.3%, says complete (silent loss) | stopped with an error |

Silent losses: 6 for the usual loop, 0 for this extractor. Reproduce with `complete-extract`.

The usual loop is a deliberately simple baseline, not a strong competitor.

## What it does

- **Splits when a slice hits the result window:** halve the time range; once it is one second wide, split by
  status, then by depot. If nothing is left to split on, the slice is listed as `unproven`.
- **Ends only on an empty page**, never on a short one.
- **Retries** 429 and 5xx with backoff, and raises when retries run out. A failure is never an empty result.
- **Checks every row against the filters it asked for**, because an ignored filter still answers 200.
- **Reads each slice until two reads agree**, to notice records moving between pages.
- **Fixes the upper time bound**, so records created during the run do not shift the pages.

`reconcile()` then compares the result with your own records: only remote, only local, and differing fields.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
complete-extract
```

```python
from complete_extract.client import Extractor, http_fetch

result = Extractor(http_fetch("http://127.0.0.1:8000/parcels")).run(since=0, until=100_000)
print(len(result.records), result.complete, result.unproven)
```

## Limits

- **"Complete" is evidence, not proof.** If a whole page is removed by the server after paging, the empty page
  looks like the end (there is a test showing this). Two reads that agree can still both be wrong.
- Reading each slice twice roughly doubles the number of requests.
- Splitting depends on knowing which filters the API has and their possible values. A status that is not in the
  list is missed once the extractor splits by status.
- The API and the faults are written by the same author as the extractor. A real API will have others.
- Requests are sequential.
