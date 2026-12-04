"""No model, no key: call the tools directly, as the guide's first step does."""
from langchain_numbers_sg import NumbersSGGetValue, NumbersSGTakeHomePay

print(NumbersSGGetValue().invoke({"id": "coe-results", "field": "quota_premium_sgd", "where": {"category": "A"}}))
print()
print(NumbersSGTakeHomePay().invoke({"pay": 6000, "age": 30}))
