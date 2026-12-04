"""What the tools promise in their descriptions, checked against the live service."""
import langchain_numbers_sg as n
from langchain_numbers_sg._calc_specs import CALCULATORS


def test_value_carries_date_source_link_and_credit():
    out = n.NumbersSGGetValue().invoke({"id": "coe-results", "field": "quota_premium_sgd", "where": {"category": "A"}})
    assert "S$" in out and "as of 20" in out
    assert "Source last read: 20" in out
    assert "Link: https://numbers.sg/cars/coe-results/" in out
    assert "Credit: Source: Land Transport Authority" in out and "CC BY 4.0" in out


def test_unknown_dataset_is_a_sentence_not_an_exception():
    out = n.NumbersSGGetValue().invoke({"id": "no-such-dataset", "field": "x"})
    assert out.startswith("Reading x from no-such-dataset failed:") and "list_datasets" in out


def test_list_filter_and_empty_result():
    assert "tbill-auctions" in n.NumbersSGListDatasets().invoke({"query": "T-bill"})
    assert n.NumbersSGListDatasets().invoke({"query": "zzzz-nothing"}).startswith("No Numbers.sg dataset matches")


def test_history_window_is_respected():
    out = n.NumbersSGGetDataset().invoke({"id": "sora", "view": "history", "start": "2026-01", "end": "2026-01", "limit": 3})
    assert '"value_date":"2026-01-' in out and '"value_date":"2026-02-' not in out
    assert "/api/v1/sora.csv" in out


def test_calculator_matches_iras_bsd_tiers():
    # IRAS BSD on S$1.5m residential from 15 Feb 2023: 1,800 + 3,600 + 19,200 + 20,000 = 44,600
    out = n.NumbersSGStampDuty().invoke({"price": 1500000, "buyers": "sc:0", "date": "2026-06-01"})
    assert '"bsd_sgd":44600' in out and "not financial advice" in out
    assert "https://www.iras.gov.sg/" in out


def test_calculator_validation_error_is_readable():
    out = n.NumbersSGSSBReturns().invoke({"amount": 10001})
    assert "failed:" in out and "500" in out


def test_toolkit_has_every_tool_once():
    names = [t.name for t in n.NumbersSGToolkit().get_tools()]
    assert len(names) == 8 == len(set(names))
    assert all(x.startswith("numbers_sg_") for x in names)


def test_specs_match_server():
    """Fails when the server adds or changes a calculator field: run scripts/sync_specs.py."""
    import json
    import urllib.request

    req = urllib.request.Request("https://numbers.sg/api/mcp", data=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "langchain-numbers-sg tests"})
    live = {t["name"]: t for t in json.load(urllib.request.urlopen(req, timeout=30))["result"]["tools"]}
    for name, spec in CALCULATORS.items():
        assert name in live, f"{name} gone from the server"
        assert set(spec["properties"]) == set(live[name]["inputSchema"]["properties"]), name
