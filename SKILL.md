---
name: syntec-lad
description: Inspect, lint, generate, patch, remap, diff, and natively validate native Syntec MLCEdit/LadEditor .lad ladder files using deterministic JSON plans and hash-pinned changes, including inline TIM/CNT series gates before a coil; cross-check a delivery against paramext.pxt, ParamExt_CHS/CHT/COM.xml, AlarmPLC_*.xml and an IO point table, and auto-discover MB/SB/package backup layouts. Includes an engineering knowledge library for SYNTEC PLC ladder design, including 8 element classes, C/S/R address map, R register zones with owner/permission/retain/bit-access/Pr conditions, piecewise @ global-variable to R mapping (@1~@400 is not R1~R400) and R@R indirect-addressing rules, 602-address index, 12 process patterns, lubrication/hydraulic/chip-conveyor/tool-magazine/M-code function library, field conventions, comment encoding, and anti-patterns. Use for 新代/SYNTEC PLC 梯形图, .lad, MB/SB 备份, ladder, I/O 点位表, 参数表核对, 报警文案核对, 润滑/液压/排屑/刀库/M 码/报警/互锁 work; also covers I/O/register resource planning with human-confirmed plan.resources, graded comment coverage, and optional Confluence cross-verification with explicit offline degradation; do not use for .il/PDF/screenshot conversion, GUI click automation, or CNC upload.
metadata:
  short-description: Edit, validate, and design Syntec .lad ladder logic safely
---

# Syntec Ladder SDK + Engineering Knowledge

This skill combines two layers:

- **Native tool layer:** the bundled Python SDK and CLI inspect and modify the
  native `.lad` record container. The native 32-bit `LadDLL.SyntaxCheck` is the
  final compatibility gate.
- **Engineering knowledge layer:** an address model, 602-address index,
  12 process patterns, subsystem recipes, field conventions, comment rules,
  and anti-patterns derived from official documentation and real-machine
  practice.

The tool layer owns bytes. The knowledge layer helps choose a safe structure.
Neither layer may invent an I/O point, register, timer, counter, preset, or
interlock relationship.

## Edition

This is the public edition (`1.0.0`). PLC-axis generation (`AX MOVE` /
`AX RUN` / `AX STOP`) is hard-prohibited here and axis records are rejected at
plan time.

Check the installed edition with `python -m syntec_lad.cli --version`. Never
mix the two editions' rules within one answer.

## What it can do

- Inspect programs, comments, record boundaries, hashes, and network candidates.
- Build a new `.lad` from a reviewed `syntec-lad-plan/v1` document.
- Patch an existing `.lad` through hash-pinned `syntec-lad-change/v1` ranges.
- Remap PLC bit/register addresses without cascading replacements.
- Diff two ladders and run Python readback plus native LadDLL validation.
- Look up a known C/S/R address or search the bundled engineering index.
- Explain an R register's zone, owner, ladder/macro permission, retain flag,
  bit-access limit, and conditional Pr requirement.
- Explain the difference between ladder `R@R` indirect addressing, macro `@`
  global variables, and `#` macro variables.
- **PLC-axis work is hard-prohibited.** Do not generate, hand-assemble, patch
  in, or otherwise write `AX MOVE`, `AX RUN`, or `AX STOP`, and do not bypass
  the edition gate. PLC-axis motion can cause machine collision, equipment
  damage, or personal injury; this edition provides no axis configuration,
  axis-group, or macro-contract validation, so there is no safe way to use it
  here. Stop and tell the user that this edition does not support PLC-axis
  generation.
- Translate a requested process into a reviewed ladder structure using the
  knowledge references.

## What it must not do

- Do not treat `.il`, PDF, BMP, a screenshot, or an old text dump as the
  writable source. The native `.lad` is the only writable ladder source.
- Do not click the editor UI, upload to a CNC, or modify a controller.
- Do not guess record boundaries, addresses, presets, or interlock logic.
- **Do not generate, hand-assemble, patch in, or write any PLC-axis motion
  record.** PLC-axis motion can cause collision, equipment damage, or personal
  injury, and this edition has no axis safety validation. Do not bypass the
  edition gate or edit raw axis bytes. Do not generate RS232, Keyscan,
  filesystem, external-function, Coord/Tool, or FastPLC records. Preserve
  unknown records byte-for-byte.

## Run the bundled CLI

Set `$SkillRoot` to the skill directory of the host agent:

```powershell
# CodeBuddy
$SkillRoot = Join-Path $HOME '.codebuddy\skills\syntec-lad'
# Codex
# $SkillRoot = Join-Path $HOME '.codex\skills\syntec-lad'
# WorkBuddy
# $SkillRoot = Join-Path $HOME '.workbuddy\skills\syntec-lad'
$LadCli = Join-Path $SkillRoot 'scripts\run_syntec_lad.py'
python $LadCli --version
```

If the skill is cloned elsewhere, set `$SkillRoot` to the directory containing
this `SKILL.md`. From a checkout, `python -m syntec_lad ...` and
`syntec-lad ...` also work after `python -m pip install -e .`.

## WorkBuddy and other agents

The native SDK is agent-agnostic. Use the lightest integration that the host
supports:

- **WorkBuddy:** run `python .\scripts\install_workbuddy.py` or double-click
  `scripts\install_workbuddy.bat`. It installs this folder under
  `~/.workbuddy/skills/syntec-lad/` and merges the MCP entry into
  `~/.workbuddy/mcp.json`. Restart WorkBuddy, confirm `syntec-lad` under
  MCP Servers, and approve it if prompted.
- **CodeBuddy:** copy this whole directory into
  `~/.codebuddy/skills/syntec-lad/` (keep `SKILL.md` and `references/`).
  Agents with shell access run `scripts/run_syntec_lad.py` directly; no MCP
  registration is required.
- **MCP clients:** register `scripts/syntec_lad_mcp.py` using
  `mcp-config.example.json`. No Python package installation is required.
- **Agents with shell access:** run `scripts/run_syntec_lad.py` directly.
- **Agent Skills hosts:** copy the whole directory into the host's skill
  directory, preserving `SKILL.md` and `references/`.

The MCP adapter exposes `inspect_lad`, `lookup_address`, `build_plan`,
`patch_lad`, `validate_lad`, `diff_lad`, `lint_lad`, `lint_plan`,
`crosscheck_lad`, `resource_report`, `comment_coverage`, `confluence_status`,
`read_reference`, `list_references`, and `explain_capabilities`. See
`PORTABLE.md`.


## Mandatory workflow

1. **Inspect before planning.**

   ```powershell
   python $LadCli inspect .\source.lad --json --output .\source.inspect.json
   ```

   Use the reported record ranges, hashes, labels, encoding, and network
   candidates. Never infer a boundary from a screenshot or a line number.

2. **Consult the knowledge layer.**

   - **PLC signal direction, scan semantics, causal order, M/S/T handshake,
     emergency-stop sequencing, and HOME/JOG level rules:
     `references/plc-principles.md`.** Read this before designing any new PLC
     logic or changing safety, M-code, homing, axis, or state-machine logic.
   - Address class, write authority, C/S/R meaning: `references/panming/address-map.md`
   - R zone choice, retain, bit access, `@`/`R@R` mapping: `references/register-map.md`
   - Exact C/S/R lookup: `python $LadCli lookup C6` or `references/panming/address-index.md`
   - Contacts, coils, timers, counters, compare, flow: `references/panming/element-grammar.md`
   - Common circuits: `references/panming/patterns.md`
   - Canonical native plan shapes, factoring, shared prefix and mirror rules:
     `references/plan-patterns.md`
   - Lubrication, hydraulic, chip conveyor, coolant, tool magazine, M code:
     `references/panming/function-library.md`
   - Real-machine layout and naming conventions: `references/panming/project-conventions.md`
   - R512~R1023 permissions: `references/panming/R512-R1023-权限表.md`
   - M-code fixed `A000/A050/A051/A070 + S029/R1/C038` framework and
     wait/non-wait patterns:
     `references/mcode-patterns.md`

   Use `references/knowledge-map.md` to choose the smallest relevant file.

   For any `R` address, run `lookup` before deciding. It reports the zone,
   whether the ladder may write it, whether it survives power-off, whether
   `Rxxx.y` is legal, and which Pr condition applies to conditional zones.

3. **Check the logic model before drawing.**

   - Do not translate a prose requirement directly into coils. State the signal
     direction, scan semantics, cause/effect order, completion feedback, reset
     path, and fault path first.
   - Emergency stop is a causal chain: field safety input → `C036` → CNC
     not-ready → PLC not-ready latch/alarm as required. Never draw "PLC not
     ready" and `C036` as unrelated parallel outputs.
   - `C006/C008/C010` and the other JOG `C` bits are **continuous level
     commands**. A one-key home button may be edge-triggered or latched once,
     but the active axis `C` bit must remain ON for the motion interval and be
     removed by completion `S016/S017/S018`, timeout, reset, or emergency stop.
     Never replace a JOG `C` bit with `PLS`.
   - Every new M-code program uses the project's fixed MST skeleton in
     `references/mcode-patterns.md`, not merely an equivalent state machine:
     `A000` first-scan PLS; one shared `S029` prefix with parallel `R1`
     compares directly driving the M decode bits; `A070` as the logical NOT
     of waiting-M decode bits only (never non-waiting M codes and never an
     alarm); fixed `A050` ready and `A051` execute equations; and
     `C038 = A050` with no extra condition. Do not replace this with
     `S029 -> PLS A001`, per-M latches, `A308/A309/A310`, four-flag logic,
     or another equivalent state machine. Those structures are only for
     reading or minimally maintaining legacy programs. `C038` must never be
     driven directly by a decode/request bit.

4. **Plan resources before drawing, for new files and edits alike.**

   ```powershell
   python $LadCli resources .\source.lad --io .\io-points.csv
   python $LadCli resources .\source.lad --format csv --output .\resource-baseline.csv
   ```

   The report lists used addresses, their existing comments, read/write counts,
   owning programs, free candidates, read-only violations, and the two-way
   difference against the IO point table. **Free candidates are not
   allocations.** Record confirmed rows in `plan.resources` with
   `source=io-table` or `source=user`; `source=scan` only for addresses copied
   from an existing file; `source=suggested` blocks `build`. Ask for every
   missing I/O point, register, timer, counter, preset, and interlock
   relationship. Do not substitute a plausible-looking address. See
   `references/resource-planning.md`.

   For every interface point that a reader must identify, put a 4~10
   character noun phrase in `resources[].symbol`; `purpose` explains when it
   acts, and `note` holds the longer source/Pr/waiver detail. `build` emits a
   type-4 comment from `symbol + purpose/note`, so do not repeat the same
   long explanation in every network comment. Non-empty `plan.variables`
   fields have precedence; an empty field can be filled from `resources`.

   For conditional R zones, the `note` must state the enabling condition:
   `R2050~R2090` → `Pr3810=0/1`; `R2100~R3100` → `Pr3228=0/1`;
   `R1024~R1032` → milling auto-centering/tool-setter or lathe user area.
   `plan-lint` reports `r_conditional_zone` when it is missing.

   In parallel, state the cloud evidence level:

   ```powershell
   python $LadCli cloud-status --snapshots .\references\snapshots
   ```

   If Atlassian MCP is unavailable, say `未联网云端验证` explicitly. See
   `references/confluence-verification.md`.

   **Hard prohibition.** This edition must not generate, hand-assemble, patch
   in, or otherwise write `AX MOVE`, `AX RUN`, or `AX STOP`. PLC-axis motion
   can cause collision, equipment damage, or personal injury; the public
   edition has no axis configuration, axis-group, or macro-contract
   validation. Do not bypass the gate or edit raw axis records. Stop and tell
  the user that this edition does not support PLC-axis generation.

5. **Select and adapt a structure.** If the request matches a pattern or
   function-library section, adapt the structure, not the machine-specific
   addresses. Keep the upstream provenance labels: manual, editor/real-machine
   observation, inference, or single-machine habit.

6. **Create one reviewed JSON document.**

   - New file: `syntec-lad-plan/v1`
   - Existing file: `syntec-lad-change/v1` with `base_sha256` and the exact
     `expected_sha256` of every target record range.
   - Add `resources` for every `I`/`O`/`C`/`S` address and every
     `R0`~`R255` register the plan touches. `plan-lint` reports missing
     interface entries as `resource_missing`, duplicate or invalid sources as
     errors, and writes to `R81`~`R100`/`R8000`~`R8255`/`I`/`S` as
     `resource_readonly_write`.
   - `syntec-lad-change/v1` takes the same `resources` array. `plan-lint`
     accepts change documents and reuses resource, condition-factoring,
     mirror-network, shared-prefix, network-shape and comment-conciseness
     checks; `patch` refuses errors (and the existing verified-resource gate)
     unless `--allow-unverified` is explicitly passed.
   - Subprogram names are identifiers, not descriptions: `name` must be 1~6
     ASCII letters/digits (`1`, `MAG1`). The first line of `comment` is the
     tree title and must be `【分类】-短主题` (for example
     `【刀库】-伺服刀库`, at most 20 characters). Put responsibilities, call
     conditions, interlocks, parameters, and I/O lists on the following lines
     or in the program-body header. `plan-lint` reports
     `program_name_invalid`, `program_title_missing`,
     `program_title_too_long`, `program_title_numbered`,
     `program_title_sentence`, and `program_title_without_category`.
     See `references/subprogram-naming.md`.
   - Leave `layout` at `auto` unless the user asks for the old expanded form.
     `auto` lays out the original `all`/`any` tree directly: `all` places its
     children in series and top-aligned, while every `any` gets a vertical bus
     on its left and right edges. Nested parallel blocks therefore share their
     prefix/suffix instead of repeating it, and an outer OR with nested 2×2
     groups can stay compact (the A43 tool-change network is 3 rows, not 5).
     `expanded` keeps one DNF term per row. Both modes are logically
     equivalent and must pass the same validation gates.
   - When several outputs share exactly the same condition, put them in
     **one** network's `actions` array. The compiler draws that condition
     once and stacks the actions on parallel rows behind a single vertical
     bus; it no longer repeats the condition per coil. Split networks only
     when the conditions really differ.
   - A state/transition coil and its timeout timer use the same pattern when
     they share the same upstream condition: put the timer in that network's
     `actions`, for example `[OUT A020, TIM ...]`. The state coil and timer
     are parallel outputs, not two separate logic rows. Do not add a later
     `A020 -> TIM` mirror network just to time the state bit. Use
     `condition.gate` only when the timer must be true before the right-hand
     output is allowed to execute.
   - When the **same** action is driven by several trigger sources, keep it
     in one network and put the alternatives under `any`:
     `{"all": [{"contact": "A381"}, {"any": [{"contact": "A370"},
     {"contact": "A365"}]}]}`. The common prefix is drawn once and the
     branches share left/right buses. Do not emit two networks that repeat
     the prefix; `plan-lint` reports `same_action_split_network`.
   - If **different** actions share the same contiguous prefix, do not invent
     an intermediate `A` relay. Use one network with `prefix` and `branches`;
     the prefix is drawn once and each branch keeps its own condition/action
     bus. Do not cross a gate, flow action, or execution-order boundary when
     sharing that prefix.
   - A timer/counter that must run **before** the final output belongs in
     the condition, not in `actions`:
     `{"all": [{"contact": "I000"}, {"gate": {"op": "TIM", ...}},
     {"contact": "I001"}]}`. `condition.gate` accepts only `TIM` and `CNT*`;
     it is driven by the upstream condition and gates everything to its right
     until done. `MOV` and `ADD/SUB/MUL/DIV/AND/OR/XOR` are output
     instructions: they belong at the rightmost column in `actions`, never in
     `condition.gate`.
     Gates keep their order: the compiler never expands, duplicates, or
     auto-merges a gate network. If it cannot fit in the action column, it
     fails instead of falling back to DNF. Split only at a timer/counter
     contact (`LDT/LDTI/LDC/LDCI`).
     Putting two gate-capable actions in `actions` draws them as **parallel**
     outputs; `plan-lint` reports `series_gate_in_actions` for that shape.
     This does not prohibit a parallel timeout timer in `actions`: that is the
     canonical state + timeout pattern above. A signal that must block the
     output until timing completes belongs in `condition.gate`.
   - Before building, run `plan-lint` on the JSON document. It compares
     conditions after DNF normalization, so `A∧(B∨C)` and `(A∧B)∨(A∧C)`, or
     the same contacts written in a different order, are reported as one
     mergeable condition. Adjacent unconditional networks are reported too.
     One-cell coils and 2-cell timers/counters/flow actions can share the
     same network: the bus sits at column 8 and each coil gets the usual LINE
     at column 8. Only a condition that itself fills column 8 is reported as
     `mergeable_condition_too_wide`/`mixed_action_too_wide`; shorten the
     series string or keep those networks separate. `JMP`/`JSR`/`MSG` are
     flow actions and must stay in their own rows; `plan-lint` reports them as
     `flow_action_not_mergeable`.
     It also reports high-confidence readability problems without rewriting:
     `condition_not_factored` (public series conditions repeated inside OR
     terms), `redundant_mirror_network` (an immediately repeated ordinary
     OUT used only to drive safe outputs, including TIM/CNT),
     `parallel_timer_mergeable` (a unique state coil followed later by a
     same-state TIM/CNT mirror with no intervening dependency boundary),
     `shared_prefix_split_network`
     (different actions sharing a contiguous conjunction), and
     `network_comment_not_concise` (a network title written as a field
     sentence). Review the logic before accepting a suggestion: edge pulses,
     SET/RST state, gates, flow, external writers, and scan order are
     semantic boundaries.
   - Keep the first line of a network `comment` as a short noun/action title
     (prefer <=20 characters). Put placeholder/source instructions, full
     interlocks and long explanations in resource `purpose/note`, later
     program-comment lines, or the delivery note.
   - `build` performs the same merge automatically before compiling and prints
     `normalized: merged N adjacent network(s)`; `--no-normalize` keeps the
     original rows. It also runs the `plan-lint` gate: errors and the
     naming/resource warnings (`program_title_missing`,
     `program_title_too_long`, `program_title_sentence`, `resources_missing`)
     block generation. Use `--allow-unverified` only when the user explicitly
     accepts an unreviewed plan, and `--strict` to block every warning.

7. **Generate a new output by default.**

   ```powershell
   python $LadCli plan-lint .\plan.json
   python $LadCli build .\plan.json .\generated.lad
   python $LadCli patch .\source.lad .\change.json .\patched.lad
   ```

   Use `--in-place` only when the user explicitly asks to overwrite. The SDK
   creates a timestamped `.bak` and writes through a same-directory temporary
   file.

8. **Run both validation gates.** Do not report success unless the output
   includes both `parser readback: PASS` and `native syntax: PASS`
   (`error_count == 0`).

9. **Run independent checks.**

   ```powershell
   python $LadCli validate .\generated.lad
   python $LadCli diff .\source.lad .\generated.lad
   python $LadCli comments .\generated.lad
   python $LadCli crosscheck .\generated.lad --snapshots .\references\snapshots
   ```

   `comments` is advisory: L1 interface points are reported when they lack a
   short comment, L2 when a program has no header comment. Neither blocks a
   build, because fabricated comments are worse than none. Follow
   `references/comment-policy.md` when filling the gaps.

10. **Report the delivery evidence.** Include absolute input/output paths,
    source/output SHA256, record counts, native result, changed record ranges,
    and any `.bak` or `.LC` sidecar handling. Also state the cloud level:
    `L2` only when Atlassian MCP actually returned a page version, `L1+` for
    local snapshots only, `L1` when nothing was verified. Never omit the
    offline line — write `未联网云端验证` instead of silence.

11. **Open for human review only.** `open` starts `MLCEdit.exe -f <file>`.
    It is not a syntax check and must not lead to UI automation or a CNC
    upload.

## Address model

The eight element families are not naming conventions; they are different
interfaces:

| Family | Meaning | Who writes it | Limits |
|---|---|---|---|
| `I` | physical input | field wiring; ladder reads | per I/O card |
| `O` | physical output | ladder | per I/O card |
| `A` | virtual auxiliary flag | ladder | `A0`~`A511` |
| `C` | ladder-to-CNC command | ladder; verify each address | `C0`~`C511` |
| `S` | CNC-to-ladder status | CNC only; ladder reads | `S0`~`S511` |
| `R` | bidirectional data register | depends on range | `R0`~`R65535` (DOS: `R0`~`R7999`) |
| `CT` | virtual counter | ladder | `CT0`~`CT255` |
| `TM` | virtual timer | ladder | `TM0`~`TM255` |

Critical ranges:

- `R81`~`R100` are the MLC parameter window (`3401`~`3420`). The ladder reads
  them; the operator changes parameters on the parameter screen.
- `R193`~`R255` are useful retained numeric data ranges; avoid `R103`~`R192`
  when choosing a tool-number/data area.
- `R640` and above cannot be bit-addressed according to the upstream
  permission table. Use `A` for internal bits.
- `S` must never be a coil, set, or reset target. `C` must not be used as a
  general-purpose flag.

## Address notation

Both short and padded forms are accepted by the SDK parser:

```text
I0 == I000     O10 == O010     A0 == A000
C6 == C006     S29 == S029
R81 == R0081   R600.1 == R0600.01
TM0 == TM000   CT0 == CT000
```

The exact rules and conversion examples are in
`references/address-notation.md`. Use the address family and number from the
reviewed point table, not from a sample program.

The upstream code snippets use the upstream tool's `add_rung` element objects.
They are not this SDK's JSON schema. Translate the circuit structure into
`syntec-lad-plan/v1` or `syntec-lad-change/v1`; the schemas in
`syntec_lad/schema/` are authoritative.

## Hard constraints

- The last logical row must be `END`.
- A network is 10 columns wide in the native layout.
- Bit indices are `0..511`; timer/counter indices are `0..255`.
- A normal coil, a set coil, and a reset coil each have one owner per address.
  Do not create duplicate coils.
- `I0`~`I63` and `O0`~`O63` are one-point-one-meaning. Map an input to an
  `A300+n` flag and drive an output from an `A400+n` flag; do not reuse a
  physical point throughout the program.
- Use `A` for internal flags, `C` for CNC commands, `S` for read-only status,
  and `R` for numeric data. Do not use `R50.x` as a substitute for `A`.
- Do not write parameters into `R81`~`R100`; change `3401`~`3420` instead.
- M codes are not a bare `CMPE R1` coil and are not an open-ended state-machine
  choice. Follow the fixed project skeleton in `references/mcode-patterns.md`:
  `A000` first-scan PLS; a single `S029` common-prefix decode network with
  parallel `R1` compares and direct `OUT` to the M decode bits; `A070` =
  AND of negated waiting-M decode bits only; `A050` = `A000 | (A050 & !A051)
  | (A051 & (C036 | C037 | S032 | A070 | each waiting decode bit & its real
  completion))`; `A051 = (A050 & S029) | (A051 & !A050)`; and
  `C038 = A050` directly. Whether an M code waits is a per-machine
  specification decision, never inferred from the M number; classify each
  code from the required completion condition and available feedback.
  If the specification does not require waiting and provides no completion
  signal, use non-waiting logic and state that assumption; do not invent a
  feedback input. If an M code must wait for a G-code move,
  add `S030` only where the machine specification requires it. Never use
  `S029 -> PLS A001`, per-M latches, four-flag logic, `A308/A309/A310`, or
  a single-machine `A052/A101/A188` branch for a new program. Preserve those
  only when minimally maintaining the legacy program that already uses them.
  See `references/mcode-patterns.md`.
- A self-holding `OUT X` must keep the coil feedback in a hold branch that is
  not gated by a transient start source. Never factor `S029`/`R1=` or a
  one-shot button pulse outside `(X | start)` and turn it into
  `S029 & (X | start)`: `S029` ends when the M-code handshake finishes, so the
  coil drops and is not a persistent latch. Decode M codes directly into a
  separate bit, then latch process state in another A bit using only real
  stop/reset/permission conditions. The same distinction applies to every
  start/hold circuit: persistent permissions may be common, one-shot start
  sources may not.
- The fixed M-code framework is a build gate, not optional style.
  `plan-lint` blocks `mcode_decode_without_s029`, `mcode_wait_without_c38`,
  `mcode_c38_forced_on`, `mcode_state_machine_missing`,
  `mcode_c38_driven_by_decode`, `mcode_fixed_framework_missing`, and
  `self_hold_gated_by_mcode`.
  See `references/plc-principles.md` and `mcode-patterns.md`.
- JOG/home commands are level-sensitive. `PLS C006/C008/C010` is an invalid
  one-key-home shortcut; it removes the command after one scan. Keep the
  process-start edge/latch separate from the active-motion C-bit level.
- Comments must use the editor-compatible cp950/Big5 traditional form. Write
  three layers: element comment, function-section comment, and program header.
- Do not hand-build `.lad` bytes when the SDK is unavailable. Install the
  bundled CLI instead.
- Do not treat a successful save as proof of correct logic. Format, topology,
  timing, and point intent are separate checks.

## Comments and encoding

Use `references/panming/comment-encoding.md` and
`references/panming/project-conventions.md`.

- Element comments are short labels.
- Function-section comments explain input, output, parameter, and purpose.
- A subprogram `comment` starts with a short tree title
  (`【分类】-短主题`, ≤20 characters, no sentence punctuation, no number).
  Revision history, parameters, I/O quick reference, interlocks, and cautions
  go on the following comment lines or in the program-body header, never in
  the title line. Never put Chinese or a sentence into the LAB `name`.
  Use `references/subprogram-naming.md`.
- Simplified Chinese may display as question marks or corrupt text. Convert to
  traditional Chinese before writing native comments.

## Validation

Use the core independent questions:

1. **Parser/format:** does the SDK read back the same records and bytes?
2. **Topology:** does `inspect` show the intended series,
   parallel, coil, timer, counter, and flow structure?
3. **Native syntax:** does the real 32-bit `LadDLL.SyntaxCheck` return
   `syntax_ret == 1` and `error_count == 0`?

The upstream `validate` is advisory. This skill's final gate is the parser
readback plus the native LadDLL result. Do not use `--no-native` for final
delivery unless the user explicitly asks for a parser-only diagnostic.

## Critical anti-patterns

- Treating `C`, `S`, or `R` as a general-purpose intermediate relay.
- Writing a user-adjustable duration, interval, count, or position as a
  hard-coded preset instead of `R81`~`R100`.
- Assuming `R81`~`R100` can be written by the ladder.
- Using the same `I`/`O` point throughout the program instead of mapping once.
- Giving one address multiple coils, or using "save succeeded" as proof.
- Writing simplified Chinese comments and assuming they will display.
- Monitoring a transient pressure/flow/level signal for the entire cycle
  instead of latching "established once this cycle".
- Releasing an alarm on the reset button without checking that the fault source
  has disappeared.
- Converting a jog function to self-holding "for consistency"; jog is
  intentionally hold-to-run.
- Forgetting `M09`/`M30` on coolant, chip conveyor, air-blast, or auxiliary
  pump outputs.
- Putting the oil cooler on `M30`/emergency-stop in the same way as coolant;
  the oil cooler may need to keep running after the spindle stops.
- Treating a single machine's use of rising-edge buttons, compare blocks, or
  non-latching alarms as an editor rule.
- Putting `TIM`/`CNT*` in `actions` when it must run **before** the coil:
  `actions` are parallel outputs; a timer/counter series block belongs in
  `condition.gate`. `MOV`/arithmetic/logic are output instructions and stay
  at the rightmost column in `actions`.

The full anti-pattern list is in
`references/panming/upstream-SKILL.md` and
`references/panming/project-conventions.md`.

## Useful commands

```powershell
python $LadCli inspect .\file.lad
python $LadCli inspect .\file.lad --program 7        # one subprogram only
python $LadCli inspect .\file.lad --network N0016    # one network candidate
python $LadCli discover "D:\path\to\MB_or_SB_backup"  # where are the files?
python $LadCli lint .\file.lad                       # static rule checks
python $LadCli crosscheck --delivery "D:\path\to\backup"
python $LadCli lookup C6
python $LadCli lookup "润滑"                          # falls back to the knowledge base
python $LadCli zhconv "主轴润滑压力不足"              # simplified -> traditional
python $LadCli build .\plan.json .\new.lad
python $LadCli patch .\source.lad .\change.json .\patched.lad
python $LadCli remap .\source.lad .\mapped.lad --mapping-file .\mapping.json --expected-sha256 <sha256>
python $LadCli validate .\file.lad
python $LadCli diff .\before.lad .\after.lad
python $LadCli open .\file.lad
```


`lookup` searches the bundled 602-address C/S/R index by exact address or
keyword; when nothing matches it falls back to full-text search of
`references/`, so工艺词（润滑、刀库、安全门）也能定位到章节。It does not replace
`inspect` or a reviewed point table.


## Delivery discovery

A machine backup has a fixed shape: MB backups keep everything at the root
(`Ladder/cnc.lad`, `ParameterExt/paramext.pxt`), while SB backups mirror the C
drive (`DiskC/OpenCNC/Ladder/CNC.LAD`, `DiskC/OpenCNC/Res/paramext.pxt`,
`DiskC/OCRes/<lang>/String/ParamExt_<lang>.Xml`). `discover` reports what a
directory contains; `crosscheck --delivery` uses the same detection to fill in
`--pxt`, `--param-xml`, `--alarm-xml` and `--io` automatically.

When only a single `.lad` was copied out of the machine, pass the file path
directly and give the companion files explicitly. See
`references/delivery-layout.md` for the full path tables and the pitfalls
(`IoMap_Customer.xml` is a port map, not a point table; `ParamExt_RBit_*.xml`
is a different parameter set).

## Cross-file checks

`crosscheck` answers the four questions that otherwise need hand-written
scripts for every delivery:

1. **parameter ↔ ladder** — parameters that exist in `paramext.pxt` but are
   never read by the ladder (or the reverse);
2. **language ↔ language** — live `ParamExt_CHS/CHT/COM.xml` entry differences,
   with commented-out entries excluded;
3. **alarm bit ↔ text** — bits the ladder writes that have no `AlarmPLC_*.xml`
   entry (R44~R49 are alarms, R590/R591 are hints);
4. **IO table ↔ ladder** — points that only exist on one side.

`lint` covers the anti-patterns that the parser cannot reject: duplicate
coils, `S` used as a coil, one I/O point reused across many networks,
out-of-range indices, and simplified-Chinese comments that would render as
question marks under cp950.

## Knowledge routing

| Need | Read |
|---|---|
| Signal direction, scanning, cause/effect order, M/S/T, E-stop, HOME/JOG | `references/plc-principles.md` |
| Address class, C/S/R tables, permissions | `references/panming/address-map.md` |
| Exact address lookup | `python $LadCli lookup <address>` |
| Contact/coil/timer/counter/compare/flow grammar | `references/panming/element-grammar.md` |
| 12 reusable circuits | `references/panming/patterns.md` |
| Lubrication/hydraulic/chip/coolant/tool magazine/M code | `references/panming/function-library.md` |
| Field conventions and program skeleton | `references/panming/project-conventions.md` |
| Comment encoding | `references/panming/comment-encoding.md` |
| Compact binary layout | `references/panming/lad-format.md` |
| R512~R1023 permissions | `references/panming/R512-R1023-权限表.md` |
| Full opcode/format appendix | `references/panming/TECHNICAL.md` |
| Native plan/change workflow | `references/workflow.md` |
| MB/SB/package 备份的固定目录结构 | `references/delivery-layout.md` |
| I/O、A、R 资源盘点与人工确认 | `references/resource-planning.md` |
| 注释分级：什么必须写、什么不必写 | `references/comment-policy.md` |
| Confluence 二次验证与离线降级 | `references/confluence-verification.md` |


## Native setup

The SDK first checks standard C-drive install paths and bundled native folders.
If they are absent, it performs a bounded search on other local fixed drives
for `LadDLL.dll` / `MLCEdit.exe` and caches discovered paths under
`%LOCALAPPDATA%\syntec-lad\`. Set these only to force a specific installation:

```powershell
$env:SYNTEC_LAD_DLL = 'C:\path\to\LadEditor\LadDLL.dll'
$env:SYNTEC_LAD_EDITOR = 'C:\path\to\LadEditor\MLCEdit.exe'
```

Native validation requires Windows, a 32-bit `LadDLL.dll`, and .NET Framework
4.x (`csc.exe`). The SDK builds its own x86 helper on first use. The parser and
most CLI commands work without LadEditor.

## Third-party knowledge

The engineering knowledge under `references/panming/` is adapted from the
MIT-licensed `panming/syntec-plc-ladder` project at commit
`29cde41df688055f11fb7b33a5db782b92c7e4d7`. Keep
`references/panming/LICENSE` and `THIRD_PARTY_NOTICES.md` when redistributing.
The upstream material is a secondary engineering source, not an official
Syntec manual.

## References

- `references/workflow.md` for plan/change examples, hash-pinned patching,
  remapping, and delivery checks.
- `references/knowledge-map.md` for routing and source hierarchy.
- `references/address-notation.md` for short/canonical address conversion.
- `syntec_lad/schema/lad-plan.schema.json` and
  `syntec_lad/schema/lad-change.schema.json` for exact JSON fields.
- `examples/demo.plan.json` and `examples/mvp.plan.json` as format fixtures,
  not machine-ready logic. Their addresses are placeholders.
