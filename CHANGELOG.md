# Changelog

Releases are tagged on `prod` ([docs/BRANCHES.md](docs/BRANCHES.md)).

## v0.5.9

### Tests
- **`vk calls DIR --failed --to-tests` keeps a failed real call as a test.** `vk calls` lists an agent's recent calls and why their call checks failed; `--to-tests` writes each failed one as `tests/replay-<date>-<id>.yaml`, where a model-played caller says the same lines again and the call checks become `criteria:`. A replay that looks like it holds personal data is refused unless you pass `--allow-personal-data`; the check doesn't catch names, so read a replay before you commit it. Files already written are kept. It runs on the engine's own computer, where the call history is. Thanks @Beehtrix (#101, #177, #181, #184).

### Engine
- **Pipecat 1.19**, up from 1.17. The jambonz serializer returns lists, as 1.19 expects (#179, #182).
- onnx-asr 0.13 for Parakeet speech to text, and newer web app packages (#178, #180, #183).

## v0.5.8

Both features in this release are from @Beehtrix, their first contributions. Thank you.

### Tests
- **`vk test` grades a test's `criteria:` list.** After the conversation, the engine's own model checks each criterion against the transcript, so `vk` needs no model key. A criterion that isn't met fails the test with the model's reason, like an `expect` failure, and JUnit reports it as a `failure`. This works for scripted and model-played-caller tests, and on the `dfcx` and `ces` targets too. If grading itself fails, the test fails with "could not grade the criteria" and keeps its transcript. `--no-criteria` skips grading, and a Google-only run with it doesn't need the engine. Criteria kept by `vk cases import` are now checked (#168, #171).

### Engine
- **Ollama answers without the pause.** Thinking models, including the default `qwen3`, reasoned before every reply: seconds of silence per turn, and over 90 seconds for one turn on a CPU. The engine now sends `reasoning_effort: "none"` to Ollama (Claude already runs with thinking off), which took a qwen3 reply from about 18 to 2 seconds in our test. `VPE_LLM_THINKING=on`, or the menu on the Ollama card in Integrations, turns thinking back on, and Docker passes the variable through (#169, #170, #173).

## v0.5.7

### Review
- **`vk diff DIR --against REF`** summarizes what changed in an agent since a git ref: steps, prompts, routes, tools and triggers, by name and changed field only. Prompt text, URLs, headers and other values are never printed, and tools and triggers that can reach other services are marked. Offline and read-only, with text or JSON output; the `voice-agent-reviewer` skill uses it. Thanks @sanketpatel32 (#110, #161).

### Shipping
- **No more `pull_request_target`.** GitHub now blocks that trigger by default on public repositories, which stopped `ui-build` from rebuilding the web app on Dependabot's pull requests. `ui-build` runs on `pull_request` (this repository's own branches only, as before), and `prune-branches` deletes merged branches after each push to dev instead of when a pull request closes. Neither runs anything for a fork's pull request.

## v0.5.6

Four features from @sanketpatel32 in this release, thank you.

### Tests
- **`vk test --jobs N`** runs up to N test files at once (1 to 8). Output stays in test-file order in text, JSON and JUnit, and a test refused by the engine's concurrent-session limit says to lower `--jobs`. The MCP server's `run_tests` takes `jobs` too (#107, #154).
- **`vk bench`** runs the same tests against several models and compares tests passed, typical (p50) and slow (p95) model response time, and estimated cost per call, as text, JSON or Markdown. The one-off model override it uses is accepted only from the engine's own computer, and keeps a saved OpenAI-compatible `base_url` only for the same provider (#103, #150).
- **`vk cases import`** turns test scripts (text, CSV, XML or JSON) into model-played-caller `tests/*.yaml`, through the engine's script converter, previewing the files and asking before it overwrites any. A script's criteria are kept as a `criteria:` list, which `vk test` doesn't check yet. `.xlsx` files are refused with a "save as CSV" message (#100, #155).

### Import
- **Dialogflow CX flow handlers:** a flow's no-match and no-input event handlers come across, as each scripted page's reprompt or a "no match" route (retry counts such as `sys.no-match-3` become the step's attempts). Every page in the flow inherits them, and a page's own handlers still win; only what can't be converted is listed in `import-report.md` (#111, #149).

### Engine
- **Pipecat 1.17** (#156), and web app package updates (#157).

## v0.5.5

### CI
- **GitHub Action fixes, from an independent review of v0.5.4:**
  - A folder whose name has a space was skipped, and the check stayed green. Globs now match such folders, and an entry per line names one.
  - The action no longer changes the job's own `python` and `pip`: vk gets its own environment, only the `vk` command goes on `PATH`, and `actions/setup-python` runs only when `python-version` is set. The Python version is checked first (3.10+, or 3.11+ with `start-engine`).
  - `true`/`false` inputs take only those values (`lint: yes` was quietly off), and `test: true` with no tests anywhere is an error.
  - `start-engine` makes one real request to the model, so a wrong key fails at the start with the provider's message, not as tests that "didn't reach" a step. Its engine ignores settings saved on the machine.
  - On a pull request from a fork, tests that need a secret the pull request doesn't get (a model key, a Google token or `engine-key`) are skipped with a warning, for that use of the action only; lint still runs. A failed engine start stops the engine it started.
  - JUnit reports are named after the folder's path (two `desk` folders no longer overwrite each other), no empty report is left when tests can't run, and the script runs on bash 3.2 (macOS runners).
  - A new CI job runs the action's test path end to end.
- **`vk test --format junit`** reports a model, key or engine problem as a JUnit `error`, and a failed check as a `failure`, each with a `message`.

## v0.5.4

### CI
- **GitHub Action:** `uses: C4rohan/lampline/.github/actions/vk@<tag>` lints every agent folder (strict by default, with each finding as an annotation on the pull request) and can run their tests: against a live Dialogflow CX or CX Agent Studio agent, an engine you run, or one it starts in the job with the model you choose. JUnit reports, coverage and `--repeat` work as in `vk test`, and the job summary has a table of every agent. This repo's CI lints the starter templates with it (#108).

## v0.5.3

Thanks again, @sanketpatel32, for both features in this release.

### Tests
- **`vk test --coverage`** lists the steps and routes no test went through, in the terminal or as a `coverage` object in `--format json` (engine target only) (#106, #135).

### Shipping
- Merging a contributor's pull request from a fork no longer leaves a failed `prune-branches` run on it: the workflow runs on `pull_request_target`, which needs no approval, and still never touches a fork's branch.

### CLI
- **pre-commit hook:** a `.pre-commit-hooks.yaml` adds a `vk-lint` hook for [pre-commit](https://pre-commit.com/), so a broken agent folder — or real-looking personal data the VK2xx rules flag — is caught before it's committed. The hook uses `vk lint --strict` by default so warnings block too; consumers can intentionally opt back into warning-only behavior by overriding `args`. `vk lint` also takes a folder of agent folders now (`vk lint agents` lints every agent in `agents/`) (#109, #121).

## v0.5.2

The first release with work from outside contributors: thank you, @Golden007-prog, @sanketpatel32 and @ningsiyuan1024.

### Tests
- **`vk test --format junit`** writes a JUnit XML report: one test case per test, its failures, and the transcript, so CI tools show voice-agent tests next to the rest. Errors and skipped tests are counted for strict readers, and the vk README has a GitHub Actions example (#112, #124).
- **Tough-caller personas:** six ready-made callers ship with vk (`cli/src/vk/personas/`): `angry-wants-human`, `elderly-repeats`, `rambling-story`, `english-second-language`, `changes-mind` and `scattered-details`. A test's `caller: {persona: <name>, goal: ...}` uses the named one's text (inline personas keep working), and on the Evals page they're presets for *Who is calling*, next to *Make the caller tougher* ([docs/EVALS.md](docs/EVALS.md#tough-caller-personas)). (#123)
- **`vk graph`** prints an agent's steps and routes as a Mermaid flowchart, which GitHub renders in a README or pull request (#129).

### Templates
- **Restaurant reservations:** takes a booking, answers hours and location questions, changes a reservation, and hands a large party to a person (#122).

### Phone systems
- **SIP header prefix:** `transfer_header_prefix` on a transfer step chooses the prefix for the caller's details sent with a SIP transfer, or none. Without a prefix, a detail can't take the name of a standard SIP header (To, Via, Call-ID, ...), and `vk lint` reports it (VK134) (#125).

### Engine
- **Pipecat 1.16.** Speech to speech on Gemini Live keeps its step instructions: Pipecat 1.16 builds the system instruction itself (adding its own guidance for tools that keep running), and the step's prompt and how steps work are now its base. A step change keeps that guidance for a reconnect too. 
- `soxr` is a direct dependency now; Pipecat 1.16 no longer installs it.

### Docs
- **Windows:** the README's quick start covers WSL 2 (#128).

### Shipping
- The release workflow publishes to PyPI whenever the current version isn't there yet, so a publish that failed or was skipped is retried by the next run instead of being lost once the GitHub release exists.

## v0.4.0 – v0.5.1

### Docs
- **[Test a Dialogflow CX agent in 10 minutes](docs/TEST-DIALOGFLOW.md):** a step-by-step guide from install to a failing test explained, with no Docker needed for scripted tests.
- **README:** the install line and both ways in (just the tests, or the whole platform) are on the first screen, and the quick start is now the first section.

### Install
- **`pipx install lampline`** installs the `vk` command from PyPI: no clone needed to lint, test, import and export agents, test a Dialogflow CX agent, or run the MCP server. Each release publishes it automatically, with no stored token (PyPI trusted publishing). The package was `vpd-vk`, only installable from a clone.
- `vk ... | head` no longer prints a traceback when the reader closes the pipe.

### Shipping
- **One version number:** `VERSION` at the root, copied into both packages, the web app and the citation by `scripts/version.sh set X.Y.Z`; CI fails if a copy differs. `vk --version` and the engine's health check had been reporting 0.3.0. This release is 0.5.0.
- **Releases follow the version, not the pull request's title:** every push to prod releases `VERSION` if it isn't tagged yet. `scripts/ship.sh prod` takes the version from there too.
- **Branches clean themselves up:** `prune-branches` deletes a pull request's branch when it merges, and every Monday sweeps any branch whose work is already in dev or prod (kept if it has an open pull request).

### Tests
- **`vk mcp`:** an MCP server (stdio) for Claude Desktop, Cursor and other MCP clients: list agents, lint, run tests, read and change one step's prompt, and list real calls that failed their checks (summaries only, never transcripts or callers' numbers). It can't change steps, routes, tools, triggers or webhooks, refuses a prompt that drops a `{{variable}}` or looks like real personal data, and stays inside the agents folder. No new dependencies.
- **`vk test --repeat N`** runs every test N times (up to 10) and reports a test that passes only some of the time as **FLAKY**, with its failing run's reasons and transcript. Flaky tests fail the run unless `--allow-flaky`. The JSON gains `runs`, `passes` and `flaky`. The fixer and Dialogflow-tester skills use it.

### Use it from Claude Code, Cursor or Codex
- **Claude Code plugin:** `/plugin marketplace add C4rohan/lampline`, then `/plugin install lampline@lampline`, installs Lampline's coding-agent skills. The marketplace points at the skills in `cli/src/vk/skills/`, so there's one copy of each.
- **Two new skills:** **voice-agent-fixer** makes failing tests pass by changing only the prompts or routes behind them, keeping a change only if more tests pass and none breaks; **dialogflow-tester** writes tests for an existing Dialogflow CX or CX Agent Studio agent and runs them against it live, or side by side with its Lampline copy. Both ship with `vk skills install` and the plugin.
- **`AGENTS.md`** at the repo root, for agents that read rules files: how to build, lint and test an agent folder, and the rules (synthetic data, no secrets, approval before anything goes live).
- **Releases by hand:** Actions → release → Run workflow tags prod with a version, for when a release pull request wasn't titled `Release vX.Y.Z`.

### Improve an agent
- **Improve an agent** on the Evals page: your test cases run as text chats against a copy of the agent, your model rewrites the prompts of the steps where checks failed, and a change is kept only if more checks pass and no passing case breaks. Review each prompt before and after, then apply (the previous version stays in history). Tools are simulated. Inspired by Google Research's Harness².

### Shipping
- `scripts/ship.sh` does each step: `ship.sh "message"` opens a pull request into dev, `ship.sh qa` and `ship.sh prod v0.4.0` open the promotions, `ship.sh status` shows what's waiting.
- New workflows: `sync` carries qa and prod back into dev (and a hotfix into qa) so promotions don't conflict; `ui-build` rebuilds a stale committed UI on pull requests, Dependabot's included; `release` tags and publishes when a `Release vX.Y.Z` pull request merges into prod.

### Getting started
- **No API keys:** `scripts/docker-up.sh --free` runs everything on your computer: a model in Ollama (Qwen3 4B), Moonshine listening and Kokoro speaking, downloaded on the first start with progress shown. `scripts/engine-up.sh --free` does the same natively with your own Ollama. `VPE_AUTO_DOWNLOAD=on` fetches the chosen local speech models at start.
- The README opens with a 30-second demo (import a Dialogflow CX agent, test it, grade a real phone call) and a section on free phone evals.

### Watch real calls
- **Call checks:** grade real calls automatically. Pick an agent on the Calls page, write what a good call achieves and a few checks, and each call to it is graded by your model as it ends, with a reason per check. Filter by **Failed checks**, or grade any kept call by hand. Off until you turn it on per agent; a grader that can't be reached marks the call "Not graded", never failed.
- **Response times:** each call keeps every turn's response time and shows p50 and p95 (and the slowest); the Calls page shows the last 7 days across all turns.
- **Cost per call (estimate):** speech to text, model tokens, characters spoken and phone minutes, times your rates (Integrations → Call history) or a list price Lampline knows. Local services cost nothing; parts without a rate are named.
- The call history file upgrades in place.

### A tougher Test Caller
- **Make the caller tougher** on the Evals page: background noise (busy room, street, car) at three levels, another voice for an accent, a speaking style (hesitant, terse, rambling, English as a second language), cutting in on the agent, and long pauses. Planned from a seed the run keeps, so a replay plays the same way ([docs/EVALS.md](docs/EVALS.md#make-the-caller-tougher)).
- Every eval times the agent from the caller's side, phone line included: p50, p95 and the slowest response.
- **Replay:** run a failed eval again, replay exactly what its caller said, or turn a real call on the Calls page into an eval with **Replay as a test**.
- The eval history file upgrades in place (schema 3).

### Speech to speech
- **Gemini Live** next to OpenAI Realtime (Integrations → Speech to speech → Gemini Live; `VPE_REALTIME_PROVIDER=gemini`, `VPE_GEMINI_LIVE_MODEL`, `VPE_GEMINI_LIVE_VOICE`), with your Gemini API key. Gemini Live can't change its instructions mid-call, so Lampline connects with the first step's instructions and every step's tools, and hands each new step's instructions to the model as a note from the call system (in the route's result when the model moved the call). Experimental: test an agent before real calls.

## v0.3.0

Test real phone calls, graded: an Evals tab, test scripts that turn into test cases, and Google agents side by side.

### Test real calls
- **Evals** tab: real phone calls to a voice agent, played by a Test Caller and graded against a goal and pass criteria. Through Google Voice in Chrome or Edge, the new **Lampline Phone Bridge** extension connects the call's audio to the Test Caller inside the browser (no speakers or cables, Windows or Mac); or with a phone on speaker, choosing the microphone and speaker. Runs are kept with their transcripts ([docs/EVALS.md](docs/EVALS.md)).
- Import test scripts from Hammer, Cyara, a spreadsheet or notes (text, CSV, XML or JSON): your model turns each test into a test case (what the caller says, and what has to happen), and you run any case as an eval. Keypad steps are said as digits ([docs/EVALS.md](docs/EVALS.md#import-test-scripts)).
- Test a phone agent for free from your laptop: the new Test Caller template plays a caller with a persona and a goal through the laptop's speakers and mic, with your phone on speaker carrying the call ([docs/PHONE-TESTING.md](docs/PHONE-TESTING.md)). Start steps can wait for the other side to speak first.

### Test Google agents
- `vk test --target dfcx|ces`: run the same test files against your live Dialogflow CX agent or CX Agent Studio app (text), or side by side with the engine (`--target engine,dfcx`).
- `vk test` can let a model play the caller: describe who is calling and what they want (`caller:` in a test file), and the engine's model talks to your agent until the goal is met.

### Security and reliability
- Saving an agent can no longer write a prompt file outside its folder: step and transfer ids are checked, and file names are always slugs.
- A remote save (`VPE_REMOTE_EDITING`) can't change where end steps transfer calls, what they send, or the agent's values those addresses use; and call context from the API trigger can't override the agent's own transfer or recipient addresses.
- Outbound calls never ring twice: a contact is counted before the call, a timed-out request (the phone may be ringing) answers 504 and keeps the 10-minute guard, and the API trigger takes an `Idempotency-Key`. `dry_run` must be a real true/false.
- The API key never goes in a URL: live events use a per-conversation `events_token`.
- "Only on this computer" fails closed: proxy headers or a public Host mean remote, and with a public address local-only changes also need the owner key.
- Carriers' redelivered webhooks still connect transfers and keep an outbound call's context; WhatsApp payloads are parsed defensively and each message is answered once.
- A live conversation can be watched only by the key that started it (or an admin); phone and message conversations follow the call-history rule.
- The public health check no longer shows setup details to callers without a key, and `/openapi.json` isn't served.

### Project
- The committed web UI build has fixed file names, so two branches that both rebuild it conflict instead of quietly keeping both builds.

## v0.2.0

Faster, more natural calls; real phone-system hand-offs; ready for a team.

### Calls that feel faster
- Moonshine: free, streaming speech to text on this computer (English). The text is ready about 0.2–0.3 s after the caller stops, against 0.66 s for the default Whisper.
- Parakeet speech to text on this computer (NVIDIA Parakeet TDT 0.6B, English or 25 European languages): Whisper's accuracy or better, in 0.25–0.45 s after the caller stops on a 2-CPU machine.
- Qwen3-TTS voices from your own GPU server (vLLM-Omni), streamed.
- Speech to speech (experimental, off by default): voice calls on one model that listens and talks, over the OpenAI Realtime protocol (OpenAI's gpt-realtime, or your own server). Steps, transfers and tools work as before; agents with scripted pages keep the normal chain.
- Turn taking settings: smart turn (the default, now adjustable) or a fixed pause.
- Response time on the Test call page: how long the caller waits for each reply, split into turn detection, listening, model and speaking; also as `turn_metrics` events.

### Phone systems
- Transfer to a person: an End call step can hand the caller to a phone number or SIP address on Twilio, Telnyx and jambonz, with what the agent collected as SIP headers (and User-to-User data for Avaya and Cisco). Dialogflow CX live agent transfers import and export.
- Outbound calls over SIP through jambonz, from schedules and the API trigger, with the same limits as Twilio and Telnyx.
- HD voice (16 kHz) for SIP calls through jambonz, for trunks that carry wideband audio.

### Teams and records
- Calls page: every finished call and chat with its transcript, collected details, steps, response times and how it ended; search, filter and delete. Kept on this computer for 30 days by default. Optional recordings (off by default) as stereo WAV.
- Users and roles: named keys (admin, builder, viewer) on a new Team page, stored as fingerprints; an HTTPS guide for Caddy and nginx (docs/HTTPS.md); `VPE_REMOTE_EDITING` to allow changes through the proxy.

### Fixed
- The built-in Whisper garbled phone calls: 8 kHz phone audio is now resampled to the 16 kHz Whisper expects.

### Project
- CI scans every commit for keys and tokens.
- Pull request template, issue templates, code of conduct and this changelog.
- Engine UI on React 19.3, Radix UI 1.8, React Flow 12.12 and Tailwind CSS 4.3; Dependabot now sends one weekly pull request for the UI's packages.

## v0.1.0

The first release.

- **The engine** on Pipecat: a drag-and-drop builder where LLM steps and scripted pages mix in one agent, text chat, browser calls, and phone calls.
- **Import from Dialogflow CX and CX Agent Studio**: flows, pages, forms, routes, playbooks and tools; and export back to both.
- **20 model providers**: Claude, OpenAI-compatible, Gemini, Vertex AI, Azure OpenAI, Bedrock, Groq, Mistral, DeepSeek, Grok, Together, Fireworks, OpenRouter, Cerebras, NVIDIA NIM, Qwen, SambaNova, Nebius, Novita and Ollama.
- **Phone and SIP**: Twilio, Telnyx, and any SIP trunk, PBX or SBC through jambonz.
- **Data and knowledge** of its own: record collections and local document search.
- **Tools and triggers**: HTTP, MCP and connector tools; schedules, Telegram, WhatsApp and email.
- **`vk`**: lint with a personal-data scan, conversation tests, starter templates and coding-agent skills.
- **One Docker container** for local and on-prem, non-root and key-protected.
- Coming soon: Google Cloud deployment, and Genesys, Avaya, Cisco and other contact centers ([docs/ROADMAP.md](docs/ROADMAP.md)).
