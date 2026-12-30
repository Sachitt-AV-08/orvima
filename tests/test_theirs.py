"""Jobs that are about the window in front, and jobs that only began while it was there."""

from __future__ import annotations

import pytest

from orvima import theirs


@pytest.mark.parametrize(("goal", "title", "app"), [
    ("type hello", "Untitled - Notepad", "notepad"),
    ("please scroll down", "Cart - Google Chrome", "chrome"),
    ("fill in the leave form for Friday", "Leave - Google Chrome", "chrome"),
    ("summarise this page", "News - Google Chrome", "chrome"),
    ("what is on my screen", "News - Google Chrome", "chrome"),
    ("where do I change the font", "Letter - Word", "winword"),
    ("make the heading bold in Word", "Letter - Word", "winword"),
    ("order it from Flipkart", "Flipkart - Google Chrome", "chrome"),
    ("find the cheapest one in the browser", "Shoes - Google Chrome", "chrome"),
    ("turn on Dark mode", "Settings", "applicationframehost"),  # a name in the window
    ("send it", "Compose - Google Chrome", "chrome"),
    ("open the File menu", "Letter - Word", "winword"),
])
def test_these_are_about_the_window_in_front(goal, title, app):
    assert theirs.about(goal, title, app, lambda: ["Dark mode", "File", "Save"])


@pytest.mark.parametrize("goal", [
    "Open Calculator and work out 47 times 12",
    "order a pizza for two",
    "play some music on Spotify",
    "text Ravi that I am late",
    "write an email to Ravi about lunch",
    "add milk to the list in Notepad",
    "search the web for the weather",
    "go to example.com and sign up",
    "open a new document and write a poem",
    "find the article about Hampi",
    "tell Ravi \"look at this here\"",
    "Turn on bluetooth",
    "send it on WhatsApp",
    "orvima, book a table for dinner",
    "",
])
def test_these_are_not(goal):
    title = "Orvima 0.4.0: the laptop app, lunch with Ravi - Google Chrome"
    assert not theirs.about(goal, title, "chrome", lambda: ["Home", "Search", "Save", "Open"])


def test_the_names_in_the_window_are_only_read_when_they_can_matter():
    def slow():
        raise AssertionError("read for nothing")

    assert theirs.about("type hello", "Notes", "notepad", slow)
    assert not theirs.about("order a pizza", "Notes", "notepad", slow)


def test_words_added_to_a_job_are_about_the_job():
    title = "Inbox - Google Chrome"
    for words in ("make it a large one", "change the size to large", "send it to Ravi", "press Save"):
        assert not theirs.about(words, title, "chrome", lambda: ["Save"], later=True)
    for words in ("do it here", "use the inbox in Chrome", "in this window"):
        assert theirs.about(words, title, "chrome", later=True)
