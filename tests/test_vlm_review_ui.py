from __future__ import annotations

from thermoai.ui import render_ui_html


def test_vlm_review_is_a_separate_conversational_subtab_and_never_mutates_without_approval():
    html = render_ui_html()
    assert 'VLM Review' in html
    assert 'sendVLMChat' in html
    assert 'Approve and run' in html
    assert 'Save pattern' in html
    chat = html.split('async function sendVLMChat() {', 1)[1].split('async function sendAIChat()', 1)[0]
    assert chat.count("post('/api/v1/train/ai/chat'") == 1
    assert 'result.pending_actions' in chat
    assert 'addCopilotAction(action, result.conversation_id' in chat
    assert 'Current run ID:' in chat
