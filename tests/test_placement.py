from factory import config
from factory.placement import GAP, hook_x, place, place_fit

SUBS = [config.SUB_BAND]


def test_hook_box_stays_left_of_tiktok_buttons():
    for w in (300, 700, 900):
        assert hook_x(w) >= config.SAFE_LEFT_X
        assert hook_x(w) + w <= config.SAFE_RIGHT_X


def test_box_clear_of_subtitles_stays_where_it_was_asked():
    below = config.SUB_BAND[1] + 100
    assert place(200, below, SUBS, top=160) == below


def test_two_line_hook_over_subtitles_moves_above_them():
    y = place(205, config.SUB_BAND[0] - 125, SUBS, top=160)  # overlaps the top of the band: above is closer
    assert y == config.SUB_BAND[0] - GAP - 205


def test_box_moves_below_subtitles_when_no_room_above():
    y = place(300, config.SUB_BAND[0] + 20, SUBS, top=config.SUB_BAND[0] - 50)
    assert y == config.SUB_BAND[1] + GAP
    assert y + 300 <= config.SAFE_BOTTOM_Y


def test_box_avoids_other_bands_too():
    hook = (860, 1065)
    y = place(150, 880, SUBS + [hook], top=160)
    assert all(y + 150 <= a or y >= b for a, b in SUBS + [hook])


def test_oversized_box_is_scaled_into_the_largest_gap():
    y, scale = place_fit(900, 300, SUBS, top=160)
    assert scale < 1.0
    assert y + 900 * scale <= config.SAFE_BOTTOM_Y
    assert not (y < config.SUB_BAND[1] and y + 900 * scale > config.SUB_BAND[0])


def test_bottom_bound():
    for pref in (200, 900, 1300):
        y = place(200, pref, SUBS, top=160, bottom=1100)
        assert y is None or y + 200 <= 1100
    y, scale = place_fit(1500, 300, SUBS, top=160, bottom=1100)
    assert y + 1500 * scale <= 1100
