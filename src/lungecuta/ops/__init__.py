"""Edit operations (docs/design/06-editing.md#edit-operations): the functions `lungecuta op` and
the editor both call, so an agent never ripples a timeline by editing every later
layer's JSON by hand.

Each operation changes the fields After Effects' model says it changes (D11,
03-project-format.md#layer-timing): a move changes `start` and carries the keyframes; a
trim changes `in` or `out`; a slip changes `source_start`; slide, roll and ripple follow
from those. A value keeps the unit it was written in, so a beat-anchored edit stays
beat-anchored: the new time is computed in ticks and written back in the field's own
unit, which must hold it exactly (or, for beats, to the nearest tick). The comp file is
written only if it is still the one read, and each change is reported in editing terms.
"""
from __future__ import annotations

from .comps import new_comp, remove_comp
from .edit import Edit
from .effects import effect, uneffect
from .grading import look, set_grade, unlook
from .layers import delete, duplicate, isolate, stack
from .properties import KEYED, OWNERS, SETTABLE, key, key_position, move_key, remap, set_masks, set_value, speed, unkey
from .sounds import EVENTS, ROTATION, bed, duck, sfx, sound
from .styles import style, transition, unstyle, untransition
from .timing import captions, cut, graphic, hit, move, params, place, ripple_delete, roll, slide, slip, snap, split, trim


# Every edit operation by the name `lungecuta op` and the editor give it: the one table both use.
OPERATIONS = {
    "move": move, "trim": trim, "slip": slip, "slide": slide, "roll": roll, "ripple-delete": ripple_delete,
    "split": split, "snap": snap, "place": place, "style": style, "unstyle": unstyle, "key": key, "unkey": unkey,
    "set": set_value, "remap": remap, "grade": set_grade, "masks": set_masks, "transition": transition,
    "untransition": untransition, "look": look, "unlook": unlook, "sfx": sfx, "move-key": move_key,
    "graphic": graphic, "params": params, "speed": speed, "sound": sound, "duck": duck, "bed": bed,
    "cut": cut, "captions": captions, "hit": hit, "effect": effect, "uneffect": uneffect,
    "duplicate": duplicate, "stack": stack, "isolate": isolate, "delete": delete,
}

__all__ = ['EVENTS', 'Edit', 'bed', 'captions', 'cut', 'delete', 'duck', 'duplicate', 'effect', 'hit', 'isolate', 'stack', 'uneffect', 'KEYED', 'OWNERS', 'SETTABLE', 'ROTATION', 'graphic', 'key', 'key_position', 'look', 'move', 'move_key', 'new_comp', 'remove_comp', 'params', 'place', 'remap', 'ripple_delete', 'roll', 'set_grade', 'set_masks', 'set_value', 'sfx', 'slide', 'slip', 'snap', 'sound', 'speed', 'split', 'style', 'transition', 'trim', 'unkey', 'unlook', 'unstyle', 'untransition', 'OPERATIONS']
