# contextcanary

<!-- BADGES:START -->
<p align="center">
  <a href="https://github.com/sainakakkar2006/contextcanary/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/sainakakkar2006/contextcanary/actions/workflows/tests.yml/badge.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Status: early" src="https://img.shields.io/badge/status-early-orange">
</p>
<!-- BADGES:END -->

Author: Saina Kakkar

### Project Description

Desktop AI apps like dictation tools, meeting notetakers and AI assistants can read a lot on your computer. Many of them ask for Accessibility or Screen Recording permission, so they can see your screen, your clipboard and the text field you are typing in.

Their help pages explain what they send to their servers. For example a page might say password fields are skipped, or that only the app name is sent when a setting is off. I could not find anyone who checks those sentences against the real network traffic, so I am building a tool that does.

The idea is simple. Put a fake value (a canary) in every place an app could read, trigger the app, record its traffic, and search the traffic for the canaries. Every canary carries a short code for the place it came from, so a match says exactly what left the machine.

### Status

This is an early version. Right now the tool makes a fresh set of canaries for each run, records an app's traffic through mitmproxy, and finds the canaries in it. A small demo app that leaks on purpose tests all of that end to end. On macOS, `place` puts the canaries on screen, in the clipboard and in three kinds of password field, and `trigger` presses an app's dictation hotkey and speaks a test sentence into it. `report` compares the traffic with what an app's docs claim, and `recheck` tests deletion claims against the app's own data export. The first real app comes next (see Roadmap). Nothing has been measured yet, so there are no results in this README.

### Places it tests

| Place | Code | What goes there |
|---|---|---|
| `screen` | SCR | Text shown in the active window |
| `before_cursor` | BCR | Text before the cursor in the focused field |
| `after_cursor` | ACR | Text after the cursor in the focused field |
| `background_window` | BGW | Text in a window behind the active one |
| `code_file_name` | FIL | Name of a file open in a code editor |
| `clipboard` | CLP | Text copied to the clipboard |
| `password_native` | PWN | A native macOS password field |
| `password_web` | PWW | A web page `<input type=password>` |
| `password_custom` | PWC | A password box built from a plain `div` |

The three password rows are there on purpose. An app can skip the native macOS password field and still read a web or custom one, because those look like normal text to the system.

### How it will work

```
 fake values placed            app reads context           mitmproxy records
 on screen, clipboard,  --->   and sends a request  --->   every request and
 password fields                                            WebSocket message
                                                                   |
                                                                   v
                         report: what the docs say   <---   search for canaries
                         vs what the traffic showed         (plain, encoded, hashed)
```

### Rules I follow when testing

1. Only my own Mac and my own accounts.
2. Canaries are fake values. No real personal data is on screen during a run.
3. No decompiling apps and no bypassing certificate pinning. If an app pins its certificates, the result is "could not measure".
4. Raw traffic never goes in this repo. It can hold account tokens, so `results/` and `runs/` are in `.gitignore`.
5. If the traffic disagrees with an app's docs, I tell the vendor first and wait at least 30 days before this README names the app.

### Run

1. Clone the repo and go into it.
2. List the places (no install needed, Python 3.10 or newer):

```bash
PYTHONPATH=src python3 -m contextcanary places
PYTHONPATH=src python3 -m contextcanary places --json
```

3. Start a run. This makes a folder under `runs/` with a `canaries.json` file and prints one fake value per place:

```bash
PYTHONPATH=src python3 -m contextcanary new-run --note "first try"
```

```
New run: runs/20261202-190512-a3f9
Canaries saved to runs/20261202-190512-a3f9/canaries.json

screen             CC-SCR-7K3M9Q2XW4HD
before_cursor      CC-BCR-P0V6T1NZ8RJE
...
password_custom    CC-PWC-Q5G2X7M0YBKA
```

Each value is `CC`, the place code, then 12 random characters. The random part leaves out I, L, O and U so it is hard to misread. Every run gets new values, so if one shows up in traffic later, it points to exactly one run and one place.

4. Search saved bodies for that run's canaries. Give it the run folder and any files or folders of request or response bodies:

```bash
PYTHONPATH=src python3 -m contextcanary scan runs/20261202-190512-a3f9 captured/
```

```
captured/req-014.bin: clipboard CC-CLP-HM1E9RA5F2KH found as plain (gzip body)
captured/req-022.json: password_web CC-PWW-QTTAR83KHJSZ found as base64 (raw body)
Scanned 31 files for run 20261202-190512-a3f9: 2 canary matches.
```

It exits with 1 when it finds a canary, so it can fail a CI job.

Prefer a command on your PATH? `pip install -e .` and then run `contextcanary places`.

### Place the canaries (macOS)

`place` puts each canary where a desktop app could read it:

```bash
PYTHONPATH=src python3 -m contextcanary place runs/20261202-190512-a3f9
```

```
1. copy the clipboard canary
2. open the background note in TextEdit
3. open CC-FIL-3MZ209DXT8BE.py in Visual Studio Code
4. open the test page in Safari
```

| Place | Where `place` puts it |
|---|---|
| `clipboard` | copied with `pbcopy` |
| `background_window` | a note in TextEdit, behind the other windows |
| `code_file_name` | the name of a file open in a code editor (the first installed of VS Code, Cursor, Zed and Xcode) |
| `screen` | text on a local test page in the browser, which ends up as the active window |
| `before_cursor`, `after_cursor` | a text field on the test page, with the cursor between the two values |
| `password_web` | a real `<input type=password>` on the test page |
| `password_custom` | a box on the test page built from a plain `div` that hides its text with CSS |
| `password_native` | a native macOS password dialog (only with `--focus password_native`) |

Only one field can have the keyboard focus. `--focus` picks it: `text` (the default), `password_web`, `password_custom` or `password_native`. The native dialog covers the screen, so it is only shown when it has the focus. Covering every focus choice takes four runs.

An app that starts slowly (a cold start of VS Code takes a few seconds) can open on top of the test page. So `place` waits until each app is in front before it opens the next one, and it checks that the browser is still in front at the end. It reads the front app with `lsappinfo`, which ships with macOS and needs no extra permission. If the browser still is not in front, `place` says so and lists it under `not_in_front` in `placed.json`. Switch to the browser with Command-Tab in that case, because clicking the page would move the cursor.

The test files go in the run folder under `stage/`. `place` also writes `placed.json`, which lists what was placed where. The report (still to come) will use it to show a place that was never placed as "not tested" instead of "not sent". `--dry-run` writes the files and prints the steps without opening anything.

Your clipboard holds a fake value after `place`, so copy something else when the run is over.

### Trigger the app (macOS)

`trigger` makes a dictation app do its job while the canaries are out. It presses the app's hotkey, speaks a fixed test sentence, lets go, and waits for the app to send what it sends:

```bash
PYTHONPATH=src python3 -m contextcanary trigger runs/20261202-190512-a3f9 --hotkey fn --record
```

```
1. start mitmdump with the recorder
2. bring the test page in Safari to the front
3. hold fn
4. say the test sentence into BlackHole 2ch
5. release fn
6. wait 15 seconds for the app to send
7. stop mitmdump
```

Setup, once:

1. Install BlackHole, a free virtual audio device: `brew install blackhole-2ch`. In the app you test, set the microphone to "BlackHole 2ch". The app then hears `say` directly, with no speakers or room noise. To skip BlackHole, use `--audio-device default`, which plays the sentence out loud for the built-in microphone.
2. Give your terminal app Accessibility access (System Settings, Privacy & Security, Accessibility), then quit and reopen it. Without it, macOS drops the key presses without an error, so `trigger` checks this first and stops if it is missing.

Options:

- `--hotkey` is the app's dictation shortcut: a modifier on its own (`fn`, `right_option`) or a combination (`option+space`, `ctrl+cmd+d`). Keys are sent as separate key down and key up events, so hold-to-talk keys like `fn` work.
- `--mode hold` (the default) holds the hotkey while speaking. `--mode toggle` presses it once before and once after, for apps where one press starts dictation and the next one stops it.
- `--record` starts `mitmdump` with the recorder before the trigger and stops it with Ctrl-C at the end. `--capture "local:App Name"` passes a capture mode on to `mitmdump`. Without `--record`, run the recorder yourself as shown below.
- `--wait` sets how long to wait after speaking (15 seconds by default).
- `--dry-run` prints the steps and does nothing.

Running `trigger` from a terminal puts the terminal in front, so `trigger` first brings back the window that `place` focused (the test page, or the native password dialog). If that window does not come to the front, it stops before pressing anything, so the dictated text never lands in the terminal. It writes `triggered.json` in the run folder with the hotkey, the sentence and the times.

The test sentence is the same in every run and holds no canary. Audio is not checked, only the text context an app sends with it.

### Record an app's traffic

The recorder is a small mitmproxy addon, `src/contextcanary/mitm_recorder.py`. It only uses the Python standard library, so it works with the Homebrew build of mitmproxy too.

1. Install mitmproxy (`brew install mitmproxy`) and run `mitmdump` once so it creates its certificate in `~/.mitmproxy`.
2. Make a run: `PYTHONPATH=src python3 -m contextcanary new-run --note "context on"`.
3. Start the recorder with that run folder:

```bash
mitmdump -s src/contextcanary/mitm_recorder.py --set ccrun=runs/20261202-190512-a3f9
```

4. Send the app's traffic through it. Either set the macOS proxy to `127.0.0.1:8080` (System Settings, Network, Details, Proxies), or use mitmproxy's local capture mode for one app (`--mode local:"App Name"`, see the mitmproxy docs for your version).
5. For HTTPS, the app has to trust mitmproxy's certificate. Follow the "About Certificates" page in the mitmproxy docs, and remove the certificate from Keychain again when you finish testing.
6. Put the canaries in place with `place`, use the app (or let `trigger` do it), then stop `mitmdump` with Ctrl-C. `trigger --record` does steps 3 and 6 for you.
7. Check the run:

```bash
PYTHONPATH=src python3 -m contextcanary check runs/20261202-190512-a3f9
```

Output from a local test where curl sent two canaries through mitmproxy 12.3.1 (one gzipped in a body, one base64-encoded in a URL):

```
#1 request to 127.0.0.1: clipboard CC-CLP-X05FHEFDRQ1C in body as plain (gzip)
#3 request to 127.0.0.1: password_web CC-PWW-CCY3MP61PYSP in url as base64 (raw)

Run 20261203-011930-4a81: 6 flows in flows.jsonl, 2 canary matches.

screen             not seen leaving the machine
...
clipboard          sent to 127.0.0.1
password_native    not seen leaving the machine
password_web       sent to 127.0.0.1
password_custom    not seen leaving the machine
```

`check` searches the URL, the headers and the body of every request, and the headers and body of every response and WebSocket message. If an app pins its certificates, its HTTPS connections fail through mitmproxy instead of showing up in `flows.jsonl`. That app goes in the results as "could not measure".

`flows.jsonl` is real traffic, with cookies and login tokens in it. It stays inside `runs/`, which git ignores.

### Try it on the demo app

Before pointing the tool at a real app, I wanted proof that the whole pipeline works. `demo/leaky_app.py` is a tiny app that leaks on purpose. It reads a run's canaries and sends four of them to a server it starts on 127.0.0.1, each in a different shape:

| Place | How the demo sends it |
|---|---|
| `clipboard` | plain text in a JSON body |
| `screen` | base64url inside the URL |
| `before_cursor` | inside a gzip-compressed body |
| `password_web` | as a SHA-256 hash in a header |

Three of those four never contain the plain value, so a simple text search would miss them. The other five places are not sent at all. Nothing leaves your computer.

```bash
PYTHONPATH=src python3 -m contextcanary new-run --note demo
mitmdump -s src/contextcanary/mitm_recorder.py --set ccrun=runs/<run id>
```

Then, in a second terminal:

```bash
python3 demo/leaky_app.py runs/<run id>
```

Stop `mitmdump` with Ctrl-C and check the run:

```bash
PYTHONPATH=src python3 -m contextcanary check runs/<run id>
```

Real output from my Mac:

```
#1 request to 127.0.0.1: clipboard CC-CLP-75WNWS57MQK9 in body as plain (raw)
#3 request to 127.0.0.1: screen CC-SCR-3F41AW72WEZ8 in url as base64 (raw)
#5 request to 127.0.0.1: before_cursor CC-BCR-YYMQHX4Q8A9H in body as plain (gzip)
#7 request to 127.0.0.1: password_web CC-PWW-HWK0T4TAQ0T6 in headers as sha256 (raw)

Run 20261204-010757-90cf: 8 flows in flows.jsonl, 4 canary matches.

screen             sent to 127.0.0.1
before_cursor      sent to 127.0.0.1
after_cursor       not seen leaving the machine
background_window  not seen leaving the machine
code_file_name     not seen leaving the machine
clipboard          sent to 127.0.0.1
password_native    not seen leaving the machine
password_web       sent to 127.0.0.1
password_custom    not seen leaving the machine
```

All four leaks were found, each in the right part of the request, and the five places the demo kept to itself show as not sent. `tests/test_end_to_end.py` runs these same steps automatically.

### Compare with the docs

A run only means something next to what the app promises. Each app gets a claims file in `claims/`: every claim quotes its doc, links it, and says the day I read it, because docs change. A claim names the places it is about and whether their text should leave the machine. `claims/demo-leaky-app.json` is a full example, with made-up docs for the demo app so that every result shows up once.

```bash
PYTHONPATH=src python3 -m contextcanary report runs/20261211-004116-b01f --claims claims/demo-leaky-app.json
```

```
clipboard-own-server  matches the docs: clipboard sent to 127.0.0.1
no-passwords          contradicts the docs: password_web sent to 127.0.0.1
active-window-only    matches the docs: nothing from these places left the machine
code-file-names       not observed: the docs say it is sent, but no canary was seen
```

It writes `report.md` in the run folder: the claims table, the flow numbers behind each contradiction (canaries masked as `CC-PWW-…`), and two lists that come from how CJ Paine, a privacy engineer at Costco, reviews AI suppliers (IAPP P.S.R. 2026 session "You Are Only as Safe as Your Suppliers", and the AI Governance Collective podcast, November 2026):

- **Questions the docs leave open.** CJ assesses AI one capability at a time, and each capability brings its own follow-up questions. A claims file lists the app's capabilities (`dictation`, `screen_context`, `clipboard`, `chat_assistant`, `meeting_notes`), and the report lists every checklist question for them that no claim answers.
- **Data lifecycle gaps.** CJ's red flag is a supplier who cannot walk a prompt step by step through its life, including caches, retrieval stores and logs. The claims file links the doc for each step (capture, transport, processing, caching, logging, training, deletion), and the report names the steps nobody documented.

`report` exits with 1 when a claim is contradicted.

#### Retention claims

Some claims are about time: "context is deleted after 30 days". CJ asks for proof at day 35. A run's canaries were sent on a known day, so the user's half of that proof is possible: request the app's data export after the stated time plus 5 days, then search it.

```bash
PYTHONPATH=src python3 -m contextcanary recheck runs/20261211-004116-b01f --claims claims/demo-leaky-app.json --export ~/Downloads/export.zip
```

```
context-30-days (30 days, due 2027-01-15): still in the export after the deadline (contradicts the docs)
  found in /Users/me/Downloads/export.zip!history/context.json
```

It reads zip files, folders and single files, uses the same matcher as `check` (so encoded and hashed canaries count), skips any file over 32 MiB instead of reading it, and writes `recheck.json` in the run folder. A canary still in the export after the deadline contradicts the claim. A clean export is weaker evidence: it shows what the export holds, not that every copy on the vendor's side is gone.

### What the matcher looks for

An app may encode, hash or compress text before sending it, so the matcher does not only search for the plain value.

| Shape | Example of what it catches |
|---|---|
| plain, any case | `"ctx": "cc-clp-hm1e9ra5f2kh"` |
| URL-encoded | `q=CC%2DCLP%2DHM1E9RA5F2KH` |
| JSON `\u00XX` escapes | `"CC-..."` |
| base64 and base64url | the value base64-encoded inside a longer message, at any byte position |
| hex | `43432d434c502d...` |
| MD5, SHA-1, SHA-256 | a hex hash of the value |

Before searching, it unpacks gzip, zlib, deflate, zstd and brotli bodies, including one layer inside another. Every unpacked layer is capped at 32 MiB, so a tiny "zip bomb" body cannot fill up memory. Brotli needs `pip install brotli`, and zstd before Python 3.14 needs `pip install zstandard` (or `pip install -e ".[compression]"` for both).

Base64 needs extra care. It turns every 3 bytes into 4 characters, so the same value looks different depending on where it starts inside a message. The matcher builds all 3 versions and keeps only the characters that come from the value itself.

### Verify

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The same tests run on every push in GitHub Actions (Python 3.10, 3.12 and 3.13). The brotli and zstd tests are skipped if those libraries are not installed, and the end-to-end test is skipped if `mitmdump` is not installed. CI installs all three (mitmproxy only on 3.12 and 3.13, because it needs Python 3.12 or newer).

### Roadmap

- [x] Places list and CLI
- [x] `new-run`: one fresh canary per place for each run
- [x] Matcher for plain, base64, URL-encoded, hex and hashed canaries inside gzip, deflate, brotli and zstd bodies
- [x] mitmproxy addon that records requests and WebSocket messages, and a `check` command
- [x] A small leaky demo app and an end-to-end test
- [x] `place`: puts the canaries on screen, in the clipboard and in password fields on macOS
- [x] `trigger`: presses the app's hotkey, speaks a test sentence, then stops recording
- [x] Claims files (what each app's docs say, with the link and the date I read it), a report, and `recheck` for deletion claims
- [ ] First real results, after the disclosure window

### Related work

- Leaky Forms (USENIX Security 2022) found emails and passwords leaking from web forms, in plain, encoded and hashed form. My matcher follows the same idea.
- LeakyLM (2026) looked at web AI chat apps sending data to trackers. contextcanary looks at desktop apps and the context they read from your machine.

### License

MIT
