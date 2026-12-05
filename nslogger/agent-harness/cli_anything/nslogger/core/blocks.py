"""Block structure analysis for NSLogger files."""
from __future__ import annotations
from datetime import datetime
from typing import Iterator, List, Dict, Any
from .message import LogMessage, MSG_TYPE_BLOCK_START, MSG_TYPE_BLOCK_END, MSG_TYPE_CLIENT_INFO


def iter_block_tree(messages: Iterator[LogMessage]):
    """Yield (depth, msg) tuples representing the block-indented structure."""
    depth = 0
    for msg in messages:
        if msg.message_type == MSG_TYPE_BLOCK_END:
            depth = max(0, depth - 1)
        yield depth, msg
        if msg.message_type == MSG_TYPE_BLOCK_START:
            depth += 1


def extract_clients(messages: Iterator[LogMessage]) -> List[Dict[str, Any]]:
    """Return a list of dicts for every client_info message in the stream."""
    clients = []
    for msg in messages:
        if msg.message_type == MSG_TYPE_CLIENT_INFO:
            clients.append({
                "sequence": msg.sequence,
                "timestamp": msg.timestamp.isoformat() if msg.timestamp else None,
                "client_name": msg.client_name,
                "client_version": msg.client_version,
                "os_name": msg.os_name,
                "os_version": msg.os_version,
                "machine": msg.machine,
            })
    return clients


def _merge_sort_key(msg: LogMessage) -> tuple[datetime, int, int]:
    ts = msg.timestamp
    if ts is None:
        return datetime.min, msg.timestamp_ms, msg.sequence
    # Plist datetimes already include (and may round) the fraction;
    # raw datetimes keep whole seconds and store the milliseconds separately.
    fraction_us = ts.microsecond if msg._timestamp_includes_fraction else msg.timestamp_ms * 1000
    return ts.replace(microsecond=0), fraction_us, msg.sequence


def merge_files(paths: List[str]) -> List[LogMessage]:
    """Load multiple NSLogger files and return messages sorted by timestamp."""
    from ..core.parser import parse_file
    all_msgs: List[LogMessage] = []
    for path in paths:
        all_msgs.extend(parse_file(path))
    all_msgs.sort(key=_merge_sort_key)
    return all_msgs
