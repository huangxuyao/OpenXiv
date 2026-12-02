import sqlite3

import pytest

from backend.app.db import Library

BASE = "/api/collections"
LATER = BASE + "/read-later"
ITEM = {
    "item_key": "arxiv:hep-th/9901001", "arxiv_id": "hep-th/9901001",
    "source": "hf", "title": "Example", "authors": ["A", "B"], "abstract": "Text",
    "topics": ["Physics"], "votes": 5,
}


async def folder(client, name, parent_id=None):
    result = await client.post(BASE, json={"name": name, "parent_id": parent_id})
    assert result.is_success, result.text
    return result.json()["id"]


async def test_seed_crud_and_protection(client, tmp_path):
    Library(tmp_path).initialize()
    state = (await client.get(BASE)).json()
    assert state["memberships"] == {}
    system, = state["collections"]
    assert system == {"id": "read-later", "name": "稍后读", "is_system": True,
                      "parent_id": None, "child_count": 0, "total_item_count": 0,
                      "item_count": 0, "preview_items": [], "created_at": system["created_at"]}
    custom = BASE + "/" + await folder(client, "  Methods  ")
    for name in ("Methods", "稍后读", "  "):
        assert (await client.post(BASE, json={"name": name})).status_code == 400
    assert (await client.patch(LATER, json={"name": "Change"})).status_code == 400
    assert (await client.delete(LATER)).status_code == 400
    assert (await client.patch(custom, json={"name": "稍后读"})).status_code == 400
    assert (await client.patch(custom, json={"name": "  "})).status_code == 400
    assert (await client.patch(custom, json={"name": "Reading"})).is_success
    rows = (await client.get(BASE)).json()["collections"]
    assert [row["name"] for row in rows] == ["稍后读", "Reading"]
    assert (await client.delete(custom)).is_success
    assert (await client.delete(custom)).status_code == 404


async def test_memberships_order_and_orphan_cleanup(client, tmp_path):
    custom = await folder(client, "Methods")
    custom_items = f"{BASE}/{custom}/items"
    later_items = LATER + "/items"
    other = {**ITEM, "item_key": "oa:W12/part?x=1&tag=2", "arxiv_id": None}
    for path, item in [(later_items, ITEM), (custom_items, other), (custom_items, ITEM),
                       (custom_items, other)]:
        assert (await client.post(path, json=item)).is_success
    state = (await client.get(BASE)).json()
    assert state["memberships"] == {ITEM["item_key"]: ["read-later", custom], other["item_key"]: [custom]}
    assert [row["item_count"] for row in state["collections"]] == [1, 2]
    rows = (await client.get(BASE + "/items")).json()
    assert [row["item_key"] for row in rows] == [ITEM["item_key"], other["item_key"]]
    first = rows[0]
    assert all(first[k] == v for k, v in ITEM.items())
    assert first["collection_names"] == ["稍后读", "Methods"]
    assert first["collection_ids"] == ["read-later", custom]
    assert (await client.get(BASE + "/items", params={"collection_id": "read-later"})).json() == [first]
    assert (await client.post(custom_items, json={**ITEM, "votes": 9})).is_success
    assert (await client.get(BASE + "/items")).json()[0]["votes"] == 9
    assert (await client.delete(later_items, params={"item_key": ITEM["item_key"]})).is_success
    assert (await client.delete(custom_items, params={"item_key": other["item_key"]})).is_success
    with sqlite3.connect(tmp_path / "paper_studio.db") as conn:
        assert conn.execute("SELECT item_key FROM saved_papers").fetchall() == [(ITEM["item_key"],)]
    assert (await client.post(later_items, json=other)).is_success
    assert (await client.post(custom_items, json=other)).is_success
    assert (await client.delete(f"{BASE}/{custom}")).is_success
    assert (await client.get(BASE)).json()["memberships"] == {other["item_key"]: ["read-later"]}
    with sqlite3.connect(tmp_path / "paper_studio.db") as conn:
        assert conn.execute("SELECT item_key FROM saved_papers").fetchall() == [(other["item_key"],)]


@pytest.mark.parametrize("method", ["get", "post", "delete"])
async def test_missing_folder(client, method):
    if method == "get":
        response = await client.get(BASE + "/items", params={"collection_id": "missing"})
    elif method == "post":
        response = await client.post(BASE + "/missing/items", json=ITEM)
    else:
        response = await client.delete(BASE + "/missing/items", params={"item_key": ITEM["item_key"]})
    assert response.status_code == 404
    assert (await client.get(BASE + "/items")).json() == []


async def test_create_folder_and_save_local_paper(client, paper):
    key = "local:" + paper["id"]
    item = {**paper, "paper_id": paper["id"], "item_key": key}
    folder = (await client.post(BASE, json={"name": "Notes", "paper": item})).json()
    assert folder["item_count"] == 1
    saved, = (await client.get(BASE + "/items")).json()
    assert saved["local_paper_id"] == paper["id"]
    assert saved["collection_ids"] == [folder["id"]]
    assert (await client.get(BASE)).json()["memberships"] == {key: [folder["id"]]}


async def test_existing_url_import_keeps_memberships_when_linked_to_catalog(client, pdf, monkeypatch):
    from backend.app.services import parser

    async def download(_):
        return pdf("Methods")

    monkeypatch.setattr(parser, "download_pdf", download)
    url = "https://papers.example/methods.pdf"
    path = "/api/papers/ingest/url"
    local = (await client.post(path, json={"url": url})).json()
    key = "local:" + local["id"]
    assert (await client.post(LATER + "/items", json={**local, "item_key": key, "paper_id": local["id"]})).is_success
    origin = {**ITEM, "item_key": "oa:W123", "arxiv_id": None, "source": "openalex",
              "paper_id": "https://openalex.org/W123", "pdf_url": url}
    custom = await folder(client, "Catalog")
    assert (await client.post(f"{BASE}/{custom}/items", json=origin)).is_success
    imported = (await client.post(path, json={"url": url, "source_item": origin})).json()
    assert imported["source_item"]["item_key"] == origin["item_key"]
    assert (await client.get(BASE)).json()["memberships"] == {origin["item_key"]: ["read-later", custom]}
    saved, = (await client.get(BASE + "/items")).json()
    assert saved["paper_id"] == origin["paper_id"] and saved["local_paper_id"] == local["id"]


async def test_folder_previews_use_membership_recency_and_cap(client, paper):
    custom = await folder(client, "Methods")
    entries = [{**ITEM, "item_key": f"oa:W{i}", "arxiv_id": None,
                "paper_id": f"W{i}", "image_url": f"https://example.org/{i}.png",
                "title": f"Paper {i}"} for i in range(4)]
    local = {**paper, "item_key": "local:" + paper["id"], "paper_id": paper["id"]}
    for item in [*entries, local]:
        assert (await client.post(LATER + "/items", json=item)).is_success
    for item in reversed(entries):
        assert (await client.post(f"{BASE}/{custom}/items", json=item)).is_success
    # An idempotent second drop must not change the order.
    assert (await client.post(f"{BASE}/{custom}/items", json=entries[3])).is_success
    later, methods = (await client.get(BASE)).json()["collections"]
    assert [row["item_key"] for row in later["preview_items"]] == [
        local["item_key"], entries[3]["item_key"], entries[2]["item_key"]]
    assert later["preview_items"][0]["local_paper_id"] == paper["id"]
    assert methods["item_count"] == 4
    assert methods["preview_items"] == [
        {field: item.get(field) for field in
         ("item_key", "paper_id", "local_paper_id", "arxiv_id", "image_url", "title")}
        for item in entries[:3]]
    saved = (await client.get(BASE + "/items")).json()
    assert saved[0]["item_key"] == entries[0]["item_key"]
    assert saved[0]["last_added_at"] > saved[0]["saved_at"]


@pytest.fixture
def legacy_library(tmp_path):
    library = Library(tmp_path)
    legacy = [("read-later", "稍后读", 1, 0, "first"), ("a", "Methods", 0, 3, "second")]
    links = [("read-later", "paper", "yesterday"), ("a", "paper", "today")]
    with sqlite3.connect(library.path) as conn:
        conn.executescript("""
            CREATE TABLE collections (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                is_system INTEGER NOT NULL DEFAULT 0, sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
            CREATE TABLE saved_papers (item_key TEXT PRIMARY KEY);
            CREATE TABLE collection_items (
                collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                item_key TEXT NOT NULL REFERENCES saved_papers(item_key) ON DELETE CASCADE,
                added_at TEXT NOT NULL, PRIMARY KEY(collection_id, item_key));
            INSERT INTO saved_papers VALUES ('paper');
        """)
        conn.executemany("INSERT INTO collections VALUES (?, ?, ?, ?, ?)", legacy)
        conn.executemany("INSERT INTO collection_items VALUES (?, ?, ?)", links)
    return library, legacy, links


def test_legacy_folder_migration_preserves_rows_memberships_and_constraints(legacy_library):
    library, legacy, links = legacy_library
    library.initialize()
    library.initialize()
    with library.connect(write=True) as conn:
        assert [tuple(row) for row in conn.execute(
            "SELECT id,name,is_system,sort_order,created_at,parent_id FROM collections ORDER BY sort_order"
        )] == [(*row, None) for row in legacy]
        assert [tuple(row) for row in conn.execute("SELECT * FROM collection_items ORDER BY added_at DESC")] == links
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        sql = "INSERT INTO collections (id,name,parent_id,created_at) VALUES (?, 'Methods', ?, 'now')"
        conn.execute(sql, ("nested", "a"))
        for duplicate_parent in [None, "a"]:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql, ("duplicate", duplicate_parent))
        conn.execute("DELETE FROM collections WHERE id='a'")
        assert conn.execute("SELECT 1 FROM collections WHERE id='nested'").fetchone() is None
        assert [tuple(row) for row in conn.execute("SELECT * FROM collection_items")] == links[:1]


def test_failed_legacy_migration_rolls_back(legacy_library):
    library, legacy, links = legacy_library
    with sqlite3.connect(library.path) as conn:
        conn.execute("INSERT INTO collection_items VALUES ('missing', 'paper', 'later')")
    with pytest.raises(sqlite3.IntegrityError, match="Foreign key"):
        library.initialize()
    with sqlite3.connect(library.path) as conn:
        assert "parent_id" not in [r[1] for r in conn.execute("PRAGMA table_info(collections)")]
        assert conn.execute("SELECT * FROM collections ORDER BY sort_order").fetchall() == legacy
        assert set(conn.execute("SELECT * FROM collection_items")) == {*links, ("missing", "paper", "later")}
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='collections_new'").fetchall()


async def test_nested_sibling_names_and_reparent(client):
    a = await folder(client, "Group A")
    b = await folder(client, "Group B")
    survey = await folder(client, "  Survey ", a)
    other = await folder(client, "Survey", b)
    leaf = await folder(client, "Notes", survey)
    assert (await client.post(BASE, json={"name": " sUrVeY ", "parent_id": a})).status_code == 400
    assert (await client.patch(f"{BASE}/{survey}", json={"parent_id": b})).status_code == 400
    assert (await client.patch(f"{BASE}/{survey}", json={"name": "Papers", "parent_id": b})).is_success
    assert (await client.patch(f"{BASE}/{other}", json={"name": " Review "})).is_success
    assert (await client.patch(f"{BASE}/{leaf}", json={"parent_id": None})).is_success
    rows = {r["id"]: r for r in (await client.get(BASE)).json()["collections"]}
    assert (rows[survey]["name"], rows[survey]["parent_id"]) == ("Papers", b)
    assert (rows[other]["name"], rows[other]["parent_id"]) == ("Review", b)
    assert rows[leaf]["parent_id"] is None
    assert rows[a]["child_count"] == 0 and rows[b]["child_count"] == 2


async def test_invalid_parents_cycles_and_subtree_depth(client):
    root = await folder(client, "Root")
    middle = await folder(client, "Middle", root)
    branch = await folder(client, "Branch", middle)
    leaf = await folder(client, "Leaf", branch)
    other = await folder(client, "Other")
    before = (await client.get(BASE)).json()
    for parent, status in [("missing", 404), ("read-later", 400), (leaf, 400)]:
        assert (await client.post(BASE, json={"name": "Invalid", "parent_id": parent})).status_code == status
    for node, parent, status in [(root, root, 400), (root, branch, 400), (root, other, 400),
                                 (leaf, "missing", 404), (leaf, "read-later", 400),
                                 ("read-later", other, 400)]:
        assert (await client.patch(f"{BASE}/{node}", json={"parent_id": parent})).status_code == status
    assert (await client.get(BASE)).json() == before
    assert (await client.patch(f"{BASE}/{middle}", json={"parent_id": other})).is_success


async def test_subtree_distinct_counts_previews_and_cascade(client, tmp_path):
    root = await folder(client, "Research")
    child = await folder(client, "Methods", root)
    leaf = await folder(client, "Survey", child)
    sibling = await folder(client, "Datasets", root)
    papers = [{**ITEM, "item_key": f"key{i}", "title": f"Paper {i}"} for i in range(4)]
    for node, i in [(leaf, 0), (child, 1), (leaf, 2), (sibling, 3), (sibling, 1), ("read-later", 0)]:
        assert (await client.post(f"{BASE}/{node}/items", json=papers[i])).is_success
    rows = {r["id"]: r for r in (await client.get(BASE)).json()["collections"]}
    for node, direct, total, children, preview in [
        (root, 0, 4, 2, [1, 3, 2]), (child, 1, 3, 1, [2, 1, 0]), (leaf, 2, 2, 0, [2, 0])
    ]:
        row = rows[node]
        assert (row["item_count"], row["total_item_count"], row["child_count"]) == (direct, total, children)
        assert [p["item_key"] for p in row["preview_items"]] == [papers[i]["item_key"] for i in preview]
    assert (await client.get(BASE + "/items", params={"collection_id": root})).json() == []
    assert (await client.delete(f"{BASE}/{root}")).is_success
    state = (await client.get(BASE)).json()
    assert [r["id"] for r in state["collections"]] == ["read-later"]
    assert state["memberships"] == {"key0": ["read-later"]}
    with Library(tmp_path).connect() as conn:
        assert [r["item_key"] for r in conn.execute("SELECT item_key FROM saved_papers")] == ["key0"]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
