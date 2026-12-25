"""Claims the checker used to miss."""
import pytest

from backend.agents.grounding import find_ungrounded


@pytest.mark.parametrize("body", ["Stripe already uses this.", "We saved your team three hours daily.",
                                  "This cuts 5 days from month end."])
def test_missed_claims_are_now_flagged(body):
    assert find_ungrounded(body, "Acme sells tools")


def test_normal_openers_and_meeting_times_still_pass():
    assert find_ungrounded("Saw the launch. Happy to chat for 15 minutes. Would two weeks work?", "") == []
