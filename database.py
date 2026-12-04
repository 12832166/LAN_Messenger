import hashlib
import json
import os
import socket
import sqlite3
import threading
import time
import uuid
from datetime import datetime


def format_uk_timestamp(epoch: float) -> str:
    weekdays_uk = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]
    months_uk = [
        "Січ", "Лют", "Бер", "Кві", "Тра", "Чер",
        "Лип", "Сер", "Вер", "Жов", "Лис", "Гру",
    ]
    dt = datetime.fromtimestamp(epoch)
    wd = weekdays_uk[dt.weekday()]
    mon = months_uk[dt.month - 1]
    return f"{wd} {dt.day:02d} {mon} {dt.strftime('%H:%M:%S %Y')}"


class LocalDatabase:
    def __init__(self, db_path: str = "messenger_cache.db"):
        self.db_path = db_path
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self):
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    node_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    avatar_hash TEXT DEFAULT '',
                    theme TEXT DEFAULT 'dark'
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS peers (
                    node_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    tcp_port INTEGER NOT NULL,
                    last_seen REAL NOT NULL,
                    unread_count INTEGER DEFAULT 0,
                    avatar_hash TEXT DEFAULT '',
                    has_chat INTEGER DEFAULT 0
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS groups (
                    group_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    creator_id TEXT NOT NULL,
                    members_json TEXT NOT NULL,
                    member_names_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL DEFAULT 0,
                    unread_count INTEGER DEFAULT 0
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS left_groups (
                    group_id TEXT PRIMARY KEY,
                    left_at REAL NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    msg_uid TEXT UNIQUE,
                    chat_id TEXT NOT NULL,
                    is_group INTEGER DEFAULT 0,
                    sender_id TEXT NOT NULL,
                    sender_name TEXT DEFAULT '',
                    msg_type TEXT NOT NULL,
                    content TEXT NOT NULL,
                    file_path TEXT,
                    file_hash TEXT DEFAULT '',
                    file_size INTEGER DEFAULT 0,
                    timestamp TEXT NOT NULL,
                    created_at REAL DEFAULT 0,
                    is_read INTEGER DEFAULT 1
                )
            """)

            # Міграції для існуючих баз даних
            self._ensure_column(cur, "profile", "avatar_hash", "TEXT DEFAULT ''")
            self._ensure_column(cur, "profile", "theme", "TEXT DEFAULT 'dark'")
            self._ensure_column(cur, "peers", "avatar_hash", "TEXT DEFAULT ''")
            self._ensure_column(cur, "peers", "has_chat", "INTEGER DEFAULT 0")
            self._ensure_column(cur, "groups", "updated_at", "REAL DEFAULT 0")
            cur.execute("UPDATE groups SET updated_at = created_at WHERE updated_at IS NULL OR updated_at = 0")

            cur.execute("PRAGMA table_info(messages)")
            msg_cols = [row["name"] for row in cur.fetchall()]
            if "chat_id" not in msg_cols and "peer_id" in msg_cols:
                cur.execute("ALTER TABLE messages RENAME COLUMN peer_id TO chat_id")

            self._ensure_column(cur, "messages", "msg_uid", "TEXT")
            self._ensure_column(cur, "messages", "is_group", "INTEGER DEFAULT 0")
            self._ensure_column(cur, "messages", "sender_name", "TEXT DEFAULT ''")
            self._ensure_column(cur, "messages", "file_hash", "TEXT DEFAULT ''")
            self._ensure_column(cur, "messages", "file_size", "INTEGER DEFAULT 0")
            self._ensure_column(cur, "messages", "created_at", "REAL DEFAULT 0")
            self._ensure_column(cur, "messages", "is_read", "INTEGER DEFAULT 1")

            # Позначаємо has_chat = 1 лише для контактів, з якими вже є повідомлення
            cur.execute("""
                UPDATE peers SET has_chat = CASE
                    WHEN node_id IN (SELECT DISTINCT chat_id FROM messages WHERE is_group = 0) THEN 1
                    ELSE 0
                END
            """)

            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_uid ON messages(msg_uid)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, is_group, created_at)")
            self.conn.commit()

    @staticmethod
    def _ensure_column(cur: sqlite3.Cursor, table: str, col_name: str, col_def: str):
        cur.execute(f"PRAGMA table_info({table})")
        cols = [row["name"] for row in cur.fetchall()]
        if col_name not in cols:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    # -------------------- ПРОФІЛЬ --------------------

    def get_or_create_profile(self) -> tuple[str, str, str]:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT node_id, username, avatar_hash FROM profile WHERE id = 1")
            row = cur.fetchone()
            if row:
                return row["node_id"], row["username"], row["avatar_hash"] or ""

            node_id = str(uuid.uuid4())
            default_name = socket.gethostname()
            cur.execute(
                "INSERT INTO profile (id, node_id, username, avatar_hash) VALUES (1, ?, ?, '')",
                (node_id, default_name),
            )
            self.conn.commit()
            return node_id, default_name, ""

    def update_username(self, new_username: str):
        with self.lock:
            self.conn.execute(
                "UPDATE profile SET username = ? WHERE id = 1", (new_username,)
            )
            self.conn.commit()

    def update_my_avatar_hash(self, avatar_hash: str):
        with self.lock:
            self.conn.execute(
                "UPDATE profile SET avatar_hash = ? WHERE id = 1", (avatar_hash,)
            )
            self.conn.commit()

    def get_theme(self) -> str:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT theme FROM profile WHERE id = 1")
            row = cur.fetchone()
            val = (row["theme"] if row else None) or "dark"
            return val if val in ("dark", "light") else "dark"

    def set_theme(self, theme: str):
        clean_theme = theme if theme in ("dark", "light") else "dark"
        with self.lock:
            self.conn.execute(
                "UPDATE profile SET theme = ? WHERE id = 1", (clean_theme,)
            )
            self.conn.commit()

    # -------------------- КОНТАКТИ (PEERS) --------------------

    def upsert_peer(
        self,
        node_id: str,
        username: str,
        ip: str,
        tcp_port: int,
        avatar_hash: str | None = None,
        touch_last_seen: bool = True,
    ):
        now = time.time() if touch_last_seen else 0.0
        with self.lock:
            if avatar_hash is not None:
                self.conn.execute("""
                    INSERT INTO peers (node_id, username, ip, tcp_port, last_seen, unread_count, avatar_hash, has_chat)
                    VALUES (?, ?, ?, ?, ?, 0, ?, 0)
                    ON CONFLICT(node_id) DO UPDATE SET
                        username = CASE WHEN excluded.username != '' THEN excluded.username ELSE peers.username END,
                        ip = CASE WHEN excluded.ip != '' THEN excluded.ip ELSE peers.ip END,
                        tcp_port = CASE WHEN excluded.tcp_port > 0 THEN excluded.tcp_port ELSE peers.tcp_port END,
                        last_seen = CASE WHEN excluded.last_seen > 0 THEN excluded.last_seen ELSE peers.last_seen END,
                        avatar_hash = excluded.avatar_hash
                """, (node_id, username, ip, tcp_port, now, avatar_hash))
            else:
                self.conn.execute("""
                    INSERT INTO peers (node_id, username, ip, tcp_port, last_seen, unread_count, avatar_hash, has_chat)
                    VALUES (?, ?, ?, ?, ?, 0, '', 0)
                    ON CONFLICT(node_id) DO UPDATE SET
                        username = CASE WHEN excluded.username != '' THEN excluded.username ELSE peers.username END,
                        ip = CASE WHEN excluded.ip != '' THEN excluded.ip ELSE peers.ip END,
                        tcp_port = CASE WHEN excluded.tcp_port > 0 THEN excluded.tcp_port ELSE peers.tcp_port END,
                        last_seen = CASE WHEN excluded.last_seen > 0 THEN excluded.last_seen ELSE peers.last_seen END
                """, (node_id, username, ip, tcp_port, now))
            self.conn.commit()

    def ensure_peer_record(self, node_id: str, username: str = ""):
        """Гарантує наявність запису користувача в таблиці peers без створення приватного чату."""
        with self.lock:
            self.conn.execute("""
                INSERT INTO peers (node_id, username, ip, tcp_port, last_seen, unread_count, avatar_hash, has_chat)
                VALUES (?, ?, '', 0, 0, 0, '', 0)
                ON CONFLICT(node_id) DO UPDATE SET
                    username = CASE WHEN excluded.username != '' THEN excluded.username ELSE peers.username END
            """, (node_id, username or node_id[:8]))
            self.conn.commit()

    def get_all_peers(self) -> list[dict]:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM peers ORDER BY username COLLATE NOCASE ASC")
            return [dict(row) for row in cur.fetchall()]

    def get_peer(self, node_id: str) -> dict | None:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM peers WHERE node_id = ?", (node_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    # -------------------- СПІЛЬНІ ЧАТИ (GROUPS) --------------------

    def is_group_left(
        self,
        group_id: str,
        group_updated_at: float | None = None,
        force_readd: bool = False,
    ) -> bool:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT left_at FROM left_groups WHERE group_id = ?", (group_id,))
            row = cur.fetchone()
            if not row:
                return False
            if force_readd:
                cur.execute("DELETE FROM left_groups WHERE group_id = ?", (group_id,))
                self.conn.commit()
                return False
            left_at = float(row["left_at"] or 0.0)
            if group_updated_at is not None and float(group_updated_at) > left_at:
                cur.execute("DELETE FROM left_groups WHERE group_id = ?", (group_id,))
                self.conn.commit()
                return False
            return True

    def upsert_group(
        self,
        group_id: str,
        name: str,
        creator_id: str,
        members: list[str],
        member_names: dict[str, str],
        created_at: float,
        updated_at: float | None = None,
        increment_unread: bool = False,
        force_readd: bool = False,
    ) -> tuple[bool, bool]:
        """
        Створює або оновлює спільний чат.
        Повертає (is_new, membership_or_name_changed).
        """
        unique_members = list(dict.fromkeys(members))
        members_json = json.dumps(unique_members, ensure_ascii=False)
        names_json = json.dumps(member_names, ensure_ascii=False)
        eff_updated = updated_at if (updated_at and updated_at > 0) else created_at

        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT left_at FROM left_groups WHERE group_id = ?", (group_id,))
            left_row = cur.fetchone()
            if left_row:
                left_at = float(left_row["left_at"] or 0.0)
                if force_readd or eff_updated > left_at:
                    cur.execute("DELETE FROM left_groups WHERE group_id = ?", (group_id,))
                    if eff_updated <= left_at:
                        eff_updated = left_at + 0.001
                else:
                    return False, False

            cur.execute(
                "SELECT group_id, name, members_json, member_names_json, updated_at FROM groups WHERE group_id = ?",
                (group_id,),
            )
            existing = cur.fetchone()
            if existing:
                try:
                    merged_names = json.loads(existing["member_names_json"] or "{}")
                except Exception:
                    merged_names = {}
                merged_names.update(member_names)

                local_updated = float(existing["updated_at"] or 0.0)
                if eff_updated >= local_updated:
                    changed = (
                        existing["name"] != name
                        or existing["members_json"] != members_json
                    )
                    cur.execute("""
                        UPDATE groups
                        SET name = ?, members_json = ?, member_names_json = ?, updated_at = ?
                        WHERE group_id = ?
                    """, (name, members_json, json.dumps(merged_names, ensure_ascii=False), eff_updated, group_id))
                    self.conn.commit()
                    return False, changed
                else:
                    cur.execute("""
                        UPDATE groups SET member_names_json = ? WHERE group_id = ?
                    """, (json.dumps(merged_names, ensure_ascii=False), group_id))
                    self.conn.commit()
                    return False, False

            unread = 1 if increment_unread else 0
            cur.execute("""
                INSERT INTO groups (
                    group_id, name, creator_id, members_json, member_names_json, created_at, updated_at, unread_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (group_id, name, creator_id, members_json, names_json, created_at, eff_updated, unread))
            self.conn.commit()
            return True, True

    def add_group_members(
        self,
        group_id: str,
        new_members: dict[str, str],
        updated_at: float | None = None,
    ) -> dict | None:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM groups WHERE group_id = ?", (group_id,))
            row = cur.fetchone()
            if not row:
                return None
            prev_updated = float(row["updated_at"] or 0.0)
            now = max(updated_at or time.time(), prev_updated + 0.001)
            members = json.loads(row["members_json"] or "[]")
            member_names = json.loads(row["member_names_json"] or "{}")

            for mid, mname in new_members.items():
                if mid not in members:
                    members.append(mid)
                if mname:
                    member_names[mid] = mname

            cur.execute("""
                UPDATE groups
                SET members_json = ?, member_names_json = ?, updated_at = ?
                WHERE group_id = ?
            """, (json.dumps(members, ensure_ascii=False), json.dumps(member_names, ensure_ascii=False), now, group_id))
            self.conn.commit()

        return self.get_group(group_id)

    def remove_group_locally_on_leave(self, group_id: str, left_at: float | None = None):
        ts = left_at or time.time()
        with self.lock:
            cur = self.conn.cursor()
            cur.execute(
                "INSERT OR REPLACE INTO left_groups (group_id, left_at) VALUES (?, ?)",
                (group_id, ts),
            )
            cur.execute("DELETE FROM messages WHERE chat_id = ? AND is_group = 1", (group_id,))
            cur.execute("DELETE FROM groups WHERE group_id = ?", (group_id,))
            self.conn.commit()

    def get_group(self, group_id: str) -> dict | None:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM groups WHERE group_id = ?", (group_id,))
            row = cur.fetchone()
            if not row:
                return None
            d = dict(row)
            d["members"] = json.loads(d.get("members_json") or "[]")
            d["member_names"] = json.loads(d.get("member_names_json") or "{}")
            return d

    def get_groups_for_member(self, member_id: str) -> list[dict]:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM groups")
            result = []
            for row in cur.fetchall():
                d = dict(row)
                members = json.loads(d.get("members_json") or "[]")
                if member_id in members:
                    d["members"] = members
                    d["member_names"] = json.loads(d.get("member_names_json") or "{}")
                    result.append(d)
            return result

    # -------------------- СПИСКИ ДЛЯ ВКЛАДОК ("ЧАТИ" ТА "КОРИСТУВАЧІ ОНЛАЙН") --------------------

    def get_active_chats(self) -> list[dict]:
        """Повертає лише спільні чати та особисті чати, в яких вже є повідомлення."""
        with self.lock:
            cur = self.conn.cursor()
            chats: list[dict] = []

            # 1. Особисті чати, в яких є надіслані або отримані повідомлення
            cur.execute("""
                SELECT
                    p.*,
                    m.content AS last_msg_content,
                    m.msg_type AS last_msg_type,
                    m.sender_id AS last_msg_sender,
                    m.sender_name AS last_msg_sender_name,
                    m.created_at AS last_msg_time
                FROM peers p
                LEFT JOIN messages m ON m.id = (
                    SELECT id FROM messages
                    WHERE chat_id = p.node_id AND is_group = 0
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                )
                WHERE p.has_chat = 1 OR m.id IS NOT NULL
            """)
            for row in cur.fetchall():
                d = dict(row)
                d["is_group"] = False
                d["chat_id"] = d["node_id"]
                d["title"] = d["username"]
                d["sort_time"] = d["last_msg_time"] or d["last_seen"] or 0
                chats.append(d)

            # 2. Спільні чати
            cur.execute("""
                SELECT
                    g.*,
                    m.content AS last_msg_content,
                    m.msg_type AS last_msg_type,
                    m.sender_id AS last_msg_sender,
                    m.sender_name AS last_msg_sender_name,
                    m.created_at AS last_msg_time
                FROM groups g
                LEFT JOIN messages m ON m.id = (
                    SELECT id FROM messages
                    WHERE chat_id = g.group_id AND is_group = 1
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                )
            """)
            for row in cur.fetchall():
                d = dict(row)
                d["is_group"] = True
                d["chat_id"] = d["group_id"]
                d["title"] = d["name"]
                d["members"] = json.loads(d.get("members_json") or "[]")
                d["member_names"] = json.loads(d.get("member_names_json") or "{}")
                d["sort_time"] = d["last_msg_time"] or d["updated_at"] or d["created_at"] or 0
                chats.append(d)

            chats.sort(key=lambda c: (int(c.get("unread_count") or 0) > 0, c["sort_time"]), reverse=True)
            return chats

    def get_online_peers(self, online_timeout: float = 6.0) -> list[dict]:
        """Повертає всіх користувачів, які зараз знаходяться онлайн у локальній мережі."""
        cutoff = time.time() - online_timeout
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("""
                SELECT * FROM peers
                WHERE last_seen >= ?
                ORDER BY username COLLATE NOCASE ASC
            """, (cutoff,))
            return [dict(row) for row in cur.fetchall()]

    # -------------------- ПОВІДОМЛЕННЯ ТА СИНХРОНІЗАЦІЯ --------------------

    def add_message(
        self,
        chat_id: str,
        sender_id: str,
        msg_type: str,
        content: str,
        is_group: bool = False,
        sender_name: str = "",
        file_path: str | None = None,
        file_hash: str = "",
        file_size: int = 0,
        increment_unread: bool = False,
        msg_uid: str | None = None,
        created_at: float | None = None,
    ) -> tuple[bool, str]:
        """Додає повідомлення (ігнорує дублікати за msg_uid). Повертає (inserted, msg_uid)."""
        uid = msg_uid or str(uuid.uuid4())
        now = created_at if (created_at and created_at > 0) else time.time()
        ts = format_uk_timestamp(now)
        grp_flag = 1 if is_group else 0
        is_read_flag = 0 if increment_unread else 1

        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT id FROM messages WHERE msg_uid = ?", (uid,))
            if cur.fetchone():
                return False, uid

            cur.execute("""
                INSERT INTO messages (
                    msg_uid, chat_id, is_group, sender_id, sender_name,
                    msg_type, content, file_path, file_hash, file_size, timestamp, created_at, is_read
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                uid, chat_id, grp_flag, sender_id, sender_name,
                msg_type, content, file_path, file_hash, file_size, ts, now, is_read_flag
            ))

            if not is_group:
                cur.execute("""
                    INSERT INTO peers (node_id, username, ip, tcp_port, last_seen, unread_count, avatar_hash, has_chat)
                    VALUES (?, ?, '', 0, 0, 0, '', 1)
                    ON CONFLICT(node_id) DO UPDATE SET
                        has_chat = 1
                """, (chat_id, chat_id[:8]))

            if increment_unread:
                if is_group:
                    cur.execute(
                        "UPDATE groups SET unread_count = unread_count + 1 WHERE group_id = ?",
                        (chat_id,),
                    )
                else:
                    cur.execute(
                        "UPDATE peers SET unread_count = unread_count + 1 WHERE node_id = ?",
                        (chat_id,),
                    )
            self.conn.commit()
            return True, uid

    def get_messages(self, chat_id: str, is_group: bool = False) -> list[dict]:
        grp_flag = 1 if is_group else 0
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("""
                SELECT * FROM messages
                WHERE chat_id = ? AND is_group = ?
                ORDER BY created_at ASC, id ASC
            """, (chat_id, grp_flag))
            return [dict(row) for row in cur.fetchall()]

    def get_message_by_uid(self, msg_uid: str) -> dict | None:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM messages WHERE msg_uid = ?", (msg_uid,))
            row = cur.fetchone()
            return dict(row) if row else None

    def update_message_file_path(self, msg_uid: str, file_path: str):
        with self.lock:
            self.conn.execute(
                "UPDATE messages SET file_path = ? WHERE msg_uid = ?",
                (file_path, msg_uid),
            )
            self.conn.commit()

    def get_group_message_uids(self, group_id: str) -> list[str]:
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("""
                SELECT msg_uid FROM messages
                WHERE chat_id = ? AND is_group = 1 AND msg_uid IS NOT NULL
            """, (group_id,))
            return [row["msg_uid"] for row in cur.fetchall()]

    def get_group_messages_by_uids(self, group_id: str, uids: list[str]) -> list[dict]:
        if not uids:
            return []
        placeholders = ",".join("?" for _ in uids)
        with self.lock:
            cur = self.conn.cursor()
            cur.execute(f"""
                SELECT * FROM messages
                WHERE chat_id = ? AND is_group = 1 AND msg_uid IN ({placeholders})
                ORDER BY created_at ASC, id ASC
            """, [group_id] + list(uids))
            return [dict(row) for row in cur.fetchall()]

    def get_missing_local_group_files(self) -> list[dict]:
        """Повертає групові файлові повідомлення, файл для яких ще не завантажено на цей ПК."""
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("""
                SELECT * FROM messages
                WHERE is_group = 1 AND msg_type = 'file'
            """)
            missing = []
            for row in cur.fetchall():
                d = dict(row)
                fp = d.get("file_path") or ""
                if not fp or not os.path.exists(fp):
                    missing.append(d)
            return missing

    def compute_group_sync_digest(self) -> str:
        """Короткий хеш усіх спільних чатів та їхніх повідомлень для виявлення розбіжностей при синку."""
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("SELECT group_id, name, members_json, updated_at FROM groups ORDER BY group_id ASC")
            groups = cur.fetchall()
            cur.execute("""
                SELECT chat_id, msg_uid FROM messages
                WHERE is_group = 1 AND msg_uid IS NOT NULL
                ORDER BY chat_id ASC, msg_uid ASC
            """)
            msgs = cur.fetchall()

        h = hashlib.sha1()
        for g in groups:
            h.update(f"G:{g['group_id']}:{g['name']}:{g['members_json']}:{g['updated_at']};".encode("utf-8"))
        for m in msgs:
            h.update(f"M:{m['chat_id']}:{m['msg_uid']};".encode("utf-8"))
        return h.hexdigest()[:16]

    def clear_messages(self, chat_id: str, is_group: bool = False):
        grp_flag = 1 if is_group else 0
        with self.lock:
            self.conn.execute(
                "DELETE FROM messages WHERE chat_id = ? AND is_group = ?",
                (chat_id, grp_flag),
            )
            if is_group:
                self.conn.execute(
                    "UPDATE groups SET unread_count = 0 WHERE group_id = ?",
                    (chat_id,),
                )
            else:
                self.conn.execute(
                    "UPDATE peers SET unread_count = 0, has_chat = 0 WHERE node_id = ?",
                    (chat_id,),
                )
            self.conn.commit()

    def mark_as_read(self, chat_id: str, is_group: bool = False):
        grp_flag = 1 if is_group else 0
        with self.lock:
            if is_group:
                self.conn.execute(
                    "UPDATE groups SET unread_count = 0 WHERE group_id = ?",
                    (chat_id,),
                )
            else:
                self.conn.execute(
                    "UPDATE peers SET unread_count = 0 WHERE node_id = ?",
                    (chat_id,),
                )
            self.conn.execute(
                "UPDATE messages SET is_read = 1 WHERE chat_id = ? AND is_group = ? AND is_read = 0",
                (chat_id, grp_flag),
            )
            self.conn.commit()