"""Shortstat parsing for the source control summary."""

from core.git_diff import parse_shortstat


def test_parse_shortstat():
    text = " 3 files changed, 12 insertions(+), 4 deletions(-)\n"
    assert parse_shortstat(text) == (3, 12, 4)
    assert parse_shortstat(" 1 file changed, 1 insertion(+)\n") == (1, 1, 0)
    assert parse_shortstat("") == (0, 0, 0)
