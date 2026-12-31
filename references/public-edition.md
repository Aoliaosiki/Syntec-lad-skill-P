# 正式版

本仓库是公开发布的正式版。

## 不支持的写入

> **安全警告：PLC 轴运动一旦轴号、`Pr21~` 配置、轴群状态、数据寄存器或宏
> 合同有误，可能导致撞机、设备损坏或人身伤害。本版不提供任何轴安全校验，
> 因此不提供轴动作的生成路径。**

- 不生成、不拼接、不手改、不以 `patch` 写入 PLC 轴运动记录。
- 不校验轴配置、轴群状态和宏合同；轴相关计划在 `plan-lint` 阶段被拒绝。
- 不要绕过 `AXIS_GENERATION` / `axis_not_supported` 门禁，也不要从外部
  复制轴记录后回填。
- 收到轴相关需求时停止写入，并说明本版不提供该能力。

## 版本标识

- 版本号见 `VERSION` 文件。
- `syntec_lad/edition.py`：`EDITION = "public"`、`AXIS_GENERATION = False`、
  `MACHINE_SIMULATION = False`、`LAD_SIMULATION = False`。
