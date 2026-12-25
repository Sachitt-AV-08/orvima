"""Show the sun and the drawings on your own screen for about 30 seconds, to see how they look.

    python scripts/try_sun.py            the sun, what it says, and what Orvima draws
    python scripts/try_sun.py --voice    the same, with one spoken line
    python scripts/try_sun.py --draw     you get the pen; Esc or Done ends it

It draws over whatever is open, and clicks pass through. It clicks nothing, types nothing and changes nothing you own.
"""

from __future__ import annotations

import sys
import time


def main() -> int:
    if sys.platform != "win32":
        print("The sun and the drawings work on Windows only for now.")
        return 1
    from orvima import overlay, screen_draw, sun

    stage = overlay.stage()
    chosen = {**sun.settings(), "sun": True, "drawing": True}
    stage.settings(chosen)

    def rise() -> None:
        stage.sun = overlay.Sun(
            stage, place=chosen["place"], opened=lambda: print("A click on the sun opens Orvima."),
            chose=lambda what: print("From the menu:", what), placed=lambda place: print("It rests at", place),
        )
        stage.sun.rise()

    def says(*look: str) -> None:
        stage.do(lambda: stage.sun.show(look))

    try:
        stage.do(rise)
        if "--draw" in sys.argv:
            stage.draw(board="--board" in sys.argv)
            while stage.drawing:
                time.sleep(.2)
            time.sleep(3)
            return 0
        print("The sun is at the edge of the screen. Drag it, click it, or right-click it.")
        time.sleep(4)
        says("working", "Filling in the total", "")
        main_screen = next(m for m in stage.screens if m.main)
        left, top, right, bottom = main_screen.work
        x, y = (left + right) // 2, (top + bottom) // 2
        stage.add_mark(overlay.Mark("circle", (x - 90, y - 16, x + 90, y + 16), "This is a circle", seconds=9))
        time.sleep(2)
        stage.add_mark(overlay.Mark("underline", (x - 90, y + 150, x + 90, y + 180), "And a line under it", seconds=9))
        time.sleep(2)
        stage.add_mark(overlay.Mark("arrow", (x - 380, y - 230, x - 300, y - 200), "Look here", seconds=9))
        if "--voice" in sys.argv:
            print(screen_draw._speak("This is how I show you things.", {**chosen, "voice": True}))
        time.sleep(7)
        says("waiting", "Needs your yes", "Click to open Orvima")
        time.sleep(6)
        says("done", "Done", "")
        time.sleep(5)
        says("rest", "", "")
        time.sleep(4)
    except overlay.Refused as exc:
        print(exc)
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        stage.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
