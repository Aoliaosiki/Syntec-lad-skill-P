# 原生 plan 写法：先化简，再写 JSON

> 一句话结论：`syntec-lad-plan/v1` 是可审阅的工程描述，不是把口头需求
> 直接翻译成 DNF 的草稿。先判断哪些条件是公共许可、哪些是不同分支的
> 触发源，再决定 `all`、`any`、`actions` 和 `prefix/branches`。

本文只使用 SDK 的原生 plan JSON。`panming/patterns.md` 等资料里的简写或
`add_rung` 语法不是 plan 格式；借用结构时必须重新展开成标准 JSON。

## 证据口径

- **手册**：厂商资料明确写出的元件语义、权限或接线约束。
- **编辑器/原生实测**：已在 MLCEdit/LadEditor 或 LadDLL 中回读、语法检查。
- **现场约定**：用于提高交接可读性，不代表控制器强制要求。
- **推断**：尚未经本轮资料或原生验证，只能作为待确认建议。

所有示例的 `I/O/A/R/TM/CT/C/S` 地址和预置值都是占位，不能直接套到现场。

## 1. 先画逻辑，再选 JSON 形状

按以下顺序判断：

1. **同一动作有多个触发源吗？** 有则写进同一条 network 的 `any`。
2. **多个动作的触发条件完全相同吗？** 有则放进同一 `actions` 数组。
3. **不同动作共享一串前置条件吗？** 前置部分写 `prefix`，不同的后续条件
   和动作写 `branches`。
4. **是否存在“上一行驱动一个普通 OUT，下一行只用该 OUT 再驱动输出”的
   纯搬运？** 没有扫描间隔、流程分支或外部写入时，合并到上一行。
5. **最后才检查是否需要拆分 network。** `condition.gate`、`JMP/JSR/MSG`
   和执行顺序是拆分的边界，不为了画面好看强行合并。

不要把所有 DNF 都当成错误。动作不同、状态机顺序不同、复位条件不同或
含 `gate` 时，保持展开可能是最清楚的写法。只消除**逻辑等价且会重复
画触点**的公共部分。

## 2. 同动作：公共许可只画一次

错误形状：同一动作被拆成两条，公共条件重复：

```json
{
  "condition": {
    "any": [
      {
        "all": [
          {"contact": "I010"},
          {"contact": "I011"},
          {"contact": "C036", "normally": "closed"}
        ]
      },
      {
        "all": [
          {"contact": "A200"},
          {"contact": "I011"},
          {"contact": "C036", "normally": "closed"}
        ]
      }
    ]
  },
  "actions": [{"op": "OUT", "operand": "A201"}]
}
```

推荐形状：公共许可放到 `any` 外面：

```json
{
  "comment": "运行保持",
  "condition": {
    "all": [
      {"contact": "I011"},
      {"contact": "C036", "normally": "closed"},
      {
        "any": [
          {"contact": "I010"},
          {"contact": "A200"}
        ]
      }
    ]
  },
  "actions": [{"op": "OUT", "operand": "A201"}]
}
```

`plan-lint` 对可等价压缩的重复形状报 `condition_not_factored`，并给出
`suggested_condition`。先核对建议是否保留原有互锁，再手工采纳；工具不会
自动改写计划。

## 3. 同条件多动作

同一个触发条件驱动多个普通输出或计时器时，不要复制条件。例如工位到位时
输出状态位，同时启动该步骤的超时计时器：

```json
{
  "comment": "工位到位及超时",
  "condition": {
    "all": [
      {"contact": "I020"},
      {"contact": "I021"}
    ]
  },
  "actions": [
    {"op": "OUT", "operand": "A030"},
    {
      "op": "TIM",
      "timer": "TM020",
      "unit": "100ms",
      "preset": "#00010"
    }
  ]
}
```

生成器会在动作列前画一条母线，各动作上下并联。`JMP/JSR/MSG` 有流程语义，
不能塞进共享动作母线；`PLF/PLS` 有边沿语义，也不要仅因为动作名相近就合并。
不要把同一个条件拆成“先 `OUT A030`，以后再单独写 `A030 → TIM TM020`”两条
镜像网络；如果 `A030` 只有一个写入者，中间也没有读取 `TM020`、改写
`R0100` 等顺序依赖，计时器就应和状态线圈并联在同一网络。只有计时器要
作为门槛等待完成后再允许右侧输出时，才使用 `condition.gate`。

## 4. 不同动作共享前缀

训练程序中常见的形状是：

```text
A020 ∧ A023 ∧ ¬I000 → C006
A020 ∧ A023 ∧ ¬I001 → C008
```

以前只能拆成两条 network，前缀会被重复。现在写一条共享前缀网络：

```json
{
  "comment": "XY 回原点",
  "prefix": {
    "all": [
      {"contact": "A020"},
      {"contact": "A023"}
    ]
  },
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

语义是每个支路都计算 `prefix AND branch.condition`。生成时 `prefix` 只画
一次，在它右侧分成多条支路；每个 branch 保留自己的条件和动作母线。

使用条件：

- `prefix` 是两条以上相邻支路真正共享的前置条件，不是为了隐藏不同语义；
- `branches` 中每条都必须有非空 `actions`；
- 不支持 `layout=expanded`，共享前缀不能被展开复制；
- `prefix` 和 branch 条件相加后仍要满足动作列的宽度限制；
- 需要按扫描顺序插在两条支路之间的步骤、`gate` 或流程动作，不要跨过它们
  强行共享前缀。

`plan-lint` 对相邻、纯串联、共享公共项但动作不同的网络给
`shared_prefix_split_network` 提示。它是建议，不是自动重写。

## 5. 启保停：先区分启动源与持续许可

```json
{
  "comment": "油泵运行保持",
  "condition": {
    "all": [
      {"contact": "I011"},
      {"contact": "C036", "normally": "closed"},
      {
        "any": [
          {"contact": "I010"},
          {"contact": "A200"}
        ]
      }
    ]
  },
  "actions": [{"op": "OUT", "operand": "A200"}]
}
```

这里把“启动或自保持”作为 `any`，把真正持续有效的“模式许可、急停/停止”
作为公共 `all`。停止触点的常开/常闭必须与现场接线一致，不能只看按钮名称推断。

**不是所有启动时出现的条件都能外提到自锁外面。** 按下按钮的边沿、`S029`
M 码读取窗口、`R1=当前M码` 比较、一次性完成脉冲都只属于启动支路。若把它们
放到公共 `all`，线圈会随着启动源消失而断开，画面像自锁，实际不是：

```text
错误：S029 ∧ R1=#50 ∧ (A500 ∨ I110) → A500
结果：S029 一断，A500 就掉；这不是跨 M 码保持。

正确自锁（停止/许可持续有效）：
      (A500 ∨ (S029 ∧ R1=#50 ∧ I110)) ∧ ¬停止/复位 → A500
                        └────────启动支路────────┘
```

固定 M 码程序还应把译码和过程状态分开，不要让译码位自身自锁：

```text
译码：S029 ∧ R1=#50 → A103
过程：A500 = (A500 ∨ (A103 ∧ I110)) ∧ ¬停止/复位
```

只有规格明确要求“状态随 M 码读取窗口一起结束”时，才使用 M 码作用域状态；
这时也应先译码，再由明确的译码条件控制状态，不能把它当成长期自锁。
`plan-lint` 的 `condition_not_factored` 只对逻辑等价的公共项给建议；如果动作是
`OUT` 自身且公共项是 `S029`，先按上述方式拆分，绝不能把启动源提到自锁外面。
`self_hold_gated_by_mcode` 会阻断“`S029` 串住全部自保持支路”的计划。

## 6. 定序：TIM/CT 进 `gate`，MOV/算术留最右侧

```json
{
  "comment": "计时完成输出",
  "condition": {
    "all": [
      {"contact": "A203"},
      {"contact": "I041"},
      {"contact": "C036", "normally": "closed"},
      {
        "gate": {
          "op": "TIM",
          "timer": "TM010",
          "unit": "100ms",
          "preset": "#00030"
        }
      }
    ]
  },
  "actions": [{"op": "OUT", "operand": "O041"}]
}
```

- `TIM`/`CNT*` 可以由左侧条件驱动，并在完成时把导通传给它右侧的条件/输出。
- `MOV`、`ADD/SUB/MUL/DIV/AND/OR/XOR` 是输出动作，只能写进 `actions`，且
  位于动作列最右侧。
- `condition.gate` 有执行顺序，不能复制到多个 DNF 分支，也不参与自动合并。
- 若需要等待完成的触点继续驱动别的 network，先完成定时/计数，再用
  `TMxxx`/`CTxxx` 触点拆到后续 network。

## 7. M 码：固定框架优先，不自行改成等价状态机

新 M 码程序固定使用 `A000/A050/A051/A070 + C038=A050` 大框架。
译码是一条 `S029` 公共前缀 + `R1` 并联比较，直接 `OUT` 到各 M 译码位；
不要把 `S029` 先变成 `PLS A001`，也不要把译码位跨 M 码锁存。
`mcode-patterns.md` 给出唯一完整的固定结构。

化简只能提公共触点、合并同动作并联条件，不能改变固定状态地址、删掉
`S029/R1` 直接译码、把非等待 M 写入 `A070`，或改写 `A050/A051/C038`
的连接。旧程序的 `A308/A309/A310`、四旗标和单机 `A052/A101/A188` 分支
只能读图/兼容，不能生成到新程序。

下面的公共前缀形状只演示译码，**不是完整 M 码方案**。完整计划仍必须包含
固定 `A070`、`A050`、`A051` 和 `C038` 四条网络，并由真实完成信号退出等待。

```json
{
  "comment": "M码译码",
  "prefix": {"contact": "S029"},
  "branches": [
    {
      "condition": {
        "compare": {
          "relation": "=",
          "value": "R0001",
          "other": "#00008"
        }
      },
      "actions": [{"op": "OUT", "operand": "A108"}]
    },
    {
      "condition": {
        "compare": {
          "relation": "=",
          "value": "R0001",
          "other": "#00009"
        }
      },
      "actions": [{"op": "OUT", "operand": "A109"}]
    }
  ]
}
```

完整固定骨架和可直接改名的 JSON 结构见 `mcode-patterns.md` 第 3、5 节。生成前先
运行 `plan-lint`；`mcode_decode_without_s029`、
`mcode_wait_without_c38`、`mcode_c38_forced_on` 或
`mcode_state_machine_missing`、`mcode_c38_driven_by_decode`、
`mcode_fixed_framework_missing` 都会阻断 `build`。

## 7.1 回原点：启动沿与连续 C 位分开

一键回零按钮可以使用 `PLS` 或置位流程状态，**但 `C006/C008/C010` 不可用
`PLS`**。它们表示“请求该轴继续 JOG/HOME”，在对应 `S016/S017/S018` 完成前
保持。错误和正确形状：

```text
错误：I069 → PLS C010
      下一扫描 C010 已断，Z 轴只收到一个扫描的寸动脉冲。

正确：I069 → PLS A050              # 只启动一次流程
      A020 ∧ ¬S018 → OUT C010      # 运动期间保持
      S018 → 锁存 Z 完成
      超时/急停/复位/全部完成 → 清流程，C 位随之断开
```

`C079/C080/C081` 是 HOME DOG 输入旗标，不是回零启动按钮。

## 8. 镜像 network：只在等价时并入上一行

下列写法在“上一行普通 OUT 驱动 `A202`、没有其它写入、没有中间流程变化”
时才属于冗余镜像：

```json
[
  {
    "condition": {"contact": "I030"},
    "actions": [{"op": "OUT", "operand": "A202"}]
  },
  {
    "condition": {"contact": "A202"},
    "actions": [{"op": "OUT", "operand": "O030"}]
  }
]
```

推荐把 `O030` 直接并入上一行 `actions`。但以下情况不能合并：

- 上一行用 `SET/RST`，下一行的 `A202` 可能保持旧功能状态；
- 两行之间有任何流程、跳过、停止或异步改写；
- `A202` 有第二个写入者；
- 下一行使用 `PLS/PLF` 等边沿动作，合并会改变触发语义；
- 合并后条件宽度超过共享动作母线。

`plan-lint` 只在“上一行 OUT、下一行单常开触点、唯一写入者、动作安全且
宽度允许”时报 `redundant_mirror_network`，其中安全动作包含 `TIM/CNT`。
状态输出后面隔了若干网络才写同状态计时器的形状，在满足“状态位唯一写入、
中间不读取或改写被搬运动作的依赖、没有 gate/流程边界、宽度允许”时另报
`parallel_timer_mergeable`，提示把计时器并回状态输出的 `actions`。

## 9. 批注与资源：图上短，说明长

网络 `comment` 的第一行只写短标题（建议不超过 20 字），例如
`XY 回原点`、`油泵保持`、`M08 冷却液脉冲`。把点位占位、现场改写条件、
完整职责和交接说明放到：

- `resources[].symbol`：4~10 字名词短语，生成 type-4 元件短批注；
- `resources[].purpose`：这个点何时动作、何时断开；
- `resources[].note`：选配差异、条件 Pr、豁免理由；
- 程序 `comment` 的后续行：职责、调用条件、互锁和参数清单。

`resources` 只有 `symbol` 时会生成图上短批注；`purpose` 和 `note` 会合并为
同一条 type-4 长说明。长说明不必重复写进每个网络批注。

## 10. 写完 plan 的固定检查

```powershell
python $LadCli plan-lint .\plan.json
python $LadCli build .\plan.json .\generated.lad
python $LadCli validate .\generated.lad
python $LadCli lint .\generated.lad
python $LadCli comments .\generated.lad
```

修改现有 `.lad` 时，把同样的网络写法放进 `syntec-lad-change/v1` 的
`operations[].networks`；`plan-lint` 会复用条件因式分解、网络形状、镜像、
批注和资源检查。最终仍必须看 `validate` 的原生结果，不能以 JSON 合法或
Python 回读通过代替 LadDLL 语法检查。

## 11. 云端资料怎么参与判断

当 agent 能连接 Confluence 时，先按 `confluence-verification.md` 读取对应
元件、M 码、轴或现场约定页面，并核对版本/适用机型，再决定是否采纳到
skill 或具体 plan。冲突时优先级是：原生 LadDLL/实测 > 官方手册 > 现场
约定 > 单机习惯 > 模型推断。无法联网时，交付说明必须明确写
`未联网云端验证`，并说明哪些结论只来自本地资料或推断。
