# Changelog

## 0.6.0 (preview) - 2026-12-29

### Added
- **模式 C（`suite`）多风格矩阵工具链**：新增 `scripts/suite_builder.py` 与 `scripts/pack_restore.py`，支持 1 份 `brief.json` 生成 4～5 套四轴差异化主图（SIFT/4 角透视还原、LAB 低频光影迁移、无缝天幕精确件数阵列、四轴防同质闸门、禁词闸门与 `legibility_180` 自动告警）。
- **可复用视觉资产库（`references/visual-library/`）**：收录 6 个正交视觉维度规范（构图骨架、字体工艺、色彩对比、食欲与光影、视觉锤钩子、反例质检）、前置美术定调（`07-art-direction-by-packaging.md`）与脱敏案例台账。
- **`validate_skill_install.py` 完整性加固**：新增 `SKILL.md` 行首引号标题语法检测、`SKILL.md` 与 `references/**/*.md` 断链/越界链接检测、以及未登记文件检测。

### Fixed
- `scripts/search_grid.py` 改为 `argparse` 参数解析，支持 `--help` 并兼容原位置参数调用。
- 清理 `SKILL.md` 多余行首引号、合并重复章节并移除越界相对引用；同步三模式描述并补齐 `SPEC / GATE / RUNTIME` 能力分层声明。
- `skill-manifest.json` 补齐 `references/visual-library/` 全部 9 个文件（必需文件数 `21 → 30`）。
- 全量脱敏清理：移除内部路径、单品/客户/竞品联名名称、实验代号与特定工具/模型命名。

### Known Limitations
- 模式 C（`suite_builder.py` SIFT 路径）尚无原生 `compose_main_image.py --strict` 回执适配器（回执标记 `not_run_sift_suite_path`）。
- 本 Skill 不内置生图 API/模型执行器；生图渠道需由调用方自行配置并显式授权。
- 当前仅完成食品冲饮单品验证，跨品类复用仍属 `preview` 阶段；AI 盲审 ≠ 真实平台 CTR，机器门禁通过 ≠ 商业验收（`business_acceptance: "unverified"`）。
