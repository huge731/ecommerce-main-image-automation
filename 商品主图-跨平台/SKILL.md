---
name: "商品主图-跨平台"
description: "高点击率（CTR）电商主图创意生成：接收「参考图 + 我们的需求 + 自有实拍白底」原工单，自动体检错漏、拆解参考图点击钩子并去壳转译，通过「创意生图套壳（generate）」「爆款模板批产（reuse）」「多风格矩阵（suite）」三模式产出主图并过三道验收门。不做原图改版/旧图局部修补/旧图扩图。"
metadata:
  version: "0.6.0"
  channel: "preview"
  owner: "huge731"
---

# 商品主图-跨平台（CTR 创意引擎）

> 目标：做有创意、高点击率的自有主图。**不改变运营现有发工单习惯**——输入就是原工单（参考图 + 我们的需求）+ 自有实拍白底；拆参考图、体检错漏、分层出图与验收全在内部完成。

## 明确红线（不做清单）

1. **不做原图改版**：不接旧图局部替换、PSD 改丑、旧图扩图。
2. **不照搬竞品**：严禁把竞品图当包装底图或直接换脸重绘，严禁带入竞品品牌、包装印刷、数字、功效词、认证徽章或原文案。
3. **不编造事实**：规格、价格、赠品条件、认证与检测脚注必须来自调用方提供的已核验事实资料或已确认工单。
4. **不增加冗余问答**：仅在真实阻断错误（价格占位未定稿、赠品克重冲突、商品身份缺失）时抛出合并确认清单。

## 错题库与需求前置门

开工前读取 [泛化错题规则](references/generalized-error-rules.md) 和 [设计需求反馈表](references/design-requirements-feedback.md)；若宿主仓库另行维护独立错题台账，同步核对后再开工。新任务必须填写 `design_requirements`，并设置 `design_preflight_required: true`。合成前会阻断缺失商品事实、180像素语义目标、真实素材哈希或构图安全区的任务。历史兼容任务可以暂时省略该标志，但不能作为新任务模板。失败结果先回写宿主错题台账，再决定是否升级为通用规则。

## 极简 4 步工作流

### 第 1 步：接入原工单与自有素材
- 接收 Excel 工单（`.xlsx`）及对应的自有实拍白底、官方 Logo / 认证 PNG。事实资料由调用方提供路径或内容，不把宿主仓库路径写入通用 Skill。
- 若未提供实拍白底而涉及包装/瓶身精确轮廓，标记阻断项等待补充。

### 第 2 步：自动解析与前置体检（0 生图费）
运行零依赖脚本提取单元格、图形文本框、WPS `DISPIMG` 图片引用、批注与内嵌子工作簿：

```powershell
python scripts/parse_and_check_workorder.py <工单文件或目录> --out-dir <输出目录>
```

- 命中 `error`（价格占位如 `￥1？？`、异常数量符号 `+*`、错别字如 `零方式脂肪酸`、同块赠品克重冲突、TODO/待补等）时**暂停生图**，输出《待确认清单》；
- 无阻断项直接进入第 3 步。

### 第 3 步：先研究搜索结果，筛选通用方案，再生产
按 [竞品与创意实验](references/competition.md) 先保存事实、消费假设、平台样本和备选创意。通用方案路由见 [通用爆款主图方法论](references/generic-hero-methodology.md)，至少从商品英雄型、消费结果型、动作场景型、购买利益型、问题反差型和信任参数型中选择候选。主图不固定商品位置、百分比、配色、标题或 Logo。使用已核实的单品素材也可做本地视觉实验，标明未跑整单。竞品研究、同屏模拟和匿名原始票据都纳入第 4 步，不得自评代替独审。

先按 [references/brief-schema.md](references/brief-schema.md) 在内部生成拆图底稿（**不要求用户填表**），并严格遵守通用与行业生图避坑规则 [references/generation-rules.md](references/generation-rules.md)（`MG-01`～`MG-08`：防穿模空间重构、小字说明卡隔离、精确计数防多画、按需留白、脏输入拦截、双极性 Logo/WCAG 对比门、返修源头重开、反 AI 摄影验收）。

锁定素材角色。对于包装文字和 Logo 需要逐字保真的商品，优先使用 [受控商品层生图流程](references/controlled-generation.md)。生图模型只负责生成不含商品包装的消费场景，真实商品透明层负责包装身份，再由 `compose_main_image.py` 完成阴影、文案和尺寸合成。禁止把模型重绘包装后再判定文字保真。

主图成品尺寸和缩略图验收尺寸必须分开记录。受控流程默认主图成品为 `1000x1000`，`180x180` 只用于缩略图验收。

锁定素材角色（自有高清白底置首位控形，参考图只控构图、光影与点击钩子方向），再按场景路由：

| 模式 | `visual_mode` | 适用场景 | 视觉层（AI） | 信息层（确定性合成） |
|---|---|---|---|---|
| **模式 A · 创意生图套壳** | `generate` | 新品/上新、对标参考图做差异化高 CTR 主图 | 新生无字主视觉 / 氛围底图（按环境可用通道显式传参：通道与模型由调用方显式配置） | `scripts/compose_main_image.py`（JSON 配置驱动）精确叠加 Logo、标题钩子、价格卡、满赠机制、规格与脚注并实算 WCAG 对比度（≤8 字强融合短字可例外直出） |
| **模式 B · 爆款模板批产**（放大） | `reuse` | 高 CTR 母版跑通后衍生多规格 / 大促价格卡 / 多袋组合装 | 0 次调生图（复用已验证底图 + 自有产品透明底 PNG） | `scripts/compose_main_image.py` 按配置批量合成并逐项校对 |
| **模式 C · 1 需求 → 4～5 风格矩阵** | `suite` | 直通车/万相台多风格 A/B 测图矩阵 | 先按 `references/visual-library/` 选型产出差异化洁净场景 | `scripts/suite_builder.py --brief <brief.json> --out-dir <dir>` 调用 `scripts/pack_restore.py` 完成 SIFT/4 角透视还原、LAB 光影迁移、无缝天幕精确件数阵列、四轴防同质闸门、禁词闸门与 `legibility_180` 自动告警 |

### 第 4 步：三道验收门
按 [references/quality-gates.md](references/quality-gates.md) 逐项记录 `通过 / 失败 / 待核`：
1. **防抄袭与文案门**：零竞品残留 + 零错字/占位符/违禁词 + 赠品清单与克重一致。
2. **实物一致性门**：标品瓶/盒/袋开启 3% 宽高比硬门；复杂组合/礼盒核对件数（防倒影误算、防漏件）与防幽灵配件。
3. **竞品并排缩略图盲审门**：在 `180px～375px` 搜索流尺寸与参考图同屏并排看 0.5～3 秒——更抢眼吗？一眼看懂卖点吗？更想点吗？再放大实读每个字与边缘光影，回手机尺寸终判。

> 机器检查通过 ≠ 商业点击率验收通过；涉及付费生图须先获明确授权。

## 能力分层声明（SPEC / GATE / RUNTIME）

| 层级 | 已包含能力 | 当前限制与未验项 |
|---|---|---|
| **SPEC**（规范层） | 4 步工作流、`references/visual-library/`（6 维规范 + 前置美术定调 + 脱敏案例台账）、策略枚举与 `brief-schema.md` | 规范不替代商品事实核验与实拍证据 |
| **GATE**（门禁层） | `validate_skill_install.py`（清单/语法/链接/未登记文件）、`parse_and_check_workorder.py`、`preflight_main_image.py`、`compose_main_image.py --strict`、`suite_builder.py` 四轴防同质/禁词/间距/`legibility_180` 告警 | 门禁全绿 ≠ 商业验收通过（`business_acceptance: "unverified"`）；AI 盲审 ≠ 真实平台 CTR |
| **RUNTIME**（运行时） | 本地确定性合成（Mode A/B/C）、SIFT/4 角透视还原与 `search_grid.py` 盲审网格离线可运行 | ① Mode C（`suite_builder.py` SIFT 路径）**尚无原生 `compose_main_image.py --strict` 回执适配器**（回执标记 `not_run_sift_suite_path`）；② 本 Skill **不内置生图 API/模型执行器**，生图通道须由调用方显式配置并授权；③ 模式 C 当前仅完成食品冲饮单品验证，跨品类复用仍属 `preview` 阶段 |
