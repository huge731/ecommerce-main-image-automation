# 电商主图自动化（`ecommerce-main-image-automation`）

面向通用 AI Agent 与跨平台工作流的高点击率（CTR）电商主图创意 Skill 公开仓库。当前版本为 **`0.6.0` preview**（脱敏通用版，不含任何私有素材、字体、密钥或特定生图网关配置）。

## 一句话让 Agent 安装（直接复制）

```text
请从 https://github.com/huge731/ecommerce-main-image-automation 拉取仓库（或下载 GitHub 源码包 zipball），将「商品主图-跨平台」放到你的 Skills 目录，在「商品主图-跨平台」内运行 python scripts/validate_skill_install.py 确认 version 为 0.6.0 且 valid 为 true 后读取 SKILL.md，然后汇报已就绪。
```

## 目录结构

```text
ecommerce-main-image-automation/
├─ README.md
├─ CHANGELOG.md
├─ LICENSE
├─ latest.json
└─ 商品主图-跨平台/                   # 主入口 Skill（30 项必需文件）
   ├─ SKILL.md                        # 4 步工作流、三模式、分层声明与红线
   ├─ skill-manifest.json             # 清单声明（version: 0.6.0, preview）
   ├─ references/
   │  ├─ brief-schema.md
   │  ├─ quality-gates.md
   │  ├─ generation-rules.md          # MG-01～MG-08
   │  ├─ controlled-generation.md
   │  ├─ competition.md
   │  ├─ generic-hero-methodology.md
   │  ├─ generic-strategy-configs.json
   │  ├─ creative-library.json
   │  ├─ generalized-error-rules.md
   │  ├─ design-requirements-feedback.md
   │  └─ visual-library/              # 6 维视觉规范 + 前置美术定调 + 脱敏案例台账
   └─ scripts/
      ├─ validate_skill_install.py    # 清单、语法、链接与未登记文件校验
      ├─ parse_and_check_workorder.py # 零依赖 .xlsx 工单解析与脏数据体检
      ├─ preflight_main_image.py      # 设计需求前置门检查
      ├─ creative_brief.py            # 创意 brief 辅助生成
      ├─ design_feedback.py           # 需求反馈表校验
      ├─ search_grid.py               # 离线竞品盲审网格（支持 --help）
      ├─ compose_main_image.py        # 确定性合成 + WCAG 对比度实算 + --strict
      ├─ pack_restore.py              # 真实包装 SIFT/4 角透视还原与 LAB 光影迁移
      └─ suite_builder.py             # 1 brief.json → 4～5 风格四轴差异化矩阵
```

> 仓库根目录或 ZIP 文件本身不能直接作为主 Skill 根目录；`商品主图-跨平台/` 第一层必须直接包含 `SKILL.md`。

## 三种工作模式

| 模式 | `visual_mode` | 适用场景 | 核心脚本 |
| --- | --- | --- | --- |
| **模式 A · 创意生图套壳** | `generate` | 新品上新、对标参考图做差异化主图 | `compose_main_image.py` |
| **模式 B · 爆款模板批产** | `reuse` | 已验证母版衍生多规格/价格卡/组合装 | `compose_main_image.py` |
| **模式 C · 多风格矩阵** | `suite` | 1 需求 → 4～5 套跨赛道差异化测图（`preview`） | `suite_builder.py` + `pack_restore.py` |

## 安装校验与常用命令

```bash
cd 商品主图-跨平台

# 1. 校验安装完整性（零依赖）
python scripts/validate_skill_install.py

# 2. 检查离线盲审网格 CLI
python scripts/search_grid.py --help

# 3. 解析并体检 Excel 工单（可传单文件或目录）
python scripts/parse_and_check_workorder.py "<work-order-path>" --out-dir ./outputs/preflight

# 4. 确定性主图合成（--strict 门禁）
python scripts/compose_main_image.py <job.json> --compare-out <compare.jpg> --strict

# 5. 生成 4～5 风格四轴差异化矩阵（preview）
python scripts/suite_builder.py --brief <brief.json> --out-dir <out_dir>
```

Windows 可使用 `py -3` 替代 `python`。输出 `"valid": true`、`"version": "0.6.0"`、`"required_file_count": 30`、`"unlisted_files": []` 即安装完整。

## 能力分层声明与当前边界（SPEC / GATE / RUNTIME）

- **SPEC（规范层）**：4 步工作流、6 维视觉规范库、策略枚举与 `brief-schema.md`。
- **GATE（门禁层）**：安装/语法/链接/未登记文件校验、工单体检、前置门、`compose_main_image.py --strict`、四轴防同质/禁词/间距与 `legibility_180` 自动告警。
- **RUNTIME（运行时）**：
  - 本仓库**不绑定也不内置**任何特定生图 API、网关或模型型号，调用方须自行配置并显式授权生图渠道。
  - 模式 C（`suite_builder.py` SIFT 路径）**尚无原生 `compose_main_image.py --strict` 回执适配器**（回执标记 `not_run_sift_suite_path`）。
  - 当前模式 C 仅完成食品冲饮单品验证，跨品类复用仍属 **`preview`** 阶段。
  - **AI 盲审 ≠ 真实平台 CTR，机器门禁通过 ≠ 商业验收（`business_acceptance: "unverified"`）**。

## 许可证与使用

本仓库内容采用 MIT License，详见 [`LICENSE`](LICENSE)。使用者应遵守所在平台的商品宣传、知识产权、隐私和广告合规要求，并对最终发布内容负责。
