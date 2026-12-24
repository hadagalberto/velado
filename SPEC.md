# velado — pseudonimização de dados pessoais brasileiros para pipelines de LLM

## Purpose

Brazilian companies want to send support tickets, contracts, medical notes and chat logs to LLM APIs, but LGPD (Lei 13.709/2018) makes personal data in those prompts a liability. `velado` finds Brazilian personal data in text, replaces it with consistent pseudonyms before the text leaves the company, and restores the originals in the model's answer, including while the answer is streaming.

Python ≥ 3.11 library + CLI. Pure Python core (regex + validators); optional extras for crypto and SDK integrations.

## Detection

Each detector returns spans `(start, end, entity, value, normalized, confidence, detector_id)` over the ORIGINAL text, even after normalisation.

Deterministic, check-digit validated identifiers (cite the official rule for each in code):
- CPF; CNPJ, numeric and the alphanumeric CNPJ (IN RFB nº 2.229/2024, check digits over ASCII values minus 48);
- CNH, PIS/PASEP/NIT/NIS, título de eleitor (with UF code rules), RENAVAM, CNS (cartão SUS, definitive and provisional);
- credit card PANs (Luhn + IIN/length table), Pix EVP keys (UUID v4), boleto/convênio linha digitável;
- CEP, Brazilian phone numbers (landline/mobile, with/without +55, DDD validation against the ANATEL DDD list), e-mail, IPv4/IPv6, vehicle plates (old and Mercosul).
- Detection must be robust to formatting noise: dots/dashes/slashes/spaces, digits split by spaces, full-width and other Unicode decimal digits, zero-width characters, line breaks inside numbers. Check-digit failures are reported with low confidence (configurable) because typos are common.

Milestone 1 exposes detect and normalize. Offsets are half-open Python string
indices, so callers can slice the original text directly. Shape matches and valid
checksums have confidence 1.0. Invalid checksums default to 0.3 and can be
suppressed. Where formats collide, explicit labels and conventional formatting
provide stronger evidence, and equally ranked matches on the same span are
retained. This preserves ambiguity in unlabeled values such as PIS and RENAVAM
without swallowing separately formatted identifiers.

Contextual / probabilistic:
- Person names: gazetteer of Brazilian first names and surnames built from public aggregate statistics (IBGE “Nomes no Brasil”, Censo 2010/2022 aggregated frequency tables; aggregated counts are not personal data — document the source and licence; ship a compact pre-built list, regenerate with a script), plus capitalisation, particles (“da”, “dos”, “de”), honorifics (“Sr.”, “Dra.”), and context cues (“paciente”, “cliente”, “nome:”). Must avoid flagging common capitalised words, city names and brands: keep a curated stop list and measure it.
- Addresses: logradouro types (Rua, Av., Travessa, Rodovia…), number, complemento, bairro, cidade/UF, CEP.
- Dates of birth and ages when context says so; RG numbers when context says so (no universal check digit — say so).
- Bank agency and account numbers with banking context. Recognition is contextual because institutions use different formats and check-digit rules.
- A plug-in interface so users can add a NER model (e.g. spaCy pt) without making it a dependency. Ship one optional extra that is tested with a fake model.

Milestone 2 adds the contextual entities to `detect`. Built-in contextual scores
express rule evidence. The optional NER callable receives unmodified text and
returns original string offsets with model or caller confidence. A shared
resolver prefers explicit identifier labels over inferred numeric shapes and
keeps the CEP of a recognized address inside its address span. Name rules and
NER compete by confidence below explicit identifiers and structured addresses.
Entity filtering occurs before resolution so a caller can request CEP alone.
The packaged gazetteer takes a fixed slice of IBGE's national Censo 2022
rankings to keep install size small. Detection uses the packaged file offline.

Review 2026-12 decisions for detection (see `docs/REVIEW-2026-12.md`): a
recognised name keeps following capitalised tokens outside the gazetteer,
except field labels, field words and acronyms after a mixed-case name,
because truncation sent rare surnames to the model in clear. With a person
cue, an IBGE surname may start a name, and after a field label or title an
unlisted capitalised token may too if the span also contains an IBGE token.
No official CNH check-digit rule is published and the public variants
disagree when the first remainder is 10, so detection accepts either
variant there and surrogates avoid those bases.

Audit 2026-12-24 decisions for detection (see `docs/AUDIT-2026-12-24.md`):
- An underscore separates words, because models write `_emphasis_` and files
  are named `cpf_12345678909.pdf`. A number joined to a word by an underscore
  needs a label, a conventional mask or valid check digits, since identifiers
  such as `IMG_20231224` are common.
- A slash separates alternatives, except between a number and a digit where
  only a mask, a mobile number or valid CPF, CNPJ or card digits decide.
- An unlabelled plate or alphanumeric CNPJ that reads as ordinary words and a
  number is dropped, because "dez 2023" was replaced in normal prose. Real
  plates with those letters need a label.
- An unknown entity name in `entities` raises ValueError, because an empty
  result would send the data in clear.

## Pseudonymisation

Strategies, chosen per entity type:
- `token`: `<<CPF_1>>`, `<<NOME_2>>` — stable per session.
- `surrogate`: format-preserving fakes that pass the same validators (a fake CPF with valid check digits, a fake name drawn from the gazetteer with the same number of tokens and grammatical gender when inferable, a fake phone in the same DDD). Surrogates must never collide with an original value in the same text and must be deterministic per session key.
- `mask`: `***.456.789-**` style partial masking.
- `hash`: keyed HMAC-SHA-256 (truncated, documented), for analytics.
- `redact`: `[CPF]`, irreversible.

Milestone 3 defaults to tokens and keeps exact original spellings for reversible
strategies, so a round trip can recover source formatting. Masks, hashes and
redactions create no restore mapping. HMAC-SHA-256 uses the session key, an
entity-specific input and a 128-bit output. Surrogates may use canonical display
formats and keep detectable shape without preserving every field in a structured
address. Name categories come from aggregate IBGE rankings with a 10:1 evidence
threshold so uncertain cases can use the general name pool. A collision with an
existing alias or exhaustion of the substitute domain fails the operation to
preserve mappings already used by callers.

## Vault and restoration

- A session vault maps pseudonym → original. In-memory by default; optional encrypted file vault (AES-256-GCM via `cryptography`, key from env or KMS callback), with TTL and explicit `destroy()`.
- `restore(text)` replaces pseudonyms in model output. Must handle the model rewriting the pseudonym: case changes, punctuation changes in surrogate CPFs/phones, first-name-only references to a full surrogate name, and tokens inside JSON strings.
- Streaming restorer: feed chunks (as they arrive from an LLM stream), emit restored text as early as possible, never emit a partial pseudonym, never hold more than the longest pseudonym of buffered text. Property test: any chunking of the same stream yields identical output.

Milestone 3 stores file sessions as an AES-256-GCM payload in SQLite to serialize
concurrent writes and commit the session atomically. A fixed TTL does not renew
on access. Destruction clears the active payload and retains a tombstone so
other handles can detect it. The API restores literal aliases within JSON strings
and escapes the resulting values. Bounded streaming recognizes alternate CPF
and phone spellings up to the published alias width and restores an abbreviated
name to its original first name. Escaped spellings of the alias itself are
outside the matching grammar so streaming can preserve existing JSON escapes
within the same lookahead bound.

Review 2026-12 decisions (see `docs/REVIEW-2026-12.md`):
- Automatic JSON mode also restores aliases outside JSON strings, without
  escaping, because model prose such as `[1] ...` resembles JSON and was left
  unrestored. Explicit `json_strings=True` still restores strings only.
- Literal and token aliases match after case folding, removing diacritics of
  precomposed letters and reading any whitespace as one space, because IBGE
  surrogate names are ASCII and models restore Portuguese accents. The
  mapping is one unit per case-folded unit, so the lookahead bound is kept.
  Collision checks use the same folding.
- New vault files are created with mode 0600 and new CLI vault directories
  with 0700 on POSIX, because SQLite's default 0644 exposed the ciphertext
  to other local users.

Audit 2026-12-24 decisions (see `docs/AUDIT-2026-12-24.md`):
- A token matches with its underscores escaped as in Markdown (`<<CPF\_1>>`),
  because models write it that way. The backslashes do not count towards the
  width, so the lookahead bound for tokens becomes the longest token plus one
  character per underscore.
- An underscore is a word boundary for surrogates, as in detection.
- Automatic JSON mode escapes only what RFC 8259 section 7 requires, because
  the mode also handles prose. Explicit `json_strings=True` stays ASCII.
- The repr of the vault state omits the key and the originals, because error
  trackers record local variables.

## Integrations (optional extras)

- `velado.integrations.openai` and `velado.integrations.anthropic`: wrap the official Python SDK clients so `messages.create` / `chat.completions.create` (sync, async, streaming, tool calls and tool results) are pseudonymised on the way out and restored on the way back. Tests use the SDKs with an `httpx.MockTransport` (no network, no keys).
- Plain function API for everything else.

Milestone 4 provides adapters around caller-owned SDK clients and a
caller-selected vault. The adapters target the httpx-based OpenAI 2.x and
Anthropic 0.x SDKs for MockTransport compatibility. Text deltas use the
core streaming restorer with independent state per choice or block.
JSON tool arguments are decoded at the end of the choice or block and
limited to 1,048,576 characters per call. This allows correct escaping
when originals contain quotation marks and keeps object keys intact.

`pseudonymize_data` and `restore_data` walk decoded JSON and give the detector
the field name as a label (audit 2026-12-24). A value such as `{"nome": "João"}`
has no other context, and tool results usually have this shape. The adapters
use the same functions. A NER model still receives the unmodified value.

## CLI

- Milestone 2 implements `velado scan <file|->` for UTF-8 input, with a table
  by default and a JSON findings array when selected. Exit statuses distinguish
  input errors and invalid arguments. Findings and empty results both succeed.
- `velado pseudonymize <file|-> --session <id> [--strategy ...]` and `velado restore`.
- `velado eval` — run the bundled evaluation corpus and print precision/recall/F1 per entity.
- JSONL batch mode for large files; exit codes documented.

Milestone 3 adds the pseudonymize and restore commands over an encrypted session
selected by ID. JSONL processes one object per line with a string `text` field so
batch callers can retain their own metadata and consume completed records
incrementally. Earlier records remain committed when a later record fails.

## Evaluation

- A synthetic labelled corpus generator (realistic support tickets, contracts, clinical notes, WhatsApp-style messages, in Portuguese) using only synthetic values, plus a separate hand-written adversarial set (noise, line breaks, near-miss numbers that fail check digits, names that are also common words: “Rosa”, “Luz”, “Leão”, cities like “São Paulo” vs person “Paulo”).
- CI gate on per-entity precision and recall thresholds, reported in `docs/evaluation.md`. Thresholds are set from a measured baseline and may only go up.
- ReDoS safety: every pattern tested against adversarial long inputs with a step/time bound; linear-time scanning (benchmark opt-in).

Milestone 4 measures exact entity and original-span precision and recall on
the fixed seed corpus plus a separate adversarial set. The CI gate uses
unrounded thresholds set from measured counts and reports F1 alongside them.
Regex tests isolate bounded hostile inputs in processes with a liveness
deadline. The opt-in throughput test samples scaling on a fixed detection
workload. Global linear complexity and production-data accuracy remain
unproven.

## LGPD notes

`docs/lgpd.md` (pt-BR) explains, citing the law text from planalto.gov.br: pseudonimização (art. 13, §4º), anonimização (art. 5º, III and XI; art. 12), why pseudonymised data is still personal data, and what velado does and does not guarantee. Not legal advice.

## Quality bar

- Python 3.11–3.14, hatchling, src layout, `py.typed`, mypy --strict, ruff (lint + format), pytest + hypothesis, coverage ≥ 90 %.
- CI (GitHub Actions): ubuntu, windows, macos × Python 3.11 and 3.14 (plus 3.12/3.13 on ubuntu); lint, types, tests, eval gate, build sdist/wheel and `twine check`.
- Docs: README.md (pt-BR primary) + README.en.md, `docs/` for detectors, strategies, streaming, integrations, evaluation, LGPD. The test suite executes README and guide examples.
- Install from git/source documented. Nothing is published to PyPI.

Milestone 5 ships the changelog and contribution guide in the source
distribution alongside the user guides. The README installation tests point
the documented Git URL at a local, one-commit clone of the current checkout so
CI can verify the commands independently of network availability and changes
on the default branch. The tests use pip 26.2 or later to disable partial
cloning for that shallow local remote, where filtered clones can hang.
