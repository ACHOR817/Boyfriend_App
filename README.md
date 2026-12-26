# HeroPet — Asset-Locked Two-Way Desktop Companion (Windows & macOS)

**HeroPet** is an always-on-top, frameless **Windows & macOS** desktop companion built with **PyQt6** and **Firebase Realtime Database**, featuring an **asset-locked reference-art pipeline** (zero procedural fallback shapes).

- **Controller (`controller`)**: Spiky ash-blonde hair in a dark orange-trimmed hoodie (displays `partner` on desktop; listens on `/signals/to_controller`, sends to `/signals/to_partner`).
- **Partner (`partner`)**: Messy dark green hair with freckles in a teal/cream knit sweater (displays `controller` on desktop; listens on `/signals/to_partner`, sends to `/signals/to_controller`).

---

## 1. Asset-Locked Character & Sprite Registry

All artwork is strictly governed by [`assets/manifest.json`](assets/manifest.json) and indexed with SHA-256 checksums in [`assets/sprite-atlas.json`](assets/sprite-atlas.json):

- **Static Sprite States (6 active + resting `idle`):**
  `idle`, `happy`, `tsundere_blush`, `sleepy`, `cheering`, `focused`, `pout`
- **Stepped 2-to-3 Frame Comic Interaction GIFs (discrete holds, NO tweening):**
  - `poke_spark` (`hold_ms`: `[350, 450, 700]`, `sfx_cue`: `spark_pop`)
  - `blush_react` (`hold_ms`: `[350, 500, 700]`, `sfx_cue`: `shy_chime`)
  - `cozy_sync` (`hold_ms`: `[400, 450, 750]`, `sfx_cue`: `warm_bell`)
  - `cheer_ping` (`hold_ms`: `[350, 450, 700]`, `sfx_cue`: `cheer_chime`)
- **Deterministic Asset Validator (`asset_registry.py`):**
  - Checks exact dimensions (`130x130px`), feet baseline anchor alignment (`baseline_anchor_y = 124 ± 6px`), alpha transparency / border cleanliness, GIF89a `disposal=2`, discrete 2–3 frame count, and SHA-256 checksums.
  - Fails loudly in strict mode (`python scripts/build_sprites.py --validate --strict` or `python main.py --validate-assets`).
  - At runtime, uses only the single designated placeholder sprite (`assets/placeholders/designated_placeholder.png`) for any missing reference asset — never generating procedural character shapes.

---

## 2. Reference-Anchored Nano Banana Prompt Builder

Generate external reference-locked frames for **Nano Banana** with `prompt_builder.py`:

```python
from prompt_builder import buildImagePrompt

prompt = buildImagePrompt("poke_spark", 0, role="partner")
print(prompt)
```

Or via CLI:
```bash
# Single discrete comic frame prompt
python prompt_builder.py poke_spark 0 --role partner

# Static expression state prompt
python prompt_builder.py --state tsundere_blush --role controller

# Export all prompts for a character as JSON
python prompt_builder.py --all --role partner --json
```

---

## 3. Sprite Sheet Slicer & Discrete Comic GIF Builder

Drop approved Nano Banana reference sheets into `assets/references/` and slice/assemble them cleanly with `scripts/build_sprites.py`:

```bash
# 1. Slice an approved 3-panel comic reference sheet into discrete frames + GIF (no tweening)
python scripts/build_sprites.py \
  --sheet assets/references/partner_poke_spark_grid.png \
  --role partner --interaction poke_spark \
  --cols 3 --rows 1 --hold-ms 350,450,700

# 2. Assemble 2 or 3 pre-sliced approved reference PNGs into a discrete comic GIF
python scripts/build_sprites.py \
  --frames f1.png f2.png f3.png \
  --role controller --interaction blush_react \
  --hold-ms 350,500,700

# 3. Slice a 6-panel static expression grid into individual baseline-aligned PNGs
python scripts/build_sprites.py \
  --sheet assets/references/controller_states_grid.png \
  --role controller --cols 3 --rows 2 \
  --states-order happy,tsundere_blush,sleepy,cheering,focused,pout

# 4. Rebuild assets/sprite-atlas.json and run strict deterministic validation
python scripts/build_sprites.py --rebuild-atlas --validate --strict
```

---

## 4. Cross-PC Command & Interaction Schema

Triggering a comic interaction sends a lightweight JSON payload over Firebase Realtime Database:

```json
{
  "type": "interaction",
  "sender": "controller",
  "target": "partner",
  "interaction_id": "poke_spark",
  "frames": [
    "assets/partner/frames/poke_spark/frame_01.png",
    "assets/partner/frames/poke_spark/frame_02.png",
    "assets/partner/frames/poke_spark/frame_03.png"
  ],
  "hold_ms": [350, 450, 700],
  "sfx_cue": "spark_pop",
  "checksum": "<sha256>",
  "timestamp": 1766759285.123
}
```

The receiving PC verifies the SHA-256 checksum against local/RAM cache (`.asset_cache/`) so repeat commands play instantaneously with exact per-frame hold durations, then automatically settles back to `idle`.

---

## 5. Running & Packaging (Windows & macOS)

### Pre-Built Downloads (No Python or Git Required)
Download the latest standalone builds from [GitHub Releases](https://github.com/ACHOR817/Boyfriend_App/releases/tag/latest):
- **Windows:** `HeroPet.exe`
- **macOS (Apple Silicon):** `HeroPet-macOS.zip`

### Running from Source

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

**macOS (Terminal):**
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install pyobjc-framework-Quartz  # optional: instant Window Perch Mode
python3 main.py
```

### Packaging with PyInstaller

**Windows:**
```powershell
pyinstaller --noconfirm --onefile --windowed --name HeroPet --add-data "assets;assets" main.py
```

**macOS:**
```bash
pyinstaller --noconfirm --windowed --name HeroPet --add-data "assets:assets" main.py
```
