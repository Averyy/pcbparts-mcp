"""Text that can be sent and stored. Standard library only: the scraper uses it too, and the scrape
workflow installs wafer and nothing else of this package's."""

import re
from typing import Any

_SURROGATE = re.compile("[\ud800-\udfff]")
_JSON_STRING = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"?', re.S)
MAX_JSON_NESTING = 100


def nested_too_deeply(text: str, limit: int = MAX_JSON_NESTING) -> bool:
    """Whether JSON text nests more than limit arrays and objects. Python's own limit varies: a few
    thousand levels up to 3.13, tens of thousands on Linux from 3.14."""
    if text.count("[") + text.count("{") <= limit:
        return False
    depth = 0
    for character in _JSON_STRING.sub("", text):
        if character in "[{":
            depth += 1
            if depth > limit:
                return True
        elif character in "]}":
            depth -= 1
    return False


def without_surrogates(value: Any, max_depth: int = 100, _depth: int = 0) -> Any:
    """A parsed JSON value with every unpaired surrogate as U+FFFD, in its keys, values and items down
    to max_depth. JSON's "\\ud83d" (half an emoji) parses to one, which UTF-8 and SQLite can't hold: one
    in a part's description failed the whole scrape, and one in an upstream reply failed the tool call.
    Applied where each upstream reply is parsed. The same object when nothing changed."""
    if isinstance(value, str):
        # isascii is instant and true of nearly every string
        return value if value.isascii() or not _SURROGATE.search(value) else _SURROGATE.sub("\ufffd", value)
    if _depth >= max_depth:
        return value
    if isinstance(value, (list, tuple)):
        items = [without_surrogates(item, max_depth, _depth + 1) for item in value]
        if all(new is old for new, old in zip(items, value)):
            return value
        return items if isinstance(value, list) else tuple(items)
    if isinstance(value, dict):
        pairs = [(without_surrogates(key, max_depth, _depth + 1), without_surrogates(item, max_depth, _depth + 1))
                 for key, item in value.items()]
        changed = any(k is not key or v is not item for (k, v), (key, item) in zip(pairs, value.items()))
        return dict(pairs) if changed else value
    return value
