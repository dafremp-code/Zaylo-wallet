"""
Zaylo Wallet 
Author:Darren Yaw Boateng Frempong
"""

import base64
import csv
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import struct
import threading
import tkinter as tk
import zlib
from datetime import date, datetime, timedelta
from tkinter import filedialog
from tkinter import font as tkfont
from tkinter import messagebox, ttk

try:
    import winsound                      # built into Python on Windows
except ImportError:
    winsound = None

DATA_FILE = "zaylo_data.json"
MERCHANT_FEE_RATE = 0.01           # merchants pay 1% on money going out
DAILY_LIMIT = 5000.0               # personal and savings accounts, per day
MERCHANT_DAILY_LIMIT = 50000.0     # merchants, per day
SAVINGS_MIN_BALANCE = 10.0         # savings accounts must keep this much
MAX_PIN_TRIES = 3
LOCK_SECONDS = 30
IDLE_SECONDS = 120                 # auto logout after 2 minutes of no activity

LIMIT_KINDS = ("Withdraw", "Sent")                       # count toward the daily limit
IN_KINDS = ("Deposit", "Received", "From savings")
OUT_KINDS = ("Withdraw", "Sent", "To savings")
GH_PREFIXES = {"020", "023", "024", "025", "026", "027", "028",
               "050", "053", "054", "055", "056", "057", "059"}

# Colours (light theme). Dark mode swaps these values at run time.
BG = "#F3F6FA"              # window background
CARD = "#FFFFFF"            # cards and pop-ups
FIELD = "#F1F5F9"           # text boxes
LINE = "#E2E8F0"            # thin borders
TEXT = "#0F1F2E"
MUTED = "#64748B"
PRIMARY = "#0D9488"         # main teal
PRIMARY_HOVER = "#0B7A70"
ON_PRIMARY = "#FFFFFF"      # text on a primary button
SOFT = "#E3F3F0"            # secondary buttons
SOFT_HOVER = "#CFEAE5"
SOFT_TEXT = "#0B6B62"
HERO = "#0F2B46"            # balance card
HERO_MUTED = "#9FB4C9"
CHIP = "#1E4468"
CHIP_HOVER = "#2A5782"
SUCCESS = "#15803D"
DANGER = "#E11D48"
ACCENT = "#F5A524"          # gold

LIGHT_THEME = {
    "BG": BG, "CARD": CARD, "FIELD": FIELD, "LINE": LINE, "TEXT": TEXT, "MUTED": MUTED,
    "PRIMARY": PRIMARY, "PRIMARY_HOVER": PRIMARY_HOVER, "ON_PRIMARY": ON_PRIMARY,
    "SOFT": SOFT, "SOFT_HOVER": SOFT_HOVER, "SOFT_TEXT": SOFT_TEXT, "HERO": HERO,
    "HERO_MUTED": HERO_MUTED, "CHIP": CHIP, "CHIP_HOVER": CHIP_HOVER,
    "SUCCESS": SUCCESS, "DANGER": DANGER, "ACCENT": ACCENT,
}
DARK_THEME = {
    "BG": "#0B1220", "CARD": "#131C2E", "FIELD": "#1A2640", "LINE": "#24324D",
    "TEXT": "#E8EEF7", "MUTED": "#8EA0B8", "PRIMARY": "#2DD4BF",
    "PRIMARY_HOVER": "#5EEAD4", "ON_PRIMARY": "#06231F", "SOFT": "#1E2B45",
    "SOFT_HOVER": "#2A3B5E", "SOFT_TEXT": "#5EEAD4", "HERO": "#12385C",
    "HERO_MUTED": "#A9BDD3", "CHIP": "#24517E", "CHIP_HOVER": "#2F6397",
    "SUCCESS": "#34D399", "DANGER": "#FB7185", "ACCENT": "#F5A524",
}
THEMES = {"light": LIGHT_THEME, "dark": DARK_THEME}


def apply_theme(name):
    """Copy a theme's colours into the colour names above (BG, CARD, ...)."""
    globals().update(THEMES[name])


# Sound effects as (frequency in Hz, length in ms)
TONES = {
    "tap": [(1000, 20)],
    "error": [(240, 140), (180, 220)],
    "success": [(660, 70), (880, 80), (1175, 120)],
}

# Everything on screen is sized in "px" units so it stays the same shape on
# sharp, high-resolution screens. The scale is set when the window opens.
UI_SCALE = 1.0


def px(value):
    """Turn a design size into real pixels for this screen."""
    return max(int(round(value * UI_SCALE)), 1) if value else 0


def enable_sharp_text():
    """On Windows, stop the system from stretching (and blurring) the window."""
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except (ImportError, AttributeError, OSError):
        pass


# ---------------- Part 1: Custom exceptions ----------------

class InsufficientFundsError(Exception):
    """Raised when an account does not have enough money."""
    pass


class DailyLimitError(Exception):
    """Raised when a transaction would pass the daily limit."""
    pass


class SessionEndedError(Exception):
    """Raised when the user was logged out while an action was running."""
    pass


# ---------------- Part 2: PIN and time helpers ----------------

def hash_pin(pin, salt=None):
    """Return 'salt$hash'. The PIN itself is never stored."""
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def check_pin(pin, stored):
    salt = stored.split("$")[0]
    return hmac.compare_digest(hash_pin(pin, salt), stored)


def pretty_time(text):
    """Turn a stored timestamp into a friendly one."""
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").strftime("%d %b %Y, %H:%M")
    except ValueError:
        return text


# ---------------- Part 3: Model classes ----------------

class Transaction:
    """One line in an account's history."""

    def __init__(self, kind, amount, fee, balance_after, note="", time=None):
        self.kind = kind          # Deposit, Withdraw, Sent, Received, To savings, From savings
        self.amount = amount
        self.fee = fee
        self.balance_after = balance_after
        self.note = note
        # Uses the date and time on the user's computer
        self.time = time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def to_dict(self):
        return {
            "kind": self.kind,
            "amount": self.amount,
            "fee": self.fee,
            "balance_after": self.balance_after,
            "note": self.note,
            "time": self.time,
        }

    def __str__(self):
        return (f"{pretty_time(self.time)}  {self.kind:<12} GH₵{self.amount:>10.2f}  "
                f"bal GH₵{self.balance_after:.2f}")


class Account:
    """A personal mobile money account protected by a PIN."""

    daily_limit = DAILY_LIMIT
    min_balance = 0.0
    can_send = True

    def __init__(self, name, phone, pin_hash, balance=0.0):
        self.name = name
        self.phone = phone
        self.pin_hash = pin_hash
        self.balance = balance
        self.history = []

    # --- PIN ---
    def verify_pin(self, pin):
        return check_pin(pin, self.pin_hash)

    def set_pin(self, pin):
        self.pin_hash = hash_pin(pin)

    # --- details shown on screen ---
    def fee_for(self, amount):
        """Personal accounts pay no fee."""
        return 0.0

    def account_type(self):
        return "Personal"

    def display_name(self):
        return self.name

    def first_name(self):
        return self.name.split()[0]

    def rule_text(self):
        return "No fees on personal transactions"

    # --- daily limit ---
    def spent_today(self):
        today = date.today().isoformat()
        total = sum(t.amount for t in self.history
                    if t.kind in LIMIT_KINDS and t.time.startswith(today))
        return round(total, 2)

    def remaining_today(self):
        return round(max(self.daily_limit - self.spent_today(), 0.0), 2)

    # --- money movement ---
    def _check_amount(self, amount):
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Amount must be more than zero")

    def deposit(self, amount, kind="Deposit", note=""):
        self._check_amount(amount)
        self.balance = round(self.balance + amount, 2)
        self.history.append(Transaction(kind, amount, 0.0, self.balance, note))

    def check_withdrawal(self, amount):
        """Make sure money can leave the account. Returns (fee, total) or raises."""
        self._check_amount(amount)
        remaining = self.remaining_today()
        if amount > remaining:
            raise DailyLimitError(
                f"Daily limit of GH₵{self.daily_limit:,.0f} reached. "
                f"You can still use GH₵{remaining:,.2f} today.")
        fee = self.fee_for(amount)
        total = round(amount + fee, 2)
        if round(self.balance - total, 2) < self.min_balance:
            if self.min_balance:
                raise InsufficientFundsError(
                    f"Keep at least GH₵{self.min_balance:.2f} in this account.")
            raise InsufficientFundsError(
                f"Not enough money. This needs GH₵{total:,.2f} including fees.")
        return fee, total

    def withdraw(self, amount, kind="Withdraw", note=""):
        fee, total = self.check_withdrawal(amount)
        self.balance = round(self.balance - total, 2)
        self.history.append(Transaction(kind, amount, fee, self.balance, note))

    def transfer_to(self, other, amount):
        if other is self:
            raise ValueError("You cannot send money to yourself")
        self.withdraw(amount, kind="Sent", note=f"to {other.display_name()}")
        other.deposit(amount, kind="Received", note=f"from {self.display_name()}")

    def to_dict(self):
        return {
            "type": "personal",
            "name": self.name,
            "phone": self.phone,
            "pin_hash": self.pin_hash,
            "balance": self.balance,
            "history": [t.to_dict() for t in self.history],
        }


class MerchantAccount(Account):
    """A business account: higher daily limit, but pays a fee on money going out."""

    daily_limit = MERCHANT_DAILY_LIMIT

    def __init__(self, name, phone, pin_hash, business, balance=0.0):
        super().__init__(name, phone, pin_hash, balance)
        self.business = business

    def fee_for(self, amount):
        return round(amount * MERCHANT_FEE_RATE, 2)

    def account_type(self):
        return "Merchant"

    def display_name(self):
        return self.business

    def rule_text(self):
        return f"{MERCHANT_FEE_RATE:.0%} fee on money going out"

    def to_dict(self):
        data = super().to_dict()
        data["type"] = "merchant"
        data["business"] = self.business
        return data


class SavingsAccount(Account):
    """A savings account: no fees, must keep a minimum balance, cannot send money."""

    min_balance = SAVINGS_MIN_BALANCE
    can_send = False

    def account_type(self):
        return "Savings"

    def rule_text(self):
        return f"Keep at least GH₵{SAVINGS_MIN_BALANCE:.2f} · cannot send money"

    def transfer_to(self, other, amount):
        raise ValueError("Savings accounts cannot send money. Withdraw it first.")

    def to_dict(self):
        data = super().to_dict()
        data["type"] = "savings"
        return data


def create_account(kind, name, phone, pin, business=""):
    """Make the right kind of account for a new customer."""
    pin_hash = hash_pin(pin)
    if kind == "Merchant":
        return MerchantAccount(name, phone, pin_hash, business)
    if kind == "Savings":
        return SavingsAccount(name, phone, pin_hash)
    return Account(name, phone, pin_hash)


# ---------------- Part 4: Saving and loading ----------------

def account_from_dict(data):
    """Build the right kind of account from saved data."""
    kind = data["type"]
    args = (data["name"], data["phone"], data["pin_hash"])
    # older save files may hold a separate savings pot: fold it back into the balance
    balance = round(data["balance"] + data.get("savings", 0.0), 2)
    if kind == "merchant":
        account = MerchantAccount(*args, data["business"], balance)
    elif kind == "savings":
        account = SavingsAccount(*args, balance)
    else:
        account = Account(*args, balance)
    account.history = [Transaction(**t) for t in data["history"]]
    return account


def save_accounts(accounts):
    with open(DATA_FILE, "w", encoding="utf-8") as file:
        json.dump([a.to_dict() for a in accounts.values()], file, indent=2)


def load_accounts():
    """Return {phone: account}. Makes demo accounts on the first run.

    Demo PINs: Ama 1234, Kofi 5678, Akosua 4321, Yaw 1111
    """
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        accounts = [account_from_dict(d) for d in data]
        if not accounts:
            raise ValueError("empty data file")
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        accounts = [
            Account("Ama Mensah", "0241112222", hash_pin("1234"), 500.0),
            Account("Kofi Boateng", "0553334444", hash_pin("5678"), 200.0),
            MerchantAccount("Akosua Darko", "0205556666", hash_pin("4321"),
                            "Auntie Akos Chop Bar", 1000.0),
            SavingsAccount("Yaw Owusu", "0271234567", hash_pin("1111"), 300.0),
        ]
    return {a.phone: a for a in accounts}


# ---------------- Part 5: Sharp graphics (anti-aliased shapes and the icon) ----------------

def rgb(color):
    """'#RRGGBB' -> (r, g, b)."""
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def png_base64(width, height, rgba):
    """Build a PNG (with see-through edges) from raw RGBA bytes. Tk can load it directly."""
    rows = b"".join(b"\x00" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows, 9))
           + chunk(b"IEND", b""))
    return base64.b64encode(png)


_coverage = {}
_corners = {}


def coverage(radius, border, samples=4):
    """For one corner: how much of each pixel is inside the shape and inside its border."""
    key = (radius, border)
    if key not in _coverage:
        table = []
        for y in range(radius):
            row = []
            for x in range(radius):
                outer = inner = 0
                for j in range(samples):
                    for i in range(samples):
                        dist = math.hypot(x + (i + .5) / samples - radius,
                                          y + (j + .5) / samples - radius)
                        outer += dist <= radius
                        inner += dist <= radius - border
                row.append((outer / samples ** 2, inner / samples ** 2))
            table.append(row)
        _coverage[key] = table
    return _coverage[key]


def corner_image(radius, fill, outline, border, corner):
    """A smooth quarter-circle corner (0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right)."""
    key = (radius, fill, outline, border, corner)
    image = _corners.get(key)
    if image is None:
        table = coverage(radius, border)
        fill_rgb, line_rgb = rgb(fill), rgb(outline)
        data = bytearray()
        for y in range(radius):
            ty = radius - 1 - y if corner in (2, 3) else y
            for x in range(radius):
                tx = radius - 1 - x if corner in (1, 3) else x
                outer, inner = table[ty][tx]
                if outer <= 0:
                    data += b"\x00\x00\x00\x00"
                    continue
                ring = outer - inner
                data += bytes(round((fill_rgb[k] * inner + line_rgb[k] * ring) / outer)
                              for k in range(3))
                data.append(round(255 * outer))
        image = tk.PhotoImage(data=png_base64(radius, radius, bytes(data)))
        _corners[key] = image
    return image


def draw_box(canvas, x1, y1, x2, y2, radius, fill, outline=None, border=1, tag="shape"):
    """Draw a smooth rounded box (with an optional border) covering x1..x2, y1..y2."""
    r = max(min(int(radius), (x2 - x1) // 2, (y2 - y1) // 2), 0)
    if outline is None:
        outline, border = fill, 0
    border = min(border, r) if r else border

    def block(a, b, c, d, color):
        if c > a and d > b:
            canvas.create_rectangle(a, b, c, d, fill=color, outline="", width=0, tags=tag)

    block(x1 + r, y1, x2 - r, y2, outline)
    block(x1, y1 + r, x2, y2 - r, outline)
    if border:
        block(x1 + r, y1 + border, x2 - r, y2 - border, fill)
        block(x1 + border, y1 + r, x2 - border, y2 - r, fill)
    if r:
        spots = ((x1, y1), (x2 - r, y1), (x1, y2 - r), (x2 - r, y2 - r))
        for corner, (x, y) in enumerate(spots):
            canvas.create_image(x, y, anchor="nw", tags=tag,
                                image=corner_image(r, fill, outline, border, corner))
    canvas.tag_lower(tag)


def build_icon(size):
    """The Zaylo logo: a navy-to-teal rounded square with a white Z and a gold slash."""
    start, end = rgb("#0F2B46"), rgb("#0D9488")
    white, gold = (255, 255, 255), rgb(ACCENT)
    samples = 3 if size <= 72 else 2
    corner = 0.22

    def slash_distance(u, v):
        ax, ay, bx, by = 0.72, 0.35, 0.28, 0.65
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((u - ax) * dx + (v - ay) * dy) / (dx * dx + dy * dy)))
        return math.hypot(u - (ax + t * dx), v - (ay + t * dy))

    data = bytearray()
    for y in range(size):
        for x in range(size):
            total = [0, 0, 0]
            hits = 0
            for j in range(samples):
                for i in range(samples):
                    u = (x + (i + .5) / samples) / size
                    v = (y + (j + .5) / samples) / size
                    dx = max(abs(u - .5) - (.5 - corner), 0)
                    dy = max(abs(v - .5) - (.5 - corner), 0)
                    if dx * dx + dy * dy > corner * corner:
                        continue
                    if .26 <= u <= .74 and (.24 <= v <= .35 or .65 <= v <= .76):
                        color = white
                    elif slash_distance(u, v) <= .055 and .35 <= v <= .65:
                        color = gold
                    else:
                        t = (u + v) / 2
                        color = tuple(a + (b - a) * t for a, b in zip(start, end))
                    hits += 1
                    for k in range(3):
                        total[k] += color[k]
            if hits:
                data += bytes(round(c / hits) for c in total)
                data.append(round(255 * hits / samples ** 2))
            else:
                data += b"\x00\x00\x00\x00"
    return tk.PhotoImage(data=png_base64(size, size, bytes(data)))


# ---------------- Part 6: Rounded widgets (drawn on canvases) ----------------

class RoundButton(tk.Canvas):
    """A button with smooth rounded corners and a hover colour."""

    def __init__(self, parent, text, command, fill, hover, fg, font,
                 outline=None, padx=16, pady=9, radius=12):
        label_font = tkfont.Font(font=font)
        width = label_font.measure(text) + 2 * px(padx)
        height = label_font.metrics("linespace") + 2 * px(pady)
        super().__init__(parent, width=width, height=height, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.label_font = label_font
        self.text = text
        self.command = command
        self.fill, self.hover, self.fg = fill, hover, fg
        self.outline, self.radius = outline, px(radius)
        self.color = fill
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self.paint(self.hover))
        self.bind("<Leave>", lambda e: self.paint(self.fill))
        self.bind("<ButtonRelease-1>", self.on_release)

    def paint(self, color):
        self.color = color
        self.draw()

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            return
        draw_box(self, 0, 0, width, height, self.radius, self.color, self.outline, px(1))
        self.create_text(width // 2, height // 2, text=self.text, fill=self.fg,
                         font=self.label_font)

    def on_release(self, event):
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            self.command()

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self.text = kw.pop("text")
            self.draw()
        if cnf or kw:
            super().configure(cnf, **kw)

    config = configure


class RoundCard(tk.Canvas):
    """A card with smooth rounded corners. Put your widgets inside card.body."""

    def __init__(self, parent, fill, outline=None, radius=18, padx=20, pady=14):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0,
                         width=10, height=10)
        self.fill, self.outline, self.radius = fill, outline, px(radius)
        self.padx, self.pady = px(padx), px(pady)
        self.body = tk.Frame(self, bg=fill)
        self.window = self.create_window(self.padx, self.pady, window=self.body, anchor="nw")
        self.bind("<Configure>", self.on_resize)
        self.body.bind("<Configure>", lambda e: self.fit())

    def fit(self):
        """Make the card exactly as big as what is inside it."""
        self.configure(width=self.body.winfo_reqwidth() + 2 * self.padx,
                       height=self.body.winfo_reqheight() + 2 * self.pady)

    def on_resize(self, event):
        self.itemconfigure(self.window, width=max(event.width - 2 * self.padx, 1))
        self.delete("shape")
        draw_box(self, 0, 0, event.width, event.height, self.radius, self.fill,
                 self.outline, px(1))


class RoundField(tk.Canvas):
    """A rounded box that holds an entry (or drop-down). The border lights up on focus."""

    def __init__(self, parent, make_widget, fill, border, focus, radius=10):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0, width=10)
        self.fill, self.border, self.focus_color, self.radius = fill, border, focus, px(radius)
        self.edge, self.edge_width = border, px(1)
        self.widget = make_widget(self)
        height = max(self.widget.winfo_reqheight() + px(16), px(42))
        self.configure(height=height)
        self.window = self.create_window(px(12), height // 2, window=self.widget, anchor="w")
        self.widget.bind("<FocusIn>", lambda e: self.set_edge(self.focus_color, px(2)), add="+")
        self.widget.bind("<FocusOut>", lambda e: self.set_edge(self.border, px(1)), add="+")
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", lambda e: self.widget.focus_set())

    def set_edge(self, color, width):
        self.edge, self.edge_width = color, width
        self.draw()

    def draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4:
            return
        self.itemconfigure(self.window, width=max(width - 2 * px(12), 1))
        self.delete("shape")
        draw_box(self, 0, 0, width, height, self.radius, self.fill, self.edge, self.edge_width)


class RoundBar(tk.Canvas):
    """A slim rounded progress bar. Turns red when almost full."""

    def __init__(self, parent, trough, fill, alert, height=8):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0,
                         width=10, height=px(height))
        self.trough, self.fill, self.alert = trough, fill, alert
        self.value, self.maximum = 0.0, 1.0
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, value, maximum):
        self.value, self.maximum = value, maximum
        self.draw()

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4:
            return
        draw_box(self, 0, 0, width, height, height // 2, self.trough)
        ratio = min(self.value / self.maximum, 1.0) if self.maximum else 0.0
        if ratio > 0:
            color = self.alert if ratio >= 0.9 else self.fill
            draw_box(self, 0, 0, max(int(width * ratio), height), height, height // 2, color)


class Pill(tk.Canvas):
    """A small rounded label, like 'Personal'."""

    def __init__(self, parent, text, fill, fg, font, padx=10, pady=3):
        label_font = tkfont.Font(font=font)
        width = label_font.measure(text) + 2 * px(padx)
        height = label_font.metrics("linespace") + 2 * px(pady)
        super().__init__(parent, width=width, height=height, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0)
        self.label_font = label_font
        draw_box(self, 0, 0, width, height, height // 2, fill)
        self.create_text(width // 2, height // 2, text=text, fill=fg, font=label_font)


class Avatar(tk.Canvas):
    """A round badge with the user's initials."""

    def __init__(self, parent, text, size, fill, fg, font):
        size = px(size)
        super().__init__(parent, width=size, height=size, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0)
        draw_box(self, 0, 0, size, size, size // 2, fill)
        self.create_text(size // 2, size // 2, text=text, fill=fg, font=font)


# ---------------- Part 7: The app (GUI) ----------------

def pick_font_family(root):
    available = set(tkfont.families(root))
    for name in ("Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter",
                 "Helvetica Neue", "Ubuntu", "Cantarell", "DejaVu Sans", "Arial"):
        if name in available:
            return name
    return "Helvetica"


class ZayloApp:
    """The window. Screens: login, register, dashboard (+ pop-ups)."""

    def __init__(self, root):
        global UI_SCALE
        UI_SCALE = min(max(root.winfo_fpixels("1i") / 96.0, 0.8), 3.0)

        self.root = root
        self.accounts = load_accounts()
        self.current = None
        self.phones = []
        self.attempts = {}          # wrong PIN count per phone
        self.locked = {}            # phone -> time the lock ends
        self.phone_entry = None
        self.balance_hidden = True
        self.theme = "light"
        self.screen = "login"
        self.idle_job = None
        self.sound_lock = threading.Lock()

        root.title("Zaylo Wallet")
        root.configure(bg=BG)
        root.resizable(False, False)

        self.family = pick_font_family(root)
        self.icon = build_icon(64)
        self.logo = build_icon(px(60))
        root.iconphoto(True, self.icon)
        self.setup_style()

        self.spacer = tk.Frame(root, width=px(480), height=1, bg=BG)     # minimum width
        self.spacer.pack()
        self.container = tk.Frame(root, bg=BG)
        self.container.pack(fill="both", expand=True)

        for event in ("<Motion>", "<Key>", "<Button>"):
            root.bind_all(event, self.touch, add="+")
        self.show_login()

    # ----- sound -----

    def play(self, kind):
        """Play a short sound: 'tap', 'error' or 'success'."""
        if winsound is None:
            self.root.bell()
            return

        def run():
            with self.sound_lock:
                for frequency, milliseconds in TONES[kind]:
                    try:
                        winsound.Beep(frequency, milliseconds)
                    except RuntimeError:
                        return
        threading.Thread(target=run, daemon=True).start()

    # ----- look and feel -----

    def font(self, size=10, weight="normal"):
        return (self.family, size, weight)

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        option = self.root.option_add
        option("*TCombobox*Listbox.font", f"{{{self.family}}} 10")
        option("*TCombobox*Listbox.background", CARD)
        option("*TCombobox*Listbox.foreground", TEXT)
        option("*TCombobox*Listbox.selectBackground", PRIMARY)
        option("*TCombobox*Listbox.selectForeground", ON_PRIMARY)

        style.configure("Zaylo.TCombobox", padding=px(4), fieldbackground=FIELD,
                        background=FIELD, foreground=TEXT, bordercolor=FIELD,
                        lightcolor=FIELD, darkcolor=FIELD, arrowcolor=MUTED,
                        borderwidth=0, relief="flat")
        style.map("Zaylo.TCombobox", fieldbackground=[("readonly", FIELD)],
                  foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", FIELD)],
                  selectforeground=[("readonly", TEXT)],
                  bordercolor=[("focus", FIELD)], lightcolor=[("focus", FIELD)],
                  darkcolor=[("focus", FIELD)])

        # statement table: no frame, quiet header, slim scrollbar
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Treeview", font=self.font(10), rowheight=px(34), background=CARD,
                        fieldbackground=CARD, foreground=TEXT, borderwidth=0)
        style.configure("Treeview.Heading", font=self.font(9, "bold"), background=FIELD,
                        foreground=MUTED, relief="flat", padding=px(8), borderwidth=0)
        style.map("Treeview", background=[("selected", SOFT)],
                  foreground=[("selected", TEXT)])
        style.map("Treeview.Heading", background=[("active", FIELD)])
        style.layout("Zaylo.Vertical.TScrollbar",
                     [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                         ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Zaylo.Vertical.TScrollbar", background=LINE, troughcolor=CARD,
                        bordercolor=CARD, lightcolor=LINE, darkcolor=LINE,
                        width=px(8), borderwidth=0, relief="flat", gripcount=0)
        style.map("Zaylo.Vertical.TScrollbar", background=[("active", MUTED)],
                  lightcolor=[("active", MUTED)], darkcolor=[("active", MUTED)])

    def label(self, parent, text, size=10, color=None, bold=False, bg=None):
        return tk.Label(parent, text=text, bg=bg or BG, fg=color or TEXT,
                        font=self.font(size, "bold" if bold else "normal"))

    def error_label(self, parent):
        """A message label that stays hidden (and takes no space) until it has text."""
        return tk.Label(parent, text="", bg=CARD, fg=DANGER, font=self.font(9),
                        wraplength=px(340), justify="left")

    def set_error(self, label, text, color=None, before=None):
        label.config(text=text, fg=color or DANGER)
        if text:
            options = {"anchor": "w", "pady": (0, px(8))}
            if before is not None:
                options["before"] = before
            label.pack(**options)
        else:
            label.pack_forget()

    def card(self, parent, pady=0):
        """A rounded white card. Returns the frame to put widgets in."""
        card = RoundCard(parent, CARD, LINE, radius=18, padx=20, pady=16)
        card.pack(fill="x", pady=pady)
        return card.body

    def toggle_peek(self, entry):
        """Show or hide what was typed in a PIN box."""
        entry.config(show="" if entry.cget("show") else "•")

    def field(self, parent, caption, show="", digits=None, pack=True):
        """A caption with a rounded entry box under it (PIN boxes get an eye button)."""
        row = tk.Frame(parent, bg=CARD)
        self.label(row, caption, 9, MUTED, bg=CARD).pack(anchor="w")
        line = tk.Frame(row, bg=CARD)
        line.pack(fill="x", pady=(px(5), 0))

        def make_entry(box):
            return tk.Entry(box, font=self.font(11), relief="flat", bd=0, bg=FIELD, fg=TEXT,
                            insertbackground=TEXT, highlightthickness=0, show=show)

        box = RoundField(line, make_entry, FIELD, LINE, PRIMARY)
        entry = box.widget
        if digits:
            check = self.root.register(
                lambda value, n=digits: value == "" or (value.isdigit() and len(value) <= n))
            entry.config(validate="key", validatecommand=(check, "%P"))
        if show:
            eye = self.button(line, "👁", lambda: self.toggle_peek(entry), "light",
                              compact=True)
            eye.pack(side="right", fill="y", padx=(px(8), 0))
        box.pack(side="left", fill="x", expand=True)
        if pack:
            row.pack(fill="x", pady=(0, px(10)))
        return row, entry

    def dropdown(self, parent, values):
        """A rounded drop-down list. Returns (box to pack, the combobox)."""
        def make_combo(box):
            return ttk.Combobox(box, state="readonly", font=self.font(10), values=values,
                                style="Zaylo.TCombobox")
        box = RoundField(parent, make_combo, FIELD, LINE, PRIMARY)
        return box, box.widget

    def button(self, parent, text, command, kind="primary", compact=False):
        styles = {
            "primary": (PRIMARY, PRIMARY_HOVER, ON_PRIMARY, None),
            "light": (SOFT, SOFT_HOVER, SOFT_TEXT, None),
            "outline": (CARD, SOFT, SOFT_TEXT, PRIMARY),
            "ghost": (BG, SOFT, SOFT_TEXT, None),
            "chip": (CHIP, CHIP_HOVER, "#FFFFFF", None),
        }
        fill, hover, fg, outline = styles[kind]

        def run():
            self.play("tap")
            command()

        return RoundButton(parent, text, run, fill, hover, fg,
                           self.font(9 if compact else 10, "bold"), outline=outline,
                           padx=11 if compact else 18, pady=5 if compact else 10,
                           radius=10 if compact else 12)

    def fit_cards(self, widget):
        """Make every rounded card the size of its contents."""
        for child in widget.winfo_children():
            if isinstance(child, RoundCard):
                child.fit()
            self.fit_cards(child)

    def clear(self):
        for widget in self.container.winfo_children():
            widget.destroy()

    def center(self):
        self.root.geometry("")
        self.root.update_idletasks()
        self.fit_cards(self.root)
        self.root.update_idletasks()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - width) // 2
        y = max((self.root.winfo_screenheight() - height - px(80)) // 2, 0)
        self.root.geometry(f"+{x}+{y}")

    # ----- dark mode -----

    def theme_button(self, parent):
        text = "☾  Dark" if self.theme == "light" else "☀  Light"
        return self.button(parent, text, self.toggle_theme, "ghost", compact=True)

    def toggle_theme(self):
        values = select = None
        if self.screen == "register":
            values = self.snapshot_register()
        elif self.screen == "login" and self.picker.current() >= 0:
            select = self.phones[self.picker.current()]

        self.theme = "dark" if self.theme == "light" else "light"
        apply_theme(self.theme)
        self.root.configure(bg=BG)
        self.container.configure(bg=BG)
        self.spacer.configure(bg=BG)
        self.setup_style()
        for child in self.root.winfo_children():     # close the statement window
            if isinstance(child, tk.Toplevel):
                child.destroy()

        if self.screen == "dashboard":
            self.show_dashboard()
        elif self.screen == "register":
            self.show_register()
            self.restore_register(values)
        else:
            self.show_login(select=select)

    # ----- auto logout -----

    def touch(self, event=None):
        """Called on any mouse or key activity: restart the inactivity timer."""
        if self.idle_job:
            self.root.after_cancel(self.idle_job)
            self.idle_job = None
        if self.current:
            self.idle_job = self.root.after(IDLE_SECONDS * 1000, self.auto_logout)

    def auto_logout(self):
        self.idle_job = None
        if not self.current:
            return
        for child in self.root.winfo_children():     # close any pop-ups
            if isinstance(child, tk.Toplevel):
                child.destroy()
        minutes = IDLE_SECONDS // 60
        self.show_login(notice=f"You were logged out after {minutes} minutes of inactivity.")

    # ----- pop-up windows -----

    def popup(self, title):
        """Make a pop-up with a heading and a white card. Returns (dialog, page, card)."""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.iconphoto(False, self.icon)
        tk.Frame(dialog, width=px(400), height=1, bg=BG).pack()      # minimum width
        page = tk.Frame(dialog, bg=BG, padx=px(26), pady=px(22))
        page.pack(fill="both", expand=True)
        self.label(page, title, 15, TEXT, True).pack(anchor="w", pady=(0, px(14)))
        card = self.card(page)
        return dialog, page, card

    def open_popup(self, dialog):
        """Centre the pop-up over the main window and wait until it is closed."""
        dialog.update_idletasks()
        self.fit_cards(dialog)
        dialog.update_idletasks()
        width = max(dialog.winfo_reqwidth(), px(400))
        height = dialog.winfo_reqheight()
        x = self.root.winfo_x() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - height) // 3
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            dialog.wait_visibility()
            dialog.grab_set()
        except tk.TclError:
            return
        dialog.wait_window()

    def popup_buttons(self, page, dialog, confirm_text, on_confirm):
        bar = tk.Frame(page, bg=BG)
        bar.pack(fill="x", pady=(px(16), 0))
        self.button(bar, confirm_text, on_confirm).pack(side="right")
        self.button(bar, "Cancel", dialog.destroy, "light").pack(side="right", padx=(0, px(8)))

    # ----- PIN checking -----

    def record_wrong_pin(self, account):
        """Count a wrong PIN. Returns tries left (0 means the account is now locked)."""
        count = self.attempts.get(account.phone, 0) + 1
        self.attempts[account.phone] = count
        if count >= MAX_PIN_TRIES:
            self.attempts[account.phone] = 0
            self.locked[account.phone] = datetime.now() + timedelta(seconds=LOCK_SECONDS)
            return 0
        return MAX_PIN_TRIES - count

    def lock_out(self, account):
        self.show_login(select=account.phone, error=True,
                        notice=f"Too many wrong PINs. Locked for {LOCK_SECONDS} seconds.")

    def confirm_with_pin(self, title, details):
        """Pop-up with a summary and a PIN box. True only if the right PIN was entered."""
        account = self.current
        result = {"ok": False}
        dialog, page, card = self.popup(title)

        for caption, value in details:
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x", pady=px(3))
            self.label(row, caption, 10, MUTED, bg=CARD).pack(side="left")
            self.label(row, value, 10, TEXT, True, bg=CARD).pack(side="right")
        tk.Frame(card, height=px(1), bg=LINE).pack(fill="x", pady=px(12))

        _, pin_entry = self.field(card, "Enter your PIN to confirm", show="•", digits=4)
        error = self.error_label(card)

        def submit(event=None):
            pin = pin_entry.get()
            if len(pin) != 4:
                self.set_error(error, "Enter your 4-digit PIN.")
                self.play("error")
                return
            if account.verify_pin(pin):
                self.attempts[account.phone] = 0
                result["ok"] = True
                dialog.destroy()
                return
            left = self.record_wrong_pin(account)
            self.play("error")
            pin_entry.delete(0, "end")
            if left == 0:
                dialog.destroy()
                self.lock_out(account)
            else:
                self.set_error(error, f"Wrong PIN. {left} tries left.")

        pin_entry.bind("<Return>", submit)
        pin_entry.focus_set()
        self.popup_buttons(page, dialog, "Confirm", submit)
        self.open_popup(dialog)

        if self.current is None:         # locked out or logged out meanwhile
            raise SessionEndedError()
        return result["ok"]

    def show_change_pin(self):
        account = self.current
        result = {"done": False}
        dialog, page, card = self.popup("Change PIN")
        _, old_entry = self.field(card, "Current PIN", show="•", digits=4)
        _, new_entry = self.field(card, "New PIN", show="•", digits=4)
        _, again_entry = self.field(card, "Confirm new PIN", show="•", digits=4)
        error = self.error_label(card)

        def fail(message):
            self.set_error(error, message)
            self.play("error")

        def submit(event=None):
            old, new, again = old_entry.get(), new_entry.get(), again_entry.get()
            if len(old) != 4:
                return fail("Enter your current 4-digit PIN.")
            if not account.verify_pin(old):
                left = self.record_wrong_pin(account)
                old_entry.delete(0, "end")
                if left == 0:
                    self.play("error")
                    dialog.destroy()
                    self.lock_out(account)
                    return
                return fail(f"Wrong PIN. {left} tries left.")
            self.attempts[account.phone] = 0
            if len(new) != 4:
                return fail("Your new PIN must be exactly 4 digits.")
            if new != again:
                return fail("The new PINs do not match.")
            if new == old:
                return fail("Choose a PIN different from your current one.")
            account.set_pin(new)
            save_accounts(self.accounts)
            result["done"] = True
            dialog.destroy()

        again_entry.bind("<Return>", submit)
        old_entry.focus_set()
        self.popup_buttons(page, dialog, "Change PIN", submit)
        self.open_popup(dialog)

        if self.current is None:
            return
        if result["done"]:
            self.play("success")
            self.show_status("Your PIN was changed.")

    # ----- screen 1: login -----

    def show_login(self, select=None, notice="", error=False):
        self.clear()
        self.current = None
        self.screen = "login"
        self.touch()
        page = tk.Frame(self.container, bg=BG, padx=px(34), pady=px(8))
        page.pack(fill="both", expand=True)

        top = tk.Frame(page, bg=BG)
        top.pack(fill="x")
        self.theme_button(top).pack(side="right")
        tk.Label(page, image=self.logo, bg=BG).pack(pady=(0, px(8)))
        self.label(page, "Zaylo Wallet", 22, TEXT, True).pack()
        self.label(page, "Simple, secure mobile money", 10, MUTED).pack(pady=(px(2), px(22)))

        card = self.card(page)
        self.label(card, "Account", 9, MUTED, bg=CARD).pack(anchor="w")
        self.phones = list(self.accounts)
        box, self.picker = self.dropdown(
            card, [f"{self.accounts[p].display_name()}  ·  {p}" for p in self.phones])
        box.pack(fill="x", pady=(px(5), px(12)))
        self.picker.current(self.phones.index(select) if select in self.phones else 0)

        _, self.pin_entry = self.field(card, "PIN", show="•", digits=4)
        self.pin_entry.bind("<Return>", lambda e: self.attempt_login())
        self.pin_entry.focus_set()

        self.login_msg = self.error_label(card)
        self.login_button = self.button(card, "Log in", self.attempt_login)
        self.login_button.pack(fill="x", pady=(px(4), 0))
        self.login_message(notice, error)

        footer = tk.Frame(page, bg=BG)
        footer.pack(pady=(px(20), px(8)))
        self.label(footer, "New to Zaylo?", 10, MUTED).pack(side="left")
        self.button(footer, "Create an account", self.show_register, "ghost",
                    compact=True).pack(side="left", padx=(px(6), 0))
        self.center()

    def login_message(self, text, error=True):
        self.set_error(self.login_msg, text, DANGER if error else MUTED,
                       before=self.login_button)

    def attempt_login(self):
        index = self.picker.current()
        if index < 0:
            self.login_message("Please choose your account first.")
            return
        account = self.accounts[self.phones[index]]
        now = datetime.now()

        until = self.locked.get(account.phone)
        if until and now < until:
            seconds = int((until - now).total_seconds()) + 1
            self.pin_entry.delete(0, "end")
            self.play("error")
            self.login_message(f"Too many wrong PINs. Try again in {seconds} seconds.")
            return

        pin = self.pin_entry.get()
        if len(pin) != 4:
            self.play("error")
            self.login_message("Enter your 4-digit PIN.")
            return

        if account.verify_pin(pin):
            self.attempts[account.phone] = 0
            self.locked.pop(account.phone, None)
            self.balance_hidden = True
            self.current = account
            self.play("success")
            self.show_dashboard()
            return

        left = self.record_wrong_pin(account)
        self.pin_entry.delete(0, "end")
        self.play("error")
        if left == 0:
            self.login_message(f"Too many wrong PINs. Locked for {LOCK_SECONDS} seconds.")
        else:
            self.login_message(f"Incorrect PIN. {left} tries left.")

    # ----- screen 2: register -----

    def show_register(self):
        self.clear()
        self.screen = "register"
        page = tk.Frame(self.container, bg=BG, padx=px(34), pady=px(8))
        page.pack(fill="both", expand=True)

        top = tk.Frame(page, bg=BG)
        top.pack(fill="x")
        self.button(top, "←  Back", self.show_login, "ghost", compact=True).pack(side="left")
        self.theme_button(top).pack(side="right")
        self.label(page, "Create your account", 19, TEXT, True).pack(
            anchor="w", pady=(px(10), px(12)))

        card = self.card(page)
        self.label(card, "Account type", 9, MUTED, bg=CARD).pack(anchor="w")
        box, self.type_picker = self.dropdown(card, ["Personal", "Merchant", "Savings"])
        box.pack(fill="x", pady=(px(5), px(12)))
        self.type_picker.current(0)
        self.type_picker.bind("<<ComboboxSelected>>", self.toggle_business)

        _, self.reg_name = self.field(card, "Full name")
        self.phone_row, self.reg_phone = self.field(
            card, "Phone number (e.g. 0241234567)", digits=10)
        self.business_row, self.reg_business = self.field(
            card, "Business name", pack=False)

        pins = tk.Frame(card, bg=CARD)
        pins.pack(fill="x")
        row, self.reg_pin = self.field(pins, "Create PIN", show="•", digits=4, pack=False)
        row.pack(side="left", fill="x", expand=True, padx=(0, px(6)))
        row, self.reg_confirm = self.field(pins, "Confirm PIN", show="•", digits=4, pack=False)
        row.pack(side="left", fill="x", expand=True, padx=(px(6), 0))

        self.reg_error = self.error_label(card)
        self.reg_button = self.button(card, "Create account", self.on_register)
        self.reg_button.pack(fill="x", pady=(px(4), 0))
        self.center()

    def toggle_business(self, event=None):
        if self.type_picker.get() == "Merchant":
            self.business_row.pack(fill="x", pady=(0, px(12)), after=self.phone_row)
        else:
            self.business_row.pack_forget()
        self.root.after_idle(self.center)

    def snapshot_register(self):
        return {"type": self.type_picker.get(), "name": self.reg_name.get(),
                "phone": self.reg_phone.get(), "business": self.reg_business.get(),
                "pin": self.reg_pin.get(), "confirm": self.reg_confirm.get()}

    def restore_register(self, values):
        self.type_picker.set(values["type"])
        self.toggle_business()
        for entry, key in ((self.reg_name, "name"), (self.reg_phone, "phone"),
                           (self.reg_business, "business"), (self.reg_pin, "pin"),
                           (self.reg_confirm, "confirm")):
            entry.insert(0, values[key])

    def build_account(self):
        """Check every field and return a new account, or raise ValueError."""
        kind = self.type_picker.get()
        name = " ".join(self.reg_name.get().split())
        phone = self.reg_phone.get().strip()
        pin = self.reg_pin.get()
        confirm = self.reg_confirm.get()

        words = name.split()
        if len(words) < 2 or not all(re.fullmatch(r"[A-Za-z][A-Za-z'.\-]*", w) for w in words):
            raise ValueError("Enter your full name (first and last name, letters only).")
        if len(phone) != 10 or phone[:3] not in GH_PREFIXES:
            raise ValueError("Enter a valid 10-digit Ghana number, e.g. 0241234567.")
        if phone in self.accounts:
            raise ValueError("That phone number already has an account.")

        business = ""
        if kind == "Merchant":
            business = " ".join(self.reg_business.get().split())
            if len(business) < 2:
                raise ValueError("Enter your business name.")

        if len(pin) != 4 or not pin.isdigit():
            raise ValueError("Your PIN must be exactly 4 digits.")
        if pin != confirm:
            raise ValueError("The two PINs do not match.")

        return create_account(kind, name, phone, pin, business)

    def on_register(self):
        try:
            account = self.build_account()
        except ValueError as error:
            self.play("error")
            self.set_error(self.reg_error, str(error), before=self.reg_button)
            return
        self.accounts[account.phone] = account
        save_accounts(self.accounts)
        self.play("success")
        messagebox.showinfo("Welcome to Zaylo", "Your account is ready. Log in with your PIN.")
        self.show_login(select=account.phone)

    # ----- screen 3: dashboard -----

    def greeting(self):
        hour = datetime.now().hour
        return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"

    def show_dashboard(self):
        self.clear()
        self.screen = "dashboard"
        account = self.current
        page = tk.Frame(self.container, bg=BG, padx=px(30), pady=px(12))
        page.pack(fill="both", expand=True)

        # header
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x")
        initials = "".join(word[0] for word in account.name.split()[:2]).upper()
        Avatar(header, initials, 44, PRIMARY, ON_PRIMARY, self.font(12, "bold")).pack(side="left")
        greeting = tk.Frame(header, bg=BG)
        greeting.pack(side="left", padx=(px(12), 0))
        self.label(greeting, f"{self.greeting()},", 9, MUTED).pack(anchor="w")
        self.label(greeting, account.first_name(), 15, TEXT, True).pack(anchor="w")
        self.button(header, "Log out", self.show_login, "ghost", compact=True).pack(side="right")
        self.theme_button(header).pack(side="right", padx=(0, px(4)))

        # balance card
        hero = RoundCard(page, HERO, None, radius=24, padx=24, pady=16)
        hero.pack(fill="x", pady=(px(14), px(12)))
        body = hero.body
        top = tk.Frame(body, bg=HERO)
        top.pack(fill="x")
        self.label(top, "Available balance", 10, HERO_MUTED, bg=HERO).pack(side="left")
        self.eye_button = self.button(top, "Show", self.toggle_balance, "chip", compact=True)
        self.eye_button.pack(side="right")
        self.balance_label = self.label(body, "", 30, "#FFFFFF", True, bg=HERO)
        self.balance_label.pack(anchor="w", pady=(px(4), px(10)))
        bottom = tk.Frame(body, bg=HERO)
        bottom.pack(fill="x")
        self.label(bottom, f"{account.display_name()}  ·  {account.phone}", 9,
                   HERO_MUTED, bg=HERO).pack(side="left")
        Pill(bottom, account.account_type(), CHIP, "#FFFFFF", self.font(8, "bold")).pack(
            side="right")

        # daily limit
        limit = tk.Frame(page, bg=BG)
        limit.pack(fill="x", pady=(0, px(12)))
        limit_row = tk.Frame(limit, bg=BG)
        limit_row.pack(fill="x")
        self.label(limit_row, f"Daily limit  ·  GH₵{account.daily_limit:,.0f}", 9, MUTED).pack(
            side="left")
        self.limit_label = self.label(limit_row, "", 9, TEXT, True)
        self.limit_label.pack(side="right")
        self.limit_bar = RoundBar(limit, LINE, PRIMARY, DANGER)
        self.limit_bar.pack(fill="x", pady=(px(8), 0))

        # actions
        actions = self.card(page)
        _, self.amount_entry = self.field(actions, "Amount (GH₵)")
        self.phone_entry = None
        if account.can_send:
            _, self.phone_entry = self.field(actions, "Send to (phone number)", digits=10)

        choices = [("Deposit", self.on_deposit, "light"),
                   ("Withdraw", self.on_withdraw, "light")]
        if account.can_send:
            choices.append(("Send", self.on_send, "primary"))
        buttons = tk.Frame(actions, bg=CARD)
        buttons.pack(fill="x", pady=(px(2), 0))
        self.button_row(buttons, choices)

        self.status = tk.Label(actions, text="", bg=CARD, fg=SUCCESS, font=self.font(9),
                               wraplength=px(360), justify="left")

        # extras
        extras = tk.Frame(page, bg=BG)
        extras.pack(fill="x", pady=(px(12), 0))
        self.button_row(extras, [("Mini statement", self.show_statement, "light"),
                                 ("Change PIN", self.show_change_pin, "light")])
        self.label(page, account.rule_text(), 9, MUTED).pack(pady=(px(10), px(4)))

        self.show_numbers()
        self.center()
        self.touch()

    def button_row(self, parent, choices):
        """Equal-width buttons side by side with an even gap."""
        half = px(4)
        last = len(choices) - 1
        for column, (text, command, kind) in enumerate(choices):
            parent.columnconfigure(column, weight=1, uniform="row")
            self.button(parent, text, command, kind).grid(
                row=0, column=column, sticky="ew",
                padx=(0 if column == 0 else half, 0 if column == last else half))

    def money(self, value):
        return "GH₵ ••••••" if self.balance_hidden else f"GH₵ {value:,.2f}"

    def toggle_balance(self):
        self.balance_hidden = not self.balance_hidden
        self.show_numbers()

    def show_numbers(self):
        """Update every number on the dashboard."""
        account = self.current
        self.balance_label.config(text=self.money(account.balance))
        self.eye_button.config(text="Show" if self.balance_hidden else "Hide")
        self.limit_label.config(text=f"GH₵{account.remaining_today():,.2f} left today")
        self.limit_bar.set(account.spent_today(), account.daily_limit)

    def refresh(self):
        """Update the screen, clear the boxes and save."""
        self.show_numbers()
        self.amount_entry.delete(0, "end")
        if self.phone_entry:
            self.phone_entry.delete(0, "end")
        save_accounts(self.accounts)

    def show_status(self, text, error=False):
        self.status.config(text=text, fg=DANGER if error else SUCCESS)
        self.status.pack(anchor="w", pady=(px(10), 0))

    def read_amount(self):
        """Read the amount box as a float, or raise ValueError."""
        text = self.amount_entry.get().strip()
        try:
            return float(text)
        except ValueError:
            raise ValueError(f"'{text}' is not a valid amount")

    def run_safely(self, action):
        """Run an action. Show its message, or the error, under the buttons."""
        try:
            message = action()
        except SessionEndedError:
            return
        except (InsufficientFundsError, DailyLimitError, ValueError) as error:
            self.play("error")
            self.show_status(str(error), error=True)
        else:
            if message is None:          # the user cancelled
                return
            self.play("success")
            self.refresh()
            self.show_status(message)

    # ----- money actions -----

    def on_deposit(self):
        def action():
            amount = self.read_amount()
            self.current.deposit(amount)
            return f"Deposited GH₵{amount:,.2f}."
        self.run_safely(action)

    def on_withdraw(self):
        def action():
            amount = self.read_amount()
            fee, total = self.current.check_withdrawal(amount)
            details = [("Withdraw", f"GH₵{amount:,.2f}"),
                       ("Fee", f"GH₵{fee:,.2f}"),
                       ("Total", f"GH₵{total:,.2f}")]
            if not self.confirm_with_pin("Confirm withdrawal", details):
                return None
            self.current.withdraw(amount)
            note = f" (fee GH₵{fee:,.2f})" if fee else ""
            return f"Withdrew GH₵{amount:,.2f}{note}."
        self.run_safely(action)

    def on_send(self):
        def action():
            phone = self.phone_entry.get().strip()
            if phone not in self.accounts:
                raise ValueError(f"No Zaylo account with number {phone or '(empty)'}.")
            receiver = self.accounts[phone]
            if receiver is self.current:
                raise ValueError("You cannot send money to yourself")
            amount = self.read_amount()
            fee, total = self.current.check_withdrawal(amount)
            details = [("To", f"{receiver.display_name()}  ·  {phone}"),
                       ("Amount", f"GH₵{amount:,.2f}"),
                       ("Fee", f"GH₵{fee:,.2f}"),
                       ("Total", f"GH₵{total:,.2f}")]
            if not self.confirm_with_pin("Confirm transfer", details):
                return None
            self.current.transfer_to(receiver, amount)
            note = f" (fee GH₵{fee:,.2f})" if fee else ""
            return f"Sent GH₵{amount:,.2f} to {receiver.display_name()}{note}."
        self.run_safely(action)

    # ----- mini statement -----

    def show_statement(self):
        account = self.current
        win = tk.Toplevel(self.root)
        win.title(f"Mini Statement - {account.display_name()}")
        win.configure(bg=BG)
        win.iconphoto(False, self.icon)
        win.transient(self.root)

        page = tk.Frame(win, bg=BG, padx=px(26), pady=px(22))
        page.pack(fill="both", expand=True)
        self.label(page, "Mini statement", 17, TEXT, True).pack(anchor="w")
        printed = datetime.now().strftime("%d %b %Y, %H:%M")
        self.label(page, f"{account.display_name()}  ·  {account.phone}  ·  printed {printed}",
                   9, MUTED).pack(anchor="w", pady=(px(2), px(14)))

        money_in = sum(t.amount for t in account.history if t.kind in ("Deposit", "Received"))
        money_out = sum(t.amount for t in account.history if t.kind in LIMIT_KINDS)
        fees = sum(t.fee for t in account.history)
        summary = tk.Frame(page, bg=BG)
        summary.pack(fill="x", pady=(0, px(14)))
        gap = px(5)
        tiles = (("Money in", money_in, SUCCESS), ("Money out", money_out, DANGER),
                 ("Fees paid", fees, TEXT))
        for column, (caption, value, color) in enumerate(tiles):
            summary.columnconfigure(column, weight=1, uniform="tiles")
            tile = RoundCard(summary, CARD, LINE, radius=14, padx=14, pady=10)
            tile.grid(row=0, column=column, sticky="ew",
                      padx=(0 if column == 0 else gap, 0 if column == 2 else gap))
            self.label(tile.body, caption, 9, MUTED, bg=CARD).pack(anchor="w")
            self.label(tile.body, f"GH₵{value:,.2f}", 12, color, True, bg=CARD).pack(anchor="w")

        toolbar = tk.Frame(page, bg=BG)
        toolbar.pack(fill="x", pady=(0, px(12)))
        filter_bar = tk.Frame(toolbar, bg=BG)
        filter_bar.pack(side="left")
        note = self.label(toolbar, "", 9, SUCCESS)
        self.button(toolbar, "Export", lambda: self.export_statement(win, account, note),
                    "outline", compact=True).pack(side="right")
        note.pack(side="right", padx=(0, px(10)))

        table_card = RoundCard(page, CARD, LINE, radius=16, padx=8, pady=8)
        table_card.pack(fill="both", expand=True)
        table_frame = table_card.body
        columns = ("date", "type", "amount", "fee", "balance", "note")
        table = ttk.Treeview(table_frame, columns=columns, show="headings", height=9)
        for col, width in zip(columns, (150, 100, 95, 60, 100, 170)):
            table.heading(col, text=col.title())
            table.column(col, width=px(width), anchor="center")
        table.tag_configure("in", foreground=SUCCESS)
        table.tag_configure("out", foreground=DANGER)
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=table.yview,
                                  style="Zaylo.Vertical.TScrollbar")

        def update_scrollbar(first, last):
            """Only show the scrollbar when there are more rows than fit."""
            scrollbar.set(first, last)
            if float(first) <= 0.0 and float(last) >= 1.0:
                scrollbar.pack_forget()
            else:
                scrollbar.pack(side="right", fill="y", padx=(px(4), 0))

        table.configure(yscrollcommand=update_scrollbar)
        table.pack(side="left", fill="both", expand=True)

        empty = self.label(page, "No transactions to show.", 10, MUTED)
        close = self.button(page, "Close", win.destroy, "light")
        close.pack(anchor="e", pady=(px(14), 0))
        state = {"filter": "All"}

        def choose(name):
            state["filter"] = name
            render()

        def render():
            for widget in filter_bar.winfo_children():
                widget.destroy()
            for name in ("All", "In", "Out"):
                kind = "primary" if state["filter"] == name else "light"
                self.button(filter_bar, name, lambda n=name: choose(n), kind,
                            compact=True).pack(side="left", padx=(0, px(6)))
            table.delete(*table.get_children())
            shown = 0
            for t in reversed(account.history):
                if state["filter"] == "In" and t.kind not in IN_KINDS:
                    continue
                if state["filter"] == "Out" and t.kind not in OUT_KINDS:
                    continue
                incoming = t.kind in IN_KINDS
                sign = "+" if incoming else "-"
                table.insert("", "end", tags=("in" if incoming else "out",), values=(
                    pretty_time(t.time), t.kind, f"{sign}{t.amount:,.2f}",
                    f"{t.fee:.2f}", f"{t.balance_after:,.2f}", t.note))
                shown += 1
            if shown:
                empty.pack_forget()
            else:
                empty.pack(before=close, pady=(px(10), 0))

        render()
        win.update_idletasks()
        self.fit_cards(win)

    def export_statement(self, win, account, note):
        """Save the full history as a CSV (opens in Excel) or text file."""
        path = filedialog.asksaveasfilename(
            parent=win, title="Export statement", defaultextension=".csv",
            initialfile=f"zaylo_statement_{account.phone}",
            filetypes=[("CSV file (Excel)", "*.csv"), ("Text file", "*.txt")])
        if not path:
            return
        try:
            if path.lower().endswith(".txt"):
                lines = [f"Zaylo Wallet statement - {account.display_name()} ({account.phone})",
                         f"Printed {datetime.now():%d %b %Y, %H:%M}", ""]
                lines += [str(t) + (f"  {t.note}" if t.note else "") for t in account.history]
                with open(path, "w", encoding="utf-8") as file:
                    file.write("\n".join(lines) + "\n")
            else:
                with open(path, "w", newline="", encoding="utf-8-sig") as file:
                    writer = csv.writer(file)
                    writer.writerow(["Date", "Type", "Amount", "Fee", "Balance after", "Note"])
                    for t in account.history:
                        writer.writerow([pretty_time(t.time), t.kind, f"{t.amount:.2f}",
                                         f"{t.fee:.2f}", f"{t.balance_after:.2f}", t.note])
        except OSError as error:
            self.play("error")
            note.config(text=f"Could not save the file: {error}", fg=DANGER)
            return
        self.play("success")
        note.config(text=f"Saved to {os.path.basename(path)}", fg=SUCCESS)


# ---------------- Part 8: Start the app ----------------

def main():
    enable_sharp_text()
    root = tk.Tk()
    ZayloApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()