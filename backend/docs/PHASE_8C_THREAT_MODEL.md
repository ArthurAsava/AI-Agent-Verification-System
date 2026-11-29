Risk scenario	Signal	Limitation
Identity mismatch	Extracted identity conflicts with agent profile	OCR errors can cause false positives
Low-quality document	Blur, poor contrast or unreadable text	Poor quality is not evidence of fraud
Missing identity evidence	Required fields are unavailable	May indicate incomplete onboarding
Conflicting identity fields	Multiple incompatible extracted values	Requires reliable extraction evidence
Duplicate document	Same SHA-256 across different agents	Shared or resubmitted files require investigation
Repeated failed attempts	Multiple relevant failed checks in a bounded period	Retries may be legitimate
Tampered stored content	Stored checksum differs from downloaded bytes	Integrity failure, not proof of who altered it