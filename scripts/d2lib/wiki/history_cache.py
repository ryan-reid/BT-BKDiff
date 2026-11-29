"""Concurrent cache writes for wiki builds without changing history fingerprints."""

import json
import tempfile
from pathlib import Path

from d2lib.wiki.history import HistoryCollector


class WikiHistoryCollector(HistoryCollector):
    def cached(self, name, build):
        path = self.cache_dir / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = build()
            path.parent.mkdir(parents=True, exist_ok=True)
            contents = json.dumps(result, ensure_ascii=True, sort_keys=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
                ) as stream:
                    temporary = Path(stream.name)
                    stream.write(contents)
                try:
                    temporary.replace(path)
                except PermissionError:
                    # On Windows another worker can be reading an already published entry.
                    if not path.is_file():
                        raise
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return result
