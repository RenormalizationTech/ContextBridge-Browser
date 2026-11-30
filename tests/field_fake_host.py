"""Native Messaging fixture for field tests. Uses the real request validator."""
import json
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native"))
from common import question_input

log = Path(sys.argv[1])
protocols = {
    "claude": ("claude-ask-v4", "claude-cli-v2"),
    "agy": ("agy-ask-acp-v3", "agy-cli-v1"),
    "copilot": ("copilot-cli-acp-v2", "copilot-cli-v2"),
}


def send(**message):
    wire = json.dumps(message).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(wire)) + wire)
    sys.stdout.buffer.flush()


FORM_REPLACEMENTS = {
    'Fill the badge-name field using the fixture profile.': 'Morgan Fixture',
    'Fill the organisation field using the fixture profile.': 'Example Robotics Club',
    'Fill the workshop goals field using the fixture profile.': 'Practice reading a circuit diagram.\nBuild a simple circuit.',
}

FACT_LABELS = {
    "What name should appear on your badge?": "Badge name",
    "Which organisation are you representing?": "Organisation",
    "What would you like to learn at the workshop?": "Workshop goals",
    "Where should we send the reminder?": "Reminder email",
    "Which session works for you?": "Session",
    "Which format would you prefer?": "Format",
}


turn = 0
while header := sys.stdin.buffer.read(4):
    request = json.loads(sys.stdin.buffer.read(struct.unpack("=I", header)[0]))
    kind = request["type"]
    if kind == "models":
        send(type="models", defaultModel="fixture", models=[])
        break
    if kind in ("capabilities", "hello"):
        send(type="capabilities", attachment="utf8-text-v1")
        if kind == "capabilities":
            break
    if kind == "select_provider":
        provider = request["provider"]
        protocol, consent = protocols[provider]
        send(type="provider_selected", provider=provider, protocol=protocol, consent=consent, attachment="utf8-text-v1")
    if kind == "consent":
        assert request["provider"] == provider
        send(type="consent", provider=provider, granted=True)
    if kind == "ask":
        payload = json.loads(question_input(request))
        turn += 1
        with log.open("a") as stream:
            stream.write(json.dumps({**payload, "turn": turn}) + "\n")
        instruction = payload["question"].split("User instruction: ")[-1]
        if instruction == "delayed":
            time.sleep(1)
        if payload["question"].startswith("Match only supplied facts"):
            context = json.loads(payload["page"]["text"])
            facts = {fact["label"]: fact["id"] for fact in context["facts"]}
            text = json.dumps([[field["id"], facts.get(FACT_LABELS[field["question"]])]
                               for field in context["questions"]])
        elif instruction in FORM_REPLACEMENTS:
            text = json.dumps({"replacement": FORM_REPLACEMENTS[instruction]})
        elif instruction == "Complete all form questions in one proposal.":
            text = json.dumps({"answers": list(FORM_REPLACEMENTS.values())})
        elif instruction == "What name should appear on your badge?":
            text = "Synthetic provider received the current value: " + payload["page"]["text"]
        elif payload["question"].startswith("Propose replacement"):
            text = {
                "invalid": '{"replacement":"changed","selector":"#neighbor"}',
                "delete": '{"replacement":""}',
                "markup": '{"replacement":"<b>literal</b>"}',
                "single": '{"replacement":"New Name"}',
            }.get(instruction, json.dumps({"replacement": "replacement\n  second line"}))
        else:
            text = "Fixture answer"
        send(type="delta", text=text[:8])
        send(type="delta", text=text[8:])
        send(type="done", status="completed")
