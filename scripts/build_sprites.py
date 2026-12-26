#!/usr/bin/env python3
"""HeroPet Reference-Locked Sprite Sheet Slicer, Discrete Comic GIF Builder & Atlas Generator.

Slices approved external reference art grids into individual baseline-aligned 130x130 PNG frames,
assembles discrete 2-to-3 frame comic interaction GIFs with explicit per-frame hold durations
(e.g., [350, 450, 700] ms — strictly NO tweening), validates every asset deterministically, and
writes ``assets/sprite-atlas.json`` with SHA-256 checksums.

Examples:
    # 1. Slice an approved 3-panel comic reference sheet into a discrete comic GIF
    python scripts/build_sprites.py \\
        --sheet assets/references/partner_poke_spark_grid.png \\
        --role partner --interaction poke_spark --cols 3 --rows 1 --hold-ms 350,450,700

    # 2. Assemble 2 or 3 pre-sliced approved reference frames into a comic GIF
    python scripts/build_sprites.py \\
        --frames f1.png f2.png f3.png \\
        --role controller --interaction blush_react --hold-ms 350,500,700

    # 3. Slice a 6-panel static expression reference grid into static states
    python scripts/build_sprites.py \\
        --sheet assets/references/controller_states_grid.png \\
        --role controller --cols 3 --rows 2 \\
        --states-order happy,tsundere_blush,sleepy,cheering,focused,pout

    # 4. Rebuild assets/sprite-atlas.json from current assets/
    python scripts/build_sprites.py --rebuild-atlas

    # 5. Run deterministic asset validator (fails loudly with exit code 1 if any asset is invalid/missing)
    python scripts/build_sprites.py --validate --strict
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from asset_registry import (  # noqa: E402
    ATLAS_REL_PATH,
    AssetRegistry,
    AssetValidationError,
    MANIFEST_REL_PATH,
    ROLE_IDS,
    create_designated_placeholder,
    load_manifest,
    measure_baseline_y,
    normalize_role_id,
    sha256_file,
    validate_image_file,
)
from tools.sprite_processor import (  # noqa: E402
    remove_background,
    save_transparent_gif,
    slice_sprite_sheet,
)


def align_frame_to_baseline(
    rgba_frame: Image.Image,
    canvas_size: Tuple[int, int] = (130, 130),
    baseline_anchor_y: int = 124,
    horizontal_padding: int = 6,
    top_padding: int = 4,
    unified_bbox: Optional[Tuple[int, int, int, int]] = None,
) -> Image.Image:
    """Scale and plant a transparent RGBA frame so its bottom pixel lands on baseline_anchor_y."""
    target_w, target_h = canvas_size
    rgba = rgba_frame.convert("RGBA")
    bbox = unified_bbox if unified_bbox is not None else rgba.getbbox()
    if bbox is None:
        return Image.new("RGBA", canvas_size, (0, 0, 0, 0))

    cropped = rgba.crop(bbox)
    cw, ch = cropped.size
    usable_w = max(1, target_w - horizontal_padding * 2)
    usable_h = max(1, (baseline_anchor_y + 1) - top_padding)

    scale = min(usable_w / cw, usable_h / ch)
    new_w = max(1, int(round(cw * scale)))
    new_h = max(1, int(round(ch * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    offset_x = (target_w - new_w) // 2
    # Anchor the lowest visible pixel strictly onto baseline_anchor_y
    resized_bottom = measure_baseline_y(resized)
    if resized_bottom is None:
        offset_y = max(0, baseline_anchor_y - new_h + 1)
    else:
        offset_y = baseline_anchor_y - resized_bottom
    offset_y = max(0, min(target_h - new_h, offset_y))

    canvas.alpha_composite(resized, (offset_x, offset_y))
    return canvas


def _compute_unified_bbox(frames: Sequence[Image.Image]) -> Optional[Tuple[int, int, int, int]]:
    if not frames or len({f.size for f in frames}) != 1:
        return None
    union: Optional[Tuple[int, int, int, int]] = None
    for f in frames:
        bb = f.getbbox()
        if bb is None:
            continue
        if union is None:
            union = bb
        else:
            union = (
                min(union[0], bb[0]),
                min(union[1], bb[1]),
                max(union[2], bb[2]),
                max(union[3], bb[3]),
            )
    return union


def _parse_hold_ms(raw: Optional[str], expected_count: int, fallback: Sequence[int]) -> List[int]:
    if not raw:
        vals = list(fallback)
    else:
        vals = [int(x.strip()) for x in raw.split(",") if x.strip()]
    if len(vals) != expected_count:
        if len(vals) == 1:
            vals = vals * expected_count
        else:
            raise ValueError(
                f"Expected {expected_count} hold_ms values (matching frame count), got {len(vals)}: {vals}"
            )
    if any(v < 80 for v in vals):
        raise ValueError(f"Discrete comic hold_ms values must be >= 80ms (no tweening): {vals}")
    return vals


def build_static_state_asset(
    source_image: Image.Image,
    role: str,
    state_id: str,
    manifest: Dict[str, Any],
    repo_root: Path = REPO_ROOT,
    clean_bg: bool = True,
    tolerance: float = 34.0,
) -> Path:
    """Clean, baseline-align, validate, and write a single static state PNG."""
    canon_role = normalize_role_id(role)
    if state_id not in manifest["static_states"]:
        raise ValueError(
            f"Unknown static state '{state_id}'. Valid states: {list(manifest['static_states'].keys())}"
        )

    style = manifest["shared_style"]
    canvas_size = (int(style["canvas_size"][0]), int(style["canvas_size"][1]))
    baseline_y = int(style["baseline_anchor_y"])

    cleaned = remove_background(source_image, tolerance=tolerance) if clean_bg else source_image.convert("RGBA")
    aligned = align_frame_to_baseline(cleaned, canvas_size=canvas_size, baseline_anchor_y=baseline_y)

    states_dir = repo_root / manifest["roles"][canon_role]["asset_dirs"]["states"]
    states_dir.mkdir(parents=True, exist_ok=True)
    stem = manifest["static_states"][state_id]["file_stem"]
    out_path = states_dir / f"{stem}.png"
    aligned.save(out_path, format="PNG")

    issues, _ = validate_image_file(
        out_path,
        asset_id=f"{canon_role}/states/{state_id}",
        manifest=manifest,
        expected_kind="static",
    )
    if issues:
        raise AssetValidationError(issues)
    return out_path


def build_comic_interaction_asset(
    raw_frames: Sequence[Image.Image],
    role: str,
    interaction_id: str,
    manifest: Dict[str, Any],
    hold_ms: Optional[Sequence[int]] = None,
    repo_root: Path = REPO_ROOT,
    clean_bg: bool = True,
    tolerance: float = 34.0,
) -> Tuple[Path, List[Path], List[int]]:
    """Save sliced baseline-aligned PNG frames and assemble a discrete 2-3 frame comic GIF."""
    canon_role = normalize_role_id(role)
    inter_spec = manifest["comic_interactions"].get(interaction_id)
    if inter_spec is None:
        raise ValueError(
            f"Unknown comic interaction '{interaction_id}'. "
            f"Valid interactions: {list(manifest['comic_interactions'].keys())}"
        )

    if not (2 <= len(raw_frames) <= 3):
        raise ValueError(
            f"Stepped comic interactions require 2 to 3 discrete frames (no tweening); got {len(raw_frames)}."
        )

    durations = list(hold_ms) if hold_ms is not None else list(inter_spec["hold_ms"])
    if len(durations) != len(raw_frames):
        raise ValueError(
            f"hold_ms length ({len(durations)}) must match frame count ({len(raw_frames)})."
        )

    style = manifest["shared_style"]
    canvas_size = (int(style["canvas_size"][0]), int(style["canvas_size"][1]))
    baseline_y = int(style["baseline_anchor_y"])

    cleaned_frames = [
        remove_background(f, tolerance=tolerance) if clean_bg else f.convert("RGBA")
        for f in raw_frames
    ]
    unified_bbox = _compute_unified_bbox(cleaned_frames)
    aligned_frames = [
        align_frame_to_baseline(
            f,
            canvas_size=canvas_size,
            baseline_anchor_y=baseline_y,
            unified_bbox=unified_bbox,
        )
        for f in cleaned_frames
    ]

    role_dirs = manifest["roles"][canon_role]["asset_dirs"]
    frames_dir = repo_root / role_dirs["frames"] / interaction_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    inter_dir = repo_root / role_dirs["interactions"]
    inter_dir.mkdir(parents=True, exist_ok=True)

    saved_frame_paths: List[Path] = []
    for idx, frame_img in enumerate(aligned_frames):
        frame_path = frames_dir / f"frame_{idx + 1:02d}.png"
        frame_img.save(frame_path, format="PNG")
        f_issues, _ = validate_image_file(
            frame_path,
            asset_id=f"{canon_role}/frames/{interaction_id}/frame_{idx + 1:02d}",
            manifest=manifest,
            expected_kind="static",
        )
        if f_issues:
            raise AssetValidationError(f_issues)
        saved_frame_paths.append(frame_path)

    gif_path = inter_dir / f"{interaction_id}.gif"
    save_transparent_gif(aligned_frames, gif_path, durations=durations)

    gif_issues, _ = validate_image_file(
        gif_path,
        asset_id=f"{canon_role}/interactions/{interaction_id}",
        manifest=manifest,
        expected_kind="comic_gif",
        expected_frames=len(aligned_frames),
    )
    if gif_issues:
        raise AssetValidationError(gif_issues)

    return gif_path, saved_frame_paths, durations


def rebuild_sprite_atlas(
    manifest_path: Path = REPO_ROOT / MANIFEST_REL_PATH,
    atlas_path: Path = REPO_ROOT / ATLAS_REL_PATH,
    repo_root: Path = REPO_ROOT,
) -> Dict[str, Any]:
    """Scan all manifest-declared assets, validate deterministically, and write sprite-atlas.json."""
    manifest = load_manifest(manifest_path)
    style = manifest["shared_style"]
    canvas_w, canvas_h = int(style["canvas_size"][0]), int(style["canvas_size"][1])
    baseline_y = int(style["baseline_anchor_y"])

    # Ensure designated placeholder exists and is valid
    ph_rel = manifest["asset_policy"]["designated_placeholder"]
    ph_path = repo_root / ph_rel
    if not ph_path.exists():
        create_designated_placeholder(ph_path, canvas_size=(canvas_w, canvas_h), baseline_anchor_y=baseline_y)
    ph_sha = sha256_file(ph_path)

    atlas: Dict[str, Any] = {
        "schema_version": manifest.get("schema_version", "2.0.0"),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "manifest_sha256": sha256_file(manifest_path),
        "canvas_size": [canvas_w, canvas_h],
        "baseline_anchor_y": baseline_y,
        "designated_placeholder": {
            "path": ph_rel,
            "sha256": ph_sha,
            "width": canvas_w,
            "height": canvas_h,
            "baseline_y": baseline_y,
        },
        "roles": {},
    }

    for role in ROLE_IDS:
        role_spec = manifest["roles"][role]
        states_dir = role_spec["asset_dirs"]["states"]
        inter_dir = role_spec["asset_dirs"]["interactions"]
        frames_root = role_spec["asset_dirs"]["frames"]

        role_atlas: Dict[str, Any] = {
            "display_name": role_spec["display_name"],
            "legacy_alias": role_spec["legacy_alias"],
            "states": {},
            "interactions": {},
        }

        # Static sprite states
        for state_id, state_spec in manifest["static_states"].items():
            stem = state_spec["file_stem"]
            png_rel = f"{states_dir}/{stem}.png"
            gif_rel = f"{states_dir}/{stem}.gif"
            chosen_rel = png_rel if (repo_root / png_rel).exists() else (gif_rel if (repo_root / gif_rel).exists() else png_rel)
            chosen_abs = repo_root / chosen_rel
            issues, meta = validate_image_file(
                chosen_abs,
                asset_id=f"{role}/states/{state_id}",
                manifest=manifest,
                expected_kind="static",
            )
            valid = len(issues) == 0
            role_atlas["states"][state_id] = {
                "type": "static",
                "path": chosen_rel if valid else ph_rel,
                "expected_path": png_rel,
                "frames": [chosen_rel] if valid else [ph_rel],
                "hold_ms": [0],
                "width": meta.get("width", canvas_w),
                "height": meta.get("height", canvas_h),
                "baseline_y": meta.get("baseline_y", baseline_y),
                "sha256": meta.get("sha256", ph_sha) if valid else ph_sha,
                "is_placeholder": not valid,
                "validation_errors": [i.code for i in issues],
            }

        # Stepped 2-3 frame comic interactions
        for inter_id, inter_spec in manifest["comic_interactions"].items():
            gif_rel = f"{inter_dir}/{inter_id}.gif"
            gif_abs = repo_root / gif_rel
            expected_count = len(inter_spec["frames"])
            frame_rels = [
                f"{frames_root}/{inter_id}/frame_{i + 1:02d}.png"
                for i in range(expected_count)
                if (repo_root / f"{frames_root}/{inter_id}/frame_{i + 1:02d}.png").exists()
            ]
            issues, meta = validate_image_file(
                gif_abs,
                asset_id=f"{role}/interactions/{inter_id}",
                manifest=manifest,
                expected_kind="comic_gif",
                expected_frames=expected_count,
            )
            valid = len(issues) == 0
            role_atlas["interactions"][inter_id] = {
                "type": "comic_gif",
                "path": gif_rel if valid else ph_rel,
                "expected_path": gif_rel,
                "frames": frame_rels if frame_rels else ([gif_rel] if valid else [ph_rel]),
                "hold_ms": list(inter_spec["hold_ms"]),
                "sfx_cue": inter_spec.get("sfx_cue"),
                "settle_state": inter_spec.get("settle_state", "idle"),
                "width": meta.get("width", canvas_w),
                "height": meta.get("height", canvas_h),
                "baseline_y": meta.get("baseline_y", baseline_y),
                "sha256": meta.get("sha256", ph_sha) if valid else ph_sha,
                "is_placeholder": not valid,
                "validation_errors": [i.code for i in issues],
            }

        atlas["roles"][role] = role_atlas

    atlas_path.parent.mkdir(parents=True, exist_ok=True)
    atlas_path.write_text(json.dumps(atlas, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return atlas


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="HeroPet Reference Sprite Sheet Slicer, Discrete Comic GIF Builder & Atlas Generator",
    )
    parser.add_argument("--sheet", help="Path to approved reference sprite sheet image (PNG/WEBP)")
    parser.add_argument(
        "--frames",
        nargs="+",
        help="List of 2-3 pre-sliced approved reference frame PNGs for a discrete comic GIF",
    )
    parser.add_argument("--role", choices=("controller", "partner", "bakugo", "deku"), help="Target role")
    parser.add_argument("--state", help="Single static state ID (e.g., happy, tsundere_blush, sleepy, cheering, focused, pout, idle)")
    parser.add_argument(
        "--states-order",
        help="Comma-separated static state IDs matching a sliced grid (e.g. happy,tsundere_blush,sleepy,cheering,focused,pout)",
    )
    parser.add_argument(
        "--interaction",
        help="Comic interaction ID (poke_spark, blush_react, cozy_sync, cheer_ping)",
    )
    parser.add_argument("--cols", type=int, default=1, help="Grid columns when slicing --sheet")
    parser.add_argument("--rows", type=int, default=1, help="Grid rows when slicing --sheet")
    parser.add_argument(
        "--hold-ms",
        help="Comma-separated per-frame hold durations in ms for comic GIF (e.g., 350,450,700)",
    )
    parser.add_argument("--tolerance", type=float, default=34.0, help="Background color removal tolerance")
    parser.add_argument("--no-bg-remove", action="store_true", help="Skip background flood-fill (art already has clean alpha)")
    parser.add_argument("--rebuild-atlas", action="store_true", help="Rebuild assets/sprite-atlas.json")
    parser.add_argument("--validate", action="store_true", help="Run deterministic asset validator")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any validation error occurs")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    manifest_path = REPO_ROOT / MANIFEST_REL_PATH
    atlas_path = REPO_ROOT / ATLAS_REL_PATH
    manifest = load_manifest(manifest_path)

    did_work = False

    if args.sheet or args.frames:
        if not args.role:
            parser.error("--role is required when building from --sheet or --frames.")
        canon_role = normalize_role_id(args.role)
        clean_bg = not args.no_bg_remove

        if args.frames:
            loaded_frames = [Image.open(p).convert("RGBA") for p in args.frames]
        else:
            with Image.open(args.sheet) as sheet_img:
                loaded_frames = slice_sprite_sheet(sheet_img, cols=args.cols, rows=args.rows)

        if args.interaction:
            inter_spec = manifest["comic_interactions"].get(args.interaction)
            if inter_spec is None:
                parser.error(f"Unknown interaction '{args.interaction}'.")
            hold_ms = _parse_hold_ms(args.hold_ms, len(loaded_frames), inter_spec["hold_ms"])
            gif_path, frame_paths, used_holds = build_comic_interaction_asset(
                loaded_frames,
                role=canon_role,
                interaction_id=args.interaction,
                manifest=manifest,
                hold_ms=hold_ms,
                clean_bg=clean_bg,
                tolerance=args.tolerance,
            )
            print(
                f"[build_sprites] Built comic GIF {gif_path.relative_to(REPO_ROOT)} "
                f"({len(frame_paths)} frames, hold_ms={used_holds})"
            )
            did_work = True

        elif args.states_order:
            state_ids = [s.strip() for s in args.states_order.split(",") if s.strip()]
            if len(loaded_frames) < len(state_ids):
                parser.error(
                    f"Sheet yielded {len(loaded_frames)} frame(s), fewer than {len(state_ids)} requested states."
                )
            for state_id, frame_img in zip(state_ids, loaded_frames):
                out = build_static_state_asset(
                    frame_img,
                    role=canon_role,
                    state_id=state_id,
                    manifest=manifest,
                    clean_bg=clean_bg,
                    tolerance=args.tolerance,
                )
                print(f"[build_sprites] Built static state {out.relative_to(REPO_ROOT)}")
            did_work = True

        elif args.state:
            out = build_static_state_asset(
                loaded_frames[0],
                role=canon_role,
                state_id=args.state,
                manifest=manifest,
                clean_bg=clean_bg,
                tolerance=args.tolerance,
            )
            print(f"[build_sprites] Built static state {out.relative_to(REPO_ROOT)}")
            did_work = True
        else:
            parser.error("Specify --interaction, --state, or --states-order.")

    if args.rebuild_atlas or did_work:
        atlas = rebuild_sprite_atlas(manifest_path=manifest_path, atlas_path=atlas_path)
        print(f"[build_sprites] Wrote {atlas_path.relative_to(REPO_ROOT)} ({len(atlas['roles'])} roles)")
        did_work = True

    if args.validate:
        registry = AssetRegistry(manifest_path=manifest_path, atlas_path=atlas_path, strict=args.strict)
        try:
            issues = registry.validate_all(strict=args.strict)
        except AssetValidationError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if issues:
            print(f"[validate_assets] Found {len(issues)} issue(s) (non-strict mode; runtime uses designated placeholder):")
            for issue in issues:
                print(f"  - [{issue.code}] {issue.asset_id}: {issue.message}")
        else:
            print("[validate_assets] ALL reference assets passed strict deterministic validation!")
        did_work = True

    if not did_work:
        parser.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
