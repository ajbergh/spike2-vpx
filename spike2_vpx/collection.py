"""Cached VPMU ROM set lookup for paired card images."""

from pathlib import Path

from spike2_vpx import vpmu


def cache_path(game, settings):
    cache = settings.get("vpmu_cache")
    if not isinstance(cache, dict):
        return None
    for filename, record in cache.items():
        if not isinstance(record, list) or len(record) != 3 or not record[0]:
            continue
        try:
            path = Path(filename)
            if Path(record[0][0]) != Path(game.image).resolve():
                continue
            if record == [vpmu.signature(Path(game.image)), vpmu.signature(path), vpmu.cache_builder()]:
                return path
        except (OSError, TypeError, IndexError, KeyError, ValueError):
            continue
    return None


def cached(game, settings):
    if game.imported_set:
        return game.imported_set
    path = cache_path(game, settings)
    return path.stem if path else ""
