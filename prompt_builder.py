#!/usr/bin/env python3
"""Reference-anchored image-gen prompt builder for external Nano Banana sprite & GIF generation.

All prompts are deterministically locked to ``assets/manifest.json`` so every generated frame
keeps identical outfits, hair silhouettes, hex palettes, baseline alignment, pastel/transparent
framing, and discrete comic beats (no tweening).

Usage:
    python prompt_builder.py poke_spark 0 --role partner
    python prompt_builder.py blush_react 1 --role controller
    python prompt_builder.py --all --role partner
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from asset_registry import load_manifest, normalize_role_id

DEFAULT_NEGATIVE_CONSTRAINTS = (
    "no 3D render, no photorealism, no background scenery, no floor shadow, no gradients behind "
    "character, no text watermark, no motion blur, no tween smear, no cropped head or feet, "
    "no outfit changes, no color drift, no extra limbs"
)


def _format_palette(palette: Dict[str, str]) -> str:
    return ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in palette.items())


def buildImagePromptBundle(
    interactionId: str,
    frameIndex: int,
    role: str = "partner",
    manifest_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Return a structured Nano Banana prompt bundle locked to assets/manifest.json."""
    manifest = load_manifest(manifest_path)
    canon_role = normalize_role_id(role)
    role_spec = manifest["roles"][canon_role]
    style = manifest["shared_style"]
    appearance = role_spec["appearance_lock"]

    interactions = manifest.get("comic_interactions", {})
    if interactionId not in interactions:
        valid = ", ".join(interactions.keys())
        raise ValueError(f"Unknown interactionId '{interactionId}'. Expected one of: {valid}")

    inter_spec = interactions[interactionId]
    frames: List[Dict[str, Any]] = inter_spec["frames"]
    if not (0 <= frameIndex < len(frames)):
        raise IndexError(
            f"frameIndex {frameIndex} out of range for '{interactionId}' (valid: 0..{len(frames) - 1})."
        )

    frame_spec = frames[frameIndex]
    hold_ms_list = inter_spec["hold_ms"]
    hold_ms = int(hold_ms_list[frameIndex]) if frameIndex < len(hold_ms_list) else 450
    canvas_w, canvas_h = style["canvas_size"]
    baseline_y = int(style["baseline_anchor_y"])

    prompt = (
        f"[NANO BANANA REFERENCE-ANCHORED KEYFRAME] "
        f"Match the attached approved character reference sheet ({role_spec['reference_sheet']}) strictly with zero design drift. "
        f"CHARACTER ({canon_role.upper()} / {role_spec['short_label']}): "
        f"Hair silhouette: {appearance['hair_silhouette']}. "
        f"Eyes: {appearance['eyes']}. "
        f"Facial marks: {appearance['facial_marks']}. "
        f"Outfit lock: {appearance['outfit']}. "
        f"Exact locked color palette: {_format_palette(appearance['palette'])}. "
        f"STYLE & FRAMING: {style['art_direction']}; {style['linework']}; {style['shading']}. "
        f"{style['framing']} (target desktop sprite canvas {canvas_w}x{canvas_h}px, feet anchored consistently at y={baseline_y}/{canvas_h}). "
        f"BACKGROUND: {style['prompt_background_guidance']}. "
        f"DISCRETE COMIC BEAT ({interactionId} · frame {frameIndex + 1}/{len(frames)} · '{frame_spec['beat_name']}' · hold {hold_ms}ms): "
        f"{frame_spec['prompt']}. "
        f"Render as a single crisp standalone comic keyframe (discrete stepped animation beat, NO tweening, NO motion blur). "
        f"AVOID: {DEFAULT_NEGATIVE_CONSTRAINTS}."
    )

    return {
        "interaction_id": interactionId,
        "frame_index": frameIndex,
        "total_frames": len(frames),
        "beat_name": frame_spec["beat_name"],
        "hold_ms": hold_ms,
        "sfx_cue": inter_spec.get("sfx_cue"),
        "role": canon_role,
        "reference_sheet": role_spec["reference_sheet"],
        "target_size": [canvas_w, canvas_h],
        "baseline_anchor_y": baseline_y,
        "prompt": prompt,
        "negative_prompt": DEFAULT_NEGATIVE_CONSTRAINTS,
    }


def buildImagePrompt(
    interactionId: str,
    frameIndex: int,
    role: str = "partner",
    manifest_path: Optional[Path | str] = None,
) -> str:
    """Build a reference-anchored Nano Banana image-gen prompt for a discrete comic frame.

    Args:
        interactionId: Comic interaction ID (``poke_spark``, ``blush_react``, ``cozy_sync``, ``cheer_ping``).
        frameIndex: Zero-based comic beat index (0, 1, or 2).
        role: Target character role (``controller`` or ``partner``; legacy ``bakugo``/``deku`` accepted).
        manifest_path: Optional override path to ``assets/manifest.json``.

    Returns:
        Prompt string locked to the approved reference sheet, palette, outfit, baseline framing,
        and discrete comic beat.
    """
    return str(
        buildImagePromptBundle(
            interactionId=interactionId,
            frameIndex=frameIndex,
            role=role,
            manifest_path=manifest_path,
        )["prompt"]
    )


def buildStaticStatePrompt(
    stateId: str,
    role: str = "partner",
    manifest_path: Optional[Path | str] = None,
) -> str:
    """Build a reference-anchored Nano Banana prompt for a static sprite state."""
    manifest = load_manifest(manifest_path)
    canon_role = normalize_role_id(role)
    role_spec = manifest["roles"][canon_role]
    style = manifest["shared_style"]
    appearance = role_spec["appearance_lock"]

    states = manifest.get("static_states", {})
    if stateId not in states:
        valid = ", ".join(states.keys())
        raise ValueError(f"Unknown stateId '{stateId}'. Expected one of: {valid}")

    state_spec = states[stateId]
    canvas_w, canvas_h = style["canvas_size"]
    baseline_y = int(style["baseline_anchor_y"])

    return (
        f"[NANO BANANA REFERENCE-ANCHORED STATIC SPRITE] "
        f"Match the attached approved character reference sheet ({role_spec['reference_sheet']}) strictly with zero design drift. "
        f"CHARACTER ({canon_role.upper()} / {role_spec['short_label']}): "
        f"Hair silhouette: {appearance['hair_silhouette']}. "
        f"Eyes: {appearance['eyes']}. "
        f"Facial marks: {appearance['facial_marks']}. "
        f"Outfit lock: {appearance['outfit']}. "
        f"Exact locked color palette: {_format_palette(appearance['palette'])}. "
        f"STYLE & FRAMING: {style['art_direction']}; {style['linework']}; {style['shading']}. "
        f"{style['framing']} (target desktop sprite canvas {canvas_w}x{canvas_h}px, feet anchored consistently at y={baseline_y}/{canvas_h}). "
        f"BACKGROUND: {style['prompt_background_guidance']}. "
        f"STATIC EXPRESSION STATE ('{stateId}'): {state_spec['pose_prompt']}. "
        f"AVOID: {DEFAULT_NEGATIVE_CONSTRAINTS}."
    )


# Pythonic aliases
build_image_prompt = buildImagePrompt
build_image_prompt_bundle = buildImagePromptBundle
build_static_state_prompt = buildStaticStatePrompt


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reference-anchored Nano Banana prompt builder for HeroPet",
    )
    parser.add_argument("interaction_id", nargs="?", help="Interaction ID (e.g. poke_spark)")
    parser.add_argument("frame_index", nargs="?", type=int, help="Zero-based frame index (0, 1, or 2)")
    parser.add_argument("--role", default="partner", choices=("controller", "partner", "bakugo", "deku"))
    parser.add_argument("--state", help="Generate prompt for a static state instead of a comic interaction")
    parser.add_argument("--all", action="store_true", help="Print prompts for all static states & comic interactions")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    args = parser.parse_args(argv)

    manifest = load_manifest()

    if args.all:
        canon_role = normalize_role_id(args.role)
        out: Dict[str, Any] = {"role": canon_role, "static_states": {}, "comic_interactions": {}}
        for state_id in manifest["static_states"]:
            out["static_states"][state_id] = buildStaticStatePrompt(state_id, role=canon_role)
        for inter_id, spec in manifest["comic_interactions"].items():
            out["comic_interactions"][inter_id] = [
                buildImagePromptBundle(inter_id, i, role=canon_role)
                for i in range(len(spec["frames"]))
            ]
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(f"=== Static States ({canon_role}) ===")
            for st, p in out["static_states"].items():
                print(f"\n[{st}]\n{p}")
            print(f"\n=== Comic Interactions ({canon_role}) ===")
            for inter_id, bundles in out["comic_interactions"].items():
                for b in bundles:
                    print(f"\n[{inter_id} · frame {b['frame_index']} · {b['hold_ms']}ms]\n{b['prompt']}")
        return 0

    if args.state:
        prompt = buildStaticStatePrompt(args.state, role=args.role)
        print(json.dumps({"state": args.state, "role": normalize_role_id(args.role), "prompt": prompt}, indent=2) if args.json else prompt)
        return 0

    if args.interaction_id is None or args.frame_index is None:
        parser.print_help()
        return 1

    bundle = buildImagePromptBundle(args.interaction_id, args.frame_index, role=args.role)
    print(json.dumps(bundle, indent=2, ensure_ascii=False) if args.json else bundle["prompt"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
