"""`orvima live` started by another program, which keeps its end of the pipe open."""

import subprocess
import sys
import threading

HEAR = "from orvima import cli\nfor line in cli._typed_lines():\n    print(ascii(line.strip()), flush=True)\n"


def _start(code):
    return subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    )


def test_a_library_can_load_while_nothing_is_typed():
    code = (
        "import threading, time\nfrom orvima import cli\n"
        "threading.Thread(target=lambda: list(cli._typed_lines()), daemon=True).start()\n"
        "time.sleep(0.5)\nimport numpy\nprint('loaded', flush=True)\n"
    )
    p = _start(code)
    late = threading.Timer(30, p.kill)
    late.start()
    try:
        assert p.stdout.readline().strip() == "loaded"
    finally:
        late.cancel()
        p.kill()
        p.communicate()


def test_words_arrive_while_the_pipe_stays_open():
    p = _start(HEAR)
    late = threading.Timer(30, p.kill)
    late.start()
    try:
        for words in ("make it blue", "żółty", "stop"):
            p.stdin.write(words + "\n")
            p.stdin.flush()
            assert p.stdout.readline().strip() == ascii(words)
    finally:
        late.cancel()
        p.kill()
        p.communicate()


def test_the_last_words_count_without_a_new_line():
    out, _ = _start(HEAR).communicate("wait\ngo on", timeout=30)
    assert out.split("\n")[:2] == ["'wait'", "'go on'"]


def test_words_from_a_file(tmp_path):
    said = tmp_path / "said.txt"
    said.write_text("wait\nstop\n", encoding="utf-8")
    with said.open() as f:
        out = subprocess.run([sys.executable, "-c", HEAR], stdin=f, capture_output=True, text=True, timeout=30).stdout
    assert out.split() == ["'wait'", "'stop'"]
