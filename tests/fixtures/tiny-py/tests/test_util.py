import pytest

from tinypy.util import merge


def test_merge():
    assert merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_merge_none():
    with pytest.raises(TypeError):
        merge({}, None)
