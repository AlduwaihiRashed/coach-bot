# Local AI implementation plan

Status — future phase. Tracking remains available with inference disabled.

## 1. Model and interface

Inventory CPU, GPU, VRAM, RAM and any existing Ollama endpoint. Test locally available Gemma and Qwen candidates using the same English and Arabic examples. Measure peak memory, response time, numeric fidelity and structured output validity. Pick the smallest model that passes. Configure endpoint and model independently of bot code. Keep the service private. Send only the fields required for each request, excluding Telegram identifiers, secrets and photos.

Use an asynchronous worker, bounded queue, request timeouts and a feature switch. Treat meal and plan text as data. Give the model no database write access or tools. Validate responses against schemas in Python. Never change logged facts, targets or plans from model output alone.

## 2. Input assistance

- Route known buttons and deterministic formats first. For a free-text meal, extract ingredients, portions, units, cooking method and ambiguities. Match trusted nutrition records or saved products, then calculate portions in Python. Ask one focused question for missing quantities. Present the assumptions, totals and confidence for confirmation. Save estimates with source and provenance in a versioned migration. Support edit and cancel.
- Convert informal workout plans to the existing weekday/exercise syntax. Validate set counts and rep ranges using the current parser. Preview the entire schedule and highlight changes before confirmation. Preserve active session snapshots.
- On failure offer manual input immediately and discard unconfirmed drafts. Benchmark mixed-language meals, unit conversions, absent ingredients and malformed model responses.

## 3. Weekly evidence

Add dated fitness objectives and configurable report preferences. Build seven completed local days ending Tuesday for the default Wednesday 10 AM Asia/Dubai delivery. Compare with the preceding seven days and a four-week baseline. Use the effective plan and targets for each date. Keep incomplete logs separate from confirmed full days.

Compute exercise-level load and rep changes, comparable volume, adherence, personal records and low-rating reasons in Python. Distinguish unknown ratings, ongoing workouts and plan changes. For intake show logged totals, target differences, estimated share and coverage. For body trends separate measurement conditions and avoid overinterpreting sparse readings. Include muscle data only where recorded.

## 4. Generation and delivery

Render all numbers from computed fields. Ask the model for short training, intake and overall interpretations referencing evidence IDs plus at most three priorities. Require sustained evidence before suggesting plan changes. Reject unsupported claims and avoid deficit conclusions from partial days. Limit the final message to one short Telegram screen when possible.

Persist a weekly report record keyed by owner and window end. Check due windows at startup and periodically. Default to Wednesday, allow Tuesday through Thursday and warn if the chosen day becomes a training day. Use a worker lease, store generated content and record Telegram message IDs after sending. Retry known failures with backoff. Flag uncertain delivery after a timeout for reconciliation to avoid blind duplicates. Deliver the numerical report on inference failure.

## 5. Acceptance

Use synthetic weeks covering missing days, new plans, repeated low ratings, conflicting body states and no history. Assert correct local boundaries, arithmetic, schema rejection, no automatic writes, missed-run recovery and no repeat send after acknowledged delivery. Simulate slow or offline inference while logging sets. Review sample reports with the owner before enabling scheduled delivery.
