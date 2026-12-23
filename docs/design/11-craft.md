# Techniques, craft and taste

An agent with this CLI can cut, grade and render, and still make a dull video. What it lacks
is not a command: it does not know which moves editors make and when, it has not watched the
clip, and it does not know this person. This part of lungecuta gives it four things to draw
on before and while it edits:

| | what it is | command |
| --- | --- | --- |
| techniques | editing moves as data, found by what the viewer sees, put on as one edit | `techniques`, `technique`, `op technique` |
| craft | notes on deciding: pace, cuts, music, type, colour | `craft` |
| taste | what this person likes, in their words; it wins over the notes | `taste` |
| measured eyes | what is in a frame, where a clip's moments are, how a video they like is cut, and where a viewer would stumble in the edit | `subject`, `moments`, `study`, `review` |

The split follows the rule that style belongs to whoever uses lungecuta. Techniques and
notes are general and replaceable; taste and studies are the person's; the measurements
describe and do not judge. Nothing here changes a comp by itself.

## The shelves

A technique, a note, a page, a study and the taste are looked up in three places, in this
order (`src/lungecuta/library.py`, *proposed*):

1. the project: `techniques/`, `craft/`, `references/`, `graphics/`, `taste.md`;
2. the person's library on this machine, for every project of theirs:
   `$LUNGECUTA_LIBRARY`, or `~/Library/Application Support/lungecuta`;
3. what lungecuta ships, in `src/lungecuta/data/`.

The first one with the name is used, so a project's `techniques/flash.json` stands in for
lungecuta's. Taste is not looked up but added together: the project's and the person's are
both read. `--everywhere` on `technique`, `taste` and `study` writes to the library.

## Techniques

A card, `techniques/ID.json` (`schema/technique.schema.json`), holds what an editor knows
about one move: what it `looks` like to the viewer, when to `use` it and when to `avoid` it,
what it `needs` of the footage, the other `words` people ask for it by, its parameters, what
`must` hold for them, the operations that make it, the commands that `check` whether it
landed, how it `fails` and what to do then, and its `sources`.

`lungecuta techniques WORDS` finds one by how somebody would describe it. A word counts for
more the fewer cards have it, and twice in a card's name or its other names; the likeliest come
first, and what comes to under half of the likeliest is left out (*proposed*). lungecuta's cards
are in English, so a search that finds nothing says to ask in English; a card of the person's own
may have `words` in their language, and in Korean a word is found with its particles on.

- **It is made of operations.** A card's `steps` are `lungecuta op` operations, run as one
  batch: all of them or none, one entry in the journal, one undo. A card can do nothing an
  agent could not do by hand, and what it leaves is ordinary layers, keys and styles that the
  editor shows and the person can change.
- **What it writes belongs to the project.** A card's styles are written into `styles/` and
  its pages into `graphics/`. A style notes the technique, the values it was made with and a
  digest of what they came to (`made_by`), so the same move made again uses the same file,
  edits to it included, and one that comes to something else makes another file
  (`whip-in.2`): other values, or the same ones in a comp at another rate or tempo, where
  0.2 s is another number of frames. A page already in the project is left as it is.
- **Values are worked out where it is put.** A string may hold `{=expression}`, over the
  parameters and the names below. The arithmetic is parsed and walked in lungecuta
  (`arithmetic.py`): no attribute, no call but those functions, never Python's own
  evaluation. It is separate from the JavaScript expressions of M9, which run on every frame.
- **Where it goes is part of the card.** `on` is `cut` (the place where one shot ends and the
  next begins), `shot` (one layer), `comp` (a position) or `whole`. The wrong place is an
  error that names the right ones, such as the nearest cuts. A layer nobody sees, such as the
  copy a j-cut sounds with, is never the one meant; of several on screen it is the one that
  makes the picture. Where several show one clip and are one picture (a cut-out over its own
  shot, an echo), a move on one of them would pull it apart, so the technique asks which with
  `--layer`; on a cut that can name both shots, `--layer BEFORE,AFTER`.
- **What cannot be done is refused in the card's words.** `must` lists conditions, each with
  what to say when it does not hold ("5 shots and 2 lengths: ..."), looked at in order before
  anything is written.
- **A default says where it is from.** Each parameter's `origin` names a source that was read,
  `past projects`, `the comp`, or `by eye`: a starting point nobody measured, which is said so
  that it is not taken for a fact (*proposed*: the rule against invented constants is about
  curves, gamuts and thresholds, and a move has to start somewhere; the user asked for these
  to come from the agent's own knowledge). A default may be an expression over the parameters
  before it; one that is an expression whole is held to its parameter's type once it is worked
  out.

What the expressions of a card have, beside its own parameters and the names it works out in
`let` (`src/lungecuta/techniques.py`):

| | |
| --- | --- |
| `at`, `layer`, `before`, `after`, `comp` | where it is put: the position, the layer, a cut's two shots, the comp's name |
| `rate`, `width`, `height`, `aspect`, `comp_end`, `on_grid`, `beat`, `music` | the comp: frames a second, its size, its end as a position, whether the place is among its beats, the seconds of a beat there, the layer the beats come from |
| `pos(at, span)`, `fits(at, span)` | the position a span after another; whether that is in the comp, and among its beats for a span in beats. In a card's `check`, `pos` stops at the comp's ends |
| `frame(at)`, `late(at)`, `beats_before(at)` | a position's first frame; how far before that frame it is, in frames; how many beats come before it |
| `part(span, share)`, `plus(a, b)`, `minus(span)`, `whole(span)`, `in_frames(span)`, `beats(n)`, `frames(n)`, `seconds(n)` | spans, in the unit they were given in where that holds them, and as numbers of frames |
| `first(layer)`, `end(layer)`, `until(layer)`, `begins(layer)`, `opens(layer)` | a layer's first frame and the one after its last, and that end as a position; the frame its own time begins on, which a dissolve shows it before, and that as a position |
| `shows(layer, frame)`, `middle(layer)`, `source_rate(layer)`, `in_clip(layer, span)` | the source frame shown on a comp frame; how far into a source frame a key on its time should aim; the clip's rate; a span in whole frames of the clip |
| `kind(layer)`, `on_screen(a, b)`, `has_sound(layer)`, `placed(layer)`, `scaled(layer, by)`, `cover(media)` | a layer's type; the shots on screen between two frames; whether it sounds; its position; its scale times a factor; the part of a clip's frame that fills the comp |
| `noise(seed, k)`, `pieces(text, by)`, `in_stops(n)`, `abs`, `min`, `max`, `sum`, `len`, `round`, `int`, `floor`, `ceil`, `sin`, `cos`, `exp`, `pi`, `join` | a number from -1 to 1, the same every time; the words, letters or lines of a text; stops of light in the working space's codes; arithmetic |

A card's times are written for a comp on a beat grid and one without: beats where there are
beats, seconds where there are none. A few need beats (`velocity`, `rgb-pulse`,
`accelerating-cuts`) and say so. A time card's keys aim at the middle of a source frame, since a
shot that starts on a beat starts between frames, and a key a hair early shows the frame before.

### A card from somebody else

A card can come from anyone, so what one may name and how much it may ask for are bounded
(`src/lungecuta/schema/technique.py`, `src/lungecuta/arithmetic.py`):

- the names of its styles and pages are plain names in the project's own folders; no step reads
  a file (`file`, `css_file`) or holds a batch; a check is one lungecuta command that looks, with
  no `--out` and nothing a shell would run beside it;
- an expression has at most 500 characters and 60 levels, working a card out makes at most a
  million values, letters and list items, and the techniques of one edit come to at most 2,000
  steps, those inside one another together (*proposed*; the longest expression in lungecuta's own
  cards has 177 characters). A technique whose steps lead back to itself is refused;
- `lungecuta technique NAME --everywhere` never writes over a card or a page of the library's
  that says something else.

It can still do to the comp whatever an edit can, in one step that one undo takes back, and a
page it brings is code, which runs in the page sandbox
([09-agent-interface.md](09-agent-interface.md#sandboxing)). `lungecuta op technique ... --show`
prints what a card would write and run, and changes nothing.

The cards lungecuta ships, by family: transitions (whip, zoom-through, spin, light-leak,
dissolve, dip), light (flash, double-exposure), cuts (beat-cuts, accelerating-cuts, jump-cut,
punch-in-cut, match-cut, action-on-the-beat, j-cut, l-cut), time (speed-ramp, velocity,
slow-motion, freeze-frame, step-printing, stop-motion, boomerang, stutter, fast-forward,
reverse), camera (zoom-punch, snap-zoom, shake, slow-push, handheld), layers
(text-behind-person, subject-in-colour, freeze-cutout, echo-trail, clones, split-screen), type
(kinetic-title, word-captions), looks (film-look, colour-on-the-drop, rgb-pulse, glitch,
datamosh) and sound (riser-into-hit, silence-before-the-drop, sounds-on-cuts). A test puts
every one of them on a comp and renders frames of it (`tests/test_techniques.py`), and others
hold them to the frames they should play and to what they say when they cannot be done
(`tests/test_technique_cards.py`).

Left out for now: strobes (a flash rule is easy to break with one), the dolly zoom and
parallax from a single picture (they need depth), wipes, and filters on the music. A
technique that needs an effect the engine does not have waits for the effect.

## Craft and taste

`lungecuta craft` lists the notes and `lungecuta craft TOPIC` prints one, with what the
person's taste says on the same topic after it. A note is Markdown, `craft/TOPIC.md`: a title,
a paragraph that says it in short, then what to do, how to check it with lungecuta's own
commands, and its sources. Where a note gives a number it cites where the number is from; the
rest is an editor's judgement and reads as such. A test fails when a note names a command, a
technique or a parameter that does not exist, or cites a source it does not list
(`tests/test_craft.py`).

`taste.md` is free text. `lungecuta taste --add TEXT --about TOPIC` adds a dated line under
the topic's heading, `--everywhere` in the library's file, and `lungecuta status` prints all
of it, so that an agent arriving in a project reads it first. The guide asks the agent to
keep what the person said and not what it concluded from one remark. Taste wins over the
notes, and a later line over an earlier one (*proposed*).

A project's `taste.md` and `references/` are committed with it, as the rest of it is, so an
agent on another machine edits by them too. So a project put where others can read it takes the
person's words and the names of the videos they studied along, and the guide has the agent show
them both first. The library is in no repository: what should stay on the machine goes there
(`--everywhere`).

## Seeing

What is in a frame, by macOS's Vision framework (`src/lungecuta/seeing.py`): faces, people,
the things that stand out from the background, and a map of where attention goes. A frame's
subject is its largest face, else the largest person, else the largest thing, else the place
attention goes (*proposed*). Vision can be wrong, and a face that is not found is not reported,
so `lungecuta subject` draws what it found on the frame.

How a frame looks is taken in CIE L\*a\*b\* against the display's own white, on the frame scaled
to 320 pixels on its long side: lightness, the lightness of its darkest and lightest tenths,
mean chroma and which way the colour leans.

How the picture moved since the frame before is found by phase correlation of the lightness
under a Hann window, to parts of a pixel (Foroosh, Zerubia and Berthod, 2002). A peak under
0.03 is not trusted (Reddy and Chatterji, 1996). With that movement taken back, what is left
is the movement in front of the camera. Frames closer together than 1/31 s are not both
measured, so a video at 60 frames a second gives the same numbers as one at 30.

A shot is close, medium or wide by the height of its largest face: 0.30 of the frame and up,
0.12 and up, less (*proposed*).

## Moments

`lungecuta moments KEY` measures every frame of a clip's proxy, once, and names the frames
where the most moves and by which it has settled, the calm stretches, the stretches where the
camera moves and which way, sudden changes, soft stretches, faces, and the loudest hits of
the clip's own sound (`src/lungecuta/moments.py`). An action is a peak that stands out from
the clip's usual movement by three times its median absolute deviation, and is no nearer than
half a second to a stronger one. A sudden change is three times the mean of its neighbours'
and at least 5 L\* (PySceneDetect's adaptive ratio). The other limits are *proposed*.

They are candidates. Which one matters is seen by looking, so the frames named come as a
sheet. `lungecuta op hit COMP LAYER --moment f:140 --at b:16` then slips the shot so that the
moment is on the beat.

## Measures

`lungecuta study` (a finished video) and `lungecuta review` (a comp) take the same measures
with the same code (`src/lungecuta/measures.py`), which is what makes them comparable:

- **pace**: the usual, shortest and longest shot, how much the lengths vary (`varied`, the
  standard deviation of their base 2 logarithms: 0 when all are equal, 1 when half of them are
  four times as long as the others), whether long follows long (`waves`), and the longest run of
  equal lengths;
- **music**: the tempo, the share of cuts within 70 ms of a beat (the window beat trackers are
  scored by, mir_eval's default) beside the share that would be there by chance, how early
  those cuts come, how many are on the first of a bar, and the usual shot in beats;
- **light, colour, movement, sound**: the usual values, and how much changes at a cut;
- **opening and ending**: the first frame's light, the movement in the first second, the first
  cut, the last shot, the level at the end;
- **parts**: the same over 3 to 12 parts of about six seconds, which is the shape of the
  piece: where it is quick, light, busy and loud, and whether the cutting rises with the sound
  (`with_the_cutting`, a correlation from -1 to 1). That is said from six parts up, with 3 dB
  between the loudest and the quietest and the quickest cut a quarter quicker than the slowest:
  under that, any two things rise and fall together now and then (*proposed*).

## Studying a reference

`lungecuta study VIDEO` takes apart a video the person likes. Its cuts are found by TransNet
V2 (Souček and Lokoč, 2020; MIT, weights included), a 30 MB network fetched on first use and
pinned by size and SHA-256 (D10). The published weights are a TensorFlow checkpoint; lungecuta
reads its numbers itself and runs the network in PyTorch on the CPU, which gives what the
authors' own PyTorch network gives, to the last bit (`bench/shots_check.py`). Beats are found
as for music.

The network finds hard cuts, dissolves and zooms, and not every cut there is. Under a whip it
was 0.27 and 0.35 sure, below its authors' 0.5, so `maybe_cuts` names the times the picture is
all at once another where no cut was counted (more than 0.25 s from one that was, *proposed*),
and the sheet shows a frame from either side of each. They are not counted: the end of a flash is
one too. A dip to a colour counts as two cuts, with the colour as a short shot between them,
and a jump inside one set-up is not found, so a talking head that jumps is quicker than its
study says (`bench/hidden_cuts.py`).

The video is read where it lies and is not imported. What is kept is `references/NAME.json`,
the numbers and the video's file name and hash, with no path; the sheet with a frame of every
shot goes to the cache. A study is for learning why an edit works, not for copying it, and the
command's help and the guide say so. A video in PQ or HLG has no light or colour measures: they
are taken for a Rec.709 display. A file of one picture is refused.

## Words

`lungecuta review` reads the words on graphics pages from the pages themselves: each page is
opened as a capture opens it and taken through its time, and every text node that shows (at
least half opaque, with everything it is inside of) is read ten times a second with its box and
its size, as large as its layer makes it (`src/lungecuta/wording.py`). So a project's own page is
read as lungecuta's are.
Text drawn on a canvas, set through CSS `content` or held in a picture is not seen.

Reading speed is characters a second, spaces and marks included, against the most that
Netflix's timed text style guides give an adult viewer: 20 in English, 12 in Korean. Chinese
and Japanese have limits of their own that were not read, so they are not judged.

## Reviewing an edit

`lungecuta review COMP` goes through an edit before the person does. Its shots come from the
comp, not from the picture (`src/lungecuta/pictures.py`): a shot is a stretch in which one layer
makes the picture, that is, covers nine tenths of the frame at half opacity or more without a
mask or an added blend. So an inset, an echo, a cut-out, a title or a copy that only sounds is no
cut, a layer split in two and going on is one shot, a cutaway is two cuts, there and back, a
dissolve cuts in its middle, and a precomp's own cuts count (*proposed*). `lungecuta audio-check`,
`op sfx --on cuts`, `lint` and the techniques that go on a cut ask the same module, so a cut is
one thing to all of them.

`joins` lists every cut with how far the eye has to go, the change of light and colour, how
unlike the two pictures are and which way each side moves. Its `join` is what is on the cut: a
transition, a technique whose style is over within a second of it, or an effect or a light over
that cut and no other; and where nothing is, `cut`, or within one clip `punch-in` where the take
goes on at another size and `jump` where it skips. `signals` lists the places worth a look, each
with what was measured, why it may be a fault and which note says more. They are not verdicts,
and a cut that a technique or a transition is on is never called an accident.

| signal | when | from |
| --- | --- | --- |
| `nothing_on_screen`, `dark_first_frame` | no layer at all; a first frame under L\* 5 | *proposed* |
| `slow_start` | under 0.4 L\* a frame moves in the first second and no cut comes for 3 s | *proposed*; TikTok asks for the proposition within 3 s |
| `short_last_shot`, `sound_cut_off` | a last shot shorter than the usual one; over -35 dBFS in the last tenth of a second | *proposed* |
| `equal_lengths`, `flat_pace` | 5 shots in a row of one length; from 8 shots up, `varied` under 0.15 (about 11 %) with the oddest shot left out | *proposed* |
| `cut_on_every_beat` | 8 beats in a row with a cut on each | *proposed* |
| `against_the_song` | cutting rate and loudness correlate under -0.4 over the parts, and so far under for so many parts that chance does it less than one time in twenty (Fisher's z) | *proposed* |
| `alike` | feature prints nearer than 0.5, but for jump cuts from the third in an edit on and a take that goes on a tenth larger or smaller | *proposed*, on one film: its 29 cuts were 0.69 to 1.25 apart (`bench/shots_check.py`), a jump cut in one of its set-ups 0.30 to 0.33 |
| `eye_jumps` | the eye goes over 0.35 of the frame's width into a shot under 1 s | *proposed* |
| `light_jumps`, `colour_jumps` | over 20 L\*; over 15 in a\*b\* | *proposed* |
| `movement_against` | both sides move at 0.15 frame widths a second or more, against each other | *proposed* |
| `read_too_fast` | over 20 characters a second, 12 in Korean | Netflix's style guides |
| `small_type` | under 2.5 % of the frame's height at its largest | *proposed* |
| `outside_safe_area` | 16:9: within 5 % of an edge; vertical: 14 % at the top, 35 % at the bottom, 6 % at the sides | EBU R 95, graphics safe area; Meta's Reels ads |
| `words_on_a_face` | over a fifth of a face covered | *proposed* |
| `hidden_letters` | more than two thirds of a letter's ink under the footage and precomps above its page, on all but one of up to five frames through its stay; `reads` gives the text with `_` for each | *proposed*, by eye on one word behind two people: a letter 57 % covered was still read, one 90 % covered was not |
| `flashes` | more than three general flashes a second over a quarter of a 10 degree field | WCAG 2.2, as `lungecuta flash` has it |
| `many_transitions`, `effects_on_most_cuts` | over 3 kinds; on over half of at least 8 cuts | *proposed* |

The pictures come from the clips' proxies through the editor's preview, so what a review costs
grows with the edit's length and not with its size: 16 to 48 s for edits of about 10 s, on a
machine busy with other jobs (`bench/RESULTS.md`). Two things are therefore not in them: a datamosh, and the
graphics over footage, whose words are read from their pages instead. So `flashes` speaks of the
footage only, and `lungecuta flash` on a draft decides.

`--like NAME` puts the edit's numbers beside a study's, a row each.

## What it cannot do

It measures pictures and sounds, not whether they move anyone. A video can have no signal and
be dull, and a good one can have several. The notes say so and the guide asks the agent to show
the person early and to believe them over the numbers.
