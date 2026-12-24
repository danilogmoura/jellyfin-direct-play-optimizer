# Jellyfin Direct Play Optimizer

A Python script that recursively prepares video files to be as close as possible to **Direct Play** on Jellyfin, minimizing (or eliminating) server-side transcoding.

---

## ⚡ Quick reference — defaults today

Running with no flags:

```bash
python jellyfin_direct_play_optimizer.py /path/to/library
```

uses these defaults:

| Setting | Default | Change with |
| --- | --- | --- |
| Decision mode | automatic per file (remux → copy+audio → re-encode) | `--full` forces re-encode; `--analyze`/`--audit` are read-only |
| Encoder | **CPU** (`libx264`) | `--encoder nvenc` for NVIDIA GPU |
| Quality | **CRF 20** | `--crf N` (lower = better/bigger) |
| Animation tuning | **off** | `--animation` (libx264 `-tune animation`; no-op on NVENC) |
| Concurrency | **1 file at a time** | `-j/--jobs N` |
| CPU per job | **all cores** (ffmpeg default) | `--threads N` to cap it (total ≈ jobs × threads) |
| Bitrate ceiling | **12 Mbps** (re-encode above it) | `--max-bitrate-mbps N` |
| Subtitle sync | **on** (if ffsubsync found) | `--no-sync-subtitles` |
| Already-done files | **skipped** (unless source is newer — then reprocessed) | `--overwrite` to force |

The output target profile itself is fixed policy (MP4 + H.264 High ≤ 4.1 + AAC-LC stereo + external `.srt`) — see **Target profile and transcoding** below.

---

## 🎯 Motivation

Jellyfin is great, but playback quality depends heavily on compatibility between the file and the client (TV, phone, browser, etc.). When a file isn't compatible, the server has to **transcode in real time**, which:

- Consumes a lot of CPU/GPU;
- Can cause stuttering, buffering, and quality drops;
- Prevents multiple simultaneous streams on modest servers;
- Generates more heat, more power consumption, and more hardware wear.

The goal of this script is to **pre-process an entire library** so files land on a profile Jellyfin can deliver via **Direct Play** (or, at worst, Direct Stream), with as little transcoding as possible.

On servers where transcoding is **disabled**, there is no "at worst": a file that doesn't match the client's profile won't play at all. The targeting rules exist precisely for that scenario — see the **Target profile and transcoding** section below.

It is designed for **local, batch use** on large folders — series, movies, and animation — and it avoids reprocessing files that are already ready.

---

## ✨ What the script does

For every video found recursively under the root folder:

1. Probes the file with `ffprobe`.
2. Validates the input (duration, streams, tail readability).
3. Picks the **best conversion mode**:
   - **Remux** — swaps the container only, no re-encoding.
   - **Copy video + convert audio** — reuses the video, adjusts only the audio.
   - **Full re-encode** — when nothing is compatible.
4. Extracts compatible subtitles into external `.srt` files — **Portuguese only** (one main track, preferring the non-SDH variant); tracks in any other language are ignored, except **forced** tracks, which are always extracted regardless of language.
5. Copies external subtitles already present in the source folder.
6. Produces a Direct Play–friendly MP4, **preserving chapters** (with their titles) and clearing the container/stream title tags.
7. Validates the output before accepting it (container, codecs, resolution, HDR, etc.).
8. Writes detailed logs.

---

## ⚠️ Target profile and transcoding

The script targets servers running with **transcoding disabled**. With transcoding off, Jellyfin cannot fall back to a transcoded or remuxed stream — anything outside the client's declared profile simply **does not play**. There is no degradation path.

That is why the target is deliberately conservative, and every rule exists to maximize the chance of Direct Play on *any* client:

| Dimension | Target | Why |
| --- | --- | --- |
| Container | MP4 (`+faststart`) | Most widely direct-playable container |
| Video | H.264, Baseline/Constrained Baseline/Main/High, level ≤ 4.1, `avc1`, `yuv420p` | Broadly supported; level 4.1 covers 1080p30 |
| Resolution / fps | ≤ 1920×1080, ≤ 30 fps, progressive, SDR | Avoids HDR / interlaced / framerate incompatibilities |
| Audio | AAC-LC, **≤ 2 channels**, 48 kHz | See note below |
| Subtitles | External text `.srt` only (no embedded streams) | Text subtitles don't require transcoding |

**Why audio is forced to stereo:** Jellyfin decides Direct Play from the **profile declared by the client**, and that profile caps the number of audio channels. The official web client, for instance, limits audio channels to the machine's physical channel count — typically 2 on a stereo setup — regardless of what the file contains. A 5.1 track would therefore fail to play on those clients. The downmix to stereo is intentional: it is the format that direct-plays everywhere.

If every client you use declares 6 channels (native TV/box apps usually do), preserving 5.1 could be revisited — but it was deliberately left out because it trades "plays everywhere" for "plays on surround-capable clients only".

The same reasoning applies to the AAC **profile**: the web client accepts `LC` and rejects `HE-AAC`, so any other AAC profile is re-encoded to LC instead of being copied.

---

## 🧠 How it decides the mode

The script always tries the **lightest possible path**, in this order:

### 1. `remux`

When both video **and** audio are already in formats Jellyfin accepts:

- Source container is already MP4 (or compatible);
- Video: H.264, Baseline/Constrained Baseline/Main/High profile, level ≤ 4.1, `yuv420p`, ≤ 1920×1080, no HDR, not interlaced, CFR, ≤ 30 fps;
- Audio: AAC **LC** (or the profile reported as absent), ≤ 2 channels, 48 kHz.

→ Just repackages. **Fast**, with virtually no quality loss.

### 2. `copy video + convert audio`

When video is compatible but audio is not:

- Video is copied without re-encoding;
- Audio is converted to AAC stereo 48 kHz — including `HE-AAC` / `HE-AACv2` tracks, which the web client rejects (`NotEquals AudioProfile HE-AAC`).

→ Great CPU savings, keeps video quality intact.

### 3. `full re-encode`

When neither video nor audio is compatible:

- Video: re-encoded to H.264, High profile, level 4.1, `yuv420p`, configurable CRF:
  - **CPU (default)** — `libx264` with `-preset fast` and `-tune animation` (when `--animation` is set) or `film`, using `-crf N`;
  - **GPU (opt-in)** — `h264_nvenc` with `-preset p5 -tune hq -rc vbr -cq N -b:v 0`, enabled by `--encoder nvenc` (`--animation` has no effect here — see note below);
- Applies HDR → SDR tonemapping when needed;
- Applies `yadif` deinterlacing when needed;
- Normalizes VFR → CFR;
- Caps framerate at 30 fps and resolution at 1080p;
- Audio: converted to AAC stereo 48 kHz.

> **No automatic fallback:** if `--encoder nvenc` is used and the GPU encode fails (missing driver, no NVENC-capable device, `ffmpeg` built without `h264_nvenc`, unsupported NVENC options, etc.), the file is reported as **failed**. The script detects and explains the reason but does **not** silently switch to CPU — re-run with `--encoder libx264` (or simply omit `--encoder`) to use the CPU.

> **GPU only accelerates the encode:** filters (HDR tonemapping, `yadif`, scaling) still run on the CPU, so the speed-up is partial on files that need them.

> **Choosing the CRF (size vs quality):** the same CRF does not mean the same size. Measured on a 1440×1080 23.976 fps Blu-ray source (full episode projected from a 30 s sample, VMAF against a lossless reference):
>
> | Encoder | Setting | File per 24 min episode | VMAF mean | VMAF p1 | VMAF worst frame | Time per episode |
> | --- | --- | --- | --- | --- | --- | --- |
> | GPU `nvenc` p5/hq | `--crf 22` | ~976 MB | 97.51 | 95.50 | 93.07 | ~2 min |
> | CPU `libx264` fast | `--crf 20` | ~757 MB | 96.83 | 94.38 | 93.41 | ~13-15 min |
> | GPU `nvenc` p5/hq | `--crf 24` | ~731 MB | 97.13 | 94.88 | 91.86 | ~2 min |
> | CPU `libx264` fast | `--crf 22` | ~603 MB | 96.23 | 93.23 | 91.66 | ~11-12 min |
> | GPU `nvenc` p5/hq | `--crf 26` | ~566 MB | 96.66 | 93.78 | 90.03 | ~2 min |
> | CPU `libx264` fast | `--crf 24` | ~472 MB | 95.46 | 91.67 | 89.49 | ~11-12 min |
>
> Two conclusions. **On the average, a tuned NVENC beats libx264 per byte** — CQ 26 produces a smaller file *and* a higher mean VMAF than CRF 22 (and is 6-7× faster). **Where libx264 wins is the worst frames:** at comparable sizes (~730-760 MB) it scores ~1.5 points higher on the 1st percentile, and its best frame floor (93.41 at CRF 20) is above what NVENC reaches even at 976 MB. Worst frames are the ones where banding and blocking become visible, so this is the one axis where the CPU encoder is worth its time. Raise the NVENC CRF for size parity with the source; switch to `libx264` only if you care about dark scenes and gradients.

---

## 📦 Output structure

Assuming the root is `/media/movies`:

```
/media/movies/
├── DirectPlay/                  ← optimized video output
│   └── <same folder structure as source>/
│       ├── movie.mp4
│       └── movie.pt.srt
├── Logs/                        ← per-file logs
│   └── <same folder structure as source>/
│       ├── movie.log
│       └── movie.progress
├── directplay_optimizer.log       ← overall run log
├── directplay_failures.txt        ← failures of the last run (only when there are any)
└── directplay_audit.txt           ← risk conditions found by the last --audit run
```

- Source files are **never modified**.
- Files already converted under `DirectPlay/` are **skipped by default** (use `--overwrite` to reprocess).
- The script ignores its own `DirectPlay/` folder to avoid loops.

---

## 📝 Logs

The script produces **three kinds of logs**, each with a purpose:

### 1. Overall log — `directplay_optimizer.log`

Lives at the root of the input folder. Records the whole run:

- Start and end of processing;
- Every file started, skipped, rejected, or completed;
- Decision taken for each file (remux / copy / re-encode);
- Final summary with decision counts per mode.

Useful for **auditing** and quickly understanding what happened in a large run.

### 2. Per-file log — `Logs/<path>/<name>.log`

Records everything that happened to **one specific file**:

- Input path;
- Chosen mode (`remux`, `copy video + convert audio`, `full re-encode`); when GPU encoding is used, the mode line is annotated as `Modo: recodificacao (nvenc)`;
- Full `ffmpeg` command executed (handy for reproducing manually);
- Failure diagnostics (from `ffprobe`, `ffmpeg`, or validation);
- Total conversion time;
- Reasons for input or output rejection.

This is the most useful log when something goes wrong — the full `ffmpeg` command is right there.

### 3. Progress file — `Logs/<path>/<name>.progress`

A temporary file written by `ffmpeg` itself via `-progress`. It's read in real time to display:

- Percent complete;
- Processed time;
- Speed (`speed`);
- Duplicated frames (`dup`);
- Dropped frames (`drop`).

It's deleted automatically at the end of each conversion.

---

## ✅ Validations

Before accepting a file, the script checks both **input** and **output**.

### Input validation

- Container duration present and valid;
- At least one valid video stream;
- Video duration consistent with the container;
- Reads the last 5 seconds of each video and audio stream (detects truncated or tail-corrupted files).

### Output validation

- Container is MP4;
- Exactly 1 video stream;
- Video is H.264, `yuv420p`;
- Video profile is Baseline, Constrained Baseline, Main or High;
- Video level ≤ 4.1;
- Video codec tag is `avc1`;
- Resolution ≤ 1920×1080;
- Framerate ≤ 30 fps;
- No HDR metadata;
- Not interlaced;
- Audio is AAC, ≤ 2 channels, 48 kHz;
- Minimum size of 1 MiB (avoids empty/truncated outputs);
- No dangling chapter track reference (`Referenced QT chapter track not found`).

On the last point: the script keeps the source metadata so that `ffmpeg` writes a **valid QuickTime chapter track**. Stripping every metadata tag (`-map_metadata -1`) makes the muxer skip the chapter track while still writing a `tref/chap` pointer to a track that does not exist — a structurally broken MP4 that some players refuse to seek in. Titles are cleared individually instead (`-metadata title=`, `-metadata:s:v:0 title=`).

If the output fails validation, it is **discarded** and the reason is logged.

---

## 🚀 Usage

### Requirements

- Python 3.9+;
- `ffmpeg` and `ffprobe` available on `PATH`.
- For GPU encoding (`--encoder nvenc`): an NVIDIA GPU with a recent driver **and** an `ffmpeg` build that includes `h264_nvenc`.

### Basic command

```bash
python jellyfin_direct_play_optimizer.py /path/to/library
```

The default encoder is the CPU (`libx264`). Pass `--encoder nvenc` to encode on the GPU.

### Options

| Option | Description |
| --- | --- |
| `path` | Root input folder (default: `.`). |
| `--crf N` | H.264 CRF, from 0 to 51 (default: `20`). |
| `--analyze` | Analyze and show the decision only, without converting. |
| `--full` | Force **full re-encode** for every file. |
| `--audit` | Scan the library and report the risk conditions found, **without converting anything**. |
| `--overwrite` | Reprocess files that already have output under `DirectPlay/`. |
| `--retry-failed` | Reprocess only the files that failed in the previous run. |
| `--encoder {libx264,nvenc}` | Video encoder: `libx264` (CPU, default) or `nvenc` (NVIDIA GPU). |
| `-j N`, `--jobs N` | Process **N files concurrently** (default: `1`, sequential). Each file is an independent `ffmpeg` job. |
| `--threads N` | Max CPU threads **per ffmpeg process** (default: `0` = all cores). Total CPU ≈ `jobs × threads`. This actually limits CPU; OS "low priority" does not. |
| `--animation` | Treat every file in the run as cartoon/anime → `-tune animation` on libx264. No filename heuristic; no effect on NVENC. |

`--analyze`, `--full`, and `--audit` are mutually exclusive. `--encoder` applies only to **full re-encode**; `remux` and `copy video + convert audio` never re-encode the video file.

### Audit mode (`--audit`)

A **read-only scan**: it runs `ffprobe` on every source and reports what stands in the way of Direct Play. Nothing is converted, no output folder is created, and there is no input validation, so it is fast and safe to run over a whole library.

```bash
python jellyfin_direct_play_optimizer.py /media/movies --audit
```

The console shows, and `directplay_audit.txt` records, in this order:

- **What the script would do** with each file: `nothing (already compatible)`, `copy video + convert audio`, or `full re-encode` — so you know how much work a real run would do;
- **Risk conditions** found in the sources, with the number of affected files and up to 10 example paths each;
- Files that **could not be probed at all** (corrupt or unsupported).

The conditions are not mutually exclusive — a single file usually triggers several:

| Condition | Why it matters |
| --- | --- |
| container not MP4 | A remux solves it, no re-encoding needed. |
| video not H.264 | Requires a full re-encode. |
| video profile outside Baseline / Constrained Baseline / Main / High | Rejected by the clients. |
| video level above 4.1 | Rejected by the clients. |
| pixel format other than `yuv420p` | Rejected by several clients. |
| resolution above 1080p | Above the target profile. |
| frame rate above 30 fps | Above the target profile. |
| variable frame rate (VFR) | Audio/video desync on Direct Play. |
| interlaced video | Requires deinterlacing (`yadif`). |
| HDR / Dolby Vision | Requires tone mapping to reach the SDR target. |
| anamorphic video (SAR other than 1:1) | Clients that ignore the sample aspect ratio show wrong proportions. **Reported but not fixed** (see *Known limitations*). |
| audio not AAC | Re-encoded to AAC-LC. |
| audio with more than 2 channels | Downmixed to stereo (intentional). |
| audio sample rate other than 48 kHz | Re-encoded to 48 kHz. |
| HE-AAC audio profile | The web client declares `NotEquals AudioProfile HE-AAC`, so the track is re-encoded to AAC-LC instead of being copied. |
| image-based subtitles (PGS/VobSub) | Unusable without transcoding, so they are dropped. |

Most of these conditions are handled automatically by the conversion modes. The only one marked as *not fixed* — anamorphic video — means the script keeps the source as is, and Jellyfin may fall back to transcoding for it if the permission is enabled.

### Run summary and retrying failures

When a run ends, the script prints a summary with the outcome of every file — converted, skipped (output already existed), analyzed, rejected in validation, and failed — and writes the same counts to the overall log.

If anything failed, up to 20 relative paths are printed and all of them are saved to `directplay_failures.txt` at the root of the input folder, so they can be retried with:

```bash
python jellyfin_direct_play_optimizer.py /media/movies --retry-failed
```

The file is rewritten on every run that has failures and removed when a run finishes with none, so `--retry-failed` always points at the most recent failures. `--analyze` never removes it (handy to inspect the problem files first).

For backward compatibility, a list written by an older version as `directplay_falhas.txt` is still read when `directplay_failures.txt` does not exist.

### Examples

**Audit the library first — nothing is converted, the risks are just listed:**

```bash
python jellyfin_direct_play_optimizer.py /media/movies --audit
```

**Just analyze the library before touching anything:**

```bash
python jellyfin_direct_play_optimizer.py /media/movies --analyze
```

### Recommended balanced presets (measured)

Tuned so the machine stays usable during conversion. Numbers below are wall-time for a fixed
3-clip heavy suite (HEVC8 + HEVC10-PGS + AV1) on an 8-vCPU Ryzen 3700X + RTX 3070, Windows FFmpeg 9.0.1.

**GPU — fastest and lightest on CPU (use this by default):**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --encoder nvenc --crf 22 -j 2 --threads 2
```

~35 s for the suite using only ~4 of 8 cores. Measured: raising `-j` made it *slower* (single NVENC block serializes), so `-j 2 --threads 2` is the sweet spot.

**CPU — smaller files, still leaves headroom:**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --encoder libx264 --crf 20 -j 2 --threads 3
```

~109 s using ~6 cores (2 free). Output files are noticeably smaller than NVENC at similar quality; use when storage/bitrate matters more than time.

> Rule of thumb: total CPU threads ≈ `--jobs × --threads`. Keep that product below your core count to stay responsive. On GPU, prefer fewer jobs (`-j 2`) — the encoder is a shared resource.

**Run in hybrid mode (automatic remux / copy / re-encode on CPU):**

```bash
python jellyfin_direct_play_optimizer.py /media/shows
```

**Force full re-encode with a higher CRF (smaller files):**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --full --crf 23
```

**Force full re-encode on the GPU (NVENC):**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --full --encoder nvenc
```

**Force full re-encode explicitly on the CPU:**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --full --encoder libx264
```

**Reprocess everything, overwriting old outputs:**

```bash
python jellyfin_direct_play_optimizer.py /media/shows --overwrite
```

**Process several files at once (batch throughput):**

```bash
python jellyfin_direct_play_optimizer.py /media/movies --jobs 4
```

Useful when most files take the `remux` / `copy video + convert audio` path (I/O-bound). For full re-encodes, keep `--jobs` low — each `libx264` run already uses many threads.

---

## 🧪 Test-matrix helper: `scripts/scan_formats.py`

A read-only discovery tool for building a representative test set. It probes every video under one or more roots, classifies each by the **real** decision the optimizer would make (`remux` / `copy_audio` / `reencode`) using the same predicates as the main script, groups them by format signature (codec/profile/pix_fmt/channels/container/subtitles), and reports the **smallest file of each group**. That gives you a minimal matrix covering every distinct case in your library without copying whole movies.

```bash
# Find the smallest example of each format case across two libraries, skipping Downloads
python scripts/scan_formats.py D:/Videos F:/media --ignore F:/media/Downloads
```

Requires `ffprobe` on `PATH`. It never moves, renames or converts anything.

### `scripts/make_test_clips.py` — lightweight test clips

Instead of copying whole movies to test rare codecs, this cuts short **stream-copy** clips (`-ss/-t -c copy`, no re-encode) straight from your originals. Each clip keeps the source codec/subtitles, so a 90-second file exercises AV1/MPEG2/DTS/FLAC/Opus/PGS cases in seconds of encode time.

```bash
# Generate the known demo cases for this machine into a dated folder
python scripts/make_test_clips.py --dest E:/directplay-project/clips --demo --duration 90
```

Accepts a JSON list of `{label, src, start}` instead of `--demo`. Read-only on sources; writes only under `--dest`.

### `scripts/bench_hwaccel.py` — measure GPU-decode gain

Answers whether adding `-hwaccel cuda` decoding is worth it. Runs CPU vs GPU decode twice each and compares only the **stable (second) sample**, because the first suffers from GPU clock warmup (it produced a misleading 4.7% once, then 0.1%).

```bash
python scripts/bench_hwaccel.py "E:\path\to\hevc_sample.mkv" --duration 60
```

Only treat the result as real if the gain is consistently >5–10%.

### `scripts/verify_outputs.py` — validate a DirectPlay tree

Walks a `DirectPlay/` folder, ffprobes every MP4 and checks it against the target profile (H.264, yuv420p, level ≤ 4.1, AAC ≤ 2 channels, **no embedded subtitle stream**), then writes a dated report.

```bash
python scripts/verify_outputs.py E:/directplay-project/clips_win --out E:/directplay-project/artifacts
```

Exit code is non-zero if any file deviates, so it doubles as a CI-style gate after a batch run.

### `scripts/make_synthetic_cases.py` — force uncovered filter branches

Generates small synthetic clips that each trigger a specific code path the real library may not contain (HDR→SDR tonemap, interlaced→yadif deinterlace, full-range conversion, anamorphic SAR). Uses noise so outputs don't collapse under the 1 MiB guard, and includes an audio track so the result is profile-complete.

```bash
python scripts/make_synthetic_cases.py --dest E:/directplay-project/synth
# then convert + verify:
python jellyfin_direct_play_optimizer.py E:/directplay-project/synth --encoder libx264 --crf 20
python scripts/verify_outputs.py E:/directplay-project/synth
```

---

## 🔎 Verifying Direct Play

The repository ships a second script, `verify_direct_play.py`, that asks the server what it is **actually doing** for each active session, so you can confirm that a converted file really plays as Direct Play. It is **read-only**: it only calls `GET /Sessions` and never touches your files or the library.

**Why it matters:** `validate_output` checks the file against the target profile, but the final decision belongs to the profile the **client** declares. A file that passes validation can still be remuxed (Direct Stream) or transcoded — and with transcoding enabled the server will not fail loudly, it will silently re-encode on the CPU. Only the live session shows the truth.

### Requirements

- An API key created in **Jellyfin Dashboard → API Keys**;
- the key exported as `JELLYFIN_API_KEY` (never hardcode it, never commit it);
- optional: `JELLYFIN_URL` to avoid repeating `--url`.

### Usage

Start playback on the client **first**, then run:

```powershell
$env:JELLYFIN_API_KEY = "..."
python verify_direct_play.py --url http://192.168.1.239:8096 --once
```

| Option | Description |
| --- | --- |
| `--url URL` | Server base URL (default: `JELLYFIN_URL` env var or `http://localhost:8096`). |
| `--once` | Read once and exit. |
| `--interval N` | Delay between reads in continuous mode (default: `5`). |
| `--json` | Print the raw session JSON (debugging). |

Without `--once` it keeps watching, printing a report only when something changes, plus a line when a session ends.

### Reading the output

```
DIRECT PLAY
    client  : Jellyfin Web (Chrome)  user: demo
    item    : Movie (2024)
    file    : /media/movies/DirectPlay/Movie (2024)/movie.mp4
    source  : container=mp4 video=videofile
    server  : SupportsDirectPlay=True SupportsDirectStream=True
    position: 00:12:41
```

- `DIRECT PLAY` — the goal: the client plays the file as is;
- `DIRECT STREAM (server-side remux)` — the server is repackaging the file (usually because of the audio track); no re-encoding, but not Direct Play;
- `TRANSCODE` — the server is re-encoding. The `REASONS:` list shows why, in plain language, for example `AudioProfileNotSupported (unsupported audio profile (e.g. HE-AAC))`.

### When to use it

1. **After converting a folder** — play one converted file and confirm it reports `DIRECT PLAY`;
2. **When playback works but the server is under load** — check whether the file is being remuxed or transcoded behind the scenes;
3. **When a file refuses to play** — the `REASONS:` list points at the dimension to fix. This closes the loop with `--audit`: the audit is offline and preventive, this script is online and confirmatory.

---

## 🎬 Subtitles

- **Embedded** subtitles in PT, or flagged as *forced* (any language), are extracted as `.srt` next to the MP4, named like:

  ```
  movie.pt.forced.srt
  movie.pt.default.srt
  ```

  Subtitle extraction is validated: a track only counts as "covered" when ffmpeg actually produced a readable `.srt` (with cues). A failed extraction never suppresses the sidecars from the source folder.

- **External** subtitles in the source folder are only copied if their name indicates:
  - PT language (`pt`, `pt-BR`, `por`, `pob`, `portuguese`, …); or
  - Being *forced* (any language).
- Sidecars in other languages (e.g. `movie.en.srt`) and bare `movie.srt` (no language tag — release groups ship English ones) are **ignored**.
- The name must also be the **video name followed by a separator** (`.`, `-`, `_` or space): `Movie 2024 1080p.pt.srt` is copied for `Movie.mkv`, while `Movie2.pt.srt` (a different video) is ignored.
- No subtitle is embedded into the MP4: the goal is Direct Play + external subtitle.

---

## ⚠️ Known limitations

- The target profile is **conservative** (H.264 High @ 4.1, 1080p, 30 fps, AAC stereo). This maximizes compatibility but may reduce quality for very high-quality sources.
- **Audio is always downmixed to AAC stereo** (≤ 2 channels). Multi-channel sources lose their surround layout on purpose: with transcoding disabled, a 5.1 track would not play on clients that cap audio at 2 channels. 5.1 output is not an option today.
- **Image-based subtitles (PGS/VobSub) are not usable**: burning them in would require transcoding. Only text subtitles are extracted, as external `.srt`.
- **Anamorphic video (SAR other than 1:1) is copied as is**: it is treated as Direct-Play compatible, but clients that ignore the sample aspect ratio may show wrong proportions. `--audit` flags these files so you can decide case by case.
- **Doesn't handle HDR10+ / dynamic Dolby Vision perfectly**: applies static Mobius tonemapping to SDR.
- **Doesn't handle multiple angles, interactive tracks, or complex chapters**.
- Animation/cartoon handling is **explicit**: pass `--animation` to apply `-tune animation` on the CPU encoder for a folder of cartoons/anime. There is **no filename or folder heuristic** anymore — you decide per run. On NVENC the flag is intentionally a no-op: measured on a 1080p cartoon, spatial/temporal AQ tuning cost **+38% bitrate with slightly *lower* SSIM**, so it was not worth shipping.
- **Skip is mtime-based**: a file with existing output is skipped only if the output is at least as recent as the source; if the source was edited/re-created afterwards (newer mtime), it is reprocessed automatically instead of serving a stale video. Use `--overwrite` to force reprocessing regardless.
- **Parallelism is opt-in**: by default it processes one file at a time (`--jobs 1`). Pass `-j/--jobs N` to run N files concurrently and use more cores on a batch. Remux/copy jobs are I/O-bound and parallelize well; full re-encodes already use many threads per file, so values above the physical core count rarely help. Shared state (root log, counters, console output) is guarded by a reentrant lock, so logs never interleave.
- GPU encoding (`--encoder nvenc`) has no automatic CPU fallback: if it fails, the file is reported as failed and must be re-run with `--encoder libx264`.
- **Some clients cannot seek in copied streams — the video has to be re-encoded for them.** Verified on an LG webOS TV with Blu-ray sources (H.264 High @ 4.1, 1440×1080, 23.976 fps, 1 ms-quantized Matroska timestamps): the MKV original seeks fine, `remux` / `copy video + convert audio` outputs play but **stop dead on any seek or resume**, and `full re-encode` works. The file itself is correct — the browser seeks the same file without any problem, Jellyfin reports Direct Play, the keyframes are all IDR, the audio/video timelines match within 10 ms and there are no gaps. Two container-level fixes were tried and **neither** helped: rewriting the video sample table to a uniform CFR grid (`stts` with a single entry, `time_base` 1/24000, decoded frames bit-identical to the source) and removing the edit-list offset. The trigger is inside the copied bitstream, so the only reliable path for such clients is `--full` (with `--crf 26` for size parity). `--audit` tells you in advance which of your files would take the copy path.

---

## 📄 License

This project is released under the **MIT License** — one of the most permissive licenses available. You can use, copy, modify, merge, publish, distribute, sublicense, and **sell** copies of the software, as long as you keep the copyright notice and license text.

If you want to waive **all** rights and release it into the public domain, an even more permissive alternative is the **Unlicense** or **CC0 1.0**. Either works; MIT is the most widely recognized.

See the `LICENSE` file for the full text.
