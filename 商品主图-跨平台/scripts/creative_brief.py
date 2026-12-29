#!/usr/bin/env python3
"""Build a category-aware, evidence-bounded creative brief for product images."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_STRATEGY_PATH = _ROOT / "references" / "generic-strategy-configs.json"
_LIBRARY_PATH = _ROOT / "references" / "creative-library.json"
_STRATEGIES = {item["strategy"]: item for item in json.loads(_STRATEGY_PATH.read_text(encoding="utf-8"))["strategies"]}
_DIMENSIONS = {item["id"]: item for item in json.loads(_LIBRARY_PATH.read_text(encoding="utf-8"))["dimensions"]}
_CATEGORY_CASES = {
    "纸巾": "纸巾", "保温杯": "保温杯", "坚果礼盒": "坚果礼盒",
    "零食大礼包": "零食大礼包", "洗衣液": "洗衣液",
}
_CATEGORY_GROUPS = {
    "食品": ("麦片", "燕麦", "谷物", "坚果", "零食", "食用油", "粮油", "烘焙", "糕点", "干货", "调味", "乳制品"),
    "饮料": ("冲饮", "茶饮", "咖啡", "乳饮", "果汁", "饮品", "奶茶", "植物蛋白"),
    "清洁": ("洗衣液", "洗洁精", "柔顺剂", "洁厕", "洗手液", "纸巾"),
    "护肤": ("面霜", "精华", "洁面", "防晒", "面膜", "乳液"),
}
_STRATEGY_DIMENSION_GUIDANCE = {
    "product_hero": {"composition": "商品轮廓和包装正面优先，背景让出主体空间", "reading_order": "商品与品牌识别→主购买理由→一项证明", "purchase_hook": "用一个已核实差异点或规格作短钩子"},
    "consumption_result": {"composition": "结果区按策略比例呈现，商品保持可识别并与结果建立因果", "reading_order": "使用结果→对应商品→必要的示意标记", "purchase_hook": "说明真实结果或使用感受，模拟结果明确标示"},
    "action_scene": {"composition": "动作线指向商品或结果，保留包装关键识别区", "reading_order": "动作→商品接触关系→一步场景利益", "purchase_hook": "用一句具体动作或使用便利说明购买理由"},
    "purchase_benefit": {"composition": "主商品优先，真实套装成员按购买关系分组", "reading_order": "买到的主商品→真实成员与数量→适用场景", "purchase_hook": "只展示经核实的成员、件数、容量或服务条件"},
    "trust_parameter": {"composition": "商品作为第一锚点，一个带原单位参数作为第二锚点", "reading_order": "商品识别→参数数值与单位→必要口径", "purchase_hook": "选一个已核实参数并保留原始口径和单位"},
}

def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def brief(req: dict) -> dict:
    """Return an executable brief using the shared strategy and case libraries.

    Unknown strategies raise ValueError. Missing strategy defaults to product_hero.
    Case observations are kept separate from design inferences and product facts.
    """
    if not isinstance(req, dict):
        raise TypeError("req must be a dict")
    strategy_name = _text(req.get("strategy")) or "product_hero"
    if strategy_name not in _STRATEGIES:
        raise ValueError(f"unknown strategy: {strategy_name}")
    identity = req.get("product_identity") if isinstance(req.get("product_identity"), dict) else {}
    category = _text(identity.get("category")) or "未提供"
    purchase_reason = _text(req.get("purchase_reason"))
    visual_memory = _text(req.get("visual_memory"))
    config = deepcopy(_STRATEGIES[strategy_name])
    category_case = _CATEGORY_CASES.get(category)
    observed_case = None
    if category_case:
        observed_case = next(
            (case for dimension in _DIMENSIONS.values() for case in dimension["cases"]
             if case["category"] == category_case), None
        )
    category_candidates = {category}
    for group, subcats in _CATEGORY_GROUPS.items():
        if category in subcats or any(sub in category for sub in subcats):
            category_candidates.add(group)
    category_fit = any(
        cand in config["category_fit"] or any(cand in fit or fit in cand for fit in config["category_fit"])
        for cand in category_candidates
    )
    guidance = _STRATEGY_DIMENSION_GUIDANCE[strategy_name]
    decisions = {}
    for dimension_id, dimension in _DIMENSIONS.items():
        case = next((entry for entry in dimension["cases"] if entry["category"] == category_case), None) if category_case else None
        inference = case["design_inference"] if case else "无匹配的五类淘宝案例，依据策略配置和本次请求制定，属于设计推断"
        requirements = list(dimension["requirements"])
        if dimension_id == "consumer_motivation" and purchase_reason:
            requirements.insert(0, f"主购买动机采用用户提供理由：{purchase_reason}")
        if dimension_id == "memory_cue" and visual_memory:
            requirements.insert(0, f"优先呈现用户指定记忆点：{visual_memory}")
        if dimension_id == "purchase_hook" and purchase_reason:
            requirements.insert(0, f"主钩子优先采用：{purchase_reason}")
        if dimension_id == "memory_cue" and visual_memory:
            rationale = f"用户指定记忆点“{visual_memory}”可作为本图识别线索；需与真实商品素材核对"
        elif dimension_id == "consumer_motivation" and purchase_reason:
            rationale = f"用户指定购买理由“{purchase_reason}”作为主动机；品类案例只提供设计参考"
        elif dimension_id in guidance:
            rationale = guidance[dimension_id]
        else:
            rationale = inference
        decisions[dimension_id] = {
            "name": dimension["name"],
            "decision_reason": rationale,
            "evidence": {
                "taobao_observation": case["observed"] if case else None,
                "design_inference": inference,
            },
            "applicability": dimension["applicability"],
            "requirements": requirements,
            "counterexample": dimension["counterexample"],
            "acceptance": list(dimension["acceptance"]),
        }
    decisions["composition"]["decision_reason"] = (
        f"{guidance['composition']}。品类“{category}”"
        + ("匹配策略配置" if category_fit else "未列入策略典型适用品类，按品类事实谨慎应用")
    )
    decisions["purchase_hook"]["decision_reason"] = guidance["purchase_hook"] + (
        f"。当前购买理由：{purchase_reason}" if purchase_reason else "。请求未提供具体购买理由，不补造功效、参数或促销事实"
    )
    return {
        "strategy": strategy_name,
        "category": category,
        "category_fit": category_fit,
        "strategy_config": config,
        "purchase_reason": purchase_reason or None,
        "visual_memory": visual_memory or None,
        "evidence_policy": "淘宝案例只作结构观察，方案和效果解释标为设计推断；不代表真实CTR或成交结果",
        "decisions": decisions,
        "execution_requirements": {
            "copy": config["copy_plan"],
            "composition": config["composition"],
            "font": config["font_plan"],
            "generation_and_compositing": config["generation_mode"],
            "acceptance": config["acceptance"],
            "preserve_product_identity": True,
            "fact_boundary": "仅使用请求中已提供并核实的商品事实，缺失信息不得推断补写",
        },
    }
