"""Asset-locked registry, deterministic validator, and SHA-256 local cache for HeroPet.

This module replaces procedural character fallback drawing with an external-art-locked
asset pipeline driven by ``assets/manifest.json`` and ``assets/sprite-atlas.json``:
- Validates dimensions, baseline anchor alignment, transparency/background mode,
  GIF disposal=2, discrete comic frame counts (2-3 frames), and SHA-256 checksums.
- Fails loudly in strict mode (CI / CLI validation) or resolves to the single
  designated placeholder sprite at runtime instead of drawing procedural shapes.
- Caches verified static & comic frames locally on disk + memory keyed by SHA-256
  so repeat cross-PC commands play instantaneously without re-downloading.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageSequence

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

from config_manager import get_app_dir, get_bundle_dir

MANIFEST_REL_PATH = Path("assets") / "manifest.json"
ATLAS_REL_PATH = Path("assets") / "sprite-atlas.json"

ROLE_IDS: Tuple[str, ...] = ("controller", "partner")
LEGACY_ROLE_TO_CANONICAL: Dict[str, str] = {
    "controller": "controller",
    "bakugo": "controller",
    "partner": "partner",
    "deku": "partner",
}
CANONICAL_TO_LEGACY_ROLE: Dict[str, str] = {
    "controller": "bakugo",
    "partner": "deku",
}


class AssetValidationError(RuntimeError):
    """Raised when one or more assets fail deterministic validation in strict mode."""

    def __init__(self, issues: Sequence["ValidationIssue"]) -> None:
        self.issues = list(issues)
        lines = [f"Asset validation failed with {len(self.issues)} error(s):"]
        for issue in self.issues:
            lines.append(f"  - [{issue.code}] {issue.asset_id} ({issue.path}): {issue.message}")
        super().__init__("\n".join(lines))


@dataclass(frozen=True)
class ValidationIssue:
    """Single deterministic validation error or warning for an asset."""

    severity: str  # "error" | "warning"
    code: str
    asset_id: str
    path: str
    message: str


@dataclass(frozen=True)
class ResolvedAsset:
    """Validated sprite or stepped comic interaction ready for playback."""

    role: str
    asset_id: str
    kind: str  # "static" | "comic_gif"
    path: Path
    frames: Tuple[Path, ...]
    hold_ms: Tuple[int, ...]
    sfx_cue: Optional[str]
    sha256: str
    is_placeholder: bool = False
    validation_issues: Tuple[ValidationIssue, ...] = field(default_factory=tuple)


def normalize_role_id(role: str) -> str:
    """Map legacy ('deku'/'bakugo') or canonical ('partner'/'controller') role names."""
    key = (role or "").strip().lower()
    return LEGACY_ROLE_TO_CANONICAL.get(key, "partner")


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file deterministically."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve_project_path(rel_path: str | Path) -> Path:
    """Resolve an asset path, checking external app dir overrides before bundled PyInstaller dir."""
    rel = Path(rel_path)
    if rel.is_absolute():
        return rel
    external = get_app_dir() / rel
    if external.exists():
        return external
    bundled = get_bundle_dir() / rel
    if bundled.exists():
        return bundled
    return external


def load_manifest(manifest_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Load and parse assets/manifest.json."""
    path = Path(manifest_path) if manifest_path else resolve_project_path(MANIFEST_REL_PATH)
    if not path.exists():
        raise FileNotFoundError(f"Asset manifest not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_atlas(atlas_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Load assets/sprite-atlas.json if present, else return an empty structure."""
    path = Path(atlas_path) if atlas_path else resolve_project_path(ATLAS_REL_PATH)
    if not path.exists():
        return {"schema_version": "2.0.0", "roles": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"schema_version": "2.0.0", "roles": {}}
    except (OSError, json.JSONDecodeError):
        return {"schema_version": "2.0.0", "roles": {}}


def create_designated_placeholder(
    output_path: Path,
    canvas_size: Tuple[int, int] = (130, 130),
    baseline_anchor_y: int = 124,
) -> Path:
    """Create the single minimal designated placeholder frame (no procedural character shapes).

    Produces a crisp transparent 130x130 card with feet/baseline aligned exactly at
    ``baseline_anchor_y`` so runtime layout & validator checks stay deterministic when
    approved reference art has not yet been dropped in.
    """
    w, h = canvas_size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Clean dark-glass badge anchored strictly to baseline_anchor_y
    margin_x = 18
    top_y = 22
    bottom_y = min(h - 1, baseline_anchor_y)

    draw.rounded_rectangle(
        [margin_x, top_y, w - margin_x, bottom_y],
        radius=16,
        fill=(15, 23, 42, 225),
        outline=(148, 163, 184, 210),
        width=2,
    )
    # Subtle inner dashed frame corners & baseline alignment tick
    draw.rounded_rectangle(
        [margin_x + 7, top_y + 7, w - margin_x - 7, bottom_y - 7],
        radius=11,
        outline=(56, 189, 248, 140),
        width=1,
    )
    # Baseline marker bar at bottom edge
    draw.line(
        [(margin_x + 18, bottom_y - 2), (w - margin_x - 18, bottom_y - 2)],
        fill=(16, 185, 129, 230),
        width=2,
    )
    # Minimal centered label ("REF ART" / "130x130")
    draw.text((w // 2, top_y + 34), "REF ART", fill=(241, 245, 249, 240), anchor="mm")
    draw.text((w // 2, top_y + 54), "LOCKED", fill=(56, 189, 248, 230), anchor="mm")
    draw.text((w // 2, top_y + 76), f"{w}x{h}", fill=(148, 163, 184, 220), anchor="mm")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")
    return output_path


# ---------------------------------------------------------------------------
# Deterministic Asset Validator
# ---------------------------------------------------------------------------


def _read_gif_gce_disposals(path: Path) -> List[int]:
    """Read raw GIF89a Graphic Control Extension disposal methods for all frames."""
    data = path.read_bytes()
    disposals: List[int] = []
    idx = 0
    while True:
        pos = data.find(b"\x21\xf9\x04", idx)
        if pos == -1 or pos + 7 >= len(data):
            break
        packed = data[pos + 3]
        disposals.append((packed >> 2) & 0x07)
        idx = pos + 8
    return disposals


def _border_transparency_ratio(rgba: Image.Image) -> float:
    """Return fraction of outer 1px border pixels that are transparent (alpha <= 16)."""
    w, h = rgba.size
    px = rgba.load()
    total = 0
    transparent = 0
    for x in range(w):
        for y in (0, h - 1):
            total += 1
            if px[x, y][3] <= 16:
                transparent += 1
    for y in range(1, h - 1):
        for x in (0, w - 1):
            total += 1
            if px[x, y][3] <= 16:
                transparent += 1
    return transparent / max(1, total)


def measure_baseline_y(rgba: Image.Image, alpha_threshold: int = 24) -> Optional[int]:
    """Return the lowest y-coordinate (inclusive) containing visible sprite pixels."""
    alpha = rgba.getchannel("A")
    mask = alpha.point(lambda a: 255 if a >= alpha_threshold else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return None
    # bbox is (left, upper, right_exclusive, lower_exclusive)
    return int(bbox[3] - 1)


def validate_image_file(
    path: Path,
    asset_id: str,
    manifest: Dict[str, Any],
    expected_kind: str = "static",
    expected_frames: Optional[int] = None,
    expected_sha256: Optional[str] = None,
) -> Tuple[List[ValidationIssue], Dict[str, Any]]:
    """Deterministically validate a single PNG/GIF sprite against manifest rules.

    Checks:
      - Existence & non-empty file
      - Optional SHA-256 checksum match
      - Exact canvas dimensions (width x height)
      - Transparency / background mode (alpha channel + transparent border ratio)
      - Baseline anchor alignment (bottom visible pixel within baseline_tolerance_px)
      - For comic GIFs: frame count (2-3 discrete frames) & GIF89a disposal=2
    """
    issues: List[ValidationIssue] = []
    meta: Dict[str, Any] = {}

    if not path.exists() or path.stat().st_size == 0:
        issues.append(
            ValidationIssue(
                severity="error",
                code="MISSING_FILE",
                asset_id=asset_id,
                path=str(path),
                message="Approved reference asset file is missing or empty.",
            )
        )
        return issues, meta

    actual_sha = sha256_file(path)
    meta["sha256"] = actual_sha
    if expected_sha256 and actual_sha != expected_sha256:
        issues.append(
            ValidationIssue(
                severity="error",
                code="CHECKSUM_MISMATCH",
                asset_id=asset_id,
                path=str(path),
                message=f"SHA-256 mismatch: expected {expected_sha256[:12]}..., got {actual_sha[:12]}...",
            )
        )

    style = manifest.get("shared_style", {})
    exp_w, exp_h = style.get("canvas_size", [130, 130])
    baseline_y = int(style.get("baseline_anchor_y", 124))
    baseline_tol = int(style.get("baseline_tolerance_px", 6))
    bg_mode = str(style.get("background_mode", "transparent")).lower()
    min_border_trans = float(style.get("min_transparent_border_ratio", 0.75))

    try:
        with Image.open(path) as img:
            w, h = img.size
            meta["width"] = w
            meta["height"] = h
            meta["format"] = img.format

            if (w, h) != (exp_w, exp_h):
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="INVALID_DIMENSIONS",
                        asset_id=asset_id,
                        path=str(path),
                        message=f"Expected {exp_w}x{exp_h}px, got {w}x{h}px.",
                    )
                )

            n_frames = int(getattr(img, "n_frames", 1))
            meta["frame_count"] = n_frames

            if expected_kind == "comic_gif":
                if img.format != "GIF":
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_FORMAT",
                            asset_id=asset_id,
                            path=str(path),
                            message=f"Comic interaction asset must be a GIF, got {img.format}.",
                        )
                    )
                if not (2 <= n_frames <= 3):
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_FRAME_COUNT",
                            asset_id=asset_id,
                            path=str(path),
                            message=f"Stepped comic GIF must have 2-3 frames (no tweening), got {n_frames}.",
                        )
                    )
                if expected_frames is not None and n_frames != expected_frames:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="FRAME_COUNT_MISMATCH",
                            asset_id=asset_id,
                            path=str(path),
                            message=f"Manifest expects {expected_frames} frames, GIF has {n_frames}.",
                        )
                    )
                disposals = _read_gif_gce_disposals(path)
                req_disposal = int(style.get("gif_disposal_mode", 2))
                if disposals and any(d != req_disposal for d in disposals):
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="INVALID_GIF_DISPOSAL",
                            asset_id=asset_id,
                            path=str(path),
                            message=f"GIF disposal methods {disposals} must all be {req_disposal} to prevent frame smearing.",
                        )
                    )

            # Inspect each frame for transparency & baseline alignment
            baselines: List[int] = []
            for f_idx, frame in enumerate(ImageSequence.Iterator(img)):
                rgba = frame.convert("RGBA")

                if bg_mode == "transparent":
                    has_alpha = "A" in frame.getbands() or "transparency" in frame.info
                    border_ratio = _border_transparency_ratio(rgba)
                    if not has_alpha or border_ratio < min_border_trans:
                        issues.append(
                            ValidationIssue(
                                severity="error",
                                code="INVALID_TRANSPARENCY",
                                asset_id=asset_id,
                                path=str(path),
                                message=(
                                    f"Frame {f_idx} failed transparent background check "
                                    f"(border transparency {border_ratio:.0%} < {min_border_trans:.0%})."
                                ),
                            )
                        )

                bottom_y = measure_baseline_y(rgba)
                if bottom_y is None:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            code="EMPTY_FRAME",
                            asset_id=asset_id,
                            path=str(path),
                            message=f"Frame {f_idx} is completely transparent/empty.",
                        )
                    )
                else:
                    baselines.append(bottom_y)
                    if abs(bottom_y - baseline_y) > baseline_tol:
                        issues.append(
                            ValidationIssue(
                                severity="error",
                                code="BASELINE_MISALIGNED",
                                asset_id=asset_id,
                                path=str(path),
                                message=(
                                    f"Frame {f_idx} bottom pixel y={bottom_y} deviates from "
                                    f"baseline_anchor_y={baseline_y} (±{baseline_tol}px)."
                                ),
                            )
                        )

            if baselines:
                meta["baseline_y"] = max(baselines)
    except Exception as exc:
        issues.append(
            ValidationIssue(
                severity="error",
                code="UNREADABLE_IMAGE",
                asset_id=asset_id,
                path=str(path),
                message=f"Failed to decode image: {exc}",
            )
        )

    return issues, meta


# ---------------------------------------------------------------------------
# Local Cache + Checksum Verification
# ---------------------------------------------------------------------------


class AssetCache:
    """Disk + in-memory asset cache verified by SHA-256 checksums.

    Ensures repeat cross-PC commands play instantaneously without re-downloading.
    """

    def __init__(self, cache_dir: Optional[Path] = None) -> None:
        self.cache_dir: Path = cache_dir or (get_app_dir() / ".asset_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._memory_bytes: Dict[str, bytes] = {}
        self._verified_paths: Dict[str, Path] = {}

    def get_verified_local(self, local_path: Path, expected_sha256: Optional[str] = None) -> Optional[Path]:
        """Return local_path immediately if present and its SHA-256 matches expected_sha256."""
        if not local_path.exists():
            return None
        cache_key = f"{local_path.resolve()}::{expected_sha256 or ''}"
        if cache_key in self._verified_paths and self._verified_paths[cache_key].exists():
            return self._verified_paths[cache_key]

        if expected_sha256:
            if sha256_file(local_path) != expected_sha256:
                return None
        self._verified_paths[cache_key] = local_path
        return local_path

    def get_or_fetch(
        self,
        local_candidates: Sequence[Path],
        expected_sha256: Optional[str] = None,
        remote_url: Optional[str] = None,
        suffix: str = ".png",
    ) -> Optional[Path]:
        """Resolve an asset from local/cache if checksum matches, else download & verify once."""
        # 1. Check local workspace / bundled candidates first
        for cand in local_candidates:
            verified = self.get_verified_local(cand, expected_sha256=expected_sha256)
            if verified is not None:
                return verified

        # 2. Check disk cache keyed by SHA-256
        if expected_sha256:
            cached_file = self.cache_dir / f"{expected_sha256}{suffix}"
            verified = self.get_verified_local(cached_file, expected_sha256=expected_sha256)
            if verified is not None:
                return verified

        # 3. Download from remote URL only on cache miss, then verify checksum
        if remote_url and requests is not None and (
            remote_url.startswith("https://") or remote_url.startswith("http://")
        ):
            try:
                resp = requests.get(remote_url, timeout=10)
                resp.raise_for_status()
                raw = resp.content
                digest = sha256_bytes(raw)
                if expected_sha256 and digest != expected_sha256:
                    return None
                target = self.cache_dir / f"{digest}{suffix}"
                target.write_bytes(raw)
                self._memory_bytes[digest] = raw
                self._verified_paths[f"{target.resolve()}::{digest}"] = target
                return target
            except Exception:
                return None

        return None

    def read_bytes_cached(self, path: Path) -> bytes:
        """Read bytes from RAM cache when available to eliminate disk I/O on repeat plays."""
        key = str(path.resolve())
        if key not in self._memory_bytes:
            self._memory_bytes[key] = path.read_bytes()
        return self._memory_bytes[key]


# ---------------------------------------------------------------------------
# Asset Registry (Runtime & Validator Facade)
# ---------------------------------------------------------------------------


class AssetRegistry:
    """Single source of truth for resolving & validating all character states & comic GIFs."""

    def __init__(
        self,
        manifest_path: Optional[Path | str] = None,
        atlas_path: Optional[Path | str] = None,
        strict: bool = False,
    ) -> None:
        self.manifest_path = Path(manifest_path) if manifest_path else resolve_project_path(MANIFEST_REL_PATH)
        self.atlas_path = Path(atlas_path) if atlas_path else resolve_project_path(ATLAS_REL_PATH)
        self.manifest: Dict[str, Any] = load_manifest(self.manifest_path)
        self.atlas: Dict[str, Any] = load_atlas(self.atlas_path)
        self.strict = strict
        self.cache = AssetCache()
        self._resolved_cache: Dict[Tuple[str, str, str], ResolvedAsset] = {}

    @property
    def static_state_ids(self) -> Tuple[str, ...]:
        return tuple(self.manifest.get("static_states", {}).keys())

    @property
    def comic_interaction_ids(self) -> Tuple[str, ...]:
        return tuple(self.manifest.get("comic_interactions", {}).keys())

    def get_role_spec(self, role: str) -> Dict[str, Any]:
        canon = normalize_role_id(role)
        return self.manifest["roles"][canon]

    def map_state_id(self, state_id: str) -> str:
        """Resolve canonical or legacy state names into a registered static state."""
        key = (state_id or "idle").strip().lower()
        if key in self.manifest.get("static_states", {}):
            return key
        legacy = self.manifest.get("legacy_state_map", {})
        if key in legacy:
            return str(legacy[key])
        return "idle"

    def get_designated_placeholder(self) -> Path:
        """Return the designated neutral placeholder sprite (creates it only if missing)."""
        rel = self.manifest.get("asset_policy", {}).get(
            "designated_placeholder", "assets/placeholders/designated_placeholder.png"
        )
        path = resolve_project_path(rel)
        if not path.exists():
            style = self.manifest.get("shared_style", {})
            w, h = style.get("canvas_size", [130, 130])
            baseline = int(style.get("baseline_anchor_y", 124))
            create_designated_placeholder(path, canvas_size=(int(w), int(h)), baseline_anchor_y=baseline)
        return path

    def _atlas_entry(self, role: str, section: str, item_id: str) -> Dict[str, Any]:
        canon = normalize_role_id(role)
        return (
            self.atlas.get("roles", {})
            .get(canon, {})
            .get(section, {})
            .get(item_id, {})
        )

    def resolve_static_state(self, role: str, state_id: str, strict: Optional[bool] = None) -> ResolvedAsset:
        """Resolve and validate a static state sprite (PNG or single-frame GIF)."""
        use_strict = self.strict if strict is None else strict
        canon_role = normalize_role_id(role)
        canon_state = self.map_state_id(state_id)
        cache_key = (canon_role, "static", canon_state)

        if not use_strict and cache_key in self._resolved_cache:
            return self._resolved_cache[cache_key]

        role_spec = self.get_role_spec(canon_role)
        states_dir = role_spec["asset_dirs"]["states"]
        stem = self.manifest["static_states"][canon_state]["file_stem"]
        atlas_meta = self._atlas_entry(canon_role, "states", canon_state)
        expected_sha = atlas_meta.get("sha256") if not atlas_meta.get("is_placeholder") else None

        candidates = [
            resolve_project_path(Path(states_dir) / f"{stem}.png"),
            resolve_project_path(Path(states_dir) / f"{stem}.gif"),
        ]
        chosen = next((p for p in candidates if p.exists()), candidates[0])

        issues, meta = validate_image_file(
            chosen,
            asset_id=f"{canon_role}/states/{canon_state}",
            manifest=self.manifest,
            expected_kind="static",
            expected_sha256=expected_sha,
        )

        if issues:
            if use_strict:
                raise AssetValidationError(issues)
            placeholder = self.get_designated_placeholder()
            resolved = ResolvedAsset(
                role=canon_role,
                asset_id=canon_state,
                kind="static",
                path=placeholder,
                frames=(placeholder,),
                hold_ms=(0,),
                sfx_cue=None,
                sha256=sha256_file(placeholder),
                is_placeholder=True,
                validation_issues=tuple(issues),
            )
        else:
            self.cache.get_verified_local(chosen, expected_sha256=meta.get("sha256"))
            resolved = ResolvedAsset(
                role=canon_role,
                asset_id=canon_state,
                kind="static",
                path=chosen,
                frames=(chosen,),
                hold_ms=(0,),
                sfx_cue=None,
                sha256=str(meta.get("sha256", "")),
                is_placeholder=False,
                validation_issues=(),
            )

        self._resolved_cache[cache_key] = resolved
        return resolved

    def resolve_comic_interaction(
        self,
        role: str,
        interaction_id: str,
        override_frames: Optional[Sequence[str]] = None,
        override_hold_ms: Optional[Sequence[int]] = None,
        override_checksum: Optional[str] = None,
        remote_url: Optional[str] = None,
        strict: Optional[bool] = None,
    ) -> ResolvedAsset:
        """Resolve, checksum-verify, and cache a discrete 2-3 frame comic interaction."""
        use_strict = self.strict if strict is None else strict
        canon_role = normalize_role_id(role)
        inter_spec = self.manifest.get("comic_interactions", {}).get(interaction_id)
        if inter_spec is None:
            issue = ValidationIssue(
                severity="error",
                code="UNKNOWN_INTERACTION",
                asset_id=f"{canon_role}/interactions/{interaction_id}",
                path="",
                message=f"Unknown comic interaction '{interaction_id}'.",
            )
            if use_strict:
                raise AssetValidationError([issue])
            ph = self.get_designated_placeholder()
            return ResolvedAsset(
                role=canon_role,
                asset_id=interaction_id,
                kind="comic_gif",
                path=ph,
                frames=(ph,),
                hold_ms=(450,),
                sfx_cue=None,
                sha256=sha256_file(ph),
                is_placeholder=True,
                validation_issues=(issue,),
            )

        hold_ms = tuple(
            max(80, int(ms))
            for ms in (override_hold_ms if override_hold_ms else inter_spec["hold_ms"])
        )
        sfx_cue = inter_spec.get("sfx_cue")
        role_spec = self.get_role_spec(canon_role)
        inter_dir = role_spec["asset_dirs"]["interactions"]
        frames_dir = Path(role_spec["asset_dirs"]["frames"]) / interaction_id
        atlas_meta = self._atlas_entry(canon_role, "interactions", interaction_id)
        expected_sha = override_checksum or (
            atlas_meta.get("sha256") if not atlas_meta.get("is_placeholder") else None
        )

        # Resolve discrete individual frames if available & valid
        frame_paths: List[Path] = []
        if override_frames:
            for fp in override_frames:
                cand = resolve_project_path(fp)
                if cand.exists():
                    frame_paths.append(cand)
        if not frame_paths:
            expected_count = len(inter_spec["frames"])
            disk_frames = [
                resolve_project_path(frames_dir / f"frame_{i + 1:02d}.png")
                for i in range(expected_count)
            ]
            if all(p.exists() for p in disk_frames):
                frame_paths = disk_frames

        # Resolve compiled comic GIF (using local cache + SHA-256 verification)
        gif_candidate = resolve_project_path(Path(inter_dir) / f"{interaction_id}.gif")
        cached_gif = self.cache.get_or_fetch(
            local_candidates=[gif_candidate],
            expected_sha256=expected_sha,
            remote_url=remote_url,
            suffix=".gif",
        )
        gif_path = cached_gif or gif_candidate

        issues, meta = validate_image_file(
            gif_path,
            asset_id=f"{canon_role}/interactions/{interaction_id}",
            manifest=self.manifest,
            expected_kind="comic_gif",
            expected_frames=len(inter_spec["frames"]),
            expected_sha256=expected_sha,
        )

        # If GIF is missing/invalid, also check whether discrete valid PNG frames exist
        if issues and frame_paths:
            frame_issues: List[ValidationIssue] = []
            for idx, fp in enumerate(frame_paths):
                f_iss, _ = validate_image_file(
                    fp,
                    asset_id=f"{canon_role}/frames/{interaction_id}/frame_{idx + 1:02d}",
                    manifest=self.manifest,
                    expected_kind="static",
                )
                frame_issues.extend(f_iss)
            if not frame_issues:
                combined_hash = sha256_bytes(b"".join(p.read_bytes() for p in frame_paths))
                return ResolvedAsset(
                    role=canon_role,
                    asset_id=interaction_id,
                    kind="comic_gif",
                    path=frame_paths[0],
                    frames=tuple(frame_paths),
                    hold_ms=hold_ms[: len(frame_paths)],
                    sfx_cue=sfx_cue,
                    sha256=combined_hash,
                    is_placeholder=False,
                    validation_issues=(),
                )

        if issues:
            if use_strict:
                raise AssetValidationError(issues)
            ph = self.get_designated_placeholder()
            return ResolvedAsset(
                role=canon_role,
                asset_id=interaction_id,
                kind="comic_gif",
                path=ph,
                frames=(ph,),
                hold_ms=hold_ms[:1],
                sfx_cue=sfx_cue,
                sha256=sha256_file(ph),
                is_placeholder=True,
                validation_issues=tuple(issues),
            )

        return ResolvedAsset(
            role=canon_role,
            asset_id=interaction_id,
            kind="comic_gif",
            path=gif_path,
            frames=tuple(frame_paths) if frame_paths else (gif_path,),
            hold_ms=hold_ms,
            sfx_cue=sfx_cue,
            sha256=str(meta.get("sha256", "")),
            is_placeholder=False,
            validation_issues=(),
        )

    def validate_all(self, strict: bool = False) -> List[ValidationIssue]:
        """Validate every static state & comic interaction declared in assets/manifest.json."""
        all_issues: List[ValidationIssue] = []

        # Validate designated placeholder itself first
        ph = self.get_designated_placeholder()
        ph_issues, _ = validate_image_file(
            ph,
            asset_id="placeholders/designated_placeholder",
            manifest=self.manifest,
            expected_kind="static",
        )
        all_issues.extend(ph_issues)

        for role in ROLE_IDS:
            for state_id in self.static_state_ids:
                res = self.resolve_static_state(role, state_id, strict=False)
                all_issues.extend(res.validation_issues)
            for inter_id in self.comic_interaction_ids:
                res = self.resolve_comic_interaction(role, inter_id, strict=False)
                all_issues.extend(res.validation_issues)

        if strict and all_issues:
            raise AssetValidationError(all_issues)
        return all_issues
