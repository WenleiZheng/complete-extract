import threading

import pytest

from complete_extract.api import ParcelAPI, make_parcels, serve
from complete_extract.bench import HORIZON, run_scenarios, silent_loss
from complete_extract.client import ExtractionError, Extractor, http_fetch
from complete_extract.reconcile import reconcile


def extract(api):
    return Extractor(api.search, sleep=lambda _: None).run(0, HORIZON)


def test_every_record_is_found_past_the_result_window():
    api = ParcelAPI(make_parcels(), failure_rate=0.1, hidden={7, 8, 9})
    result = extract(api)
    assert result.complete and result.records.keys() == api.visible_ids()


def test_no_silent_loss_in_any_scenario():
    assert not any(silent_loss(row["careful"]) for row in run_scenarios())


def test_ignored_filter_stops_the_run():
    with pytest.raises(ExtractionError, match="filter not applied"):
        extract(ParcelAPI(make_parcels(), ignored={"since"}))


def test_permanent_failure_is_not_an_empty_result():
    with pytest.raises(ExtractionError, match="retries"):
        extract(ParcelAPI(make_parcels(10), failure_rate=1.0))


def test_over_http():
    api = ParcelAPI(make_parcels(300), failure_rate=0.1)
    server = serve(api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        fetch = http_fetch(f"http://127.0.0.1:{server.server_port}/parcels")
        result = Extractor(fetch, sleep=lambda _: None).run(0, HORIZON)
    finally:
        server.shutdown()
        server.server_close()
    assert result.complete and result.records.keys() == api.visible_ids()


def test_reconcile_reports_each_kind_of_gap():
    def parcel(status, depot="lyon"):
        return {"status": status, "depot": depot}

    remote = {1: parcel("delivered"), 2: parcel("returned"), 3: parcel("created", "lille")}
    local = {1: parcel("delivered"), 2: parcel("delivered"), 4: parcel("created")}
    assert reconcile(remote, local) == {"matched": 1, "only_remote": [3], "only_local": [4], "differs": {2: ["status"]}}


def test_known_limit_a_fully_hidden_page_looks_like_the_end():
    """Documented in the README. If this starts failing, the limit is gone: update the README."""
    api = ParcelAPI(make_parcels(300))
    api.hidden = {p.id for p in api.parcels[100:200]}
    result = Extractor(api.search, sleep=lambda _: None).run(0, HORIZON)
    assert result.complete and len(result.records) == 100
