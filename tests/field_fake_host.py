"""Native Messaging fixture for field tests. Uses the real request validator."""
import json
import os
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


matrix = "--providers" in sys.argv
access = "--access" in sys.argv
previous_question = None
provider = "codex"
turn = 0
while header := sys.stdin.buffer.read(4):
    request = json.loads(sys.stdin.buffer.read(struct.unpack("=I", header)[0]))
    kind = request["type"]
    if matrix:
        if kind == "select_provider":
            provider = request["provider"]
        if kind not in ("capabilities", "models"):
            with log.open("a") as stream:
                stream.write(json.dumps({"connection": os.getpid(), "provider": provider, **request}) + "\n")
        reject = log.with_suffix(".reject")
        if kind in ("hello", "select_provider") and reject.exists():
            reject.unlink()
            send(type="capabilities" if kind == "hello" else "provider_selected", protocol="obsolete")
            continue
        if kind == "models":
            name = request.get("provider", "codex")
            send(type="models", defaultModel="basic", models=[
                dict(id="basic", label="Basic", efforts=["low"], defaultEffort="low"),
                dict(id=name + "-plus", label="Plus", efforts=["medium", "high"], defaultEffort="medium"),
            ])
            break
        if kind == "cancel":
            send(type="done", status="interrupted")
            continue
        if kind == "ask":
            payload = json.loads(question_input(request))
            turn += 1
            if payload["question"].startswith("Propose replacement"):
                answer = '{"replacement":"Reviewed text"}'
            elif payload["question"] == "Check recovery after cancellation":
                answer = "Recovered" if provider != "codex" else r"""Recovered

## **Result**

\[\int_0^1 x^2\,dx = \frac{1}{3}\]

| A | B |
|---|---|
| 1 | 2 |

~~~python
print("hello")
~~~

~~~svg
<svg viewBox="0 0 200 100"><title>Circle</title><!-- shape -->
<text x="88" y="50" font-family="'Helvetica Neue', 'Arial', sans-serif">Circle</text>
<circle cx="50" cy="50" r="25" fill="#106a4e"/></svg>
~~~

[Source](https://example.org/) <https://example.org>"""
            elif turn == 1:
                passage = payload["page"]["text"]
                attachment = payload["attachment"]["text"]
                answer = passage + " " + attachment
            elif turn == 2:
                code = payload["page"]["text"].split("Follow-up page: ")[1].split()[0]
                answer = attachment + " " + passage + " " + code
            elif turn == 3:
                send(type="delta", text="Streaming")
                continue  # Wait for the panel's cancel frame.
            else:
                raise AssertionError("Unexpected provider fixture turn")
            send(type="delta", text=answer[:4])
            send(type="delta", text=answer[4:])
            send(type="done", status="completed")
            continue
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
        record = {**payload, "turn": turn}
        if access:
            record["connection"] = os.getpid()
        with log.open("a") as stream:
            stream.write(json.dumps(record) + "\n")
        instruction = payload["question"].split("User instruction: ")[-1]
        if instruction == "delayed":
            time.sleep(1)
        if access:
            text = f"Previous question: {previous_question or 'none'}"
            previous_question = payload["question"]
        elif payload["question"].startswith("Match only supplied facts"):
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
