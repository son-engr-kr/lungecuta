# Motion graphics

## What it has to reproduce

Every element of four past projects (full catalogue: D4 in
[decisions.md](decisions.md)). Grouped by the web technology each one needed:

| needs | elements |
| --- | --- |
| DOM and CSS | kinetic type (per-character rise through `overflow:hidden`, stagger, exit), "slam" (scale, blur, RGB `text-shadow` split), typewriter over styled runs with a block cursor, terminal and editor chrome, word-by-word subtitles with `box-decoration-break`, chips and HUDs, keycaps, `clip-path` and `mask-image` reveals, `background-clip: text` light sweeps, `backdrop-filter` panels, CSS-3D card flies, stacks, flips and explosions |
| Canvas2D | photo flash, `getImageData` RGB split, slice glitch, grain tiles, scanlines, vignette, gradient scrims, oscilloscope traces with glow, progress dials, wipes, brand bars, rings, photo walls from atlases, thumbnail tunnels, shadowed rounded cards |
| WebGL (Three.js 0.186) | data-driven 3D (sim bones and muscle tubes rebuilt per frame), custom shader materials (Fresnel rim, activation ramps, reveal along length, scan planes), instanced crowds read from float textures, an fwidth grid with contact ripples, and a post chain: HalfFloat target with MSAA, bloom, a linear-light FX pass (band glitch, radial chromatic aberration, flash), ACES tone mapping, display-space vignette, grain and fade |
| fonts | Pretendard (Korean), Inter Tight, JetBrains Mono, Space Grotesk; Greek and Korean glyphs loaded before the first frame |
| data | sim exports as typed arrays, `stats.json` for on-screen claims, Whisper word timings, capture event logs |

That list settles one question before any library is chosen: the graphics layer needs
**the whole web platform**, DOM, CSS, Canvas2D and WebGL together in one page. A
canvas-only or vector-only engine (Lottie, Skia, a Canvas2D scene graph) cannot render
half of it.

## The contract every past page already met

Each page exposed `window.renderAt(t)`: a pure function of time that draws frame `t`
completely, with no CSS transitions, no `Date.now()`, seeded randomness, and a reset
of all state at the start of each frame. That contract is kept, generalised:

```js
export default {
  params: { text: { type: "string", default: "" }, accent: { type: "color" } },
  setup(ctx) { /* build DOM, load fonts and data once; ctx gives size and params */ },
  render(ctx, t) { /* draw frame t completely; t in seconds of layer time */ },
  events() { return [ { t: 0.42, name: "key" } ]; },  // for SFX placement (07-audio.md)
};
```

- `params` are exposed to the comp: a param can be a constant, keyframed in the
  graph editor, or driven by an expression, exactly like any other layer property. That
  is how a code-driven graphic stays editable by hand: the code decides what the graphic
  is, its parameters decide how it moves, and the parameters live in the project file.
- `t` is layer time, measured from the layer's `start`, not from its in point, so trimming
  the head of a title does not restart its animation, as in After Effects
  ([03-project-format.md](03-project-format.md#layer-timing)). `events()` times are layer
  time too.
- `ctx` also carries the comp's beat map, so a graphic can be written in beats.
- `events()` replaces the old `cue()` side file, so sound and picture share one
  definition of when a key was pressed.

## Engine choice

Decision D8 in [decisions.md](decisions.md). In short: two tiers behind one layer
interface, web first.

### What was measured

On this Mac (M5 Pro), one light synthetic scene (gradient, 150 rotated alpha rounded
rects, 12 lines of rotated Latin and Hangul text), frame seeked then delivered to Python
as an array (`bench/graphics/`):

| path | 1080x1920 | 3840x2160 |
| --- | --- | --- |
| those projects' previous pipeline (30 s at 60 fps in 8.5 min) | 3.5 fps | n/a |
| CDP `captureScreenshot` PNG, 4 pages in parallel | 48.1 fps | 19.1 fps |
| Canvas2D `getImageData` over a chunked WebSocket, RGBA8 | 38.4 fps | 10.9 fps |
| Canvas2D float16 | 22.0 fps | 5.4 fps |
| WebGL2 RGBA16F `readPixels` | 10.9 fps | 2.8 fps |
| skia-python CPU raster, RGBA8, 1 process | 279 to 313 fps | 40 to 43 fps |
| skia-python F16 linear Rec.2020, 1 process | 234 to 270 fps | 42 to 44 fps |

Facts that shaped the choice:

- **On macOS, Chromium refuses `BeginFrameControl`** ("not supported on MacOS yet" in
  `headless/lib/browser/protocol/target_handler.cc`), so deterministic capture on a Mac
  is seek-then-screenshot.
- In Chrome the bottleneck is getting pixels out, not drawing them.
- Linear canvas colour spaces (`srgb-linear`) are rejected by Chrome 153 and 155; float16
  canvases are Chrome-only and experimental. Web graphics are 8-bit sRGB in practice.
- Remotion's licence charges organisations of four or more and forbids running users'
  own code as a service; GSAP's licence prohibits visual no-code animation tools, so it is
  never bundled; Theatre.js's studio is AGPL-3.0 and dormant; Motion Canvas seeks by
  replaying from the start of a scene, which fails random access; lottie-web is in
  maintenance mode.

### Tier 1: web layers, in one pinned Chromium

Every past page becomes a web layer with little change, because the contract above is
the `renderAt(t)` they already met. Built-in layer types (text with per-character
animators, shapes, images, solids) are a small lungecuta JS runtime that uses the same
contract, so built-in and custom layers go through one renderer.

- **Editing is live.** In the editor the layer's page runs at the playhead over the
  engine's frame, as an interaction preview. Web layers are display-referred; at the top
  of the stack they are composited after the output transform on display-encoded values,
  which is also how the browser overlays them, so the live view is close to the render.
  How close is measured: a captured title is diffed against its live overlay. The
  engine's render is the truth ([01-architecture.md](01-architecture.md#where-display-referred-layers-enter)).
- **That only holds if the editor and the capture use the same Chromium build.** The UI
  therefore runs in the pinned build that renders, not in Safari's WebKit and not in
  whatever Chrome the user happens to have. Playwright 1.63.0 bundles both halves at one
  version: chrome-headless-shell 153.0.8010.12 for capture and Chrome for Testing
  153.0.8010.12 for the editor, launched directly with `--app=http://127.0.0.1:PORT` and
  its own profile directory. Measured: the same page with DOM and canvas text, Latin and
  Hangul at 12 to 120 px, letter-spacing, rotation and a variable-weight sweep rendered
  pixel-identically in headless shell 153, Chrome for Testing 153 and Chrome 155, at scale
  1 and 2 (headless, sRGB profile forced). Drift from auto-updating system Chrome is the
  real risk the pin removes.
- **Final render** captures from a pool of headless pages, one browser per worker:
  48 fps at 1080x1920 in the measurement, so a 30 s vertical piece at 60 fps renders its
  graphics in about 40 s, against 8.5 minutes before.
- **Precision is 8-bit sRGB with straight alpha** (measured: a fill of
  `rgba(255,128,0,0.25)` captures as `[255,128,0,64]`). Composited as an overlay the error
  stays within about one code value. Two limits follow from the canvas storing
  premultiplied 8-bit internally:
  - faint pixels carry wrong colours (a constant orange glow ends in pixels like
    `[255,255,0,1]`), which becomes visible only when the result is pushed: over black at
    +4 stops the glow's tail has 23 distinct levels with steps of 71 codes, against 56
    levels and steps of 12 from a float16 canvas. So web layers stay display-referred
    overlays and are not graded;
  - additive light cannot be represented at all (a premultiplied canvas cleared to
    `(0.5, 0.3, 0, 0)` captures as transparent black). Flashes, glows and light leaks are
    therefore either engine effects, or web layers rendered opaque on black and
    composited with an `add` or `screen` blend mode the layer declares.

### Tier 2: native layers in the engine (when measured need appears)

The same layer model rasterised by Skia (skia-python, BSD-3) inside the engine, in
float16 and in either a linear or a display-encoded space:

- scene-referred graphics that should be graded and tone-mapped with the footage;
- graphics-heavy 4K work where 19 fps of capture becomes the bottleneck;
- Lottie import through Skottie or ThorVG.

A text or shape layer can move between tiers because the project file describes it the
same way. skia-python has one active maintainer, so the wheels are pinned and the
rasteriser stays behind a thin interface.

## A page as a layer

A graphics layer takes what a footage layer takes, as every visual layer in After Effects
has one transform: `transform` (position, anchor, scale, rotation, opacity, each a
constant or keys with eases), `masks` and `motion_blur` (`src/lungecuta/schema/comp.py`,
`src/lungecuta/compose.py`). Its layer's pixels are the page's CSS pixels, the comp's
size, so a layer without a transform covers the comp as it always did, code for code.

- **Placed after capture**: each capture is placed by the transform at its time with the
  same weights footage is placed with (`geometry.place`), its own alpha carried with its
  colour, then cut by its masks.
- **Drawn at the size it is seen**: a page scaled up is captured at more device pixels a
  CSS pixel (Chromium's device scale factor), its transform's largest scale unless the
  layer's `resolution` says otherwise, raised to a step of 1 / gcd(width, height) so the
  capture is whole pixels; a circle drawn 20 CSS px across and scaled 2 times is the
  same frame as one drawn 40 px across (`tests/test_page_layers.py`). This is After
  Effects' continuous rasterisation, done by the browser. A canvas page draws at
  `window.devicePixelRatio` to gain from it.
- **Motion blur** captures the page at several times over the shutter and averages them,
  each placed by the transform at its time: one for every pixel the transform moves the
  layer's corners, as footage, and at least the layer's `samples`, since lungecuta sees
  the transform's movement but not what the page draws moving. Under footage the captures
  are averaged in linear light, as footage's samples are; on top, on display-encoded
  values, where the page is composited (*proposed*).
- **In the editor** the live page is placed by the same transform (a CSS transform on its
  frame, from the values the engine evaluated) and cut by its masks (a mask image the
  engine draws); motion blur is drawn by renders and `lungecuta still`, not live.
- A photo moves this way: keys on its layer's scale and position, the photo drawn by the
  browser from its own pixels at the size it is seen.
- FCPXML does not carry a graphics layer's transform, masks or motion blur yet, and
  refuses one that has them.
- **Added light**: with `blend: "add"` the page's light is added to what is under it
  ([06-editing.md](06-editing.md#added-light)). It then takes its place in the stack as
  footage does, wherever it stands, and is not drawn live in the editor (*proposed*). This is
  the opaque-on-black route named above for flashes, glows and leaks: black adds nothing, and
  faint light keeps finer steps than half-transparent pixels would hold.

## Captures

A render, a still, a sheet or a check first works out every page time its frames show,
then captures the ones the cache lacks, and composes its frames from the cache
(`src/lungecuta/overlays.py`). The contract makes this sound: a frame is a function of `t`,
its parameters and what the page loaded, so it can be captured once, in any order, by any
browser, and kept.

- **What a capture is kept by**: an entry of `cache/lungecuta/graphics/` per graphics layer,
  named by its page, its params, the size and resolution it is captured at, the photos it
  is given (by their records' hashes), the Playwright release (which pins Chromium), the
  capture flags and a capture version; a file per page time, named by the time exactly as
  `renderAt` was given it. The page's server records every file of the directory the page
  asked for with its hash at that moment, a file that was absent as absent
  (`served.json`), before the captures it decided are written. A file that changed,
  appeared or went away since makes the entry stale and it is emptied and captured again.
- **Only what is shown**: a still captures the pages on screen at its frame, not every
  page of the comp.
- **Several Chromiums**: the missing captures are split into runs of one page's times,
  each run captured in a page of its own, `CAPTURE_WORKERS` Chromiums at once (4,
  *proposed*: `bench/graphics_capture.py`; a run no shorter than 24 frames, so a page's start
  is paid over many). A failure stops the others at their next run and is raised.
- **A page that throws before it is ready** stops the command at once with its error and the
  end of its console, instead of waiting out the 120 s given to `window.ready`; a page
  that never says it is ready reports its console with the timeout.
- **Not detected**: a page that breaks the contract (a clock, unseeded randomness, state
  carried from one `renderAt` to the next) gives captures that depend on when and in what
  order they were made; a cached capture then stays as it was first made. Two runs of one
  Chromium in order already differed on a page of SVG strokes (`bench/RESULTS.md`).

## Captions

Captions are a page too, lungecuta's captions page (`web/captions.html`, written into the
project's `graphics/` the first time and the project's own after that), placed by
`lungecuta op captions COMP --lines JSON --css CSS` as one layer from the first line's
start to the last line's end (`src/lungecuta/ops/timing.py`). Each line has comp positions
`at` and `to`, and `text`, or `words` each with its own `at` for word by word, and an
optional `class`; the operation turns the positions into seconds of layer time.

The page holds structure and nothing of a look: the lines shown at t are `div.line`
children of `#captions`, in order, each word a `span.word` that takes the class `said` at
its time. How they look (font, size, colour, place, a box, how a line comes in) is the
stylesheet given with them, the person's to decide; the operation refuses captions
without one. A line animates from t through the CSS variables the page sets on it, `--in`
(seconds since it came), `--out` (seconds until it goes) and `--progress` (0 to 1), and
each word through its own `--in`, read with `calc()`; CSS transitions and animations run
on the clock and are refused at capture. Before the page says it is ready, every line is
laid out once, unseen, so each font a line uses has loaded before the first frame. Being a
graphics layer, captions take a transform, masks and motion blur like any other.

## Pages the techniques write

Two pages ship for the techniques ([11-craft.md](11-craft.md#techniques)) in
`src/lungecuta/data/pages/`. A technique writes the page into the project's `graphics/` the
first time it is used there, and the copy is the project's own from then on: change it, and
every layer that shows it follows.

- `words.html`: words that come in piece by piece (`by`: word, letter or line) at `times`,
  each by one of six motions (rise, slam, drop, blur, fade, type), sized to fit a part of the
  frame (`fit`), and leaving over the last `leave` seconds. `css` is laid over a plain look, so
  the look is the person's to give. Used by `kinetic-title`, `text-behind-person` and
  `freeze-cutout`.
- `light-leak.html`: soft coloured light travelling across black, drawn from a `seed`, for a
  layer with `blend: "add"`. Used by `light-leak`.

## Photos

A developed photo (JPEG, PNG or TIFF) is a display-referred picture, as a title is, so it
enters as one: a graphics layer of lungecuta's photo page (`web/photo.html`, written into
the project's `graphics/` the first time a photo is placed, and the project's own after
that) with the photo's media key in its parameters (`src/lungecuta/ops/timing.py`). The
photo is imported where it lies, like footage, its record holding its hash, its format,
its size as shown, its EXIF orientation, its ICC profile's description and the time the
camera gives (`media.py`, `schema/media.py`), and both graphics origins, the editor's and
a render's, serve that original read-only at `/__lungecuta_media/KEY` and nothing else
outside `graphics/`. *(proposed, as a whole)*

- Its colour is Chromium's: an ICC profile is converted to the sRGB the pages render in
  (`--force-color-profile=srgb`), and an untagged file is taken as sRGB, as browsers take
  it. On top of the stack its codes are the deliverable's, code for code
  (`tests/test_photos.py`); under footage it enters through the inverse output view, as
  any page does.
- Chromium turns it upright by its EXIF orientation (checked on a PNG turned a quarter).
- `lungecuta op place COMP KEY --at P --for SPAN` places it, `--size fit` (all of it seen),
  `fill` (cropped to fill the frame) or `own` (its own pixels), the page's CSS `object-fit`
  `contain`, `cover` and `none`; it needs a length, having none of its own.
- A camera RAW is refused at import: it is developed first (Pickapicka exports sRGB JPEGs
  with the profile embedded and the pixels upright). Decoding RAW into the working space
  as scene light, which would grade with the footage, is not written.

## Picture effects

A comp's `effects` run on its finished frame, display-encoded, after the top graphics,
inside `render`, `still`, `sheet`, `scope`, `verify` and a draft (`src/lungecuta/fx.py`),
so a stylised version is one render rather than a ProRes base taken through an outside
frame script and imported back as `display`. They act on display-encoded values because
the looks they stand for were made on rendered frames (*proposed*). Each takes every
number that shapes it, with no default (the look is the person's), and sizes as
fractions of the comp's height or width, so a preview and a render agree:

- `grain`: luminance noise, `amount` its standard deviation at mid grey, `size` its blur
  (a Gaussian's sigma), `edges` its strength at black and white (between them
  4 * l * (1 - l)), new every frame from `seed` and the frame's index;
- `vignette`: 1 - amount * clip((r - inner) / (1 - inner), 0, 1) ** power, multiplied;
- `halation`: BT.709 luminance over `threshold` (full over `knee`), blurred by `width`,
  less `core` of itself, tinted `colour`, scaled by `strength`, screened over;
- `rgb_split`: red moved right and blue left by `shift`, with `slices` (bands of the
  picture thrown sideways, `count`, `height`, `offset`) drawn from `seed` and the frame;
- `datamosh`: at each cut in `at`, for `length`, the outgoing shot's last frame moved on
  by the incoming shot's motion, as a decoder that lost the keyframe would: blocks of
  `block` matched by the least sum of absolute luma differences within `search` on
  frames scaled so a block spans 8 pixels (*proposed*), the vectors times `motion`, the
  incoming composite mixed back in by (j / n) ** `ease`. It moves the composited frames,
  so it comes before the other effects in the list.

Each but a datamosh takes `from` and `to` (comp positions) and `beats`, an envelope that
scales its strength (`amount`, `strength`, `shift`, the bands): 1 on each beat or
downbeat, floor + (1 - floor) * exp(-(t - beat) / decay) after it. A moshed frame depends
on the frames of its cut before it: a render carries the cut forward in order, and a
frame shown alone (a still, a draft that skips frames, verify's references) is made from
its cut's start, the same frame either way; `verify` does not ask a moshed cut's frames to
differ from the frame across it. The editor's preview shows every effect but the
datamosh, and on the footage it draws, not on the graphics it draws live over it.
Not written yet: effects on a layer rather than the comp, on a precomp, under an alpha
render, and in FCPXML (each refused).

## A page's events

A page's events (a label fading in, a word typed) are its layer's `markers`, in layer
time, rather than times the page reports or names in its params: the comp holds them, so
`lungecuta op sfx COMP SOUND --on markers --layer TITLE` places sounds on them without
running the page, and the page is given the same times. A graphics layer with markers is
opened with a second query parameter, `markers`, JSON of `[{"name": ..., "t": seconds}]`,
each `t` the marker's exact layer time in seconds (the page's `t`, not rounded to a
frame), in the layer's order; a layer without markers is opened as before
(`graphics.page_query`). Captures, `lungecuta graphic`, FCPXML's ProRes 4444 and the editor
give it alike, and a layer's captures are keyed by its markers only when it has some, so
other layers keep theirs. A page that ignores the parameter draws as it did. Moving a
marker moves the page's event and, with `op sfx` run again, its sound; the sound layers an
earlier `op sfx` placed are not moved with it (*proposed*). `lungecuta graphic --markers JSON`
gives a page markers outside a comp.

## A page at one time

`lungecuta graphic PAGE --at T --size WxH --out FILE.png` writes the page at page time T
seconds as one PNG, its capture, transparent where the page draws nothing; `--params`
gives the page the params a comp's layer would. With `--over KEY --source P` (the clip's
frame as `lungecuta still --media KEY --at P` takes it), the page is drawn over that
frame, at the clip's shown size unless `--size` says otherwise: the frame through its
input transform and the project's view, as `lungecuta still` shows it, and the page
composited over it on display-encoded values, as a render composites a top graphics
layer (`src/lungecuta/graphics.py`, `page_still`). It shows a title in place before it
is put in a comp. `--from T` starts a `.mov` at page time T instead of 0.

## Phase 0: graphics for Resolve

`lungecuta graphic` renders a page to ProRes 4444 with alpha for Resolve, the past projects'
approach (seek `window.renderAt(t)`, capture, encode) in the pinned Chromium through
Playwright: the capture keeps a transparent background, which the screenshot returns with
straight alpha (`bench/graphics/`); the 8-bit sRGB codes become BT.709 Y'CbCr in limited
range, 10-bit 4:4:4 with alpha, tagged 1-1-1 on the frames themselves (ffmpeg's encoder
tags alone left primaries and transfer unset); the page is served only its own directory
and any other request fails the render, as does a page error. Read back by lungecuta's H.273
decode, every patch of the patch card returns its 8-bit code within 0.35
(`tests/test_graphics.py`). A comp's `graphics` layers use the same capture: `lungecuta render`
draws each over the frame after the output view, on display-encoded values with straight
alpha, as the spike measured within a code of the live page; `lungecuta fcpxml` renders each to
ProRes 4444 over its visible frames and places it on a lane above the cuts. A render opens
every graphics layer's page, precomps' included, in one Chromium, each in a context of its
own (its own origin, viewport and request gate), since Playwright's sync API runs one
instance to a thread: a browser a page failed as soon as a comp had two graphics layers.
With four pages open in one browser and captured in turn, drawn by DOM layout, a CSS
transform, Canvas2D and WebGL, none of 48 captures in order or shuffled showed another
frame than the one asked (`bench/graphics_motion.py`, `bench/RESULTS.md`).

A capture refuses a page with an animation running on the clock (a CSS animation or
transition, a Web Animation left playing; `document.getAnimations()` after `renderAt`):
its frame would show whenever it happened to be captured. A Web Animation that `renderAt`
pauses and seeks is drawn at t. The card
answers a Phase 0 question: does Resolve send a
Rec.709 graphic in a DWG/DI timeline through the output tone mapping
([10-roadmap.md](10-roadmap.md#phase-0-the-baseline-days)).

## Capture lessons that carry over regardless

From the past projects' render scripts:

- after `render`, wait for `gl.finish()` and two `requestAnimationFrame`s before
  capturing, or the previous frame is captured;
- one browser per worker, because a second tab is a background tab and its rAF and image
  decoding stall (not reproduced with a context a page in one browser, above; a page
  whose drawing waits on rAF is not measured);
- text the browser rasterises each frame (DOM layout, a transform, Canvas2D `fillText`) is
  placed on a grid of positions, so a word moved a quarter pixel a frame stepped 0.03 to
  0.42 px; moved as a composited layer (`will-change: transform`) it stepped 0.245 to
  0.255 px, but a composited layer scaled up is an enlargement and softer
  (`bench/graphics_motion.py`);
- random ports for the local server;
- fonts awaited per weight and per script before the first frame;
- 0.26 to 0.33 s per 1080p frame by screenshot in those projects; the pooled capture
  measured above is about fourteen times faster, and preview captures run at proxy size.
