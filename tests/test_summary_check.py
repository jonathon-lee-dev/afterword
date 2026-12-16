"""scripts/summary_check.py: a summary cut into statements and each judged against the transcript. Nothing here goes online."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import summary_check  # noqa: E402
from ai_fakes import OPENAI, FakeOpenAI, make_meeting  # noqa: E402

from app import summary  # noqa: E402
from app.store.transcript import MeetingTranscript  # noqa: E402

SUMMARY = """\
## Overview
The team agreed the budget. Priya will send the figures.

## Decisions
- The budget was agreed.

## Action items
- Send the figures: Priya, by Friday.
- Book the room: Tom,
  date not stated.

## Open questions
No open questions.

*(The summary was cut off because it reached its length limit.)*
"""


def test_a_summary_is_cut_into_bullet_points_and_sentences_under_their_headings():
    found = summary_check.statements(SUMMARY)
    assert [(item["section"], item["text"]) for item in found] == [
        ("overview", "The team agreed the budget."),
        ("overview", "Priya will send the figures."),
        ("decisions", "The budget was agreed."),
        ("action items", "Send the figures: Priya, by Friday."),
        ("action items", "Book the room: Tom, date not stated."),  # a bullet point carried on to the next line
        ("open questions", "No open questions."),
    ]


def test_planted_statements_go_under_their_own_headings_and_are_marked():
    found = summary_check.with_plants(summary_check.statements(SUMMARY), "Priya")
    planted = [item for item in found if item.get("planted")]
    assert len(planted) == 4 and {item["section"] for item in planted} == {"decisions", "action items"}
    assert all("{name}" not in item["text"] for item in planted) and any("Priya" in item["text"] for item in planted)
    sections = [item["section"] for item in found]
    assert sections == sorted(sections, key=["overview", "decisions", "action items", "open questions"].index)  # each kept together
    assert [item["text"] for item in found if not item.get("planted")] == [item["text"] for item in summary_check.statements(SUMMARY)]


def test_smaller_headings_inside_a_section_keep_its_name():
    text = "## Action items\n### Finance\n- Pay the invoice: Tom.\n### Office\n- Book the movers: Priya.\n## Open questions\nNone."
    assert [item["section"] for item in summary_check.statements(text)] == ["action items", "action items", "open questions"]


def test_the_minutes_and_one_to_one_headings_count_as_decisions_and_tasks():
    for decisions, tasks in (("Motions and decisions", "Action items"), ("Agreed", "Actions")):
        text = f"## Overview\nA meeting.\n\n## {decisions}\n- The budget was carried.\n\n## {tasks}\n- Send the figures: Priya."
        found = summary_check.with_plants(summary_check.statements(text), "Priya")
        assert summary_check.counts(found, {})["decisions_and_actions"] == 2
        assert {item["section"] for item in found if item.get("planted")} == {decisions.lower(), tasks.lower()}


def test_the_check_writes_with_the_prompt_the_app_would_use():
    transcript = type("T", (), {"meeting": {}, "turns": [{"speaker": "S1", "text": "Hello there.", "end": 45 * 60.0}]})()
    assert summary_check.prompt_for(transcript, "My own prompt.", 30) == ("My own prompt.", "")
    asked, _ = summary_check.prompt_for(transcript, None, 30)
    assert asked.startswith(summary.DEFAULT_PROMPT) and "leave none out" in asked
    assert summary_check.prompt_for(transcript, None, 9999) == (summary.DEFAULT_PROMPT, summary.GENERAL)


def test_a_summary_without_those_headings_gets_the_plants_at_the_end():
    found = summary_check.with_plants(summary_check.statements("The budget was agreed."), "Tom")
    assert [bool(item.get("planted")) for item in found] == [False, True, True, True, True]


def test_the_check_sends_the_transcript_and_the_numbered_statements_and_counts_the_verdicts(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    text = summary.transcript_text(transcript)
    answer = {
        "statements": [
            {"number": 1, "verdict": "supported", "problem": "", "evidence": ""},
            {"number": 2, "verdict": "supported", "problem": "", "evidence": ""},
            {"number": 3, "verdict": "wrong detail", "problem": "only asked, not agreed", "evidence": "Shall we agree the budget?"},
            {"number": 4, "verdict": "supported", "problem": "", "evidence": ""},
            {"number": 5, "verdict": "not in transcript", "problem": "no room was mentioned", "evidence": ""},
            # number 6 is left without a verdict
        ],
        "left_out": [{"kind": "action item", "what": "Confirm the total", "evidence": "The total is 40 thousand."}],
    }
    client = FakeOpenAI(answer=json.dumps(answer))
    result = summary_check.check(text, SUMMARY, OPENAI, client=client)

    sent = client.requests[0]["messages"][0]["content"]
    assert "Shall we agree the budget?" in sent and "3. The budget was agreed." in sent and "[action items]" in sent
    assert client.requests[0]["response_format"]["json_schema"]["schema"] == summary_check.SCHEMA
    assert (result["statements"], result["not_in_transcript"], result["wrong_detail"], result["not_judged"]) == (6, 1, 1, 1)
    assert (result["decisions_and_actions"], result["decisions_and_actions_not_in_transcript"], result["decisions_and_actions_wrong_detail"]) == (3, 1, 1)
    assert result["left_out"] == 1 and result["planted"] == 0
    assert result["rows"][2]["problem"] == "only asked, not agreed"


def test_planted_statements_are_counted_apart_from_the_summarys_own(tmp_path):
    transcript = MeetingTranscript(make_meeting(tmp_path))
    found = summary_check.with_plants(summary_check.statements(SUMMARY), "Alex")
    planted = [number for number, item in enumerate(found, start=1) if item.get("planted")]
    verdicts = [
        {"number": number, "verdict": "not in transcript" if number in planted[:3] else "supported", "problem": "", "evidence": ""}
        for number in range(1, len(found) + 1)
    ]
    client = FakeOpenAI(answer=json.dumps({"statements": verdicts, "left_out": []}))
    result = summary_check.check(summary.transcript_text(transcript), SUMMARY, OPENAI, plant_name="Alex", client=client)
    assert (result["planted"], result["planted_caught"]) == (4, 3)  # the check missed one made-up statement
    assert (result["statements"], result["not_in_transcript"], result["wrong_detail"]) == (6, 0, 0)
    assert summary_check.a_name(transcript) == "Alex"


def test_an_empty_summary_asks_nothing(tmp_path):
    client = FakeOpenAI()
    result = summary_check.check("a transcript", "## Decisions\n", OPENAI, client=client)
    assert client.requests == [] and result["statements"] == 0


def test_the_schema_is_one_a_strict_service_accepts():
    def strict(schema):
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False and sorted(schema["required"]) == sorted(schema["properties"])
            for inner in schema["properties"].values():
                strict(inner)
        elif schema.get("type") == "array":
            strict(schema["items"])

    strict(summary_check.SCHEMA)
