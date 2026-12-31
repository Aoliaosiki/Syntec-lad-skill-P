from __future__ import annotations

import unittest
from pathlib import Path

import syntec_lad
from syntec_lad.compiler import compile_plan
from syntec_lad.edition import AXIS_GENERATION, LAD_SIMULATION, MACHINE_SIMULATION
from syntec_lad.errors import LadValidationError
from syntec_lad.plan_lint import lint_plan

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def axis_plan() -> dict:
    return {
        "schema": "syntec-lad-plan/v1",
        "programs": [
            {
                "name": "MAIN",
                "networks": [
                    {
                        "condition": {"always": True},
                        "actions": [
                            {"op": "AXMOVE", "axis": "AX1", "data": "R0100"}
                        ],
                    }
                ],
            }
        ],
    }


class EditionGateTests(unittest.TestCase):
    def test_skill_simulation_gate_matches_edition(self) -> None:
        text = (PROJECT_ROOT / "SKILL.md").read_text(encoding="utf-8-sig")
        if LAD_SIMULATION:
            self.assertIn(
                "Mandatory LadEditor software simulation gate before delivery",
                text,
            )
            self.assertIn("--backend lad", text)
            self.assertIn("cannot satisfy or replace", text)
            self.assertIn("软件模拟验证未执行", text)
        else:
            for forbidden in ("simulate", "simulation", "仿真", "模拟器"):
                self.assertNotIn(forbidden, text)

    def test_public_edition_disables_simulation(self) -> None:
        if LAD_SIMULATION:
            self.skipTest("simulation is enabled in this build")
        self.assertFalse(MACHINE_SIMULATION)
        self.assertNotIn("simulate_native", syntec_lad.__all__)
        self.assertNotIn("simulate_and_open", syntec_lad.__all__)
        self.assertNotIn("simulate_machine", syntec_lad.__all__)

    def test_public_edition_rejects_axis_generation(self) -> None:
        if AXIS_GENERATION:
            self.skipTest("axis generation is enabled in this build")
        with self.assertRaises(LadValidationError) as raised:
            compile_plan(axis_plan())
        self.assertIn("HARD-DISABLED", str(raised.exception))
        self.assertIn("collision", str(raised.exception))
        result = lint_plan(axis_plan())
        self.assertFalse(result["ok"])
        self.assertIn(
            "axis_not_supported",
            {item["rule"] for item in result["issues"]},
        )
        message = " ".join(
            item["detail"] for item in result["issues"]
        )
        self.assertIn("硬性禁止", message)
        self.assertIn("人身伤害", message)


if __name__ == "__main__":
    unittest.main()
