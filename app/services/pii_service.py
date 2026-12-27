
import hashlib
import threading
from collections import Counter, OrderedDict

from presidio_analyzer import (
    AnalyzerEngine,
    Pattern,
    PatternRecognizer
)
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig


REDACTION_CACHE_SIZE = 2048


class PIIService:

    def __init__(self):

        # Initialize Presidio's detection engine
        self.analyzer = AnalyzerEngine()

        # Initialize Presidio's anonymization engine
        self.anonymizer = AnonymizerEngine()

        # Register custom Indian recognizers
        self._register_custom_recognizers()

        # Nothing here uses sentence structure, and parsing it is slow.
        self.analyzer.nlp_engine.nlp["en"].disable_pipe("parser")

        # System prompts and chat history repeat on every request. Keyed by
        # hash so that no unredacted text is kept in memory.
        self._redacted = OrderedDict()

        # Scanning is pure CPU work, so scans in parallel threads only slow
        # each other and the event loop down.
        self._scan_lock = threading.Lock()

    def _register_custom_recognizers(self):

        # Indian IFSC code
        ifsc_recognizer = PatternRecognizer(
            supported_entity="IN_IFSC",
            patterns=[
                Pattern(
                    name="ifsc_pattern",
                    regex=r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
                    score=0.6
                )
            ],
            context=["ifsc", "bank", "branch", "bank code"]
        )

        # Indian passport number
        passport_recognizer = PatternRecognizer(
            supported_entity="IN_PASSPORT",
            patterns=[
                Pattern(
                    name="passport_pattern",
                    regex=r"\b[A-Z][0-9]{7}\b",
                    score=0.5
                )
            ],
            context=["passport", "passport number", "travel document"]
        )

        self.analyzer.registry.add_recognizer(ifsc_recognizer)
        self.analyzer.registry.add_recognizer(passport_recognizer)

    def detect_pii(self, text: str, entities=None):

        if not text:
            return []

        results = self.analyzer.analyze(
            text=text,
            language="en",
            entities=entities
        )

        return results

    def redact_text(self, text: str, entities=None):

        if not text:
            return text

        key = (
            hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest(),
            tuple(entities or ())
        )
        cached = self._redacted.get(key)
        if cached is not None:
            return cached

        with self._scan_lock:
            redacted = self._redact(text, entities)

        self._redacted[key] = redacted
        while len(self._redacted) > REDACTION_CACHE_SIZE:
            try:
                self._redacted.popitem(last=False)
            except KeyError:
                break  # Another thread emptied it first.

        return redacted

    def _redact(self, text: str, entities=None):

        results = self.detect_pii(
            text=text,
            entities=entities
        )

        operators = {
            "DEFAULT": OperatorConfig(
                "replace",
                {"new_value": "[REDACTED]"}
            )
        }

        # Give each detected entity its own placeholder
        for entity in results:

            entity_type = entity.entity_type

            operators[entity_type] = OperatorConfig(
                "replace",
                {"new_value": f"[{entity_type}]"}
            )

        anonymized = self.anonymizer.anonymize(
            text=text,
            analyzer_results=results,
            operators=operators
        )

        return anonymized.text

    def redact_messages(self, messages: list[dict], entities=None):

        redacted_messages = []

        for message in messages:

            updated_message = message.copy()

            content = updated_message.get("content")

            if isinstance(content, str):

                updated_message["content"] = self.redact_text(
                    content,
                    entities=entities
                )

            redacted_messages.append(updated_message)

        return redacted_messages

    def get_detection_summary(self, text: str):

        results = self.detect_pii(text)

        counts = Counter(
            result.entity_type
            for result in results
        )

        return {
            "total_detections": len(results),
            "entities": dict(counts)
        }


pii_service = PIIService()
