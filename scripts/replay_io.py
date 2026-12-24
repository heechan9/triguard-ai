"""Strict replay input and write-once publication for offline experiments."""
from decimal import Decimal, InvalidOperation
import json
import logging
import math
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


def _replay_float(token):
    """Keep only decimals that round-trip through our JSON writer without changing value."""
    value = float(token)
    try:
        if math.isfinite(value) and Decimal(token) == Decimal(str(value)):
            return value
    except InvalidOperation as exc:
        raise ValueError("Invalid replay decimal.") from exc
    raise ValueError("Replay number loses precision or is out of range.")


def _replay_int(token):
    if token == "-0":
        raise ValueError("Integer conversion would erase the sign of -0.")
    return int(token)


def read_replay(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=strict_object,
                       parse_float=_replay_float, parse_int=_replay_int)
    if not isinstance(value, dict):
        # In particular, JSON null must never disable --verify.
        raise ValueError("Expected a replay object.")
    encoded(value)  # Reject nonstandard NaN/Infinity tokens and invalid Unicode before fitting.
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
    staging = Path(temp.name)
    try:
        with temp:
            temp.write(payload + b"\n")
        if os.name == "nt":
            os.rename(staging, path)  # Windows rename fails if the destination exists.
            staging = None  # The name was consumed. Never unlink a newly reused path.
        else:
            os.link(staging, path)
    finally:
        if staging is not None:
            try:
                staging.unlink(missing_ok=True)
            except OSError as exc:
                # Cleanup cannot undo a successful link or replace the primary write error.
                logging.getLogger(__name__).warning(
                    "REPLAY_CLEANUP_WARNING: could not remove temporary file %s (%s)", staging, exc)
    return payload
