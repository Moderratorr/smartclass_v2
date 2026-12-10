from klasbot.handlers.student import build_feedback_action_markup


def test_feedback_action_markup_includes_complaint_id_and_reject_action() -> None:
    markup = build_feedback_action_markup(user_id=123456, complaint_id=987)

    buttons = markup.inline_keyboard
    assert buttons[0][0].callback_data == "reply_to_user:123456:987"
    assert buttons[1][0].callback_data == "reject_feedback:123456:987"
