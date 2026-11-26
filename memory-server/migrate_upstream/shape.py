"""Shape exported Dolt drawer rows into upstream MemPalace's native rows."""
from datetime import datetime, timezone

CHUNK_SIZE = 800


def norm_filed_at(v):
    """Naive Dolt DATETIME -> upstream's persisted form (UTC, micros, +00:00)."""
    if not v:
        return ""
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return str(v)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="microseconds")


def norm_kg_time(v):
    """Naive datetime -> KG form: YYYY-MM-DD at midnight, else ...Z."""
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return str(v)
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    if (d.hour, d.minute, d.second, d.microsecond) == (0, 0, 0, 0):
        return d.strftime("%Y-%m-%d")
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def tags_string(tags):
    """Upstream 3.12 has no tag store and metadata values are scalars."""
    return f",{','.join(tags)}," if tags else ""


def to_meta(row):
    """Mirror tool_add_drawer's base_meta, with source values preserved."""
    filed_at = norm_filed_at(row.get("filed_at"))
    meta = {
        "wing": row["wing"],
        "room": row["room"],
        "source_file": row.get("source_file") or "",
        "added_by": row.get("added_by") or "dolt-import",
        "filed_at": filed_at,
        "last_modified": norm_filed_at(row.get("last_modified")) or filed_at,
        "chunk_index": int(row.get("chunk_index") or 0),
    }
    if row.get("parent_drawer_id"):
        meta["parent_drawer_id"] = row["parent_drawer_id"]
    if row.get("title"):
        meta["title"] = row["title"]
    if row.get("agent"):
        # Upstream's diary_read filters on this key.
        meta["agent"] = row["agent"]
    tags = tags_string(row.get("tags") or [])
    if tags:
        meta["tags"] = tags
    # Carry any extra scalar metadata (e.g. from the old Chroma palace).
    for k, v in (row.get("extra_meta") or {}).items():
        if k not in meta and isinstance(v, (str, int, float, bool)):
            meta[k] = v
    return meta


def closet_meta(row):
    """Mirror the miner's closet metadata (wing, room, source_file, filed_at)."""
    return {
        "wing": row["wing"],
        "room": row["room"],
        "source_file": row.get("source_file") or "",
        "filed_at": norm_filed_at(row.get("filed_at")),
    }


def native_rows(rows, stats, chunk_size=CHUNK_SIZE):
    """Yield ``(target, id, document, metadata)`` in upstream's native shape.

    ``target`` is "drawers" or "closets".
    """
    parents = {r["parent_drawer_id"] for r in rows if r.get("parent_drawer_id")}
    parent_rows = {r["id"]: r for r in rows if r["id"] in parents}
    for row in rows:
        rid = row["id"]
        text = row.get("text") or ""
        if rid.startswith("closet_"):
            # The miner packs closets whole and never chunks them. Dolt chunked
            # the long ones at 800 as if they were drawers, so keep the logical
            # closet and drop its chunk rows.
            if row.get("parent_drawer_id"):
                stats["closet_chunk_rows_skipped"] += 1
                continue
            stats["closets"] += 1
            yield "closets", rid, text, closet_meta(row)
            continue
        if rid in parents:
            stats["logical_parent_rows_skipped"] += 1
            continue
        diary = rid.startswith("diary_")
        pid = row.get("parent_drawer_id")
        if pid:
            meta = to_meta(row)
            parent = parent_rows.get(pid)
            if parent is not None:
                own = meta["filed_at"]
                meta["filed_at"] = norm_filed_at(parent.get("filed_at")) or own
                meta["last_modified"] = max(meta["filed_at"], own)
                tags = tags_string(parent.get("tags") or [])
                if tags:
                    meta["tags"] = tags
                else:
                    meta.pop("tags", None)
            if diary:
                meta["parent_entry_id"] = pid
            stats["chunk_rows"] += 1
            yield "drawers", rid, text, meta
            continue
        if len(text) > chunk_size:
            stats["long_rows_split"] += 1
            for i in range(0, len(text), chunk_size):
                idx = i // chunk_size
                meta = to_meta(row)
                meta["chunk_index"] = idx
                meta["parent_drawer_id"] = rid
                if diary:
                    meta["parent_entry_id"] = rid
                stats["split_chunks"] += 1
                yield "drawers", f"{rid}_chunk_{idx:06d}", text[i:i + chunk_size], meta
            continue
        stats["single_rows"] += 1
        yield "drawers", rid, text, to_meta(row)
