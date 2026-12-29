# 内部拆图底稿模板（Creative Brief Schema）

> 本模板由 **Agent 在读取原工单（参考图 + 我们的需求）后内部自动填写流转**，不作为增加给运营/用户的人工填表步骤。
> 知识隔离原则由调用方提供，通用 Skill 不绑定宿主仓库、客户目录或内部知识库路径。

## 四段结构

```yaml
# 1. 参考图拆解（只抽骨头：为什么 0.5 秒愿意点？）
reference_analysis:
  source_ref: "工单内Sheet/锚点位置或文件名"
  hook_type: "数字反差 | 痛点场景 | 利益直给 | 氛围种草 | 对比反差 | 权威背书"
  composition: "主体位置、占比与画面几何骨架"
  color_contrast: "前景/主识别色与背景明暗及视觉焦点"
  reading_path: "第一眼 → 第二眼 → 第三眼动线"
  why_it_clicks: "一句话解释点击动机"

# 2. 防抄袭红线（硬剥离，禁止进入自有画面与文案）
do_not_copy:
  - "参考图中的他人品牌名、Logo、包装轮廓与印刷文字"
  - "参考图中的具体数字、功效宣称、认证徽章、促销话术与原句"

# 3. 自有转译方案（填自家血肉，且优于参考图）
our_brief:
  product_facts_ref: "<调用方提供的已核验事实资料引用>"
  locked_facts:
    - "仅填写已核验的产品名称、规格、卖点与活动条件"
  click_hook: "0.5 秒核心购买/点击理由（一句）"
  creative_upgrade: "相比参考图做了哪项视觉或信息升级"
  visual_mode: "generate | reuse"     # 严禁 edit（不做原图改版）
  compose_template: true              # 默认 true；仅 ≤8 字强光影融合短字可设为 false

# 4. 执行分工（AI 视觉层与确定性合成层解耦）
ai_visual_layer:
  model: "<调用方配置的图像模型>"
  inputs:
    - "[1] 自有实拍白底图（控形状、比例、印刷）"
    - "[2] 参考图（仅控机位、构图骨架与光影方向）"
  prompt_rule: "无字干净主视觉；不画 Logo、角标、价格、认证徽章与小字脚注"
template_overlay_layer:
  logo_and_badges: []                 # 官方 PNG 路径
  headline: ""                        # 简短强抓眼主标题
  core_number_or_hook: ""             # 如核心指标/活动利益
  sub_line: ""                        # 次级卖点（去冗余）
  spec_and_promo: ""                  # 精确规格、满赠与必要合规脚注（禁占位符）
```

## 填写纪律

1. 必须**先实际查看参考图与自有白底图**，再写 `reference_analysis` 与 `ai_visual_layer`。
2. `do_not_copy` 为硬约束：若参考图来自外部竞品，严禁跳过剥离直接送图生图。
3. 同一批多 SKU（模式 B `reuse`）共用 1 份已验证母版底稿，只替换 `spec_and_promo` 与产品透明底槽位。
