from __future__ import annotations

import os
from datetime import datetime

from core.runtime import budget_contract, extract_output_targets, output_target_ready


def test_extract_output_targets_reads_output_hint():
    prompt = "参考页：D:/ref/page.html。请输出评估方案到：D:/work/out/eval"
    targets = extract_output_targets(prompt, r"D:\work")
    normalized = [os.path.normpath(item) for item in targets]
    assert os.path.normpath(r"D:\work\out\eval") in normalized
    assert all(not item.lower().endswith("page.html") for item in normalized)


def test_extract_output_targets_normalizes_file_uri():
    prompt = "输出方案到：file:///C:/Users/Administrator/Downloads/plan"
    targets = extract_output_targets(prompt, r"D:\work")
    normalized = [os.path.normpath(item) for item in targets]
    assert os.path.normpath(r"C:\Users\Administrator\Downloads\plan") in normalized
    assert all(not item.lower().startswith("e:") for item in normalized)


def test_extract_output_targets_skips_reference_and_previous_plan_links():
    prompt = (
        "输出对比报告 参考：file:///D:/work/git/html/ref.html\n"
        "输出对比报告 已完成预训练计划：file:///D:/work/git/demo/v2/test/plan/demo-v2-pretrain-plan.html\n"
        "输出评测报告到：D:\\work\\git\\demo\\v2\\test\\testing\n"
    )
    targets = extract_output_targets(prompt, r"D:\work")
    normalized = [os.path.normpath(item) for item in targets]
    assert os.path.normpath(r"D:\work\git\demo\v2\test\testing") in normalized
    assert not any(item.lower().endswith("ref.html") for item in normalized)
    assert not any(item.lower().endswith("demo-v2-pretrain-plan.html") for item in normalized)


def test_extract_output_targets_keeps_local_plan_output():
    prompt = "输出训练计划：D:\\work\\out\\plan.html"
    targets = extract_output_targets(prompt, r"D:\work")
    assert [os.path.normpath(item) for item in targets] == [
        os.path.normpath(r"D:\work\out\plan.html")
    ]


def test_extract_output_targets_repairs_duplicate_drive_prefix():
    prompt = "输出到：e:\\D:\\work\\git\\demo\\v2\\test\\plan"
    targets = extract_output_targets(prompt, r"D:\work")
    assert [os.path.normpath(item) for item in targets] == [
        os.path.normpath(r"D:\work\git\demo\v2\test\plan")
    ]


def test_extract_output_targets_expands_chinese_date_placeholder():
    today = datetime.now().strftime("%Y-%m-%d")
    prompt = "最后的分析和优化报告，输出精美的HTML页面到：D:\\Env\\test\\haoyuan-test1\\{年-月-日}\\"
    targets = extract_output_targets(prompt, r"D:\work")
    normalized = [os.path.normpath(item) for item in targets]
    assert os.path.normpath(rf"D:\Env\test\haoyuan-test1\{today}") in normalized
    assert all("{" not in item and "年" not in item for item in normalized)


def test_extract_output_targets_expands_layout_and_percent_dates():
    today = datetime.now()
    prompt = (
        "输出到：D:\\work\\{YYYY-MM-DD}\\report.html；保存到：E:\\logs\\%Y%m%d\\index.html"
    )
    normalized = [os.path.normpath(item) for item in extract_output_targets(prompt, r"D:\work")]
    assert os.path.normpath(rf"D:\work\{today:%Y-%m-%d}\report.html") in normalized
    assert os.path.normpath(rf"E:\logs\{today:%Y%m%d}\index.html") in normalized


def test_extract_output_targets_leaves_non_date_braces():
    prompt = "输出到：D:\\work\\{project}\\report.html"
    targets = extract_output_targets(prompt, r"D:\work")
    assert [os.path.normpath(item) for item in targets] == [
        os.path.normpath(r"D:\work\{project}\report.html")
    ]


def test_date_placeholder_target_matches_created_directory(tmp_path):
    today = datetime.now().strftime("%Y-%m-%d")
    prompt = f"输出报告到：{tmp_path.as_posix()}/{{年-月-日}}/"
    targets = extract_output_targets(prompt, str(tmp_path))
    assert len(targets) == 1
    expected = os.path.normpath(os.path.join(str(tmp_path), today))
    assert targets[0] == expected
    os.makedirs(expected, exist_ok=True)
    with open(os.path.join(expected, "index.html"), "w", encoding="utf-8") as handle:
        handle.write("<html></html>")
    assert output_target_ready(targets[0], 1.0) is True


def test_output_target_ready_requires_new_file(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    old = out / "old.html"
    old.write_text("<html></html>", encoding="utf-8")
    os.utime(old, (0, 0))
    since = 1.0
    assert output_target_ready(str(out), since) is False
    new = out / "index.html"
    new.write_text("<html></html>", encoding="utf-8")
    assert output_target_ready(str(out), since) is True


def test_output_target_ready_accepts_file_target(tmp_path):
    target = tmp_path / "report.html"
    target.write_text("<html></html>", encoding="utf-8")
    assert output_target_ready(str(target), 1.0) is True
    assert output_target_ready(str(tmp_path / "missing.html"), 1.0) is False


def test_budget_contract_detects_total_budget():
    text = "不论什么模型，总训练时间不超过50小时。请输出最小算力方案。"
    contract = budget_contract(text)
    assert "TOTAL" in contract
    assert "50" in contract
    assert "40-120M" in contract


def test_budget_contract_ignores_plain_task():
    assert budget_contract("write a hello world page") == ""
