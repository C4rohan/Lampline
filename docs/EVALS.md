# 📋 Evals: real phone calls, played and graded

The **Evals** tab calls a voice agent over a real phone line and lets a
**Test Caller** play the caller. You describe who is calling, what they want
and what has to happen; when the call ends, your model grades the transcript
against the goal and each criterion. Every run is kept with its transcript and
result.

It works with any phone agent: one of your Lampline agents on a number, or your
own Dialogflow CX or CX Agent Studio test agent. **Only call agents you own or
are allowed to test, and use made-up details.**

```
Test Caller (Lampline)  ⇄  bridge  ⇄  Google Voice in your browser  ⇄  phone network  ⇄  the agent you're testing
```

## How the call goes out

| | Google Voice (free) | Phone on speaker |
|---|---|---|
| What you need | A Google Voice number, Chrome or Edge, and the **Lampline Phone Bridge** extension | Any phone, or a phone app plus a virtual audio cable |
| Audio | Digital, inside the browser: no speakers, microphone or cables | Through the air, or a virtual cable |
| What you do | Press **Call** in the Google Voice tab Lampline opens | Dial from your phone on speaker |
| Windows / Mac | Both | Both |

A third way, Lampline placing the call itself through Twilio for unattended
runs, is coming next.

## Set up Google Voice (once)

1. Get a Google Voice number at [voice.google.com](https://voice.google.com)
   (free for personal use in the US; calls to US and Canadian numbers are free).
2. Install the extension: open `chrome://extensions` (Edge:
   `edge://extensions`), turn on **Developer mode**, choose **Load unpacked**
   and pick the `extension` folder of your Lampline download.
3. Open Lampline's **Evals** tab. It shows "Lampline Phone Bridge … is
   installed".

## Run an eval

1. **Caller:** the Test Caller (press **Create Test Caller** if you don't have
   one). It waits for the other side to speak first.
2. **Number to call:** the agent you're testing, like `+15550101234`.
3. **How the call goes out:** Google Voice or phone on speaker.
4. **Who is calling** and **what they want:** the Test Caller plays this person.
5. **Pass criteria:** one per line, for example "The agent asks for the
   caller's name" or "The agent confirms the new time before hanging up".
6. Press **Start eval**.
   - **Google Voice:** a Google Voice tab opens with the number filled in.
     Press **Call**. The Test Caller talks; you watch the conversation on the
     Evals page. When the Test Caller says goodbye, the bridge ends the Google
     Voice call too (or hang up yourself).
   - **Phone on speaker:** dial the agent from your phone on speaker next to
     the computer. Pick the microphone and speaker (or your virtual audio
     cable) on the page.
7. The run shows **Passed** or **Failed**, with the reason for each criterion.
   A call where the Test Caller heard nothing shows **Didn't run** instead, so
   a bad connection never counts as a failed agent.

## Make the caller tougher

Real callers aren't polite test scripts. Open **Make the caller tougher** on
the Evals page to make the Test Caller harder to handle:

| Option | What it does |
|---|---|
| Background noise | A busy room, a street or a car, mixed under the caller's voice at a low, medium or high level (about 25, 15 or 8 dB below the voice) |
| Caller's voice | Another voice of your text-to-speech service, for an accent or a different-sounding caller: a Kokoro voice like `bf_emma` (British), a Deepgram voice, or a Fish Audio voice id |
| How the caller talks | Hesitant (ums and restarts), terse, rambling, or English as a second language |
| Cuts in on the agent | Sometimes or often, the caller starts talking 1 to 2.5 seconds into the agent's reply ("Sorry to cut in, but…"). Never on the greeting |
| Long pauses | Once or several times, the caller goes quiet for 6 to 10 seconds before answering. Does the agent check in, wait, or hang up? |

Cutting in and pauses are planned from a seed, which the run keeps, so a
replay plays them the same way.

**The agent's response time, from the caller's side.** Every eval (tough or not)
times the agent the way a caller experiences it: from the moment the Test
Caller stops speaking to the moment it hears the agent start, phone network
and all. The result shows the typical (p50), slow (p95) and slowest response.
For your own Lampline agents, the Calls page shows the same measured inside
the engine, so the difference is what the phone line adds.

## Tough-caller personas

Ready-made callers that are hard to handle, as presets on the Evals page (next
to **Make the caller tougher**). Picking one fills **Who is calling**; the goal
stays yours to write. Every persona is a made-up person and about behaviour —
how they talk — not identity.

| Persona | How they talk |
|---|---|
| `angry-wants-human` | Already fed up; curt, asks for a real person or a manager early, calms down only when the agent actually helps |
| `elderly-repeats` | An elderly caller who asks for things to be repeated or said more slowly, and reads details back to check them |
| `rambling-story` | Tells the whole story first; the actual request only comes out a couple of turns in, inside another sentence |
| `english-second-language` | Simple words and short sentences; asks what long words mean and repeats back what they heard |
| `changes-mind` | Asks for one thing, then changes their mind after the agent has already done some work on it |
| `scattered-details` | Gives details in whatever order they come to mind; sometimes answers a different question, so the agent asks again |

The same personas work in `vk test` files, by name — a `caller:` block whose
`persona` matches one of them uses its text (anything else is still used as
written, so inline personas keep working):

```yaml
name: angry caller reaches a person
caller:
  persona: angry-wants-human
  goal: get to a real person or have the problem fixed
expect:
  reaches: Transfer
```

The personas ship with vk in `cli/src/vk/personas/` (a name, a description and
the persona text per file), and the engine serves them at
`GET /v1/evals/personas` for the presets.

## Replay a call

- **A failed eval:** press **Run again** for the same eval (same caller options
  and seed), or **Replay what the caller said** to have the Test Caller say the
  same lines, in order. Its own cut-ins aren't replayed as lines; the seed brings
  them back.
- **A real call** to one of your Lampline agents: on the Calls page, press
  **Replay as a test**. The Evals page opens with the caller's lines, and the
  agent's call checks as the pass criteria. Add the number to call and start.

## Keep a failed real call as a test

A failed real call already holds the best test you will get: what the caller
said, and which of the agent's call checks did not pass. Keep it as a file, and
it stays fixed — the next change that breaks that conversation fails `vk test`.

```bash
vk calls agents/front-desk --failed                 # read the failed calls, write nothing
vk calls agents/front-desk --failed --to-tests      # write tests/replay-<date>-<id>.yaml
```

Each written test plays the caller's lines again with a model-played caller, and
keeps the agent's call checks as `criteria`, so `vk test` runs it like any other
test. Running the command again keeps the files it already wrote.

A real call can hold real details, and these files go into git. Every document
is scanned with the same personal-data checks as `vk lint` (VK2xx) and is
refused unless you add `--allow-personal-data`, which is your decision to keep
it. `--limit N` reads N calls (1 to 50, default 10).

The checks look for numbers, email addresses and dates, not names, so read a
replay before you commit it. Run `vk calls` on the engine's own computer (or
with `VPE_REMOTE_EDITING` on): like the Calls page, call history isn't served
over the network otherwise.

## Import test scripts

Already have IVR or voice tests in **Hammer**, **Cyara**, a spreadsheet or a
document? Bring them in instead of typing each one.

1. In **Evals → Test cases**, press **Import test scripts**.
2. Paste the script, or choose a file exported as text, CSV, XML or JSON (up to
   120,000 characters at a time; split bigger exports).
3. Press **Convert to test cases**. Your model reads each test and writes a
   case: who the caller is and what to say at each point, what they want, and
   the checks (from the expected prompts and results). Nothing is saved yet.
4. Untick any you don't want, and press **Save**.
5. Press **Use** on a case to fill in the eval, check the number, and **Start
   eval**. The run is linked to its case.

The same conversion is available as files for `vk test`:

```bash
vk cases import scripts.csv --dir agents/front-desk
```

`vk cases import` sends the script text to the engine's existing conversion
endpoint and writes one `tests/<case>.yaml` per converted case: a model-played
`caller:` with the persona and goal. Converted eval criteria stay in the file
as a top-level `criteria:` list. They are not copied into `expect` because they
are "what must be true afterwards" checks that need model grading: after the
conversation, `vk test` asks the engine's model to grade each one against the
transcript (the engine's own model, so `vk` needs no key), and a criterion that
does not pass fails the test with its reason, like an `expect` failure. The
same happens for a scripted test that has a `criteria:` list; `vk test
--no-criteria` skips the grading. CSV
and plain-text exports work directly. `.xlsx` files are zipped spreadsheets
rather than readable text, so the command refuses them and asks you to save the
sheet as CSV first. The command lists the files before writing them and asks
before replacing existing tests; pass `--yes` to overwrite without the question.

Good to know:
- **Keypad steps (DTMF)** become spoken digits: the Test Caller says "4 4 7 2 1"
  where the script pressed keys. That works for menus that accept speech; a
  case shows a note when the script relies on keys or on things a caller
  can't see (a callback, a screen pop, a database).
- Expected prompts become checks in plain words ("The system asks for the
  account number"), graded against what was actually said, so a reworded
  recording still passes.
- The script goes to your model like any other request. Use made-up test data,
  never real customers' details.

## Improve an agent

Once you have test cases, **Improve an agent** (on the Evals page) can fix the
prompts behind the ones that fail:

1. Each chosen case runs as a **text chat** against a copy of the agent. Your
   model plays the caller from the case's *who is calling* and *what they want*,
   and the chat is graded against the case's checks, like a call.
2. Your model reads the failed checks and their reasons and rewrites the prompts
   of the steps that caused them. Only prompts change: never steps, routes,
   tools or values, and every `{{variable}}` a prompt uses is kept.
3. Every case runs again on the changed copy. The change is **kept only if more
   checks pass and no case that passed before fails now**. Up to three rounds,
   each building on the last kept change.
4. You see each changed step's prompt before and after, and **Apply** saves it.
   The previous version stays in the agent's history, and Apply refuses if the
   agent was edited while the run was going.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/improve-dark.webp">
  <img src="images/improve-light.webp" width="520" alt="Improve an agent: 1 of 3 cases passed before, 3 of 3 after; the Book a visit step's prompt, before and after">
</picture>

Good to know:

- **Tools are simulated** during these chats: nothing is booked, sent or looked
  up for real.
- Text chats test what the agent **says**, not how it sounds. Confirm a kept
  change with a real call before you rely on it.
- Model-played callers vary from run to run, so a small win can be luck. More
  cases with clear checks make the result more trustworthy.
- It uses whichever model you've set up, so it works with `--free` too; a
  stronger model writes better prompts.

The idea of improving the system around a model, its prompts, by proposing changes
and testing them, comes from Google Research's
[Harness²](https://github.com/google-research/harness2).

## What the extension does, and doesn't

- It only acts in a Google Voice tab that Lampline itself opened for an eval.
  Your other Google Voice tabs are untouched.
- In that tab it gives Google Voice the Test Caller's voice as the
  microphone, and sends the call's incoming audio to Lampline on this computer
  (`localhost`). Your real microphone isn't used.
- It doesn't press **Call** for you: Google Voice's policy doesn't allow
  automating it to place calls, so you place each call yourself. Use evals for
  testing your own agents, not for calling people.
- It talks to Lampline only at `http://localhost` and `http://127.0.0.1`, with
  a token that starts one call. Your API key never reaches it.
- The source is the `extension` folder: four short files you can read.

## Tips

- One eval at a time per Google Voice account.
- A slow first answer? Turn-taking settings for the Test Caller are in
  **Integrations → Turn taking**.
- Runs keep the number called and what was said. Like call history, they stay
  on this computer (or behind `VPE_REMOTE_EDITING`).

## For developers

- API: `POST /v1/evals` takes `caller` for a tougher caller: `{noise: room|street|car, level: low|medium|high,
  voice, style: hesitant|terse|rambling|non_native, interrupt: sometimes|often, pauses: once|several, seed}`.
  A run shows `options` and `agent_ms` (`{turns, p50, p95, max}`, from the caller's side).
  `POST /v1/evals/replay` (`{run_id, exact}` or `{call_id}`) returns a draft eval and saves nothing.
  `GET /v1/evals/cases`, `POST /v1/evals/cases` (save `{cases, source}`),
  `POST /v1/evals/cases/convert` (`{text, filename}` → cases, nothing saved),
  `DELETE /v1/evals/cases/{id}`, `GET /v1/evals/personas` (the tough-caller
  personas vk ships), `POST /v1/evals`, `GET /v1/evals`, `GET /v1/evals/{id}`,
  `POST /v1/evals/{id}/offer` (phone on speaker), `POST /v1/evals/{id}/stop`,
  `DELETE /v1/evals/{id}`, and `POST /v1/evals/bridge/offer` (the extension,
  with its one-call token in `X-Lampline-Bridge`). See
  [engine/README.md](../engine/README.md#api).
- Engine tests: `engine/tests/test_evals.py` (a real WebRTC call from aiortc
  through the bridge route, then grading).
- End-to-end test of the real extension in Chromium, with a stand-in for
  Google Voice and the far end of the phone line:
  `LAMPLINE_PYTHON=<engine venv>/bin/python node engine/tests/e2e/bridge.e2e.mjs`
  (needs Playwright and Chromium). It checks that the call's audio reaches the
  Test Caller, that the Test Caller's voice reaches the far end, and that
  hanging up ends and grades the run.
