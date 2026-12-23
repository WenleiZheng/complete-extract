"""Two extractors: the usual loop, and one that only calls a result complete when it has a reason to."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from .api import DEPOTS, MAX_PER_PAGE, STATUSES

Fetch = Callable[[dict], tuple[int, dict]]
RETRYABLE = {429, 500, 502, 503}


def http_fetch(base_url: str) -> Fetch:
    def fetch(params: dict) -> tuple[int, dict]:
        try:
            with urlopen(f"{base_url}?{urlencode(params)}", timeout=30) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, {"error": error.reason}

    return fetch


class ExtractionError(Exception):
    """The API cannot be trusted to have done what was asked, so no result is returned."""


@dataclass
class Result:
    records: dict[int, dict] = field(default_factory=dict)
    unproven: list[dict] = field(default_factory=list)  # slices that may hold more, or changed while read

    @property
    def complete(self) -> bool:
        return not self.unproven


def naive(fetch: Fetch) -> Result:
    """The loop most scripts start with: page until an error or a short page, then call it done."""
    result, page = Result(), 1
    while True:
        status, body = fetch({"page": page, "per_page": MAX_PER_PAGE})
        if status != 200:
            break
        result.records.update((r["id"], r) for r in body["items"])
        if len(body["items"]) < MAX_PER_PAGE:
            break
        page += 1
    return result


@dataclass
class Extractor:
    fetch: Fetch
    window: int = 1000
    retries: int = 6
    reads: int = 3  # how many times a slice may be re-read until two reads agree
    sleep: Callable[[float], None] = time.sleep

    def run(self, since: int, until: int) -> Result:
        """All records with since <= created_at < until. A fixed `until` keeps new records out of the run."""
        result = Result()
        self._slice({"since": since, "until": until}, result)
        return result

    def _call(self, params: dict) -> list[dict]:
        for attempt in range(self.retries + 1):
            status, body = self.fetch(params)
            if status == 200:
                return [self._checked(row, params) for row in body["items"]]
            if status not in RETRYABLE:
                raise ExtractionError(f"HTTP {status} for {params}")
            self.sleep(min(2**attempt * 0.1, 5))
        raise ExtractionError(f"still failing after {self.retries} retries: {params}")

    @staticmethod
    def _checked(row: dict, params: dict) -> dict:
        """An API that ignores a filter answers 200 with the wrong rows. Look at them."""
        ok = params["since"] <= row["created_at"] < params["until"]
        ok = ok and all(row[name] == params[name] for name in ("status", "depot") if name in params)
        if not ok:
            raise ExtractionError(f"filter not applied: asked {params}, got {row}")
        return row

    def _read(self, filters: dict) -> tuple[dict[int, dict], bool]:
        """Read one slice. The flag says whether the end was reached inside the result window."""
        rows: dict[int, dict] = {}
        for page in range(1, self.window // MAX_PER_PAGE + 1):
            items = self._call({**filters, "page": page, "per_page": MAX_PER_PAGE})
            if not items:  # only an empty page ends the data; a short one does not
                return rows, True
            rows.update((r["id"], r) for r in items)
        return rows, False

    def _slice(self, filters: dict, result: Result) -> None:
        rows, ended = self._read(filters)
        if not ended:
            narrower = self._split(filters)
            if narrower:
                for part in narrower:
                    self._slice(part, result)
                return
            result.records.update(rows)
            result.unproven.append({**filters, "reason": "more records than the window, and no filter left to split on"})
            return
        for _ in range(self.reads - 1):
            again, ended = self._read(filters)
            if ended and again.keys() == rows.keys():
                result.records.update(again)
                return
            rows = again
        result.records.update(rows)
        result.unproven.append({**filters, "reason": "the slice kept changing while it was read"})

    @staticmethod
    def _split(filters: dict) -> list[dict]:
        since, until = filters["since"], filters["until"]
        if until - since > 1:
            middle = (since + until) // 2
            return [{**filters, "until": middle}, {**filters, "since": middle}]
        for name, values in (("status", STATUSES), ("depot", DEPOTS)):
            if name not in filters:
                return [{**filters, name: value} for value in values]
        return []
