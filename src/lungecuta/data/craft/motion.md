# Motion: camera moves, speed and effects

Movement is an exclamation mark. One is a point made, ten in a row are noise.

## Before you add one

Ask what it is for: to follow something, to arrive somewhere, to mark a hit, to join two
shots. "It was too plain" is not a reason; the shot is too long, or it is the wrong shot.
Editors complain of speed ramps with no purpose [1, 2], of snap zooms that nothing motivates
[3], and of dramatic transitions by the dozen [4].

One movement a shot. If the camera already moves in the footage, leave it alone.

## How things move

- Things with weight start slowly and stop slowly. A move that starts and stops at once, with
  even speed between, looks like a machine.
- Things that are drawn (type, lines, a zoom on a hit) start at full speed and settle: most of
  the way in the first third of the time.
- After a fast move comes a rest. The rest is what makes it look fast.
- An overshoot of a few per cent before settling reads as playful. Leave it out of anything
  serious.

## Speed

- A ramp runs fast *between* the things worth seeing and slow *on* them: quick approach,
  slow contact, quick away. Put the slowest point on the beat (`speed-ramp`).
- Slow motion shows what the eye misses: hair, water, a face changing, the top of a jump. On
  somebody walking it is only slow.
- Real frames beat made ones. Footage at 60 frames a second plays at 40 % in a 24 frame edit
  with nothing invented; below that `slow-motion` makes frames between, and arms crossing a
  body, spokes, water and railings can tear. Look at every invented stretch.
- `step-printing` and `stop-motion` drop images instead of adding them: a dream, a city at
  night, a drunken hour. A mood for one passage, not for one shot.

## Blur

A camera is usually set to a shutter near 180 degrees, about 1/48 s at 24 frames a second
[5], and the eye takes that much blur for normal. A move added afterwards has none of its own,
so give it a shutter: 180 to begin with, 360 for a whip or a zoom that should smear. Without
blur a fast move is a slide show.

## Moves worth having

- `slow-push`: 4 to 8 % over a whole shot. Hardly seen, and a still frame lives. Push in when
  a thought gets closer, pull out when it ends.
- `zoom-punch`: small, on beats, 3 to 8 %; large, once or twice, on the hits that matter.
- `shake`: gone within a third of a second, and only when something hit something.
- `handheld`: a little of it, on a shot from a tripod between shots from the hand.
- `whip`, `zoom-through`, `spin`: joins, not decoration, in the direction the shots move.

## Light

A flash is two or three frames, not ten. More than three bright flashes in a second can bring
on a seizure in people with photosensitive epilepsy: `lungecuta flash FILE` checks the render
against WCAG's threshold and names the shots, and a render that fails is not delivered. Not
only flashes do it: fire, a shaken bright picture, a white word somebody moves in front of.

## Check

Look at a move frame by frame (`lungecuta sheet COMP --every f:1 --from P --to P`): is there a
frame where the picture's edge shows, or that seems to belong to another shot? Then ask the
person to watch it once at full speed. You cannot see speed.

## Sources

1. Mascha Deikova, CineD (October 2026):
   https://www.cined.com/bending-time-mid-shot-zack-snyders-speed-ramp/
2. Logan Baker, No Film School (2021): https://nofilmschool.com/low-budget-video-edit
3. Logan Baker, PremiumBeat: https://www.premiumbeat.com/blog/snap-zoom-in-video-editing/
4. Envato's author hub (November 2025):
   https://author.envato.com/hub/video-motion-design-trends-2026/
5. RED: https://www.red.com/red-101/shutter-angle-tutorial
