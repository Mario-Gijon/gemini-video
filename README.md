# Gemini Video Playground · GV-H1

A small synchronous Python core for a future interface. H1 contains no GUI or command that submits a request. The unit tests use only fake clients and temporary files.

## Offline verification

```sh
python3 -m unittest discover -s tests -v
```

Python 3.14 was used. The core and tests use the standard library. The optional SDK factory imports `google.genai` only when explicitly called by a future integration. No dependencies are installed or services contacted by the tests.

## Core

- `gemini_video.options` exposes model capabilities, immutable options, validation and the effective request. The default is `gemini-helium`, AGENTIC, HIGH thinking and HIGH media resolution. AGENTIC rejects FPS and omits video metadata. STATIC and AUTO accept an optional FPS in `(0, 24]` through video metadata. No FPS is sent when unset.
- `gemini_video.worker.VideoWorker` accepts an injected SDK-compatible client and a `Credential`. Its synchronous `run` accepts a local path, free prompt, options and an optional progress callback. Events contain only fixed status strings. It uploads once, polls with a deadline, generates once after ACTIVE, and attempts deletion of its own upload in a finally block. Requests have timeouts and one SDK attempt. Generation has a ten-minute timeout. A cleanup failure is surfaced on the result or error. MAX_TOKENS is marked partial and remains available to copy or save.
- `WorkerError.code` and `cleanup_failed` are safe for display. Raw SDK exceptions, prompts and file URIs are never included in diagnostics. Returned text excludes thought parts and redacts the configured key and uploaded URI if echoed.
- `gemini_video.metrics` retains reported counts and allowlisted modality details. Missing values remain null. Estimates use Decimal and include tariff provenance. The Standard Helium snapshot is dated 2026-12-21, with USD per million tokens of 1.50 input, 7.50 output including thinking, and 0.075 cache read. The supplied pricing source is [Google AI Studio pricing](https://aistudio.google.com/docs/pricing#gemini-helium), and the [usage contract](https://aistudio.google.com/api-reference/generate-content) describes the reported fields. No pricing is fetched automatically.
- AGENTIC and AUTO input accounting is conservatively unavailable. Output plus thinking is estimated only when both counts exist. STATIC input is estimated only with a complete cache partition, zero reported tool tokens and cache no greater than prompt. Total tokens are never used as a pricing base. Estimates may be partial or unavailable and are not billing records.
- `gemini_video.export.save_result` writes a UTF-8 text file and JSON sidecar with effective options, usage, timings, estimate and completion status. The caller chooses a directory and simple stem. Existing files are protected unless the caller explicitly passes `overwrite=True`. The two files are published individually, so an I/O failure during an authorized overwrite can leave a mixed pair. Temporary files are cleaned up.
- `gemini_video.credentials.CredentialStore` uses `$XDG_CONFIG_HOME/gemini-video/.env` or `~/.config/gemini-video/.env`. Explicit saves use a private 0700 directory and atomic 0600 file replacement. Symlinks, hard-linked files, unsafe permissions and malformed settings are rejected. There is no migration or environment-key lookup. The file format is one `GEMINI_API_KEY=...` line. The key is redacted in the credential representation.

## H2 integration

Run the synchronous worker off the UI thread and marshal its progress events back to the UI. Keep the credential separate from options and results. Construct an SDK client only after the user explicitly starts a live operation. Ask before overwriting exports and pass consent through the overwrite argument. Copy and save partial results normally.

H1 was verified with fake SDK shapes only. Live SDK compatibility, service availability, billing behavior and actual network timeouts remain unverified. No GUI, live authentication, upload or generation was exercised.
