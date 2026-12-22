# Gemini Video Playground · GV-H2

A standalone Spanish desktop application using WebView, with a GTK 4 fallback and the existing project virtual environment. No installation or network access is needed for the offline workflow.

## Run

From the project directory:

```sh
.venv/bin/python -m gemini_video --help
.venv/bin/python -m gemini_video --offline-demo
.venv/bin/python -m gemini_video
```

The last command opens the main WebView. In Ajustes, copy each project name manually from AI Studio and add its API key using the masked field. Select a project above Modelo before analysis. Names are local labels, not verified accounts or Google project IDs. The last manually selected profile is remembered; deleting it leaves no selection until you explicitly choose another. Each run captures its project and credential when Analizar is pressed, and its original label appears in metrics and the JSON sidecar.

Profiles use separate private key files and metadata under `$XDG_CONFIG_HOME/gemini-video` (or `~/.config/gemini-video`): the directory must be owned by the user with mode 0700 and files mode 0600. The old `.env` is left untouched and is not read or migrated by profiles. There is no automatic project switching, quota management, online key validation, account creation, or project creation. Avoid putting a secret in a project name. The GTK fallback is available with `--gtk`; it can select and use existing profiles but profile management is available only in the main WebView. The GTK offline demo and smoke remain available with `--offline-demo` and `--offline-smoke`.

The demo uses fixed simulated output and never accesses credentials or the SDK. Select a project and enter an instruction. A local video is optional and can be removed explicitly to return to text input. Media controls appear only with a video. In AGENTIC mode FPS is unset and disabled. STATIC and AUTO support optional FPS up to 24. Results can be copied or saved as Markdown or text with a JSON sidecar. Existing destinations require confirmation. MAX_TOKENS results remain available with a warning and are never retried automatically.

Text input generates one response without file operations. Its JSON identifies the input as `text`, retains reported usage and timing, and records upload and processing as null. The existing tariff does not establish a text-only consumption contract, so the estimate is unavailable. Video requests and estimates retain their existing handling. See GV-02 verification (validation evidence kept outside the public repository).

The optional launcher generator prints an unregistered desktop entry using this checkout's interpreter and working directory:

```sh
.venv/bin/python scripts/make-launcher.py
```

No desktop entry is registered by the generator.

## Offline verification

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/offline-smoke.py
.venv/bin/python scripts/gtk-profile-smoke.py
.venv/bin/python scripts/rv2-webview-smoke.py
.venv/bin/python scripts/browser-demo-e2e.py
```

The smoke runner creates temporary HOME and XDG directories, starts an isolated D-Bus and Xvfb session and exits automatically. It exercises GTK startup, synthetic project selection, text and video input, FPS state, single-worker dispatch, simulated results and partial warnings. It requires permission to create local sockets and an X server. If sandbox restrictions deny these operations, run the same command in an authorized environment. Do not change sandbox protections.

For a manual visual check, open `--offline-demo` in an authorized desktop session. Check the narrow and wide layouts, the native file chooser, and Save As with disposable files.

## Implementation and limits

- The synchronous H1 worker is dispatched on one background thread. GTK updates use GLib idle callbacks. Closing is deferred while analysis is running.
- The model is `gemini-helium`. The installed SDK's pure conversion function is tested offline for FPS serialization. No real SDK client is constructed by tests or startup.
- Reported counts remain unavailable when absent. Standard tariff estimates use the H1 snapshot dated 2026-12-21, with source and date shown in the UI and metadata. AGENTIC and AUTO input partitions cannot be reconciled safely. Estimates may be partial or unavailable. Actual charges are unverified.
- The response and JSON are published individually. An I/O failure during an authorized overwrite can leave a mixed pair. Export errors are reported without raw exception text.
- The live SDK path, authentication, upload, generation, remote cleanup and billing have not been tested. No network calls, uploads, key validation or billing checks were performed during H2.

## WebView RV2

La interfaz alternativa se abre con
`.venv/bin/python -m gemini_video --webview-demo` para una simulación offline,
o `--webview` para el modo normal. WebView es la opción predeterminada; usa `--gtk` para recuperar GTK 4.
Consulta RV2 (validation evidence kept outside the public repository) para pruebas y QA-02 (validation evidence kept outside the public repository) para el lanzador local y su restauración.
See GV-01 (validation evidence kept outside the public repository) for project key handling and isolated regression checks.
See GV-03 (validation evidence kept outside the public repository) for manual model discovery, capabilities and offline checks.

## Browser QA demo (development only)

The explicit local synthetic browser harness is started with `.venv/bin/python -m gemini_video --browser-demo`. It binds only to an ephemeral `127.0.0.1` port and stops with Ctrl-C. Use only fictitious project names and inputs; it accepts no API keys. Names and the selected ID exist only in the synthetic server memory and survive page refresh only until that server exits. It is isolated from desktop profiles, uploads no video bytes, and never contacts Gemini. See synthetic QA evidence and reproducible commands (validation evidence kept outside the public repository).

H2 adds local report views for Clips, Partidos and Jugadores. Use **Importar informe** in the desktop app to select a local report, or **Ver ejemplo** for an offline synthetic fixture. Context notes remain in memory; specialized generation and embedded video playback are deferred. A separate local FFplay window can play the selected video; starts may land on an earlier keyframe. Clips, Partidos and Jugadores can select a local MP4/MOV. Partidos and Jugadores retain FFmpeg interval export. Clips keeps the original clip intact and supports report and chart exports. See C3 Clips (validation evidence kept outside the public repository). Times are file seconds, and the selected destination must not already exist. See H3 evidence and limitations (validation evidence kept outside the public repository) and H2 evidence (validation evidence kept outside the public repository).
