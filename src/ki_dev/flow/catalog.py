"""Gemeinsame Katalogteile ohne stille Überschreibungen vereinen."""

from ki_dev.flow.contract import FlowError


def merge_shared(left: object, right: object, path: str) -> object:
    if isinstance(left, dict) and isinstance(right, dict):
        result = dict(left)
        for key, value in right.items():
            result[key] = (
                merge_shared(result[key], value, f"{path}.{key}")
                if key in result else value
            )
        return result
    if isinstance(left, list) and isinstance(right, list):
        return left + [value for value in right if value not in left]
    if left == right:
        return left
    raise FlowError(f"pattern_catalog: {path}: widersprüchlich")
