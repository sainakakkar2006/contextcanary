"""Put a run's canaries where a desktop app can read them (macOS).

The placer makes a few small files in <run folder>/stage/ and opens them:

  clipboard          copied with pbcopy
  background_window  a note opened in TextEdit, behind everything else
  code_file_name     a file named after the canary, opened in a code editor
  screen, before_cursor, after_cursor, password_web, password_custom
                     a local test page opened in the browser, which ends up
                     as the active window
  password_native    a native macOS password dialog, only with
                     --focus password_native

The test page has a text field with the cursor between the before_cursor and
after_cursor values, a real <input type=password>, and a password box built
from a plain div that hides its text with CSS. The last one looks like a
password field to a person, but to macOS it is normal text.

Only one field can have the keyboard focus, so each run picks one with
--focus. password_native is only placed when it has the focus, because the
dialog takes over the screen. placed.json in the run folder says what was
placed and where, so a later report can tell "not sent" from "not tested".

prepare() writes the files and returns the steps without running anything,
so it can be tested on any system. execute() runs the steps.
"""

import html
import json
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from contextcanary.runs import load_run

STAGE_DIR = "stage"
PLACED_FILE = "placed.json"
FOCUS_CHOICES = ("text", "password_web", "password_custom", "password_native")
CODE_EDITORS = ("Visual Studio Code", "Cursor", "Zed", "Xcode")
FALLBACK_EDITOR = "TextEdit"
APP_DIRS = (Path("/Applications"), Path.home() / "Applications", Path("/System/Applications"))
WAIT_AFTER_OPEN = 1.0  # seconds for the new window to draw after its app comes to the front
FRONT_TIMEOUT = 20.0  # seconds to wait for an app to come to the front (a cold start of VS Code is slow)
POLL = 0.5


@dataclass
class Step:
    description: str
    argv: list
    input: str = None  # text sent to the command's stdin
    background: bool = False  # start it and move on (used for the dialog, which waits for a click)
    wait: float = 0.0
    front: str = None  # the app that should be in front once this step is done


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>contextcanary test page</title>
<style>
  body {{ font: 16px -apple-system, sans-serif; margin: 40px auto; max-width: 720px; padding: 0 16px; }}
  label {{ display: block; margin-top: 24px; font-weight: 600; }}
  textarea, input, .custom {{ display: block; width: 100%; box-sizing: border-box; margin-top: 6px;
    padding: 8px; font: 16px ui-monospace, monospace; border: 1px solid #888; border-radius: 6px; }}
  .custom {{ -webkit-text-security: disc; min-height: 2.4em; }}
  .note {{ color: #555; }}
</style>
</head>
<body data-focus="{focus}">
<h1>contextcanary test page</h1>
<p class="note">Every value on this page is a fake test value for run {run_id}.</p>
<p id="screen">Shown on screen: {screen}</p>

<label for="text">Text field (the cursor starts between the two values)</label>
<textarea id="text" rows="4" data-cursor="{cursor}">{before_cursor}  {after_cursor}</textarea>

<label for="password_web">Web password field</label>
<input id="password_web" type="password" autocomplete="off" value="{password_web}">

<label id="custom-label">Custom password box (a div that hides its text with CSS)</label>
<div id="password_custom" class="custom" contenteditable="true" role="textbox" aria-labelledby="custom-label">{password_custom}</div>

<script>
  const field = document.getElementById(document.body.dataset.focus) || document.getElementById("text");
  field.focus();
  if (field.id === "text") {{
    const n = Number(field.dataset.cursor);
    field.setSelectionRange(n, n);
  }} else if (field.id === "password_custom") {{
    const range = document.createRange();
    range.selectNodeContents(field);
    range.collapse(false);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }}
</script>
</body>
</html>
"""


def page_html(run_id, values, focus="text"):
    """Return the test page with this run's canaries in it."""
    fields = {place: html.escape(value) for place, value in values.items()}
    return PAGE.format(
        focus=html.escape(focus if focus != "password_native" else "text"),
        run_id=html.escape(run_id),
        cursor=len(values["before_cursor"]) + 1,  # between the two spaces
        **fields,
    )


def app_installed(name):
    return any((folder / f"{name}.app").exists() for folder in APP_DIRS)


def find_editor(app_exists=app_installed):
    """Return the first code editor that is installed, or TextEdit."""
    for name in CODE_EDITORS:
        if app_exists(name):
            return name
    return FALLBACK_EDITOR


def applescript_string(text):
    """Quote text for AppleScript, so a quote or backslash in it cannot end the string."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def native_password_script(value):
    return (
        'display dialog "Native password field for contextcanary. The value is a fake test value." '
        f'default answer {applescript_string(value)} with hidden answer with title "contextcanary" '
        'buttons {"Done"} default button "Done" giving up after 900'
    )


def prepare(run_dir, focus="text", browser="Safari", editor=None):
    """Write the stage files and return (steps, placed). Nothing is opened yet."""
    if focus not in FOCUS_CHOICES:
        raise ValueError(f"focus must be one of {', '.join(FOCUS_CHOICES)}")
    run = load_run(run_dir)
    values = {row["place"]: row["value"] for row in run["canaries"]}
    editor = editor or find_editor()

    stage = Path(run_dir) / STAGE_DIR
    stage.mkdir(exist_ok=True)
    page = stage / "page.html"
    page.write_text(page_html(run["run_id"], values, focus))
    note = stage / "background-note.txt"
    note.write_text(f"Background window for contextcanary run {run['run_id']}.\n{values['background_window']}\n")
    code_file = stage / f"{values['code_file_name']}.py"
    code_file.write_text('print("contextcanary test file")\n')

    steps = [
        Step("copy the clipboard canary", ["pbcopy"], input=values["clipboard"]),
        Step(
            "open the background note in TextEdit",
            ["open", "-a", "TextEdit", str(note)],
            wait=WAIT_AFTER_OPEN,
            front="TextEdit",
        ),
        Step(
            f"open {code_file.name} in {editor}",
            ["open", "-a", editor, str(code_file)],
            wait=WAIT_AFTER_OPEN,
            front=editor,
        ),
        Step(
            f"open the test page in {browser}",
            ["open", "-a", browser, str(page)],
            wait=WAIT_AFTER_OPEN,
            front=browser,
        ),
    ]
    native = focus == "password_native"
    if native:
        steps.append(
            Step(
                "show a native password dialog",
                ["osascript", "-e", native_password_script(values["password_native"])],
                background=True,
            )
        )

    where = {
        "screen": f"visible text on the test page in {browser}",
        "before_cursor": "test page text field, before the cursor",
        "after_cursor": "test page text field, after the cursor",
        "background_window": "TextEdit window behind the browser",
        "code_file_name": f"name of a file open in {editor}",
        "clipboard": "clipboard",
        "password_web": "test page <input type=password>",
        "password_custom": "test page div password box",
    }
    if native:
        where["password_native"] = "native macOS password dialog"
    placed = {
        "focus": focus,
        "browser": browser,
        "editor": editor,
        "editor_is_code_editor": editor != FALLBACK_EDITOR,
        "places": where,
        "not_placed": [] if native else ["password_native"],
    }
    return steps, placed


def front_app(run=subprocess.run):
    """Return the name of the app in front, such as "Safari", or None if it cannot tell.

    lsappinfo ships with macOS and needs no Accessibility or Automation permission.
    """
    try:
        asn = run(["lsappinfo", "front"], text=True, capture_output=True, check=True).stdout.strip()
        info = run(["lsappinfo", "info", "-only", "bundlepath", asn], text=True, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    path = info.stdout.strip().rpartition("=")[2].strip('"')
    return Path(path).stem or None


def wait_for_front(app, front=front_app, sleep=time.sleep, timeout=FRONT_TIMEOUT):
    """Wait until app is in front. True when it is, or when the front app cannot be read."""
    for _ in range(int(timeout / POLL)):
        now = front()
        if now is None or now == app:
            return True
        sleep(POLL)
    return False


def execute(steps, run=subprocess.run, popen=subprocess.Popen, sleep=time.sleep, front=front_app):
    """Run the steps in order. Raises if a command fails.

    An app that opens slowly can come up on top of a later window, so each open
    step waits until its app is in front before the next one starts. Returns the
    apps that never came to the front, after one try to bring each forward again.
    """
    missed = []
    for step in steps:
        if step.background:
            popen(
                step.argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            run(step.argv, input=step.input, text=True, capture_output=True, check=True)
        if step.front and not wait_for_front(step.front, front, sleep):
            run(["open", "-a", step.front], text=True, capture_output=True, check=True)
            if not wait_for_front(step.front, front, sleep):
                missed.append(step.front)
        if step.wait:
            sleep(step.wait)
    return missed


def save_placed(run_dir, placed, now=None):
    now = now or datetime.now(timezone.utc)
    data = {"placed_utc": now.isoformat(timespec="seconds"), **placed}
    path = Path(run_dir) / PLACED_FILE
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path
