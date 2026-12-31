# Changelog

## 1.0.0 - 2026-12-31

### Changed

- 版本号升级至 `1.0.0`。


## 0.3.15p - 2026-12-21

### Fixed

- 修正 `condition_not_factored` 被机械用于自锁网络的歧义：持续许可/停止
  与 `S029`、`R1=M码`、按钮脉冲等一次性启动源分离，禁止生成
  `S029 & (X | start)` 形式的伪自锁。
- `plan-lint` 新增 `self_hold_gated_by_mcode`，阻断普通状态线圈被
  `S029` 串接后失去保持能力的写法。
- `plan-lint` 将镜像安全动作扩展到 `TIM/CNT`，新增
  `parallel_timer_mergeable`，提示把同条件的状态线圈与计时/计数动作并联。
- 修正示例程序中并非真自锁的条件，并补充 M 码握手、自锁和并行动作测试。


## 0.3.14p - 2026-12-16


### Fixed

- 修正 `demo.plan.json` / `resources.plan.json` 中并非真自锁的示例条件，
  并重新生成 `demo.lad`。

## 0.3.13p - 2026-12-15

### Fixed

- 修正 `condition_not_factored` 被机械用于自锁网络的歧义：文档现在明确区分
  “持续许可/停止”与 `S029`、`R1=M码`、按钮脉冲等一次性启动源，禁止把
  启动源提到 `(X | start)` 外面形成 `S029 & (X | start)` 的伪自锁。
- `plan-lint` 新增阻断规则 `self_hold_gated_by_mcode`：当普通 `OUT X` 的
  自保持支路全部被 `S029` 串接时，阻断生成并提示拆成“直接 M 译码位 +
  独立过程保持位”。同时不再对该网络给出会误导读模型外提 `S029` 的
  `condition_not_factored` 建议。
- M 码、PLC 扫描原理和 SKILL 硬约束同步补充“译码位不自锁、过程状态不串
  `S029/R1`”规则。
- `plan-lint` 的镜像安全动作纳入 `TIM/CNT`，并新增
  `parallel_timer_mergeable`：当状态线圈唯一写入、同状态计时/计数动作位于
  后续独立网络，且中间没有依赖读取/改写或 gate/流程边界时，提示把
  计时/计数动作并回状态网络的 `actions` 并联输出。
- SKILL、网络写法和扫描原理同步明确：同条件的状态线圈与超时计时器是
  并联输出，不应另起 `状态位 → TIM` 镜像网络；只有计时器需要阻塞右侧
  输出时才使用 `condition.gate`。

### Tests

- 新增预因式分解和原始 DNF 两种 `S029` 伪自锁用例，验证规则阻断且不会
  叠加错误的因式分解建议；验证 `S029` 只放在启动支路的真自锁不被误报。
- 新增状态输出与后续超时计时器的并联合并用例，覆盖紧邻镜像、安全跨行
  镜像、规范并行动作、依赖边界、宽度不足和多个写入者。

## 0.3.12p - 2026-12-15

### Added

- 新增 `references/plan-patterns.md`：用原生 `syntec-lad-plan/v1` JSON 说明
  启保停、同条件多动作、同一动作多触发源、共享前缀分支、定时门、M 码、
  镜像整理和批注/资源分层，并标明手册、原生实测、现场约定和推断口径。
- Plan network 新增 `prefix` + `branches` 形状。不同动作共享连续前置条件
  时可只画一次前缀，每个 branch 保留自己的条件和动作母线，且支持分支内部
  再嵌套 `any` 和并行动作。普通 `condition` + `actions` 形状保持兼容。
- `plan-lint` 新增 `condition_not_factored`，对可通过等价提公共项减少重复
  触点的条件给出 `suggested_condition`，只提示不自动改 plan。
- `plan-lint` 新增 `redundant_mirror_network`：上一行普通 OUT 驱动中间位、
  下一行只用该位搬运动作，且确认唯一写入、无 gate/流程/边沿风险时提示合并。
- `plan-lint` 新增 `shared_prefix_split_network`、`network_comment_not_concise`、
  `network_shape_invalid`、`prefixed_layout_not_supported`，覆盖新网络形状、
  批注简洁度和可共享前缀的可读性问题。
- `resources[].symbol` 现在由 `build` 编译成 type-4 元件短批注；
  `purpose/note` 组成同一记录的长说明，`plan.variables` 同地址项仍优先。
- `change.resources` 在 patch 后为缺失的地址追加 type-4 批注，不覆盖文件中
  已有同地址批注。
- 新增 `references/plc-principles.md`：从官方资料和实机样例蒸馏信号方向、
  扫描/边沿语义、因果顺序、急停链、`S029/R1/C038` M/S/T 握手、连续
  JOG/HOME C 位和 `TM/CT/JSR` 基础语义；生成任何新逻辑前强制阅读。
- `mcode-patterns.md` 补充等待型/非等待型的判定依据、主轴与夹刀示例和
  M+G 规则；明确 `C038` 必须由独立 MST 就绪状态驱动，不能拿译码请求位
  直接导通。
- 修正 M 码等待判定：是否等待由本机规格、实际完成条件和反馈点决定，
  不按 M 编号硬编码；移除 `plan-lint` 的 `WAIT_M_CODES` 固定名单，
  有 M 码译码但缺少 `C038` 握手时统一阻断。
- 将 M 码新程序规则收紧为项目固定大框架：`A000` 开机 PLS、一条 `S029`
  公共前缀加 `R1` 并联直接译码、`A070` 仅表示无等待型 M 码、固定
  `A050/A051` 状态式、`C038` 只由 `A050` 直接驱动；删除
  `S029 -> PLS A001`、四旗标、`A308/A309/A310` 等写法作为新程序推荐的
  口径，仅保留为旧机读图兼容资料。
- `plan-lint` 新增 `mcode_c38_forced_on`、`mcode_state_machine_missing`、
  `mcode_c38_driven_by_decode`、`mcode_fixed_framework_missing`，并把
  `mcode_decode_without_s029`、
  `mcode_wait_without_c38` 升级为阻断级 error。
- 急停写法修正为 `现场急停输入 → C036 → CNC 未就绪 → PLC 锁存/报警`
  的因果链；一键回零明确区分“按钮只启动一次”和 `C006/C008/C010`
  运动期间必须保持的连续命令电平。

### Changed

- `lint_change` 复用网络形状、条件因式分解、镜像、共享前缀、批注和资源
  检查，不再只检查地址权限；网络公共检查与完整 plan 使用同一实现。
- `plan-lint` 的分支检查、M 码/资源使用收集均适配新网络形状。
- 文档统一网络批注与资源批注的分层：图上第一行保持短标题，来源、占位、
  完整互锁和长解释写入 `resources.purpose/note`、程序批注或交付说明。

### Tests

- 新增共享前缀普通支路、分支内嵌套 `any` + 并行动作的原生 LadDLL 验证。
- 新增 resources type-4 生成、change 追加批注、条件因式分解、镜像网络、
  change 可读性复用和 P4 形状单测。
- 新增 M 码缺 `S029`、无状态 `C038`、由译码请求位反相驱动 `C038`、
  固定 `A000/A050/A051/A070` 骨架通过、缺少关键支路及替代状态机被阻断等
  测试。

## 0.3.11p - 2026-12-09

### Added

- Plan condition 新增 `gate`：允许 `TIM`、`CNT*` 串在通路中间
  （`{"all": [{...}, {"gate": {...}}, ...]}`），由上游条件驱动、
  定时/计数完成时导通下游负载。
- `MOV`、算术和逻辑块明确为输出指令：只能放在 `actions` 的最右侧。
  官方《PLC元件介绍》写的是“输入 ON 时执行搬移/运算”，不是“结果为真
  时输出 ON”；因此 `plan-lint` 对写进 `condition.gate` 的这类指令报
  `gate_action_not_allowed`，编译器直接拒绝。
- `plan-lint` 新增 `series_gate_in_actions`：提示 `actions` 里的多个功能块
  是并联输出，若要串联必须使用 `condition.gate`。
- `plan-lint` 新增 `same_action_split_network`：同一动作被拆成相邻两条
  network 时，提示合并为一条 `any` 条件，公共前缀只画一次。

### Fixed

- 含行内 `TIM`/`CNT*` 的整行现在可以直接用 plan 表达，不再需要拆成多条
  等价 network 才能删除末尾指令。历史写法 `MOV → TIM → OUT` 按语义拆成
  两条同条件 network：一条写 `MOV`，一条用 `TIM` gate 驱动 `OUT`。
- 含 `gate` 的网络禁止回退到 DNF/expanded 布局，避免功能块被复制或重排；
  超宽时报 `gate_condition_too_wide`。
- 含 `gate` 的相邻 network 不参与自动合并，防止执行顺序被改变。

## 0.3.10p - 2026-12-04

### Fixed

- `build` 现在默认先跑 `plan-lint` 门禁：`error` 一律拒绝生成；
  `program_title_missing`、`program_title_too_long`、`program_title_sentence`、
  `resources_missing` 也拒绝生成。确需绕过时加 `--allow-unverified`；
  `--strict` 把全部 warning 也当阻断。
- `build` 默认自动合并相邻且条件等价的 network，并打印
  `normalized: merged N adjacent network(s)`；`--no-normalize` 关闭。
  合并会保留后一个 network 的 comment，流程动作和超宽条件不合并。
- 完全省略 `plan.resources` 时新增 `resources_missing` 聚合警告；
  `syntec-lad-change/v1` 保持原有的宽松行为，不新增此警告。
- `lookup` 不再输出版本块的原始注释 marker，`换刀` 关键词
  路由优先指向换刀评审文档，并支持 `references/` 根目录下的知识文件。
- 修复 `references/panming/upstream-SKILL.md` 的 12 个失效相对链接。

### Tests

- 新增 `tests/fixtures/big5_sample.lad`（Big5，27 条记录，含跨 13 条记录的
  长注释）。真实样本测试在缺 `SYNTEC_LAD_SAMPLE` 时回落到该 fixture；
  默认跳过从 13 项降到 1 项，`patch` / `legacy` / `codec` / `lint` 在无
  真实样本时仍有覆盖。
- `examples/demo.plan.json` 与 `examples/mvp.plan.json` 补上 `resources`，
  示例本身通过新的资源门禁。


## 0.3.9p - 2026-11-26

### Added

- `references/mcode-patterns.md`：沉淀 `S029/R1/C038` 标准 M 码链路、
  等待/非等待分类、`C38` 常态 ON 与等待期间拉低的布尔式、`S030` 使用条件、
  M08/M09 与 M50/M51 真实样本拆解，以及超时/急停/复位检查表。
- `plan-lint` 新增 `mcode_wait_without_c38`：解码了等待型 M 码却没有任何
  `C38` 写入时，在生成前报警，避免 CNC 卡在当前单节。
- `plan-lint` 新增 `mcode_decode_without_s029`：比较 `R1` 解码 M 码但同
  网络没有 `S029` 时报警，提醒补读取旗标或人工确认总允许层。
- `plan-lint` 新增 `register_bitwise_overwrite`：同一计划里整字写 `Rn`、
  又登记了 `Rn.yy` 位地址时报警，提醒先做位级占用扫描。
- `references/subprogram-naming.md`：规定子程序 `LAB` 名、程序树标题和批注
  的分层写法，并记录两份真实机台备份的命名证据。
- `plan-lint` 新增子程序命名检查：`program_name_invalid`（error）、
  `program_title_missing`、`program_title_too_long`、
  `program_title_numbered`、`program_title_sentence`、
  `program_title_without_category`（warning）。
- `tests/test_plan_lint.py` 增加标题通过、多行批注、缺标题、长句、序号和
  非法 `LAB` 名的用例。

### Fixed

- M 码文档按官方 MSD 修正为 `A50` 就绪 / `A51` 执行 / `A70` 非等待直通；
  明确 `A050/A051/A052/A101/A188` 是单机案例结构，不是所有新代 PLC 的
  通用 C38 模板。原机 C38 支路必须逐字节保留。

### Changed

- M 码入口统一指向 `references/mcode-patterns.md`；上游
  `references/panming/function-library.md` §5 保留原文并加编者按，避免旧的
  “C38 只在完成瞬间给”表述被误用。
- `SKILL.md`、`README.md`、`references/comment-policy.md` 和
  `references/workflow.md` 明确：`comment` 第一行是程序树短标题，详细说明
  放到后续行或程序体头部，不再把整句职责写进标题。
- `syntec_lad/schema/lad-plan.schema.json` 为 `program.comment` 增加字段
  说明，编辑器提示与文档保持一致。

### Verified

- 公共版投影：`195` 项通过，`20` 项跳过；轴参考文档和轴测试未进入公共产物。

## 0.3.8p - 2026-11-25

### Added

- `syntec_lad/data/register-zones.json`：R0~R65535 的机器可读分区表，字段包括
  归属（system / system-app / user / user_conditional）、阶梯权限、宏/HMI
  权限、位存取、掉电保持、用途、条件 Pr 和来源。
- `syntec_lad/registers.py`：`describe_register`、`write_assessment`、
  `register_zone`、`describe_at_value`。`lookup R2050` 现在输出分区、权限、
  保持、位存取和条件；`lookup @108001` 按 `R = @ - 100000` 解释；
  `lookup @401` 按 `R = @ - 400` 解释；`lookup @100` 明确说明它不对应 R；
  `lookup @R100` 解释阶梯图间接寻址。
- `references/register-map.md`：一页式选区决策表，区分阶梯 `@R` 间接寻址、
  宏/HMI `@` 公用变量到 R 的分段映射（`@1~@400` 不映射 R）和 `#` 宏变量，
  并给出润滑泵、M 码映射等规划示例。
- `plan-lint` 新增 `r_system_write`、`r_bit_access_invalid`、
  `r_retain_mismatch`、`r_conditional_zone`：写逐条定义的系统接口区、
  `R640+` 取位、`retain` 标记与分区冲突、条件占用区缺少 Pr 说明时分别提示。
- `resources` 为每个 R 地址附带分区/归属/权限/保持/位存取，并输出 R 分区占用
  汇总；写系统接口区时按 `write_assessment` 分级告警。
- `tests/test_registers.py`：分区覆盖、位存取、保持、条件区和 `@` 映射测试。
- 正式版构建关闭轴生成，并裁掉轴文档与轴参考文件。

### Fixed

- 修正 `@` 公用变量映射：`@1~@400`、`@656~@1999`、`@60000~@79999`
  不对应 R，不能把 `@100` 当成 R100。
- 只有 `@401~@655`、`@10000~@14095`、`@100000~@165535` 映射 R；
  公式分别是 `R = @ - 400`、`R = @ - 10000`、`R = @ - 100000`。
- `@` 映射到 R 后的可写范围按手册收紧为
  `R50~R80`、`R101~R511`、`R1024~R4095`、`R5800~R7999`、
  `R10000~R10999`、`R15000~R65535`。
- 正式版 `0.3.8p` 的构建门禁关闭 PLC 轴生成；带轴的完整 plan 报
  `axis_not_supported`，不再静默接受。这是 `build-public.ps1` 的版本开关，
  不是 `syntec-lad-change/v1` 新支持了轴：change 的 `network` 仍是自由结构，
  其中若出现 AX 动作，正式版 `plan-lint`/`patch` 也会以 `axis_not_supported`
  拒绝。正式版构建会裁掉 plan schema 里的轴分支。

### Verified

- 公开构建测试套件通过；轴测试不包含在正式版。
- 八类元件 `I/O/A/C/S/R/TM/CT`  smoke：Python 回读 0 issue，原厂
  `LadDLL.SyntaxCheck` 通过。
- R 分区表覆盖 `R0~R65535` 无空洞；`@` 分段映射有专门单元测试。

## 0.3.7p - 2026-11-25

### Added

- `resources`（别名 `resource-report`）：盘点 `I/O/A/C/S/TM/CT/R` 的已用地址、
  读/写次数、所属程序、现有注释、空闲候选、只读区告警，以及 IO 点表的
  双向差集。只出候选，不分配地址。
- `plan.resources`：可审阅的地址登记表（`addr`、`symbol`、`purpose`、
  `permission`、`retain`、`owner`、`source`、`note`）。
- `syntec-lad-change/v1` 支持同一 `resources` 段；`plan-lint` 识别 change
  文档并只跑资源规则；`patch` 在应用前执行同一道门禁，失败即拒绝
  （`--allow-unverified` 可覆盖）。
- `plan-lint` 新增资源规则：`resource_unverified`、`resource_source_invalid`、
  `resource_duplicate`、`resource_readonly_write`、`resource_missing`、
  `resource_unused`。
- `comments`：按 L1 接口点、L2 程序头、L3 长注释三级统计覆盖率；`lint` 只输出
  一条汇总 info，不阻断。
- `cloud-status` 与 `crosscheck --snapshots`：报告 Confluence 校验级别；
  只有本地快照时为 `L1+`，完全没有证据时明确输出“未联网云端验证”。
- `references/resource-planning.md`、`references/comment-policy.md`、
  `references/confluence-verification.md`、`references/snapshots/README.md`。
- MCP 新增 `resource_report`、`comment_coverage`、`confluence_status`。

### Changed

- 安全边界从「不自行分配」改为「只出可审阅的建议，人工确认后写入
  `plan.resources`」；`source=suggested` 在生成前被硬拦。
- `README.md` 补充新命令、资源字段和只读区说明。

### Fixed（实测发现）

- IO 点表写 `I000`、梯图解析成 `I0` 时，双向差集会把同一批点全部误报；
  现在两侧都规范化后再比较。
- 子程序头注释是 `ct=3` 而不是 `ct=1`，原判定把有头注释的子程序算作缺失；
  现在 `ct=1` 和 `ct=3` 都算 L2 已覆盖。

### Tests

- 新增 `tests/test_resources.py`、`tests/test_comments.py`、
  `tests/test_cloud.py`，并扩展 `tests/test_plan_lint.py`。
- 全量 153 项通过，12 项跳过（缺真实样本/编辑器）。

## 0.3.6p - 2026-11-23

### Changed

- 原生 DLL 自动发现不再写死个人 D 盘安装目录。固定 C 盘标准路径和
  skill 自带目录优先；找不到时才搜索其它本地固定盘。
- 兜底搜索只查找 `LadDLL.dll` / `MLCEdit.exe`，优先进入
  `SYNTEC`、`LadEditor`、`MacroDev` 等目录，并限制搜索深度和目录数量。
  搜索会跳过 Windows、回收站、`node_modules`、虚拟环境、缓存等目录。
- 成功发现的路径写入
  `%LOCALAPPDATA%\syntec-lad\native-discovery.json`，后续命令直接复用。
- README、CHANGELOG 和测试中的个人 D 盘路径已移除。

### Tests

- 新增自定义盘符布局搜索、固定路径优先、依赖目录跳过和个人路径检查测试。

## 0.3.5p - 2026-11-23

### Fixed

- 原生校验自动发现新增 MacroDev 标准安装路径（32/64 位
  `Program Files`）以及本机 LadEditor 2.37.0 安装目录，无需再手动设置
  `SYNTEC_LAD_DLL` / `SYNTEC_LAD_EDITOR`。

### Verified

- 本机 `LadDLL.dll`（2014-05-30，49152 字节）原生校验通过：
  `examples/demo.lad`、`examples/mvp.lad` 均为 `native: PASS error_count=0`。
- 本机 LadEditor 2.37.0 的 `LadDLL.dll`（2025-08-27，303104 字节）同样
  通过，`MLCEdit.exe` 也可用。
- 新混合动作布局 `TIM+OUT` 与 9 触点双线圈布局均通过原生语法检查。
- 完整测试 118 项通过，11 项跳过（缺少真实样本/编辑器，不再因 DLL 缺失跳过）。

## 0.3.4p - 2026-11-23

### Added

- 同一 network 的多个 `actions` 共用条件时，生成器只排一次条件，并在动作列
  前画一条竖直母线，把线圈/定时器上下并联；不再为每个动作重复整组条件。
- `lint` 新增 `mergeable_condition` 警告：相邻网络条件完全相同时提示合并到
  同一 `actions` 数组。
- 新增 `plan-lint`：在生成 `.lad` 之前直接审计 JSON 计划。条件按 DNF
  规范化后比较，触点顺序不同、`A∧(B∨C)` 与 `(A∧B)∨(A∧C)` 等展开写法
  不同、以及相邻无条件网络都会被识别为可合并。
- 动作母线支持 1 格线圈与 2 格定时器/计数器/流程指令混排：母线位于第 8
  列，线圈前保留常规的第 8 列 LINE，不再为每个动作重复整组条件。只有条件
  本身占满第 8 列时才回退，并由 `plan-lint` 报
  `mergeable_condition_too_wide` / `mixed_action_too_wide`。
- `JMP`/`JSR`/`MSG` 保持独立行，不进入并行动作母线；`plan-lint` / `lint`
  报 `flow_action_not_mergeable`。

### Changed

- `SKILL.md` / `references/workflow.md` 明确：同条件多输出写同一 network；
  只有部分条件相同时不得擅自新增中间继电器；生成前必须先跑 `plan-lint`。
- `lint` 的合并判断改为按实际条件宽度和动作起始列计算；条件放不下共用母线
  时不再误报“可直接合并”，而是报 `mergeable_condition_too_wide`。
- 版本号 0.3.4p。

### Tests

- `tests/test_layout.py` 增加双线圈共条件的两行布局与逐动作导通断言。
- `tests/test_lint.py` 增加重复条件网络告警断言。
- `tests/test_plan_lint.py` 覆盖条件重排、DNF 等价、无条件网络、混合动作
  宽度和渲染输出；`tests/test_cli.py` 覆盖 `plan-lint` 命令。
- `tests/test_layout.py` 增加 1 格线圈 + 2 格定时器共条件、以及 9 触点条件
  驱动双线圈的布局与仿真断言。

## 0.3.3p - 2026-11-23

### Fixed

- `auto` 布局不再先把条件展开成 DNF。编译器直接按 `all`/`any` 树递归排布：
  `all` 的子节点从左到右串联、顶部对齐；`any` 的子节点上下并联，左右各画
  一条跨全部行的母线。母线只在需要的位置补 NOP 锚点，较矮的行不会被错误
  地补上 LINE 而绕过串联元件。
- 修复“嵌套并联 + 外层 OR”无法因式分解时回退成逐项展开的问题。典型网络
  `(A040 ∧ (A012∨A013) ∧ (S069∨R075.00) ∧ ¬A031) ∨ (A043 ∧ ¬A044)`，
  再串联 `A051 ∧ ¬R044.05`，现在写 3 行而不是 5 行；`A040` 只出现一次，
  `A043/¬A044` 支路从下方并入 `A051` 前的母线。

### Changed

- `layout: auto` 的回落顺序改为：树形布局 → 笛卡尔积因式分解 → `expanded`。
- `tests/test_mvp.py` 的“过宽”负例从 9 触点改为 10 触点：9 触点并联现在
  可以在动作列上与母线汇合，属于合法布局。
- 版本号 0.3.3p。

### Tests

- `tests/test_layout.py` 新增嵌套并联网络 3 行断言与 `expanded` 5 行回退断言。
- 用例总数 98 → 100；真实 A43 网络在生成文件上做 1024 组真值表仿真，
  0 差异；LadDLL 原生校验 `error_count=0`。

## 0.3.2p - 2026-11-23

### Added

- 编译器新增 `auto` 布局：当 DNF 恰好是各位置选择的笛卡尔积时，自动因式
  分解为“串联 + 并联组”，公共前缀和后缀只写一次。例如
  `A040 ∧ (A012∨A013) ∧ (S069∨R075.00) ∧ A031 ∧ A051 ∧ R044.05`
  以前会展开成 4 行、每行重复 `A040/A031/A051/R044.05`；现在为 2 行。
- 支持一段串联中出现多个并联组。每个母线边界按 MLCEdit 的原生格式在两侧
  同时写 RD/RU 与 LD/LU 标志；不同高度的并联组、2 槽比较分支、行尾并联
  组都能布局。
- 计划级和网络级 `layout` 字段：`auto`（默认）或 `expanded`（0.3.1 的
  一项一行布局）。不能安全因式分解时自动回落到 `expanded`。
- `tests/test_layout.py`：把编译后的行解析成梯形图图结构，对条件做真值表
  等价检查，并保留原生 LadDLL 校验。

### Changed

- `examples/demo.lad`、`examples/mvp.lad` 更新为因式分解后的布局，逻辑
  不变。
- `test_cli.test_remap_workflow` 的 `changed_operands` / `changed_records`
  期望值随公共条件不再重复而从 6/5 调整为 5/4。
- `syntec_lad/schema/lad-plan.schema.json` 接受 `layout` 字段。

### Tests

- 用例总数 91 → 98；`unittest discover` 全通过（原生 DLL 可用时）。

## 0.3.1p - 2026-11-19

### Added

- `discover`：识别 MB / SB / package 三种备份的固定目录结构，自动定位
  `.lad`、`paramext.pxt`、`ParamExt_*.xml`、`AlarmPLC_*.xml`、IO 表；
  散装单文件直接给路径。结构说明见 `references/delivery-layout.md`。
- `crosscheck`：一次做四项跨文件核对
  1. 参数表 ↔ 梯图（pxt 有节但梯图零引用 / 文案与节不对应）；
  2. 三语 ↔ 三语（生效文案差集，自动排除 XML 注释块）；
  3. 报警位 ↔ 文案（梯图写出的 R44~R49 报警位、R590/R591 提示位）；
  4. IO 表 ↔ 梯图（点位只在一侧存在）。
  支持 `--delivery` 一键取齐所有输入。
- `lint`：静态规则检查——重复线圈、`S` 当线圈写、同一 I/O 点被过多网络
  复用、地址越界（A/C/S 511、TM/CT 255、R 65535）、注释含简体字。
- `zhconv`：简繁转换（域内字符表），用于写注释前把简体转成 cp950 繁体。
- `diff` 的 modified 条目新增 `operand_changes`：操作数级差异
  （如 `OUT R0591.04 -> OUT R0590.04`），不再只有十六进制字节。
- `lookup` 地址无命中时回落到知识库全文检索，并给出工艺词对应的参考文件；
  繁体查询会先归一化为简体再检索。
- MCP 新增 `lint_lad`、`crosscheck_lad` 两个工具。

### Changed

- 报警位缺文案按严重度区分：`R44~R49` 报 error，`R590/R591` 提示位报 warning。
- IO 表解析兼容 `地址<TAB>描述` 文本与 `IoMap_*.xml` 端口映射表；后者解析不出
  点位时只给提示，不刷警告。

### Tests

- 新增 `tests/test_diff.py`、`tests/test_lint.py`、`tests/test_crosscheck.py`、
  `tests/test_zhconv.py`，用例总数 65 → 91。
- 真实交付验证：`crosscheck --delivery <MB 备份>` 与 1028 某客户交付（3191 记录）
  均能跑通，1028 交付结果为 error 0 / warning 5 / info 80。

## 0.3.0p - 2026-11-19

首个公开预览版（Public Preview）。内容 = 0.2.2 的基础上合入全部 0.2.3 修复，
并把版本号、打包与文档对齐到可独立发布的形态。

### Added

- 独立分发包 `downloads/syntec-lad-skill-0.3.0p.zip`，附
  `downloads/syntec-lad-skill-0.3.0p.zip.sha256` 校验文件。
- `README.md` 新增「与原版差异」「来源与授权」两节，说明本仓库是
  `LipsLee/syntec-lad-skill` 的衍生版本。
- `README.md` 增加 CodeBuddy 安装路径（`~/.codebuddy/skills/syntec-lad/`）。
- `.gitignore` 覆盖 `work/`、`*.inspect.json`、`__pycache__/` 等本地产物。

### Changed

- 版本号统一为 `0.3.0p`（CLI `--version`、MCP `serverInfo`、README、ZIP）。
  `pyproject.toml` 保持 PEP 440 合法的 `0.3.0`。
- `README.md` 的 `diff` 说明由「按记录和指令单元比较」改为段对齐描述。

### Fixed

（继承 0.2.3，见下）

## 0.2.3 - 2026-11-10

### Fixed

- Native syntax check: ordinal `#124` (`GetSyntaxErrType`) is now optional.
  Some LadDLL builds export only 23 ordinal functions and lack `#124`, which
  made every native validation fail before the syntax gate even ran. The
  helper now reports `error_type=-1` when the export is missing.
  (`native/LadSyntaxCheck.cs`, rebuilt `native/bin/LadSyntaxCheck.exe`.)
- `diff` was rewritten as segment-aligned diff (`syntec-lad-diff/v2`). The
  legacy diff compared records by list index, so one inserted record cascaded
  into thousands of false differences. It now aligns comment blocks, network
  candidates, and structural records by content hash (LCS via
  `difflib.SequenceMatcher`), classifies them as unchanged / modified / added
  / removed / moved, and reports modified networks with instruction previews
  and 4-byte cell deltas instead of raw hex dumps.

### Added

- `inspect --program NAME` / `inspect --network Nxxxx` (and MCP `inspect_lad`
  `program` / `network` arguments) to scope the output to one program or one
  network candidate instead of dumping the whole file.
- `tests/test_patch.py` and `tests/test_native_safety.py` accept a
  `SYNTEC_LAD_SAMPLE` environment variable pointing at a real `cnc.lad`;
  previously the sample path was hardcoded to the author's machine.
- `SKILL.md` documents CodeBuddy (`~/.codebuddy/skills/syntec-lad/`) as a
  first-class host alongside Codex and WorkBuddy.

### Tests

- `python -m unittest discover -s tests` with `SYNTEC_LAD_SAMPLE` pointing at
  a real 119 KB `cnc.lad` (big5, 2991 records) and a 32-bit `LadDLL.dll`:
  65 tests passed, 2 skipped (native fixtures unavailable outside Windows).
- Real-file diff verification: 1026 revision vs 1109 revision now reports
  `unchanged 1708 / modified 5 / added 2` where the legacy diff reported 2893
  cascading position changes.

## 0.2.2 - 2026-11-09

### Fixed

- WorkBuddy Skill backups now live under `~/.workbuddy/skills-backups/`
  instead of inside the scanned `skills/` directory, preventing a backup from
  appearing as a duplicate skill.

### Tests

- 65 tests passed, including the WorkBuddy backup-location regression test.

## 0.2.1 - 2026-11-09

### Fixed

- Documented the WorkBuddy 5.9.3 MCP Servers flow and verified that
  `~/.workbuddy/mcp.json` is read as a stdio server configuration.

## 0.2.0 - 2026-11-09

### Added

- MIT-licensed engineering knowledge snapshot from
  `panming/syntec-plc-ladder` under `references/panming/`.
- 602-address C/S/R index in Markdown and CSV form.
- `syntec-lad lookup <address|keyword>` for the bundled address index.
- Dependency-free MCP stdio adapter for WorkBuddy, Claude Desktop, Cursor,
  and other MCP clients.
- WorkBuddy/Agent Skills installer with backup and self-check behavior.
- Address notation adapter for short upstream forms and SDK canonical forms.
- Knowledge routing, source hierarchy, and upstream attribution notices.
- Expanded `SKILL.md` workflow covering address classes, process patterns,
  field conventions, comments, validation, and critical anti-patterns.

### Preserved

- Native `.lad` parsing, deterministic JSON plans, hash-pinned patches,
  remapping, Python readback, and the native `LadDLL.SyntaxCheck` gate.
- Byte-for-byte preservation of unknown records and the existing safety
  boundaries.

### Tests

- `python -m unittest discover -s tests -v`
- 64 tests passed, including native validation and MCP tests.
