"""LangChain tools for Singapore's money numbers, from Numbers.sg.

Design notes, because they are the point of this package:

1. A model asked "what did COE Category A close at?" or "what's the 6-month
   T-bill yield?" answers from training data, which is months old for figures
   that change every fortnight. These tools return the figure as Numbers.sg last
   read it from the agency that publishes it (MAS, LTA, CPF Board, IRAS,
   SingStat, SP Group), with the date of the row, when the source was read
   (checked_at), and whether that read is late (stale).

2. Every answer ends with where it came from: the publisher, the Numbers.sg page
   to link, and the CC BY 4.0 credit line. The tool descriptions ask the model
   to quote the date and source with the figure. A number without a date is
   how stale rates end up in answers.

3. The calculators run the same engines as the calculators on numbers.sg, which
   are tested against CPF Board's and IRAS's own worked examples, and each answer
   names the rules it used and when they were last checked.

The service is free and keyless. Everything goes through one endpoint,
https://numbers.sg/api/mcp (the same server listed in the official MCP registry
as io.github.numbers-sg/data), so these tools and that server cannot disagree.
Failures come back as a sentence the model can act on, not an exception.

General information, not financial advice.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Literal, Optional, Tuple, Type

from langchain_core.callbacks import AsyncCallbackManagerForToolRun, CallbackManagerForToolRun
from langchain_core.tools import BaseTool, BaseToolkit
from pydantic import BaseModel, Field, create_model

from langchain_numbers_sg._calc_specs import CALCULATORS

DEFAULT_ENDPOINT = "https://numbers.sg/api/mcp"
NOT_ADVICE = "General information from official sources, not financial advice."

_ids = itertools.count(1)


class _ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _user_agent() -> str:
    from langchain_numbers_sg import __version__

    return f"langchain-numbers-sg/{__version__} (+https://github.com/numbers-sg/langchain-numbers-sg)"


def _call(endpoint: str, tool: str, arguments: Dict[str, Any], timeout: float = 30.0) -> Dict[str, Any]:
    """Call one tool on the Numbers.sg MCP server and return its structured answer.

    One retry, after a short pause, on a dropped connection or a 5xx: a single
    blip should not reach the model as a failure.
    """
    body = json.dumps({
        "jsonrpc": "2.0", "id": next(_ids), "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }).encode()
    req = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": _user_agent(),
    })
    last: Optional[_ApiError] = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                msg = json.load(resp)
            break
        except urllib.error.HTTPError as e:
            last = _ApiError(e.code, f"HTTP {e.code} from Numbers.sg")
            if e.code < 500:
                raise last from None
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            last = _ApiError(0, f"could not reach Numbers.sg ({e})")
        if attempt == 0:
            time.sleep(1.5)
    else:
        raise last  # type: ignore[misc]

    if "error" in msg:
        raise _ApiError(0, (msg["error"] or {}).get("message") or "the server returned an error")
    result = msg.get("result") or {}
    data = result.get("structuredContent")
    if data is None:
        try:
            data = json.loads(((result.get("content") or [{}])[0]).get("text") or "{}")
        except ValueError:
            data = {}
    if result.get("isError"):
        err = (data or {}).get("error") or {}
        raise _ApiError(400, err.get("message") or "Numbers.sg could not answer that")
    return data or {}


def _failure(e: _ApiError, what: str) -> str:
    if e.status == 429:
        return f"{what}: Numbers.sg is rate limiting this address. Wait a few seconds and try again."
    return f"{what} failed: {e.message}"


def _compact(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _freshness(meta: Dict[str, Any]) -> List[str]:
    lines = []
    if meta.get("checked_at"):
        late = " LATE: the scheduled read did not happen, so newer figures may exist." if meta.get("stale") else ""
        lines.append(f"Source last read: {meta['checked_at']} (Singapore time).{late}")
    pubs = [s.get("publisher") for s in meta.get("sources") or [] if s.get("publisher")]
    if pubs:
        lines.append("Published by: " + "; ".join(pubs))
    if meta.get("page_url"):
        lines.append(f"Link: {meta['page_url']}")
    if meta.get("credit"):
        lines.append(f"Credit: {meta['credit']}")
    return lines


class _Base(BaseTool):
    """Shared settings. Nothing here needs a key."""

    endpoint: str = Field(default=DEFAULT_ENDPOINT)

    def __init__(self, **kwargs: Any) -> None:
        if not kwargs.get("endpoint"):
            env = os.environ.get("NUMBERS_SG_ENDPOINT")
            if env:
                kwargs["endpoint"] = env
        super().__init__(**kwargs)

    async def _arun(self, *args: Any,
                    run_manager: Optional[AsyncCallbackManagerForToolRun] = None,
                    **kwargs: Any) -> str:
        """The HTTP call is blocking, so run it in a thread rather than stall the event loop."""
        return await asyncio.to_thread(self._run, *args, **kwargs)


# --------------------------------------------------------------------------- #
# Datasets
# --------------------------------------------------------------------------- #
class ListInput(BaseModel):
    query: Optional[str] = Field(
        default=None,
        description="Optional words to filter by, e.g. 'COE', 'T-bill', 'CPF', 'yen'. Leave empty for every dataset.",
    )


class NumbersSGListDatasets(_Base):
    """Find which Numbers.sg dataset answers a question, and its id."""

    name: str = "numbers_sg_list_datasets"
    description: str = (
        "Lists the Singapore datasets Numbers.sg keeps up to date from official sources: SORA, T-bill "
        "auctions, Singapore Savings Bonds, COE bidding results, CPF contribution and interest rates, CPF "
        "retirement sums, income tax rates, ABSD and BSD, inflation (CPI), the SP electricity tariff, and SGD "
        "exchange rates. Each comes with its id, the question it answers, and when its source was last read. "
        "Call this first to find the id for numbers_sg_get_value or numbers_sg_get_dataset."
    )
    args_schema: Type[BaseModel] = ListInput

    def _run(self, query: Optional[str] = None,
             run_manager: Optional[CallbackManagerForToolRun] = None) -> str:
        try:
            d = _call(self.endpoint, "list_datasets", {"query": query} if query else {})
        except _ApiError as e:
            return _failure(e, "Listing datasets")
        sets = d.get("datasets") or []
        if not sets:
            return f"No Numbers.sg dataset matches {query!r}. Try a shorter word, or call again with no query to see all."
        lines = [f"{len(sets)} dataset(s):"]
        for s in sets:
            late = " [source read is LATE]" if s.get("stale") else ""
            lines.append(f"- {s.get('id')}: {s.get('title')}. Answers: {s.get('question')} "
                         f"(last read {s.get('checked_at')}{late}; reuse: {s.get('reuse')})")
        lines.append("Reuse 'open' = free to republish under CC BY 4.0 with the credit line; 'facts-only' = quote "
                     "the figures, but check the publisher's terms before republishing a whole series.")
        return "\n".join(lines)


class ValueInput(BaseModel):
    id: str = Field(description="Dataset id from numbers_sg_list_datasets, e.g. 'coe-results', 'sora', 'tbill-auctions'.")
    field: str = Field(description="The field to read, e.g. 'quota_premium_sgd' for COE or 'compounded_3m_pct' for SORA. "
                                   "numbers_sg_get_dataset lists every field with its meaning.")
    date: Optional[str] = Field(default=None, description="Optional: the last row on or before this date (YYYY-MM-DD, YYYY-MM or YYYY). Empty = the newest row.")
    where: Optional[Dict[str, Any]] = Field(default=None, description="Optional: only rows whose fields equal these values, e.g. {'category': 'A'} for COE Category A.")


class NumbersSGGetValue(_Base):
    """One figure, ready to quote, with its date, source and link."""

    name: str = "numbers_sg_get_value"
    description: str = (
        "Returns one Singapore figure ready to quote: e.g. the latest COE Category A premium, the 6-month T-bill "
        "cut-off yield, 3-month compounded SORA, a CPF interest rate or the USD/SGD rate. Gives the value with its "
        "unit and meaning, the date of the row, when Numbers.sg last read the official source, the publisher, and "
        "the page to link. When you repeat the figure, say its date and source; do not use a figure from memory "
        "instead of this one."
    )
    args_schema: Type[BaseModel] = ValueInput

    def _run(self, id: str, field: str, date: Optional[str] = None, where: Optional[Dict[str, Any]] = None,
             run_manager: Optional[CallbackManagerForToolRun] = None) -> str:
        args: Dict[str, Any] = {"id": id, "field": field}
        if date:
            args["date"] = date
        if where:
            args["where"] = where
        try:
            d = _call(self.endpoint, "get_value", args)
        except _ApiError as e:
            return _failure(e, f"Reading {field} from {id}")
        unit = d.get("unit") or ""
        value = d.get("value")
        shown = f"S${value:,}" if unit == "S$" and isinstance(value, (int, float)) else f"{value} {unit}".strip()
        meta = d.get("meta") or {}
        lines = [
            f"{meta.get('title') or id}: {field} = {shown}, as of {d.get('as_of')}.",
            f"Meaning: {d.get('meaning')}" if d.get("meaning") else "",
            f"Row: {_compact(d.get('row'))}" if d.get("row") else "",
            *_freshness(meta),
        ]
        return "\n".join(x for x in lines if x)


class DatasetInput(BaseModel):
    id: str = Field(description="Dataset id from numbers_sg_list_datasets, e.g. 'coe-results', 'sora', 'ssb-issues'.")
    view: Literal["latest", "history"] = Field(default="latest", description="'latest' = the rows in force today; 'history' = every row, oldest first (narrow it with start/end).")
    start: Optional[str] = Field(default=None, description="History only: first date (2026-01-31), month (2026-01), quarter (2026-Q1) or year (2026).")
    end: Optional[str] = Field(default=None, description="History only: last date, in the same forms as start.")
    fields: Optional[str] = Field(default=None, description="Optional comma-separated fields to keep, e.g. 'month,category,quota_premium_sgd'.")
    limit: Optional[int] = Field(default=None, ge=1, le=500, description="Keep only the newest N rows (at most 500).")


class NumbersSGGetDataset(_Base):
    """Rows of one dataset, with field meanings, sources and freshness."""

    name: str = "numbers_sg_get_dataset"
    description: str = (
        "Returns rows of one Singapore dataset from Numbers.sg (e.g. every COE round this year, SORA for a "
        "quarter, all T-bill auctions since 2024), with what each field means and its unit, the publisher, when "
        "the source was last read, and the credit line. Use it for trends and comparisons; use "
        "numbers_sg_get_value for a single figure. At most 500 rows come back (the newest)."
    )
    args_schema: Type[BaseModel] = DatasetInput

    def _run(self, id: str, view: str = "latest", start: Optional[str] = None, end: Optional[str] = None,
             fields: Optional[str] = None, limit: Optional[int] = None,
             run_manager: Optional[CallbackManagerForToolRun] = None) -> str:
        args: Dict[str, Any] = {"id": id, "view": view}
        for k, v in (("from", start), ("to", end), ("fields", fields), ("limit", limit)):
            if v not in (None, ""):
                args[k] = v
        try:
            d = _call(self.endpoint, "get_dataset", args)
        except _ApiError as e:
            return _failure(e, f"Reading dataset {id}")
        meta = d.get("meta") or {}
        fdesc = "; ".join(
            f"{f['name']}{' (' + f['unit'] + ')' if f.get('unit') else ''}: {f.get('meaning', '')}"
            for f in d.get("fields") or []
        )
        lines = [
            f"{meta.get('title') or id} ({d.get('shown')}).",
            f"Fields: {fdesc}" if fdesc else "",
            "Rows: " + _compact(d.get("rows") or []),
            *_freshness(meta),
            f"These rows as JSON: {d.get('api')}" if d.get("api") else "",
            f"Every row as CSV: {self.endpoint.rsplit('/api/', 1)[0]}/api/v1/{id}.csv",
        ]
        return "\n".join(x for x in lines if x)


# --------------------------------------------------------------------------- #
# Calculators, built from the server's own input specs
# --------------------------------------------------------------------------- #
_PY = {"integer": int, "number": float, "string": str, "boolean": bool}


def _model_for(tool: str, spec: Dict[str, Any]) -> Type[BaseModel]:
    fields: Dict[str, Tuple[Any, Any]] = {}
    for key, p in spec["properties"].items():
        enum = p.get("enum")
        if enum and all(isinstance(x, str) for x in enum):
            typ: Any = Literal[tuple(enum)]  # type: ignore[valid-type]
        else:
            typ = _PY.get(p.get("type"), str)
        desc = p.get("description", "")
        if enum and not all(isinstance(x, str) for x in enum):
            desc += " Allowed: " + ", ".join(str(x) for x in enum) + "."
        if key in spec["required"]:
            fields[key] = (typ, Field(description=desc))
        else:
            fields[key] = (Optional[typ], Field(default=None, description=desc))
    name = "".join(w.title() for w in tool.split("_")) + "Input"
    return create_model(name, **fields)  # type: ignore[call-overload]


class _Calculator(_Base):
    mcp_tool: str = ""

    def _run(self, run_manager: Optional[CallbackManagerForToolRun] = None, **kwargs: Any) -> str:
        args = {k: v for k, v in kwargs.items() if v is not None}
        title = self.name.replace("numbers_sg_", "").replace("_", " ")
        try:
            d = _call(self.endpoint, self.mcp_tool, args)
        except _ApiError as e:
            return _failure(e, f"The {title} calculation")
        meta = d.get("meta") or {}
        rules = meta.get("rules") or {}
        lines = [
            f"{meta.get('title') or title}",
            "Result: " + _compact(d.get("data") or {}),
            "Inputs used (with defaults): " + _compact(meta.get("inputs") or args),
            "Rules used: " + _compact({k: v for k, v in rules.items() if k != "sources"}) if rules else "",
            "Rule sources: " + " ".join(rules.get("sources") or []) if rules.get("sources") else "",
            f"Tested: {meta['tested']}" if meta.get("tested") else "",
            f"Same sums, with a step-by-step breakdown: {meta['page_url']}" if meta.get("page_url") else "",
            NOT_ADVICE,
        ]
        return "\n".join(x for x in lines if x)


def _calc_class(cls_name: str, tool: str, nice: str, example_hint: str) -> Type[_Calculator]:
    spec = CALCULATORS[tool]
    schema = _model_for(tool, spec)
    desc = spec["description"] + " " + example_hint
    return type(cls_name, (_Calculator,), {
        "__annotations__": {"name": str, "description": str, "args_schema": Type[BaseModel], "mcp_tool": str},
        "name": f"numbers_sg_{nice}",
        "description": desc,
        "args_schema": schema,
        "mcp_tool": tool,
        "__doc__": spec["description"].split(". ")[0] + ".",
        "__module__": __name__,
    })


NumbersSGStampDuty = _calc_class(
    "NumbersSGStampDuty", "calculate_stamp_duty", "stamp_duty",
    "Use when someone asks what stamp duty, BSD or ABSD they would pay on a Singapore property.")
NumbersSGTakeHomePay = _calc_class(
    "NumbersSGTakeHomePay", "calculate_take_home_pay", "take_home_pay",
    "Use when someone asks how much of a Singapore salary reaches the bank, or what salary gives a take-home amount.")
NumbersSGIncomeTax = _calc_class(
    "NumbersSGIncomeTax", "calculate_income_tax", "income_tax",
    "Use for a Singapore resident's income tax, with reliefs.")
NumbersSGCPFContribution = _calc_class(
    "NumbersSGCPFContribution", "calculate_cpf_contribution", "cpf_contribution",
    "Use for the CPF on one month's pay: employee and employer shares and the account split.")
NumbersSGSSBReturns = _calc_class(
    "NumbersSGSSBReturns", "calculate_ssb_returns", "ssb_returns",
    "Use for the interest a Singapore Savings Bond pays, or whether to switch to a newer bond.")


class NumbersSGToolkit(BaseToolkit):
    """Every Numbers.sg tool: three for the datasets, five calculators."""

    endpoint: Optional[str] = None

    def get_tools(self) -> List[BaseTool]:
        kw = {"endpoint": self.endpoint} if self.endpoint else {}
        return [
            NumbersSGListDatasets(**kw), NumbersSGGetValue(**kw), NumbersSGGetDataset(**kw),
            NumbersSGStampDuty(**kw), NumbersSGTakeHomePay(**kw), NumbersSGIncomeTax(**kw),
            NumbersSGCPFContribution(**kw), NumbersSGSSBReturns(**kw),
        ]
