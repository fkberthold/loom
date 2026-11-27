"""Tag graph-dolt drawers with upstream's own per-drawer entity extractor.

The Dolt store never kept entity tags, so a palace loaded from it has no
`entities` metadata and hallways --rebuild finds nothing. Upstream's miner
sets `entities` at mine time with miner._extract_entities_for_metadata
(regex over capitalized words plus the known-entity registry, no LLM).
This runs that same function over each drawer row of the COPY.
"""
import json, sqlite3, sys, time
import mempalace.miner as m

db = sys.argv[1]
c = sqlite3.connect(db)
cid = c.execute("select id from collections where name='mempalace_drawers'").fetchone()[0]
rows = c.execute("select id, document from documents where collection_id=?", (cid,)).fetchall()
t0 = time.time(); upd = []; tagged = 0
for i, (did, doc) in enumerate(rows):
    ents = m._extract_entities_for_metadata(doc)
    if ents:
        tagged += 1
        upd.append((ents, cid, did))
c.executemany("update documents set metadata_json=json_set(metadata_json,'$.entities',?) where collection_id=? and id=?", upd)
c.commit()
print(f"rows={len(rows)} tagged={tagged} wall={time.time()-t0:.1f}s")
