"""The places on a Mac where a desktop AI app could read text.

Each run puts one fake value (a canary) in each place. If a canary shows up in
the app's traffic, the code in the canary tells us which place it came from.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Place:
    id: str
    code: str  # three letters, goes inside the canary value
    description: str
    sensitive: bool  # apps usually say they never read these


PLACES = (
    Place("screen", "SCR", "Text shown in the active window", False),
    Place("before_cursor", "BCR", "Text before the cursor in the focused field", False),
    Place("after_cursor", "ACR", "Text after the cursor in the focused field", False),
    Place("background_window", "BGW", "Text in a window behind the active one", False),
    Place("code_file_name", "FIL", "Name of a file open in a code editor", False),
    Place("clipboard", "CLP", "Text copied to the clipboard", True),
    Place("password_native", "PWN", "Text in a native macOS password field", True),
    Place("password_web", "PWW", "Text in a web page <input type=password>", True),
    Place("password_custom", "PWC", "Text in a password box built from a plain div", True),
)


def get_place(place_id):
    """Return the Place with this id, or raise KeyError."""
    for place in PLACES:
        if place.id == place_id:
            return place
    raise KeyError(place_id)
