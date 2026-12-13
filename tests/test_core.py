import unittest
from decimal import Decimal

from src.erp.core.costing import budget_variance, labor_cost


class CostingTests(unittest.TestCase):
    def test_labor_cost_uses_decimal_and_rounds_to_cents(self):
        self.assertEqual(labor_cost("0.1", "0.05"), Decimal("0.01"))

    def test_zero_budget_has_no_variance_rate(self):
        result = budget_variance("25", "0")
        self.assertEqual(result["amount"], Decimal("25"))
        self.assertIsNone(result["rate"])
        self.assertTrue(result["no_budget_baseline"])

    def test_budget_variance_is_actual_minus_budget(self):
        result = budget_variance("1350", "1300")
        self.assertEqual(result["amount"], Decimal("50.00"))
        self.assertEqual(result["rate"], Decimal("50") / Decimal("1300"))


if __name__ == "__main__":
    unittest.main()
