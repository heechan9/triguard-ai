"""Strict replay input and write-once publication for offline experiments."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def encoded(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def strict_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field in replay JSON.")
    return obj


def read_replay(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=strict_object)
    if not isinstance(value, dict):
        # In particular, JSON null must never disable --verify.
        raise ValueError("Expected a replay object.")
    encoded(value)  # Reject non-finite values, including overflow, before model fitting.
    return value


def check_lock(current, previous):
    """Check the entire record, including source versions and numerical representation."""
    if encoded(current) != encoded(previous):
        raise ValueError("REPLAY_MISMATCH: compare sources, packages, model, input and output hashes.")


def publish(path, result, prior=None):
    """Finish comparison and writing before exposing a new name. Never replace a file."""
    if prior is not None:
        check_lock(result, prior)
    payload = encoded(result)
    # Stage on the destination volume. An existence check alone races another writer.
    path = Path(path)
    temp = NamedTemporaryFile(dir=path.parent, prefix=".replay-", delete=False)
    try:
        with temp:
            temp.write(payload + b"\n")
        if os.name == "nt":
            os.rename(temp.name, path)  # Windows rename fails if the destination exists.
        else:
            os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return payload
