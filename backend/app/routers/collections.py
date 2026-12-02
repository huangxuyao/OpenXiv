from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response

from ..db import now, record, upsert_saved_paper
from ..schemas import CreateCollection, Identifier, ItemKey, SavedPaper, UpdateCollection

router = APIRouter(prefix="/collections")
ORDER = "c.sort_order, c.created_at, c.id"
LOCAL_PAPER_ID = """(SELECT id FROM papers WHERE arxiv_id=s.arxiv_id
                       OR (s.item_key LIKE 'local:%' AND id=substr(s.item_key, 7))
                       OR json_extract(source_item, '$.item_key')=s.item_key LIMIT 1)"""


def require_folder(conn, folder_id, *, editable=False):
    row = conn.execute("SELECT name, parent_id, is_system FROM collections WHERE id=?", (folder_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "找不到此文件夹。")
    if editable and row["is_system"]:
        raise HTTPException(400, "稍后读是内置文件夹。")
    return row


def validate_parent(conn, parent_id, folder_id=None):
    depth = 0
    ancestor = parent_id
    while ancestor is not None:
        if ancestor == folder_id:
            raise HTTPException(400, "不能将文件夹移入自身或其子文件夹。")
        ancestor = require_folder(conn, ancestor, editable=True)["parent_id"]
        depth += 1

    height = 1
    if folder_id is not None and parent_id is not None:
        height = conn.execute("""WITH RECURSIVE subtree(id, height) AS (
            SELECT ?, 1 UNION ALL SELECT c.id, s.height + 1 FROM collections c
            JOIN subtree s ON c.parent_id=s.id)
            SELECT max(height) FROM subtree""", (folder_id,)).fetchone()[0]
    if depth + height > 4:
        raise HTTPException(400, "文件夹最多支持四层。")


def folder_name(conn, value, parent_id, folder_id=None):
    name = (value or "").strip()
    if not name:
        raise HTTPException(400, "请输入文件夹名称。")
    siblings = conn.execute("SELECT name FROM collections WHERE parent_id IS ? AND id IS NOT ?",
                            (parent_id, folder_id))
    if any(row["name"].strip().casefold() == name.casefold() for row in siblings):
        raise HTTPException(400, "同级文件夹名称已存在。")
    return name


def clean_orphans(conn):
    conn.execute("""DELETE FROM saved_papers WHERE NOT EXISTS
                    (SELECT 1 FROM collection_items WHERE item_key=saved_papers.item_key)""")


@router.get("")
def collections(request: Request):
    with request.app.state.library.connect() as conn:
        rows = conn.execute(f"""SELECT c.id, c.name, c.parent_id, c.is_system, c.created_at,
            (SELECT count(*) FROM collection_items WHERE collection_id=c.id) AS item_count,
            (SELECT count(*) FROM collections WHERE parent_id=c.id) AS child_count
            FROM collections c ORDER BY {ORDER}""")
        folders = {row["id"]: dict(row, is_system=bool(row["is_system"]), total_item_count=0, preview_items=[])
                   for row in rows}
        previews = conn.execute(f"""
            WITH RECURSIVE subtree(root, id) AS (
                SELECT id, id FROM collections UNION ALL
                SELECT t.root, c.id FROM subtree t JOIN collections c ON c.parent_id=t.id
            ), latest AS (
                SELECT t.root, i.item_key, max(i.added_at) AS added_at
                FROM subtree t JOIN collection_items i ON i.collection_id=t.id
                GROUP BY t.root, i.item_key
            ), ranked AS (
                SELECT root, item_key, count(*) OVER (PARTITION BY root) AS total,
                    row_number() OVER (PARTITION BY root ORDER BY added_at DESC, item_key) AS position
                FROM latest
            )
            SELECT ranked.root, ranked.total, s.item_key, s.paper_id, {LOCAL_PAPER_ID} AS local_paper_id,
                   s.arxiv_id, s.image_url, s.title
            FROM ranked JOIN saved_papers s USING (item_key)
            WHERE position <= 3 ORDER BY root, position""")
        for row in previews:
            preview = dict(row)
            folder = folders[preview.pop("root")]
            folder["total_item_count"] = preview.pop("total")
            folder["preview_items"].append(preview)
        memberships = {}
        for row in conn.execute(f"""SELECT i.item_key, c.id FROM collection_items i
                                    JOIN collections c ON c.id=i.collection_id ORDER BY {ORDER}"""):
            memberships.setdefault(row["item_key"], []).append(row["id"])
        return {"collections": list(folders.values()), "memberships": memberships}


@router.post("", status_code=201)
def create_folder(body: CreateCollection, request: Request):
    with request.app.state.library.connect(write=True) as conn:
        validate_parent(conn, body.parent_id)
        name = folder_name(conn, body.name, body.parent_id)
        folder_id, created = uuid4().hex, now()
        conn.execute("INSERT INTO collections(id, name, parent_id, sort_order, created_at) VALUES (?, ?, ?, 1, ?)",
                     (folder_id, name, body.parent_id, created))
        if body.paper:
            link_paper(conn, folder_id, body.paper)
        return {"id": folder_id, "name": name, "parent_id": body.parent_id, "is_system": False, "created_at": created, "item_count": int(body.paper is not None)}


@router.patch("/{collection_id}", status_code=204, response_class=Response)
def update_folder(collection_id: Identifier, body: UpdateCollection, request: Request):
    with request.app.state.library.connect(write=True) as conn:
        row = require_folder(conn, collection_id, editable=True)
        parent_id = body.parent_id if "parent_id" in body.model_fields_set else row["parent_id"]
        if parent_id != row["parent_id"]:
            validate_parent(conn, parent_id, collection_id)
        name = folder_name(conn, body.name if "name" in body.model_fields_set else row["name"],
                           parent_id, collection_id)
        conn.execute("UPDATE collections SET name=?, parent_id=? WHERE id=?", (name, parent_id, collection_id))
    return Response(status_code=204)


@router.delete("/{collection_id}", status_code=204, response_class=Response)
def delete(collection_id: Identifier, request: Request):
    with request.app.state.library.connect(write=True) as conn:
        require_folder(conn, collection_id, editable=True)
        conn.execute("DELETE FROM collections WHERE id=?", (collection_id,))
        clean_orphans(conn)
    return Response(status_code=204)


@router.get("/items")
def items(request: Request, collection_id: Identifier | None = None):
    with request.app.state.library.connect() as conn:
        if collection_id is not None:
            require_folder(conn, collection_id)
        rows = conn.execute(f"""
            WITH selected AS (
                SELECT item_key, max(added_at) AS latest FROM collection_items
                WHERE ? IS NULL OR collection_id=? GROUP BY item_key
            )
            SELECT s.*, max(i.added_at) OVER (PARTITION BY s.item_key) AS last_added_at,
                   c.id AS folder_id, c.name AS folder_name, {LOCAL_PAPER_ID} AS local_paper_id
            FROM selected JOIN saved_papers s USING (item_key)
            JOIN collection_items i USING (item_key) JOIN collections c ON c.id=i.collection_id
            ORDER BY selected.latest DESC, s.item_key, {ORDER}""", (collection_id, collection_id))
        result = {}
        for row in rows:
            key = row["item_key"]
            if key not in result:
                item = record(row)
                del item["folder_name"], item["folder_id"]
                result[key] = dict(item, collection_ids=[], collection_names=[])
            result[key]["collection_ids"].append(row["folder_id"])
            result[key]["collection_names"].append(row["folder_name"])
        return list(result.values())


@router.post("/{collection_id}/items", status_code=204, response_class=Response)
def save(collection_id: Identifier, body: SavedPaper, request: Request):
    with request.app.state.library.connect(write=True) as conn:
        require_folder(conn, collection_id)
        link_paper(conn, collection_id, body)
    return Response(status_code=204)


def link_paper(conn, collection_id, body):
    timestamp = now()
    upsert_saved_paper(conn, body, timestamp)
    conn.execute("INSERT OR IGNORE INTO collection_items VALUES (?, ?, ?)",
                 (collection_id, body.item_key, timestamp))


@router.delete("/{collection_id}/items", status_code=204, response_class=Response)
def unlink(collection_id: Identifier, item_key: ItemKey, request: Request):
    with request.app.state.library.connect(write=True) as conn:
        require_folder(conn, collection_id)
        conn.execute("DELETE FROM collection_items WHERE collection_id=? AND item_key=?", (collection_id, item_key))
        clean_orphans(conn)
    return Response(status_code=204)
