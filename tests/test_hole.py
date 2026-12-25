"""The pictures of Orvima's window falling into a black hole. No window is made here."""

import numpy as np
import pytest

from orvima import hole

AT, SIZE, MIDDLE, ROOM = (120, 40), (501, 303), (400, 440), (0, 0, 800, 500)


@pytest.fixture
def fall():
    picture = np.zeros((SIZE[1], SIZE[0], 4), np.uint8)
    picture[..., 0], picture[..., 1], picture[..., 3] = np.arange(SIZE[0]) % 251, np.arange(SIZE[1])[:, None] % 251, 255
    return hole.Fall(picture, AT, MIDDLE, ROOM, 1.0), picture


def _whole(fall, share):
    """The frame on the whole screen."""
    screen = np.zeros((ROOM[3], ROOM[2], 4), np.uint8)
    left, top, right, bottom = fall.box
    screen[top:bottom, left:right] = fall.draw(share)
    return screen


def test_it_starts_as_the_window_was_and_nothing_else(fall):
    fall, picture = fall
    screen = _whole(fall, 0)
    x, y = AT
    assert (screen[y : y + SIZE[1], x : x + SIZE[0]] == picture).all()
    screen[y : y + SIZE[1], x : x + SIZE[0]] = 0
    assert not screen.any()  # its edges are not drawn out over the screen


def test_it_falls_in_and_ends_as_a_small_sun(fall):
    fall, _picture = fall
    seen = [int((_whole(fall, t)[..., 3] > 0).sum()) for t in (.2, .4, .6, 1)]
    assert seen == sorted(seen, reverse=True) and seen[-1] < 100 * 100
    end = _whole(fall, 1)
    rows, columns = np.nonzero(end[..., 3])
    assert abs(rows.mean() - MIDDLE[1]) < 2 and abs(columns.mean() - MIDDLE[0]) < 2
    blue, _green, red, solid = end[MIDDLE[1], MIDDLE[0]]
    assert solid > 250 and red > 200 > blue


def test_the_hole_is_black_in_the_middle_and_opens_where_it_was_told(fall):
    fall, _picture = fall
    *colour, solid = _whole(fall, .5)[MIDDLE[1] - 12, MIDDLE[0]]
    assert max(colour) == 0 and solid >= 254


def test_nothing_of_the_last_frame_stays(fall):
    fall, picture = fall
    for share in (.1, .5, .3, .9, .7):
        again = hole.Fall(picture, AT, MIDDLE, ROOM, 1.0).draw(share)
        assert (fall.draw(share) == again).all()


def test_colours_stay_premultiplied(fall):
    fall, _picture = fall
    for share in (.3, .7, .85, .95):
        frame = fall.draw(share).astype(int)
        assert (frame[..., :3].max(axis=2) <= frame[..., 3] + 1).all()
