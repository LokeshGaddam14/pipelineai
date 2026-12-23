from backend.agents import crew, grounding

FACTS = {"what_they_do": "Acme matches invoices to bank lines for small finance teams",
         "specific_details": [{"fact": "Raised a pre-seed round of $1.2M", "evidence": "pre-seed"}]}
SENDER = {"name": "Lokesh Gaddam", "proof_points": ["Built ReconciliationOS with n8n and Groq"], "skills": ["LangGraph"]}
LEAD = {"company": "Acme", "name": "Sam Lee", "title": "Founder", "website": "acme.com"}


def check(body):
    return grounding.find_ungrounded(body, FACTS, SENDER, LEAD)


def test_fully_grounded_email_passes():
    assert check("Hi Sam, Acme matches invoices to bank lines. I built ReconciliationOS with n8n and Groq. Want a one-page plan?") == []


def test_invented_statistic_is_caught():
    problems = check("Hi Sam, teams like yours cut reconciliation time by 80% with automation.")
    assert "ungrounded number: '80%'" in problems


def test_number_from_the_research_is_allowed_in_any_format():
    assert check("Congrats on the $1.2M pre-seed.") == []
    assert check("Congrats on the $1.2M round.") == []


def test_wrong_number_next_to_a_real_one_is_caught():
    assert any("2M" in p or "$2M" in p for p in check("Congrats on the $2M round."))


def test_invented_customer_or_tool_name_is_caught():
    problems = check("Hi Sam, we did something similar for Stripe and Shopify.")
    assert "ungrounded name: 'Stripe'" in problems and "ungrounded name: 'Shopify'" in problems


def test_names_from_the_sender_profile_are_allowed():
    assert check("Hi Sam, I used LangGraph for this.") == []


def test_sentence_start_capitalization_is_not_a_claim():
    assert check("Hi Sam, saw the launch. Want to talk? Maybe Tuesday works.") == []


def test_proposed_next_step_durations_are_not_claims():
    assert check("Hi Sam, could I send a plan within 2 weeks, or chat for 15 minutes?") == []


def test_large_unsupported_time_number_is_still_caught():
    assert check("We saved clients 400 hours.") != []


def test_acronyms_are_not_claims():
    assert check("Hi Sam, an AI agent for your CRM and API could help.") == []


def test_each_ungrounded_name_is_reported_once():
    problems = check("We know Stripe. Stripe is great. Also Stripe.")
    assert problems.count("ungrounded name: 'Stripe'") == 1


def test_crew_hard_checks_use_sources_and_stay_optional():
    draft = {"subject": "invoice idea", "body": "Hi Sam, we cut costs 60% for Stripe."}
    assert crew.hard_checks(draft) == []  # no sources given: old behavior
    problems = crew.hard_checks(draft, sources=(FACTS, SENDER, LEAD))
    assert any("60%" in p for p in problems) and any("Stripe" in p for p in problems)


def test_possessive_of_a_known_name_is_not_flagged():
    assert check("Sam Lee's team at Acme's office could use this.") == []
    assert check("Sam Lee\u2019s team could use this.") == []


def test_possessive_of_an_unknown_name_is_still_flagged():
    assert "ungrounded name: 'Stripe'" in check("We did this for Stripe's finance team.")


def test_spelled_out_percentages_are_caught():
    assert any("sixty percent" in p for p in check("Teams like yours cut time by sixty percent."))
    assert any("quantity" in p for p in check("It makes reconciliation five times faster."))


def test_vague_big_quantities_and_by_half_are_caught():
    assert any("dozens of" in p.lower() for p in check("Dozens of teams already use this."))
    assert any("by half" in p for p in check("I can cut that time by half."))


def test_ordinary_words_that_look_like_quantities_are_fine():
    assert check("Let me double-check the plan and send it over in half an hour.") == []
