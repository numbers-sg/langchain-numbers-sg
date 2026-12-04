"""LangChain's own conformance suite (`langchain-tests`), run against all eight tools.

The integration half calls the live, keyless service, so a green CI run with no
secret configured proves the no-key path works for a stranger.
"""
from typing import Type

from langchain_core.tools import BaseTool
from langchain_tests.integration_tests import ToolsIntegrationTests
from langchain_tests.unit_tests import ToolsUnitTests

import langchain_numbers_sg as n

CASES = {
    "ListDatasets": (n.NumbersSGListDatasets, {"query": "COE"}),
    "GetValue": (n.NumbersSGGetValue, {"id": "coe-results", "field": "quota_premium_sgd", "where": {"category": "A"}}),
    "GetDataset": (n.NumbersSGGetDataset, {"id": "sora", "view": "history", "start": "2026-01", "end": "2026-01", "limit": 5}),
    "StampDuty": (n.NumbersSGStampDuty, {"price": 1500000, "buyers": "sc:0"}),
    "TakeHomePay": (n.NumbersSGTakeHomePay, {"pay": 6000, "age": 30}),
    "IncomeTax": (n.NumbersSGIncomeTax, {"pay": 8000, "bonus": 16000, "age": 35}),
    "CPFContribution": (n.NumbersSGCPFContribution, {"pay": 5000, "age": 40}),
    "SSBReturns": (n.NumbersSGSSBReturns, {"amount": 10000}),
}


def _make(tool: Type[BaseTool], example: dict):
    class Mixin:
        @property
        def tool_constructor(self) -> Type[BaseTool]:
            return tool

        @property
        def tool_constructor_params(self) -> dict:
            return {}

        @property
        def tool_invoke_params_example(self) -> dict:
            return example

    return Mixin


for _name, (_tool, _ex) in CASES.items():
    _m = _make(_tool, _ex)
    globals()[f"Test{_name}Unit"] = type(f"Test{_name}Unit", (_m, ToolsUnitTests), {})
    globals()[f"Test{_name}Integration"] = type(f"Test{_name}Integration", (_m, ToolsIntegrationTests), {})
