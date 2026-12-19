"""收益公式的费用去重、缺失值及账户归属边界。"""

import sys
from pathlib import Path
import unittest
from decimal import Decimal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from option_arb_terminal.profit import profit_breakdown


class ProfitTest(unittest.TestCase):
    def item(self):
        return {
            "profile": {"mode": "historical", "initial_yuan": "1500000"},
            "snapshot": {
                "equity": "1502813.576033105",
                "gross": 7320,
                "fees": "1465.02",
                "interest": "521.4039668949772",
            },
        }

    def test_equity_already_deducts_costs(self):
        value = profit_breakdown(self.item())
        self.assertEqual(value["net"].quantize(Decimal(".01")), Decimal("2813.58"))
        self.assertEqual(
            value["unrealized"].quantize(Decimal(".01")), Decimal("-2520.00")
        )
        self.assertEqual(
            value["realized_net"].quantize(Decimal(".01")), Decimal("5333.58")
        )

    def test_loss_not_confused_with_available_margin(self):
        item = self.item()
        item["snapshot"].update(equity=1499000, available=800000, margin=500000)
        self.assertEqual(profit_breakdown(item)["net"], Decimal(-1000))

    def test_shared_account_is_not_strategy_profit(self):
        item = self.item()
        item["profile"]["mode"] = "yd_test_execution"
        self.assertIsNone(profit_breakdown(item))

    def test_missing_cost_is_unknown_not_zero(self):
        item = self.item()
        del item["snapshot"]["interest"]
        self.assertIsNone(profit_breakdown(item))

    def test_invalid_funds_and_nonfinite_values(self):
        item = self.item()
        item["snapshot"]["funds_valid"] = False
        self.assertIsNone(profit_breakdown(item))
        item = self.item()
        item["snapshot"]["equity"] = "NaN"
        self.assertIsNone(profit_breakdown(item))


if __name__ == "__main__":
    unittest.main()
