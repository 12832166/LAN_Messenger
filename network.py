import hashlib
import json
import os
import shutil
import socket
import struct
import threading
import time
import uuid
from PySide6.QtCore import QObject, Signal
from database import LocalDatabase

DISCOVERY_PORT = 37020
ONLINE_TIMEOUT = 6.0
BUFFER_SIZE = 65536


def compute_file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(BUFFER_SIZE):
            h.update(chunk)
    return h.hexdigest()


def recv_exact(sock: socket.socket, num_bytes: int) -> bytes | None:
    chunks = []
    received = 0
    while received < num_bytes:
        chunk = sock.recv(min(num_bytes - received, BUFFER_SIZE))
        if not chunk:
            return None
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)


def send_frame(sock: socket.socket, header: dict, file_path: str | None = None):
    header_bytes = json.dumps(header, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack("!I", len(header_bytes)) + header_bytes)
    if file_path and os.path.exists(file_path):
        with open(file_path, "rb") as f:
            while chunk := f.read(BUFFER_SIZE):
                sock.sendall(chunk)


def recv_frame_header(sock: socket.socket) -> dict | None:
    raw_len = recv_exact(sock, 4)
    if not raw_len:
        return None
    header_len = struct.unpack("!I", raw_len)[0]
    if header_len <= 0 or header_len > 10 * 1024 * 1024:
        return None
    header_bytes = recv_exact(sock, header_len)
    if not header_bytes:
        return None
    return json.loads(header_bytes.decode("utf-8"))


class NetworkManager(QObject):
    # Подієві сигнали: UI оновлюється ТІЛЬКИ при реальних змінах стану
    peer_updated = Signal()
    avatar_updated = Signal(str)          # peer_id
    group_updated = Signal(str)           # group_id
    message_received = Signal(str, bool)  # (chat_id, is_group)
    error_occurred = Signal(str)

    def __init__(
        self,
        db: LocalDatabase,
        node_id: str,
        username: str,
        download_dir: str = "received_files",
        avatars_dir: str = "avatars",
    ):
        super().__init__()
        self.db = db
        self.node_id = node_id
        self.username = username
        self.download_dir = download_dir
        self.avatars_dir = avatars_dir
        os.makedirs(self.download_dir, exist_ok=True)
        os.makedirs(self.avatars_dir, exist_ok=True)

        self.my_avatar_path = os.path.join(self.avatars_dir, "my_avatar.png")
        self.my_avatar_hash = self._compute_my_avatar_hash()

        self.running = True
        self.tcp_port = 0

        # Відстеження реальних змін стану вузлів (щоб не спамити UI при кожному heartbeat)
        self._peer_visual_state: dict[str, tuple[bool, str, str, int, str]] = {}
        self._peer_last_digest: dict[str, str] = {}
        self._peer_last_sync_ts: dict[str, float] = {}
        self._sync_in_progress: set[str] = set()
        self._avatar_fetching: set[str] = set()
        self._file_fetching: set[str] = set()
        self._state_lock = threading.Lock()

        self._init_tcp_server()

    def _compute_my_avatar_hash(self) -> str:
        if os.path.exists(self.my_avatar_path):
            try:
                h = compute_file_sha256(self.my_avatar_path)[:16]
                self.db.update_my_avatar_hash(h)
                return h
            except OSError:
                pass
        return ""

    def set_my_avatar_file(self, cropped_png_path: str):
        shutil.copy2(cropped_png_path, self.my_avatar_path)
        self.my_avatar_hash = self._compute_my_avatar_hash()
        self.avatar_updated.emit(self.node_id)

    def clear_my_avatar(self):
        if os.path.exists(self.my_avatar_path):
            try:
                os.remove(self.my_avatar_path)
            except OSError:
                pass
        self.my_avatar_hash = ""
        self.db.update_my_avatar_hash("")
        self.avatar_updated.emit(self.node_id)

    def get_peer_avatar_path(self, peer_id: str) -> str | None:
        if peer_id == self.node_id:
            return self.my_avatar_path if os.path.exists(self.my_avatar_path) else None
        candidate = os.path.join(self.avatars_dir, f"{peer_id}.png")
        return candidate if os.path.exists(candidate) else None

    def _init_tcp_server(self):
        self.tcp_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp_server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp_server.bind(("0.0.0.0", 0))
        self.tcp_server.listen(32)
        self.tcp_port = self.tcp_server.getsockname()[1]

    def start(self):
        threading.Thread(target=self._tcp_accept_loop, daemon=True).start()
        threading.Thread(target=self._udp_listen_loop, daemon=True).start()
        threading.Thread(target=self._udp_broadcast_loop, daemon=True).start()
        threading.Thread(target=self._offline_transition_monitor, daemon=True).start()

    def stop(self):
        self.running = False
        try:
            self.tcp_server.close()
        except OSError:
            pass

    def get_local_ips(self) -> list[str]:
        ips = set()
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith("127."):
                    ips.add(ip)
        except OSError:
            pass
        return sorted(ips)

    def _register_peer_activity(
        self,
        peer_id: str,
        username: str,
        ip: str,
        tcp_port: int,
        avatar_hash: str | None = None,
    ):
        """Оновлює peer у БД та генерує подію peer_updated ЛИШЕ якщо змінився його видимий стан."""
        self.db.upsert_peer(
            node_id=peer_id,
            username=username,
            ip=ip,
            tcp_port=tcp_port,
            avatar_hash=avatar_hash,
            touch_last_seen=True,
        )
        eff_hash = avatar_hash if avatar_hash is not None else ""
        new_state = (True, username, ip, tcp_port, eff_hash)
        changed = False
        with self._state_lock:
            prev = self._peer_visual_state.get(peer_id)
            if prev is None:
                changed = True
            else:
                # Якщо avatar_hash не передавався в TCP-заголовку, зберігаємо попередній
                if avatar_hash is None:
                    new_state = (True, username, ip, tcp_port, prev[4])
                if prev != new_state:
                    changed = True
            self._peer_visual_state[peer_id] = new_state

        if changed:
            self.peer_updated.emit()

    def _offline_transition_monitor(self):
        """Стежить лише за моментом переходу онлайн -> офлайн і сповіщає UI один раз при зміні."""
        while self.running:
            time.sleep(2.0)
            now = time.time()
            any_went_offline = False
            for peer in self.db.get_all_peers():
                pid = peer["node_id"]
                is_now_online = (now - float(peer.get("last_seen") or 0)) <= ONLINE_TIMEOUT
                with self._state_lock:
                    prev = self._peer_visual_state.get(pid)
                    if prev and prev[0] and not is_now_online:
                        self._peer_visual_state[pid] = (False, prev[1], prev[2], prev[3], prev[4])
                        any_went_offline = True
            if any_went_offline:
                self.peer_updated.emit()

    # ==================== UDP DISCOVERY + DIGEST GOSSIP ====================

    def _udp_broadcast_loop(self):
        while self.running:
            digest = self.db.compute_group_sync_digest()
            payload = json.dumps({
                "cmd": "HELLO",
                "node_id": self.node_id,
                "username": self.username,
                "tcp_port": self.tcp_port,
                "avatar_hash": self.my_avatar_hash,
                "group_digest": digest,
            }, ensure_ascii=False).encode("utf-8")

            local_ips = self.get_local_ips() or ["0.0.0.0"]
            for local_ip in local_ips:
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        sock.bind((local_ip, 0))
                        sock.sendto(payload, ("255.255.255.255", DISCOVERY_PORT))

                        if local_ip != "0.0.0.0":
                            subnet_bcast = ".".join(local_ip.split(".")[:3]) + ".255"
                            sock.sendto(payload, (subnet_bcast, DISCOVERY_PORT))
                except OSError:
                    continue

            time.sleep(2.0)

    def _udp_listen_loop(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", DISCOVERY_PORT))
        except OSError as e:
            self.error_occurred.emit(f"Помилка UDP порту {DISCOVERY_PORT}: {e}")
            return

        while self.running:
            try:
                data, addr = sock.recvfrom(4096)
                msg = json.loads(data.decode("utf-8"))
                if msg.get("cmd") == "HELLO":
                    sender_id = msg.get("node_id")
                    if not sender_id or sender_id == self.node_id:
                        continue

                    sender_ip = addr[0]
                    sender_port = int(msg.get("tcp_port", 0))
                    sender_name = msg.get("username", sender_ip)
                    remote_avatar_hash = msg.get("avatar_hash", "")
                    remote_digest = msg.get("group_digest", "")

                    self._register_peer_activity(
                        peer_id=sender_id,
                        username=sender_name,
                        ip=sender_ip,
                        tcp_port=sender_port,
                        avatar_hash=remote_avatar_hash,
                    )

                    # 1. Перевірка оновлення аватарки співрозмовника
                    self._maybe_fetch_avatar(sender_id, sender_ip, sender_port, remote_avatar_hash)

                    # 2. Перевірка необхідності Gossip-синхронізації спільних чатів
                    self._maybe_trigger_group_sync(sender_id, sender_ip, sender_port, remote_digest)

            except (json.JSONDecodeError, OSError, ValueError):
                continue
        sock.close()

    def _maybe_fetch_avatar(self, peer_id: str, ip: str, port: int, remote_hash: str):
        local_avatar = os.path.join(self.avatars_dir, f"{peer_id}.png")
        if not remote_hash:
            if os.path.exists(local_avatar):
                try:
                    os.remove(local_avatar)
                    self.avatar_updated.emit(peer_id)
                except OSError:
                    pass
            return

        if os.path.exists(local_avatar):
            try:
                if compute_file_sha256(local_avatar)[:16] == remote_hash:
                    return
            except OSError:
                pass

        with self._state_lock:
            if peer_id in self._avatar_fetching:
                return
            self._avatar_fetching.add(peer_id)

        threading.Thread(
            target=self._fetch_avatar_worker,
            args=(peer_id, ip, port, local_avatar),
            daemon=True,
        ).start()

    def _fetch_avatar_worker(self, peer_id: str, ip: str, port: int, save_path: str):
        try:
            with socket.create_connection((ip, port), timeout=5.0) as sock:
                send_frame(sock, {"type": "get_avatar", "sender_id": self.node_id})
                resp = recv_frame_header(sock)
                if resp and resp.get("type") == "avatar_data" and resp.get("status") == "ok":
                    filesize = int(resp.get("filesize", 0))
                    if 0 < filesize <= 5 * 1024 * 1024:
                        raw = recv_exact(sock, filesize)
                        if raw:
                            tmp_path = save_path + ".tmp"
                            with open(tmp_path, "wb") as f:
                                f.write(raw)
                            os.replace(tmp_path, save_path)
                            self.avatar_updated.emit(peer_id)
        except OSError:
            pass
        finally:
            with self._state_lock:
                self._avatar_fetching.discard(peer_id)

    def _maybe_trigger_group_sync(self, peer_id: str, ip: str, port: int, remote_digest: str):
        now = time.time()
        with self._state_lock:
            if peer_id in self._sync_in_progress:
                return
            last_digest = self._peer_last_digest.get(peer_id)
            last_ts = self._peer_last_sync_ts.get(peer_id, 0.0)
            my_digest = self.db.compute_group_sync_digest()

            need_sync = (
                last_digest is None
                or remote_digest != last_digest
                or (remote_digest != my_digest and (now - last_ts) > 4.0)
            )
            if not need_sync:
                return

            self._sync_in_progress.add(peer_id)
            self._peer_last_digest[peer_id] = remote_digest
            self._peer_last_sync_ts[peer_id] = now

        threading.Thread(
            target=self._run_group_sync_client,
            args=(peer_id, ip, port),
            daemon=True,
        ).start()

    # ==================== TCP SERVER & HANDLERS ====================

    def _tcp_accept_loop(self):
        while self.running:
            try:
                client_sock, addr = self.tcp_server.accept()
                threading.Thread(
                    target=self._handle_client,
                    args=(client_sock, addr[0]),
                    daemon=True,
                ).start()
            except OSError:
                break

    def _handle_client(self, sock: socket.socket, sender_ip: str):
        try:
            header = recv_frame_header(sock)
            if not header:
                return

            msg_type = header.get("type")
            sender_id = header.get("sender_id", "")
            sender_name = header.get("sender_name", sender_ip)
            sender_tcp_port = int(header.get("tcp_port", 0))

            if sender_id and sender_id != self.node_id and sender_tcp_port > 0:
                self._register_peer_activity(sender_id, sender_name, sender_ip, sender_tcp_port)

            if msg_type == "text":
                text = header["text"]
                uid = header.get("msg_uid") or str(uuid.uuid4())
                created_at = float(header.get("created_at") or time.time())
                inserted, _ = self.db.add_message(
                    chat_id=sender_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    msg_type="text",
                    content=text,
                    is_group=False,
                    increment_unread=True,
                    msg_uid=uid,
                    created_at=created_at,
                )
                if inserted:
                    self.message_received.emit(sender_id, False)

            elif msg_type == "file":
                filename = os.path.basename(header["filename"])
                filesize = int(header["filesize"])
                file_hash = header.get("file_hash", "")
                uid = header.get("msg_uid") or str(uuid.uuid4())
                created_at = float(header.get("created_at") or time.time())
                save_path = self._get_unique_filepath(filename)

                if self._receive_stream_to_file(sock, save_path, filesize):
                    inserted, _ = self.db.add_message(
                        chat_id=sender_id,
                        sender_id=sender_id,
                        sender_name=sender_name,
                        msg_type="file",
                        content=filename,
                        is_group=False,
                        file_path=os.path.abspath(save_path),
                        file_hash=file_hash,
                        file_size=filesize,
                        increment_unread=True,
                        msg_uid=uid,
                        created_at=created_at,
                    )
                    if inserted:
                        self.message_received.emit(sender_id, False)

            elif msg_type == "group_msg":
                self._handle_incoming_group_msg(sock, header, sender_ip, sender_tcp_port)

            elif msg_type == "sync_offer":
                self._handle_sync_offer(sock, header, sender_ip, sender_tcp_port)

            elif msg_type == "get_file":
                req_uid = header.get("msg_uid", "")
                msg_row = self.db.get_message_by_uid(req_uid)
                if msg_row and msg_row.get("file_path") and os.path.exists(msg_row["file_path"]):
                    fp = msg_row["file_path"]
                    fsize = os.path.getsize(fp)
                    send_frame(
                        sock,
                        {
                            "type": "file_data",
                            "status": "ok",
                            "filename": msg_row["content"],
                            "filesize": fsize,
                        },
                        file_path=fp,
                    )
                else:
                    send_frame(sock, {"type": "file_data", "status": "missing"})

            elif msg_type == "get_avatar":
                if os.path.exists(self.my_avatar_path):
                    fsize = os.path.getsize(self.my_avatar_path)
                    send_frame(
                        sock,
                        {
                            "type": "avatar_data",
                            "status": "ok",
                            "avatar_hash": self.my_avatar_hash,
                            "filesize": fsize,
                        },
                        file_path=self.my_avatar_path,
                    )
                else:
                    send_frame(sock, {"type": "avatar_data", "status": "none"})

        except Exception as e:
            self.error_occurred.emit(f"Помилка мережевого обміну: {e}")
        finally:
            sock.close()

    def _receive_stream_to_file(self, sock: socket.socket, save_path: str, filesize: int) -> bool:
        remaining = filesize
        try:
            with open(save_path, "wb") as f:
                while remaining > 0:
                    chunk = sock.recv(min(remaining, BUFFER_SIZE))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            if remaining == 0:
                return True
        except OSError:
            pass
        if os.path.exists(save_path):
            try:
                os.remove(save_path)
            except OSError:
                pass
        return False

    def _register_group_member_stubs(self, members: list[str], member_names: dict[str, str]):
        """Створює записи контактів для невідомих учасників групи, щоб їм можна було написати в особисті."""
        for mid in members:
            if mid == self.node_id:
                continue
            if not self.db.get_peer(mid):
                self.db.upsert_peer(
                    node_id=mid,
                    username=member_names.get(mid, mid[:8]),
                    ip="",
                    tcp_port=0,
                    touch_last_seen=False,
                )

    def _handle_incoming_group_msg(
        self,
        sock: socket.socket,
        header: dict,
        sender_ip: str,
        sender_tcp_port: int,
    ):
        group_id = header["group_id"]
        members = header.get("members", [])
        if self.node_id not in members:
            return

        sender_id = header.get("sender_id", "")

        group_name = header.get("group_name", "Спільний чат")
        creator_id = header.get("creator_id", header.get("sender_id", ""))
        member_names = header.get("member_names", {})
        group_created_at = float(header.get("group_created_at") or time.time())
        group_updated_at = float(header.get("group_updated_at") or group_created_at)
        readded_members = header.get("readded_members", [])
        force_readd = self.node_id in readded_members

        if self.db.is_group_left(
            group_id,
            group_updated_at=group_updated_at,
            force_readd=force_readd,
        ):
            return

        self._register_group_member_stubs(members, member_names)

        is_new_group, meta_changed = self.db.upsert_group(
            group_id=group_id,
            name=group_name,
            creator_id=creator_id,
            members=members,
            member_names=member_names,
            created_at=group_created_at,
            updated_at=group_updated_at,
            increment_unread=force_readd,
            force_readd=force_readd,
        )
        if is_new_group or meta_changed:
            self.group_updated.emit(group_id)
            if is_new_group and sender_id and sender_tcp_port > 0:
                with self._state_lock:
                    self._peer_last_digest.pop(sender_id, None)
                self._maybe_trigger_group_sync(sender_id, sender_ip, sender_tcp_port, "")

        msg_uid = header.get("msg_uid")
        if not msg_uid:
            return

        orig_sender_id = header.get("orig_sender_id", header.get("sender_id", ""))
        orig_sender_name = header.get("orig_sender_name", header.get("sender_name", ""))
        sub_type = header.get("sub_type", "text")
        content = header.get("content", "")
        created_at = float(header.get("created_at") or time.time())
        file_hash = header.get("file_hash", "")
        file_size = int(header.get("file_size", 0))
        has_stream = bool(header.get("has_stream", False))

        saved_path = None
        if sub_type == "file" and has_stream and file_size > 0:
            safe_name = os.path.basename(content)
            candidate = self._get_unique_filepath(safe_name)
            if self._receive_stream_to_file(sock, candidate, file_size):
                saved_path = os.path.abspath(candidate)

        is_from_other = orig_sender_id != self.node_id
        inserted, _ = self.db.add_message(
            chat_id=group_id,
            sender_id=orig_sender_id,
            sender_name=orig_sender_name,
            msg_type=sub_type,
            content=content,
            is_group=True,
            file_path=saved_path,
            file_hash=file_hash,
            file_size=file_size,
            increment_unread=is_from_other,
            msg_uid=msg_uid,
            created_at=created_at,
        )

        if sub_type == "file" and not saved_path and sender_tcp_port > 0:
            self._schedule_file_fetch(msg_uid, sender_ip, sender_tcp_port)

        if inserted:
            self.message_received.emit(group_id, True)

    # ==================== GOSSIP SYNC ENGINE (ШЕРІНГ ДЛЯ ОФЛАЙН-УЧАСНИКІВ) ====================

    def _build_sync_payload_for_peer(self, remote_peer_id: str) -> tuple[list[dict], dict[str, list[str]]]:
        shared_groups = []
        known_uids: dict[str, list[str]] = {}
        for grp in self.db.get_groups_for_member(self.node_id):
            if remote_peer_id in grp["members"]:
                gid = grp["group_id"]
                shared_groups.append({
                    "group_id": gid,
                    "name": grp["name"],
                    "creator_id": grp["creator_id"],
                    "members": grp["members"],
                    "member_names": grp["member_names"],
                    "created_at": grp["created_at"],
                    "updated_at": grp.get("updated_at") or grp["created_at"],
                })
                known_uids[gid] = self.db.get_group_message_uids(gid)
        return shared_groups, known_uids

    def _run_group_sync_client(self, peer_id: str, ip: str, port: int):
        try:
            shared_groups, known_uids = self._build_sync_payload_for_peer(peer_id)
            with socket.create_connection((ip, port), timeout=6.0) as sock:
                send_frame(
                    sock,
                    {
                        "type": "sync_offer",
                        "sender_id": self.node_id,
                        "sender_name": self.username,
                        "tcp_port": self.tcp_port,
                        "groups": shared_groups,
                        "known_uids": known_uids,
                    },
                )
                reply = recv_frame_header(sock)
                if not reply or reply.get("type") != "sync_reply":
                    return

                # 1. Зберігаємо / оновлюємо групи від співрозмовника
                for grp in reply.get("groups", []):
                    gid = grp["group_id"]
                    grp_created = float(grp.get("created_at") or time.time())
                    grp_updated = float(grp.get("updated_at") or grp_created)
                    if self.db.is_group_left(gid, group_updated_at=grp_updated):
                        continue
                    if self.node_id in grp.get("members", []):
                        self._register_group_member_stubs(grp["members"], grp.get("member_names", {}))
                        is_new, meta_changed = self.db.upsert_group(
                            group_id=gid,
                            name=grp["name"],
                            creator_id=grp.get("creator_id", ""),
                            members=grp["members"],
                            member_names=grp.get("member_names", {}),
                            created_at=grp_created,
                            updated_at=grp_updated,
                            increment_unread=True,
                        )
                        if is_new or meta_changed:
                            self.group_updated.emit(gid)

                # 2. Зберігаємо повідомлення, яких нам бракувало
                updated_groups: set[str] = set()
                for m in reply.get("push_messages", []):
                    gid = m["chat_id"]
                    if self.db.is_group_left(gid):
                        continue
                    is_from_other = m["sender_id"] != self.node_id
                    inserted, _ = self.db.add_message(
                        chat_id=gid,
                        sender_id=m["sender_id"],
                        sender_name=m.get("sender_name", ""),
                        msg_type=m["msg_type"],
                        content=m["content"],
                        is_group=True,
                        file_path=None,
                        file_hash=m.get("file_hash", ""),
                        file_size=int(m.get("file_size", 0)),
                        increment_unread=is_from_other,
                        msg_uid=m["msg_uid"],
                        created_at=float(m.get("created_at") or time.time()),
                    )
                    if inserted:
                        updated_groups.add(gid)
                    if m["msg_type"] == "file":
                        self._schedule_file_fetch(m["msg_uid"], ip, port)

                for gid in updated_groups:
                    self.message_received.emit(gid, True)

                # 3. Докачуємо групові файли без локальної копії
                remote_uids_map = reply.get("known_uids", {})
                for missing_msg in self.db.get_missing_local_group_files():
                    gid = missing_msg["chat_id"]
                    uid = missing_msg["msg_uid"]
                    if uid in remote_uids_map.get(gid, []):
                        self._schedule_file_fetch(uid, ip, port)

                # 4. Надсилаємо співрозмовнику повідомлення, які він запросив у want_uids
                want_map: dict[str, list[str]] = reply.get("want_uids", {})
                for gid, uids in want_map.items():
                    grp_info = self.db.get_group(gid)
                    if not grp_info:
                        continue
                    msgs_to_push = self.db.get_group_messages_by_uids(gid, uids)
                    for m in msgs_to_push:
                        self._push_single_group_msg_to_peer(ip, port, grp_info, m)

        except OSError:
            pass
        finally:
            with self._state_lock:
                self._sync_in_progress.discard(peer_id)

    def _handle_sync_offer(self, sock: socket.socket, header: dict, sender_ip: str, sender_tcp_port: int):
        remote_id = header.get("sender_id", "")
        if not remote_id:
            return

        for grp in header.get("groups", []):
            gid = grp["group_id"]
            grp_created = float(grp.get("created_at") or time.time())
            grp_updated = float(grp.get("updated_at") or grp_created)
            if self.db.is_group_left(gid, group_updated_at=grp_updated):
                continue
            if self.node_id in grp.get("members", []):
                self._register_group_member_stubs(grp["members"], grp.get("member_names", {}))
                is_new, meta_changed = self.db.upsert_group(
                    group_id=gid,
                    name=grp["name"],
                    creator_id=grp.get("creator_id", ""),
                    members=grp["members"],
                    member_names=grp.get("member_names", {}),
                    created_at=grp_created,
                    updated_at=grp_updated,
                    increment_unread=True,
                )
                if is_new or meta_changed:
                    self.group_updated.emit(gid)

        remote_known: dict[str, list[str]] = header.get("known_uids", {})
        my_groups, my_known = self._build_sync_payload_for_peer(remote_id)

        push_messages: list[dict] = []
        want_uids: dict[str, list[str]] = {}

        all_shared_gids = set(my_known.keys()) | set(remote_known.keys())
        for gid in all_shared_gids:
            my_set = set(my_known.get(gid, []))
            rem_set = set(remote_known.get(gid, []))

            to_push = list(my_set - rem_set)
            to_want = list(rem_set - my_set)

            if to_push:
                for m in self.db.get_group_messages_by_uids(gid, to_push):
                    push_messages.append({
                        "msg_uid": m["msg_uid"],
                        "chat_id": m["chat_id"],
                        "sender_id": m["sender_id"],
                        "sender_name": m["sender_name"],
                        "msg_type": m["msg_type"],
                        "content": m["content"],
                        "file_hash": m["file_hash"],
                        "file_size": m["file_size"],
                        "created_at": m["created_at"],
                    })
            if to_want:
                want_uids[gid] = to_want

        send_frame(
            sock,
            {
                "type": "sync_reply",
                "sender_id": self.node_id,
                "groups": my_groups,
                "known_uids": my_known,
                "push_messages": push_messages,
                "want_uids": want_uids,
            },
        )

        if sender_tcp_port > 0:
            for missing_msg in self.db.get_missing_local_group_files():
                gid = missing_msg["chat_id"]
                uid = missing_msg["msg_uid"]
                if uid in remote_known.get(gid, []):
                    self._schedule_file_fetch(uid, sender_ip, sender_tcp_port)

    def _schedule_file_fetch(self, msg_uid: str, peer_ip: str, peer_port: int):
        with self._state_lock:
            if msg_uid in self._file_fetching:
                return
            self._file_fetching.add(msg_uid)

        threading.Thread(
            target=self._fetch_group_file_worker,
            args=(msg_uid, peer_ip, peer_port),
            daemon=True,
        ).start()

    def _fetch_group_file_worker(self, msg_uid: str, peer_ip: str, peer_port: int):
        try:
            msg_row = self.db.get_message_by_uid(msg_uid)
            if not msg_row:
                return
            if msg_row.get("file_path") and os.path.exists(msg_row["file_path"]):
                return

            with socket.create_connection((peer_ip, peer_port), timeout=10.0) as sock:
                send_frame(sock, {"type": "get_file", "sender_id": self.node_id, "msg_uid": msg_uid})
                resp = recv_frame_header(sock)
                if resp and resp.get("type") == "file_data" and resp.get("status") == "ok":
                    filename = os.path.basename(resp.get("filename") or msg_row["content"])
                    filesize = int(resp.get("filesize", 0))
                    save_path = self._get_unique_filepath(filename)
                    if filesize > 0 and self._receive_stream_to_file(sock, save_path, filesize):
                        self.db.update_message_file_path(msg_uid, os.path.abspath(save_path))
                        self.message_received.emit(msg_row["chat_id"], bool(msg_row["is_group"]))
        except OSError:
            pass
        finally:
            with self._state_lock:
                self._file_fetching.discard(msg_uid)

    # ==================== ВІДПРАВКА ПОВІДОМЛЕНЬ І ФАЙЛІВ ====================

    def _get_unique_filepath(self, filename: str) -> str:
        base, ext = os.path.splitext(filename)
        candidate = os.path.join(self.download_dir, filename)
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(self.download_dir, f"{base} ({counter}){ext}")
            counter += 1
        return candidate

    def _cache_outgoing_file(self, src_path: str) -> str:
        filename = os.path.basename(src_path)
        dst_path = self._get_unique_filepath(filename)
        shutil.copy2(src_path, dst_path)
        return os.path.abspath(dst_path)

    def send_text(self, peer: dict, text: str):
        threading.Thread(
            target=self._send_text_worker, args=(peer, text), daemon=True
        ).start()

    def _send_text_worker(self, peer: dict, text: str):
        if not peer.get("ip") or not peer.get("tcp_port"):
            self.error_occurred.emit(f"Користувач {peer['username']} зараз не в мережі.")
            return

        uid = str(uuid.uuid4())
        now = time.time()
        header = {
            "type": "text",
            "msg_uid": uid,
            "sender_id": self.node_id,
            "sender_name": self.username,
            "tcp_port": self.tcp_port,
            "text": text,
            "created_at": now,
        }
        try:
            with socket.create_connection((peer["ip"], peer["tcp_port"]), timeout=5.0) as sock:
                send_frame(sock, header)

            self.db.add_message(
                chat_id=peer["node_id"],
                sender_id=self.node_id,
                sender_name=self.username,
                msg_type="text",
                content=text,
                is_group=False,
                increment_unread=False,
                msg_uid=uid,
                created_at=now,
            )
            self.message_received.emit(peer["node_id"], False)
        except OSError as e:
            self.error_occurred.emit(
                f"Не вдалося надіслати повідомлення для {peer['username']}: {e}"
            )

    def send_file(self, peer: dict, file_path: str):
        threading.Thread(
            target=self._send_file_worker, args=(peer, file_path), daemon=True
        ).start()

    def _send_file_worker(self, peer: dict, file_path: str):
        if not peer.get("ip") or not peer.get("tcp_port"):
            self.error_occurred.emit(f"Користувач {peer['username']} зараз не в мережі.")
            return

        filename = os.path.basename(file_path)
        filesize = os.path.getsize(file_path)
        file_hash = compute_file_sha256(file_path)
        uid = str(uuid.uuid4())
        now = time.time()
        header = {
            "type": "file",
            "msg_uid": uid,
            "sender_id": self.node_id,
            "sender_name": self.username,
            "tcp_port": self.tcp_port,
            "filename": filename,
            "filesize": filesize,
            "file_hash": file_hash,
            "created_at": now,
        }
        try:
            with socket.create_connection((peer["ip"], peer["tcp_port"]), timeout=10.0) as sock:
                send_frame(sock, header, file_path=file_path)

            self.db.add_message(
                chat_id=peer["node_id"],
                sender_id=self.node_id,
                sender_name=self.username,
                msg_type="file",
                content=filename,
                is_group=False,
                file_path=os.path.abspath(file_path),
                file_hash=file_hash,
                file_size=filesize,
                increment_unread=False,
                msg_uid=uid,
                created_at=now,
            )
            self.message_received.emit(peer["node_id"], False)
        except OSError as e:
            self.error_occurred.emit(
                f"Помилка передачі файлу для {peer['username']}: {e}"
            )

    # -------------------- СПІЛЬНІ ЧАТИ: СТВОРЕННЯ, ДОДАВАННЯ, ВИХІД --------------------

    def create_group_chat(self, name: str, selected_peer_ids: list[str]) -> str:
        group_id = str(uuid.uuid4())
        now = time.time()
        members = [self.node_id] + [pid for pid in selected_peer_ids if pid != self.node_id]
        member_names: dict[str, str] = {self.node_id: self.username}
        for pid in members:
            if pid != self.node_id:
                p = self.db.get_peer(pid)
                member_names[pid] = p["username"] if p else pid[:8]

        self.db.upsert_group(
            group_id=group_id,
            name=name,
            creator_id=self.node_id,
            members=members,
            member_names=member_names,
            created_at=now,
            updated_at=now,
            increment_unread=False,
        )
        self.group_updated.emit(group_id)

        grp_info = self.db.get_group(group_id)
        if grp_info:
            threading.Thread(
                target=self._broadcast_group_announcement,
                args=(grp_info,),
                daemon=True,
            ).start()
        return group_id

    def add_members_to_group(self, group_id: str, new_peer_ids: list[str]):
        grp_before = self.db.get_group(group_id)
        if not grp_before or not new_peer_ids:
            return

        new_members_map: dict[str, str] = {}
        added_display_names: list[str] = []
        for pid in new_peer_ids:
            if pid in grp_before["members"]:
                continue
            p = self.db.get_peer(pid)
            uname = p["username"] if p else pid[:8]
            new_members_map[pid] = uname
            added_display_names.append(uname)

        if not new_members_map:
            return

        now = time.time()
        updated_grp = self.db.add_group_members(group_id, new_members_map, updated_at=now)
        if not updated_grp:
            return

        sys_text = f"{self.username} додав(ла) до чату: {', '.join(added_display_names)}"
        uid = str(uuid.uuid4())
        self.db.add_message(
            chat_id=group_id,
            sender_id=self.node_id,
            sender_name=self.username,
            msg_type="system",
            content=sys_text,
            is_group=True,
            increment_unread=False,
            msg_uid=uid,
            created_at=now,
        )

        self.group_updated.emit(group_id)
        self.message_received.emit(group_id, True)

        msg_row = self.db.get_message_by_uid(uid)
        threading.Thread(
            target=self._propagate_group_membership_change,
            args=(updated_grp, msg_row, list(new_members_map.keys())),
            daemon=True,
        ).start()

    def leave_group_chat(self, group_id: str):
        grp = self.db.get_group(group_id)
        if not grp:
            return

        prev_updated = float(grp.get("updated_at") or 0.0)
        now = max(time.time(), prev_updated + 0.001)
        remaining_members = [m for m in grp["members"] if m != self.node_id]
        updated_grp = dict(grp)
        updated_grp["members"] = remaining_members
        updated_grp["updated_at"] = now

        leave_msg = {
            "msg_uid": str(uuid.uuid4()),
            "sender_id": self.node_id,
            "sender_name": self.username,
            "msg_type": "system",
            "content": f"{self.username} вийшов(ла) зі спільного чату",
            "file_hash": "",
            "file_size": 0,
            "created_at": now,
        }

        self.db.remove_group_locally_on_leave(group_id, left_at=now)
        with self._state_lock:
            self._peer_last_digest.clear()
        self.group_updated.emit(group_id)

        threading.Thread(
            target=self._notify_members_about_leave,
            args=(updated_grp, leave_msg),
            daemon=True,
        ).start()

    def _notify_members_about_leave(self, updated_grp: dict, leave_msg: dict):
        for member_id in updated_grp["members"]:
            if member_id == self.node_id:
                continue
            peer = self.db.get_peer(member_id)
            if peer and peer.get("ip") and peer.get("tcp_port"):
                self._push_single_group_msg_to_peer(
                    peer["ip"], peer["tcp_port"], updated_grp, leave_msg
                )

    def _propagate_group_membership_change(
        self,
        updated_grp: dict,
        sys_msg_row: dict | None,
        newly_added_ids: list[str],
    ):
        for member_id in updated_grp["members"]:
            if member_id == self.node_id:
                continue
            peer = self.db.get_peer(member_id)
            if not peer or not peer.get("ip") or not peer.get("tcp_port"):
                continue

            readded_hint = newly_added_ids if member_id in newly_added_ids else None
            if sys_msg_row:
                self._push_single_group_msg_to_peer(
                    peer["ip"],
                    peer["tcp_port"],
                    updated_grp,
                    sys_msg_row,
                    readded_members=readded_hint,
                )
            else:
                self._broadcast_group_announcement(updated_grp, readded_members=readded_hint)

            # Для нових онлайн-учасників одразу запускаємо повний синк історії та файлів
            if member_id in newly_added_ids:
                with self._state_lock:
                    self._peer_last_digest.pop(member_id, None)
                self._run_group_sync_client(member_id, peer["ip"], peer["tcp_port"])

    def _broadcast_group_announcement(
        self,
        grp_info: dict,
        readded_members: list[str] | None = None,
    ):
        for member_id in grp_info["members"]:
            if member_id == self.node_id:
                continue
            peer = self.db.get_peer(member_id)
            if not peer or not peer.get("ip") or not peer.get("tcp_port"):
                continue
            payload = {
                "type": "group_msg",
                "sender_id": self.node_id,
                "sender_name": self.username,
                "tcp_port": self.tcp_port,
                "group_id": grp_info["group_id"],
                "group_name": grp_info["name"],
                "creator_id": grp_info["creator_id"],
                "members": grp_info["members"],
                "member_names": grp_info["member_names"],
                "group_created_at": grp_info["created_at"],
                "group_updated_at": grp_info.get("updated_at") or grp_info["created_at"],
            }
            if readded_members:
                payload["readded_members"] = readded_members
            try:
                with socket.create_connection((peer["ip"], peer["tcp_port"]), timeout=3.0) as sock:
                    send_frame(sock, payload)
            except OSError:
                pass

    def send_group_text(self, group_id: str, text: str):
        threading.Thread(
            target=self._send_group_text_worker, args=(group_id, text), daemon=True
        ).start()

    def _send_group_text_worker(self, group_id: str, text: str):
        grp_info = self.db.get_group(group_id)
        if not grp_info:
            return

        uid = str(uuid.uuid4())
        now = time.time()
        self.db.add_message(
            chat_id=group_id,
            sender_id=self.node_id,
            sender_name=self.username,
            msg_type="text",
            content=text,
            is_group=True,
            increment_unread=False,
            msg_uid=uid,
            created_at=now,
        )
        self.message_received.emit(group_id, True)

        msg_row = self.db.get_message_by_uid(uid)
        if not msg_row:
            return

        for member_id in grp_info["members"]:
            if member_id == self.node_id:
                continue
            peer = self.db.get_peer(member_id)
            if peer and peer.get("ip") and peer.get("tcp_port"):
                self._push_single_group_msg_to_peer(peer["ip"], peer["tcp_port"], grp_info, msg_row)

    def send_group_file(self, group_id: str, file_path: str):
        threading.Thread(
            target=self._send_group_file_worker, args=(group_id, file_path), daemon=True
        ).start()

    def _send_group_file_worker(self, group_id: str, file_path: str):
        grp_info = self.db.get_group(group_id)
        if not grp_info:
            return

        try:
            cached_path = self._cache_outgoing_file(file_path)
        except OSError as e:
            self.error_occurred.emit(f"Не вдалося прочитати файл: {e}")
            return

        filename = os.path.basename(file_path)
        filesize = os.path.getsize(cached_path)
        file_hash = compute_file_sha256(cached_path)
        uid = str(uuid.uuid4())
        now = time.time()

        self.db.add_message(
            chat_id=group_id,
            sender_id=self.node_id,
            sender_name=self.username,
            msg_type="file",
            content=filename,
            is_group=True,
            file_path=cached_path,
            file_hash=file_hash,
            file_size=filesize,
            increment_unread=False,
            msg_uid=uid,
            created_at=now,
        )
        self.message_received.emit(group_id, True)

        msg_row = self.db.get_message_by_uid(uid)
        if not msg_row:
            return

        for member_id in grp_info["members"]:
            if member_id == self.node_id:
                continue
            peer = self.db.get_peer(member_id)
            if peer and peer.get("ip") and peer.get("tcp_port"):
                self._push_single_group_msg_to_peer(peer["ip"], peer["tcp_port"], grp_info, msg_row)

    def _push_single_group_msg_to_peer(
        self,
        ip: str,
        port: int,
        grp_info: dict,
        msg_row: dict,
        readded_members: list[str] | None = None,
    ):
        is_file = msg_row["msg_type"] == "file"
        fp = msg_row.get("file_path") or ""
        has_stream = bool(is_file and fp and os.path.exists(fp))

        header = {
            "type": "group_msg",
            "sender_id": self.node_id,
            "sender_name": self.username,
            "tcp_port": self.tcp_port,
            "group_id": grp_info["group_id"],
            "group_name": grp_info["name"],
            "creator_id": grp_info["creator_id"],
            "members": grp_info["members"],
            "member_names": grp_info["member_names"],
            "group_created_at": grp_info["created_at"],
            "group_updated_at": grp_info.get("updated_at") or grp_info["created_at"],
            "msg_uid": msg_row["msg_uid"],
            "orig_sender_id": msg_row["sender_id"],
            "orig_sender_name": msg_row.get("sender_name", ""),
            "sub_type": msg_row["msg_type"],
            "content": msg_row["content"],
            "file_hash": msg_row.get("file_hash", ""),
            "file_size": msg_row.get("file_size", 0),
            "created_at": msg_row["created_at"],
            "has_stream": has_stream,
        }
        if readded_members:
            header["readded_members"] = readded_members
        try:
            with socket.create_connection((ip, port), timeout=8.0) as sock:
                send_frame(sock, header, file_path=fp if has_stream else None)
        except OSError:
            pass
