# Syntec `.lad` 修改工作流

本参考用于需要修改现有梯形图、生成新梯形图、批量重映射地址或排查原生
校验失败时。Skill 的强制安全规则仍以 `SKILL.md` 为准。

## 0. 写计划前先过知识门

不要凭记忆猜地址类别或工艺结构。先按任务读取最小必要的知识文件：

- **信号方向、扫描/边沿语义、因果顺序、急停、M/S/T、JOG/HOME：
  `plc-principles.md`**。任何流程/状态机/安全逻辑在写 JSON 前先过本页。
- 地址类别、权限、C/S/R 含义：`panming/address-map.md`
- R 分区、保持、位存取、条件 Pr、`@`/`R@R` 映射：`register-map.md`
- 精确地址：`python $LadCli lookup C6` 或
  `panming/address-index.md`
- 元件语法：`panming/element-grammar.md`
- 常用回路：`panming/patterns.md`
- 原生 plan 写法、化简与共享前缀：`plan-patterns.md`
- 润滑/液压/排屑/刀库/M 码：`panming/function-library.md`
- M 码固定 `A000/A050/A051/A070` 框架与等待型时序：`mcode-patterns.md`
- 现场约定和注释：`panming/project-conventions.md`
- 短地址与 SDK 规范地址：`address-notation.md`

如果知识文件给出的是真机示例，只复用结构，不复用它的具体 I/O、寄存器、
定时器、预置值或互锁关系。缺失值必须向用户确认。

三条不能靠“化简”删掉的语义：

- 急停必须是 `现场安全输入 → C036 → CNC 未就绪 → PLC 未就绪锁存/报警` 的
  因果链，不能把急停与未就绪画成两个互不依赖的并联动作。
- 回零按钮/流程只需启动一次，但 `C006/C008/C010` 是连续寸动电平；运动阶段
  必须保持，完成 `S016/S017/S018`、超时、复位或急停时撤销。禁止 `PLS C6`。
- 新 M 码程序固定按 `A000/A050/A051/A070 + S029/R1 + C038=A050` 写。
  不能只比较 `R1` 直接驱动输出，不能自行换成四旗标或其它等价状态机，
  也不能用无状态常 ON 的 `C038` 冒充完成。

## 1. 只处理原生 `.lad`

`.lad` 是二进制记录容器。不要用文本编辑器直接修改，也不要把 `.il`、PDF、
BMP 或编辑器截图当作生成输入。已有文件必须先读取真实记录边界和哈希，
不能根据截图行号猜测。

## 2. 先检查

```powershell
python $LadCli inspect .\source.lad --json --output .\source.inspect.json
```

确认以下字段：

- `source.sha256`：后续 `syntec-lad-change/v1` 的 `base_sha256`
- `source.encoding`：`gb2312`、`gb18030` 或 `big5`
- 程序边界与子程序调用关系
- 每个 network candidate 的 `record_start`、`record_end`、`sha256`、`preview`
- 目标网络之前的注释记录，以及是否跨物理记录
- `integrity.issues` 是否为空

`inspect --output` 不得指向输入 `.lad`，SDK 会拒绝这种覆盖。

需要独立交叉检查时，还可以直接运行 `tools/lad_parser.py`：

```powershell
python .\tools\lad_parser.py .\source.lad --no-write
```

该解析器只读，不会修改 `.lad`，适合比较记录数、注释数和摘要哈希。

## 3. 新建文件：`syntec-lad-plan/v1`

适用场景：从零生成主程序或普通子程序，不修改现有文件。

顶层字段：

```json
{
  "schema": "syntec-lad-plan/v1",
  "encoding": "gb2312",
  "machine": {"pr17": 2, "axis_data_unit": "blu"},
  "variables": [],
  "programs": []
}
```

`programs` 至少包含一项。`MAIN` 是主程序；普通子程序名必须为 1 到 6 位
字母或数字。普通 network 必须包含 `actions`，可选 `condition` 和
`comment`；共享前缀但动作不同的结构写 `prefix` + `branches`，不能与
`condition/actions` 混用。

子程序的 `comment` 不是长篇说明：第一行是 LadEditor 程序树标题，必须是
`【分类】-短主题`（建议 ≤20 字，不带序号和句读）；从第二行起才写职责、
调用条件、互锁、参数和 I/O。`LAB` 名只写 `1`、`MAG1` 这类 1~6 位 ASCII
代号。`plan-lint` 会检查标题缺失、过长、带序号、含句读、缺分类前缀，
以及非法 `LAB` 名。完整规则见 `references/subprogram-naming.md`。

`layout` 可写在计划顶层或 network 上：

- `auto`（默认）：直接按原始 `all`/`any` 树排布。`all` 从左到右串联，
  `any` 上下并联并在左右画母线；嵌套并联块共用公共前缀/后缀，尾部串联
  只写一次。例如
  `A040 ∧ (A012∨A013) ∧ (S069∨R075.00) ∧ A031 ∧ A051 ∧ R044.05`
  生成 2 行，而不是展开成 4 行重复公共条件。
- 外层 OR 同样按树排布。例如
  `(A040 ∧ (A012∨A013) ∧ (S069∨R075.00) ∧ ¬A031) ∨ (A043 ∧ ¬A044)`，
  再串联 `A051 ∧ ¬R044.05`，生成 3 行而不是 5 行；`A043/¬A044` 从下方
  并入 `A051` 前的母线。
- `expanded`：0.3.1 的“一个 DNF 项一行”布局，用于对照或回退。

- 同一条件驱动多个动作时，全部写进同一个 network 的 `actions` 数组：
  生成器只画一次条件，并在动作列前加一条竖直母线，各动作上下并联；
  不会为了每个线圈把整组条件重复一遍。`lint` 会对相邻且条件完全相同的
  网络给出 `mergeable_condition` 警告。
- 生成前先跑 `plan-lint`。它把条件规范化成 DNF 后比较，所以触点顺序不同、
  `A∧(B∨C)` 与 `(A∧B)∨(A∧C)` 这类展开写法不同、以及两个相邻的无条件
  网络，都会被识别为可合并。1 格线圈与 2 格定时器/计数器/流程指令可以
  共用一条动作母线：母线在第 8 列，线圈前保留第 8 列 LINE。只有条件本身
  已经占满第 8 列时才会报 `mergeable_condition_too_wide` /
  `mixed_action_too_wide`，此时缩短串联条件或保留多个 network。
  `JMP`/`JSR`/`MSG` 不能与其它动作共用母线，`plan-lint` 会报
  `flow_action_not_mergeable`。
- `build` 默认执行同一套等价判断，把可合并的相邻 network 自动并成一个，
  并打印 `normalized: merged N adjacent network(s)`；含 `condition.gate`
  的网络有执行顺序，不参与自动合并。`--no-normalize` 关闭自动合并；
  `--strict` 把所有 warning 也当作阻断。
- 同一个动作由多个条件触发时，不要拆成多条 network；写进一条 network 的
  `any`，公共前缀只画一次。例如
  `A381 ∧ (A370 ∨ A365) → MOV R6010 R6011`：
  `{"all": [{"contact": "A381"}, {"any": [{"contact": "A370"},
  {"contact": "A365"}]}]}`。相邻两条 network 驱动同一动作但条件不同，
  `plan-lint` 会报 `same_action_split_network`。
- 不同动作只是共用前缀时，不要把它硬塞进普通的 `condition` + `actions`，
  也不要擅自新增中间继电器。可以改用 `prefix` + `branches` 网络：
  `prefix` 只画一次，
  每个 branch 保留自己的条件和动作；只有相邻、顺序连续且前置条件确实
  相同时才能这样写。若中间有流程或执行顺序差异，保持多个 network。
  例：
  ```json
  {
    "prefix": {"all": [{"contact": "A020"}, {"contact": "A023"}]},
    "branches": [
      {
        "condition": {"contact": "I000", "normally": "closed"},
        "actions": [{"op": "OUT", "operand": "C006"}]
      },
      {
        "condition": {"contact": "I001", "normally": "closed"},
        "actions": [{"op": "OUT", "operand": "C008"}]
      }
    ]
  }
  ```
- 写 network 前先按 `plan-patterns.md` 化简逻辑。`plan-lint` 除跨 network
  合并外还会检查：
  - `condition_not_factored`：并联项重复同一组串联条件，可提到 `any` 外；
  - `redundant_mirror_network`：上一行普通 OUT 驱动一个中间位，下一行只
    搬运用它驱动安全动作；唯一写入者且宽度允许时建议并入上一行；
  - `shared_prefix_split_network`：相邻、动作不同但共享前置项，可改
    `prefix` + `branches`；
  - `network_comment_not_concise`：网络批注第一行写成现场长句；
  - `network_shape_invalid` / `prefixed_layout_not_supported`：两种 network
    形状混用、`branches` 缺项或共享前缀错误使用 `expanded`。
  这些提示不会自动改 plan；确认逻辑等价后再人工修改。

两种模式逻辑等价；`auto` 的回落顺序是树形布局 → 笛卡尔积因式分解 →
`expanded`。

支持的条件形态：

- `{"contact": "I000"}`：常开触点
- `{"contact": "I001", "normally": "closed"}`：常闭触点
- `{"all": [condition, ...]}`：串联
- `{"any": [condition, ...]}`：并联
- `{"always": true}`：无条件
- `{"compare": {"relation": "=", "value": "R0001", "other": "#00005"}}`
- `{"gate": {"op": "TIM", "timer": "TM010", "unit": "100ms", "preset": "#00050"}}`：
  串联在通路中间的计时器/计数器。只支持 `TIM` 和 `CNT*`。
  功能块由左侧条件驱动，定时/计数完成时才导通右侧负载。
  例：`A180 ∧ ¬I022 ∧ TIM TM100 ∧ ¬S032 ∧ ¬C036 → OUT R0045.08`。
  `MOV`、`ADD/SUB/MUL/DIV/AND/OR/XOR` 是输出指令，必须放在 `actions`
  的最右侧，不能写进 `gate`。
  `gate` 有执行顺序：不展开、不复制、不自动合并；放不下时直接报
  `gate_condition_too_wide`，只能在 `LDT/LDTI/LDC/LDCI` 触点处拆 network。

支持的普通动作：

- 线圈：`OUT`、`OUTI`、`PLS`、`PLF`、`SET`、`RST`
- 定时器：`TIM`，必须提供 `timer`、`unit`、`preset`
- 计数器：`CNTUP`、`CNTDN`、`CNTRESET`，必须提供 `counter` 和适用的
  `preset`
- 流程：`JMP`、`JSR`、`MSG`
- 数据：`MOV`、`ADD`、`SUB`、`MUL`、`DIV`、`AND`、`OR`、`XOR`


`actions` 里的多个动作是**并联输出**，共用左侧条件。计时器/计数器要
驱动右侧线圈或数据指令时，写进 `condition.gate`；`MOV`、算术和逻辑块
始终作为最右侧的末端输出。若遇到历史写法 `MOV → TIM → OUT`，拆成两条
同条件 network：一条 `actions` 写 `MOV`，另一条用 `TIM` gate 驱动 `OUT`。

`LAB`、`RTS`、`END` 由程序结构生成，不应作为普通动作手工拼接。`JMP` 和
`JSR` 的目标必须是已声明的普通子程序名；不调用 `MAIN` 或未声明的局部
`LAB`。`CNTRESET` 不接受非零预置值。

**硬性禁止 PLC 轴动作。** 正式版不得生成、拼接、手改、patch 写入或以任何
方式注入 `AX MOVE` / `AX RUN` / `AX STOP`，也不得绕过门禁。轴运动一旦出错
可能导致撞机、设备损坏或人身伤害；正式版不校验轴配置、轴群状态和宏合同，
不存在“安全使用”的路径。收到轴需求时停止写入，并说明本版不提供轴生成。

格式样例见 `examples/demo.plan.json` 和 `examples/mvp.plan.json`。其中的
地址和预置值全部是占位示例。

`resources[].symbol` 是图上短名。`build` 会把 `symbol` + `purpose/note`
生成成 type-4 元件批注，因此接口点不需要再在 `variables` 里重复登记；
已有 `plan.variables` 优先。`purpose` 写清何时驱动/断开，`note` 写选配、
条件 Pr 或豁免理由，不要把整段说明塞进 network 的第一行。

生成并校验：

```powershell
python $LadCli plan-lint .\plan.json
python $LadCli build .\plan.json .\generated.lad
python $LadCli build .\plan.json .\generated.lad --strict
python $LadCli validate .\generated.lad
python $LadCli lint .\generated.lad
python $LadCli comments .\generated.lad
```

只有 Python 回读和 LadDLL 原生校验都通过后，命令才会输出成功状态。


## 4. 修改现有文件：`syntec-lad-change/v1`

适用场景：围绕已检查出的完整网络记录范围做插入、替换或删除。

顶层字段：

```json
{
  "schema": "syntec-lad-change/v1",
  "base_sha256": "<source.sha256>",
  "operations": []
}
```

每个操作都必须带目标范围的 `expected_sha256`：

```json
{
  "op": "replace",
  "record_start": 19,
  "record_end": 26,
  "expected_sha256": "<candidate.sha256>",
  "networks": [
    {
      "condition": {"contact": "I010"},
      "actions": [{"op": "OUT", "operand": "O010"}]
    }
  ]
}
```

支持的操作：

- `insert`：按 `at_record` 插入，或按 `record_start`/`record_end` 加
  `position: before|after` 插入
- `replace`：替换完整记录范围
- `delete`：删除完整记录范围

应用：

```powershell
python $LadCli patch .\source.lad .\change.json .\patched.lad
```

SDK 会拒绝以下情况：

- `base_sha256` 或 `expected_sha256` 过期
- 目标跨网络/注释边界
- 目标包含 `LAB`、`RTS`、`END`、`FEND` 等结构行
- 多个操作范围重叠
- 只选中跨多个物理记录的注释块的一部分

成功后只会改变目标记录，未修改记录保持原始字节。

`change.resources` 中带 `symbol` 的新接口地址会在 patch 后追加缺失的
type-4 元件批注；文件里已经存在的同地址批注不会被覆盖。修改网络前同样
先跑 `plan-lint`，因为 change 会复用条件因式分解、镜像、共享前缀、批注
和资源检查，而不是只看地址权限。

## 5. 批量重映射地址

当用户提供明确的源到目标映射时：

```powershell
python $LadCli remap .\source.lad .\mapped.lad `
  --mapping-file .\mapping.json `
  --expected-sha256 <source.sha256> `
  --report .\mapped.report.json
```

`mapping.json` 是扁平 JSON 对象：

```json
{
  "I000": "I400",
  "O010": "R330.00"
}
```

重映射是同步替换，不会发生 `I000 -> I400 -> R999` 的级联。加
`--require-all-sources` 可要求每个源地址都实际出现在梯形图操作数中。
执行前仍须确认用户给出的目标地址合法，SDK 不会替用户选择地址。

## 6. 交付检查

独立的解析校验：

```powershell
python $LadCli validate .\output.lad
```

差异检查：

```powershell
python $LadCli diff .\source.lad .\output.lad --context 20
```

最终报告至少包含：

- 输入和输出绝对路径
- 输入/输出 SHA256 与记录数
- 原生校验 `error_count == 0`
- 修改的记录范围及关键指令预览
- 是否创建 `.bak`，是否处理同名 `.LC`
- 任何被跳过或无法验证的项

## 7. 原生校验配置

```powershell
$env:SYNTEC_LAD_DLL = 'C:\path\to\LadEditor\LadDLL.dll'
$env:SYNTEC_LAD_EDITOR = 'C:\path\to\LadEditor\MLCEdit.exe'
```

也可以给命令传 `--dll`、`--checker` 或 `--editor`。Python 通常是 64 位，
不能直接加载 32 位 DLL；SDK 会用 .NET Framework `csc.exe /platform:x86`
构建并调用 `native/bin/LadSyntaxCheck.exe`。只有
`syntax_ret == 1` 且 `error_count == 0` 才算通过。

若缺少 `LadDLL.dll`、`csc.exe` 或 x86 辅助程序，不要静默跳过并宣称成功。
先修复环境，或明确告知用户只完成了 Python 解析校验。

## 8. 不支持的写入

首版不生成以下新逻辑或新记录：

- RS232
- Keyscan
- 文件系统
- 外部功能
- Coord/Tool
- FastPLC

遇到这些记录时只做只读检查或逐字节保留，不要尝试重新编码。

**硬性禁止 PLC 轴写入。** 正式版拒绝任何轴动作计划和轴记录写入；不得通过
手改 `.lad`、回填外部轴记录或绕过 `axis_not_supported` 的方式继续。轴运动
可能导致撞机、设备损坏或人身伤害，本版不提供轴写入能力。
