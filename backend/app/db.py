from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException

from .config import atomic_write


COLLECTION_COLUMNS = """
    id TEXT PRIMARY KEY, name TEXT NOT NULL, is_system INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
    parent_id TEXT REFERENCES collections(id) ON DELETE CASCADE
"""
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY, arxiv_id TEXT UNIQUE, source TEXT NOT NULL, title TEXT NOT NULL,
    authors TEXT NOT NULL, abstract TEXT NOT NULL, published_date TEXT, page_count INTEGER NOT NULL,
    pdf_path TEXT NOT NULL, markdown_path TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collections ({COLLECTION_COLUMNS});
CREATE TABLE IF NOT EXISTS saved_papers (
    item_key TEXT PRIMARY KEY, paper_id TEXT, arxiv_id TEXT, source TEXT NOT NULL, title TEXT NOT NULL,
    authors TEXT NOT NULL, abstract TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', published_date TEXT,
    year INTEGER, image_url TEXT, pdf_url TEXT, venue TEXT, topics TEXT NOT NULL DEFAULT '[]',
    votes INTEGER, views INTEGER, citation_count INTEGER, github_stars INTEGER, comments_count INTEGER,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_items (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    item_key TEXT NOT NULL REFERENCES saved_papers(item_key) ON DELETE CASCADE,
    added_at TEXT NOT NULL, PRIMARY KEY (collection_id, item_key)
);
CREATE INDEX IF NOT EXISTS collection_items_key ON collection_items(item_key);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers ON DELETE CASCADE,
    role TEXT NOT NULL, content TEXT NOT NULL, quote_text TEXT, quote_page INTEGER, crop_id TEXT,
    attached_paper_ids TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS translations (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers ON DELETE CASCADE, page INTEGER,
    source_text TEXT NOT NULL DEFAULT '', crop_id TEXT, translated_text TEXT NOT NULL,
    target_lang TEXT NOT NULL DEFAULT 'zh', model TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS translations_paper ON translations(paper_id);
CREATE TABLE IF NOT EXISTS highlights (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers ON DELETE CASCADE,
    page INTEGER NOT NULL, text TEXT NOT NULL, rects TEXT NOT NULL, note TEXT, color TEXT
);
CREATE TABLE IF NOT EXISTS crops (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers ON DELETE CASCADE,
    page INTEGER NOT NULL, bbox TEXT NOT NULL, caption TEXT NOT NULL, is_ppt_clip INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS archives (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers ON DELETE CASCADE,
    title TEXT NOT NULL, markdown TEXT NOT NULL, feishu_doc_id TEXT NOT NULL, feishu_url TEXT NOT NULL,
    archived_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_paper ON messages(paper_id);
CREATE INDEX IF NOT EXISTS highlights_paper ON highlights(paper_id);
CREATE INDEX IF NOT EXISTS crops_paper ON crops(paper_id);
CREATE INDEX IF NOT EXISTS archives_paper ON archives(paper_id, archived_at DESC);
"""
PAPERS = """
SELECT p.*,
    (SELECT count(*) FROM messages WHERE paper_id=p.id) AS message_count,
    (SELECT count(*) FROM translations WHERE paper_id=p.id) AS translation_count,
    (SELECT count(*) FROM highlights WHERE paper_id=p.id) AS highlight_count,
    (SELECT count(*) FROM crops WHERE paper_id=p.id) AS crop_count,
    (SELECT count(*) FROM crops WHERE paper_id=p.id AND is_ppt_clip) AS ppt_clip_count,
    (SELECT feishu_url FROM archives WHERE paper_id=p.id ORDER BY archived_at DESC, rowid DESC LIMIT 1) AS feishu_url
FROM papers AS p
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def safe_id(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise HTTPException(400, "Invalid paper or annotation ID")
    return value


def record(row):
    item = dict(row)
    for key in {"authors", "rects", "bbox", "attached_paper_ids", "topics", "source_item"} & item.keys():
        if item[key] is not None:
            item[key] = json.loads(item[key])
    if "is_ppt_clip" in item:
        item["is_ppt_clip"] = bool(item["is_ppt_clip"])
    return item


def insert(conn, table, data):
    # Table and column names are fixed by repository methods, never request input.
    keys = ", ".join(data)
    placeholders = ", ".join("?" for _ in data)
    conn.execute(f"INSERT INTO {table} ({keys}) VALUES ({placeholders})", tuple(data.values()))


def upsert_saved_paper(conn, body, timestamp):
    data = body.model_dump()
    for field in ("authors", "topics"):
        data[field] = json.dumps(data[field], ensure_ascii=False)
    fields = ", ".join(data)
    values = ", ".join(":" + key for key in data)
    # Only update fields actually supplied. A sparse reader snapshot must
    # preserve discovery metrics when adding an existing paper to a folder.
    updates = ", ".join(f"{key}=excluded.{key}" for key in data
                        if key in body.model_fields_set and key != "item_key" and data[key] is not None)
    conn.execute(f"""INSERT INTO saved_papers ({fields}, saved_at) VALUES ({values}, :saved_at)
                     ON CONFLICT(item_key) DO UPDATE SET {updates}
                     WHERE excluded.source NOT IN ('upload', 'url', 'arxiv')
                        OR saved_papers.source IN ('upload', 'url', 'arxiv')""", dict(data, saved_at=timestamp))


class Library:
    def __init__(self, directory: Path):
        self.path = directory / "paper_studio.db"
        self.papers = directory / "papers"

    @contextmanager
    def connect(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn

    def initialize(self):
        self.papers.mkdir(parents=True, exist_ok=True)
        # DROP TABLE would cascade into collection_items with foreign keys enabled.
        # This connection is private to initialization. All application connections enforce FKs.
        with closing(sqlite3.connect(self.path, timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            if "parent_id" not in {row["name"] for row in conn.execute("PRAGMA table_info(collections)")}:
                conn.execute(f"CREATE TABLE collections_new ({COLLECTION_COLUMNS})")
                fields = "id, name, is_system, sort_order, created_at"
                conn.execute(f"INSERT INTO collections_new ({fields}) SELECT {fields} FROM collections")
                conn.execute("DROP TABLE collections")
                conn.execute("ALTER TABLE collections_new RENAME TO collections")
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("Foreign key violation during collections migration")
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS collections_root_name
                            ON collections(name) WHERE parent_id IS NULL""")
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS collections_child_name
                            ON collections(parent_id, name) WHERE parent_id IS NOT NULL""")
            if "source_item" not in {row["name"] for row in conn.execute("PRAGMA table_info(papers)")}:
                conn.execute("ALTER TABLE papers ADD COLUMN source_item TEXT")
            conn.execute("""CREATE INDEX IF NOT EXISTS papers_source_item
                            ON papers(json_extract(source_item, '$.item_key'))""")
            conn.execute("""INSERT OR IGNORE INTO collections (id, name, is_system, sort_order, created_at)
                            VALUES ('read-later', '稍后读', 1, 0, ?)""", (now(),))

    def folder(self, paper_id):
        return self.papers / safe_id(paper_id)

    def png(self, paper_id, crop_id):
        return self.folder(paper_id) / "crops" / (safe_id(crop_id) + ".png")

    def list(self):
        with self.connect() as conn:
            return [record(r) for r in conn.execute(PAPERS + " ORDER BY updated_at DESC, p.rowid DESC")]

    def get(self, paper_id, source_item=None):
        with self.connect(write=source_item is not None) as conn:
            return self._imported(conn, paper_id, source_item)

    def _imported(self, conn, paper_id, source_item):
        paper = self._get(conn, paper_id)
        if not source_item or paper["source_item"]:
            return paper
        paper["source_item"] = source_item.model_dump()
        conn.execute("UPDATE papers SET source_item=? WHERE id=?", (source_item.model_dump_json(), paper_id))
        # A URL imported before catalog metadata was available can already be saved.
        local_key = "local:" + paper_id
        previous = conn.execute("SELECT saved_at FROM saved_papers WHERE item_key=?", (local_key,)).fetchone()
        if previous and source_item.item_key != local_key:
            upsert_saved_paper(conn, source_item, previous["saved_at"])
            conn.execute("""INSERT INTO collection_items (collection_id, item_key, added_at)
                            SELECT collection_id, ?, added_at FROM collection_items WHERE item_key=?
                            ON CONFLICT(collection_id, item_key) DO UPDATE SET added_at=max(added_at, excluded.added_at)""",
                         (source_item.item_key, local_key))
            conn.execute("DELETE FROM saved_papers WHERE item_key=?", (local_key,))
        return paper

    @staticmethod
    def _get(conn, paper_id):
        row = conn.execute(PAPERS + " WHERE p.id=?", (safe_id(paper_id),)).fetchone()
        if row is None:
            raise HTTPException(404, "Paper not found")
        return record(row)

    def create(self, paper_id, metadata, pdf, markdown, source_item=None):
        directory = self.folder(paper_id)
        created = False
        try:
            with self.connect(write=True) as conn:
                if conn.execute("SELECT 1 FROM papers WHERE id=?", (paper_id,)).fetchone():
                    return self._get(conn, paper_id)
                if directory.exists():
                    # A previous process exited after creating files and before its
                    # transaction committed. Keep that copy while rebuilding the paper.
                    directory.rename(self.papers / f".interrupted-{paper_id}-{uuid4().hex}")
                directory.mkdir()
                created = True
                (directory / "crops").mkdir()
                (directory / "paper.pdf").write_bytes(pdf)
                (directory / "paper.md").write_text(markdown, encoding="utf-8")
                timestamp = now()
                insert(conn, "papers", {
                    **metadata, "id": paper_id, "authors": json.dumps(metadata["authors"]),
                    "pdf_path": str(directory / "paper.pdf"), "markdown_path": str(directory / "paper.md"),
                    "source_item": source_item.model_dump_json() if source_item else None,
                    "created_at": timestamp, "updated_at": timestamp,
                })
                return self._get(conn, paper_id)
        except BaseException:
            if created:
                shutil.rmtree(directory)
            raise

    @contextmanager
    def paper_lock(self, paper_id):
        # Serialize publication and deletion for this paper across server workers.
        self.get(paper_id)
        try:
            lock = (self.folder(paper_id) / ".archive.lock").open("a")
        except FileNotFoundError:
            raise HTTPException(404, "Paper not found") from None
        with lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.get(paper_id)
            yield

    def delete(self, paper_id):
        directory = self.folder(paper_id)
        with self.paper_lock(paper_id), TemporaryDirectory(dir=self.papers) as temp:
            detached = Path(temp) / "deleted"
            try:
                with self.connect(write=True) as conn:
                    conn.execute("DELETE FROM papers WHERE id=?", (paper_id,))
                    directory.rename(detached)
            except BaseException:
                if detached.exists():
                    detached.rename(directory)
                raise

    def detail(self, paper_id):
        with self.connect() as conn:
            item = self._get(conn, paper_id)
            overview = self.folder(paper_id) / "overview.md"
            item["overview"] = overview.read_text(encoding="utf-8") if overview.exists() else ""
            for table in ("highlights", "crops", "messages"):
                rows = conn.execute(f"SELECT * FROM {table} WHERE paper_id=? ORDER BY rowid", (paper_id,))
                item[table] = [record(row) for row in rows]
            rows = conn.execute("SELECT * FROM translations WHERE paper_id=? ORDER BY created_at ASC, rowid ASC", (paper_id,))
            item["translations"] = [record(row) for row in rows]
            return item

    @contextmanager
    def edit(self, paper_id):
        with self.connect(write=True) as conn:
            result = conn.execute("UPDATE papers SET updated_at=? WHERE id=?", (now(), safe_id(paper_id)))
            if not result.rowcount:
                raise HTTPException(404, "Paper not found")
            yield conn

    def add_annotation(self, paper_id, annotation, png=None):
        table, field = ("highlights", "rects") if png is None else ("crops", "bbox")
        item = dict(annotation, id=uuid4().hex, paper_id=paper_id)
        path = None
        try:
            with self.edit(paper_id) as conn:
                page_count, = conn.execute("SELECT page_count FROM papers WHERE id=?", (paper_id,)).fetchone()
                if item["page"] > page_count:
                    raise HTTPException(400, "Page is outside this paper")
                insert(conn, table, {**item, field: json.dumps(item[field])})
                if png is not None:
                    path = self.png(paper_id, item["id"])
                    atomic_write(path, png)
        except BaseException:
            if path:
                path.unlink(missing_ok=True)
            raise
        return item

    @staticmethod
    def _crop(conn, paper_id, crop_id):
        row = conn.execute("SELECT * FROM crops WHERE paper_id=? AND id=?", (safe_id(paper_id), safe_id(crop_id))).fetchone()
        if not row:
            raise HTTPException(404, "Crop not found")
        return record(row)

    def crop(self, paper_id, crop_id):
        with self.connect() as conn:
            return self._crop(conn, paper_id, crop_id)

    def edit_crop(self, paper_id, crop_id, changes):
        with self.edit(paper_id) as conn:
            item = self._crop(conn, paper_id, crop_id)
            item.update(changes)
            conn.execute("UPDATE crops SET caption=?, is_ppt_clip=? WHERE paper_id=? AND id=?",
                         (item["caption"], item["is_ppt_clip"], paper_id, crop_id))
            return item

    def delete_annotation(self, paper_id, key, *, crop=False):
        table = "crops" if crop else "highlights"
        with self.edit(paper_id) as conn:
            result = conn.execute(f"DELETE FROM {table} WHERE paper_id=? AND id=?", (paper_id, safe_id(key)))
            if not result.rowcount:
                raise HTTPException(404, "Annotation not found")
            if crop:
                conn.execute("UPDATE messages SET crop_id=NULL WHERE paper_id=? AND crop_id=?", (paper_id, key))
                conn.execute("UPDATE translations SET crop_id=NULL WHERE paper_id=? AND crop_id=?", (paper_id, key))
                self.png(paper_id, key).unlink(missing_ok=True)

    def save_overview(self, paper_id, overview):
        with self.edit(paper_id):
            atomic_write(self.folder(paper_id) / "overview.md", overview.encode())

    def save_turn(self, paper_id, chat, answer):
        with self.edit(paper_id) as conn:
            base = {"paper_id": paper_id, "created_at": now()}
            insert(conn, "messages", {
                **base, "id": uuid4().hex, "role": "user", "content": chat.message,
                "quote_text": chat.quote_text, "quote_page": chat.quote_page, "crop_id": chat.crop_id,
                "attached_paper_ids": json.dumps(chat.attached_paper_ids),
            })
            message_id = uuid4().hex
            insert(conn, "messages", {**base, "id": message_id, "role": "assistant", "content": answer})
        return message_id

    def clear_messages(self, paper_id):
        with self.edit(paper_id) as conn:
            conn.execute("DELETE FROM messages WHERE paper_id=?", (paper_id,))

    def save_translation(self, paper_id, req, translated_text, model) -> dict:
        with self.edit(paper_id) as conn:
            # A crop may be deleted after the prompt is built, while the model streams.
            page, crop_id = req.page, req.crop_id
            if crop_id:
                crop = conn.execute("SELECT page FROM crops WHERE paper_id=? AND id=?", (paper_id, crop_id)).fetchone()
                if crop is None:
                    crop_id = None
                elif page is None:
                    page = crop["page"]
            item = {"id": uuid4().hex, "paper_id": paper_id, "page": page,
                    "source_text": req.text, "crop_id": crop_id, "translated_text": translated_text,
                    "target_lang": req.target_lang, "model": model, "created_at": now()}
            insert(conn, "translations", item)
            return item

    def delete_translation(self, paper_id, translation_id) -> None:
        with self.edit(paper_id) as conn:
            result = conn.execute("DELETE FROM translations WHERE paper_id=? AND id=?", (paper_id, translation_id))
            if not result.rowcount:
                raise HTTPException(404, "Translation not found")

    def clear_translations(self, paper_id) -> None:
        with self.edit(paper_id) as conn:
            conn.execute("DELETE FROM translations WHERE paper_id=?", (paper_id,))

    def archive(self, paper_id, title, markdown, doc_id, url):
        with self.edit(paper_id) as conn:
            insert(conn, "archives", {"id": uuid4().hex, "paper_id": paper_id, "title": title,
                "markdown": markdown, "feishu_doc_id": doc_id, "feishu_url": url, "archived_at": now()})
