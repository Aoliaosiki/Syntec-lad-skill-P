"""Minimal MCP stdio server for the Syntec ladder SDK.

The server is intentionally small and dependency-free. It exposes the native
inspection, address-lookup, build, patch, validate, and diff operations to
MCP clients such as WorkBuddy, Claude Desktop, Cursor, and other agents.

Protocol: JSON-RPC 2.0 over newline-delimited stdio, MCP 2024-11-05.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .address_db import default_address_db_path, lookup_address
from .edition import LAD_SIMULATION, MACHINE_SIMULATION
from .inspection import apply_inspection_filter, inspect_lad

SKILL_ROOT = Path(__file__).resolve().parents[1]
REFERENCE_ROOT = SKILL_ROOT / "references"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "inspect_lad",
        "description": (
            "Inspect a native Syntec .lad file: programs, comments, record "
            "ranges, hashes, network candidates, and integrity issues."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "absolute or relative .lad path"},
                "encoding": {
                    "type": "string",
                    "default": "auto",
                    "description": "auto, big5, gb2312, or gb18030",
                },
                "program": {
                    "type": "string",
                    "description": "only report networks inside this program (e.g. MAIN, 7)",
                },
                "network": {
                    "type": "string",
                    "description": "only report this network candidate (e.g. N0016 or 16)",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "lookup_address",
        "description": (
            "Look up a known C/S/R address, an R register's zone/permission/"
            "retain/bit-access facts, a macro @ resource value, or search the "
            "bundled 602-address engineering index by Chinese/English keyword."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "C6, C006, R600.1, or a keyword"},
                "limit": {"type": "integer", "default": 20, "minimum": 1},
            },
            "required": ["query"],
        },
    },
    {
        "name": "build_plan",
        "description": (
            "Build a new .lad from a reviewed syntec-lad-plan/v1 JSON file. "
            "Adjacent networks with equivalent conditions are merged first, "
            "and naming/resource warnings block generation unless "
            "allow_unverified is set. Native LadDLL validation is enabled by default."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "path to the plan JSON"},
                "output": {"type": "string", "description": "new .lad output path"},
                "no_native": {
                    "type": "boolean",
                    "default": False,
                    "description": "skip LadDLL only for a parser-only diagnostic",
                },
                "no_normalize": {
                    "type": "boolean",
                    "default": False,
                    "description": "do not merge equivalent adjacent networks",
                },
                "strict": {
                    "type": "boolean",
                    "default": False,
                    "description": "treat every lint warning as blocking",
                },
                "allow_unverified": {
                    "type": "boolean",
                    "default": False,
                    "description": "build even when the naming or resource gate fails",
                },
            },
            "required": ["plan", "output"],
        },
    },
    {
        "name": "patch_lad",
        "description": (
            "Apply a hash-pinned syntec-lad-change/v1 document to an existing "
            ".lad and write a new output file. Native validation is enabled by default."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string", "description": "source .lad path"},
                "change": {"type": "string", "description": "change JSON path"},
                "output": {"type": "string", "description": "new output .lad path"},
                "no_native": {
                    "type": "boolean",
                    "default": False,
                    "description": "skip LadDLL only for a parser-only diagnostic",
                },
                "strict": {
                    "type": "boolean",
                    "default": False,
                    "description": "treat every lint warning as blocking",
                },
            },
            "required": ["lad", "change", "output"],
        },
    },
    {
        "name": "validate_lad",
        "description": (
            "Validate a .lad with Python readback and, by default, the native "
            "32-bit LadDLL syntax checker."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string", "description": ".lad path"},
                "no_native": {
                    "type": "boolean",
                    "default": False,
                    "description": "skip LadDLL only for a parser-only diagnostic",
                },
            },
            "required": ["lad"],
        },
    },
    {
        "name": "simulate_lad",
        "description": (
            "Run a .lad scenario through MLCEdit's real 32-bit LadDLL "
            "simulation engine with explicit input steps, timed waits, "
            "state assertions, snapshots, and a JSON trace. This is headless "
            "behavioral simulation, not GUI click automation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string", "description": ".lad path"},
                "scenario": {
                    "type": "string",
                    "description": (
                        "optional syntec-lad-simulation/v1 JSON scenario path"
                    ),
                },
                "timeout_ms": {
                    "type": "number",
                    "minimum": 1,
                    "description": "optional overall timeout override",
                },
                "no_syntax_check": {
                    "type": "boolean",
                    "default": False,
                    "description": "skip the LadDLL syntax preflight for diagnostics",
                },
                "backend": {
                    "type": "string",
                    "enum": (
                        ["lad", "machine"]
                        if MACHINE_SIMULATION
                        else ["lad"]
                    ),
                    "default": "lad",
                    "description": (
                        "lad uses the LadDLL logic engine"
                        + (
                            "; machine runs the ladder inside a local "
                            "OpenCNC simulator profile"
                            if MACHINE_SIMULATION
                            else ""
                        )
                    ),
                },
                "simulator_root": {
                    "type": "string",
                    "description": (
                        (
                            "machine backend only: simulator profile root, "
                            "CncMon32.exe path, or Windows shortcut"
                        )
                        if MACHINE_SIMULATION
                        else "reserved; machine backend is unavailable"
                    ),
                },
                "takeover": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        (
                            "machine backend only: stop matching simulator "
                            "processes before replacing cnc.lad"
                        )
                        if MACHINE_SIMULATION
                        else "reserved; machine backend is unavailable"
                    ),
                },
            },
            "required": ["lad"],
        },
    },
    {
        "name": "diff_lad",
        "description": "Compare two .lad files at record and instruction-cell granularity.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "left": {"type": "string"},
                "right": {"type": "string"},
                "context": {"type": "integer", "default": 8, "minimum": 0},
            },
            "required": ["left", "right"],
        },
    },
    {
        "name": "lint_lad",
        "description": (
            "Static rule checks for a .lad: duplicate coils, S used as a coil, "
            "reused I/O points, out-of-range indices, simplified-Chinese comments."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string"},
                "io_max_uses": {"type": "integer", "default": 5, "minimum": 1},
            },
            "required": ["lad"],
        },
    },
    {
        "name": "lint_plan",
        "description": (
            "Audit a syntec-lad-plan/v1 before building: equivalent adjacent "
            "conditions that can share one actions array, unconditional "
            "networks, and mixed 1-cell/2-cell action widths."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "path to the plan JSON"},
            },
            "required": ["plan"],
        },
    },
    {
        "name": "crosscheck_lad",
        "description": (
            "Cross-check a .lad against paramext.pxt, ParamExt_*.xml, "
            "AlarmPLC_*.xml and an IO point table. Pass a backup directory via "
            "delivery to locate all of them automatically."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string", "description": "ladder path; optional with delivery"},
                "delivery": {
                    "type": "string",
                    "description": "MB/SB/package backup directory to auto-discover files",
                },
                "pxt": {"type": "string"},
                "param_xml": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "ParamExt_CHS/CHT/COM.xml; repeat to compare languages",
                },
                "alarm_xml": {"type": "string"},
                "io": {"type": "string", "description": "IO point table (address<TAB>description)"},
                "snapshots": {
                    "type": "string",
                    "description": "Confluence snapshot directory; documented addresses are compared with the ladder",
                },
                "cloud_online": {
                    "type": "boolean",
                    "description": "set true only after the agent actually read pages through Atlassian MCP",
                },
                "context": {"type": "integer", "default": 12, "minimum": 1},
            },
        },
    },
    {
        "name": "resource_report",
        "description": (
            "Inventory the addresses a .lad already uses, their comments, free "
            "candidates, and read-only violations. Never allocates: rows must be "
            "confirmed by a human before entering plan.resources."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lad": {"type": "string"},
                "io": {"type": "string", "description": "IO point table to compare against"},
                "r_max": {"type": "integer", "default": 1023},
            },
            "required": ["lad"],
        },
    },
    {
        "name": "comment_coverage",
        "description": (
            "Report comment coverage by level: L1 interface points (I/O/C/S, "
            "R0~R255), L2 program headers, L3 long notes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"lad": {"type": "string"}},
            "required": ["lad"],
        },
    },
    {
        "name": "confluence_status",
        "description": (
            "Report the Confluence verification level and any local snapshots. "
            "Always states explicitly when no online cloud verification happened."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshots": {"type": "string"},
                "online": {"type": "boolean"},
                "reason": {"type": "string"},
            },
        },
    },
    {
        "name": "read_reference",
        "description": (
            "Read a bundled knowledge reference by relative path, for example "
            "panming/patterns.md or knowledge-map.md."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "relative path under references/"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "list_references",
        "description": "List the bundled engineering knowledge reference files.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "explain_capabilities",
        "description": "Explain the tool workflow, safety boundary, and native validation gates.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

if not LAD_SIMULATION:
    TOOLS[:] = [tool for tool in TOOLS if tool["name"] != "simulate_lad"]


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _run_cli(args: list[str], *, fail_on_error: bool = True) -> dict[str, Any]:
    command = [sys.executable, "-m", "syntec_lad", *args]
    cwd = str(SKILL_ROOT) if (SKILL_ROOT / "syntec_lad").is_dir() else None
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    payload = {
        "returncode": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }
    if fail_on_error and result.returncode != 0:
        detail = payload["stderr"] or payload["stdout"] or "no output"
        raise RuntimeError(f"command failed ({result.returncode}): {detail}")
    return payload


def _tool_inspect(args: dict[str, Any]) -> dict[str, Any]:
    result = inspect_lad(
        args["path"],
        encoding=str(args.get("encoding") or "auto"),
    )
    program = args.get("program")
    network = args.get("network")
    if program or network:
        result, _note = apply_inspection_filter(
            result,
            program=program,
            network=network,
        )
    return result


def _tool_lookup(args: dict[str, Any]) -> dict[str, Any]:
    from .registers import describe_at_value, describe_register

    hits = lookup_address(
        str(args["query"]),
        limit=int(args.get("limit") or 20),
    )
    query = str(args["query"])
    query_upper = query.strip().upper()
    is_indirect = query_upper.startswith("@R") or query_upper.startswith("R@R")
    return {
        "query": query,
        "count": len(hits),
        "hits": hits,
        "register": None if is_indirect else describe_register(query),
        "at_value": (
            describe_at_value(query)
            if is_indirect or query.strip().startswith("@")
            else None
        ),
        "database": str(default_address_db_path()),
    }


def _tool_build(args: dict[str, Any]) -> dict[str, Any]:
    command = ["build", str(args["plan"]), str(args["output"])]
    if args.get("no_normalize"):
        command.append("--no-normalize")
    if args.get("strict"):
        command.append("--strict")
    if args.get("allow_unverified"):
        command.append("--allow-unverified")
    if args.get("no_native"):
        command.append("--no-native")
    return _run_cli(command)


def _tool_patch(args: dict[str, Any]) -> dict[str, Any]:
    command = [
        "patch",
        str(args["lad"]),
        str(args["change"]),
        str(args["output"]),
    ]
    if args.get("no_native"):
        command.append("--no-native")
    if args.get("strict"):
        command.append("--strict")
    return _run_cli(command)


def _tool_validate(args: dict[str, Any]) -> dict[str, Any]:
    command = ["validate", str(args["lad"])]
    if args.get("no_native"):
        command.append("--no-native")
    return _run_cli(command)


def _tool_simulate(args: dict[str, Any]) -> dict[str, Any]:
    command = ["simulate", str(args["lad"]), "--json"]
    if args.get("backend"):
        command += ["--backend", str(args["backend"])]
    if args.get("scenario"):
        command += ["--scenario", str(args["scenario"])]
    if args.get("timeout_ms") is not None:
        command += ["--timeout-ms", str(args["timeout_ms"])]
    if args.get("no_syntax_check"):
        command.append("--no-syntax-check")
    if args.get("simulator_root"):
        command += ["--simulator-root", str(args["simulator_root"])]
    if args.get("takeover"):
        command.append("--takeover")
    return _run_cli(command, fail_on_error=False)


def _tool_diff(args: dict[str, Any]) -> dict[str, Any]:
    command = [
        "diff",
        str(args["left"]),
        str(args["right"]),
        "--context",
        str(int(args.get("context") or 8)),
    ]
    return _run_cli(command, fail_on_error=False)


def _tool_lint(args: dict[str, Any]) -> dict[str, Any]:
    command = ["lint", str(args["lad"]), "--json"]
    if args.get("io_max_uses"):
        command += ["--io-max-uses", str(int(args["io_max_uses"]))]
    return _run_cli(command, fail_on_error=False)


def _tool_lint_plan(args: dict[str, Any]) -> dict[str, Any]:
    return _run_cli(
        ["plan-lint", str(args["plan"]), "--json"],
        fail_on_error=False,
    )


def _tool_crosscheck(args: dict[str, Any]) -> dict[str, Any]:
    command = ["crosscheck", "--json"]
    if args.get("lad"):
        command.append(str(args["lad"]))
    if args.get("delivery"):
        command += ["--delivery", str(args["delivery"])]
    if args.get("pxt"):
        command += ["--pxt", str(args["pxt"])]
    for item in args.get("param_xml") or []:
        command += ["--param-xml", str(item)]
    if args.get("alarm_xml"):
        command += ["--alarm-xml", str(args["alarm_xml"])]
    if args.get("io"):
        command += ["--io", str(args["io"])]
    if args.get("snapshots"):
        command += ["--snapshots", str(args["snapshots"])]
    if args.get("cloud_online"):
        command.append("--cloud-online")
    if args.get("context"):
        command += ["--context", str(int(args["context"]))]
    return _run_cli(command, fail_on_error=False)


def _tool_resources(args: dict[str, Any]) -> dict[str, Any]:
    command = ["resources", str(args["lad"]), "--json"]
    if args.get("io"):
        command += ["--io", str(args["io"])]
    if args.get("r_max"):
        command += ["--r-max", str(int(args["r_max"]))]
    return _run_cli(command, fail_on_error=False)


def _tool_comments(args: dict[str, Any]) -> dict[str, Any]:
    return _run_cli(
        ["comments", str(args["lad"]), "--json"],
        fail_on_error=False,
    )


def _tool_confluence_status(args: dict[str, Any]) -> dict[str, Any]:
    command = ["cloud-status", "--json"]
    if args.get("snapshots"):
        command += ["--snapshots", str(args["snapshots"])]
    if args.get("online"):
        command.append("--online")
    if args.get("reason"):
        command += ["--reason", str(args["reason"])]
    return _run_cli(command, fail_on_error=False)


def _resolve_reference(name: str) -> Path:
    root = REFERENCE_ROOT.resolve()
    candidate = (root / name).resolve()
    if candidate == root or root not in candidate.parents:
        raise ValueError("reference path escapes references/")
    if not candidate.is_file():
        raise ValueError(f"reference not found: {name}")
    if candidate.suffix.lower() not in {".md", ".json", ".csv", ".txt"}:
        raise ValueError("only text reference files can be read")
    return candidate


def _tool_read_reference(args: dict[str, Any]) -> str:
    path = _resolve_reference(str(args["name"]))
    return path.read_text(encoding="utf-8-sig")


def _tool_list_references(_: dict[str, Any]) -> list[str]:
    root = REFERENCE_ROOT.resolve()
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix.lower() in {".md", ".json", ".csv", ".txt"}
    )


def _tool_explain(_: dict[str, Any]) -> str:
    workflow = [
        "1. inspect_lad on the native source.",
        "2. resource_report on an existing file; confluence_status to state the cloud evidence level.",
        "3. Read the relevant reference via read_reference.",
        "4. Resolve every missing I/O, register, timer, counter, preset, and interlock value.",
        "5. Record confirmed addresses in plan.resources with source=user or io-table.",
        "6. Create a reviewed syntec-lad-plan/v1 or syntec-lad-change/v1 JSON document.",
        "7. Run lint_plan, merge equivalent adjacent conditions, then build_plan or patch_lad.",
        "8. validate_lad, lint_lad, comment_coverage, and diff_lad.",
    ]
    if LAD_SIMULATION:
        workflow.append(
            "9. For behavioral checks, run simulate_lad with explicit inputs and expectations."
        )
    return "\n".join(
        [
            "Syntec Ladder SDK MCP adapter",
            "",
            "Workflow:",
            *workflow,
            "",
            "Safety:",
            "- Native .lad is the only writable source format.",
            "- Knowledge examples do not supply machine-specific addresses.",
            "- source=suggested in plan.resources blocks build; a human must confirm first.",
            "- Without Atlassian MCP the report says cloud verification did not happen.",
            "- Final delivery requires parser readback and native LadDLL success.",
            "- This server never clicks the editor and never uploads to a CNC.",
            "",
            f"Address database: {default_address_db_path()}",
        ]
    )


TOOL_HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "inspect_lad": _tool_inspect,
    "lookup_address": _tool_lookup,
    "build_plan": _tool_build,
    "patch_lad": _tool_patch,
    "validate_lad": _tool_validate,
    "simulate_lad": _tool_simulate,
    "diff_lad": _tool_diff,
    "lint_lad": _tool_lint,
    "lint_plan": _tool_lint_plan,
    "crosscheck_lad": _tool_crosscheck,
    "resource_report": _tool_resources,
    "comment_coverage": _tool_comments,
    "confluence_status": _tool_confluence_status,
    "read_reference": _tool_read_reference,
    "list_references": _tool_list_references,
    "explain_capabilities": _tool_explain,
}

if not LAD_SIMULATION:
    TOOL_HANDLERS.pop("simulate_lad", None)


def _error(code: int, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _result(value: Any) -> dict[str, Any]:
    text = value if isinstance(value, str) else _json_text(value)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": False,
    }


def _dispatch(method: str, params: dict[str, Any]) -> Any:
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "syntec-lad", "version": __version__},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            raise KeyError(f"unknown tool: {name}")
        return _result(handler(arguments))
    raise KeyError(f"unsupported method: {method}")


def _handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    request_id = request.get("id")
    method = str(request.get("method") or "")
    params = request.get("params") or {}
    if request_id is None:
        return None
    try:
        result = _dispatch(method, params)
    except KeyError as exc:
        return {"id": request_id, "error": _error(-32601, str(exc))}
    except Exception as exc:  # tool errors are reported inside the result
        if method == "tools/call":
            return {
                "id": request_id,
                "result": {
                    "content": [{"type": "text", "text": f"tool error: {exc}"}],
                    "isError": True,
                },
            }
        return {"id": request_id, "error": _error(-32603, str(exc))}
    return {"id": request_id, "result": result}


def _force_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main() -> int:
    _force_utf8_stdio()
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(request, dict):
            continue
        response = _handle_request(request)
        if response is not None:
            sys.stdout.write(
                json.dumps(
                    {"jsonrpc": "2.0", **response},
                    ensure_ascii=False,
                )
                + "\n"
            )
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

