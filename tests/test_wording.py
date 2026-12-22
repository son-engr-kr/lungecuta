"""The words on graphics pages (src/lungecuta/wording.py), read from the pages themselves."""
import pytest

from clips import comp_json, put_comp
from lungecuta import wording
from lungecuta.comp import load_comp, resolve
from lungecuta.media import Project

# A page with a heading that stands from 0.5 s, a line that changes what it says at 1 s, a
# counter, words that never show, and a canvas
PAGE = """<!doctype html><html><head><title>not on screen</title><style>
html,body{margin:0;background:transparent;font:10px sans-serif}
div{position:absolute;white-space:nowrap}
</style></head><body>
<div id="title" style="left:32px;top:18px;font-size:18px"><span>Two</span> <b>words</b></div>
<div id="line" style="left:0;top:60px;font-size:7.2px"></div>
<div id="count" style="left:100px;top:0"></div>
<div style="visibility:hidden">hidden</div><div style="opacity:0.2">faint</div><div style="display:none">gone</div>
<canvas width="10" height="10"></canvas>
<script>
const line = document.getElementById("line"), count = document.getElementById("count");
window.renderAt = (t) => {
  document.getElementById("title").style.opacity = t < 0.5 ? 0 : 1;
  line.textContent = t < 1 ? "first line" : "and another";
  count.textContent = `${Math.floor(t * 10)} km`;
};
window.ready = true;
</script></body></html>"""


def read(project_dir, *, page=PAGE, comp=None, **layer):
    (project_dir / "graphics" / "words.html").write_text(page)
    made = comp or comp_json()
    made["layers"].append({"id": "words", "type": "graphics", "page": "graphics/words.html", "space": "display",
                           "start": "b:0", "out": "b:4"} | layer)
    put_comp(project_dir, made)
    project = Project.load(project_dir)
    resolved = resolve(project, load_comp(project, "main"))
    return resolved, wording.texts(project, resolved)


def test_what_is_written_and_for_how_long(cut_project):
    resolved, found = read(cut_project)
    texts = {text.text: text for text in found}
    assert set(texts) == {"Two words", "first line", "and another", "10 km"} and len(found) == 4
    seconds = lambda text: ((text.first - 8) / float(resolved.rate), (text.end - 8) / float(resolved.rate))  # b:0 is frame 8
    assert seconds(texts["Two words"]) == pytest.approx((0.5, 2.0), abs=0.12)
    assert seconds(texts["first line"]) == pytest.approx((0, 1.0), abs=0.12)
    assert seconds(texts["and another"]) == pytest.approx((1.0, 2.0), abs=0.12)
    (count,) = [text for text in found if text.text.endswith("km")]
    assert seconds(count) == pytest.approx((0, 2.0), abs=0.12)  # a number that runs on is one text
    assert texts["Two words"].size == pytest.approx(18 / 72) and texts["first line"].size == pytest.approx(0.1)
    left, top, right, bottom = texts["Two words"].boxes[texts["Two words"].middle]
    assert (left, top) == pytest.approx((0.25, 0.25), abs=0.03) and 0.7 < right < 1 and 0.4 < bottom < 0.65
    assert all(text.top for text in found)


def test_the_layers_transform_moves_its_words(cut_project):
    _, found = read(cut_project, transform={"scale": 0.5, "position": [0.25, 0.75]})
    title = next(text for text in found if text.text == "Two words")
    left, top, right, _ = title.boxes[title.middle]
    # the page's (0.25, 0.25) is a quarter of the frame from its middle, half that when it is half as large
    assert (left, top) == pytest.approx((0.25 - 0.125, 0.75 - 0.125), abs=0.02) and right < 0.5


def test_type_is_as_large_as_its_layer_makes_it(cut_project):
    size = lambda **transform: next(text.size for text in read(cut_project, transform=transform)[1] if text.text == "first line")
    assert size(scale=0.5) == pytest.approx(0.05) and size(position=[0.4, 0.5]) == pytest.approx(0.1)
    keyed = {"keys": [{"t": "0s", "v": 1.0}, {"t": "1s", "v": 3.0}]}  # as large as it gets while it is on screen
    assert size(scale=keyed) == pytest.approx(0.3, abs=0.02)


def test_words_inside_a_precomp_have_no_place(cut_project):
    card = comp_json(id="card", end="1s", beats=None, markers=[], layers=[])
    card.pop("beats")
    (cut_project / "graphics" / "words.html").write_text(PAGE)
    card["layers"] = [{"id": "words", "type": "graphics", "page": "graphics/words.html", "space": "display", "start": "0s", "out": "1s"}]
    put_comp(cut_project, card)
    comp = comp_json()
    comp["layers"].append({"id": "card", "type": "comp", "comp": "card", "start": "b:4", "out": "b:2"})
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    found = wording.texts(project, resolve(project, load_comp(project, "main")))
    assert {text.layer for text in found} == {"card/words"} and all(text.middle is None and not text.top for text in found)


def test_a_comp_without_pages_opens_no_browser(cut_project, monkeypatch):
    monkeypatch.setattr(wording.graphics, "chromium", None)
    project = Project.load(cut_project)
    assert wording.texts(project, resolve(project, load_comp(project, "main"))) == []


@pytest.mark.parametrize("text, kind", [("Forty years", "latin"), ("사십 년", "hangul"), ("서울 2026 Seoul 여름밤의", "hangul"),
                                        ("東京", None), ("ひらがな", None), ("2026", "latin")])
def test_how_a_text_is_read(text, kind):
    assert wording.script(text) == kind


def test_layers_are_summed_up():
    text = lambda words, first, end, size: wording.Text("title", words, first, end, size, True)
    (row,) = wording.summed([text("ten letters", 0, 30, 0.1), text("a much longer line", 30, 45, 0.04)], 30)
    assert row == {"layer": "title", "texts": 2, "characters_a_second": 23.5, "smallest_type": 0.04,
                   "quickest": {"text": "a much longer line", "at": "f:30", "characters_a_second": 36.0}}
