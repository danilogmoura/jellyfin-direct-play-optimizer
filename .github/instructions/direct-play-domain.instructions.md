---
description: "Domain rules for the Jellyfin Direct Play optimizer: codec/container/profile decisions, subtitle policy, and verification-first discipline. Apply when editing the optimizer or verifier scripts."
applyTo: "**/*.py"
---

# Jellyfin Direct Play — domain rules

These are non-obvious invariants. Respect them unless the user explicitly asks to change the policy.

## Target profile (transcoding disabled)

A file must direct-play on *any* client, so the target is deliberately conservative:

- **Container:** MP4 with `+faststart`.
- **Video:** H.264, profile Baseline/Constrained Baseline/Main/High, **level ≤ 4.1**, `avc1`, `yuv420p`, ≤ 1920×1080, ≤ 30 fps, progressive, SDR (no HDR/Dolby Vision), CFR, not interlaced.
- **Audio:** AAC-**LC** only (HE-AAC is re-encoded to LC), **≤ 2 channels**, 48 kHz. Stereo downmix is intentional: web clients cap channels at the physical count (usually 2), so 5.1 fails to play.
- **Subtitles:** external text `.srt` only. Image subtitles (PGS/VobSub/DVB/XSub) force transcode → never embed; they are flagged for audit only.

## Lightest-path ordering

Always choose the least destructive mode that satisfies the profile: `remux` → `copy video + convert audio` → full re-encode. Never re-encode video when a copy/remux suffices.

## Subtitle policy

- Extract only PT / EN / forced text streams to `.srt`.
- When several PT variants exist, extract a single track by priority
  `pt-br > pt-pt > pt > por > portuguese` (`PORTUGUESE_PRIORITY`).
- The non-forced PT main track is emitted as `<name>.pt.default.srt` (Jellyfin
  `ExternalPathParser` sets `IsDefault=true`, which breaks ties in automatic subtitle
  selection). Sidecars already named `.default` are preserved by `copy_external_subtitles`.
- Forced tracks always extract; the suffix uses the real ISO language code via
  `ISO_LANGUAGE_CODES` (3-letter → 2-letter), falling back to `und` only when the container
  genuinely has no language.

## Verification-first discipline

- Prefer an oracle (`ffprobe -show_streams -of json`, or `verify_direct_play.py` against the live server) over reasoning from memory about a file's properties.
- After any behavioral change, validate against a sample before declaring done. `subprocess.run(..., check=False)` means ffmpeg failures are silent — check the produced artifact exists.

## Constraints

- Stdlib only; no new dependencies.
- Destructive media operations require explicit user confirmation and the exact command shown first.
