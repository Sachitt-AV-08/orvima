"""vision_*: phrases, colours, faces and file names that are not English. Every picture is drawn here."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from orvima import vision  # noqa: E402

RED, GREEN, BLUE = (0, 0, 255), (0, 255, 0), (255, 0, 0)  # as OpenCV keeps them


def _save(path: Path, image) -> str:
    vision._save_png(path, image)
    return str(path)


def _face():
    image = np.full((400, 400, 3), 200, np.uint8)
    cv2.ellipse(image, (200, 190), (105, 135), 0, 0, 360, (40, 50, 70), -1)  # hair
    cv2.rectangle(image, (165, 290), (235, 370), (130, 160, 205), -1)
    cv2.ellipse(image, (200, 210), (88, 118), 0, 0, 360, (150, 180, 225), -1)
    for x in (164, 236):
        cv2.ellipse(image, (x, 188), (17, 8), 0, 0, 360, (245, 245, 245), -1)
        cv2.circle(image, (x, 188), 7, (50, 40, 30), -1)
        cv2.ellipse(image, (x, 168), (22, 6), 0, 180, 360, (40, 45, 60), 4)
    cv2.line(image, (196, 195), (190, 230), (120, 150, 195), 4)
    cv2.ellipse(image, (200, 234), (15, 7), 0, 0, 180, (110, 135, 185), 4)
    cv2.ellipse(image, (200, 266), (30, 11), 0, 0, 360, (90, 90, 190), -1)
    cv2.line(image, (172, 266), (228, 266), (60, 60, 130), 2)
    return cv2.GaussianBlur(image, (9, 9), 2.5)


@pytest.fixture
def abroad(tmp_path) -> Path:
    folder = tmp_path / "चित्र été 写真"
    folder.mkdir()
    return folder


# --------------------------------------------------------------- phrases ----


@pytest.fixture
def reads(monkeypatch, tmp_path):
    """Stand in for the text reader, with one box per word."""

    def words(*texts: str) -> None:
        boxes = [{"text": t, "x": 100 * i, "y": 10, "w": 90, "h": 20, "conf": 95 - i} for i, t in enumerate(texts)]
        monkeypatch.setattr(
            vision, "vision_ocr", lambda *_a, **_k: {
                "ok": True, "text": " ".join(texts), "boxes": boxes, "confidence": 95.0}
        )

    return words


def _find(query, **kwargs):
    return vision.vision_find_text("picture.png", query, **kwargs)


def test_a_phrase_is_one_match_with_a_box_round_all_of_it(reads):
    reads("Please", "place", "order", "now")
    found = _find("Place  Order")
    assert found["match_count"] == 1
    assert found["matches"] == [{"text": "place order", "x": 100, "y": 10, "w": 190, "h": 20, "conf": 93}]


@pytest.mark.parametrize("query", ["order place", "place now", "place order today", "order now please"])
def test_a_phrase_is_not_found_from_some_of_its_words(reads, query):
    reads("Please", "place", "order", "now")
    found = _find(query)
    assert found["ok"] is True
    assert found["found"] is False and found["matches"] == []


def test_every_place_a_phrase_appears_is_returned(reads):
    reads("Add", "to", "cart", "or", "add", "to", "list")
    assert [m["x"] for m in _find("add to")["matches"]] == [0, 400]
    assert _find("add to", case_sensitive=True)["match_count"] == 1
    assert _find("  ")["ok"] is False


@pytest.mark.parametrize(
    ("words", "query"),
    [(("Blogger", "inside"), "log in"), (("cat", "bob"), "a b")],
)
def test_pieces_of_other_words_are_not_the_phrase(reads, words, query):
    """The answer is a place to click, so "log in" must not be found inside "Blogger inside"."""
    reads(*words)
    assert _find(query)["found"] is False


@pytest.mark.skipif(not vision._tesseract_available(), reason="Tesseract is not installed")
def test_a_phrase_in_a_real_picture(abroad):
    image = np.full((220, 900, 3), 255, np.uint8)
    for i, line in enumerate(("Place order now", "Cancel this item")):
        cv2.putText(image, line, (30, 80 + 90 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 3, cv2.LINE_AA)
    path = _save(abroad / "पाठ.png", image)
    found = vision.vision_find_text(path, "place order")
    assert found["match_count"] == 1
    box = found["matches"][0]
    assert box["x"] < 60 and 200 < box["w"] < 300 and box["y"] < 80
    assert vision.vision_find_text(path, "order place")["found"] is False
    assert vision.vision_find_text(path, "cancel item")["found"] is False


# --------------------------------------------------------------- colours ----


def test_colours_are_red_green_blue_and_add_up(abroad):
    image = np.zeros((100, 200, 3), np.uint8)
    image[:, :100], image[:, 100:150], image[:, 150:] = RED, BLUE, GREEN
    seen = vision.vision_describe(_save(abroad / "रंग.png", image))
    assert seen["ok"] is True and (seen["width"], seen["height"]) == (200, 100)
    colours = seen["dominant_colors"]
    assert colours[0] == {"rgb": [255, 0, 0], "fraction": 0.5}
    assert {tuple(c["rgb"]) for c in colours if c["fraction"] > 0.2} == {(255, 0, 0), (0, 255, 0), (0, 0, 255)}
    assert sum(c["fraction"] for c in colours) == pytest.approx(1, abs=0.03)
    assert [c["fraction"] for c in colours] == sorted((c["fraction"] for c in colours), reverse=True)


def test_the_fractions_add_up_in_a_busy_picture(tmp_path):
    ramp = np.tile(np.linspace(0, 255, 256, dtype=np.uint8), (100, 1))
    path = _save(tmp_path / "ramp.png", np.dstack([ramp, ramp[:, ::-1], np.full_like(ramp, 90)]))
    colours = vision.vision_describe(path)["dominant_colors"]
    assert sum(c["fraction"] for c in colours) == pytest.approx(1, abs=0.03)
    assert all(abs(c["rgb"][0] - 90) <= 1 for c in colours), "red is the steady channel here"


# ----------------------------------------------------------------- faces ----


def test_faces_are_found_with_the_bundled_model(abroad):
    assert vision._FACE_MODEL.is_file()
    one = vision.vision_detect_faces(_save(abroad / "चेहरा.png", _face()))
    assert one["ok"] is True, one
    assert one["face_count"] == 1
    face = one["faces"][0]
    assert face["x"] < 200 < face["x"] + face["w"] and face["y"] < 210 < face["y"] + face["h"]
    assert 0.7 <= face["confidence"] <= 1
    two = vision.vision_detect_faces(_save(abroad / "two.png", np.hstack([_face(), _face()])))
    assert two["face_count"] == 2


def test_no_face_is_an_answer_and_a_missing_file_is_an_error(tmp_path):
    blank = vision.vision_detect_faces(_save(tmp_path / "blank.png", np.full((300, 300, 3), 128, np.uint8)))
    assert blank["ok"] is True and blank["face_count"] == 0 and blank["faces"] == []
    assert vision.vision_detect_faces(str(tmp_path / "gone.png"))["ok"] is False


def test_faces_work_when_orvima_is_installed_in_a_folder_with_other_letters(abroad, monkeypatch):
    """The model sits beside the code, so a Windows user called सचिन has it under such a path."""
    model = abroad / vision._FACE_MODEL.name
    shutil.copy(vision._FACE_MODEL, model)
    monkeypatch.setattr(vision, "_FACE_MODEL", model)
    found = vision.vision_detect_faces(_save(abroad / "face.png", _face()))
    assert found["ok"] is True, found["error"]
    assert found["face_count"] == 1


# ------------------------------------------------------------ file names ----


def test_video_frames_are_saved_and_read_under_any_name(abroad, tmp_path):
    plain = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(plain), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
    if not writer.isOpened():
        pytest.skip("this OpenCV cannot write video")
    for i in range(20):
        writer.write(np.full((120, 160, 3), 255 if i >= 10 else 0, np.uint8))
    writer.release()
    clip = abroad / "वीडियो.mp4"
    shutil.copy(plain, clip)

    made = vision.vision_video_frames(str(clip), count=2, output_dir=str(abroad / "फ्रेम"))
    assert made["ok"] is True and made["saved"] == 2, made
    first, second = (vision.vision_describe(f["path"]) for f in made["frames"])
    assert max(first["dominant_colors"][0]["rgb"]) < 20 and min(second["dominant_colors"][0]["rgb"]) > 235
    assert vision.vision_video_scene_changes(str(clip))["scene_cuts_found"] == 1


def test_a_template_is_found_under_any_name(abroad):
    scene = np.full((200, 300, 3), 255, np.uint8)
    cv2.circle(scene, (220, 90), 20, BLUE, -1)
    cv2.line(scene, (210, 80), (230, 100), RED, 3)
    whole = _save(abroad / "पूरा.png", scene)
    part = _save(abroad / "भाग.png", scene[60:120, 190:250])
    found = vision.vision_match_template(whole, part)
    assert found["match_count"] == 1
    assert (found["matches"][0]["center_x"], found["matches"][0]["center_y"]) == (220, 90)
