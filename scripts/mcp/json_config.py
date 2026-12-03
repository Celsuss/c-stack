"""Small JSON/JSONC object editor; preserve text outside the edited member.

Mask comments and trailing commas with spaces so JSON decoder offsets still
refer to the original document. Validation rejects duplicates and malformed input.
"""

import json
import re


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key; resolve it before installing MCPs.")
        result[key] = value
    return result


DECODER = json.JSONDecoder(object_pairs_hook=unique_object)
TOKENS = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*[\s\S]*?\*/')


def clean(text, *, trailing=True):
    masked = TOKENS.sub(
        lambda m: m[0] if m[0].startswith('"') else re.sub(r"[^\r\n]", " ", m[0]), text
    )
    if not trailing:
        return masked
    # Strings must also be skipped when locating trailing commas.
    return re.sub(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])',
                  lambda m: " " if m[0] == "," else m[0], masked)


def parse(text):
    value = DECODER.decode(clean(text))
    if not isinstance(value, dict):
        raise ValueError("Harness configuration must be an object.")
    return value


def members(masked, separators, start):
    """Return (key, key_start, value_start, value_end, comma) for an object."""
    if masked[start] != "{":
        raise ValueError("Expected a JSON object for the MCP configuration.")
    pos = start + 1
    result = []
    while True:
        pos = re.compile(r"\s*").match(masked, pos).end()
        if masked[pos] == "}":
            return result, pos
        key_start = pos
        key, pos = DECODER.raw_decode(masked, pos)
        pos = masked.index(":", pos) + 1
        pos = re.compile(r"\s*").match(masked, pos).end()
        value_start = pos
        _, end = DECODER.raw_decode(masked, pos)
        pos = re.compile(r"\s*").match(separators, end).end()
        comma = pos if separators[pos] == "," else None
        result.append((key, key_start, value_start, end, comma))
        if comma is not None:
            pos += 1


def edit(text, path, value, *, remove=False):
    data = parse(text)
    masked = clean(text)
    separators = clean(text, trailing=False)
    start = len(masked) - len(masked.lstrip())
    for depth, key in enumerate(path):
        entries, close = members(masked, separators, start)
        found = next((entry for entry in entries if entry[0] == key), None)
        last = depth == len(path) - 1
        if found is None:
            if remove:
                return text
            nested = value
            for child in reversed(path[depth + 1:]):
                nested = {child: nested}
            insert = json.dumps(key) + ": " + json.dumps(nested, ensure_ascii=False, indent=2)
            # Insert before the closing brace, respecting an existing trailing comma.
            prefix = "" if not entries or entries[-1][4] is not None else ","
            result = text[:close] + prefix + "\n" + insert + "\n" + text[close:]
            break
        _, key_start, value_start, end, comma = found
        if not last:
            start = value_start
            continue
        if not remove:
            result = text[:value_start] + json.dumps(value, ensure_ascii=False, indent=2) + text[end:]
        elif comma is not None:
            result = text[:key_start] + text[comma + 1:]
        else:
            # The removed last member owns the previous separating comma, if any.
            previous = entries[-2] if len(entries) > 1 else None
            result = text[:key_start] + text[end:]
            if previous is not None:
                at = previous[4]
                result = result[:at] + result[at + 1:]
        break
    # Validate that the source edit has exactly the intended semantic effect.
    parent = data
    for key in path[:-1]:
        parent = parent.setdefault(key, {})
    if remove:
        parent.pop(path[-1], None)
    else:
        parent[path[-1]] = value
    if parse(result) != data:
        raise ValueError("JSON edit changed unrelated settings; refusing to write.")
    return result
