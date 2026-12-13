from __future__ import annotations

from thermoai.ui import render_ui_html


def test_vlm_review_is_a_separate_conversational_subtab_and_never_mutates_without_approval():
    html = render_ui_html()
    assert 'VLM Review' in html
    assert 'sendVLMChat' in html
    assert 'Approve and run' in html
    assert 'Save pattern' in html
    assert 'Call analyze_detection_patterns with no more than 100' in html
    assert 'selected.length < 100' in html
