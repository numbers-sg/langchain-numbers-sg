"""Rewrite langchain_numbers_sg/_calc_specs.py from the live server's tools/list."""
import json
import pprint
import urllib.request
from pathlib import Path

req = urllib.request.Request(
    "https://numbers.sg/api/mcp",
    data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(),
    headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "User-Agent": "langchain-numbers-sg sync_specs"},
)
tools = json.load(urllib.request.urlopen(req, timeout=30))["result"]["tools"]
out = {
    t["name"]: {"description": t["description"], "properties": t["inputSchema"]["properties"],
                "required": t["inputSchema"].get("required", [])}
    for t in tools if t["name"].startswith("calculate_")
}
head = Path(__file__).resolve().parents[1] / "langchain_numbers_sg" / "_calc_specs.py"
doc = head.read_text().split("# fmt: off")[0]
head.write_text(doc + "# fmt: off\nCALCULATORS = " + pprint.pformat(out, width=110, sort_dicts=False) + "\n")
print("wrote", head, "with", ", ".join(out))
