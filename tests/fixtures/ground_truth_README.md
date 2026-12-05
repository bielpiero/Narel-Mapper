# Reference annotations

The `expected` field in M1–M4 is a hypothesis, NOT verified ground truth.
Use `tests/evaluation/make_annotation_template.py` and independently review each
instruction against the before/candidate/after map. Store adjudicated reference
maps or structured edit intents here only after manual verification.

Record the annotator and the exact code/model revision. Never call an `accept`
a semantic success without checking that the requested operation occurred.
