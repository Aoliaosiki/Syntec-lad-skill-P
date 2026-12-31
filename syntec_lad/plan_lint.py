"""Plan-level checks that run before a ladder is compiled.

The native ``lint`` command works on a generated ``.lad``.  This module checks
the reviewed JSON plan instead, so repeated conditions are reported while the
model can still merge them into one ``actions`` array.  Conditions are
compared after DNF normalization, which ignores commutative ordering and
equivalent ``all``/``any`` nesting.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .compiler import GATE_OPS, _condition_dnf, _parse_condition_node
from .edition import AXIS_GENERATION
from .errors import LadError
from .registers import (
    describe_register,
    parse_register,
    register_zone,
    write_assessment,
)

PLAN_LINT_SCHEMA = "syntec-lad-plan-lint/v1"

ONE_CELL_ACTIONS = {"OUT", "OUTI", "PLS", "PLF", "SET", "RST"}
FLOW_ACTIONS = {"JMP", "JSR", "MSG"}

RESOURCE_SOURCES = {"io-table", "user", "scan", "suggested"}
RESOURCE_REQUIRED_FAMILIES = {"I", "O", "C", "S"}
COIL_ACTIONS = {"OUT", "OUTI", "PLS", "PLF", "SET", "RST"}
DATA_ACTIONS = {"MOV", "ADD", "SUB", "MUL", "DIV", "AND", "OR", "XOR"}
TIMER_ACTIONS = {"TIM"}
COUNTER_ACTIONS = {"CNTUP", "CNTDOWN", "CNTRESET", "CNTRINGUP", "CNTRINGDOWN"}
TIMER_COUNTER_ACTIONS = TIMER_ACTIONS | COUNTER_ACTIONS
AXIS_ACTIONS = {"AXMOVE", "AXRUN", "AXSTOP"}
SPLIT_HINT_ACTIONS = {"OUT", "OUTI", "SET", "RST", "MOV", "TIM"} | COUNTER_ACTIONS
MIRROR_SAFE_ACTIONS = {
    "OUT",
    "OUTI",
    "SET",
    "RST",
    "MOV",
    "ADD",
    "SUB",
    "MUL",
    "DIV",
    "AND",
    "OR",
    "XOR",
} | TIMER_COUNTER_ACTIONS
ADDR_TOKEN_RE = re.compile(r"@?\b(I|O|A|C|S|TM|CT)(\d{1,4})(?:\.(\d{1,2}))?\b")
REG_TOKEN_RE = re.compile(r"@?\bR(\d{1,5})(?:\.(\d{1,2}))?\b")
AXIS_TOKEN_RE = re.compile(r"^AX(\d{1,5})$")
AXIS_MOVE_DATA_RE = re.compile(r"^R(\d{1,5})$")
CONST_INT_RE = re.compile(r"^#([+-]?\d{1,6})$")
PROGRAM_NAME_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")
PROGRAM_TITLE_CATEGORY_RE = re.compile(r"^【[^】\r\n]{1,10}】\s*[-－–—─]\s*\S")
PROGRAM_TITLE_NUMBER_RE = re.compile(r"^\s*(?:[（(]\s*\d+\s*[)）]|\d+\s*[.、:：])")
PROGRAM_TITLE_TRAILING_NUMBER_RE = re.compile(r"[（(]\s*\d+\s*[)）]\s*$")
PROGRAM_TITLE_SENTENCE_RE = re.compile(r"[，,。；;！!？?、]")

PROGRAM_TITLE_MAX_CHARS = 20

# ``build`` refuses these even though ``plan-lint`` reports them as warnings:
# they are the conventions the field keeps asking for and are cheap to fix
# before any bytes are generated.
BUILD_BLOCKING_RULES = frozenset(
    {
        "program_title_missing",
        "program_title_too_long",
        "program_title_sentence",
        "resources_missing",
        "mcode_decode_without_s029",
        "mcode_wait_without_c38",
        "mcode_c38_forced_on",
        "mcode_state_machine_missing",
        "mcode_c38_driven_by_decode",
        "mcode_fixed_framework_missing",
        "self_hold_gated_by_mcode",
    }
)


def _operand_key(operand: Any) -> tuple[Any, ...] | None:
    if operand is None:
        return None
    return (operand.kind, operand.raw, operand.indirect, operand.text)


def _leaf_key(leaf: Any) -> tuple[Any, ...]:
    # ``Leaf.key`` includes the original source spelling (``I0`` vs ``I000``).
    # Use the decoded operands instead so both spellings compare equal.
    return (
        leaf.kind,
        leaf.opcode,
        leaf.width,
        _operand_key(leaf.op1),
        _operand_key(leaf.op2),
    )


def _reduce_terms(terms: Iterable[frozenset[tuple[Any, ...]]]) -> frozenset[
    frozenset[tuple[Any, ...]]
]:
    unique = set(terms)
    if frozenset() in unique:
        return frozenset({frozenset()})
    # Absorption: A OR (A AND B) is still A.
    reduced = {
        term
        for term in unique
        if not any(other < term for other in unique)
    }
    return frozenset(reduced)


def condition_signature(condition: Any) -> frozenset[frozenset[tuple[Any, ...]]]:
    """Return a commutative DNF signature for a plan condition."""

    terms = _condition_dnf(_parse_condition_node(condition))
    return _reduce_terms(
        frozenset(_leaf_key(leaf) for leaf in term) for term in terms
    )


def _condition_width(condition: Any) -> int:
    terms = _condition_dnf(_parse_condition_node(condition))
    return max((sum(leaf.width for leaf in term) for term in terms), default=0)


def _action_width(action: Any) -> int:
    if not isinstance(action, dict):
        return 2
    return 1 if str(action.get("op", "")).upper() in ONE_CELL_ACTIONS else 2


def _and_conditions(first: Any, second: Any) -> Any:
    required = []
    for condition in (first, second):
        if condition is None:
            continue
        if isinstance(condition, dict) and condition.get("always") is True:
            continue
        required.append(condition)
    if not required:
        return {"always": True}
    if len(required) == 1:
        return required[0]
    return {"all": required}


def _network_segments(network: dict[str, Any]) -> list[tuple[Any, Any]]:
    """Return logical (condition, actions) segments for either network shape."""

    branches = network.get("branches")
    if isinstance(branches, list):
        prefix = network.get("prefix")
        return [
            (
                _and_conditions(prefix, branch.get("condition")),
                branch.get("actions"),
            )
            for branch in branches
            if isinstance(branch, dict)
        ]
    return [(network.get("condition"), network.get("actions"))]


def _network_actions(network: dict[str, Any]) -> list[Any]:
    actions: list[Any] = []
    for _condition, group in _network_segments(network):
        if isinstance(group, list):
            actions.extend(group)
    return actions


def _condition_literal_map(condition: Any) -> dict[tuple[Any, ...], dict[str, Any]]:
    literals: dict[tuple[Any, ...], dict[str, Any]] = {}
    if not isinstance(condition, dict):
        return literals
    if "contact" in condition or "compare" in condition:
        node = _parse_condition_node(condition)
        if node.leaf is not None:
            literals[_leaf_key(node.leaf)] = dict(condition)
        return literals
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                literals.update(_condition_literal_map(child))
    return literals


def _condition_contact_terms(
    condition: Any,
) -> list[list[tuple[str, str]]]:
    """Flatten contacts to DNF while ignoring non-contact leaves.

    This helper is only used for the semantic self-hold check.  Comparison and
    gate leaves still keep their term position through the empty contact list,
    so ``all``/``any`` structure is not accidentally treated as always true.
    """

    if not isinstance(condition, dict):
        return []
    if "contact" in condition:
        address = _normalize(condition.get("contact"))
        if address is None:
            return []
        normally = str(condition.get("normally", "open")).lower()
        return [[(address, normally)]]
    if (
        "compare" in condition
        or "gate" in condition
        or condition.get("always") is True
    ):
        return [[]]
    if "all" in condition:
        children = condition.get("all")
        if not isinstance(children, list):
            return []
        result: list[list[tuple[str, str]]] = [[]]
        for child in children:
            child_terms = _condition_contact_terms(child)
            if not child_terms:
                return []
            result = [
                left + right
                for left in result
                for right in child_terms
            ]
        return result
    if "any" in condition:
        children = condition.get("any")
        if not isinstance(children, list) or not children:
            return []
        result = []
        for child in children:
            result.extend(_condition_contact_terms(child))
        return result
    return []


def _condition_has_gate_dict(condition: Any) -> bool:
    if not isinstance(condition, dict):
        return False
    if "gate" in condition:
        return True
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list) and any(
            _condition_has_gate_dict(child) for child in children
        ):
            return True
    return False


def _self_hold_mcode_issues(
    network: dict[str, Any],
    program: str,
    network_id: str,
) -> list[dict[str, Any]]:
    """Reject a self-holding OUT coil whose hold path is gated by S029.

    ``S029`` is the current M-code read window.  If every positive self-hold
    term also contains ``S029``, the coil drops as soon as the controller
    clears the M code.  That is an M-scoped state, not a persistent latch.
    """

    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for condition, actions in _network_segments(network):
        if _condition_has_gate_dict(condition) or not isinstance(actions, list):
            continue
        terms = _condition_contact_terms(condition)
        if not terms:
            continue
        for action in actions:
            if not isinstance(action, dict):
                continue
            if str(action.get("op", "")).upper() != "OUT":
                continue
            coil = _normalize(action.get("operand"))
            if coil is None or coil in seen:
                continue
            hold_terms = [
                term
                for term in terms
                if any(
                    address == coil and normally == "open"
                    for address, normally in term
                )
            ]
            if not hold_terms:
                continue
            gated = all(
                any(
                    address == "S29" and normally == "open"
                    for address, normally in term
                )
                for term in hold_terms
            )
            if not gated:
                continue
            seen.add(coil)
            issues.append(
                _issue(
                    "self_hold_gated_by_mcode",
                    "warning",
                    f"{coil} 在条件中用常开触点自保持，但所有保持支路都被 "
                    "S029 串接。S029 只表示当前 M 码读取窗口；M 码结束时 "
                    f"{coil} 会被强制断开，这不是真自锁。固定 M 码写法应让 "
                    "S029/R1 只在直接译码支路使用，再另建过程状态位；"
                    "自保持支路只保留该状态位和真实停止/复位/许可条件",
                    program=program,
                    networks=[network_id],
                )
            )
    return issues


def _condition_leaf_count_node(node: Any) -> int:
    if node.kind == "true":
        return 0
    if node.kind == "leaf":
        return 1
    return sum(_condition_leaf_count_node(child) for child in node.children)


def _expression_size(expression: tuple[Any, ...]) -> int:
    kind = expression[0]
    if kind == "always":
        return 0
    if kind == "lit":
        return 1
    return sum(_expression_size(child) for child in expression[1])


def _factor_dnf_expression(
    terms: frozenset[frozenset[tuple[Any, ...]]],
) -> tuple[Any, ...]:
    if frozenset() in terms:
        return ("always",)
    if len(terms) == 1:
        term = next(iter(terms))
        literals = tuple(("lit", key) for key in sorted(term, key=repr))
        if not literals:
            return ("always",)
        if len(literals) == 1:
            return literals[0]
        return ("all", literals)

    common = set(next(iter(terms)))
    for term in terms:
        common &= set(term)
    if common:
        remainder = frozenset(
            frozenset(term - common) for term in terms
        )
        inner = _factor_dnf_expression(remainder)
        children = [
            ("lit", key) for key in sorted(common, key=repr)
        ]
        if inner != ("always",):
            children.append(inner)
        if len(children) == 1:
            return children[0]
        return ("all", tuple(children))

    counts: dict[tuple[Any, ...], int] = {}
    for term in terms:
        for key in term:
            counts[key] = counts.get(key, 0) + 1
    factor = max(
        counts,
        key=lambda key: (counts[key], repr(key)),
    )
    yes_terms = frozenset(term - {factor} for term in terms if factor in term)
    no_terms = frozenset(term for term in terms if factor not in term)
    yes = _factor_dnf_expression(yes_terms)
    yes_branch = (
        ("lit", factor)
    )
    if yes != ("always",):
        yes_branch = ("all", (yes_branch, yes))
    if not no_terms:
        return yes_branch
    return ("any", (yes_branch, _factor_dnf_expression(no_terms)))


def _expression_to_condition(
    expression: tuple[Any, ...],
    literals: dict[tuple[Any, ...], dict[str, Any]],
) -> dict[str, Any]:
    kind = expression[0]
    if kind == "always":
        return {"always": True}
    if kind == "lit":
        return dict(literals[expression[1]])
    children = [
        _expression_to_condition(child, literals)
        for child in expression[1]
    ]
    if kind == "all":
        flattened: list[dict[str, Any]] = []
        for child in children:
            if child.get("always") is True:
                continue
            if isinstance(child.get("all"), list):
                flattened.extend(child["all"])
            else:
                flattened.append(child)
        if not flattened:
            return {"always": True}
        if len(flattened) == 1:
            return flattened[0]
        return {"all": flattened}
    if kind == "any":
        if any(child.get("always") is True for child in children):
            return {"always": True}
        flattened = []
        for child in children:
            if isinstance(child.get("any"), list):
                flattened.extend(child["any"])
            else:
                flattened.append(child)
        if len(flattened) == 1:
            return flattened[0]
        return {"any": flattened}
    raise LadError(f"unknown factored expression kind: {kind}")


def _suggest_factored_condition(
    condition: Any,
) -> tuple[dict[str, Any], int, int] | None:
    if condition is None or _condition_has_gate(condition):
        return None
    node = _parse_condition_node(condition)
    if node.kind == "true":
        return None
    literals = _condition_literal_map(condition)
    signature = condition_signature(condition)
    expression = _factor_dnf_expression(signature)
    candidate = _expression_to_condition(expression, literals)
    try:
        if condition_signature(candidate) != signature:
            return None
    except LadError:
        return None
    current_size = _condition_leaf_count_node(node)
    suggested_size = _expression_size(expression)
    if suggested_size >= current_size:
        return None
    return candidate, current_size, suggested_size


def _network_widths(network: dict[str, Any]) -> set[int]:
    actions = _network_actions(network)
    return {_action_width(action) for action in actions}


def _has_flow_action(network: dict[str, Any]) -> bool:
    actions = _network_actions(network)
    return any(
        isinstance(action, dict)
        and str(action.get("op", "")).upper() in FLOW_ACTIONS
        for action in actions
    )


def _issue(
    rule: str,
    severity: str,
    detail: str,
    *,
    program: str | None,
    networks: list[str],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "rule": rule,
        "severity": severity,
        "detail": detail,
        "program": program,
        "network": networks[-1] if networks else None,
        "networks": networks,
    }
    if extra:
        item.update(extra)
    return item


def _normalize(raw: Any) -> str | None:
    if raw is None:
        return None
    raw_text = str(raw).strip().upper()
    if raw_text.startswith("R@R"):
        raw_text = "R" + raw_text[3:]
    text = raw_text.replace("@", "")
    if not text:
        return None
    match = REG_TOKEN_RE.fullmatch(text)
    if match:
        bit = match.group(2)
        return f"R{int(match.group(1))}" + (f".{int(bit):02d}" if bit else "")
    match = ADDR_TOKEN_RE.fullmatch(text)
    if match:
        bit = match.group(3)
        return f"{match.group(1)}{int(match.group(2))}" + (
            f".{int(bit):02d}" if bit else ""
        )
    return None


def _walk_condition(condition: Any, found: set[str]) -> None:
    if not isinstance(condition, dict):
        return
    contact = _normalize(condition.get("contact"))
    if contact:
        found.add(contact)
    compare = condition.get("compare")
    if isinstance(compare, dict):
        for key in ("value", "other"):
            address = _normalize(compare.get(key))
            if address:
                found.add(address)
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                _walk_condition(child, found)


def _touch(
    usage: dict[str, dict[str, Any]],
    raw: Any,
    *,
    write: bool,
    program: str,
    network: str,
) -> None:
    address = _normalize(raw)
    if not address:
        return
    entry = usage.setdefault(
        address,
        {
            "addr": address,
            "reads": 0,
            "writes": 0,
            "programs": [],
            "networks": [],
        },
    )
    if write:
        entry["writes"] += 1
    else:
        entry["reads"] += 1
    if program not in entry["programs"]:
        entry["programs"].append(program)
    if network not in entry["networks"]:
        entry["networks"].append(network)


def _touch_action(
    usage: dict[str, dict[str, Any]],
    action: dict[str, Any],
    *,
    program: str,
    network: str,
) -> None:
    op = str(action.get("op") or "").upper()
    if op in COIL_ACTIONS:
        _touch(
            usage,
            action.get("operand"),
            write=True,
            program=program,
            network=network,
        )
    elif op in TIMER_ACTIONS:
        _touch(
            usage,
            action.get("timer"),
            write=True,
            program=program,
            network=network,
        )
        _touch(
            usage,
            action.get("preset"),
            write=False,
            program=program,
            network=network,
        )
    elif op in COUNTER_ACTIONS:
        _touch(
            usage,
            action.get("counter"),
            write=True,
            program=program,
            network=network,
        )
        _touch(
            usage,
            action.get("preset"),
            write=False,
            program=program,
            network=network,
        )
    elif op in DATA_ACTIONS:
        _touch(
            usage,
            action.get("src"),
            write=False,
            program=program,
            network=network,
        )
        _touch(
            usage,
            action.get("dst"),
            write=True,
            program=program,
            network=network,
        )
    elif op == "AXMOVE":
        data = _normalize(action.get("data"))
        if data and "." not in data:
            base = int(data[1:])
            for offset in range(4):
                _touch(
                    usage,
                    f"R{base + offset:04d}",
                    write=False,
                    program=program,
                    network=network,
                )
    elif op == "AXRUN":
        _touch(
            usage,
            action.get("program"),
            write=False,
            program=program,
            network=network,
        )


def _condition_has_gate(condition: Any) -> bool:
    if not isinstance(condition, dict):
        return False
    if isinstance(condition.get("gate"), dict):
        return True
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list) and any(
            _condition_has_gate(child) for child in children
        ):
            return True
    return False


def _condition_gate_ops(condition: Any) -> list[str]:
    """Return every ``condition.gate.op`` without validating the plan."""

    if not isinstance(condition, dict):
        return []
    found: list[str] = []
    gate = condition.get("gate")
    if isinstance(gate, dict):
        found.append(str(gate.get("op") or "").upper())
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                found.extend(_condition_gate_ops(child))
    return found


def _collect_condition_usage(
    condition: Any,
    usage: dict[str, dict[str, Any]],
    *,
    program: str,
    network: str,
) -> None:
    if not isinstance(condition, dict):
        return
    contact = _normalize(condition.get("contact"))
    if contact:
        _touch(
            usage,
            contact,
            write=False,
            program=program,
            network=network,
        )
    compare = condition.get("compare")
    if isinstance(compare, dict):
        for key in ("value", "other"):
            _touch(
                usage,
                compare.get(key),
                write=False,
                program=program,
                network=network,
            )
    gate = condition.get("gate")
    if isinstance(gate, dict):
        _touch_action(usage, gate, program=program, network=network)
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                _collect_condition_usage(
                    child,
                    usage,
                    program=program,
                    network=network,
                )


def _value_key(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().upper().replace(" ", "")
    return _normalize(text) or text


_TIMER_UNIT_ALIASES = {
    "0.001s": "1ms",
    "0.01s": "10ms",
    "0.1s": "100ms",
    "1000ms": "1s",
    "1.0s": "1s",
}


def _single_action_signature(network: dict[str, Any]) -> tuple[Any, ...] | None:
    """Identify one action that can be shared by two trigger conditions.

    PLS/PLF are excluded: merging two edge-triggered pulses into one OR gate
    changes the pulse behavior.  Flow/axis actions are excluded for the same
    reason they cannot share an action bus.
    """

    actions = network.get("actions")
    if not isinstance(actions, list) or len(actions) != 1:
        return None
    action = actions[0]
    if not isinstance(action, dict):
        return None
    op = str(action.get("op") or "").upper()
    if op not in SPLIT_HINT_ACTIONS:
        return None
    if op in {"OUT", "OUTI", "SET", "RST"}:
        operand = _value_key(action.get("operand"))
        return (op, operand) if operand else None
    if op == "MOV":
        src = _value_key(action.get("src"))
        dst = _value_key(action.get("dst"))
        return (op, src, dst) if src and dst else None
    if op == "TIM":
        timer = _value_key(action.get("timer"))
        preset = _value_key(action.get("preset"))
        unit = str(action.get("unit") or "100ms").lower().replace(" ", "")
        unit = _TIMER_UNIT_ALIASES.get(unit, unit)
        return (op, timer, unit, preset) if timer else None
    counter = _value_key(action.get("counter"))
    preset = _value_key(action.get("preset"))
    return (op, counter, preset) if counter else None


def _same_action_split_issues(
    networks: list[Any],
    program: str,
) -> list[dict[str, Any]]:
    """Warn when two adjacent networks drive the same action separately.

    ``A381 & A370 -> MOV R6010 R6011`` plus ``A381 & A365 -> MOV R6010 R6011``
    is logically the same trigger set as one network with ``any``, but draws
    the common prefix twice.  Gate conditions are skipped because their
    execution order must not be folded into an OR.
    """

    issues: list[dict[str, Any]] = []
    previous: tuple[str, tuple[Any, ...], Any] | None = None
    for index, network in enumerate(networks, start=1):
        if not isinstance(network, dict):
            previous = None
            continue
        network_id = f"N{index:04d}"
        signature = _single_action_signature(network)
        if signature is None:
            previous = None
            continue
        if previous is not None:
            previous_id, previous_signature, previous_condition = previous
            if (
                signature == previous_signature
                and not _condition_has_gate(previous_condition)
                and not _condition_has_gate(network.get("condition"))
            ):
                try:
                    equivalent = condition_signature(
                        previous_condition
                    ) == condition_signature(network.get("condition"))
                except LadError:
                    equivalent = False
                if not equivalent:
                    op = str(signature[0])
                    operands = " ".join(
                        str(value) for value in signature[1:] if value
                    )
                    label = f"{op} {operands}".strip()
                    issues.append(
                        _issue(
                            "same_action_split_network",
                            "warning",
                            f"{previous_id} 与 {network_id} 驱动同一个动作 "
                            f"{label}，但条件不同、被拆成两条 network。"
                            "若这是同一动作的两个触发源，应写进一条 network 的 "
                            "any：公共前缀只画一次，例如 "
                            "A381 & (A370 | A365) → MOV ...；不要拆成两行。",
                            program=program,
                            networks=[previous_id, network_id],
                        )
                    )
        previous = (network_id, signature, network.get("condition"))
    return issues


def _network_shape_issues(
    network: dict[str, Any],
    program: str,
    network_id: str,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    has_branches = "branches" in network
    has_actions = "actions" in network
    if has_branches:
        if has_actions or "condition" in network:
            issues.append(
                _issue(
                    "network_shape_invalid",
                    "error",
                    f"{network_id} 同时使用了 actions/condition 与 prefix/branches；"
                    "普通网络和共享前缀网络必须二选一",
                    program=program,
                    networks=[network_id],
                )
            )
        if "prefix" not in network:
            issues.append(
                _issue(
                    "network_shape_invalid",
                    "error",
                    f"{network_id} 使用 branches 但缺少 prefix；"
                    "没有任何分支条件可共用的无条件结构请直接写 actions",
                    program=program,
                    networks=[network_id],
                )
            )
        branches = network.get("branches")
        if not isinstance(branches, list) or not branches:
            issues.append(
                _issue(
                    "network_shape_invalid",
                    "error",
                    f"{network_id}.branches 必须是非空数组",
                    program=program,
                    networks=[network_id],
                )
            )
        else:
            for index, branch in enumerate(branches, start=1):
                if not isinstance(branch, dict):
                    issues.append(
                        _issue(
                            "network_shape_invalid",
                            "error",
                            f"{network_id} 的支路 {index} 不是对象",
                            program=program,
                            networks=[network_id],
                        )
                    )
                    continue
                actions = branch.get("actions")
                if not isinstance(actions, list) or not actions:
                    issues.append(
                        _issue(
                            "network_shape_invalid",
                            "error",
                            f"{network_id} 的支路 {index} 缺少非空 actions",
                            program=program,
                            networks=[network_id],
                        )
                    )
        if str(network.get("layout", "auto")).lower() != "auto":
            issues.append(
                _issue(
                    "prefixed_layout_not_supported",
                    "error",
                    f"{network_id} 是 prefix/branches 网络，只支持 layout=auto；"
                    "共享前缀不能退回逐动作 DNF 展开",
                    program=program,
                    networks=[network_id],
                )
            )
        return issues
    if not has_actions:
        issues.append(
            _issue(
                "network_shape_invalid",
                "error",
                f"{network_id} 缺少 actions",
                program=program,
                networks=[network_id],
            )
        )
    elif not isinstance(network.get("actions"), list) or not network.get("actions"):
        issues.append(
            _issue(
                "network_shape_invalid",
                "error",
                f"{network_id}.actions 必须是非空数组",
                program=program,
                networks=[network_id],
            )
        )
    return issues


def _network_comment_issues(
    network: dict[str, Any],
    program: str,
    network_id: str,
) -> list[dict[str, Any]]:
    raw = network.get("comment")
    if raw is None:
        return []
    first_line = str(raw).strip().splitlines()[0].strip()
    if not first_line:
        return []
    too_long = len(first_line) > 24
    sentence = bool(re.search(r"[，,。；;！!？?]", first_line)) and len(
        first_line
    ) > 16
    if not too_long and not sentence:
        return []
    return [
        _issue(
            "network_comment_not_concise",
            "warning",
            f"{network_id} 的第一行批注有 {len(first_line)} 字，像一句现场说明："
            f"{first_line!r}。网络批注只留动作或功能短标题；触发条件、"
            "点位来源、占位/改写说明和长解释放到 resources.purpose/note、"
            "程序批注或交付说明里",
            program=program,
            networks=[network_id],
        )
    ]


def _factored_condition_issues(
    condition: Any,
    program: str,
    network_id: str,
    *,
    label: str,
) -> list[dict[str, Any]]:
    try:
        suggestion = _suggest_factored_condition(condition)
    except LadError:
        return []
    if suggestion is None:
        return []
    candidate, current_size, suggested_size = suggestion
    return [
        _issue(
            "condition_not_factored",
            "warning",
            f"{network_id}{label}把相同的串联条件重复写进了多个并联项"
            f"（{current_size} 个元件引用可降为 {suggested_size} 个）。"
            "先把公共条件提到 any 外面，再串联其它条件；不要靠编译器"
            "逐行展开同一组触点",
            program=program,
            networks=[network_id],
            extra={"suggested_condition": candidate},
        )
    ]


def _network_style_issues(
    network: dict[str, Any],
    program: str,
    network_id: str,
) -> list[dict[str, Any]]:
    issues = _network_shape_issues(network, program, network_id)
    self_hold_issues = _self_hold_mcode_issues(
        network,
        program,
        network_id,
    )
    issues.extend(self_hold_issues)
    issues.extend(_network_comment_issues(network, program, network_id))
    if self_hold_issues:
        return issues
    if isinstance(network.get("branches"), list):
        issues.extend(
            _factored_condition_issues(
                network.get("prefix"),
                program,
                network_id,
                label="的 prefix ",
            )
        )
        for index, branch in enumerate(network["branches"], start=1):
            if not isinstance(branch, dict):
                continue
            issues.extend(
                _factored_condition_issues(
                    branch.get("condition"),
                    program,
                    network_id,
                    label=f"的第 {index} 支路 ",
                )
            )
    else:
        issues.extend(
            _factored_condition_issues(
                network.get("condition"),
                program,
                network_id,
                label="的条件",
            )
        )
    return issues


def _action_reference_sets(
    action: Any,
) -> tuple[set[str], set[str]]:
    if not isinstance(action, dict):
        return set(), set()
    op = str(action.get("op", "")).upper()
    reads: set[str] = set()
    writes: set[str] = set()

    def add(target: set[str], raw: Any) -> None:
        address = _normalize(raw)
        if address:
            target.add(address)

    if op in COIL_ACTIONS:
        add(writes, action.get("operand"))
    elif op in TIMER_ACTIONS:
        add(writes, action.get("timer"))
        add(reads, action.get("preset"))
    elif op in COUNTER_ACTIONS:
        add(writes, action.get("counter"))
        add(reads, action.get("preset"))
    elif op in DATA_ACTIONS:
        add(reads, action.get("src"))
        add(writes, action.get("dst"))
    elif op == "AXMOVE":
        data = _normalize(action.get("data"))
        if data and data.startswith("R") and "." not in data:
            base = int(data[1:])
            for offset in range(4):
                reads.add(f"R{base + offset}")
    elif op == "AXRUN":
        add(reads, action.get("program"))
    return reads, writes


def _network_reference_sets(network: dict[str, Any]) -> tuple[set[str], set[str]]:
    reads: set[str] = set()
    writes: set[str] = set()
    for condition, actions in _network_segments(network):
        _walk_condition(condition, reads)
        if not isinstance(actions, list):
            continue
        for action in actions:
            action_reads, action_writes = _action_reference_sets(action)
            reads.update(action_reads)
            writes.update(action_writes)
    return reads, writes


def _network_has_gate_or_flow(network: dict[str, Any]) -> bool:
    for condition, actions in _network_segments(network):
        if _condition_has_gate(condition):
            return True
        if isinstance(actions, list) and any(
            isinstance(action, dict)
            and str(action.get("op", "")).upper() in FLOW_ACTIONS
            for action in actions
        ):
            return True
    return False


def _find_unique_out_source(
    networks: list[Any],
    target_index: int,
    source: str,
    usage: dict[str, dict[str, Any]],
) -> tuple[int, dict[str, Any]] | None:
    if usage.get(source, {}).get("writes", 0) != 1:
        return None
    matches: list[tuple[int, dict[str, Any]]] = []
    for index in range(target_index):
        network = networks[index]
        if not isinstance(network, dict) or isinstance(
            network.get("branches"), list
        ):
            continue
        actions = network.get("actions")
        if not isinstance(actions, list):
            continue
        for action in actions:
            if not isinstance(action, dict):
                continue
            if (
                str(action.get("op", "")).upper() == "OUT"
                and _normalize(action.get("operand")) == source
            ):
                matches.append((index, network))
                break
    return matches[0] if len(matches) == 1 else None


def _parallel_timer_mirror_issues(
    networks: list[Any],
    program: str,
    usage: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Report state-out + later timeout-timer mirrors that can be parallel.

    A common native layout writes a state bit in one network and then creates
    ``state -> TIM`` later.  When the state has a single writer, the timer
    depends only on that state, no intervening node observes/mutates the
    moved operands, and the condition fits, the timer belongs in the state
    network's ``actions`` array as a parallel output.
    """

    issues: list[dict[str, Any]] = []
    for target_index, network in enumerate(networks):
        if (
            target_index == 0
            or not isinstance(network, dict)
            or isinstance(network.get("branches"), list)
        ):
            continue
        actions = network.get("actions")
        condition = network.get("condition")
        if (
            not isinstance(actions, list)
            or not actions
            or not all(
                isinstance(action, dict)
                and str(action.get("op", "")).upper() in MIRROR_SAFE_ACTIONS
                for action in actions
            )
            or not any(
                isinstance(action, dict)
                and str(action.get("op", "")).upper() in TIMER_COUNTER_ACTIONS
                for action in actions
            )
        ):
            continue
        if not (
            isinstance(condition, dict)
            and set(condition) <= {"contact", "normally"}
            and str(condition.get("normally", "open")).lower() == "open"
        ):
            continue
        source = _normalize(condition.get("contact"))
        if not source:
            continue
        found = _find_unique_out_source(
            networks,
            target_index,
            source,
            usage,
        )
        if found is None:
            continue
        source_index, source_network = found
        if target_index - source_index == 1:
            continue
        source_condition = source_network.get("condition")
        if (
            _condition_has_gate(source_condition)
            or _condition_has_gate(condition)
            or _has_flow_action(source_network)
            or _has_flow_action(network)
        ):
            continue
        try:
            source_width = _condition_width(source_condition)
        except LadError:
            continue
        action_start = 8
        if source_width > action_start:
            continue

        moved_reads: set[str] = set()
        moved_writes: set[str] = set()
        for action in actions:
            reads, writes = _action_reference_sets(action)
            moved_reads.update(reads)
            moved_writes.update(writes)
        source_reads, source_writes = _network_reference_sets(source_network)
        if (
            moved_reads & source_writes
            or moved_writes & (source_reads | source_writes)
        ):
            continue

        blocked = False
        for intermediate in networks[source_index + 1 : target_index]:
            if not isinstance(intermediate, dict):
                blocked = True
                break
            if _network_has_gate_or_flow(intermediate):
                blocked = True
                break
            intermediate_reads, intermediate_writes = (
                _network_reference_sets(intermediate)
            )
            if moved_writes & (intermediate_reads | intermediate_writes):
                blocked = True
                break
            if moved_reads & intermediate_writes:
                blocked = True
                break
        if blocked:
            continue

        source_id = f"N{source_index + 1:04d}"
        network_id = f"N{target_index + 1:04d}"
        issues.append(
            _issue(
                "parallel_timer_mergeable",
                "warning",
                f"{source_id} 已用同一条件驱动 {source}，{network_id} 又单独"
                f"画了 {source} 触点去驱动计时/计数动作。{source} 只有一个"
                "写入者，中间也没有依赖改写；把该动作并入 "
                f"{source_id} 的 actions，与 {source} 线圈并联输出，"
                "不要为同条件的超时计时器另起镜像 network。只有计时器"
                "确实要阻塞右侧输出时，才把它放进 condition.gate。",
                program=program,
                networks=[source_id, network_id],
            )
        )
    return issues


def _redundant_mirror_issues(
    networks: list[Any],
    program: str,
    usage: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    previous: (
        tuple[str, str, Any, list[Any]]
        | None
    ) = None
    for index, network in enumerate(networks, start=1):
        if not isinstance(network, dict):
            previous = None
            continue
        network_id = f"N{index:04d}"
        if "branches" in network or not isinstance(network.get("actions"), list):
            previous = None
            continue
        actions = network.get("actions")
        condition = network.get("condition")
        previous_out: tuple[str, str, Any, list[Any]] | None = None
        if isinstance(actions, list):
            for action in actions:
                if not isinstance(action, dict):
                    continue
                if str(action.get("op", "")).upper() != "OUT":
                    continue
                address = _normalize(action.get("operand"))
                if address:
                    previous_out = (
                        network_id,
                        address,
                        condition,
                        actions,
                    )
                    break

        if (
            previous is not None
            and isinstance(condition, dict)
            and set(condition) <= {"contact", "normally"}
            and str(condition.get("normally", "open")).lower() == "open"
        ):
            mirror = _normalize(condition.get("contact"))
            previous_id, source, previous_condition, previous_actions = previous
            current_actions = actions
            safe_actions = all(
                isinstance(action, dict)
                and str(action.get("op", "")).upper() in MIRROR_SAFE_ACTIONS
                for action in current_actions
            )
            only_writer = (
                bool(mirror)
                and usage.get(mirror, {}).get("writes", 0) == 1
            )
            no_gates = (
                not _condition_has_gate(condition)
                and not _condition_has_gate(previous_condition)
            )
            no_flow = (
                not _has_flow_action({"actions": previous_actions})
                and not _has_flow_action({"actions": current_actions})
            )
            widths = {
                _action_width(action)
                for action in list(previous_actions) + list(current_actions)
            }
            action_start = 8 if 2 in widths else 9
            try:
                previous_width = _condition_width(
                    previous_condition
                )
            except LadError:
                previous_width = 99
            if (
                mirror == source
                and safe_actions
                and only_writer
                and no_gates
                and no_flow
                and previous_width <= action_start
            ):
                issues.append(
                    _issue(
                        "redundant_mirror_network",
                        "warning",
                        f"{previous_id} 已用普通线圈 OUT 驱动 {source}，"
                        f"{network_id} 又把 {source} 的常开触点单独作为条件去"
                        "驱动输出。若中间没有流程分支或外部改写，"
                        f"把 {network_id} 的全部 actions 并入 {previous_id}，"
                        "直接共用上一行的条件；不要只为搬运一个普通线圈"
                        "再画一层镜像 network",
                        program=program,
                        networks=[previous_id, network_id],
                    )
                )

        previous = (
            (
                previous_out[0],
                previous_out[1],
                previous_out[2],
                previous_out[3],
            )
            if previous_out is not None
            else None
        )
    return issues


def _shared_prefix_split_issues(
    networks: list[Any],
    program: str,
) -> list[dict[str, Any]]:
    """Suggest prefix/branches when adjacent conjunctions share conditions."""

    issues: list[dict[str, Any]] = []
    previous: tuple[str, Any, list[Any]] | None = None
    for index, network in enumerate(networks, start=1):
        if not isinstance(network, dict) or "branches" in network:
            previous = None
            continue
        actions = network.get("actions")
        condition = network.get("condition")
        if not isinstance(actions, list):
            previous = None
            continue
        network_id = f"N{index:04d}"
        if previous is not None:
            previous_id, previous_condition, previous_actions = previous
            if (
                previous_actions != actions
                and not _condition_has_gate(previous_condition)
                and not _condition_has_gate(condition)
            ):
                try:
                    left = condition_signature(previous_condition)
                    right = condition_signature(condition)
                except LadError:
                    left = right = frozenset()
                if len(left) == 1 and len(right) == 1:
                    left_term = next(iter(left))
                    right_term = next(iter(right))
                    common = left_term & right_term
                    if (
                        common
                        and left_term - common
                        and right_term - common
                    ):
                        issues.append(
                            _issue(
                                "shared_prefix_split_network",
                                "info",
                                f"{previous_id} 与 {network_id} 动作不同，"
                                f"但条件有 {len(common)} 个完全相同的串联项。"
                                "如果两条都紧邻且执行顺序没有间隔，可改成一条 "
                                "prefix/branches 网络：prefix 只画一次，"
                                "两个 branches 分别保留各自条件和动作",
                                program=program,
                                networks=[previous_id, network_id],
                            )
                        )
        previous = (network_id, condition, actions)
    return issues


def _readability_issues(
    networks: list[Any],
    program: str,
    usage: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index, network in enumerate(networks, start=1):
        if isinstance(network, dict):
            issues.extend(
                _network_style_issues(
                    network,
                    program,
                    f"N{index:04d}",
                )
            )
    issues.extend(_redundant_mirror_issues(networks, program, usage))
    issues.extend(_parallel_timer_mirror_issues(networks, program, usage))
    issues.extend(_shared_prefix_split_issues(networks, program))
    return issues


def _collect_networks(
    networks: Any,
    program: str,
    usage: dict[str, dict[str, Any]],
) -> None:
    if not isinstance(networks, list):
        return
    for index, network in enumerate(networks, start=1):
        if not isinstance(network, dict):
            continue
        network_id = f"N{index:04d}"
        branches = network.get("branches")
        if isinstance(branches, list):
            _collect_condition_usage(
                network.get("prefix"),
                usage,
                program=program,
                network=network_id,
            )
            for branch in branches:
                if not isinstance(branch, dict):
                    continue
                _collect_condition_usage(
                    branch.get("condition"),
                    usage,
                    program=program,
                    network=network_id,
                )
                actions = branch.get("actions")
                if not isinstance(actions, list):
                    continue
                for action in actions:
                    if not isinstance(action, dict):
                        continue
                    _touch_action(
                        usage,
                        action,
                        program=program,
                        network=network_id,
                    )
            continue
        _collect_condition_usage(
            network.get("condition"),
            usage,
            program=program,
            network=network_id,
        )
        for action in _network_actions(network):
            if not isinstance(action, dict):
                continue
            _touch_action(
                usage,
                action,
                program=program,
                network=network_id,
            )


def _program_title_issues(programs: list[Any]) -> list[dict[str, Any]]:
    """Check subprogram labels and the first line of their program comment.

    MLCEdit shows the LAB name in parentheses and the leading ct=3 comment as
    the tree title.  A title like ``【刀库】-伺服刀库`` stays readable; a full
    sentence pushes every sibling out of view and belongs in the note lines.
    """

    issues: list[dict[str, Any]] = []
    for index, program in enumerate(programs):
        if index == 0 or not isinstance(program, dict):
            continue
        name = str(program.get("name") or "").strip()
        if not PROGRAM_NAME_RE.fullmatch(name):
            issues.append(
                _issue(
                    "program_name_invalid",
                    "error",
                    f"子程序名 {name or '<空>'} 非法；LAB 名只能是 1~6 位 "
                    "ASCII 字母/数字（如 1、MAG1）。中文和短标题写到 "
                    "comment 第一行，不要塞进 LAB 名",
                    program=name or None,
                    networks=[],
                )
            )

        raw = program.get("comment")
        text = str(raw).strip() if raw is not None else ""
        title = text.splitlines()[0].strip() if text else ""
        if not title:
            issues.append(
                _issue(
                    "program_title_missing",
                    "warning",
                    "子程序没有 comment 标题；MLCEdit 程序树会只显示 LAB 名。"
                    "第一行写【分类】-短主题，例如【刀库】-伺服刀库",
                    program=name or None,
                    networks=[],
                )
            )
            continue
        if len(title) > PROGRAM_TITLE_MAX_CHARS:
            issues.append(
                _issue(
                    "program_title_too_long",
                    "warning",
                    f"子程序标题 {title!r} 有 {len(title)} 个字，超过 "
                    f"{PROGRAM_TITLE_MAX_CHARS} 字；程序树只显示第一行。"
                    "把职责、触发条件、互锁和参数清单移到批注后续行或"
                    "程序体头部",
                    program=name or None,
                    networks=[],
                )
            )
        numbered = bool(PROGRAM_TITLE_NUMBER_RE.match(title)) or bool(
            PROGRAM_TITLE_TRAILING_NUMBER_RE.search(title)
        )
        if numbered:
            issues.append(
                _issue(
                    "program_title_numbered",
                    "warning",
                    f"子程序标题 {title!r} 开头或结尾自带编号；LadEditor 已在"
                    "标题后显示 (LAB 名)，编号会重复。删除 (1)、(9) 之类的序号",
                    program=name or None,
                    networks=[],
                )
            )
        if PROGRAM_TITLE_SENTENCE_RE.search(title):
            issues.append(
                _issue(
                    "program_title_sentence",
                    "warning",
                    f"子程序标题 {title!r} 含逗号、句号、分号、问号或顿号，"
                    "像一句说明而不是树上的短标签；改成名词短语，把整句"
                    "移到批注",
                    program=name or None,
                    networks=[],
                )
            )
        if not PROGRAM_TITLE_CATEGORY_RE.match(title):
            issues.append(
                _issue(
                    "program_title_without_category",
                    "warning",
                    f"子程序标题 {title!r} 没有【分类】-前缀；建议用"
                    "【外部端子】【面板功能】【系统功能】【刀库】【报警】"
                    "【M码】等分类，方便在程序树里成组查找",
                    program=name or None,
                    networks=[],
                )
            )
    return issues


def plan_usage(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Collect every address a plan touches, with its read/write role."""

    usage: dict[str, dict[str, Any]] = {}
    programs = plan.get("programs")
    if not isinstance(programs, list):
        return usage
    for program in programs:
        if not isinstance(program, dict):
            continue
        name = str(program.get("name") or "?")
        _collect_networks(program.get("networks"), name, usage)
    return usage


def change_usage(change: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Collect addresses introduced by a ``syntec-lad-change/v1`` document."""

    usage: dict[str, dict[str, Any]] = {}
    operations = change.get("operations")
    if not isinstance(operations, list):
        return usage
    for index, operation in enumerate(operations, start=1):
        if not isinstance(operation, dict):
            continue
        _collect_networks(operation.get("networks"), f"OP{index}", usage)
    return usage


def _axis_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate axis operands before generation.

    The controller decides whether an axis exists, but these checks catch
    malformed plans and values that the byte format can hold but the interface
    cannot mean (program 0, a truncated AXMOVE data block, or a second AXSTOP
    operand that would be silently ignored).
    """

    issues: list[dict[str, Any]] = []
    groups: list[tuple[str, Any]] = []
    programs = container.get("programs")
    if isinstance(programs, list):
        for program in programs:
            if isinstance(program, dict):
                groups.append(
                    (str(program.get("name") or "?"), program.get("networks"))
                )
    operations = container.get("operations")
    if isinstance(operations, list):
        for index, operation in enumerate(operations, start=1):
            if isinstance(operation, dict):
                groups.append((f"OP{index}", operation.get("networks")))

    for program, networks in groups:
        if not isinstance(networks, list):
            continue
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            network_id = f"N{index:04d}"
            for action in _network_actions(network):
                if not isinstance(action, dict):
                    continue
                op = str(action.get("op") or "").upper()
                if op not in AXIS_ACTIONS:
                    continue
                if not AXIS_GENERATION:
                    issues.append(
                        _issue(
                            "axis_not_supported",
                            "error",
                            f"{op} 在正式版被硬性禁止：正式版不生成、也不校验 "
                            "PLC 轴动作。轴运动可能导致撞机、设备损坏或人身伤害；"
                            "严禁绕过门禁、手改 .lad 或手工拼装轴记录。请停止写入，"
                            "本版不生成 PLC 轴动作。",
                            program=program,
                            networks=[network_id],
                        )
                    )
                    continue
                axis_text = str(action.get("axis") or "").strip().upper()
                match = AXIS_TOKEN_RE.fullmatch(axis_text)
                axis_number = int(match.group(1)) if match else 0
                if not match or not 1 <= axis_number <= 65535:
                    issues.append(
                        _issue(
                            "axis_invalid",
                            "error",
                            f"{op} 的 axis={action.get('axis')!r} 非法；"
                            "必须写成 AX1..AX65535，且轴号不能为 0",
                            program=program,
                            networks=[network_id],
                        )
                    )
                if op == "AXSTOP":
                    extra = [
                        key
                        for key in ("program", "data", "operand", "src", "dst")
                        if key in action
                    ]
                    if extra:
                        issues.append(
                            _issue(
                                "axis_stop_extra_operand",
                                "error",
                                "AXSTOP 只使用轴号；第二个操作数不会被控制器读取。"
                                f"删除 {', '.join(extra)}",
                                program=program,
                                networks=[network_id],
                            )
                        )
                elif op == "AXMOVE":
                    data_text = str(action.get("data") or "").strip().upper()
                    data_match = AXIS_MOVE_DATA_RE.fullmatch(data_text)
                    if not data_match:
                        issues.append(
                            _issue(
                                "axis_move_data_invalid",
                                "error",
                                f"AXMOVE 的 data={action.get('data')!r} 必须是"
                                "直接寄存器 R0000；不接受 #常数 或 R@R 间接",
                                program=program,
                                networks=[network_id],
                            )
                        )
                    elif int(data_match.group(1)) > 65532:
                        issues.append(
                            _issue(
                                "axis_move_data_invalid",
                                "error",
                                f"AXMOVE 的 data={data_text} 需要连续 4 个寄存器，"
                                "基址最大只能是 R65532",
                                program=program,
                                networks=[network_id],
                            )
                        )
                elif op == "AXRUN":
                    raw = str(action.get("program") or "").strip()
                    if raw.startswith("#"):
                        try:
                            number = int(raw[1:])
                        except ValueError:
                            number = 0
                        if not 1 <= number <= 9999:
                            issues.append(
                                _issue(
                                    "axis_program_invalid",
                                    "error",
                                    f"AXRUN 的 program={raw!r} 必须是 #1..#9999"
                                    "（对应 O0001~O9999）",
                                    program=program,
                                    networks=[network_id],
                                )
                            )
                    elif not re.fullmatch(r"R\d{1,5}", raw.upper()):
                        issues.append(
                            _issue(
                                "axis_program_invalid",
                                "error",
                                f"AXRUN 的 program={raw!r} 必须是 #1..#9999 "
                                "或直接寄存器 R0000",
                                program=program,
                                networks=[network_id],
                            )
                        )
    return issues


def _network_groups(
    container: dict[str, Any],
) -> list[tuple[str, list[Any]]]:
    groups: list[tuple[str, list[Any]]] = []
    programs = container.get("programs")
    if isinstance(programs, list):
        for program in programs:
            if isinstance(program, dict):
                groups.append(
                    (str(program.get("name") or "?"), program.get("networks"))
                )
    operations = container.get("operations")
    if isinstance(operations, list):
        for index, operation in enumerate(operations, start=1):
            if isinstance(operation, dict):
                groups.append(
                    (f"OP{index}", operation.get("networks"))
                )
    return groups


def _axis_actions(
    container: dict[str, Any],
) -> list[tuple[str, str, dict[str, Any], int, Any]]:
    actions: list[tuple[str, str, dict[str, Any], int, Any]] = []
    for program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            for condition, raw_actions in _network_segments(network):
                if not isinstance(raw_actions, list):
                    continue
                for action in raw_actions:
                    if not isinstance(action, dict):
                        continue
                    op = str(action.get("op") or "").upper()
                    if op not in AXIS_ACTIONS:
                        continue
                    match = AXIS_TOKEN_RE.fullmatch(
                        str(action.get("axis") or "").strip().upper()
                    )
                    axis_number = int(match.group(1)) if match else 0
                    actions.append(
                        (
                            program,
                            f"N{index:04d}",
                            action,
                            axis_number,
                            condition,
                        )
                    )
    return actions


def _axis_usage_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Catch axis plans that omit the scan-level and safety scaffolding."""

    if not AXIS_GENERATION:
        return []

    issues: list[dict[str, Any]] = []
    actions = _axis_actions(container)
    move_actions = [
        item for item in actions if item[2].get("op", "").upper() in {"AXMOVE", "AXRUN"}
    ]
    has_stop = any(item[2].get("op", "").upper() == "AXSTOP" for item in actions)

    resources = container.get("resources")
    declared = {
        _normalize(item.get("addr"))
        for item in resources
        if isinstance(item, dict)
    } if isinstance(resources, list) else None

    for program, network_id, action, _axis_number, condition in actions:
        op = str(action.get("op") or "").upper()
        if condition is None or (
            isinstance(condition, dict) and condition.get("always") is True
        ):
            issues.append(
                _issue(
                    "axis_trigger_unconditional",
                    "warning",
                    f"{op} 没有明确触发条件；AX 元件的 EN 是电平，每个扫描周期"
                    "都会重新发一次命令。用单扫描脉冲或状态机的准备步触发，"
                    "不要无条件常通",
                    program=program,
                    networks=[network_id],
                )
            )

        if op == "AXMOVE":
            data_text = str(action.get("data") or "").strip().upper()
            match = re.fullmatch(r"R(\d{1,5})", data_text)
            if declared is not None and match:
                base = int(match.group(1))
                missing = [
                    f"R{base + offset}"
                    for offset in range(4)
                    if f"R{base + offset}" not in declared
                ]
                if missing:
                    issues.append(
                        _issue(
                            "axis_move_data_unregistered",
                            "warning",
                            f"AXMOVE 的 DATA={data_text} 需要连续 4 个寄存器 "
                            f"{data_text}~R{base + 3}，但 resources 没有登记 "
                            f"{', '.join(missing)}；目标/速度/模式/保留必须"
                            "逐个说明来源",
                            program=program,
                            networks=[network_id],
                        )
                    )

    if move_actions and not has_stop:
        programs = sorted({item[0] for item in move_actions})
        issues.append(
            _issue(
                "axis_stop_missing",
                "warning",
                "plan 里有 AXMOVE/AXRUN，但没有 AXSTOP。PLC 轴移动必须能在"
                "故障、急停和复位时停轴，并清除状态机；不能只靠断 EN",
                program=",".join(programs),
                networks=sorted({item[1] for item in move_actions}),
            )
        )

    issues.extend(_axis_unit_issues(container))
    issues.extend(_axis_stop_reset_issues(container))
    issues.extend(_axis_move_data_order_issues(container))
    return issues


def _register_index(value: Any) -> int | None:
    match = re.fullmatch(r"R(\d{1,5})", _normalize(value))
    if not match:
        return None
    return int(match.group(1))


def _const_int(value: Any) -> int | None:
    match = CONST_INT_RE.fullmatch(str(value or "").strip())
    if not match:
        return None
    return int(match.group(1))


def _axis_unit_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Require a reviewed Pr17/BLU declaration for every AX MOVE plan."""

    if not AXIS_GENERATION:
        return []
    if not any(
        str(action.get("op") or "").upper() == "AXMOVE"
        for _program, _network, action, _axis, _condition in _axis_actions(container)
    ):
        return []

    machine = container.get("machine")
    pr17 = machine.get("pr17") if isinstance(machine, dict) else None
    if pr17 in {1, 2, 3}:
        return []

    return [
        _issue(
            "axis_unit_undeclared",
            "warning",
            "plan 含 AXMOVE，但没有在顶层 machine.pr17 声明控制精度。"
            "DATA+0 的单位是 BLU，不是 mm；Pr17=1/2/3 时 1 BLU 分别是 "
            "0.01/0.001/0.0001 mm。生成前必须确认 Pr17、画面点位寄存器的"
            "实际单位（mm 或 BLU）和换算链，不能填默认值",
            program=None,
            networks=[],
        )
    ]


def _axis_stop_reset_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Reset may interrupt PLC-axis motion, so a reset stop must be explicit."""

    if not AXIS_GENERATION:
        return []

    issues: list[dict[str, Any]] = []
    for program, network_id, action, _axis_number, condition in _axis_actions(container):
        if str(action.get("op") or "").upper() != "AXSTOP":
            continue
        found: set[str] = set()
        _walk_condition(condition, found)
        if "C37" not in found:
            continue
        issues.append(
            _issue(
                "axis_stop_reset",
                "warning",
                "AXSTOP 的触发条件包含 C037（复位）。官方说明复位会中断"
                "执行中的 PLC 轴动作；如果流程规定换刀/上下料中复位无效，"
                "应把复位从停轴条件移除，并在流程中挡住复位。若复位确实"
                "需要停轴，必须同时定义停稳后的恢复路径",
                program=program,
                networks=[network_id],
            )
        )
    return issues


def _axis_move_data_order_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """MoveAx must sit after the rungs that write its DATA block."""

    if not AXIS_GENERATION:
        return []

    issues: list[dict[str, Any]] = []
    programs = container.get("programs")
    if not isinstance(programs, list):
        return issues

    for program in programs:
        if not isinstance(program, dict):
            continue
        name = str(program.get("name") or "MAIN")
        networks = program.get("networks")
        if not isinstance(networks, list):
            continue

        written: dict[int, str | None] = {}
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            network_id = f"N{index:04d}"
            for action in _network_actions(network):
                if not isinstance(action, dict):
                    continue
                op = str(action.get("op") or "").upper()
                if op in DATA_ACTIONS:
                    dst = _register_index(action.get("dst"))
                    if dst is not None:
                        written[dst] = (
                            str(action.get("src") or "").strip()
                            if op == "MOV"
                            else None
                        )
                    continue
                if op != "AXMOVE":
                    continue

                base = _register_index(action.get("data"))
                if base is None:
                    continue
                missing = [
                    f"R{base + offset}"
                    for offset in range(4)
                    if base + offset not in written
                ]
                if not missing:
                    mode = _const_int(written.get(base + 2))
                    if mode is not None and mode not in {0, 1}:
                        issues.append(
                            _issue(
                                "axis_move_mode_invalid",
                                "warning",
                                f"AXMOVE DATA={action.get('data')} 的 "
                                f"R{base + 2}（模式）由 MOV 写成 #{mode}；"
                                "官方定义为 0=增量、1=绝对。确认是写错还是"
                                "由寄存器运行时赋值",
                                program=name,
                                networks=[network_id],
                            )
                        )
                    reserved = _const_int(written.get(base + 3))
                    if reserved is not None and reserved != 0:
                        issues.append(
                            _issue(
                                "axis_move_reserved_nonzero",
                                "warning",
                                f"AXMOVE DATA={action.get('data')} 的 "
                                f"R{base + 3} 是保留寄存器，但 MOV 写成 "
                                f"#{reserved}；官方要求保留、目前无功能，"
                                "不要复用它表达模式或标志",
                                program=name,
                                networks=[network_id],
                            )
                        )
                    continue
                issues.append(
                    _issue(
                        "axis_move_data_order",
                        "warning",
                        f"AXMOVE 的 DATA={action.get('data')}：在本 program 的 "
                        f"MoveAx 之前没有找到写 {', '.join(missing)} 的支路。"
                        "官方要求 MoveAx 必须排在设定内容之后，否则会用到旧值；"
                        "若 DATA 由子程序、宏或上位机写入，请人工确认扫描顺序",
                        program=name,
                        networks=[network_id],
                    )
                )
    return issues


def _walk_m_compare(condition: Any, found: set[int]) -> None:
    if not isinstance(condition, dict):
        return
    compare = condition.get("compare")
    if isinstance(compare, dict):
        relation = str(compare.get("relation") or "=").strip()
        if relation in {"=", "==", "EQ"}:
            left = _normalize(compare.get("value"))
            right = str(compare.get("other") or "").strip()
            if left == "R1" and right.startswith("#"):
                try:
                    found.add(int(right[1:]))
                except ValueError:
                    pass
            right_addr = _normalize(compare.get("other"))
            left_text = str(compare.get("value") or "").strip()
            if right_addr == "R1" and left_text.startswith("#"):
                try:
                    found.add(int(left_text[1:]))
                except ValueError:
                    pass
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                _walk_m_compare(child, found)


def _mcode_decode_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Every R1 M-code compare must be gated by S029 in the same network."""

    issues: list[dict[str, Any]] = []
    for program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            for condition, _actions in _network_segments(network):
                codes: set[int] = set()
                _walk_m_compare(condition, codes)
                if not codes:
                    continue
                found: set[str] = set()
                _walk_condition(condition, found)
                if "S29" in found:
                    continue
                formatted = ", ".join(f"M{code:02d}" for code in sorted(codes))
                issues.append(
                    _issue(
                        "mcode_decode_without_s029",
                        "error",
                        f"网络解码 {formatted} 时没有串 S029（M 码读取旗标）。"
                        "R1 只在 S029 有效时代表当前 M 码；只比较 R1 会在"
                        "其他 M 码或旧值上误动作。画面上确认是否另有一层"
                        "总允许，否则把 S029 串进解码条件",
                        program=program,
                        networks=[f"N{index:04d}"],
                    )
                )
    return issues


def _condition_is_unconditional(condition: Any) -> bool:
    if condition is None:
        return True
    return isinstance(condition, dict) and condition.get("always") is True


def _positive_a_contacts(condition: Any) -> set[str]:
    contacts: set[str] = set()
    if not isinstance(condition, dict):
        return contacts
    contact = condition.get("contact")
    if contact is not None:
        address = _normalize(contact)
        if (
            address.startswith("A")
            and str(condition.get("normally") or "open").lower() != "closed"
        ):
            contacts.add(address)
        return contacts
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                contacts.update(_positive_a_contacts(child))
    return contacts


def _negative_a_contacts(condition: Any) -> set[str]:
    contacts: set[str] = set()
    if not isinstance(condition, dict):
        return contacts
    contact = condition.get("contact")
    if contact is not None:
        address = _normalize(contact)
        if (
            address.startswith("A")
            and str(condition.get("normally") or "open").lower() == "closed"
        ):
            contacts.add(address)
        return contacts
    for key in ("all", "any"):
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                contacts.update(_negative_a_contacts(child))
    return contacts


def _mcode_decode_state_bits(container: dict[str, Any]) -> set[str]:
    """A bits written directly by an S029 + R1 decode network."""

    bits: set[str] = set()
    for _program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for network in networks:
            if not isinstance(network, dict):
                continue
            for condition, actions in _network_segments(network):
                codes: set[int] = set()
                _walk_m_compare(condition, codes)
                if not codes:
                    continue
                contacts: set[str] = set()
                _walk_condition(condition, contacts)
                if "S29" not in contacts or not isinstance(actions, list):
                    continue
                for action in actions:
                    if not isinstance(action, dict):
                        continue
                    if str(action.get("op") or "").upper() not in COIL_ACTIONS:
                        continue
                    operand = _normalize(action.get("operand"))
                    if operand.startswith("A"):
                        bits.add(operand)
    return bits


def _condition_is_exact_contact(condition: Any, address: str) -> bool:
    if not isinstance(condition, dict):
        return False
    permitted = {"contact", "normally"}
    if set(condition) - permitted:
        return False
    return (
        _normalize(condition.get("contact")) == address
        and str(condition.get("normally") or "open").lower() != "closed"
    )


def _mcode_fixed_framework_issues(
    container: dict[str, Any],
    m_codes: set[int],
) -> list[dict[str, Any]]:
    """Require the project's fixed A000/A050/A051/A070 MST scaffold."""

    if not m_codes:
        return []

    a000_pls = False
    writes: dict[str, list[Any]] = {
        "A50": [],
        "A51": [],
        "A70": [],
        "C38": [],
    }
    first_network: str | None = None

    for program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            network_id = f"N{index:04d}"
            for condition, actions in _network_segments(network):
                if not isinstance(actions, list):
                    continue
                for action in actions:
                    if not isinstance(action, dict):
                        continue
                    op = str(action.get("op") or "").upper()
                    operand = _normalize(action.get("operand"))
                    if (
                        operand == "A0"
                        and op == "PLS"
                        and _condition_is_unconditional(condition)
                    ):
                        a000_pls = True
                        if first_network is None:
                            first_network = network_id
                    if operand in writes and op in {"OUT", "OUTI"}:
                        writes[operand].append(condition)

    missing: list[str] = []
    if not a000_pls:
        missing.append("A000 不是开机 PLS")
    for address in ("A50", "A51", "A70"):
        if not writes[address]:
            missing.append(f"没有用 OUT 写 A{address[1:].zfill(3)}")

    a050_conditions = writes["A50"]
    a050_positive_a = {
        address
        for condition in a050_conditions
        for address in _positive_a_contacts(condition)
    }
    a050_negative_a = {
        address
        for condition in a050_conditions
        for address in _negative_a_contacts(condition)
    }
    a050_contacts = {
        address
        for condition in a050_conditions
        for address in _walk_condition_contacts(condition)
    }
    if "A0" not in a050_positive_a:
        missing.append("A050 缺少 A000 开机支路")
    if "A50" not in a050_positive_a:
        missing.append("A050 缺少 A050&!A051 就绪自保持支路")
    if "A51" not in a050_positive_a or "A51" not in a050_negative_a:
        missing.append("A050 未同时包含 A051 完成退出支路和 ¬A051 就绪自保持支路")
    if "A70" not in a050_positive_a:
        missing.append("A050 退出支路未串 A070 非等待通路")
    if not {"C36", "C37", "S32"}.issubset(a050_contacts):
        missing.append("A050 退出支路缺少 C036/C037/S032 急停或复位路径")

    a051_conditions = writes["A51"]
    a051_positive_a = {
        address
        for condition in a051_conditions
        for address in _positive_a_contacts(condition)
    }
    a051_negative_a = {
        address
        for condition in a051_conditions
        for address in _negative_a_contacts(condition)
    }
    s029_positive = any(
        "S29" in {
            address
            for address in _walk_condition_contacts(condition)
        }
        for condition in a051_conditions
    )
    if (
        "A50" not in a051_positive_a
        or "A51" not in a051_positive_a
        or "A50" not in a051_negative_a
        or not s029_positive
    ):
        missing.append("A051 未按 (A050&S029) 置位、A051&¬A050 自保持的固定结构编写")

    if not any(
        _condition_is_exact_contact(condition, "A50")
        for condition in writes["C38"]
    ):
        missing.append("C038 不是只由 A050 直接驱动")

    if not missing:
        return []
    return [
        _issue(
            "mcode_fixed_framework_missing",
            "error",
            "新 M 码程序必须使用固定 MST 大框架 A000/A050/A051/A070："
            + "；".join(missing)
            + "。不要用其他等价状态机、直接条件或常 ON 代替",
            program=None,
            networks=[first_network] if first_network else [],
        )
    ]


def _walk_condition_contacts(condition: Any) -> set[str]:
    contacts: set[str] = set()
    _walk_condition(condition, contacts)
    return contacts


def _mcode_c38_state_issues(container: dict[str, Any]) -> list[dict[str, Any]]:
    """Require M-code plans to use a state-controlled C038, not a constant ON."""

    issues: list[dict[str, Any]] = []
    m_codes: set[int] = set()
    c38_writes: list[tuple[str | None, str, Any]] = []
    decode_bits = _mcode_decode_state_bits(container)

    for program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            network_id = f"N{index:04d}"
            for condition, actions in _network_segments(network):
                _walk_m_compare(condition, m_codes)
                if not isinstance(actions, list):
                    continue
                for action in actions:
                    if not isinstance(action, dict):
                        continue
                    op = str(action.get("op") or "").upper()
                    if op not in COIL_ACTIONS:
                        continue
                    operand = _normalize(action.get("operand"))
                    if operand == "C38":
                        c38_writes.append((program, network_id, condition))

    if not m_codes:
        return issues

    if not c38_writes:
        issues.append(
            _issue(
                "mcode_state_machine_missing",
                "error",
                "完整计划包含 S029/R1 M 码译码，却没有 C038 状态输出。必须写"
                "MST 就绪/执行状态，并由就绪状态驱动 C038；非等待型可以保持"
                "C038 ON，但不能省略完成握手",
                program=None,
                networks=[],
            )
        )
        return issues

    stateful_c38 = False
    for program, network_id, condition in c38_writes:
        if _condition_is_unconditional(condition):
            issues.append(
                _issue(
                    "mcode_c38_forced_on",
                    "error",
                    "C038 由无条件/always 网络强制 ON，绕过了 M 码状态机。"
                    "等待型 M 码执行期间必须让 C038 OFF，并在真实完成条件满足后"
                    "由就绪状态恢复 ON",
                    program=program,
                    networks=[network_id],
                )
            )
            continue
        contacts: set[str] = set()
        _walk_condition(condition, contacts)
        if any(address.startswith("A") for address in contacts):
            stateful_c38 = True
        decode_enables = _positive_a_contacts(condition) & decode_bits
        if decode_enables:
            issues.append(
                _issue(
                    "mcode_c38_driven_by_decode",
                    "error",
                    f"C038 由 M 码译码请求位 {', '.join(sorted(decode_enables))} "
                    "直接导通。译码位表示当前 M 码已请求/待完成，不能作为"
                    " MST 就绪条件；等待型 M 码执行期间必须使 C038 OFF，"
                    "改由独立就绪状态驱动 C038",
                    program=program,
                    networks=[network_id],
                )
            )

    if not stateful_c38:
        issues.append(
            _issue(
                "mcode_state_machine_missing",
                "error",
                "C038 有写入，但没有任何网络用 A 状态位决定是否放行。"
                "C038 必须由 MST 就绪/完成状态驱动，不能用 S029 或常 ON 直接"
                "冒充整段握手",
                program=None,
                networks=[network_id for _program, network_id, _condition in c38_writes],
            )
        )
    return issues


def _mcode_issues(
    container: dict[str, Any],
    usage: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    issues = _mcode_decode_issues(container)
    issues.extend(_mcode_c38_state_issues(container))
    m_codes: set[int] = set()
    for _program, networks in _network_groups(container):
        if not isinstance(networks, list):
            continue
        for network in networks:
            if isinstance(network, dict):
                for condition, _actions in _network_segments(network):
                    _walk_m_compare(condition, m_codes)
    issues.extend(_mcode_fixed_framework_issues(container, m_codes))
    if not m_codes:
        return issues
    if usage.get("C38", {}).get("writes", 0) > 0:
        return issues
    codes = ", ".join(f"M{code:02d}" for code in sorted(m_codes))
    issues.append(
        _issue(
            "mcode_wait_without_c38",
            "error",
            f"plan 解码了 M 码 {codes}，但没有任何 C38 写入。M 码是否等待"
            "动作完成必须按本机规格决定，不能按 M 号猜；无论等待还是非等待，"
            "固定 MST 框架都需要 A050/A051 和 C038=A050，否则 CNC 无法按"
            "固定时序完成当前单节。",
            program=None,
            networks=[],
        )
    )
    return issues


def lint_change(
    change: dict[str, Any],
    *,
    source_path: str | Path | None = None,
) -> dict[str, Any]:
    """Axis, resource, and readability checks for a change document."""

    usage = change_usage(change)
    issues = _axis_issues(change) + _resource_issues(
        change,
        usage,
        require_declaration=False,
    )
    operations = change.get("operations")
    if isinstance(operations, list):
        for index, operation in enumerate(operations, start=1):
            if not isinstance(operation, dict):
                continue
            networks = operation.get("networks")
            if isinstance(networks, list):
                issues.extend(
                    _readability_issues(networks, f"OP{index}", usage)
                )
                issues.extend(
                    _same_action_split_issues(networks, f"OP{index}")
                )
    counts = {"error": 0, "warning": 0, "info": 0}
    for item in issues:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    return {
        "schema": PLAN_LINT_SCHEMA,
        "source": {
            "path": str(source_path) if source_path is not None else None,
            "kind": "change",
            "operations": len(operations) if isinstance(operations, list) else 0,
        },
        "summary": counts,
        "ok": counts["error"] == 0,
        "issues": issues,
    }


def _resource_required(address: str) -> bool:
    match = REG_TOKEN_RE.fullmatch(address)
    if match:
        index = int(match.group(1))
        if index <= 255:
            return True
        zone = register_zone(index)
        return bool(zone and zone.get("owner") == "user_conditional")
    match = ADDR_TOKEN_RE.fullmatch(address)
    if not match:
        return False
    return match.group(1) in RESOURCE_REQUIRED_FAMILIES


def _readonly_reason(address: str) -> str | None:
    match = REG_TOKEN_RE.fullmatch(address)
    if match:
        index = int(match.group(1))
        if 81 <= index <= 100:
            return "R81~R100 由系统参数 3401~3420 单向写入，阶梯程序只读"
        if 8000 <= index <= 8255:
            return "R8000~R8255 宏程序可读写，阶梯程序只读"
        return None
    match = ADDR_TOKEN_RE.fullmatch(address)
    if match and match.group(1) in {"I", "S"}:
        return f"{match.group(1)} 区在阶梯程序里只读"
    return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
    return None


def _conditional_note_ok(index: int, note: str) -> bool:
    zone = register_zone(index)
    if zone is None or zone.get("owner") != "user_conditional":
        return True
    zone_id = str(zone.get("id") or "")
    if zone_id == "R2050-R2090":
        return "3810" in note
    if zone_id == "R2100-R3100":
        return "3228" in note
    if zone_id == "R1024-R1032":
        return any(
            word in note
            for word in ("车床", "铣床", "分中", "对刀", "lathe", "mill")
        )
    return True


def _resource_issues(
    plan: dict[str, Any],
    usage: dict[str, dict[str, Any]],
    *,
    require_declaration: bool = True,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    resources = plan.get("resources")
    has_resources = resources is not None
    if has_resources and not isinstance(resources, list):
        return [
            _issue(
                "resources_invalid",
                "error",
                "plan.resources 必须是数组",
                program=None,
                networks=[],
            )
        ]

    declared: dict[str, dict[str, Any]] = {}
    resource_items = resources if isinstance(resources, list) else []
    for position, item in enumerate(resource_items, start=1):
        if not isinstance(item, dict):
            issues.append(
                _issue(
                    "resources_invalid",
                    "error",
                    f"resources[{position}] 不是对象",
                    program=None,
                    networks=[],
                )
            )
            continue
        address = _normalize(item.get("addr"))
        if not address:
            issues.append(
                _issue(
                    "resources_invalid",
                    "error",
                    f"resources[{position}] 的 addr 缺失或格式非法：{item.get('addr')!r}",
                    program=None,
                    networks=[],
                )
            )
            continue
        source = str(item.get("source") or "").strip()
        if source not in RESOURCE_SOURCES:
            issues.append(
                _issue(
                    "resource_source_invalid",
                    "error",
                    f"{address} 的 source={source or '<空>'} 非法，"
                    f"只能是 {'/'.join(sorted(RESOURCE_SOURCES))}",
                    program=None,
                    networks=[],
                )
            )
        elif source == "suggested":
            issues.append(
                _issue(
                    "resource_unverified",
                    "error",
                    f"{address} 仍标记为 suggested；必须由人确认后改成 user 或 io-table 才能 build",
                    program=None,
                    networks=[],
                )
            )
        if address in declared:
            issues.append(
                _issue(
                    "resource_duplicate",
                    "error",
                    f"{address} 在 resources 里重复声明",
                    program=None,
                    networks=[],
                )
            )
            continue
        declared[address] = item
        parsed = parse_register(address)
        if parsed is not None:
            index, _bit = parsed
            zone = register_zone(index)
            declared_retain = _as_bool(item.get("retain"))
            zone_retain = zone.get("retain") if zone else None
            if declared_retain is True and zone_retain is False:
                issues.append(
                    _issue(
                        "r_retain_mismatch",
                        "error",
                        f"{address} 标记 retain=true，但 {zone.get('name')} 掉电不保持；"
                        "需要保持的数值请改用 R103~R255、R6000~R7999 或 R10000~R10999",
                        program=None,
                        networks=[],
                    )
                )
            elif declared_retain is False and zone_retain is True:
                issues.append(
                    _issue(
                        "r_retain_mismatch",
                        "warning",
                        f"{address} 标记 retain=false，但 {zone.get('name')} 实际掉电保持；"
                        "若依赖断电清零，需要在上电时显式初始化",
                        program=None,
                        networks=[],
                    )
                )
            if zone and zone.get("owner") == "user_conditional":
                note = str(item.get("note") or "")
                if not _conditional_note_ok(index, note):
                    issues.append(
                        _issue(
                            "r_conditional_zone",
                            "warning",
                            f"{address} 位于条件占用区 {zone.get('name')}；"
                            "plan.resources 的 note 必须写明启用条件"
                            "（R2050~R2090 查 Pr3810，R2100~R3100 查 Pr3228）",
                            program=None,
                            networks=[],
                        )
                    )
        entry = usage.get(address)
        if entry is None and has_resources:
            issues.append(
                _issue(
                    "resource_unused",
                    "info",
                    f"{address} 在 resources 里声明了，但没有任何 network 使用",
                    program=None,
                    networks=[],
                )
            )

    if not has_resources and require_declaration:
        missing = [address for address in usage if _resource_required(address)]
        if missing:
            preview = "、".join(sorted(missing)[:8])
            suffix = f" 等 {len(missing)} 个地址" if len(missing) > 8 else ""
            issues.append(
                _issue(
                    "resources_missing",
                    "warning",
                    f"plan 使用了 {preview}{suffix}，但没有 plan.resources；"
                    "先列出地址、符号、用途、权限、保持属性和所有者，"
                    "人确认后再生成",
                    program=None,
                    networks=[],
                )
            )

    declared_bits: dict[int, list[str]] = {}
    for address in declared:
        parsed = parse_register(address)
        if parsed is None:
            continue
        index, bit = parsed
        if bit is not None:
            declared_bits.setdefault(index, []).append(address)

    for address, entry in usage.items():
        parsed = parse_register(address)
        if parsed is None or entry["writes"] <= 0:
            continue
        index, bit = parsed
        if bit is not None or index not in declared_bits:
            continue
        issues.append(
            _issue(
                "register_bitwise_overwrite",
                "warning",
                f"{address} 被整字写入 {entry['writes']} 次，但同一计划还"
                f"登记了位地址 {', '.join(sorted(declared_bits[index]))}。"
                "整字 MOV/ADD/SUB 会覆盖同一位域；先做位级占用扫描，"
                "确认这些位是否由按键旗标、宏或别的功能占用",
                program=entry["programs"][0] if entry["programs"] else None,
                networks=entry["networks"],
            )
        )

    checked_bit: set[str] = set()
    for address, entry in usage.items():
        parsed = parse_register(address)
        if parsed is not None:
            index, bit = parsed
            if bit is not None and address not in checked_bit:
                info = describe_register(address)
                if info is not None and not info["bit_access"]:
                    checked_bit.add(address)
                    issues.append(
                        _issue(
                            "r_bit_access_invalid",
                            "error",
                            info["bit_note"]
                            or f"{address} 所在区不支持位存取",
                            program=entry["programs"][0] if entry["programs"] else None,
                            networks=entry["networks"],
                        )
                    )
            if entry["writes"] > 0:
                assessment = write_assessment(address)
                if assessment["severity"] == "error":
                    issues.append(
                        _issue(
                            "resource_readonly_write",
                            "error",
                            f"{address} 在 plan 里被写 {entry['writes']} 次，但 "
                            f"{assessment['detail']}",
                            program=entry["programs"][0] if entry["programs"] else None,
                            networks=entry["networks"],
                        )
                    )
                elif assessment["severity"] == "warning":
                    zone = register_zone(index) or {}
                    if zone.get("owner") == "user_conditional":
                        if address not in declared:
                            issues.append(
                                _issue(
                                    "r_conditional_zone",
                                    "warning",
                                    f"{address} 位于条件占用区 {zone.get('name')}，"
                                    "但没有登记启用条件；先写进 plan.resources 并注明"
                                    "Pr3810 / Pr3228 / 机型",
                                    program=entry["programs"][0] if entry["programs"] else None,
                                    networks=entry["networks"],
                                )
                            )
                    else:
                        issues.append(
                            _issue(
                                "r_system_write",
                                "warning",
                                f"{address} 在 plan 里被写 {entry['writes']} 次；"
                                f"{assessment['detail']}",
                                program=entry["programs"][0] if entry["programs"] else None,
                                networks=entry["networks"],
                            )
                        )
        elif entry["writes"] > 0:
            reason = _readonly_reason(address)
            if reason:
                issues.append(
                    _issue(
                        "resource_readonly_write",
                        "error",
                        f"{address} 在 plan 里被写 {entry['writes']} 次，但 {reason}",
                        program=entry["programs"][0] if entry["programs"] else None,
                        networks=entry["networks"],
                    )
                )
        if address in declared or not _resource_required(address):
            continue
        if not has_resources:
            continue
        issues.append(
            _issue(
                "resource_missing",
                "warning",
                f"{address} 被 plan 使用，但没有写进 resources；"
                "I/O、C、S 和 R0~R255 必须显式登记来源",
                program=entry["programs"][0] if entry["programs"] else None,
                networks=entry["networks"],
            )
        )
    return issues


def normalize_plan(
    plan: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Merge adjacent networks whose conditions are logically equivalent.

    A merged pair shares one condition and one action bus, which is the shape
    MLCEdit draws when the user merges the two rungs.  Flow actions and
    conditions wider than the shared action bus stay separate: merging them
    would either duplicate the condition or push the action off its column.
    Conditions containing ``condition.gate`` also stay separate: gates have
    execution order and must not be reordered or duplicated by a merge.
    """

    merges: list[dict[str, Any]] = []
    programs = plan.get("programs")
    if not isinstance(programs, list):
        return plan, merges

    for program in programs:
        if not isinstance(program, dict):
            continue
        name = str(program.get("name") or "?")
        networks = program.get("networks")
        if not isinstance(networks, list):
            continue
        kept: list[Any] = []
        for original_index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                kept.append(network)
                continue
            if kept and isinstance(kept[-1], dict):
                previous = kept[-1]
                try:
                    previous_signature = condition_signature(
                        previous.get("condition")
                    )
                    signature = condition_signature(network.get("condition"))
                except LadError:
                    kept.append(network)
                    continue
                previous_widths = _network_widths(previous)
                widths = _network_widths(network)
                if (
                    previous_signature == signature
                    and not _has_flow_action(previous)
                    and not _has_flow_action(network)
                    and not _condition_has_gate(previous.get("condition"))
                    and not _condition_has_gate(network.get("condition"))
                    and previous_widths
                    and widths
                ):
                    action_start = 8 if 2 in previous_widths or 2 in widths else 9
                    max_width = max(
                        _condition_width(previous.get("condition")),
                        _condition_width(network.get("condition")),
                    )
                    if max_width <= action_start:
                        previous_actions = previous.get("actions")
                        actions = network.get("actions")
                        if isinstance(previous_actions, list) and isinstance(
                            actions, list
                        ):
                            previous["actions"] = previous_actions + actions
                            previous_comment = str(
                                previous.get("comment") or ""
                            ).strip()
                            comment = str(network.get("comment") or "").strip()
                            if comment:
                                previous["comment"] = (
                                    f"{previous_comment}\n{comment}"
                                    if previous_comment
                                    else comment
                                )
                            merges.append(
                                {
                                    "program": name,
                                    "from": f"N{original_index:04d}",
                                    "into": f"N{len(kept):04d}",
                                    "actions": len(actions),
                                }
                            )
                            continue
            kept.append(network)
        program["networks"] = kept
    return plan, merges


def lint_plan(
    plan: dict[str, Any],
    *,
    source_path: str | Path | None = None,
) -> dict[str, Any]:
    """Audit one ``syntec-lad-plan/v1`` document for missed merges."""

    issues: list[dict[str, Any]] = []
    programs = plan.get("programs")
    if not isinstance(programs, list):
        programs = []
    usage = plan_usage(plan)

    issues.extend(_program_title_issues(programs))

    for program in programs:
        if not isinstance(program, dict):
            continue
        program_name = str(program.get("name") or "?")
        networks = program.get("networks")
        if not isinstance(networks, list):
            continue
        issues.extend(
            _readability_issues(networks, program_name, usage)
        )

        previous: (
            tuple[
                str,
                frozenset[frozenset[tuple[Any, ...]]],
                set[int],
                int,
                bool,
                bool,
            ]
            | None
        ) = None
        for index, network in enumerate(networks, start=1):
            if not isinstance(network, dict):
                continue
            network_id = f"N{index:04d}"
            if isinstance(network.get("branches"), list):
                previous = None
                for branch_index, (condition, actions) in enumerate(
                    _network_segments(network),
                    start=1,
                ):
                    label = f"支路 {branch_index} "
                    unsupported_gates = [
                        op
                        for op in _condition_gate_ops(condition)
                        if op not in GATE_OPS
                    ]
                    if unsupported_gates:
                        issues.append(
                            _issue(
                                "gate_action_not_allowed",
                                "error",
                                f"{network_id} {label}的 condition.gate 含不支持的"
                                f"指令（{', '.join(unsupported_gates)}）；"
                                "只有 TIM/CT 可以在条件中间",
                                program=program_name,
                                networks=[network_id],
                            )
                        )
                        continue
                    try:
                        condition_width = _condition_width(condition)
                    except LadError as exc:
                        issues.append(
                            _issue(
                                "invalid_condition",
                                "error",
                                f"{network_id} {label}条件无法规范化：{exc}",
                                program=program_name,
                                networks=[network_id],
                            )
                        )
                        continue
                    action_widths = {
                        _action_width(action)
                        for action in actions
                        if isinstance(actions, list)
                    }
                    has_gate = _condition_has_gate(condition)
                    action_start = 8 if 2 in action_widths else 9
                    if has_gate and condition_width > action_start:
                        issues.append(
                            _issue(
                                "gate_condition_too_wide",
                                "error",
                                f"{network_id} {label}含串联功能块，条件宽 "
                                f"{condition_width} 列，超过第 {action_start} 列"
                                "的动作起点；共享前缀分支也不能展开复制功能块",
                                program=program_name,
                                networks=[network_id],
                            )
                        )
                    elif condition_width > action_start:
                        issues.append(
                            _issue(
                                "prefixed_condition_too_wide",
                                "error",
                                f"{network_id} {label}的条件宽 "
                                f"{condition_width} 列，超过第 {action_start} 列"
                                "的动作起点；缩短 prefix 或支路条件",
                                program=program_name,
                                networks=[network_id],
                            )
                        )
                continue
            widths = _network_widths(network)

            unsupported_gates = [
                op
                for op in _condition_gate_ops(network.get("condition"))
                if op not in GATE_OPS
            ]
            if unsupported_gates:
                issues.append(
                    _issue(
                        "gate_action_not_allowed",
                        "error",
                        f"{network_id} 的 condition.gate 含不支持的指令 "
                        f"（{', '.join(unsupported_gates)}）。MOV、算术和逻辑"
                        "运算是输出指令，不是布尔条件，必须放在 actions 的最右侧；"
                        "只有 TIM/CT 可以串在条件中间。若原行是 "
                        "MOV → TIM → OUT，请拆成两条同条件 network："
                        "一条 actions 写 MOV，另一条用 TIM gate 驱动 OUT",
                        program=program_name,
                        networks=[network_id],
                    )
                )
                previous = None
                continue

            try:
                signature = condition_signature(network.get("condition"))
                condition_width = _condition_width(network.get("condition"))
            except LadError as exc:
                issues.append(
                    _issue(
                        "invalid_condition",
                        "error",
                        f"{network_id} 的条件无法规范化：{exc}",
                        program=program_name,
                        networks=[network_id],
                    )
                )
                previous = None
                continue

            actions = network.get("actions")
            gate_actions = (
                [
                    str(action.get("op", "")).upper()
                    for action in actions
                    if isinstance(action, dict)
                ]
                if isinstance(actions, list)
                else []
            )
            gate_ops = [op for op in gate_actions if op in GATE_OPS]
            if len(gate_ops) >= 2:
                issues.append(
                    _issue(
                        "series_gate_in_actions",
                        "info",
                        f"{network_id} 的 actions 含多个功能块动作"
                        f"（{', '.join(gate_ops)}），它们会被画成并联输出；"
                        "若要串联，把前一个功能块写进 condition.gate",
                        program=program_name,
                        networks=[network_id],
                    )
                )

            has_gate = _condition_has_gate(network.get("condition"))
            action_start = 8 if 2 in widths else 9
            if len(widths) > 1 and condition_width > action_start and not has_gate:
                issues.append(
                    _issue(
                        "mixed_action_too_wide",
                        "info",
                        f"{network_id} 的 actions 同时含 1 格和 2 格指令，"
                        f"但条件宽 {condition_width} 列，超过第 {action_start} 列"
                        "的动作母线起点；生成器会退回逐动作布局并重复条件。"
                        "缩短串联条件，或把动作拆到不同 network",
                        program=program_name,
                        networks=[network_id],
                    )
                )
            if has_gate and condition_width > action_start:
                issues.append(
                    _issue(
                        "gate_condition_too_wide",
                        "error",
                        f"{network_id} 的条件含串联功能块，宽 {condition_width} 列，"
                        f"超过第 {action_start} 列的动作起点。功能块不能展开复制；"
                        "缩短串联条件，或改用 TIM/CT 触点（LDT/LDTI/LDC/LDCI）"
                        "在功能块之后拆成独立 network",
                        program=program_name,
                        networks=[network_id],
                    )
                )

            if previous is not None:
                (
                    previous_id,
                    previous_signature,
                    previous_widths,
                    previous_width,
                    previous_flow,
                    previous_gate,
                ) = previous
                if signature == previous_signature and widths and previous_widths:
                    if previous_gate or has_gate:
                        issues.append(
                            _issue(
                                "gate_condition_not_mergeable",
                                "info",
                                f"{previous_id} 与 {network_id} 条件逻辑等价，"
                                "但含串联功能块（condition.gate）；功能块有执行"
                                "顺序，不能合并或重排，保持独立 network",
                                program=program_name,
                                networks=[previous_id, network_id],
                            )
                        )
                        previous = (
                            network_id,
                            signature,
                            widths,
                            condition_width,
                            _has_flow_action(network),
                            has_gate,
                        )
                        continue
                    if previous_flow or _has_flow_action(network):
                        issues.append(
                            _issue(
                                "flow_action_not_mergeable",
                                "info",
                                f"{previous_id} 与 {network_id} 条件逻辑等价，"
                                "但包含 JMP/JSR/MSG；流程指令不能与其它动作共用"
                                "动作母线，保持独立 network",
                                program=program_name,
                                networks=[previous_id, network_id],
                            )
                        )
                        previous = (
                            network_id,
                            signature,
                            widths,
                            condition_width,
                            _has_flow_action(network),
                            has_gate,
                        )
                        continue
                    action_start = (
                        8
                        if 2 in previous_widths or 2 in widths
                        else 9
                    )
                    max_width = max(previous_width, condition_width)
                    if max_width <= action_start:
                        unconditional = signature == frozenset({frozenset()})
                        suffix = "（两者都无条件）" if unconditional else ""
                        issues.append(
                            _issue(
                                "mergeable_condition",
                                "warning",
                                f"{previous_id} 与 {network_id} 的条件逻辑等价"
                                f"{suffix}；把 {network_id} 的 actions 并入 "
                                f"{previous_id}，条件只画一次",
                                program=program_name,
                                networks=[previous_id, network_id],
                            )
                        )
                    else:
                        issues.append(
                            _issue(
                                "mergeable_condition_too_wide",
                                "info",
                                f"{previous_id} 与 {network_id} 的条件逻辑等价，"
                                f"但条件宽 {max_width} 列，超过共用动作母线的"
                                f"第 {action_start} 列；合并后仍会重复条件。"
                                "保持两个 network，或缩短串联条件",
                                program=program_name,
                                networks=[previous_id, network_id],
                            )
                        )

            previous = (
                network_id,
                signature,
                widths,
                condition_width,
                _has_flow_action(network),
                has_gate,
            )

        issues.extend(_same_action_split_issues(networks, program_name))

    issues.extend(_axis_issues(plan))
    issues.extend(_axis_usage_issues(plan))
    issues.extend(_mcode_issues(plan, usage))
    issues.extend(_resource_issues(plan, usage))

    counts = {"error": 0, "warning": 0, "info": 0}
    for item in issues:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1

    network_count = sum(
        len(program.get("networks") or [])
        for program in programs
        if isinstance(program, dict)
    )
    return {
        "schema": PLAN_LINT_SCHEMA,
        "source": {
            "path": str(source_path) if source_path is not None else None,
            "programs": len(programs),
            "networks": network_count,
        },
        "summary": counts,
        "ok": counts["error"] == 0,
        "issues": issues,
    }


def render_plan_lint(result: dict[str, Any], *, limit: int | None = None) -> str:
    source = result["source"]
    summary = result["summary"]
    lines = [
        "SYNTEC ladder plan lint",
        f"Plan    : {source['path'] or '<memory>'}",
    ]
    if source.get("kind") == "change":
        lines.append(f"Change  : {source.get('operations', 0)} operation(s)")
    else:
        lines.append(
            f"Programs: {source['programs']}  Networks: {source['networks']}"
        )
    lines.append(
        f"Result  : {'PASS' if result['ok'] else 'FAIL'}  "
        f"error {summary.get('error', 0)} / warning {summary.get('warning', 0)} / "
        f"info {summary.get('info', 0)}"
    )
    if not result["issues"]:
        return "\n".join(lines) + "\n"
    lines.append("")
    issues = result["issues"]
    shown = issues if limit is None else issues[:limit]
    for item in shown:
        where = item.get("program") or ""
        networks = item.get("networks") or []
        if networks:
            where = f"{where} {'/'.join(networks)}".strip()
        location = f"  @{where}" if where else ""
        lines.append(
            f"[{item['severity'].upper():7}] {item['rule']}: "
            f"{item['detail']}{location}"
        )
    if limit is not None and len(issues) > limit:
        lines.append(
            f"... {len(issues) - limit} more issues (use --limit 0 to show all)"
        )
    return "\n".join(lines) + "\n"
