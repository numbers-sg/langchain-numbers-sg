"""LangChain tools for Singapore's money numbers from Numbers.sg: SORA, T-bills, Savings Bonds,
COE, CPF, income tax, stamp duty, inflation and SGD exchange rates, each with its official source
and the time it was last read. Free, no API key."""

from langchain_numbers_sg.tools import (
    NumbersSGCPFContribution,
    NumbersSGGetDataset,
    NumbersSGGetValue,
    NumbersSGIncomeTax,
    NumbersSGListDatasets,
    NumbersSGSSBReturns,
    NumbersSGStampDuty,
    NumbersSGTakeHomePay,
    NumbersSGToolkit,
)

__version__ = "0.1.0"

__all__ = [
    "NumbersSGListDatasets",
    "NumbersSGGetValue",
    "NumbersSGGetDataset",
    "NumbersSGStampDuty",
    "NumbersSGTakeHomePay",
    "NumbersSGIncomeTax",
    "NumbersSGCPFContribution",
    "NumbersSGSSBReturns",
    "NumbersSGToolkit",
    "__version__",
]
