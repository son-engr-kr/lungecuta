# Colour: one world, then a mood

Match the shots before you give them a look. A look over shots that differ makes the
differences louder.

## In this order

1. **Exposure.** Bring the subject, not the frame, to the same brightness from shot to shot. A
   face half lit in one shot and bright in the next jumps at every cut.
2. **White.** Something neutral in each shot (a shirt, a wall, a road) should be neutral, or
   lean the same way as in its neighbours.
3. **Contrast.** Decide where black is. Clean black is modern and hard; lifted black is soft,
   old, a memory.
4. **The look**, once, over everything, as a look file that every shot links
   (`lungecuta op look`), so that changing it changes all of them.
5. **Accents**: one shot darker, one colour pulled out. Few.

`lungecuta review COMP` lists the cuts where light or colour jumps, and
`lungecuta scope COMP --at P` shows two shots on one scale.

Log footage comes in with its camera's own transform and is already a normal picture. Do not
add a "log to Rec.709" LUT on top: that applies the contrast twice.

## Skin

If there is a face, it decides. Grade until the skin looks healthy, and let the walls go where
they go. Skin that is green, grey or orange is seen by everyone, also by people who could not
say what is wrong.

## Mood

- Warm (towards orange) is near, past, safe. Cool (towards blue) is far, night, alone. The two
  together, warm on the person and cool behind, separate a subject from its ground.
- Dark with small lights is intimate or dangerous; bright and even is open, clean, a little
  empty.
- Fewer colours look designed: two families and neutrals. If a red sign fights the red dress,
  take the sign down.
- Less saturation is not the same as serious. Take it out of the shadows first; leave it in the
  skin.
- Teal shadows and orange faces on everything is the look of 2015.

## The change

One change of colour at the turn is worth more than ten looks: grey until the drop, and then
the world has its colour back (`colour-on-the-drop`). It only works if everything before it
really was held back.

## Texture

Grain, halation and a vignette make digital footage feel like a material (`film-look`), and
stop doing so the moment someone notices them. Set them until you see them, then halve them.

## Check

`lungecuta sheet COMP --every b:2`, small, from a distance: does one tile stick out? Then the
scopes: is black where you decided, is anything clipped that should have detail? You read
numbers better than you read colour. Leave the last word on skin to the person.
