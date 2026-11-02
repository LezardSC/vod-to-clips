"""Vertical placement of the hook and chat pop-ups: subtitles come first, then TikTok's UI zones."""

from . import config

GAP = 30
Band = tuple[int, int]


def hook_x(width: int) -> int:
    """Left edge of a box centred in the strip between the left margin and TikTok's right-hand buttons."""
    return config.SAFE_LEFT_X + (config.SAFE_RIGHT_X - config.SAFE_LEFT_X - width) // 2


def place(height: int, preferred: int, taken: list[Band], top: int, bottom: int = config.SAFE_BOTTOM_Y) -> int | None:
    """Top y of a box of `height` closest to `preferred` that touches no `taken` band and stays inside
    [top, bottom]; None if there is no room."""
    cands = {preferred}
    for a, b in taken:
        cands |= {a - GAP - height, b + GAP}
    ok = [y for y in cands
          if y >= top and y + height <= bottom and all(y + height <= a or y >= b for a, b in taken)]
    return min(ok, key=lambda y: (abs(y - preferred), y)) if ok else None


def place_fit(height: int, preferred: int, taken: list[Band], top: int,
              bottom: int = config.SAFE_BOTTOM_Y) -> tuple[int, float]:
    """Like `place`, but a box that fits nowhere is scaled down (returned factor) into the largest free gap."""
    y = place(height, preferred, taken, top, bottom)
    if y is not None:
        return y, 1.0
    gaps, cur = [], top
    for a, b in sorted(taken):
        if a >= bottom:
            break
        if a - cur > 0:
            gaps.append((cur, a))
        cur = max(cur, b)
    gaps.append((cur, bottom))
    start, end = max(gaps, key=lambda g: g[1] - g[0])
    room = max(end - start - 2 * GAP, 1)
    return start + GAP, min(1.0, room / height)
