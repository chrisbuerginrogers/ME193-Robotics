"""The 8x13 LED matrix: a 5x7 font for text, the dog's faces, and scrolling.

Frames are numpy arrays, 8 rows x 13 columns, brightness 0-7. Python builds
every frame and sends it to the sketch, which only draws it. Text that fits
(2 characters) is shown still; longer text scrolls right to left.
"""

import time

import numpy as np

ROWS, COLS = 8, 13

# 5x7 font (some narrow characters are 1-3 wide). '#' = on. Lower case is
# shown as upper case.
FONT = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["###..", "#..#.", "#...#", "#...#", "#...#", "#..#.", "###.."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": ["###", ".#.", ".#.", ".#.", ".#.", ".#.", "###"],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "#.#.#", ".#.#."],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": [".#.", "##.", ".#.", ".#.", ".#.", ".#.", "###"],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    " ": ["...", "...", "...", "...", "...", "...", "..."],
    "!": ["#", "#", "#", "#", "#", ".", "#"],
    "?": [".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."],
    ".": [".", ".", ".", ".", ".", ".", "#"],
    ",": ["..", "..", "..", "..", "..", ".#", "#."],
    "'": ["#", "#", ".", ".", ".", ".", "."],
    '"': ["#.#", "#.#", "...", "...", "...", "...", "..."],
    "-": ["...", "...", "...", "###", "...", "...", "..."],
    "+": [".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."],
    ":": [".", ".", "#", ".", ".", "#", "."],
    "/": ["....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."],
    "°": [".#.", "#.#", ".#.", "...", "...", "...", "..."],
    "♥": [".#.#.", "#####", "#####", ".###.", "..#..", ".....", "....."],
}


def _grid(rows):
    """Rows of '#'/'.' strings -> 8x13 array (checks every row is 13 wide)."""
    assert len(rows) == ROWS and all(len(r) == COLS for r in rows), rows
    return np.array([[7 if c == "#" else 0 for c in r] for r in rows], np.uint8)


FACES = {
    "happy": _grid([
        ".............",
        "..##.....##..",
        "..##.....##..",
        ".............",
        ".#.........#.",
        "..#.......#..",
        "...#######...",
        ".............",
    ]),
    "sad": _grid([
        ".............",
        "..##.....##..",
        "..##.....##..",
        ".............",
        ".............",
        "...#######...",
        "..#.......#..",
        ".#.........#.",
    ]),
    "neutral": _grid([
        ".............",
        "..##.....##..",
        "..##.....##..",
        ".............",
        ".............",
        ".....###.....",
        ".............",
        ".............",
    ]),
    "excited": _grid([
        "..##.....##..",
        ".####...####.",
        ".####...####.",
        "..##.....##..",
        ".............",
        "....#####....",
        "....#...#....",
        ".....###.....",
    ]),
    "sleepy": _grid([
        "..........###",
        "...........#.",
        "..........###",
        ".###.....###.",
        ".............",
        ".............",
        ".....###.....",
        ".............",
    ]),
    "confused": _grid([
        ".........##..",
        "..##.........",
        "..##.....##..",
        ".........##..",
        ".............",
        "....##.......",
        "......###....",
        ".............",
    ]),
    "dead": _grid([
        ".#.#.....#.#.",
        "..#.......#..",
        ".#.#.....#.#.",
        ".............",
        ".............",
        "...#######...",
        ".............",
        ".............",
    ]),
    "heart": _grid([
        "...##...##...",
        "..####.####..",
        "..#########..",
        "..#########..",
        "...#######...",
        "....#####....",
        ".....###.....",
        "......#......",
    ]),
    "startled": _grid([
        ".###.....###.",
        ".#.#.....#.#.",
        ".###.....###.",
        ".............",
        ".....###.....",
        "....#...#....",
        ".....###.....",
        ".............",
    ]),
    "thinking": _grid([
        "...##.....##.",
        "...##.....##.",
        ".............",
        ".............",
        ".............",
        ".............",
        "..#...#...#..",
        ".............",
    ]),
}


from skills import FACE_NAMES  # noqa: E402
assert sorted(FACES) == sorted(FACE_NAMES), "update skills.FACE_NAMES"


def text_columns(text):
    """Text -> list of 8-tall columns (the whole message, 1 blank col between)."""
    cols = []
    for ch in text:
        glyph = FONT.get(ch) or FONT.get(ch.upper()) or FONT["?"]
        w = len(glyph[0])
        for x in range(w):
            cols.append([7 if glyph[y][x] == "#" else 0 for y in range(7)] + [0])
        cols.append([0] * ROWS)
    if cols:
        cols.pop()   # no gap after the last character
    return cols


def text_frame(text):
    """Text that fits on the matrix, centred. None if it doesn't fit."""
    cols = text_columns(text)
    if len(cols) > COLS:
        return None
    f = np.zeros((ROWS, COLS), np.uint8)
    x0 = (COLS - len(cols)) // 2
    for i, c in enumerate(cols):
        f[:, x0 + i] = c
    return f


class Display:
    """Keeps track of what's on the matrix and animates scrolling.

    Only tick() talks to the robot, and it's called from the main loop (the
    only thread allowed to use the Bridge)."""

    SCROLL_S = 0.08   # seconds per column

    def __init__(self, robot):
        self.robot = robot
        self.current = None          # frame on the matrix now
        self.wanted = FACES["neutral"]
        self.scroll_cols = None      # list of columns while scrolling
        self.scroll_pos = 0
        self.scroll_next = 0.0
        self.passes_done = 0
        self.repeat = True
        self.description = "neutral face"

    # ---- what to show ----------------------------------------------------
    def show_face(self, name):
        self.scroll_cols = None
        self.wanted = FACES.get(name, FACES["neutral"])
        self.description = f"{name} face"

    def show_frame(self, frame, description="custom"):
        self.scroll_cols = None
        self.wanted = frame
        self.description = description

    def show_text(self, text, repeat=True):
        """Static if it fits, otherwise scroll (forever if repeat, else once
        and then leave the last screenful)."""
        self.description = f'text "{text}"'
        f = text_frame(text)
        if f is not None:
            self.scroll_cols = None
            self.wanted = f
            self.passes_done = 1
            return
        blank = [[0] * ROWS] * COLS
        self.scroll_cols = blank + text_columns(text) + blank
        self.scroll_pos = 0
        self.scroll_next = 0.0
        self.passes_done = 0
        self.repeat = repeat

    def text_shown_once(self):
        return self.scroll_cols is None or self.passes_done > 0

    # ---- main loop ---------------------------------------------------------
    def tick(self, now=None):
        now = now or time.time()
        if self.scroll_cols is not None and now >= self.scroll_next:
            self.scroll_next = now + self.SCROLL_S
            window = self.scroll_cols[self.scroll_pos:self.scroll_pos + COLS]
            self.wanted = np.array(window, np.uint8).T
            self.scroll_pos += 1
            if self.scroll_pos + COLS > len(self.scroll_cols):
                self.passes_done += 1
                if self.repeat:
                    self.scroll_pos = 0
                else:
                    self.scroll_cols = None   # stay on the last (blank) window
        if self.current is None or not np.array_equal(self.current, self.wanted):
            self.current = self.wanted.copy()
            self.robot.draw(self.current)


def ascii_frame(frame):
    """For the simulator / logs."""
    return "\n".join("".join("#" if v else "." for v in row) for row in frame)
