# Decisions

Each entry: what was decided, the evidence, what was rejected and why. Numbers come from
`bench/` unless stated. Research records are in `docs/research/`.

## D1: Python engine, FastAPI server, vanilla JS UI

**Decided.** Pickapicka's stack: Python with numpy, PyTorch and OpenColorIO for the
engine; FastAPI for the server; vanilla JS with Canvas for the UI; PyInstaller for the
app.

**Evidence.** The hard parts (colour transforms, LUTs, tracking, frame interpolation,
beat analysis) are Python libraries already. GPU work does not require leaving Python:
on this machine PyTorch MPS runs, `torch.mps.compile_shader` compiles and runs a
hand-written Metal kernel, and `grid_sample` on 5-D input (3D LUT sampling) runs on
MPS. 4K frames reach numpy at 52 fps through an ffmpeg pipe, faster than real time.

**Rejected.** Rust (the `jalara` workspace): the bottlenecks are GPU and hardware
encoding, not the host language, and the colour, ML and tracking code would have to be
rewritten. Swift and Metal natively: fastest on a Mac, but reuses nothing; worth it only
for real-time 4K playback with effects, which is a non-goal.

## D2: OpenColorIO 2.6 as the colour reference; DaVinci Wide Gamut as working space

**Decided.** Built-in `studio-config-v5.0.0_aces-v2.1_ocio-v2.6`; DaVinci Wide Gamut
working space, composited in DaVinci Intermediate by default; default display Rec.1886
Rec.709 with the ACES 2.0 SDR view. Grading operators are OCIO's own (D9). Year one runs
OCIO's CPU processors on threads for preview and final.

**Evidence** (`bench/ocio_check.py`, `bench/ocio_threads.py`). The config has every
camera space the user shoots except S-Log2, D-Log M and D-Log 2 (D-Log 2 since added from
DJI's own transform, D17; and has HLG only as a
display, not as an input space), and generates Metal shading
language for any processor. On 15 threads the ACES 2.0 output view costs 144 ms per 4K
frame and 10 ms per 540p frame (one thread: 1674 ms and 106 ms). DWG and DI are published
by Blackmagic (constants in `docs/research/color-sources.md`); DI puts 18 % grey at
0.336043.

*Amended after review (D9):* the first version concluded from the single-thread figure
that the output transform had to run on the GPU. It does not: OCIO releases the GIL and
scales on threads. A baked 65^3 LUT is also no substitute (`bench/ocio_lut_error.py`:
p99 5.8 codes, max 77, on near-neutral colours).

**Rejected.** Hand-rolled transforms with `colour-science` as the reference: it has no
ACES 2.0 output transform and no GPU shader generation, though it remains useful for
cross-checks and for S-Log2. Resolve's DaVinci tone mapping: not published, so it can
only be matched through a LUT the user exports from Resolve. OpenDRT (GPL-3.0) and AgX
(no licence) as defaults.

## D3: from Pickapicka, reuse structure, not colour maths

**Decided.** Reuse the edit schema pattern, presets, mask geometry and combination, the
window-and-padding render contract, the colour-match fit and the sharpening operator.
Grading operators come from OCIO instead of being rewritten (D9), and the `cv2.remap`
LUT path is replaced by OCIO's tetrahedral `FileTransform`.

**Evidence.** `docs/research/pickapicka-engine.md`: the engine is display-referred,
8-bit with several mid-pipeline 8-bit round trips, has no colour management, applies
Rec.709 luma weights to encoded values, relies on OpenCV's sRGB-assuming colour
conversions, treats 1.0 as diffuse white, and seeds grain per photo.

## D4: requirements come from what past edits built

**Decided.** The motion-graphics, audio and review requirements are the catalogue of
four past projects (kept locally under `docs/research/private/`, not published). M5's
exit criterion is that every item in it can be rebuilt.

Labels used for those projects across the design documents: **P1**, a 15 s 3D simulation
showreel (Three.js, 1920x1080, 60 fps); **P2**, a 30 s vertical promo of real footage
with Canvas2D and DOM graphics (1080x1920, 60 fps); **P3**, a 26 s promo and a 3 minute
guide built from screen captures of an app; **P4**, an unfinished promo combining
generated video and engine renders.

**What it settled.**
- Graphics need DOM, CSS, Canvas2D and WebGL together in one page, so canvas-only or
  vector-only engines are out (see D8).
- Every past page met a `renderAt(t)` pure-function contract; it is kept.
- Picture and sound kept cue times in two places and every version duplicated its
  builder; one timeline with shared cue definitions removes both.
- The review tools (framing, contact and timeline sheets, audio check with cut-to-onset
  offsets, face audit) become `lungecuta` commands, and the taste rules a machine can check
  become `lungecuta lint`.

## D5: colour sources, tagging and the Mac decode

**Decided.** Every camera transform from a published source (table in
[04-color.md](04-color.md#input-camera-spaces)); D-Log M through DJI's LUT and then the
inverse output view into the working space, because its curve is not published; platform
deliverables tagged 1-1-1, limited range; the viewer offers a "reference" and an "as a
Mac plays it" mode; the viewing condition is chosen per project.

**Evidence** (`docs/research/color-sources.md`, `bench/cvtest/`).
- S-Log3 code values are absolute 10-bit codes and Sony states S-Log3 is recorded full
  range in XAVC. The file's range governs YCbCr decode; the curve reads code values.
- DJI's D-Log M downloads are Rec.709 LUTs only (33^3), one file shared by twelve
  products; no curve or gamut published.
- YouTube and Vimeo document BT.709 (H.273 value 1) for SDR; YouTube assumes BT.709 for an
  unspecified transfer and converts full range to limited.
- macOS 26.4.1 decodes 1-1-1 and 1-2-1 identically with gamma 1.9609375, 1-13-1 with the
  sRGB curve, and 1-4-1 at about gamma 1.79.

*Amended after review (D9):* the first version said data levels were "per curve"
(wrong: range belongs to the file), sent D-Log M through `Camera Rec.709` (which would
tone-map DJI's rendering twice), and said no tag changes the Mac decode (1-13-1 does).

## D6: decoder chosen per clip and verified; matrix and range always explicit

**Decided.** At import, decode a stretch in software and with VideoToolbox and compare
the frames byte for byte (by their hashes until 2026-10-13); use hardware only when
bit-exact. The YCbCr matrix and range are passed
explicitly from the media record; the colour space comes from the camera sidecar before
stream tags.

**Evidence** (`bench/decode.sh`, `bench/matrix_check.py`).
- 4:2:2 10-bit H.264 from the camera: VideoToolbox outputs 693 frames for 705 packets,
  so software (about 210 fps). libx264's progressive 4:2:2 10-bit decodes identically in
  VideoToolbox (`tests/test_decode.py`), so the failure is that stream's, and the check
  stays per clip rather than per codec.
- 4:2:2 10-bit HEVC stand-in: VideoToolbox bit-exact on 705 of 705 frames with frames kept
  in hardware surfaces (so a software fallback could not pass), 0.3 cores busy against
  12.4 for software.
- The user's S-Log3 clip carries no matrix, primaries or transfer tag in its stream (only
  `color_range=pc`); only the Sony XML says S-Log3, S-Gamut3.Cine and a Rec.709 matrix.
  Decoding it with ffmpeg's default matrix is bit-identical to BT.601 and differs from
  BT.709 by up to 0.0155 of full scale.

*Amended after review (D9):* the first version read the H.264 VideoToolbox result as "70
fps, slower", from a script that divided the packet count by time and never checked the
frames; it was a broken decode.

## D7: proxies are ProRes Proxy 10-bit with their own decode record; time is counted in flicks

**Decided.** ProRes 422 Proxy, `yuv422p10le`, all-intra, written in limited range on
purpose and recorded as such, sized for the framing (960x540 for 16:9 comps, 1080 lines
when 9:16 is cut from 16:9). Time is an integer count at 705,600,000 per second, written
in files as literals with units.

**Evidence.** Proxy build at 129 to 189 fps across runs, 26 to 28 MB per 23.5 s at 540p, 21 to 22 ms per
random seek including process start. A plain scale converted the full-range S-Log3
original to limited range silently (mean luma 213.96 to 247.48, 247.2 predicted), which
is why the proxy carries its own record and a parity test.
The tick divides exactly into frames at every rate in the table in
[03-project-format.md](03-project-format.md#the-unit) (23.976 to 240 fps, including the 1000/1001
rates, and samples at 44.1, 48 and 96 kHz (checked by computation).

*Amended 2026-10-11:* the proxy format is chosen by the parity test, not by build speed
and size, which are all the evidence above measures. Measured on both samples
(`bench/proxy_parity.py`): no ProRes profile passes, even in the file's own R'G'B' codes
(S-Log3 sample p99 8.2 for 4444 to 24.1 for Proxy; HLG sample 10.6 to 83.5); lossless FFV1
4:4:4 passes (p99 1.24 and 1.38, bias under 0.1 code, its maximum the rounding bound) at
19 times ProRes Proxy's size, and is used *provisionally*; proxies keep the original's
range. The DaVinci Intermediate criterion cannot be met by a proxy downscaled before the
input transform (lossless: p99 3.94 DI codes), so the gate is provisionally in R'G'B'
codes. (Re-measured 2026-10-13 with proxies built from lungecuta's own H.273 decode; the first
runs decoded or built through ffmpeg's scaler, which put most of a code of bias on a range
conversion and about 0.3 code on every proxy, and reached the same verdicts.) Open for the user: keep
FFV1, store proxies in the working space after the input transform, or restate the
criterion ([02-media.md](02-media.md#proxies)).

## D8: graphics runtime: web layers first, native Skia layers second

**Decided.** One layer interface (render frame N at a size, in a declared space, as
premultiplied RGBA) with two implementations. Tier 1, built first: web layers rendered by
one pinned Chromium build, used both by the editor (live) and by the capture pool (final).
Tier 2, built when a measured need appears: the same layer model rasterised by Skia in the
engine, in float16.

**Evidence** (`bench/graphics/`, [05-motion-graphics.md](05-motion-graphics.md#what-was-measured)).
Seek-then-screenshot capture with four pages reaches 48 fps at 1080x1920 and 19 fps at
4K, fourteen times the previous pipeline. Skia renders the same scene at 279 to 313 fps
and 40 to 43 fps in one process, with float16 linear nearly free. macOS Chromium has no
`BeginFrameControl`; Chrome rejects linear canvas colour spaces.

**Where this departs from the evaluation's own recommendation.** The engine evaluation
recommended Skia as the core and the web as an escape hatch, on throughput and float
colour. Web comes first here instead, because:
- the catalogue (D4) is overwhelmingly DOM, CSS and Three.js, which Skia cannot render;
  porting it to Skia is the expensive path, porting it to the web-layer contract is close
  to free;
- 48 fps already makes graphics a minute-scale part of a short-form final render;
- live editing at the playhead is better in the browser than through engine round trips;
- titles and UI-style graphics are display-referred overlays, where 8-bit sRGB is what
  design tools deliver anyway.
Skia stays the planned path for scene-referred graphics, heavy 4K graphics and Lottie.

**Rejected.** Remotion (licence), GSAP bundled in any form (licence), Theatre.js studio
(AGPL-3.0, dormant), Motion Canvas and Revideo (replay-from-start seeking, little
maintenance), lottie-web as a core (maintenance mode), Vello (no Python path yet).

**Risks.** 8-bit alpha on soft glows; Chromium version drift between editor and capture
(hence one pinned build); skia-python's single maintainer (pinned wheels, thin interface).

## D9: design review, findings adopted

A red-team review of the first draft re-ran the benchmarks and found errors that came
from the draft's own rules. Each was reproduced here before being adopted. The review
and its reproduction status are recorded in `docs/research/design-review-2026-10-10.md`.

| finding | evidence (reproduced) | change |
| --- | --- | --- |
| H.264 VideoToolbox drops frames | 693 of 705 frames | per-codec decoder with hash check (D6) |
| HEVC VideoToolbox is exact and frees the CPU | bit-exact, 0.2 to 0.3 against 12.4 cores | hardware for HEVC (D6) |
| the proxy silently changed range | mean luma 213.96 to 247.48 | explicit conversion, own decode record, parity test (D7) |
| the output view does not need the GPU | 144 ms at 4K on 15 threads | CPU OCIO in year one (D2) |
| a baked LUT fails on colour | 65^3: p99 5.8, max 77 codes | dense, saturated test patterns ([04-color.md](04-color.md#precision-and-tests)) |
| OCIO ships the grading operators | `GradingPrimary`, `Tone`, `RGBCurve`, `HueCurve`, `CDL`, `File` transforms present in 2.6 | grading from OCIO (D3) |
| display layers after the view broke stack order | design inspection | top overlays after the view, the rest through the inverse view (round trip median under 0.15, max 11 codes) ([01-architecture.md](01-architecture.md#where-display-referred-layers-enter)) |
| "data levels per curve" was a misreading | colour-science discussion #786; Sony's absolute code values | range from the file (D5) |
| tags do change the Mac decode | 1-13-1 decodes with the sRGB curve | tagging section rewritten ([08-deliver.md](08-deliver.md#tags)) |
| speed and remap as two stores cannot round-trip | the integral of a bezier is not a bezier | source time canonical, speed compiled at placement ([03-project-format.md](03-project-format.md#time-remap)) |
| exit criteria passable without the feature working | M0 trivially passable, M2 self-referential, M3 a single re-cut | roadmap rewritten with a Phase 0 baseline and a Phase 1 spike ([10-roadmap.md](10-roadmap.md)) |

Also adopted: audio clock from `getOutputTimestamp()`; content hashes instead of revision
numbers in files; normalization before the true-peak limiter; audio muxed once over
joined chunks; downbeats from Beat This! or madmom; vector motion blur instead of
averaging RIFE sub-frames; flow estimated on a display-rendered copy; comp-relative units
for pixel-sized parameters; LUT references that name their spaces; `lungecuta verify` checking
bias and cut times, not only PSNR against its own render.

Reproduced later (2026-10-11): an untagged H.264 clip is given SMPTE-C primaries at 256x64
but BT.709 at 720x480 and 1920x1080 (`bench/cvtest/make_clips.sh` and the `pl` probe).

## D10: licence, and model weights as Pickapicka takes them

**Decided** by the user, 2026-10-13: "the same as Pickapicka", for a tool released as open
source, not used commercially, that should cause nobody a problem. lungecuta is MIT
(`LICENSE`, the text Pickapicka uses), and models follow Pickapicka's rules
(its `docs/roadmap-parity.md`, "Decisions taken"):

- **The default path is permissively licensed, code and weights both.** A feature's
  ordinary behaviour never depends on weights under non-commercial or use-restricted
  terms. Pickapicka's reason holds here: a non-commercial licence does not only bind the
  project, it follows the person using it, and someone paid for an edit becomes the
  infringer.
- **Weights under narrower terms are never bundled.** Where they buy a real gap in
  quality, they are an opt-in download the person starts, shown its terms first and asked
  to accept them; where there is no permissive equivalent and no such gap, the feature is
  marked licence-blocked rather than built on them.
- **Model files are fetched on first use**, pinned by size and SHA-256, from this
  repository's release assets, not an upstream link that can rot; a checksum mismatch
  discards the download.
- Each model's licence is read from its own source (the repository's licence file and the
  weights' release page) and quoted in the decision that adopts it, as D14 does for
  Beat This!. A model whose weights carry no written licence counts as unlicensed.

It settles what the design already assumed: OpenDRT (GPL-3.0) cannot ship, an app bundle
ships an LGPL ffmpeg (losing x264, so VideoToolbox's encoders are measured first), PyAV's
bundled LGPL FFmpeg is acceptable, and madmom's CC BY-NC-SA models stay out (D14). For
M6 and M9 it means RIFE, face detection and TTS are each chosen with this test before any
code is written; TTS is chosen (D16), the others not yet. One is ruled out already: InsightFace's pretrained
models, `buffalo_l` among them, "follow the above license policy (which is for
non-commercial research purposes only)" (InsightFace README, checked 2026-10-13; its code
is MIT), so the face audit does not take them as its default, although Pickapicka's face
clustering does.

## D11: layer timing follows After Effects

**Decided** by the user, 2026-10-11. A layer has a `start` (the comp position of its own
time 0), `in` and `out` as spans from it, and every other time in the layer (keyframes,
remap keys, style placements, layer markers, the `t` a graphics layer renders at) is
layer time. A move changes `start` and carries the keyframes; a trim changes `in` or
`out`; a slip changes the source offset; trims and slips leave keyframes where they are
in the comp ([03-project-format.md](03-project-format.md#layer-timing)).

**Evidence.** The user's choice: the design takes its layers, keyframes and graph editor
from After Effects ([00-overview.md](00-overview.md)), so timing behaves the way that model
does. On slip: "move the content of a layer without moving
its keyframes or in and out points in relation to the composition" (Chris and Trish
Meyer, *Creating Motion Graphics with After Effects*, 5th ed., ch. 7; secondary, Adobe's
help page refused the fetch). Beat spans from `start` keep keyframes on the grid when a
layer moves, even where the tempo changes.

**Rejected.** Keyframes in comp time, with the move operation rewriting them. Every time
in the file would be a comp position, easy to read, but a hand edit of a layer's position
would leave its keyframes behind, and the person's After Effects habits would not carry
over. The first draft wrote keys in comp time without saying so (D9 did not cover it).

## D12: time at the edges

**Decided as a structure; the rules marked *proposed* await the user's confirmation.**
Found by a second review of the design (`docs/research/design-review-2026-10-11.md`):

- source-time fields count `f:` at the media's rate, refuse beat literals, and start at the
  first presented frame; the start timecode is kept for interchange (the S-Log3 sample
  starts at 00:00:21:15 in both its data stream tag and its XML);
- a cut lands on the first output frame at or after its time, the rule past edits used
  (*proposed*); keyframes are not moved; audio lands on the nearest sample, and audio
  linked to footage cuts on the footage's frames (*proposed*). At 128 BPM and 60 fps a beat
  is 28.125 frames, and at 29.97p a frame is 1601.6 samples at 48 kHz, so neither grid can
  be avoided;
- a re-analysis that would shift beat indices is not applied, and the person is shown which
  literals would move (*proposed*). Before, `b:0` was "the first beat at or after the
  layer's in point", so one extra beat found in an intro would have moved every beat
  literal after it without notice;
- a comp's grid is built from several music layers, the later one winning where two
  overlap (*proposed*), because music is cut on bars into several layers
  ([07-audio.md](07-audio.md#music-editing)) and one layer could not describe that;
- the Sony XML's `captureFps`, `formatFps`, `RecordingMode` and timecode are read; a clip
  whose two rates differ stays undecided in time until an S&Q file confirms the fields.
- a source time between two frames shows the frame whose interval holds it, as FCPXML's
  default `frameSampling="floor"` does (*proposed*, found while writing `lungecuta still` and
  the FCPXML exporter, which both need it); markers land on the first frame at or after
  their time (*proposed*).

## D13: project files that two editors write

**Decided.** One media record per file under `media/`; media paths relative to named
roots, which `roots.local.json` (gitignored) places on each machine, with `lungecuta relink` by
size and hash; the full hash at import and a size and mtime check on open; `lungecuta` writes
checked against content hashes like UI writes; a journal of UI writes behind
`lungecuta changes`, recovery of overwritten UI changes, and undo; preview cache keys and a
render manifest that include the versions deciding the pixels
([01-architecture.md](01-architecture.md#files-edits-and-concurrency),
[03-project-format.md](03-project-format.md#media)).

**Evidence.** The first draft put absolute paths into a project meant to be committed,
had `lungecuta import` rewrite the same `project.json` the person and the agent edit (where the
hash rule would refuse the UI's writes after every import), protected the agent's edits
from the UI but not the reverse, and keyed the cache without versions.

**Rejected.** Committing every UI write to git: it would make the history noise and blur
the rule that a review round is a commit.

## D14: Beat This! for beats and downbeats; music decoded once to PCM

**Decided.** Beat This! (CPJKU, ISMIR 2024) is the tracker. Music is decoded once at import
to a 48 kHz PCM WAV in the cache, and analysis, mix and the Phase 0 FCPXML all use it
([02-media.md](02-media.md#music-and-beats)).

**Evidence.** Beat This! README, checked 2026-10-11: "The code and the published model
weights are released under the MIT license"; it runs on PyTorch, which the engine already
uses. The README warns that some training files are copyrighted or under limited Creative
Commons licences, and leaves the assessment to the user.

**Rejected.** madmom: its source is BSD, but "all model and data files are distributed
under the" CC BY-NC-SA 4.0 licence (madmom README), which an MIT-licensed tool cannot
ship (D10). librosa alone: no downbeats.


## D15: rules written with M1 to M7's first parts

**Decided** by the user, 2026-10-13, as proposed: the rules written with the master chain,
the clip grade, masks, rotation, transitions, precomps and audio layers, each a choice
where no source or measurement fixes the answer.

- Audio: the high-pass is a second-order Butterworth run forwards; the gain before the
  limiter is iterated to the target loudness to 0.01 LU; lossy audio is mastered again
  under a lower ceiling until the decoded file is under the preset's, and that stream is
  muxed as it is; layer fades are linear in amplitude
  ([07-audio.md](07-audio.md#the-master-chain-as-built-srclungecutaaudiopy)).
- Colour: a qualifier's softness falls linearly to 0 ([04-color.md](04-color.md#node-graph)).
- Layers: rotation scales with the exact weights, then samples bilinearly; a mask's edge
  ramps linearly over its feather and masks combine as `add` (a + b - ab), `subtract`
  (a (1 - b)) and `intersect` (a b) ([03-project-format.md](03-project-format.md)).
- Precomps: their graphics enter the working space through the inverse output view, and a
  precomp's beat grid is its own, from its own music layers. Which precomp frame a comp
  frame shows follows the source-time rule, which is still D12's and still proposed.
- Editing: a frame key on a layer that starts between frames is written in beats;
  transition ramps are linear in opacity over the span's frames
  ([06-editing.md](06-editing.md)).

**Not covered**, and still *proposed*: D12's rules, the transform units, the stack order
and the keys' eases in comps, the delivery settings (x264 CRF 18, AAC 256 kbps, chroma
decimation, dither), the chroma upsampling filter, the Phase 1 thresholds and the proxy
criterion (`AGENTS.md`, open decisions).

## D16: Kokoro-82M v1.0 for voice-over, its text read by misaki without espeak-ng

**Decided** by the user, 2026-10-21: a past project's local text-to-speech, "ported into
our project" with that work as the reference; D10 asked for the choice before any code
was written. Kokoro-82M v1.0
(hexgrad) is the model, run as kokoro-onnx's ONNX export by onnxruntime on the CPU, and
misaki, hexgrad's G2P, reads the text ([07-audio.md](07-audio.md#voice-over)).

**Evidence.** The model card (huggingface.co/hexgrad/Kokoro-82M, revision f3ff357,
checked 2026-10-21) declares `license: apache-2.0` and calls them "Apache-licensed
weights"; it says Kokoro "was trained exclusively on permissive/non-copyrighted audio
data", public domain, Apache- or MIT-licensed and synthetic audio "generated by closed
TTS models from large providers", and lists two CC BY datasets in v1.0's training data
(Koniwa `tnc`, CC BY 3.0, Japanese; SIWIS, CC BY 4.0, French). Its VOICES.md lists 54
voices in nine languages, none Korean. kokoro-onnx is MIT; its release
`model-files-v1.1` publishes `kokoro-v1.0.onnx` (325505369 bytes) and `voices-v1.0.bin`
(28214398 bytes) with the SHA-256 digests pinned in `src/lungecuta/voice.py`; the voice
file's arrays are byte for byte hexgrad's `voices/*.pt` tensors (checked for `af_heart`
and `am_adam` here, and for ten voices by the past project), and the release says the
graph was exported with its `scripts/export.py` from hexgrad's `KModelForONNX`
(not re-exported here). misaki is Apache-2.0.

**Rejected.** misaki's espeak-ng fallback and the kokoro-onnx package itself: both load
espeak-ng (GPL-3.0) into the process, through phonemizer (GPL-3.0); kokoro-onnx does so
even when it is given phonemes, and misaki's `en` extra installs both. lungecuta runs
GPL programs only as subprocesses (08-deliver.md, Licences), so a word outside misaki's
lexicon is refused and given its pronunciation instead. The model files are fetched from
kokoro-onnx's release, as Gyroflow is from its own, not from release assets of this
repository as D10 has it; mirroring them there is the user's to decide.

**Proposed** with it: nothing trimmed from or inserted into the model's output; a line
over 510 phonemes refused rather than split; word times from the model's durations
without hexgrad's 3-frame offset; a caption line ending at its last word; a sentence
ending at `.`, `!` or `?`; threads by default the core count, recorded.

## D17: DJI clips decided from their own tags; D-Log2 through DJI's transform, added to the config

**Decided** by the user, 2026-11-01, on reading what the Osmo Pocket 4P writes, asking that
the cameras' colour spaces be used as fully as they can be: a DJI clip's colour space comes from the MP4's
`com.dji.camera.ColorGammaSxS` and `CameraModel` tags; D-Log enters through OCIO's
`D-Log D-Gamut`; D-Log2 through a colour space lungecuta adds to the config from DJI's own
ACES input transform, a real scene-referred input rather than DJI's Rec.709 LUT and the
inverse output view (which would hold a D-Log2 clip to a Rec.709 rendering's latitude);
the lens of every frame is read and kept, and a shot across a change of lens is a lint
warning ([02-media.md](02-media.md#dji-files), [04-color.md](04-color.md#input-camera-spaces)).

**Evidence** (`bench/dji_check.py`, `bench/dji_files.py`,
`docs/research/color-sources.md`, 3 and 4b). DJI published `DLog2_DGamut2_to_ACES_AP0_cat02`
(DCTL and CTL) on its CDN, listed on the Pocket 4P's Chinese and Hong Kong download pages
on 2026-06-30, and lists the 2017 D-Log white paper with a DCTL of its formula for the
camera; no D-Log2 white paper exists. The colour space follows DJI's constants digit for
digit and its matrix method (CAT02 to AP0), which reproduces the config's own D-Gamut
matrix to 1e-15; OCIO carries the curve as two half-domain 1D LUTs within 4.2e-6 of DJI's
formula. The matrix and range are the stream's tags (BT.709, limited), as Resolve decodes
the file before DJI's DCTL; the clips' black (a floor peak at code 122, where D-Log2's
black falls at 118.8 read as limited range, 64 as full) agrees, and a lens-cap shot is to
confirm it. In 72 clips the debug stream names the 20 mm or the 60 mm sensor on every
frame, one D-Log clip changing five times; DJI says D-Log 2 is made at 1x only, and a
D-Log2 clip with another lens's frame is undecided. The LRF beside each MP4 is an 8-bit
720p copy with nothing the MP4 lacks; `lungecuta import` refuses it.

**Found on the way.** OCIO 2.6.0 keys its processor cache on a transform's description,
which for an in-memory 1D LUT holds the length and the extremes but not the data: two
such LUTs alike in those are applied as one. lungecuta asks for its LUT spaces' processors
by colour space names only.

## D18: macOS makes the frames between frames, and finds the people

**Decided**, 2026-12-22, by the agent that built it: the user, asked to confirm it, left it to
the agent to judge so that nothing goes wrong with it. It came with the work they had asked for
that day: current techniques an agent can apply easily, and editing sense it can draw on.

`retime: "flow"` is macOS's own frame-rate conversion (VideoToolbox's VTFrameRateConversion,
macOS 15.4), not the RIFE network M6 planned; mattes of people and subjects, and what
`lungecuta subject`, `moments` and `review` see in a frame, are macOS's Vision framework
(macOS 12 to 14). Both are reached through PyObjC (MIT).

**Evidence.** Neither has weights to fetch, licence or pin (D10). The frame-rate conversion
takes half floats of any range, so it runs on the working space's codes with no
display-rendered copy; it came nearer the frame left out than a linear mix by 0.5 to 8.8 dB on
seven parts of a film, on 75 of 84 frames; and it repeats to within a few samples of a million by
less than a ten-bit code, given what [06-editing.md](06-editing.md#frames-between-frames) does
around it: left to itself it tears bright saturated lights, and holds something of the frames made
before. Vision's mattes take 17 to 52 ms, come
out the same twice, are clean on a plain figure and come and go in a dark or crowded picture
(`bench/RESULTS.md`).

**Looked at before deciding**, for what could go wrong with it:

- *Which Macs.* The packages lungecuta pins install from macOS 14.0 on (PyTorch, onnxruntime and
  PyAV have no build for an older one), and all it asks of Vision is there by then. Only `flow`
  needs more, 15.4. An older macOS refuses it and names `blend`, the three techniques that use it
  take `retime` as a parameter, and the README, `lungecuta doctor` and their cards say so.
- *Which clips.* On a made picture it was nearer the real frame than a mix at all fifteen sizes
  tried, 16x16 to 5312x2988, upright and odd ones among them (`bench/flow_shapes.py`).
- *Memory.* As first written it was not safe: a render makes a frame on every core, and a ramp at
  3840x2160 took 17 GB of a Mac's 24 and sent 10 to 13 to its swap. Flow now makes four frames at
  once and opens no more sessions than fit in a quarter of the machine's memory: 12 GB, none of it
  swapped, in half the time, and the same picture to the bit
  ([06-editing.md](06-editing.md#frames-between-frames)). A long run leaves none behind
  (`bench/flow_memory.py`).
- *Errors.* A frame that failed on its way kept its place among the few, and after three a render
  would have hung in place of giving its error. It gives the place back now.
- *Going back.* A comp says `flow` and not what makes it, so RIFE, or what a later macOS brings,
  can take its place with no project changed.

**What it costs.** Both are Apple's and change with macOS: a comp rendered on another version
may differ, so a render's manifest names the version when it used either, and another version
renders again rather than keep the picture. lungecuta runs on macOS only as it is, so no other
platform loses by it. An older macOS refuses `flow` and names `blend` instead.

**Not settled by it.** RIFE stays a candidate where flow fails, and M6's exit still asks for a
comparison with Resolve's Optical Flow on the user's own ramps, judged by the user.

## D19: techniques, craft and taste are files, and an edit is measured as a reference is

**Decided**, 2026-12-22, by the agent that built it, to whom the user left it as they left D18.

- **A technique is data that runs operations** ([11-craft.md](11-craft.md#techniques)), not
  code in the engine: an agent or a person can read it, change it, copy it into a project or
  write a new one, and it can do nothing `lungecuta op` cannot. The arithmetic in it is
  lungecuta's own small evaluator, since project files never run Python.
- **Craft notes and taste are Markdown**, found in the project, then the person's library, then
  lungecuta. Taste wins. What lungecuta ships is general, and none of it is any person's taste.
- **`study` and `review` share their measures**, so that what somebody likes in a finished video
  can be said in the terms an edit is checked in.
- **`review` gives places to look at and not a score.** A single number for an edit would be
  worked towards, and none of what is measured is what makes a video good.
- **TransNet V2 finds the cuts of a finished video** (MIT, code and weights; D10's rules), run
  by a port that gives its authors' numbers to the last bit. It misses the cut under a whip and
  a jump inside one set-up (`bench/hidden_cuts.py`), so what may be a hidden cut is named
  beside the counted ones. PySceneDetect's detectors (BSD) need no weights and were not compared
  with it here. OmniShotCut's licence is MIT with a clause that forbids use with Claude, so its
  code was not read and is not used.

**Looked at before deciding**, for what could go wrong with it:

- *A card from somebody else* does to a comp what an edit can and no more, and what it may name,
  run and work out is bounded ([11-craft.md](11-craft.md#a-card-from-somebody-else)). A page it
  brings is code, and runs in the page sandbox.
- *What a published project gives away.* Its `taste.md` holds the person's own words and its
  `references/` the names of videos they studied, and both are committed with it. That was not said
  anywhere: the guide now has the agent show them to the person first, and `--everywhere` keeps
  them out of the project.
- *Other people's work.* The notes and the cards are in lungecuta's own words and cite what was
  read. `src/lungecuta/shots.py` follows TransNet V2's network and now carries its licence, and
  [08-deliver.md](08-deliver.md#licences) names it and PyObjC.
- *Memory again.* Techniques stack layers, and every layer on screen is kept until the frame is
  composited: at 3840x2160 an echo trail made on every core would have wanted more than a 24 GB Mac
  has. A render now makes as many frames at once as fit in a quarter of the memory
  ([08-deliver.md](08-deliver.md#parallel-rendering)).
- *A format that changes.* Every file is read against its schema, and one that does not fit is
  refused with the field that does not: a card written for another lungecuta fails and says why.
- *Numbers nobody measured.* A technique has to start somewhere, and most starting values are by
  eye. Each says so (`origin`), and stays *proposed* with the thresholds of `review`.
