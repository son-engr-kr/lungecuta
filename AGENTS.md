# Working on lungecuta

Instructions for any agent working in this repository. Read this file first; it holds
what the design documents assume you already know.

**Then read `AGENTS.local.md` if it exists next to this file.** It is gitignored and
exists only on the maintainer's machine: the environment, where the sample media and the
related private repositories are, and which sample each Phase 0 test uses. Without it,
the Phase 0 media tests need samples of your own (see Conventions).

## Where things stand

- Decisions D1 to D15 are made (D10, the licence: MIT and Pickapicka's rules for model
  weights; D15, the rules written with M1 to M7's first parts, confirmed 2026-10-13); the
  rules D12 and the open decisions below mark *proposed* await the user's confirmation.
- **Phase 0's code is written (tasks 1 to 7)**: the package, `lungecuta init`, `lungecuta schema`, the
  tick unit and the time literals (`ticks.py`, `literals.py`); `lungecuta detect`, `lungecuta root`,
  `lungecuta relink` and `lungecuta import` with the decoder check, the proxy and its parity test (the
  proxy built from lungecuta's own decode); `lungecuta still`, `lungecuta sheet`
  and `lungecuta scope` for one clip (`still.py`, `sheet.py`, `scope.py`, `geometry.py`,
  `images.py`); music import with its WAV and beat map, and `lungecuta beats` (`music.py`,
  `beats.py`); the Phase 0 comp format, `lungecuta validate` and `lungecuta fcpxml` (`schema/comp.py`,
  `comp/`, `fcpxml.py`, `validate.py`); `lungecuta graphic`, `lungecuta patch-card` and `lungecuta patches`
  (`graphics.py`, `patches.py`). Frames are decoded from the decoder's own planes: chroma
  upsampled by linear interpolation where the stream says it sits, then ITU-T H.273, in
  numpy; ffmpeg's scale filter is not used to decode, since it was found off by a gain and
  inconsistent in its bit depth conversion (`decode.py`, `bench/swscale_range.py`).
  The proxy format and its gate are *provisional* (lossless FFV1 4:4:4; see open
  decisions).
- **Phase 1's spike is measured** (`bench/spike/`, 2026-10-13): latency, cache refill,
  on-screen colour and graphics parity meet their criteria on CPU OpenColorIO with PyAV
  reading the proxy; colour against Resolve and data levels per body need a chart and
  the cameras, and are the person's. The user asked on 2026-10-13 to carry on to the end
  rather than stop at each gate, so M0 to M2 work continues while those wait; nothing
  claims a milestone's exit criteria until they are met.
- **M2 has started**: `lungecuta render` renders Phase 0's comp format (one picture track of cuts
  at constant speed, music) to `master-prores-hq`, `web-h264`, `web-hevc10` or `prores-4444-alpha`
  (straight alpha, no audio) with a version manifest,
  and `lungecuta verify` checks a render against its comp (`compose.py`, `mixdown.py`, `render.py`, `encode.py`,
  `verify.py`), with layer transforms and eased keyframes (`keyframes.py`, `geometry.py`),
  overlapping layers composited in stack order, graphics layers as top overlays (also
  written to FCPXML as ProRes 4444), a master loudness other than the preset's (`--loudness`), picture effects on the comp (`fx.py`: grain, vignette, halation, RGB split, datamosh, beat envelopes), frames rendered several at a time, time remap keys
  (eased, forwards or backwards; to FCPXML as a time map) and `nearest` and `blend`
  retiming (blends in linear light), and the master audio chain (`audio.py`: high-pass,
  loudness to the preset's target, true-peak limiter, the ceiling held in the delivered
  AAC; `lungecuta verify` checks loudness and true peak by EBU R 128's tolerance). M1's clip
  grade is written too (`grade.py`: OCIO's primary grade with its controls in DI code
  values, ASC CDL, LUTs with declared spaces, on a footage layer's `grade`, as a list or a
  node graph whose nodes take windows and an HSL qualifier in OCIO's HSY), and M2's
  minimal style instance (`schema/style.py`: linked speed and scale tracks from
  `styles/`, the speed integrated exactly; `lungecuta op style`), and looks (styles holding a
  grade, linked from a node: `lungecuta op look`), and motion blur of a layer's own movement
  over its shutter (`motion_blur.shutter_deg`), and of what moves in the footage by averaging
  its frames (`motion_blur.footage`), and `flow` retiming (macOS's frame-rate conversion, D18).
  Not written yet: the vector blur of motion inside footage, parallel nodes, FCPXML transforms.
  Graphics under footage render through the inverse output view; the editor does not draw them yet.
- **M3 has started**: `lungecuta serve` opens the editor (`server.py`, `editor.py`,
  `preview.py`, `journal.py`, `web/`): the viewer on proxies through PyAV, the timeline with the beat
  grid, layers packed into tracks with each shot's first frame,
  markers, audio waveforms and a range marked with I and O (which the agent sees),
  playback against the audio output clock, move, trim, split and ripple delete by drag and
  keys through `lungecuta op`'s functions, the journal with undo, redo and
  `lungecuta changes`, file watching, graphics drawn live from a sandboxed origin, the
  inspector (transform keys and eases, time remap, styles, the primary grade) and the
  graph editor (speed, source time, position, scale, opacity, rotation and gain, their
  keys dragged, and the speed graph's segments), each edit an `lungecuta op` operation
  (`key`, `unkey`, `set`, `remap`, `speed`, `style`, `grade`, `masks`, `transition`), and
  scopes of the frame on screen (on the proxy). Not written yet: the colour page's node
  graph.
- **The agent sees a comp without rendering it**: `lungecuta still COMP --at P`, `lungecuta sheet COMP
  --every b:1` and `lungecuta scope COMP --at P` show the frame the render delivers, labelled with
  its beat and the layers on screen (`look.py`). `lungecuta init` writes a project's own
  `AGENTS.md` and `CLAUDE.md`, the guide Codex and Claude Code read there, and
  `lungecuta guide --write` updates it (`guide.py`); keep it in step with the CLI, which
  `tests/test_guide.py` checks. `lungecuta status` describes a project, `lungecuta commands` the CLI as
  JSON, and `lungecuta mcp` serves every command as an MCP tool (`mcp_server.py`), started for
  Claude Code by the project's `.mcp.json` and for Codex by its `.codex/config.toml`.
- **ffmpeg is one pinned build** (2026-10-14, the user's choice): FFmpeg 9.0.2 from
  Martin Riedl's static macOS arm64 release, fetched on first use into
  `~/Library/Caches/lungecuta/` and checked by SHA-256 (`tools.py`); ffmpeg on the PATH is
  never used. `lungecuta setup` fetches it, Playwright's headless Chromium and the beat
  model ahead; `lungecuta doctor` checks the machine (`runtime.py`). Its decodes of the
  S-Log3 and HLG samples are identical to Homebrew 8.1's, frame for frame; the music
  sample's MP3 decodes differently by at most 7.2e-7 (`bench/ffmpeg_builds.py`).
- **A person who does not program starts with one sentence** to Claude Code or Codex,
  asking it to install lungecuta from the repository's URL: the README's "Installing, for
  the agent" gives each step and its check, and `lungecuta setup` writes the lungecuta skill
  (`skill.py`) into `~/.claude/skills/` and `~/.agents/skills/`, which takes the agent to a
  first project; keep it in step with the CLI, which `tests/test_skill.py` checks.
- **A clip is stabilized, or its rolling shutter corrected**, by `lungecuta stabilize`
  (`stabilize.py`, `gyroflow.py`): the pinned Gyroflow 1.6.3, run as a subprocess on a link
  to the original, writes a clip into the project's cache (lossless H.264 by default),
  imported as derived media of the original with its decisions; what Gyroflow changes was
  measured (`bench/gyroflow_check.py`, `bench/RESULTS.md`).
- **DJI clips are decided from the MP4's own tags** (`dji.py`, `detect.py`, D17): the
  Osmo Pocket 4P's `com.dji.camera.ColorGammaSxS` maps `D-Log` to OCIO's `D-Log D-Gamut`
  and `D-Log2` to `D-Log2 D-Gamut2`, a colour space lungecuta adds to the OCIO config from
  DJI's own published ACES transform (`camera_spaces.py`; DJI's constants digit for digit,
  checked in `bench/dji_check.py`). The lens of every frame is read from the MP4's debug
  stream into the record's `lenses` (a D-Log clip can zoom onto the 60 mm camera and back),
  and `lungecuta lint` warns of a shot across a change (`one_lens`). `lungecuta import`
  refuses DJI's `.LRF` preview copies and macOS's `._` files (`bench/dji_files.py`).
- **lungecuta's own renders import decided** `display`, known by the manifest beside them, when
  rendered for the project's display and view; a clip left out of the edit is marked by
  `lungecuta exclude` (`media.py`, 02-media.md, Ingest).
- **An undecided clip is decided by the person**: `lungecuta decide KEY --colour SPACE --note
  TEXT` (`media.py`) records their word (a config space, or `display` for display-referred
  video such as a screen recording) with the evidence it was undecided with, and runs the
  proxy's parity test with it (`tests/test_decide.py`).
- **Graphics captures are kept and made in parallel** (`overlays.py`, 2026-11-25): every
  page time a render, still, sheet or check shows is captured first, the missing ones by
  four Chromiums at once, into `cache/lungecuta/graphics/`, by page, params and every file
  the page loaded; a page that throws stops at once with its error and console. A render
  whose picture is unchanged (the manifest's `picture`) keeps its video and delivers only
  the new sound (`render.py`, `--picture-from`, `--again`). `import --colour/--note`,
  `import --refresh`, `new-comp --replace`, `rm-comp`, `op place --gain/--fade-in/--fade-out`
  and `added` in every op's result save the repeated calls an agent made
  (`bench/graphics_capture.py`).
- **The output view and its inverse run on the GPU** (`metal.py`, 2026-11-27): OCIO's own
  Metal shader for them, its 1D tables read as buffers, compiled through PyTorch's MPS
  backend, about 6 ms a 1080p frame against 400 to 460 ms on one CPU thread; a render's
  frames came out 10 times faster on one worker and 6.5 at 15 (`bench/ocio_gpu.py`,
  `bench/render_scaling.py`). Everything else in colour stays on the CPU, as do the HDR
  displays' curves.
- **A draft renders from the proxies** (`--preset draft-h264`, 2026-11-27): the editor's
  preview chain at the preview size, graphics captured at its scale, at most 30 frames a
  second, VideoToolbox H.264 at the setting measured in `bench/draft_quality.py`;
  `lungecuta verify` refuses it (08-deliver.md, Drafts).
- **The editor works from another machine** (2026-11-27): the graphics origin listens on
  the editor's address, frames go as JPEG to an editor not on loopback, and only the
  graphics pages near the playhead are open (06-editing.md, The editor from another machine).
- **A render fits a size budget** (`--max-size 10MiB --height 720`, 2026-11-27): the preset's
  encode if it fits, else x264's two passes, lowered by the measured excess; `verify` takes
  both options (08-deliver.md, A size budget).
- **An agent has techniques, notes, the person's taste and measured eyes** (2026-12-22,
  [docs/design/11-craft.md](docs/design/11-craft.md), D18 and D19). 47 techniques are data
  (`src/lungecuta/data/techniques/`, `techniques.py`, `arithmetic.py`), found by
  `lungecuta techniques` and put on by `lungecuta op technique` as one batch edit; notes on
  deciding are Markdown (`data/craft/`, `lungecuta craft`), and `taste.md` is what the person
  likes (`lungecuta taste`). `lungecuta subject`, `moments`, `study` and `review` measure a
  frame, a clip, a finished video and an edit (`seeing.py`, `moments.py`, `shots.py`,
  `study.py`, `measures.py`, `wording.py`, `review.py`). The engine gained for them mattes from
  macOS's Vision (`mattes.py`, `apple.py`), added light, mirrored edges, held pictures, position
  and exposure tracks, several styles a layer and the `cut` anchor. Tests put every technique on
  a comp and check that notes name only commands, parameters and sources there are
  (`tests/test_techniques.py`, `tests/test_technique_cards.py`, `tests/test_craft.py`): keep
  them when either changes. What a cut is, to a viewer, is one module (`pictures.py`), asked by
  `review`, `lint`, `audio-check`, `op sfx --on cuts` and the techniques. A card may come from
  anyone, so what it names and works out is bounded (`schema/technique.py`, `arithmetic.py`,
  `tests/test_card_limits.py`).
- **The time an edit takes is logged**: every lungecuta command run in a project, with its
  time, duration, parameters and outcome (`activity.py`, `cache/lungecuta/commands.jsonl`), and
  `lungecuta stages` turns that and the editor's journal into minutes by stage, for Phase 0's
  exit criterion (`stages.py`; the counting rule is *proposed*).
- **M5 and M7 have started**: transitions (`dissolve`, `dip`, `fade_in`, `fade_out` in
  the working space, `lungecuta op transition`), precomps (`comp` layers, recursive, composited
  in the working space), layer rotation, masks (rectangles and ellipses, feathered,
  `lungecuta op masks`), audio layer gain in dB with keys and fades, `lungecuta audio-check` (cut
  offsets to beats and to onsets by SuperFlux, `onsets.py`; RMS per half beat), `lungecuta lint`
  (five of the review rules), `lungecuta flash`, `lungecuta diff` and `lungecuta licence`.
- **A voice-over is said on the machine** by `lungecuta voice` (`voice.py`, D16): Kokoro-82M
  v1.0 (Apache-2.0) as kokoro-onnx's ONNX export, run by onnxruntime on the CPU with its
  telemetry off, text read by misaki with no espeak-ng fallback (GPL-3.0), each line a
  sound whose record holds its phonemes and every token's samples from the model's
  durations; the `speech` anchor puts a line's first word on its start, and
  `lungecuta op captions --voices` captions what the layers say. The music is ducked under every line
  (`lungecuta op duck --under-voices`) or set some LU under the voice (`lungecuta op bed`). English voices only;
  the model has no Korean voice. Measured in `bench/voice_check.py`.
- **Two edits made as an agent makes one** run end to end on the samples
  (`bench/dry_run.sh`, `bench/dry_run2.sh`; their stage times in `bench/RESULTS.md`): a cut
  built one `lungecuta op place COMP KEY --at P --for SPAN --source T` (or `--to P`) per shot,
  splits, slips, styles, looks, a dissolve, a title by `lungecuta op graphic`, sounds by
  `lungecuta op sfx`, a remap ramp, then lint, audio-check, sheet, render, verify and flash. What
  they tripped over is fixed and tested. Import, render, verify and sheet were profiled
  and made faster with outputs identical (`bench/import_cost.py`, `render_stages.py`,
  `verify_cost.py`).
- **What Phase 0 still needs is the person:** the Resolve checks in
  [docs/research/phase0-resolve-checks.md](docs/research/phase0-resolve-checks.md)
  (markers, in points against timecode, speed, the float WAV, the graphics card), and the
  real edit with its time recorded by stage, which is the exit criterion.
- The next work is **Phase 0** in [docs/design/10-roadmap.md](docs/design/10-roadmap.md),
  broken into tasks below. Phase 0's media code (time literals, detection, import,
  proxies, stills) is production code written to M0's standards, and M0 later continues
  it; everything else in M0 and later milestones waits until Phase 1 has met its exit
  criteria.
- "M0's standards" means: covered by tests, typed with pydantic where it touches the
  project files, no fallbacks, and every behaviour that was decided written down in
  `docs/design/` in the same change.
- What was decided is in [docs/design/decisions.md](docs/design/decisions.md); the review
  that corrected the first draft is in
  [docs/research/design-review-2026-10-10.md](docs/research/design-review-2026-10-10.md),
  and the second review, with the findings still open, is
  [docs/research/design-review-2026-10-11.md](docs/research/design-review-2026-10-11.md).
  When something is not written down, ask rather than infer.
- Read in this order: [README.md](README.md),
  [docs/design/00-overview.md](docs/design/00-overview.md),
  [docs/design/10-roadmap.md](docs/design/10-roadmap.md),
  [docs/design/decisions.md](docs/design/decisions.md), then the topic documents a task
  touches, and [bench/RESULTS.md](bench/RESULTS.md) for every number.

## Rules

These come from the user and from mistakes already made in this project. They are not
optional.

- **Research before computing.** Primary sources first (vendor white papers, ITU, OCIO
  docs). An implementation is a secondary source.
- **Never invent a constant.** If a curve, gamut or threshold is not published or
  measured, say so and stop. DJI D-Log M is applied only through DJI's own LUT for this
  reason; D-Log 2 waited for DJI's own transform, which is now what defines it.
- **Label what is unverified.** Write which part of a claim is verified and which is not.
- **Every number has a script.** A measurement lives in `bench/` with the command that
  produced it, and its result in `bench/RESULTS.md` with machine, versions and date.
  Numbers measured elsewhere are quoted with their origin (the last section of
  `bench/RESULTS.md`, where a private origin is labelled as such) and re-measured here
  before a decision rests on one.
- **A benchmark checks its output.** Count the frames that came out and compare hashes
  before quoting a speed. The first draft of this design reported a decoder that dropped
  12 of 705 frames as merely "slower" (D9).
- **Fail fast.** No generic `try`/`except`, no fallback logic, `assert` for validation, no
  silent sanitizing. A clip whose colour space cannot be identified is imported as
  **undecided**, with the evidence found, and nothing can use it until it is decided; it is
  never given a guessed colour space.
- **Python through uv.** Python 3.12 or later in the project venv, never system Python.
  One-off scripts: `uv run --with <pkg> python ...` or a PEP 723 header, as in `bench/`.
- **English** in code, comments, documents and commit messages. **No em dash character**
  anywhere; use a colon, comma or parentheses.
- **Commits**: conventional messages, no AI attribution or signatures. **Do not commit or
  push unless the user asks.**
- **Committed files hold nothing personal.** The repository is public. No absolute
  paths, no names of sample files or their folders, nothing copied from private
  repositories. Refer to those by role ("the existing ingest scripts", "the S-Log3
  sample", "past projects P1 to P4"); the details belong in `AGENTS.local.md` or
  `docs/research/private/`, both gitignored. Before staging, grep what is about to be
  committed.
- **Project files never execute Python** (expressions and graphics code run in sandboxes,
  [docs/design/09-agent-interface.md](docs/design/09-agent-interface.md#sandboxing)).
- Footage and sample media are read in place and never copied into the repository.

## Conventions to follow, so they need not be decided again

Taken from [Pickapicka](https://github.com/son-engr-kr/pickapicka), the user's photo
editor:

- `pyproject.toml` with `requires-python = ">=3.12"`, build backend `uv_build`, code under
  `src/lungecuta/`, author Hyoungseo Son, MIT (`license = { file = "LICENSE" }`, D10).
- Model weights as Pickapicka takes them (D10): permissive code and weights on the default
  path, anything narrower an opt-in download that shows its terms, files fetched on first
  use and pinned by size and SHA-256, never committed.
- CLI with click; entry point `lungecuta = "lungecuta.cli:main"`.
- Tests with pytest in a `dev` dependency group, run as `uv run pytest tests/`.
- Dependencies at their current releases, pinned by `uv.lock`.

Decided in this repository rather than taken from Pickapicka:

- Schemas as pydantic models, with the generated JSON Schema committed under `schema/`
  ([docs/design/03-project-format.md](docs/design/03-project-format.md)).
- Tests that fetch a published document (Apple's FCPXML DTD) carry the marker `network`
  and run with `uv run pytest -m network`; the DTD is fetched, never committed.
- Tests of the commands that look at frames run on small ProRes clips that
  `tests/clips.py` makes with ffmpeg, with media records written by hand, so
  `uv run pytest tests/` covers them without samples.
- **Tests that need sample media** carry the pytest marker `media` and read the directory
  named by the environment variable `LUNGECUTA_SAMPLES`. Each test names the file it
  needs by a path relative to that directory, set in one place (a test fixture), so the
  committed tests name no sample. `uv run pytest tests/` runs the rest;
  `uv run pytest -m media` runs them, and a missing variable or file is a test failure,
  not a skip. The relative path of each role's file (`slog3`, `hlg`, `music`) is in
  `tests/samples.local.json`, gitignored, read by the `samples` fixture in
  `tests/conftest.py`; the S-Log3 role also carries its `creation_time`.

## Toolchain the measurements were made with

| item | version |
| --- | --- |
| ffmpeg | 9.0.2, Martin Riedl's static macOS arm64 release, pinned (`src/lungecuta/tools.py`; GPL build: call as a subprocess only). Measurements before 2026-10-14 used Homebrew's 8.1 |
| OpenColorIO | 2.6.0 from PyPI, built-in `studio-config-v5.0.0_aces-v2.1_ocio-v2.6` |
| PyTorch | 2.14.1, MPS available |
| Chromium | Playwright 1.63.0: chrome-headless-shell and Chrome for Testing, both 153.0.8010.12 |
| Gyroflow | 1.6.3, the macOS disk image from its GitHub release, pinned (`src/lungecuta/gyroflow.py`; GPL-3.0: run as a subprocess only) |
| TransNet V2 | the authors' TensorFlow weights at commit 85cef72 (`src/lungecuta/shots.py`; MIT), run in PyTorch on the CPU |
| PyObjC | 13.1, for VideoToolbox, Vision, Quartz and CoreMedia (`src/lungecuta/apple.py`; MIT) |
| Kokoro-82M | v1.0, kokoro-onnx's release `model-files-v1.1` (`kokoro-v1.0.onnx`, `voices-v1.0.bin`), pinned (`src/lungecuta/voice.py`); onnxruntime 1.31.0 on the CPU, misaki 0.9.4, spaCy 3.8.16 with `en_core_web_sm` 3.8.0 |
| DaVinci Resolve | 21.0.4 free. Blackmagic's 21.1 notes: "Advanced scripting now requires DaVinci Resolve Studio" (secondary sources: Python scripting moved to Studio). Phase 0 uses File > Import > Timeline, never scripting |

The machine is in `bench/RESULTS.md`.

## Sample media

Needed for Phase 0, by role (the maintainer's files are listed in `AGENTS.local.md`):

- **the S-Log3 sample**: Sony a7C II (ILCE-7CM2), S-Log3 / S-Gamut3.Cine, H.264 4:2:2
  10-bit 140 Mbps, flagged full range, no matrix tag (XML says rec709), 705 frames, with
  its `M01.XML` sidecar. Clip A in `bench/RESULTS.md`.
- **the HLG sample**: Sony a7C II HLG, tagged bt2020 / arib-std-b67, XML
  `hlg-slog3ootf`. **Expected import result: undecided**, because no HLG input mapping
  exists yet.
- **the music sample**: any music file with a steady beat (the maintainer's is an MP3
  at 48 kHz, 124.9 s). It has no ground truth; the beat map is checked against itself
  and against a synthetic track whose beats are known.
- **the DJI samples** (Osmo Pocket 4P, D-Log2 and D-Log, 23.976p HEVC 10-bit, each with
  its `.LRF`), roles `dji_dlog2` (20 mm), `dji_dlog` (60 mm) and `dji_lens_change` (a D-Log
  clip that changes lens five times). They lie on another disk, so their paths in
  `tests/samples.local.json` are absolute.

Not on disk yet, and needed (ask the user): the music and footage chosen for the Phase 0
edit (its exit criterion is a real edit); an XAVC HS (HEVC) original; DJI clips in D-Log M;
a lens-cap shot and a colour chart from every body (for the Osmo Pocket 4P: D-Log2 and
D-Log on each lens, which settle its data levels and the D-Log codes 95, 408, 586).

The user shoots a Sony ILCE-7CM2 (S-Log3, HLG) and DJI cameras including the Osmo
Pocket 4P (D-Log 2, 10-bit, 1x zoom only). Their recent footage is all S-Log3, so the HLG
input mapping is deferred (the user, 2026-10-13): HLG clips keep importing as undecided.

## Phase 0, as tasks

Exit criterion: one real music edit made end to end with these tools, its time recorded
by stage as [docs/design/10-roadmap.md](docs/design/10-roadmap.md#phase-0-the-baseline-days)
describes.

1. **Skeleton**: package, `lungecuta` entry point, pytest, the schema module. Time literals and
   the tick unit first, following the grammar in
   [docs/design/03-project-format.md](docs/design/03-project-format.md#literal-grammar),
   with round-trip tests across every rate listed there, source-time fields, layer time
   ([layer timing](docs/design/03-project-format.md#layer-timing)), and the rules for
   frames and samples
   ([from time to frames and samples](docs/design/03-project-format.md#from-time-to-frames-and-samples)).
   Then `lungecuta init`, with `media/`, `roots.local.json` and its `.gitignore`.
2. **`lungecuta detect` and `lungecuta import`**: the evidence chain of
   [docs/design/02-media.md](docs/design/02-media.md#colour-space-detection), Sony XML
   first. Media tests on the S-Log3 sample (expect the record in
   [docs/design/03-project-format.md](docs/design/03-project-format.md#media), with the
   file's own name, path, hash and creation time in place of the placeholders) and on
   the HLG sample (expect **undecided**, with the XML evidence listed). Records are
   written one per file under `media/`, with paths relative to a named root; the rates,
   recording mode and start timecode come from the XML too
   ([rates and timecode](docs/design/02-media.md#rates-and-timecode)). Include the
   per-clip decoder check (first 300 frames compared byte for byte, software against VideoToolbox) and
   the proxy with its own decode record. Run the proxy parity test on ProRes Proxy, LT and
   4444 at 540p on both samples before fixing the profile
   ([proxies](docs/design/02-media.md#proxies)), and put the results in `bench/RESULTS.md`.
3. **`lungecuta still --media KEY --at f:N`**: one frame through CPU OpenColorIO (explicit matrix
   and range, input transform, the project's output view), threaded by row bands as
   `bench/ocio_threads.py` does. Decode with the ffmpeg CLI, not PyAV, until PyAV has passed
   a framemd5 check against the CLI. The PNG is 8-bit and holds display-encoded code values
   for the project's display and view, which the command's help says; numbers (per-channel
   min, max and 1st, 50th, 99th percentiles in 10-bit output codes) come from the float
   frame and are printed as JSON. Decode with
   `-sws_flags accurate_rnd+full_chroma_int+full_chroma_inp`; default size is the clip's
   own; OCIO threads default to the machine's core count. Checking the seeked frame
   against a sequential decode is a `media` test, not something every call does.
4. **`lungecuta sheet --media KEY --every f:30` and `lungecuta scope --media KEY --at f:N`**: images plus
   the numbers defined in
   [docs/design/09-agent-interface.md](docs/design/09-agent-interface.md#scope-numbers),
   following that document's conventions for finding the project, writing outputs and
   printing JSON.
5. **Beat map**: Beat This! (D14; madmom is excluded by its model licence). Decode the
   music once to a 48 kHz PCM WAV in the cache; the analysis and the FCPXML both use that
   file. Re-analysis follows the rule in
   [beat maps](docs/design/03-project-format.md#beat-maps).
6. **FCPXML export** of a cut: cut points on beats, resolved to frames by the stated rule,
   constant-speed segments, markers, source in points written against each clip's start
   timecode.
   Read the FCPXML writer in [Jalara](https://github.com/son-engr-kr/jalara)
   (`crates/jalara-export/src/fcpxml.rs`) first. The user imports the result into Resolve
   and reports what arrived; an agent cannot operate Resolve's GUI. Find out on that
   import whether markers survive, whether variable speed arrives as an editable curve
   (`docs/research/resolve-notes.md`), and whether in points land on the intended source
   frames (a few cuts compared against `lungecuta still`).
7. **Graphics**: the past projects' web-page renderer producing ProRes 4444 with alpha,
   for import into Resolve (where it is: `AGENTS.local.md`). With it, render a card of
   known colour patches; the user puts it over footage in the DWG/DI timeline and exports,
   and the export's codes are read back to see whether Resolve tone-maps graphics.

## Open decisions (the user's)

- Phase 1 thresholds marked *proposed* in the roadmap.
- That a re-analysis moving downbeats is not applied either, like one moving beats
  (*proposed* with `lungecuta beats`).
- A source time between two frames shows the frame whose interval holds it, and markers
  land on the first frame at or after their time (*proposed*, D12; the FCPXML exporter
  and `lungecuta still` use them).
- Music goes to Resolve as a 32-bit float WAV (no clipping of a decode over full scale);
  whether Resolve takes it is a Phase 0 check.
- In comps: layers listed bottom first (a later layer over an earlier one); transform
  units (position and anchor as fractions, scale relative to the layer's pixels); a key's
  `ease` shaping the segment arriving at it in the CSS sense of the names, with After
  Effects' Easy Ease values (`src/lungecuta/keyframes.py`). All *proposed*.
- Delivery: x264 CRF 18 and AAC 256 kbps (the past deliverables' starting points),
  co-sited chroma decimation and triangular dither of one code (*proposed*,
  `src/lungecuta/encode.py`).
- Chroma is upsampled by linear interpolation from the stream's stated siting, and 4:2:2
  proxy candidates are decimated with a co-sited [1, 2, 1] / 4 filter (*proposed*; a
  sharper filter would differ only at chroma edges).
- The rules D12 marks *proposed*: where a cut lands between frames, audio rounding, the
  re-analysis rule, overlapping music layers, and S&Q clips.
- Which source frame a source time between two frames shows; `lungecuta still --media` refuses
  such a time until it is decided
  ([03-project-format.md](docs/design/03-project-format.md#from-time-to-frames-and-samples)).
- The findings left open in
  [docs/research/design-review-2026-10-11.md](docs/research/design-review-2026-10-11.md).
- Photos (JPEG, PNG, TIFF) as graphics layers of lungecuta's photo page, served where they
  lie, their colour Chromium's (an ICC profile to sRGB, an untagged file taken as sRGB);
  RAW refused until developed (*proposed*, `docs/design/05-motion-graphics.md#photos`).
- Picture effects (`fx.py`) act on the finished display-encoded frame, after the top graphics,
  and a datamosh matches blocks on frames scaled so a block spans 8 pixels (*proposed*,
  `docs/design/05-motion-graphics.md`, Picture effects).
- A page's events are its graphics layer's markers, given to the page as a `markers` query
  parameter in exact layer seconds, and `lungecuta op sfx --on markers --layer` places sounds on them;
  sounds placed earlier do not follow a moved marker (*proposed*, `docs/design/05-motion-graphics.md`,
  A page's events).
- Ducking under several layers merges spans whose ramps meet, and `lungecuta op bed` measures the
  voice and the music (as the comp plays it, ducks included) by BS.1770 integrated loudness from
  the voice's first sample to its last, adding the difference to every gain key (*proposed*,
  `docs/design/07-audio.md`, Ducking).
- A clip's own sound (`sound` on the footage layer, `lungecuta op sound`): a field of the
  footage layer rather than a linked audio layer, and played only at 100 % (*proposed*,
  `docs/design/07-audio.md#location-sound`).
- A shot of a clip that repeats its images starts on a new image (lint's `new_image`, for
  clips `lungecuta repeats` has measured; *proposed*, `docs/design/06-editing.md#repeated-images`).
- `lungecuta stabilize --mode rolling-shutter` holds one crop for the clip (Gyroflow's static
  zoom) rather than Gyroflow's default dynamic zoom, whose crop changes frame to frame;
  and a stabilized clip is lossless H.264 unless `--output` says otherwise (*proposed*,
  `docs/design/06-editing.md#stabilization`).
- A graphics layer's motion blur averaged on display-encoded values when it is on top of
  the stack, where the page is composited, and in linear light under footage (*proposed*,
  `docs/design/05-motion-graphics.md#a-page-as-a-layer`).
- `lungecuta op speed` (the speed graph's constant segment): the rest of the layer keeps its
  speeds and its in and out points stay, so the change does not ripple the comp
  (*proposed*, `docs/design/06-editing.md#speed`).
- The `web-hevc10` preset: VideoToolbox at `-q:v 70`, the lowest setting with web-h264's
  PSNR on every plane, on the grainy check comp (`bench/RESULTS.md`), *proposed*; it
  smooths a little more grain than web-h264, which the person judges on screen.
- The flash rule's standard: `lungecuta flash` applies WCAG 2.2's general flash threshold (read,
  defined for web pages at 1024x768, mapped onto a video frame as *proposed* in
  `src/lungecuta/flash.py`), since the deliverables are for the web; ITU-R BT.1702 for
  television is not read (its site and Ofcom's refuse automated downloads). Red flashes
  are not checked.
- Voice-over lines (D16, *proposed*): the model's output kept untrimmed with no pauses
  added, a line over 510 phonemes refused, word times from the model's durations without
  hexgrad's 3-frame offset, a caption line ending at its last word and a sentence at `.`,
  `!` or `?`, onnxruntime's threads the core count by default and recorded; and whether
  Kokoro's files are mirrored to this repository's releases, as D10 has it, rather than
  fetched from kokoro-onnx's.
- Graphics captured by four Chromiums at once (`CAPTURE_WORKERS`, *proposed*,
  `bench/graphics_capture.py`), knowing that several Chromiums sometimes give captures one
  Chromium in order does not (below, Known unknowns).
- `lungecuta import --refresh` re-imports a changed file as new, the old colour decision
  not kept (*proposed*, `02-media.md#ingest`); a removed or replaced comp's file is kept
  in `cache/lungecuta/removed/` (*proposed*).
- A draft at most 30 frames a second (`DRAFT_RATE`, every `step`th comp frame) and at the
  preview size, refused by `lungecuta verify` (*proposed*, 08-deliver.md, Drafts).
- The faster-path criterion restated (*proposed*, 04-color.md, Precision and tests):
  against OCIO's lossless CPU processor, no more points over 1 ten-bit code than OCIO's
  default CPU processor has, since the default, first named as the reference, is off from
  OCIO's lossless processor by up to 2.4 codes on the default view and by 1023 on one
  point of the P3 D65 views. Under it the GPU views pass; under the first wording (1 code
  anywhere from the default) the GPU forward view fails on 6 of 4,146,689 points by up to
  2.19 codes, near black.
- D18 and D19 as wholes: macOS's frame-rate conversion instead of RIFE and its Vision for
  mattes; techniques, notes and taste as files (*proposed*, 2026-12-22).
- Styles on a layer: any number acting together, positions and rotations added, scales and
  opacities multiplied, stops added, the widest acting shutter holding; `exposure` one value a
  frame after the grade; the `cut` anchor on the first frame at or after its time (*proposed*,
  `docs/design/03-project-format.md`, M2's part of styles).
- Frames between frames made with the dark side of the working space folded about black, each pair's
  in a session of its own, and kept once two makings in a row agree to two steps of a half float on
  every eighth row, given up after six; four comp frames made at once and three sessions at work, fewer
  where with the one started ahead they would take more than a quarter of the machine's memory; at most
  8 moments a call within 256 MiB (*proposed*, `docs/design/06-editing.md`, Frames between frames).
- A render, `verify` and `sheet` making as many comp frames at once as hold a quarter of the machine's
  memory together, by a measured 14 bytes a pixel of the canvas and 20 a pixel of a layer's own picture,
  and 20 more once where a matte is found (`src/lungecuta/compose.py`, `at_once`, *proposed*,
  `docs/design/08-deliver.md`).
- Held pictures (`step`) with the shutter as degrees of the whole held time; the footage's own
  blur reading at most 4 GiB of frames ahead; added light by coverage, an added page taking its
  place in the stack and not drawn live; a mirrored layer's seam up to a pixel off under a
  rotation; mattes found before the grade, frame by frame (*proposed*,
  `docs/design/06-editing.md`).
- A cut, a key or a move onto a frame of a layer that starts between frames is written in beats,
  or in the last 10 microsecond step that lands there, and a source time in seconds as the nearest
  step on the same frame of the clip; a split's parts keep the fades and transitions of their own
  ends, and a split inside a transition is refused; `op speed 0` holds the frame shown on the
  range's first; a style, or a technique with other values, takes the place of the one already
  there (*proposed*, `docs/design/06-editing.md`, Edit operations and Speed).
- The techniques' starting values whose `origin` is `by eye`, their small arithmetic and its
  limits (500 characters and 60 levels an expression, a million values a card, 2,000 steps an
  edit), how words find one, and the order the project, the person's library and lungecuta are
  looked in (*proposed*, `docs/design/11-craft.md`).
- What a frame's subject is, how close is close, and every threshold of `moments` and `review`
  with no source named beside it, with what `measures.py` needs before it says that the cutting
  follows the sound (*proposed*, `docs/design/11-craft.md`).
- What a cut is: where one layer that covers nine tenths of the frame at half opacity or more
  gives way to another, a copy that only sounds, an echo and a split that goes on making none
  (`src/lungecuta/pictures.py`, *proposed*).
- `lungecuta verify` passing a cut whose two sides are the same picture, and lint's rule for
  repeated shots not counting copies of one shot shown together, a layer nobody sees, or a frame
  held on across a cut (*proposed*).
- An edit that shows more of a shot's beginning moves its `start` back and counts every time in
  the layer from there (*proposed*, `docs/design/06-editing.md`, Edit operations).
- Sizes fitted into a box and proxies' widths rounded to the nearest pixel, an odd proxy width
  to the nearest even one, and a clip with fewer lines than the proxies kept at its own size
  (*proposed*, `docs/design/02-media.md`).
- A command that fails prints one JSON object with the error's type and message, the traceback
  going to stderr alone (*proposed*, `docs/design/09-agent-interface.md`, Failures).
- The flash rule's field reaching past the sides of a picture narrower than it, and `review`
  putting the preview's frames through the rule (*proposed*, `docs/design/09-agent-interface.md`,
  Lint).
- **The proxy format and its parity criterion** (D7, amended): no ProRes profile passed;
  lossless FFV1 4:4:4 passed at 19 times the size and is used provisionally, with the gate
  in R'G'B' codes because 2 DI codes cannot be reached by a proxy downscaled before the
  input transform. Options: keep FFV1, store proxies in the working space, or restate the
  criterion ([docs/design/02-media.md](docs/design/02-media.md#proxies)).

## Known unknowns

Each is labelled where it is cited; collected here so none is mistaken for a fact:

- the Osmo Pocket 4P's data levels: its streams say limited range and the clips' black agrees (02-media.md, DJI files), not yet seen on a lens-cap shot; and its D-Log codes 95, 408, 586 on a grey scale (DJI's own DCTL for the camera is the 2017 paper's formula)
- whether the Pocket 4P's two lenses render one scene alike in D-Log (DJI says they are "strictly calibrated" to a consistent colour; not compared here)
- D-Log M LUT input normalization, and how much of it is a look
- what Sony means by `hlg-slog3ootf`
- which Sony gammas write `rec709` in the XML (ITU709 alone, or Standard and Still too), so
  how close a `Camera Rec.709` clip is to the BT.709 curve
- data levels and matrix per camera body (needs the chart and lens-cap shots)
- VideoToolbox correctness on a real XAVC HS original
- how OCIO's tone-zone ranges (`GradingToneTransform`) map onto DaVinci Intermediate (the primary grade's mapping is settled, `04-color.md`)
- what reaches the screen in Chrome, QuickTime and Safari (screen capture, not decode APIs)
- the HLG input mapping (what to do with `hlg-slog3ootf` clips; deferred by the user, 2026-10-13)
- RIFE against Resolve free's Optical Flow on the user's footage
- VideoToolbox H.264 encode quality against x264
- PyTorch MPS numerical agreement with numpy references
- whether Speed Warp is Studio-only (`docs/research/resolve-notes.md`)
- whether Resolve places FCPXML in points by the clip's timecode
- whether Resolve sends a Rec.709 graphic in a DWG/DI timeline through the output tone mapping
- what the Sony XML says for slow-and-quick recording (`captureFps` against `formatFps`)
- whether Resolve imports FCPXML markers, places in points by the clip's timecode, keeps a
  sub-frame audio in point, reads a 32-bit float WAV, and which alpha mode and input colour
  space it gives a ProRes 4444 graphic (all in the Phase 0 checks)
- whether swscale's chroma upsampling (used for 4:2:2 and 4:2:0 sources) sites chroma the
  way the camera did; flat areas are unaffected, edges are not checked
- why Gyroflow 1.6.3 moves code values down by about a code in luma and half in chroma
  (truncation is likely, not verified), and whether the frame-wide shifts it makes with no
  warp asked for are the IBIS movement it removes (`bench/RESULTS.md`, Gyroflow)
- where a Gyroflow trim range ends, so that part of a clip could be stabilized
- whether kokoro-onnx's `kokoro-v1.0.onnx` holds hexgrad's `kokoro-v1_0.pth` weights
  tensor for tensor (its release says it was exported from them; not compared), and what
  licence the release gives the files (none is stated; the weights are Apache-2.0)
- whether a voice-over line said with the same threads comes out the same on another Mac
  (one machine measured), and why one or two onnxruntime threads give other samples than
  four or more
- how close the model's durations put a word to where it is heard (word times are the
  model's alignment, not measured onsets)
- the licence of misaki's lexicons (`us_gold`, `us_silver`, `gb_*`; its README says nothing)
- why several Chromiums capturing at once sometimes give a capture that differs from one
  Chromium's in order (a title by up to 80 codes on 24,230 pixels, in one of five runs at 4
  and one of six at 6), and why a page drawing SVG strokes varies between two runs of one Chromium
  (`bench/RESULTS.md`, Graphics captures)
- how `flow` compares with Resolve free's Optical Flow on the user's ramps, and how both it and
  the mattes change with macOS (one version measured)
- whether `review`'s thresholds part good cuts from bad ones: they were set on one film and nine
  small comps
- why macOS's frame-rate conversion now and then rounds a few samples another way (2 of 84
  frames), and what in it holds on to the pictures a session was given before and, on a busy GPU, to
  the mean of the last one; lungecuta makes each pair's frames in a session of their own and keeps
  them once made twice alike, which needs no answer to either (`bench/RESULTS.md`)
- whether any lamp in the person's footage has codes as far under black as those flow tore the
  picture around, before the dark side was folded (made lights only, `bench/flow_lights.py`)
- how often a study misses a cut: it does under a whip and at a jump inside one set-up, seen on
  one or two of each (`bench/RESULTS.md`)
- which licence PyAV's wheel is under: it calls its FFmpeg libraries LGPL v3 but ships
  libx264 and libx265 ([08-deliver.md](docs/design/08-deliver.md#licences))
