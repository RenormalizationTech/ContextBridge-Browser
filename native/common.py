"""Shared validation and errors for the browser bridge."""

import json
import re

ATTACHMENT_EXTENSIONS = (".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".tex")
BAD_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class SessionError(Exception):
    pass


def chat_preferences(value):
    if not isinstance(value, dict) or value.keys() - {'model', 'effort'}:
        raise SessionError('Invalid chat settings.')
    for name in value.values():
        if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,199}', name):
            raise SessionError('Invalid chat setting.')
    return value.copy()


def question_input(message):
    question = message.get("question")
    page = message.get("page")
    if not isinstance(question, str) or not question.strip() or len(question) > 4000:
        raise SessionError("Enter a question of up to 4,000 characters.")
    if not isinstance(page, dict) or page.get("source") not in ("selection", "page", "field"):
        raise SessionError("A browser page or selection is required.")
    for field, limit in (("text", 24000), ("title", 300), ("origin", 2048)):
        if not isinstance(page.get(field), str) or len(page[field]) > limit:
            raise SessionError("Invalid browser context.")
    if page["source"] != "field" and not page["text"].strip():
        raise SessionError("The current page has no readable text.")
    payload = {
        "question": question,
        "page": {field: page[field] for field in ("source", "text", "title", "origin")},
    }
    if "attachment" in message:
        attachment = message["attachment"]
        if not isinstance(attachment, dict) or set(attachment) != {"name", "text"}:
            raise SessionError("Invalid attachment.")
        name, text = attachment["name"], attachment["text"]
        if (not isinstance(name, str) or not 0 < len(name) <= 200 or
                not name.lower().endswith(ATTACHMENT_EXTENSIONS) or
                "/" in name or "\\" in name or BAD_CONTROLS.search(name)):
            raise SessionError("Invalid attachment name.")
        if not isinstance(text, str) or not text.strip() or BAD_CONTROLS.search(text):
            raise SessionError("Invalid attachment text.")
        try:
            name.encode("utf-8")
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError:
            raise SessionError("Invalid attachment text.") from None
        if size > 16 * 1024:
            raise SessionError("Attachment exceeds 16 KiB.")
        payload["attachment"] = {"name": name, "text": text}
    return json.dumps(payload, ensure_ascii=True)
