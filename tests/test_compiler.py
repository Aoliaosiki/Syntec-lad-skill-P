from __future__ import annotations

import unittest

from syntec_lad.compiler import compile_plan
from syntec_lad.errors import LadUnsupportedError, LadValidationError
from syntec_lad.inspection import inspect_document
from syntec_lad.native import find_lad_dll, validate_document


def plan_with(condition: dict, actions: list[dict]) -> dict:
    return {
        "schema": "syntec-lad-plan/v1",
        "programs": [
            {
                "name": "MAIN",
                "networks": [{"condition": condition, "actions": actions}],
            }
        ],
    }


class CompilerTests(unittest.TestCase):
    def _native(self, plan: dict) -> None:
        document = compile_plan(plan)
        self.assertEqual(inspect_document(document)["integrity"]["issues"], [])
        try:
            find_lad_dll()
        except Exception as exc:
            self.skipTest(f"native LadDLL unavailable: {exc}")
        validate_document(document)

    def test_series_and_parallel(self) -> None:
        self._native(plan_with({"all": [{"contact": "I000"}, {"contact": "I001"}]}, [{"op": "OUT", "operand": "O010"}]))
        self._native(plan_with({"any": [{"contact": "I000"}, {"contact": "I001"}]}, [{"op": "OUT", "operand": "O011"}]))
        self._native(
            plan_with(
                {
                    "all": [
                        {"contact": "I002"},
                        {"any": [{"contact": "I003"}, {"contact": "O011"}]},
                    ]
                },
                [{"op": "OUT", "operand": "O011"}],
            )
        )

    def test_timer_counter_compare_move_and_subprogram(self) -> None:
        plan = {
            "schema": "syntec-lad-plan/v1",
            "encoding": "gb2312",
            "programs": [
                {
                    "name": "MAIN",
                    "comment": "主程序",
                    "networks": [
                        {
                            "comment": "定时",
                            "condition": {"contact": "I006"},
                            "actions": [
                                {
                                    "op": "TIM",
                                    "timer": "TM000",
                                    "unit": "100ms",
                                    "preset": "#00010",
                                }
                            ],
                        },
                        {
                            "comment": "计数",
                            "condition": {"contact": "I007"},
                            "actions": [
                                {
                                    "op": "CNTUP",
                                    "counter": "CT000",
                                    "preset": "#00005",
                                }
                            ],
                        },
                        {
                            "comment": "比较",
                            "condition": {
                                "compare": {
                                    "relation": "=",
                                    "value": "R0001",
                                    "other": "#00005",
                                }
                            },
                            "actions": [{"op": "OUT", "operand": "O012"}],
                        },
                        {
                            "comment": "传送",
                            "condition": {"always": True},
                            "actions": [{"op": "MOV", "src": "#00010", "dst": "R0001"}],
                        },
                        {
                            "comment": "调用",
                            "condition": {"always": True},
                            "actions": [{"op": "JSR", "target": "SUB1"}],
                        },
                    ],
                },
                {
                    "name": "SUB1",
                    "comment": "子程序",
                    "networks": [
                        {
                            "condition": {"contact": "I020"},
                            "actions": [{"op": "OUT", "operand": "O020"}],
                        }
                    ],
                },
            ],
        }
        document = compile_plan(plan)
        result = inspect_document(document)
        self.assertEqual(len(result["programs"]), 2)
        self.assertEqual(result["programs"][1]["name"], "SUB1")
        compare_cells = [
            cell
            for row in result["rows"]
            for cell in row["cells"]
            if cell["mnemonic"] == "CMPE"
        ]
        self.assertEqual(len(compare_cells), 1)
        self.assertEqual(compare_cells[0]["value"], "#00005 R0001")
        self._native(plan)

    def test_invalid_subprogram_and_missing_values(self) -> None:
        with self.assertRaises(LadValidationError):
            compile_plan(
                {
                    "schema": "syntec-lad-plan/v1",
                    "programs": [
                        {
                            "name": "MAIN",
                            "networks": [
                                {
                                    "condition": {"always": True},
                                    "actions": [{"op": "MOV", "src": "#1", "dst": "R1"}],
                                }
                            ],
                        },
                        {
                            "name": "TOO_LONG",
                            "networks": [],
                        },
                    ],
                }
            )
        with self.assertRaises(LadValidationError):
            compile_plan(plan_with({"contact": "I000"}, [{"op": "TIM", "timer": "TM000"}]))

    def test_too_wide_layout(self) -> None:
        contacts = [{"contact": f"I{i:03d}"} for i in range(10)]
        with self.assertRaises(LadUnsupportedError):
            compile_plan(plan_with({"all": contacts}, [{"op": "OUT", "operand": "O000"}]))

    def test_series_gate_timer_before_contact_and_coil(self) -> None:
        plan = plan_with(
            {
                "all": [
                    {"contact": "I000"},
                    {
                        "gate": {
                            "op": "TIM",
                            "timer": "TM001",
                            "unit": "100ms",
                            "preset": "#00010",
                        }
                    },
                    {"contact": "I001", "normally": "closed"},
                ]
            },
            [{"op": "OUT", "operand": "O010"}],
        )
        document = compile_plan(plan)
        row = inspect_document(document)["rows"][0]
        cells = [
            (cell["column"], cell["mnemonic"])
            for cell in row["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        self.assertEqual(
            cells,
            [(0, "LD"), (1, "TIM"), (3, "LDI"), (9, "OUT")],
        )
        self._native(plan)

    def test_same_action_uses_any_with_shared_prefix(self) -> None:
        plan = plan_with(
            {
                "all": [
                    {"contact": "A381"},
                    {
                        "any": [
                            {"contact": "A370"},
                            {"contact": "A365"},
                        ]
                    },
                ]
            },
            [{"op": "MOV", "src": "R6010", "dst": "R6011"}],
        )
        document = compile_plan(plan)
        rows = inspect_document(document)["rows"]
        top = [
            (cell["column"], cell["mnemonic"], cell.get("value", ""))
            for cell in rows[0]["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        bottom = [
            (cell["column"], cell["mnemonic"], cell.get("value", ""))
            for cell in rows[1]["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        self.assertEqual(
            top,
            [(0, "LD", "A381"), (1, "LD", "A370"), (8, "MOV", "R6010 R6011")],
        )
        self.assertEqual(bottom, [(1, "LD", "A365")])
        self._native(plan)

    def test_shared_prefix_branches_draw_prefix_once(self) -> None:
        plan = {
            "schema": "syntec-lad-plan/v1",
            "programs": [
                {
                    "name": "MAIN",
                    "networks": [
                        {
                            "comment": "XY 回原点",
                            "prefix": {
                                "all": [
                                    {"contact": "A020"},
                                    {"contact": "A023"},
                                ]
                            },
                            "branches": [
                                {
                                    "condition": {
                                        "contact": "I000",
                                        "normally": "closed",
                                    },
                                    "actions": [
                                        {"op": "OUT", "operand": "C006"}
                                    ],
                                },
                                {
                                    "condition": {
                                        "contact": "I001",
                                        "normally": "closed",
                                    },
                                    "actions": [
                                        {"op": "OUT", "operand": "C008"}
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        document = compile_plan(plan)
        rows = [
            row
            for row in inspect_document(document)["rows"]
            if row["kind"] == "code"
            and not any(cell["mnemonic"] in {"END", "FEND"} for cell in row["cells"])
        ]
        code = [
            [
                (cell["mnemonic"], cell.get("value", ""))
                for cell in row["cells"]
                if cell["opcode"] not in (0x00, 0x0D)
            ]
            for row in rows
        ]
        self.assertEqual(len(code), 2)
        self.assertEqual(sum(1 for row in code for item in row if item[1] == "A020"), 1)
        self.assertEqual(sum(1 for row in code for item in row if item[1] == "A023"), 1)
        self.assertIn(("OUT", "C006"), code[0])
        self.assertIn(("OUT", "C008"), code[1])
        self._native(plan)

    def test_shared_prefix_branch_can_contain_any_and_parallel_actions(self) -> None:
        plan = {
            "schema": "syntec-lad-plan/v1",
            "programs": [
                {
                    "name": "MAIN",
                    "networks": [
                        {
                            "prefix": {"contact": "A020"},
                            "branches": [
                                {
                                    "condition": {
                                        "any": [
                                            {"contact": "A023"},
                                            {"contact": "I000"},
                                        ]
                                    },
                                    "actions": [
                                        {"op": "OUT", "operand": "C006"},
                                        {"op": "OUT", "operand": "R0044.00"},
                                    ],
                                },
                                {
                                    "condition": {"contact": "I001"},
                                    "actions": [
                                        {"op": "OUT", "operand": "C008"}
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        self._native(plan)

    def test_shared_prefix_any_with_single_branch(self) -> None:
        plan = {
            "schema": "syntec-lad-plan/v1",
            "programs": [
                {
                    "name": "MAIN",
                    "networks": [
                        {
                            "prefix": {
                                "any": [
                                    {"contact": "A020"},
                                    {"contact": "A021"},
                                ]
                            },
                            "branches": [
                                {
                                    "condition": {"contact": "I000"},
                                    "actions": [
                                        {"op": "OUT", "operand": "C006"}
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        document = compile_plan(plan)
        cells = [
            cell
            for row in inspect_document(document)["rows"]
            for cell in row["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        self.assertEqual(
            sum(1 for cell in cells if cell.get("value") == "A020"),
            1,
        )
        self.assertEqual(
            sum(1 for cell in cells if cell.get("value") == "A021"),
            1,
        )
        self.assertTrue(
            any(
                cell["mnemonic"] == "OUT"
                and cell.get("value") == "C006"
                for cell in cells
            )
        )
        self._native(plan)

    def test_series_gate_timer_drives_rightmost_move(self) -> None:
        plan = plan_with(
            {
                "all": [
                    {"contact": "I000"},
                    {
                        "gate": {
                            "op": "TIM",
                            "timer": "TM005",
                            "unit": "100ms",
                            "preset": "#00010",
                        }
                    },
                ]
            },
            [{"op": "MOV", "src": "#00001", "dst": "R0810"}],
        )
        document = compile_plan(plan)
        row = inspect_document(document)["rows"][0]
        cells = [
            (cell["column"], cell["mnemonic"])
            for cell in row["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        self.assertEqual(
            cells,
            [
                (0, "LD"),
                (1, "TIM"),
                (8, "MOV"),
            ],
        )
        self._native(plan)

    def test_series_gate_rejects_move_and_arithmetic(self) -> None:
        with self.assertRaises(LadValidationError):
            compile_plan(
                plan_with(
                    {
                        "all": [
                            {"contact": "I000"},
                            {"gate": {"op": "MOV", "src": "#1", "dst": "R0100"}},
                        ]
                    },
                    [{"op": "OUT", "operand": "O010"}],
                )
            )
        with self.assertRaises(LadValidationError):
            compile_plan(
                plan_with(
                    {
                        "all": [
                            {"contact": "I000"},
                            {"gate": {"op": "ADD", "src": "#1", "dst": "R0100"}},
                        ]
                    },
                    [{"op": "OUT", "operand": "O010"}],
                )
            )

    def test_series_gate_inside_parallel_branch(self) -> None:
        plan = plan_with(
            {
                "any": [
                    {
                        "all": [
                            {"contact": "I000"},
                            {
                                "gate": {
                                    "op": "TIM",
                                    "timer": "TM002",
                                    "unit": "1s",
                                    "preset": "#00002",
                                }
                            },
                        ]
                    },
                    {"contact": "I001"},
                ]
            },
            [{"op": "OUT", "operand": "O011"}],
        )
        document = compile_plan(plan)
        rows = inspect_document(document)["rows"]
        top = [
            (cell["column"], cell["mnemonic"])
            for cell in rows[0]["cells"]
            if cell["opcode"] not in (0x00, 0x0D)
        ]
        self.assertIn((1, "TIM"), top)
        self._native(plan)

    def test_series_gate_rejects_expanded_layout(self) -> None:
        plan = {
            "schema": "syntec-lad-plan/v1",
            "programs": [
                {
                    "name": "MAIN",
                    "networks": [
                        {
                            "layout": "expanded",
                            "condition": {
                                "all": [
                                    {"contact": "I000"},
                                    {
                                        "gate": {
                                            "op": "TIM",
                                            "timer": "TM003",
                                            "unit": "100ms",
                                            "preset": "#00010",
                                        }
                                    },
                                ]
                            },
                            "actions": [{"op": "OUT", "operand": "O012"}],
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(LadUnsupportedError):
            compile_plan(plan)

    def test_series_gate_rejects_coil_and_wide_chain(self) -> None:
        with self.assertRaises(LadValidationError):
            compile_plan(
                plan_with(
                    {"all": [{"gate": {"op": "OUT", "operand": "O000"}}]},
                    [{"op": "OUT", "operand": "O001"}],
                )
            )
        compare = {
            "compare": {"relation": "=", "value": "R0001", "other": "#00001"}
        }
        condition = {
            "all": [
                {
                    "gate": {
                        "op": "TIM",
                        "timer": "TM004",
                        "unit": "100ms",
                        "preset": "#00010",
                    }
                },
                *[compare for _ in range(4)],
            ]
        }
        with self.assertRaises(LadUnsupportedError):
            compile_plan(
                plan_with(condition, [{"op": "MOV", "src": "#1", "dst": "R0100"}])
            )


if __name__ == "__main__":
    unittest.main()
