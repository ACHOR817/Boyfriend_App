# HeroPet — Mutual Two-Way Windows & macOS Desktop Pet (Deku ↔ Bakugo)

**HeroPet** is a lightweight, frameless **Windows & macOS** desktop pet built with **PyQt6** and **Firebase Realtime Database** for couples or friends (one partner can run Windows and the other can run Mac!).

- Pick **I AM DEKU** (Emerald Green) → **Chibi Bakugo** lives on your desktop (listening to `/signals/to_deku` and sending to `/signals/to_bakugo`).
- Pick **I AM BAKUGO** (Fiery Orange) → **Chibi Deku** lives on your desktop (listening to `/signals/to_bakugo` and sending to `/signals/to_deku`).

---

## Features

- **Smooth PyQt6 Animation Engine (`pet_window.py`)**
  - Transparent, frameless, always-on-top window rendering `130x130px` GIFs via `QMovie` with `SmoothTransformation` and HiDPI / Retina support.
  - Procedural micro-animations: gentle sine-wave idle breathing/bobbing, squash-and-stretch spring bounce on click/poke, and `±4px` energetic shake during `angry` and `trolling`.
  - Supports all **9 states** for both characters: `idle`, `happy`, `angry`, `sleepy`, `sad`, `jealous`, `eating`, `gaming`, and `trolling`.
- **Hover-Only Glassmorphic Menu (`hover_menu.py`)**
  - Hidden until mouse hover over the pet; displays all 8 active state triggers, **Window Perch Mode** (snaps onto the top edge of the active foreground window on both Windows and macOS), **Hijack Cursor** (3.5s playful cursor nudge), **Drop Stickers** (floating hearts for Deku / explosion sparks for Bakugo), **Send Note** (8s floating comic speech bubble), and **Swap Role**.
- **Two-Way Realtime Sync & Auto-Sleepy (`firebase_sync.py` & `config_manager.py`)**
  - First-launch dark-mode **"WHO ARE YOU?"** modal saves your role and Firebase Realtime Database URL to local `config.json` (git-ignored).
  - Monitors system input inactivity natively on **Windows** (`GetLastInputInfo`) and **macOS** (`CoreGraphics` / `ioreg`); after **15 minutes** idle, automatically sets your partner's pet to `sleepy` and wakes it up when you return.
  - Works immediately in **Local Preview Mode** if you leave the Firebase URL blank (or hold `Shift` while clicking any trigger to preview locally even when connected).
- **Built-in Sprite Sheet Slicer & Cleaner (`tools/sprite_processor.py`)**
  - Converts static PNGs, sprite sheets, or raw GIFs into crisp `130x130px` transparent looping GIFs (`disposal=2`, solid/checkerboard background removal, anti-aliased edge de-fringing).
  - Auto-generates cute placeholder animated GIFs for all 9 states on first launch if `assets/` is empty.
- **System Tray / macOS Menu Bar Icon (`main.py`)**
  - Click/right-click the HeroPet tray/menu bar icon for **Reset Position**, **Swap Role**, **Firebase Settings...**, and **Quit**.

---

## Project Structure

```text
Boyfriend_App/
├── main.py                  # App entry point, wiring, and QSystemTrayIcon
├── config_manager.py        # config.json persistence, OS helpers & "WHO ARE YOU?" modal
├── firebase_sync.py         # Firebase REST/SSE two-way sync & Windows/macOS idle monitor
├── pet_window.py            # Frameless QMovie renderer, procedural FX & Window Perch Mode
├── hover_menu.py            # Hover-only dark glassmorphic popup card
├── effects.py               # Floating stickers, 8s comic speech bubble & 3.5s cursor hijack
├── tools/
│   └── sprite_processor.py  # Sprite sheet slicer, background cleaner & placeholder generator
├── assets/
│   ├── deku/                # 9 transparent 130x130px GIFs (idle..trolling)
│   └── bakugo/              # 9 transparent 130x130px GIFs (idle..trolling)
├── config.example.json      # Safe template (never commit config.json!)
├── requirements.txt
└── .gitignore
```

---

## 1. Installation

### Prerequisites
- **Python 3.10+** (3.11 or 3.12 recommended)
- Git (or download the ZIP directly from GitHub: **Code → Download ZIP**)

### Windows (PowerShell)

```powershell
# 1. Clone the repository (or extract the downloaded ZIP)
git clone https://github.com/ACHOR817/Boyfriend_App.git
cd Boyfriend_App

# 2. Create and activate a virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 4. Run HeroPet!
python main.py
```

### macOS (Terminal)

```bash
# 1. Clone the repository (or extract the downloaded ZIP)
git clone https://github.com/ACHOR817/Boyfriend_App.git
cd Boyfriend_App

# 2. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# Optional (recommended on macOS for instant Window Perch Mode without Accessibility prompt):
pip install pyobjc-framework-Quartz

# 4. Run HeroPet!
python3 main.py
```

> **macOS Notes:**
> - **Window Perch Mode:** Works out of the box via AppleScript (macOS may prompt for Accessibility permission for Terminal/HeroPet under *System Settings → Privacy & Security → Accessibility*). Installing `pyobjc-framework-Quartz` enables fast native window tracking with no Accessibility prompt.
> - **Menu Bar Icon:** Look for the HeroPet (`D`/`B`) badge in your top macOS menu bar for **Reset Position**, **Swap Role**, **Firebase Settings...**, and **Quit**.

### First-Launch Setup (Windows & macOS)
1. If `assets/deku/` or `assets/bakugo/` is missing any GIFs, HeroPet automatically generates placeholder animated GIFs for all 9 states.
2. The dark-mode **"WHO ARE YOU?"** modal appears. Pick **I AM DEKU** or **I AM BAKUGO** and enter your Firebase Realtime Database URL (or leave blank to try **Local Preview Mode** right away).
3. Your personal settings are saved to `config.json` (excluded from Git by `.gitignore`).

### Optional: Firebase Realtime Database Setup

1. Create a free project in the [Firebase Console](https://console.firebase.google.com/) and enable **Realtime Database**.
2. Copy your database URL (e.g., `https://your-project-id-default-rtdb.firebaseio.com`).
3. For quick two-person testing, set Realtime Database rules for `/signals`:
   ```json
   {
     "rules": {
       "signals": {
         ".read": true,
         ".write": true
       }
     }
   }
   ```
4. Paste the URL into the first-launch modal (or copy `config.example.json` to `config.json` and edit `firebase_url`).

---

## 2. Adding Custom `.gif` Sprites

Drop your own transparent `.gif` animations into `assets/deku/` and `assets/bakugo/` using these exact filenames:

| State | Deku Path | Bakugo Path |
| :--- | :--- | :--- |
| Idle | `assets/deku/idle.gif` | `assets/bakugo/idle.gif` |
| Happy | `assets/deku/happy.gif` | `assets/bakugo/happy.gif` |
| Angry | `assets/deku/angry.gif` | `assets/bakugo/angry.gif` |
| Sleepy | `assets/deku/sleepy.gif` | `assets/bakugo/sleepy.gif` |
| Sad | `assets/deku/sad.gif` | `assets/bakugo/sad.gif` |
| Jealous | `assets/deku/jealous.gif` | `assets/bakugo/jealous.gif` |
| Eating | `assets/deku/eating.gif` | `assets/bakugo/eating.gif` |
| Gaming | `assets/deku/gaming.gif` | `assets/bakugo/gaming.gif` |
| Trolling | `assets/deku/trolling.gif` | `assets/bakugo/trolling.gif` |

### Using the Built-in Sprite Processor (`tools/sprite_processor.py`)

Clean and resize static PNGs, sprite sheets, or raw GIFs into crisp `130x130px` looping transparent GIFs (`disposal=2`):

```bash
# Slice a 4-column horizontal sprite sheet PNG at 8 FPS
python tools/sprite_processor.py raw_sprites/deku_happy.png -o assets/deku/happy.gif --cols 4 --rows 1 --fps 8

# Clean a raw GIF (removes solid/checkerboard backgrounds + prevents white halos & frame smear)
python tools/sprite_processor.py raw_sprites/bakugo_angry.gif -o assets/bakugo/angry.gif

# Convert a single static PNG into a gently bobbing 130x130 transparent GIF
python tools/sprite_processor.py raw_sprites/deku_idle.png -o assets/deku/idle.gif --animate-static

# Regenerate all 18 built-in placeholder GIFs (use --force to overwrite existing files)
python tools/sprite_processor.py --generate-placeholders --force
```

> **Tip:** Put raw source sprite sheets in a `raw_sprites/` folder—it is ignored by `.gitignore` so only clean `assets/**/*.gif` files get committed to GitHub.

---

## 3. Git Workflow for Testing New Animations Safely

Keep `main` always playable by branching whenever you add or tweak custom sprites:

```bash
# 1. Start from an up-to-date main branch
git checkout main
git pull origin main

# 2. Create a dedicated animation branch
git checkout -b anim/bakugo-custom-sprites

# 3. Process and drop your new GIFs into assets/bakugo/
python tools/sprite_processor.py raw_sprites/bakugo_angry_sheet.png -o assets/bakugo/angry.gif --cols 6 --rows 1 --fps 10

# 4. Launch HeroPet locally to inspect transparency, alignment, and procedural shake/bounce
python main.py

# 5. Verify ONLY cleaned assets are staged (config.json & raw_sprites/ stay ignored!)
git status
git add assets/
git commit -m "Add custom Bakugo angry sprite animation"

# 6. Push your branch and open a Pull Request (or merge locally into main)
git push -u origin anim/bakugo-custom-sprites
```

---

## 4. Packaging Standalone Apps with PyInstaller

### Windows (`HeroPet.exe`)
```powershell
pip install pyinstaller

pyinstaller --noconfirm --onefile --windowed --name HeroPet --add-data "assets;assets" main.py
```
Output: `dist\HeroPet.exe`

### macOS (`HeroPet.app`)
*(Note the `:` path separator instead of `;` on macOS!)*
```bash
pip install pyinstaller

pyinstaller --noconfirm --windowed --name HeroPet --add-data "assets:assets" main.py
```
Output: `dist/HeroPet.app`

> **Custom Asset Overrides Without Rebuilding:**
> - **Windows:** Drop updated `.gif` files into `assets/deku/` or `assets/bakugo/` next to `HeroPet.exe` (`config.json` is also saved beside `HeroPet.exe`).
> - **macOS:** Drop updated `.gif` files into `~/Library/Application Support/HeroPet/assets/` (`config.json` is saved in `~/Library/Application Support/HeroPet/config.json`).
