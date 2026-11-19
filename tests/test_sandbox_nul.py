import os

import pytest

from amazon_agent import sandbox


def test_null_device_allowed_other_paths_blocked():
    assert sandbox._is_null_device("nul") and sandbox._is_null_device("NUL")
    assert sandbox._is_null_device("\\\\.\\nul") and sandbox._is_null_device("/dev/null")
    assert sandbox._is_null_device(os.devnull)
    assert not sandbox._is_null_device("nul.txt") and not sandbox._is_null_device("C:\\data\\nul\\x")
