from app.services.internal_quote_caixing_plan import caixing_plan_issue


def test_checks_tool_plan_before_release_without_changing_drafts_or_manual_plans():
    row = dict(item="瓶身", material="PVC", grade="A", output_count="1出2", daily_capacity="4800", estimated_weight_g="4")
    payload = {"blow_lines": [row]}
    costs = [{"kind": "blow", "material_price_hkd_lb": "8"}]
    assert "选择客表材料编号" in caixing_plan_issue("plastic", payload, costs)
    row["caixing_material_choice"] = dict(template="plastic", material="PVC", grade="A", code=14)
    assert not caixing_plan_issue("plastic", payload, costs)
    assert "选择客表材料编号" in caixing_plan_issue("plush", payload, costs)
    for field, label in (("quantity", "成品用量"), ("estimated_weight_g", "净重"), ("item", "零件名称")):
        assert label in caixing_plan_issue("plastic", {"blow_lines": [{**row, field: ""}]}, costs)
    row["daily_capacity"] = "0"
    assert "22 小时" in caixing_plan_issue("plastic", payload, costs)
    payload["caixing_tool_plan_rows"] = [{"ref_no": "M1"}]
    assert not caixing_plan_issue("plastic", payload, costs)


def test_distinct_approved_rates_require_separate_codes_and_choices_follow_the_grade():
    a = dict(item="壳", material="ABS", grade="750SW", cavity="2", sets=2, target_output=4800, net_weight_g=4, machine_code="18A")
    b = {**a, "grade": "抽粒"}
    payload = {"injection_lines": [b, a]}
    costs = [dict(kind="injection", material_price_hkd_lb=4.6), dict(kind="injection", material_price_hkd_lb=8.5)]
    assert "第 1 行" in caixing_plan_issue("plastic", payload, costs)
    b["caixing_material_choice"] = dict(template="plastic", material="ABS", grade="抽粒", code=3)
    assert not caixing_plan_issue("plastic", payload, costs)
    a["cavity"] = ""
    assert "第 2 行" in caixing_plan_issue("plastic", payload, costs)
