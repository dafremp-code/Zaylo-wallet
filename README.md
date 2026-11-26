# Zaylo Wallet

A desktop mobile-money wallet built with **Python** and **Tkinter**. It supports Personal, Merchant and Savings accounts, PIN security, daily limits, a filterable mini statement, and a light/dark theme, all drawn with custom anti-aliased widgets and no third-party dependencies.

![Python](https://img.shields.io/badge/python-3.8%2B-blue)
![GUI](https://img.shields.io/badge/GUI-Tkinter-teal)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)

> **Disclaimer:** This is an educational project. It simulates mobile money and is not real financial software. Do not use it to handle real money or real credentials.

## Screenshots

| Login | Dashboard | Mini statement (dark) |
|:---:|:---:|:---:|
| ![Login](screenshots/login.png) | ![Dashboard](screenshots/dashboard.png) | ![Statement](screenshots/statement-dark.png) |

## Features

### Accounts

| Type | Daily limit | Fees | Rules |
|---|---|---|---|
| **Personal** | GH₵5,000 | None | Can deposit, withdraw and send |
| **Merchant** | GH₵50,000 | 1% on money going out | Uses a business name as its display name |
| **Savings** | GH₵5,000 | None | Must keep GH₵10 minimum; cannot send money |

### Security

- PINs are hashed with **PBKDF2-HMAC-SHA256** (100,000 iterations, random salt) and compared in constant time. Plain PINs are never stored.
- **3 wrong PIN attempts lock the account for 30 seconds.**
- **Auto logout** after 2 minutes of inactivity.
- Withdrawals and transfers require PIN confirmation, with a summary of the amount, fee and total.
- Balance is hidden by default, with a Show/Hide toggle.

### Wallet

- Deposit, withdraw and send money between accounts using a phone number.
- Daily limit tracker with a progress bar that turns red as the limit gets close.
- Mini statement with **All / In / Out** filters, a money in/out/fees summary, and **export to CSV (Excel) or TXT**.
- Registration with validation, including a full-name check and Ghana mobile prefix checks.
- Change PIN.
- Data is saved to a local JSON file.

### Interface

- Light and dark themes, switchable at any time.
- High-DPI scaling for sharp text on modern screens.
- Custom rounded buttons, cards, fields, pills and progress bars drawn on canvases with anti-aliased PNG corners generated at run time, plus a procedurally generated app icon.
- Sound feedback for taps, errors and success (Windows).

## Getting started

### Requirements

- Python **3.8 or newer**
- Tkinter (included with the standard Python installers for Windows and macOS)
  - On Debian/Ubuntu: `sudo apt install python3-tk`

No `pip install` is needed.

### Run

```bash
git clone https://github.com/dafremp-code/zaylo-wallet.git
cd zaylo-wallet
python zaylo_wallet.py
```

On first launch the app creates `zaylo_data.json` with demo accounts.

### Demo accounts

| Name | Type | Phone | PIN |
|---|---|---|---|
| Ama Mensah | Personal | 0241112222 | 1234 |
| Kofi Boateng | Personal | 0553334444 | 5678 |
| Akosua Darko | Merchant | 0205556666 | 4321 |
| Yaw Owusu | Savings | 0271234567 | 1111 |

These are fake credentials for demonstration. Delete `zaylo_data.json` at any time to reset the app to this state.

## Project structure

```
zaylo-wallet/
├── zaylo_wallet.py          # the whole app
├── screenshots/             # images used in this README
├── README.md
└── .gitignore
```

## How it's built

The code is organised into clear sections inside `zaylo_wallet.py`:

| Part | What it contains |
|---|---|
| 1. Custom exceptions | `InsufficientFundsError`, `DailyLimitError`, `SessionEndedError` |
| 2. PIN and time helpers | `hash_pin`, `check_pin`, `pretty_time` |
| 3. Model classes | `Transaction`, `Account`, `MerchantAccount`, `SavingsAccount` |
| 4. Saving and loading | JSON persistence, with demo data on first run |
| 5. Graphics | PNG encoder, anti-aliased corner rendering, logo generation |
| 6. Widgets | `RoundButton`, `RoundCard`, `RoundField`, `RoundBar`, `Pill`, `Avatar` |
| 7. The app | `ZayloApp`: login, register and dashboard screens, pop-ups, theming, idle timer |

### Concepts demonstrated

- **Object-oriented design:** inheritance and polymorphism. `MerchantAccount` and `SavingsAccount` override `fee_for`, `min_balance`, `can_send` and `transfer_to` from `Account`, so the rest of the code never needs to check account types.
- **Custom exceptions** for clear, user-friendly error handling.
- **Secure credential storage** with salted, key-stretched hashes.
- **File I/O:** JSON persistence and CSV/TXT export.
- **Event-driven GUI programming** with Tkinter, custom canvas widgets, and a runtime theme system.
- **Threading:** sound effects play on a background thread so the UI never freezes.

## Known limitations

- Sound effects use `winsound`, so they play on **Windows only**. Other systems fall back to the system bell.
- Data is stored in a plain local JSON file. PINs are hashed, but balances and history are not encrypted.
- Single-machine, single-user simulation with no network or real payment integration.
- Deposits are instant and unrestricted, since there is no real funding source.

## Possible improvements

- Split the code into modules (`models.py`, `storage.py`, `widgets.py`, `app.py`)
- Cross-platform sound support
- Transaction search and date-range filtering

## Author

**Darren Yaw Boateng Frempong**
[GitHub](https://github.com/dafremp-code) · [LinkedIn](https://www.linkedin.com/in/darren-frempong-0b1942397/)
