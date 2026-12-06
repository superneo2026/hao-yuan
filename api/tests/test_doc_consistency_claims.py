from __future__ import annotations

from harness import evidence


def _write(tmp_path, html: str) -> str:
    path = tmp_path / "plan.html"
    path.write_text(html, encoding="utf-8")
    return str(path)


def test_flags_unsourced_competitor_benchmark_numbers(tmp_path):
    path = _write(
        tmp_path,
        "<html><body><table>"
        "<tr><td>HaoYuan</td><td>$3.33</td></tr>"
        "<tr><td>OpenCode</td><td>$6.56</td></tr>"
        "<tr><td>Claude</td><td>$9.04</td></tr>"
        "</table></body></html>",
    )
    report = evidence.doc_consistency(path)
    assert "Competitor benchmark numbers" in report
    assert "source" in report
    assert "no cross-section contradictions" in report


def test_flags_language_claim_without_mechanism(tmp_path):
    path = _write(tmp_path, "<html><body><p>11 种语言 · 界面与文案完整国际化</p></body></html>")
    report = evidence.doc_consistency(path)
    assert "multi-language" in report
    assert "switcher" in report


def test_language_claim_ok_when_switcher_present(tmp_path):
    path = _write(
        tmp_path,
        '<html><body><p>11 语言 · 国际化</p>'
        '<select id="lang" onchange="i18n.set(this.value)"><option>zh</option><option>en</option></select>'
        "<script>const i18n = {};</script></body></html>",
    )
    report = evidence.doc_consistency(path)
    assert "multi-language" not in report


def test_competitor_numbers_ok_when_source_cited(tmp_path):
    path = _write(
        tmp_path,
        "<html><body><p>实测来源：内部 benchmark。OpenCode $6.56, Claude $9.04。</p></body></html>",
    )
    report = evidence.doc_consistency(path)
    assert "Competitor benchmark numbers" not in report
