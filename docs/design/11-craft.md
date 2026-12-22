# Seeing a frame, a clip and a finished video

What an agent can measure before it cuts: what is in a frame (`lungecuta subject`), where a
clip's moments are (`lungecuta moments`) and how a video the person likes is cut (`lungecuta study`).
The measurements describe and do not judge, and nothing here changes a comp.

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
