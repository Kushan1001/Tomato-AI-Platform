"""Removes personal identifiers before text reaches a model, a log or a trace.

Exact patterns are used instead of a language model. A language model also hides
places, dates and names, which changes the question: "capital of France" and
"capital of Germany" both became "capital of [LOCATION]". \\d also matches Hindi
digits, so Hindi text is covered too.
"""

import re

SEP = r"[\s.\-]?"
START = r"(?<![\w])(?<!\d[\s.\-])"
END = rf"(?!{SEP}\d)(?!\w)"

HINDI_DIGIT = "(?:शून्य|एक|दो|तीन|चार|पांच|पाँच|छह|छः|छे|सात|आठ|नौ)"


def _luhn(text):
    digits = [int(c) for c in text if c.isdigit()][::-1]
    total = sum(digits[0::2]) + sum(sum(divmod(2 * d, 10)) for d in digits[1::2])
    return total % 10 == 0


# Order matters: the first pattern that matches a piece of text wins.
PATTERNS = [
    ("EMAIL_ADDRESS", re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), None),
    ("PAN", re.compile(r"\b[A-Z]{5}[ \-]?\d{4}[ \-]?[A-Z]\b", re.I), None),
    ("CREDIT_CARD", re.compile(rf"{START}\d(?:[ \-]?\d){{12,18}}{END}"), _luhn),
    ("PHONE_NUMBER", re.compile(
        # Indian mobile, with or without +91 or 0
        rf"(?:\+|{START})(?:91{SEP}|0{SEP})?[6-9६-९](?:{SEP}\d){{9}}{END}"
        # International, such as +1 415 555 0100
        r"|\+\d{1,3}(?:[\s.\-]?\(?\d{2,4}\)?){2,4}(?!\d)"
        # (415) 555-0100
        r"|(?<!\w)\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}(?!\w)"
        # A number spoken in Hindi: नौ आठ सात ...
        rf"|(?:{HINDI_DIGIT}[\s,\-]*){{9,}}{HINDI_DIGIT}"
    ), None),
    ("AADHAAR", re.compile(rf"{START}\d{{4}}{SEP}\d{{4}}{SEP}\d{{4}}{END}"), None),
    ("IN_IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), None),
    ("IN_PASSPORT", re.compile(r"(?<=passport )(?:number |no\.? |is )*[A-Z]\d{7}\b", re.I), None),
]


class PIIService:

    def redact_text(self, text: str):

        if not text:
            return text

        for name, pattern, valid in PATTERNS:
            text = pattern.sub(
                lambda m: f"[{name}]" if valid is None or valid(m.group()) else m.group(),
                text
            )

        return text

    def redact_messages(self, messages: list[dict]):
        """Return copies with message text and tool arguments redacted."""

        redacted = []

        for message in messages:

            message = dict(message)

            if isinstance(message.get("content"), str):
                message["content"] = self.redact_text(message["content"])

            if message.get("tool_calls"):
                message["tool_calls"] = [
                    {**call, "function": {
                        **call.get("function", {}),
                        "arguments": self.redact_text(call.get("function", {}).get("arguments") or "")
                    }}
                    for call in message["tool_calls"]
                ]

            redacted.append(message)

        return redacted


pii_service = PIIService()
