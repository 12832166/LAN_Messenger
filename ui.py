import os
import time
from datetime import datetime
from PySide6.QtCore import QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)
from avatar_cropper import AvatarCropDialog
from database import LocalDatabase
from icons import (
    create_avatar_pixmap,
    create_check_badge_pixmap,
    create_vector_icon,
)
from network import DISCOVERY_PORT, ONLINE_TIMEOUT, NetworkManager
from system_config import SystemNetworkConfigurator
from themes import build_dialog_stylesheet, get_theme


def format_sidebar_time(ts_epoch: float | None) -> str:
    if not ts_epoch or ts_epoch <= 0:
        return ""
    dt = datetime.fromtimestamp(ts_epoch)
    now = datetime.now()
    delta_days = (now.date() - dt.date()).days

    if delta_days == 0:
        return dt.strftime("%H:%M")
    if delta_days == 1:
        return "Вчора"
    if 1 < delta_days < 7:
        days = ["Понеділок", "Вівторок", "Середа", "Четвер", "П'ятниця", "Субота", "Неділя"]
        return days[dt.weekday()]
    return dt.strftime("%Y-%m-%d")


class ClickableLabel(QLabel):
    """QLabel із підтримкою кліку мишею."""

    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ClickableMemberRow(QFrame):
    """Рядок учасника в діалозі учасників групи, натискання відкриває особистий чат."""

    member_clicked = Signal(str, str)  # (node_id, username)

    def __init__(self, node_id: str, username: str, clickable: bool):
        super().__init__()
        self._node_id = node_id
        self._username = username
        self._clickable = clickable
        if clickable:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip(f"Натисніть, щоб відкрити особистий чат із {username}")

    def mouseReleaseEvent(self, event):
        if self._clickable and event.button() == Qt.LeftButton:
            self.member_clicked.emit(self._node_id, self._username)
        super().mouseReleaseEvent(event)


class CreateGroupDialog(QDialog):
    """Діалог створення нового спільного чату з вибором учасників локальної мережі."""

    def __init__(self, peers: list[dict], net: NetworkManager, theme: dict[str, str], parent=None):
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle("Новий спільний чат")
        self.setModal(True)
        self.setFixedWidth(420)
        self.group_name: str = ""
        self.selected_peer_ids: list[str] = []
        self._checkboxes: list[tuple[str, QCheckBox]] = []

        self.setStyleSheet(build_dialog_stylesheet(theme))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        lbl_title = QLabel("Створити спільний чат")
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Bold))
        lbl_title.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
        layout.addWidget(lbl_title)

        lbl_desc = QLabel(
            "Повідомлення та файли автоматично синхронізуються між учасниками, "
            "коли вони підключаються до локальної мережі."
        )
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")
        layout.addWidget(lbl_desc)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Назва спільного чату (наприклад: Робочий чат)")
        layout.addWidget(self.name_input)

        lbl_members = QLabel("Оберіть учасників:")
        lbl_members.setFont(QFont("Segoe UI", 9, QFont.Bold))
        lbl_members.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
        layout.addWidget(lbl_members)

        scroll = QScrollArea()
        scroll.setObjectName("DialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(230)

        container = QWidget()
        container.setObjectName("ScrollContainer")
        container.setStyleSheet(f"QWidget#ScrollContainer {{ background-color: {theme['dialog_scroll_bg']}; border: none; }}")
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(8, 8, 8, 8)
        c_layout.setSpacing(6)

        now = time.time()
        if not peers:
            empty_lbl = QLabel("Поки що не виявлено інших користувачів у мережі.")
            empty_lbl.setStyleSheet(f"color: {theme['text_secondary']}; padding: 12px; background: transparent; border: none;")
            c_layout.addWidget(empty_lbl)
        else:
            for peer in peers:
                is_online = (now - float(peer.get("last_seen") or 0)) <= ONLINE_TIMEOUT
                row = QFrame()
                row.setObjectName("MemberRow")
                row.setStyleSheet(f"""
                    QFrame#MemberRow {{
                        background-color: {theme['dialog_row_bg']};
                        border: none;
                        border-radius: 7px;
                    }}
                    QFrame#MemberRow:hover {{
                        background-color: {theme['dialog_row_hover']};
                    }}
                """)
                r_layout = QHBoxLayout(row)
                r_layout.setContentsMargins(10, 6, 10, 6)
                r_layout.setSpacing(10)

                av = QLabel()
                av.setFixedSize(32, 32)
                av.setStyleSheet("background: transparent; border: none;")
                av.setPixmap(
                    create_avatar_pixmap(
                        peer["node_id"],
                        size=32,
                        is_online=is_online,
                        ring_color=theme["dialog_row_bg"],
                        custom_image_path=net.get_peer_avatar_path(peer["node_id"]),
                    )
                )

                info_col = QVBoxLayout()
                info_col.setSpacing(1)
                lbl_n = QLabel(peer["username"])
                lbl_n.setFont(QFont("Segoe UI", 9, QFont.Bold))
                lbl_n.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
                state_txt = "В мережі" if is_online else "Не в мережі"
                ip_part = f"{peer['ip']} • " if peer.get("ip") else ""
                lbl_ip = QLabel(f"{ip_part}{state_txt}")
                lbl_ip.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 10px; background: transparent; border: none;")
                info_col.addWidget(lbl_n)
                info_col.addWidget(lbl_ip)

                cb = QCheckBox()
                cb.setChecked(is_online)
                cb.setStyleSheet("background: transparent; border: none;")
                self._checkboxes.append((peer["node_id"], cb))

                r_layout.addWidget(av)
                r_layout.addLayout(info_col, 1)
                r_layout.addWidget(cb)
                c_layout.addWidget(row)

        c_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Скасувати")
        btn_cancel.clicked.connect(self.reject)

        btn_create = QPushButton("Створити чат")
        btn_create.setObjectName("PrimaryBtn")
        btn_create.clicked.connect(self._on_create)

        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_create)
        layout.addLayout(btn_row)

    def _on_create(self):
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Увага", "Введіть назву спільного чату.")
            return
        selected = [pid for pid, cb in self._checkboxes if cb.isChecked()]
        if not selected:
            QMessageBox.warning(self, "Увага", "Оберіть хоча б одного учасника.")
            return
        self.group_name = name
        self.selected_peer_ids = selected
        self.accept()


class AddGroupMembersDialog(QDialog):
    """Діалог додавання нових учасників до вже існуючого спільного чату."""

    def __init__(
        self,
        group_name: str,
        candidate_peers: list[dict],
        net: NetworkManager,
        theme: dict[str, str],
        parent=None,
    ):
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle("Додати учасників")
        self.setModal(True)
        self.setFixedWidth(400)
        self.selected_peer_ids: list[str] = []
        self._checkboxes: list[tuple[str, QCheckBox]] = []

        self.setStyleSheet(build_dialog_stylesheet(theme))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        lbl_title = QLabel(f"Додати до «{group_name}»")
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Bold))
        lbl_title.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
        layout.addWidget(lbl_title)

        lbl_hint = QLabel("Нові учасники отримають історію повідомлень та файли чату при синхронізації.")
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")
        layout.addWidget(lbl_hint)

        scroll = QScrollArea()
        scroll.setObjectName("DialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(230)

        container = QWidget()
        container.setObjectName("ScrollContainer")
        container.setStyleSheet(f"QWidget#ScrollContainer {{ background-color: {theme['dialog_scroll_bg']}; border: none; }}")
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(8, 8, 8, 8)
        c_layout.setSpacing(6)

        now = time.time()
        if not candidate_peers:
            empty_lbl = QLabel("Усі відомі користувачі локальної мережі вже є в цьому чаті.")
            empty_lbl.setWordWrap(True)
            empty_lbl.setStyleSheet(f"color: {theme['text_secondary']}; padding: 12px; background: transparent; border: none;")
            c_layout.addWidget(empty_lbl)
        else:
            for peer in candidate_peers:
                is_online = (now - float(peer.get("last_seen") or 0)) <= ONLINE_TIMEOUT
                row = QFrame()
                row.setObjectName("MemberRow")
                row.setStyleSheet(f"""
                    QFrame#MemberRow {{
                        background-color: {theme['dialog_row_bg']};
                        border: none;
                        border-radius: 7px;
                    }}
                    QFrame#MemberRow:hover {{
                        background-color: {theme['dialog_row_hover']};
                    }}
                """)
                r_layout = QHBoxLayout(row)
                r_layout.setContentsMargins(10, 6, 10, 6)
                r_layout.setSpacing(10)

                av = QLabel()
                av.setFixedSize(32, 32)
                av.setStyleSheet("background: transparent; border: none;")
                av.setPixmap(
                    create_avatar_pixmap(
                        peer["node_id"],
                        size=32,
                        is_online=is_online,
                        ring_color=theme["dialog_row_bg"],
                        custom_image_path=net.get_peer_avatar_path(peer["node_id"]),
                    )
                )

                info_col = QVBoxLayout()
                info_col.setSpacing(1)
                lbl_n = QLabel(peer["username"])
                lbl_n.setFont(QFont("Segoe UI", 9, QFont.Bold))
                lbl_n.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
                state_txt = "В мережі" if is_online else "Не в мережі"
                ip_part = f"{peer['ip']} • " if peer.get("ip") else ""
                lbl_ip = QLabel(f"{ip_part}{state_txt}")
                lbl_ip.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 10px; background: transparent; border: none;")
                info_col.addWidget(lbl_n)
                info_col.addWidget(lbl_ip)

                cb = QCheckBox()
                cb.setStyleSheet("background: transparent; border: none;")
                self._checkboxes.append((peer["node_id"], cb))

                r_layout.addWidget(av)
                r_layout.addLayout(info_col, 1)
                r_layout.addWidget(cb)
                c_layout.addWidget(row)

        c_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Скасувати")
        btn_cancel.clicked.connect(self.reject)

        btn_add = QPushButton("Додати")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.setEnabled(bool(candidate_peers))
        btn_add.clicked.connect(self._on_confirm)

        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_add)
        layout.addLayout(btn_row)

    def _on_confirm(self):
        selected = [pid for pid, cb in self._checkboxes if cb.isChecked()]
        if not selected:
            QMessageBox.warning(self, "Увага", "Оберіть хоча б одного користувача.")
            return
        self.selected_peer_ids = selected
        self.accept()


class GroupMembersDialog(QDialog):
    """Вікно перегляду учасників спільного чату, переходу в особистий чат, додавання або виходу."""

    open_direct_chat_requested = Signal(str, str)  # (node_id, username)
    add_members_requested = Signal()
    leave_group_requested = Signal()

    def __init__(
        self,
        grp: dict,
        db: LocalDatabase,
        net: NetworkManager,
        theme: dict[str, str],
        parent=None,
    ):
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle(f"Учасники — {grp['name']}")
        self.setModal(True)
        self.setFixedWidth(420)
        self.setStyleSheet(build_dialog_stylesheet(theme))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        lbl_title = QLabel(grp["name"])
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Bold))
        lbl_title.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
        layout.addWidget(lbl_title)

        lbl_hint = QLabel("Натисніть на будь-якого учасника, щоб відкрити особистий чат із ним.")
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 11px; background: transparent; border: none;")
        layout.addWidget(lbl_hint)

        scroll = QScrollArea()
        scroll.setObjectName("DialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(230)

        container = QWidget()
        container.setObjectName("ScrollContainer")
        container.setStyleSheet(f"QWidget#ScrollContainer {{ background-color: {theme['dialog_scroll_bg']}; border: none; }}")
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(8, 8, 8, 8)
        c_layout.setSpacing(6)

        now = time.time()
        for mid in grp["members"]:
            is_me = mid == net.node_id
            if is_me:
                uname = net.username
                is_online = True
                sub_text = "Ви • В мережі"
            else:
                p = db.get_peer(mid)
                uname = (p["username"] if p else None) or grp["member_names"].get(mid, mid[:8])
                is_online = bool(p and (now - float(p.get("last_seen") or 0)) <= ONLINE_TIMEOUT)
                if is_online and p.get("ip"):
                    sub_text = f"{p['ip']} • В мережі"
                else:
                    sub_text = "Не в мережі"

            row = ClickableMemberRow(mid, uname, clickable=not is_me)
            row.setObjectName("MemberRow")
            row.setStyleSheet(f"""
                QFrame#MemberRow {{
                    background-color: {theme['dialog_row_bg']};
                    border: none;
                    border-radius: 7px;
                }}
                QFrame#MemberRow:hover {{
                    background-color: {theme['dialog_row_hover']};
                }}
            """)
            if not is_me:
                row.member_clicked.connect(self._on_member_clicked)

            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(10, 7, 10, 7)
            r_layout.setSpacing(10)

            av = QLabel()
            av.setFixedSize(34, 34)
            av.setStyleSheet("background: transparent; border: none;")
            av.setPixmap(
                create_avatar_pixmap(
                    mid,
                    size=34,
                    is_online=is_online,
                    ring_color=theme["dialog_row_bg"],
                    custom_image_path=net.get_peer_avatar_path(mid),
                )
            )

            info_col = QVBoxLayout()
            info_col.setSpacing(1)
            lbl_n = QLabel(uname)
            lbl_n.setFont(QFont("Segoe UI", 9, QFont.Bold))
            lbl_n.setStyleSheet(f"color: {theme['text_primary']}; background: transparent; border: none;")
            lbl_s = QLabel(sub_text)
            lbl_s.setStyleSheet(f"color: {theme['text_secondary']}; font-size: 10px; background: transparent; border: none;")
            info_col.addWidget(lbl_n)
            info_col.addWidget(lbl_s)

            r_layout.addWidget(av)
            r_layout.addLayout(info_col, 1)

            if not is_me:
                lbl_dm = QLabel("Написати →")
                lbl_dm.setStyleSheet(
                    f"color: {theme['link_fg']}; font-size: 11px; font-weight: bold; "
                    "background: transparent; border: none;"
                )
                r_layout.addWidget(lbl_dm)

            c_layout.addWidget(row)

        c_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_leave = QPushButton("Вийти з чату")
        btn_leave.setObjectName("DangerBtn")
        btn_leave.clicked.connect(self._on_leave)

        btn_add = QPushButton("+ Додати учасників")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.clicked.connect(self._on_add)

        btn_close = QPushButton("Закрити")
        btn_close.clicked.connect(self.reject)

        btn_row.addWidget(btn_leave)
        btn_row.addStretch()
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _on_member_clicked(self, node_id: str, username: str):
        self.accept()
        self.open_direct_chat_requested.emit(node_id, username)

    def _on_add(self):
        self.accept()
        self.add_members_requested.emit()

    def _on_leave(self):
        self.accept()
        self.leave_group_requested.emit()


class PeerRowWidget(QWidget):
    """Елемент списку чатів або онлайн-користувачів у стилі GNOME Libadwaita."""

    def __init__(
        self,
        item_data: dict,
        my_node_id: str,
        is_online: bool,
        is_selected: bool,
        theme: dict[str, str],
        custom_avatar_path: str | None = None,
        online_directory_mode: bool = False,
    ):
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet("background: transparent; border: none;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(11)

        is_group = bool(item_data.get("is_group", False))
        seed = item_data.get("chat_id") or item_data["node_id"]
        title = item_data.get("title") or item_data["username"]
        ring_bg = theme["sidebar_item_selected"] if is_selected else theme["sidebar_bg"]

        lbl_avatar = QLabel()
        lbl_avatar.setFixedSize(42, 42)
        lbl_avatar.setStyleSheet("background: transparent; border: none;")
        lbl_avatar.setPixmap(
            create_avatar_pixmap(
                seed_text=seed,
                size=42,
                is_online=is_online,
                ring_color=ring_bg,
                custom_image_path=None if is_group else custom_avatar_path,
                is_group=is_group,
            )
        )
        layout.addWidget(lbl_avatar)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 1, 0, 1)
        text_col.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        lbl_name = QLabel(title)
        lbl_name.setFont(QFont("Segoe UI", 10, QFont.Bold))
        name_color = "#ffffff" if is_selected else theme["text_primary"]
        lbl_name.setStyleSheet(f"color: {name_color}; background: transparent; border: none;")
        lbl_name.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        top_row.addWidget(lbl_name)

        if online_directory_mode:
            status_badge = QLabel("Онлайн")
            badge_fg = "#ffffff" if is_selected else theme["online_badge_fg"]
            badge_bg = "rgba(255, 255, 255, 0.22)" if is_selected else theme["online_badge_bg"]
            status_badge.setStyleSheet(
                f"color: {badge_fg}; background-color: {badge_bg}; border: none; "
                "font-size: 10px; font-weight: bold; border-radius: 6px; padding: 1px 6px;"
            )
            top_row.addWidget(status_badge)
        else:
            display_time = format_sidebar_time(item_data.get("last_msg_time") or item_data.get("sort_time"))
            lbl_time = QLabel(display_time)
            lbl_time.setFont(QFont("Segoe UI", 8))
            time_color = theme["selected_sub_fg"] if is_selected else theme["text_secondary"]
            lbl_time.setStyleSheet(f"color: {time_color}; background: transparent; border: none;")
            top_row.addWidget(lbl_time)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(6)

        if online_directory_mode:
            ip_txt = item_data.get("ip") or "Локальна мережа"
            preview_raw = f"{ip_txt} • Натисніть, щоб написати"
        else:
            last_content = item_data.get("last_msg_content")
            last_type = item_data.get("last_msg_type")
            last_sender = item_data.get("last_msg_sender")
            last_sender_name = item_data.get("last_msg_sender_name") or ""

            if last_content:
                if last_type == "system":
                    preview_raw = last_content
                else:
                    if last_sender == my_node_id:
                        prefix = "Ви: "
                    elif is_group and last_sender_name:
                        prefix = f"{last_sender_name}: "
                    else:
                        prefix = ""

                    if last_type == "file":
                        preview_raw = f"{prefix}📎 {last_content}"
                    else:
                        preview_raw = f"{prefix}{last_content.replace(chr(10), ' ')}"
            else:
                if is_group:
                    cnt = len(item_data.get("members", []))
                    preview_raw = f"Спільний чат • {cnt} учасн."
                else:
                    state_hint = "В мережі" if is_online else "Не в мережі"
                    ip_part = f"{item_data['ip']} • " if item_data.get("ip") else ""
                    preview_raw = f"{ip_part}{state_hint}"

        if len(preview_raw) > 35:
            preview_raw = preview_raw[:34] + "..."

        lbl_preview = QLabel(preview_raw)
        lbl_preview.setFont(QFont("Segoe UI", 9))
        preview_color = theme["selected_preview_fg"] if is_selected else theme["text_preview"]
        lbl_preview.setStyleSheet(f"color: {preview_color}; background: transparent; border: none;")
        lbl_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        bottom_row.addWidget(lbl_preview)

        if not online_directory_mode:
            unread = int(item_data.get("unread_count") or 0)
            if unread > 0:
                badge = QLabel(str(unread))
                badge.setAlignment(Qt.AlignCenter)
                badge.setFixedHeight(18)
                badge.setMinimumWidth(20)
                badge_bg = "#ffffff" if is_selected else "#3584e4"
                badge_fg = theme["sidebar_item_selected"] if is_selected else "#ffffff"
                badge.setStyleSheet(
                    f"background-color: {badge_bg}; color: {badge_fg}; border: none; "
                    "font-size: 10px; font-weight: bold; border-radius: 9px; padding: 0 5px;"
                )
                bottom_row.addWidget(badge)
            elif item_data.get("last_msg_content"):
                check_lbl = QLabel()
                check_lbl.setFixedSize(16, 16)
                check_lbl.setStyleSheet("background: transparent; border: none;")
                check_bg = "#ffffff" if is_selected else theme["check_unselected_bg"]
                check_fg = theme["sidebar_item_selected"] if is_selected else theme["check_unselected_fg"]
                check_lbl.setPixmap(create_check_badge_pixmap(16, check_bg, check_fg))
                bottom_row.addWidget(check_lbl)

        text_col.addLayout(top_row)
        text_col.addLayout(bottom_row)
        layout.addLayout(text_col)


class MessageBubbleWidget(QWidget):
    """Бульбашка повідомлення з кастомним аватаром і кліком по автору у спільному чаті."""

    user_clicked = Signal(str, str)  # (sender_id, sender_name)

    def __init__(
        self,
        msg: dict,
        is_mine: bool,
        sender_name: str,
        avatar_seed: str,
        theme: dict[str, str],
        custom_avatar_path: str | None = None,
        highlight_query: str = "",
        clickable_user: bool = False,
    ):
        super().__init__()
        self.setStyleSheet("background: transparent; border: none;")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 4, 16, 4)
        outer.setSpacing(10)

        avatar_lbl = ClickableLabel()
        avatar_lbl.setFixedSize(34, 34)
        avatar_lbl.setStyleSheet("background: transparent; border: none;")
        avatar_lbl.setPixmap(
            create_avatar_pixmap(
                avatar_seed,
                size=34,
                custom_image_path=custom_avatar_path,
            )
        )
        if clickable_user:
            avatar_lbl.setCursor(Qt.PointingHandCursor)
            avatar_lbl.setToolTip(f"Написати особисто для {sender_name}")
            avatar_lbl.clicked.connect(lambda: self.user_clicked.emit(avatar_seed, sender_name))

        bubble = QFrame()
        bubble.setObjectName("MsgBubble")
        bubble.setMaximumWidth(520)
        if is_mine:
            bubble.setStyleSheet(f"""
                QFrame#MsgBubble {{
                    background-color: {theme['bubble_mine_bg']};
                    border: none;
                    border-top-left-radius: 12px;
                    border-top-right-radius: 12px;
                    border-bottom-left-radius: 12px;
                    border-bottom-right-radius: 3px;
                }}
            """)
        else:
            bubble.setStyleSheet(f"""
                QFrame#MsgBubble {{
                    background-color: {theme['bubble_other_bg']};
                    border: none;
                    border-top-left-radius: 12px;
                    border-top-right-radius: 12px;
                    border-bottom-right-radius: 12px;
                    border-bottom-left-radius: 3px;
                }}
            """)

        b_layout = QVBoxLayout(bubble)
        b_layout.setContentsMargins(13, 9, 13, 8)
        b_layout.setSpacing(4)

        lbl_sender = ClickableLabel(sender_name)
        lbl_sender.setFont(QFont("Segoe UI", 9, QFont.Bold))
        if clickable_user:
            lbl_sender.setCursor(Qt.PointingHandCursor)
            lbl_sender.setToolTip(f"Написати особисто для {sender_name}")
            lbl_sender.setStyleSheet(f"""
                QLabel {{
                    color: {theme['bubble_other_sender']};
                    background: transparent;
                    border: none;
                }}
                QLabel:hover {{
                    color: {theme['bubble_other_sender_hover']};
                    text-decoration: underline;
                }}
            """)
            lbl_sender.clicked.connect(lambda: self.user_clicked.emit(avatar_seed, sender_name))
        else:
            sender_fg = theme["bubble_mine_sender"] if is_mine else theme["text_primary"]
            lbl_sender.setStyleSheet(f"color: {sender_fg}; background: transparent; border: none;")
        b_layout.addWidget(lbl_sender)

        if msg["msg_type"] == "text":
            lbl_text = QLabel(msg["content"])
            lbl_text.setWordWrap(True)
            lbl_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl_text.setFont(QFont("Segoe UI", 10))
            if highlight_query and highlight_query.lower() in msg["content"].lower():
                lbl_text.setStyleSheet(
                    f"color: {theme['highlight_fg']}; background-color: {theme['highlight_bg']}; "
                    "border: none; border-radius: 4px; padding: 2px 4px;"
                )
            else:
                text_fg = theme["bubble_mine_fg"] if is_mine else theme["bubble_other_fg"]
                lbl_text.setStyleSheet(f"color: {text_fg}; background: transparent; border: none;")
            b_layout.addWidget(lbl_text)
        else:
            filename = msg["content"]
            file_path = msg.get("file_path") or ""
            exists = bool(file_path and os.path.exists(file_path))

            file_btn = QPushButton(f"📎  {filename}")
            file_btn.setCursor(Qt.PointingHandCursor if exists else Qt.ArrowCursor)
            file_btn.setFont(QFont("Segoe UI", 9, QFont.Bold))
            f_bg = theme["file_btn_mine_bg"] if is_mine else theme["file_btn_other_bg"]
            f_hover = theme["file_btn_mine_hover"] if is_mine else theme["file_btn_other_hover"]
            f_fg = theme["file_btn_mine_fg"] if is_mine else theme["file_btn_other_fg"]
            f_border = theme["file_btn_mine_border"] if is_mine else theme["file_btn_other_border"]
            file_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {f_bg};
                    color: {f_fg};
                    border: 1px solid {f_border};
                    border-radius: 8px;
                    padding: 7px 11px;
                    text-align: left;
                }}
                QPushButton:hover {{
                    background-color: {f_hover};
                }}
            """)
            if exists:
                file_btn.clicked.connect(
                    lambda _=False, p=file_path: QDesktopServices.openUrl(QUrl.fromLocalFile(p))
                )
            else:
                file_btn.setEnabled(False)
                if msg.get("is_group"):
                    file_btn.setText(f"⏳  {filename} (очікування синку файлу...)")
                else:
                    file_btn.setText(f"📎  {filename} (файл не знайдено)")
            b_layout.addWidget(file_btn)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 2, 0, 0)
        meta_row.setSpacing(6)
        meta_row.addStretch()

        lbl_ts = QLabel(msg["timestamp"])
        lbl_ts.setFont(QFont("Segoe UI", 8))
        ts_color = theme["bubble_mine_ts"] if is_mine else theme["bubble_other_ts"]
        lbl_ts.setStyleSheet(f"color: {ts_color}; background: transparent; border: none;")
        meta_row.addWidget(lbl_ts)

        if is_mine:
            chk = QLabel()
            chk.setFixedSize(14, 14)
            chk.setStyleSheet("background: transparent; border: none;")
            chk.setPixmap(create_check_badge_pixmap(14, "#ffffff", theme["bubble_mine_bg"]))
            meta_row.addWidget(chk)

        b_layout.addLayout(meta_row)

        if is_mine:
            outer.addStretch()
            outer.addWidget(bubble, 0, Qt.AlignBottom)
            outer.addWidget(avatar_lbl, 0, Qt.AlignBottom)
        else:
            outer.addWidget(avatar_lbl, 0, Qt.AlignBottom)
            outer.addWidget(bubble, 0, Qt.AlignBottom)
            outer.addStretch()


class SystemPillWidget(QWidget):
    """Центрована системна плашка в чаті."""

    def __init__(
        self,
        title: str,
        avatar_seed: str,
        subtitle: str,
        theme: dict[str, str],
        custom_avatar_path: str | None = None,
        is_group: bool = False,
    ):
        super().__init__()
        self.setStyleSheet("background: transparent; border: none;")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.addStretch()

        card = QFrame()
        card.setObjectName("SystemCard")
        card.setMaximumWidth(520)
        card.setStyleSheet(f"""
            QFrame#SystemCard {{
                background-color: {theme['system_card_bg']};
                border: none;
                border-radius: 10px;
            }}
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 10, 20, 10)
        card_layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(7)
        top.addStretch()

        av = QLabel()
        av.setFixedSize(22, 22)
        av.setStyleSheet("background: transparent; border: none;")
        av.setPixmap(
            create_avatar_pixmap(
                avatar_seed,
                size=22,
                custom_image_path=None if is_group else custom_avatar_path,
                is_group=is_group,
            )
        )

        name_lbl = QLabel(title)
        name_lbl.setFont(QFont("Segoe UI", 9, QFont.Bold))
        name_lbl.setStyleSheet(f"color: {theme['system_card_title']}; background: transparent; border: none;")

        top.addWidget(av)
        top.addWidget(name_lbl)
        top.addStretch()

        sub_lbl = QLabel(subtitle)
        sub_lbl.setAlignment(Qt.AlignCenter)
        sub_lbl.setWordWrap(True)
        sub_lbl.setFont(QFont("Segoe UI", 9))
        sub_lbl.setStyleSheet(f"color: {theme['system_card_sub']}; background: transparent; border: none;")

        card_layout.addLayout(top)
        card_layout.addWidget(sub_lbl)

        outer.addWidget(card)
        outer.addStretch()


class EventNoticeWidget(QWidget):
    """Компактне сповіщення про подію в чаті (додавання чи вихід учасника)."""

    def __init__(self, text: str, theme: dict[str, str]):
        super().__init__()
        self.setStyleSheet("background: transparent; border: none;")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 6, 16, 6)
        outer.addStretch()

        pill = QLabel(text)
        pill.setObjectName("EventPill")
        pill.setFont(QFont("Segoe UI", 8))
        pill.setStyleSheet(f"""
            QLabel#EventPill {{
                background-color: {theme['event_pill_bg']};
                color: {theme['event_pill_fg']};
                border: none;
                border-radius: 9px;
                padding: 4px 12px;
            }}
        """)
        outer.addWidget(pill)
        outer.addStretch()


class UnreadDividerWidget(QWidget):
    """Плашка-розділювач перед першим непрочитаним повідомленням."""

    def __init__(self, theme: dict[str, str]):
        super().__init__()
        self.setStyleSheet("background: transparent; border: none;")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 8, 16, 8)
        outer.setSpacing(10)

        line_left = QFrame()
        line_left.setFrameShape(QFrame.HLine)
        line_left.setStyleSheet(f"background-color: {theme['tab_active_bg']}; max-height: 1px; border: none;")

        lbl = QLabel("Непрочитані повідомлення")
        lbl.setFont(QFont("Segoe UI", 8, QFont.Bold))
        lbl.setStyleSheet(f"""
            color: {theme['tab_active_fg']};
            background-color: {theme['tab_active_bg']};
            border-radius: 9px;
            padding: 3px 12px;
            border: none;
        """)

        line_right = QFrame()
        line_right.setFrameShape(QFrame.HLine)
        line_right.setStyleSheet(f"background-color: {theme['tab_active_bg']}; max-height: 1px; border: none;")

        outer.addWidget(line_left, 1)
        outer.addWidget(lbl)
        outer.addWidget(line_right, 1)


class TitleBarWidget(QWidget):
    """Верхня панель вікна у стилі GNOME Libadwaita з перетягуванням."""

    def __init__(self, parent_window: QMainWindow, title: str, subtitle: str, theme: dict[str, str]):
        super().__init__(parent_window)
        self.parent_window = parent_window
        self._drag_pos: QPoint | None = None
        self.setFixedHeight(44)
        self.setObjectName("TitleBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 10, 4)
        layout.setSpacing(6)

        left_spacer = QWidget()
        left_spacer.setFixedWidth(96)
        left_spacer.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(left_spacer)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(0)

        self.lbl_title = QLabel(title)
        self.lbl_title.setAlignment(Qt.AlignCenter)
        self.lbl_title.setFont(QFont("Segoe UI", 10, QFont.Bold))

        self.lbl_subtitle = QLabel(subtitle)
        self.lbl_subtitle.setAlignment(Qt.AlignCenter)
        self.lbl_subtitle.setFont(QFont("Segoe UI", 8))

        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_subtitle)
        layout.addLayout(title_col, 1)

        self.btn_min = QPushButton()
        self.btn_min.setFixedSize(26, 26)
        self.btn_min.setToolTip("Згорнути")
        self.btn_min.clicked.connect(self.parent_window.showMinimized)

        self.btn_max = QPushButton()
        self.btn_max.setFixedSize(26, 26)
        self.btn_max.setToolTip("Розгорнути")
        self.btn_max.clicked.connect(self._toggle_maximize)

        self.btn_close = QPushButton()
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setToolTip("Закрити")
        self.btn_close.clicked.connect(self.parent_window.close)

        layout.addWidget(self.btn_min)
        layout.addWidget(self.btn_max)
        layout.addWidget(self.btn_close)

        self.apply_theme(theme)

    def apply_theme(self, theme: dict[str, str]):
        self.setStyleSheet(f"""
            QWidget#TitleBar {{
                background-color: {theme['titlebar_bg']};
                border-bottom: 1px solid {theme['titlebar_border']};
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
            }}
        """)
        self.lbl_title.setStyleSheet(f"color: {theme['title_fg']}; background: transparent; border: none;")
        self.lbl_subtitle.setStyleSheet(f"color: {theme['subtitle_fg']}; background: transparent; border: none;")

        btn_style = f"""
            QPushButton {{
                background-color: {theme['win_btn_bg']};
                border: none;
                border-radius: 13px;
            }}
            QPushButton:hover {{
                background-color: {theme['win_btn_hover']};
            }}
        """
        close_style = f"""
            QPushButton {{
                background-color: {theme['win_btn_bg']};
                border: none;
                border-radius: 13px;
            }}
            QPushButton:hover {{
                background-color: #c01c28;
            }}
        """
        self.btn_min.setIcon(create_vector_icon("min", 14, theme["win_btn_icon"]))
        self.btn_min.setStyleSheet(btn_style)
        self.btn_max.setIcon(create_vector_icon("max", 14, theme["win_btn_icon"]))
        self.btn_max.setStyleSheet(btn_style)
        self.btn_close.setIcon(create_vector_icon("close", 14, theme["win_btn_icon"]))
        self.btn_close.setStyleSheet(close_style)

    def _toggle_maximize(self):
        if self.parent_window.isMaximized():
            self.parent_window.showNormal()
        else:
            self.parent_window.showMaximized()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._toggle_maximize()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.parent_window.isMaximized():
            self._drag_pos = event.globalPosition().toPoint() - self.parent_window.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.parent_window.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None


class MessengerWindow(QMainWindow):
    def __init__(
        self,
        db: LocalDatabase,
        net: NetworkManager,
        configurator: SystemNetworkConfigurator | None = None,
    ):
        super().__init__()
        self.db = db
        self.net = net
        self.configurator = configurator
        self.current_theme_name: str = self.db.get_theme()
        self.theme: dict[str, str] = get_theme(self.current_theme_name)

        self.current_chat_id: str | None = None
        self.current_is_group: bool = False
        self.active_sidebar_tab: str = "chats"  # "chats" або "online"
        self.sidebar_filter: str = ""
        self.chat_search_filter: str = ""
        self._pending_scroll_target: str | QWidget | None = None

        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(1060, 690)

        self._setup_ui()
        self._apply_theme()
        self._connect_signals()

        # Початкове заповнення списку (далі оновлення відбувається лише за подіями!)
        self.refresh_sidebar_list()

    def _setup_ui(self):
        self.root_container = QFrame()
        self.root_container.setObjectName("RootWindow")
        self.setCentralWidget(self.root_container)

        root_layout = QVBoxLayout(self.root_container)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        net_mode = (
            "LAN P2P • Захист активний"
            if (self.configurator and self.configurator.is_configured)
            else "LAN P2P"
        )
        self.title_bar = TitleBarWidget(self, "Messenger", net_mode, self.theme)
        root_layout.addWidget(self.title_bar)

        body = QWidget()
        body.setObjectName("MainBody")
        body.setStyleSheet("QWidget#MainBody { background: transparent; border: none; }")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # ==================== ЛІВА ПАНЕЛЬ (ПОШУК, ВКЛАДКИ, СПИСОК) ====================
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(320)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 6)
        sidebar_layout.setSpacing(0)

        self.sidebar_top = QFrame()
        self.sidebar_top.setObjectName("SidebarTop")
        self.sidebar_top.setFixedHeight(54)
        st_layout = QHBoxLayout(self.sidebar_top)
        st_layout.setContentsMargins(10, 8, 10, 6)
        st_layout.setSpacing(6)

        self.btn_menu = QPushButton()
        self.btn_menu.setFixedSize(36, 36)
        self.btn_menu.setCursor(Qt.PointingHandCursor)
        self.btn_menu.setToolTip("Меню, профіль, тема оформлення та аватар")
        self.btn_menu.clicked.connect(self._show_main_menu)

        self.search_box = QFrame()
        self.search_box.setObjectName("SearchBox")
        self.search_box.setFixedHeight(36)
        sb_layout = QHBoxLayout(self.search_box)
        sb_layout.setContentsMargins(10, 0, 8, 0)
        sb_layout.setSpacing(6)

        self.lbl_s_icon = QLabel()
        self.lbl_s_icon.setFixedSize(16, 16)
        self.lbl_s_icon.setStyleSheet("background: transparent; border: none;")

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Пошук чатів...")
        self.search_input.setFont(QFont("Segoe UI", 9))
        self.search_input.textChanged.connect(self._on_sidebar_search)

        sb_layout.addWidget(self.lbl_s_icon)
        sb_layout.addWidget(self.search_input)

        self.btn_new_group = QPushButton()
        self.btn_new_group.setFixedSize(36, 36)
        self.btn_new_group.setCursor(Qt.PointingHandCursor)
        self.btn_new_group.setToolTip("Створити спільний чат")
        self.btn_new_group.clicked.connect(self.open_create_group_dialog)

        st_layout.addWidget(self.btn_menu)
        st_layout.addWidget(self.search_box, 1)
        st_layout.addWidget(self.btn_new_group)
        sidebar_layout.addWidget(self.sidebar_top)

        # Дві вкладки на всю ширину під пошуком: "Чати" та "Користувачі онлайн"
        self.tabs_bar = QFrame()
        self.tabs_bar.setObjectName("TabsBar")
        self.tabs_bar.setFixedHeight(38)
        tabs_layout = QHBoxLayout(self.tabs_bar)
        tabs_layout.setContentsMargins(10, 2, 10, 6)
        tabs_layout.setSpacing(6)

        self.btn_tab_chats = QPushButton("Чати")
        self.btn_tab_chats.setCursor(Qt.PointingHandCursor)
        self.btn_tab_chats.setFixedHeight(28)
        self.btn_tab_chats.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.btn_tab_chats.clicked.connect(lambda: self._switch_sidebar_tab("chats"))

        self.btn_tab_online = QPushButton("Користувачі онлайн")
        self.btn_tab_online.setCursor(Qt.PointingHandCursor)
        self.btn_tab_online.setFixedHeight(28)
        self.btn_tab_online.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.btn_tab_online.clicked.connect(lambda: self._switch_sidebar_tab("online"))

        tabs_layout.addWidget(self.btn_tab_chats, 1)
        tabs_layout.addWidget(self.btn_tab_online, 1)
        sidebar_layout.addWidget(self.tabs_bar)

        self.peers_list = QListWidget()
        self.peers_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.peers_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sidebar_layout.addWidget(self.peers_list, 1)

        # ==================== ПРАВА ПАНЕЛЬ (ЧАТ) ====================
        self.chat_panel = QFrame()
        self.chat_panel.setObjectName("ChatPanel")
        chat_layout = QVBoxLayout(self.chat_panel)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)

        self.chat_header = QFrame()
        self.chat_header.setObjectName("ChatHeader")
        self.chat_header.setFixedHeight(54)
        ch_layout = QHBoxLayout(self.chat_header)
        ch_layout.setContentsMargins(14, 7, 12, 7)
        ch_layout.setSpacing(10)

        self.lbl_header_avatar = QLabel()
        self.lbl_header_avatar.setFixedSize(38, 38)
        self.lbl_header_avatar.setStyleSheet("background: transparent; border: none;")
        self.lbl_header_avatar.setPixmap(create_avatar_pixmap("default", 38))

        header_info = QVBoxLayout()
        header_info.setContentsMargins(0, 0, 0, 0)
        header_info.setSpacing(1)

        self.lbl_header_name = QLabel("Оберіть співрозмовника або спільний чат")
        self.lbl_header_name.setFont(QFont("Segoe UI", 10, QFont.Bold))

        self.lbl_header_sub = QLabel("Очікування подій у локальній мережі...")
        self.lbl_header_sub.setFont(QFont("Segoe UI", 8))

        header_info.addWidget(self.lbl_header_name)
        header_info.addWidget(self.lbl_header_sub)

        self.btn_chat_search = QPushButton()
        self.btn_chat_search.setFixedSize(34, 34)
        self.btn_chat_search.setCursor(Qt.PointingHandCursor)
        self.btn_chat_search.setToolTip("Пошук у поточному чаті")
        self.btn_chat_search.clicked.connect(self._toggle_chat_search)

        self.btn_chat_more = QPushButton()
        self.btn_chat_more.setFixedSize(34, 34)
        self.btn_chat_more.setCursor(Qt.PointingHandCursor)
        self.btn_chat_more.setToolTip("Дії з чатом")
        self.btn_chat_more.clicked.connect(self._show_chat_menu)

        ch_layout.addWidget(self.lbl_header_avatar)
        ch_layout.addLayout(header_info, 1)
        ch_layout.addWidget(self.btn_chat_search)
        ch_layout.addWidget(self.btn_chat_more)
        chat_layout.addWidget(self.chat_header)

        self.in_chat_search_bar = QFrame()
        self.in_chat_search_bar.setObjectName("InChatSearchBar")
        self.in_chat_search_bar.setVisible(False)
        self.in_chat_search_bar.setFixedHeight(42)
        ics_layout = QHBoxLayout(self.in_chat_search_bar)
        ics_layout.setContentsMargins(14, 5, 14, 5)
        self.in_chat_search_input = QLineEdit()
        self.in_chat_search_input.setPlaceholderText("Знайти повідомлення в історії...")
        self.in_chat_search_input.textChanged.connect(self._on_in_chat_search)
        ics_layout.addWidget(self.in_chat_search_input)
        chat_layout.addWidget(self.in_chat_search_bar)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("ChatScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.messages_container = QWidget()
        self.messages_container.setObjectName("MessagesContainer")
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setContentsMargins(0, 10, 0, 14)
        self.messages_layout.setSpacing(2)
        self.messages_layout.addStretch()

        self.scroll_area.setWidget(self.messages_container)
        chat_layout.addWidget(self.scroll_area, 1)

        self.input_bar = QFrame()
        self.input_bar.setObjectName("InputBar")
        self.input_bar.setFixedHeight(56)
        ib_layout = QHBoxLayout(self.input_bar)
        ib_layout.setContentsMargins(12, 9, 12, 9)
        ib_layout.setSpacing(8)

        self.btn_attach = QPushButton()
        self.btn_attach.setFixedSize(36, 36)
        self.btn_attach.setCursor(Qt.PointingHandCursor)
        self.btn_attach.setEnabled(False)
        self.btn_attach.setToolTip("Надіслати файл")
        self.btn_attach.clicked.connect(self.send_file_dialog)

        self.msg_input = QLineEdit()
        self.msg_input.setPlaceholderText("Написати повідомлення...")
        self.msg_input.setFixedHeight(36)
        self.msg_input.setEnabled(False)
        self.msg_input.setFont(QFont("Segoe UI", 10))
        self.msg_input.returnPressed.connect(self.send_text_message)

        self.btn_emoji = QPushButton()
        self.btn_emoji.setFixedSize(36, 36)
        self.btn_emoji.setCursor(Qt.PointingHandCursor)
        self.btn_emoji.setEnabled(False)
        self.btn_emoji.setToolTip("Вставити емодзі")
        self.btn_emoji.clicked.connect(self._show_emoji_picker)

        self.btn_send = QPushButton()
        self.btn_send.setFixedSize(36, 36)
        self.btn_send.setCursor(Qt.PointingHandCursor)
        self.btn_send.setEnabled(False)
        self.btn_send.setToolTip("Надіслати")
        self.btn_send.clicked.connect(self.send_text_message)

        ib_layout.addWidget(self.btn_attach)
        ib_layout.addWidget(self.msg_input, 1)
        ib_layout.addWidget(self.btn_emoji)
        ib_layout.addWidget(self.btn_send)
        chat_layout.addWidget(self.input_bar)

        body_layout.addWidget(self.sidebar)
        body_layout.addWidget(self.chat_panel, 1)
        root_layout.addWidget(body, 1)

    def _apply_theme(self):
        t = self.theme
        self.title_bar.apply_theme(t)

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(f"""
                QMenu {{
                    background-color: {t['menu_bg']};
                    color: {t['menu_fg']};
                    border: 1px solid {t['menu_border']};
                    border-radius: 8px;
                    padding: 5px;
                }}
                QMenu::item {{
                    padding: 7px 16px;
                    border-radius: 5px;
                    background: transparent;
                }}
                QMenu::item:selected {{
                    background-color: #3584e4;
                    color: #ffffff;
                }}
                QMenu::separator {{
                    height: 1px;
                    background-color: {t['menu_sep']};
                    margin: 4px 8px;
                }}
                QMessageBox, QInputDialog {{
                    background-color: {t['dialog_bg']};
                    color: {t['text_primary']};
                }}
                QMessageBox QLabel, QInputDialog QLabel {{
                    color: {t['text_primary']};
                    background: transparent;
                    border: none;
                }}
                QMessageBox QPushButton, QInputDialog QPushButton {{
                    background-color: {t['dialog_btn_bg']};
                    color: {t['text_primary']};
                    border: 1px solid {t['dialog_btn_border']};
                    border-radius: 6px;
                    padding: 6px 14px;
                    min-width: 72px;
                }}
                QMessageBox QPushButton:hover, QInputDialog QPushButton:hover {{
                    background-color: {t['dialog_btn_hover']};
                }}
                QInputDialog QLineEdit {{
                    background-color: {t['input_bg']};
                    color: {t['input_fg']};
                    border: 1px solid {t['input_border']};
                    border-radius: 6px;
                    padding: 6px 10px;
                }}
            """)

        self.root_container.setStyleSheet(f"""
            QFrame#RootWindow {{
                background-color: {t['window_bg']};
                border: 1px solid {t['window_border']};
                border-radius: 10px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin: 2px;
            }}
            QScrollBar::handle:vertical {{
                background: {t['scrollbar_handle']};
                border-radius: 3px;
                min-height: 24px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {t['scrollbar_hover']};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)

        self.sidebar.setStyleSheet(f"""
            QFrame#Sidebar {{
                background-color: {t['sidebar_bg']};
                border-right: 1px solid {t['sidebar_border']};
                border-bottom-left-radius: 10px;
            }}
        """)
        self.sidebar_top.setStyleSheet(f"""
            QFrame#SidebarTop {{
                background-color: {t['sidebar_bg']};
                border: none;
            }}
        """)

        sidebar_btn_style = f"""
            QPushButton {{
                background-color: transparent;
                border: none;
                border-radius: 8px;
            }}
            QPushButton:hover {{
                background-color: {t['sidebar_btn_hover']};
            }}
        """
        self.btn_menu.setIcon(create_vector_icon("menu", 19, t["icon_fg"]))
        self.btn_menu.setStyleSheet(sidebar_btn_style)

        self.btn_new_group.setIcon(create_vector_icon("plus", 19, t["icon_fg"]))
        self.btn_new_group.setStyleSheet(sidebar_btn_style)

        self.search_box.setStyleSheet(f"""
            QFrame#SearchBox {{
                background-color: {t['input_bg']};
                border: 1px solid {t['input_border']};
                border-radius: 8px;
            }}
        """)
        self.lbl_s_icon.setPixmap(create_vector_icon("search", 16, t["muted_icon_fg"]).pixmap(16, 16))
        self.search_input.setStyleSheet(f"""
            QLineEdit {{
                background: transparent;
                border: none;
                color: {t['input_fg']};
            }}
        """)

        self.tabs_bar.setStyleSheet(f"""
            QFrame#TabsBar {{
                background-color: {t['sidebar_bg']};
                border-bottom: 1px solid {t['sidebar_border']};
            }}
        """)

        self.peers_list.setStyleSheet(f"""
            QListWidget {{
                background-color: {t['sidebar_bg']};
                border: none;
                outline: none;
            }}
            QListWidget::item {{
                background-color: {t['sidebar_bg']};
                border-bottom: 1px solid {t['sidebar_item_border']};
                padding: 0px;
            }}
            QListWidget::item:hover {{
                background-color: {t['sidebar_item_hover']};
            }}
            QListWidget::item:selected {{
                background-color: {t['sidebar_item_selected']};
                border-bottom: 1px solid {t['sidebar_item_selected']};
            }}
        """)

        self.chat_panel.setStyleSheet(f"""
            QFrame#ChatPanel {{
                background-color: {t['window_bg']};
                border-bottom-right-radius: 10px;
            }}
        """)
        self.chat_header.setStyleSheet(f"""
            QFrame#ChatHeader {{
                background-color: {t['chat_header_bg']};
                border-bottom: 1px solid {t['chat_header_border']};
            }}
        """)
        self.lbl_header_name.setStyleSheet(f"color: {t['text_primary']}; background: transparent; border: none;")
        self.lbl_header_sub.setStyleSheet(f"color: {t['text_secondary']}; background: transparent; border: none;")

        icon_btn_style = f"""
            QPushButton {{
                background-color: transparent;
                border: none;
                border-radius: 8px;
            }}
            QPushButton:hover {{
                background-color: {t['sidebar_btn_hover']};
            }}
        """
        self.btn_chat_search.setIcon(create_vector_icon("search", 18, t["icon_fg"]))
        self.btn_chat_search.setStyleSheet(icon_btn_style)
        self.btn_chat_more.setIcon(create_vector_icon("dots", 18, t["icon_fg"]))
        self.btn_chat_more.setStyleSheet(icon_btn_style)

        self.in_chat_search_bar.setStyleSheet(f"""
            QFrame#InChatSearchBar {{
                background-color: {t['search_bar_bg']};
                border-bottom: 1px solid {t['chat_header_border']};
            }}
        """)
        self.in_chat_search_input.setStyleSheet(f"""
            QLineEdit {{
                background-color: {t['input_bg']};
                color: {t['input_fg']};
                border: 1px solid {t['input_border']};
                border-radius: 6px;
                padding: 4px 10px;
            }}
        """)

        self.scroll_area.setStyleSheet(f"""
            QScrollArea#ChatScrollArea {{
                background-color: {t['window_bg']};
                border: none;
            }}
        """)
        self.messages_container.setStyleSheet(f"""
            QWidget#MessagesContainer {{
                background-color: {t['window_bg']};
                border: none;
            }}
        """)

        self.input_bar.setStyleSheet(f"""
            QFrame#InputBar {{
                background-color: {t['input_bar_bg']};
                border-top: 1px solid {t['input_bar_border']};
                border-bottom-right-radius: 10px;
            }}
        """)
        self.btn_attach.setIcon(create_vector_icon("attach", 19, t["icon_fg"]))
        self.btn_attach.setStyleSheet(icon_btn_style)
        self.btn_emoji.setIcon(create_vector_icon("emoji", 19, t["icon_fg"]))
        self.btn_emoji.setStyleSheet(icon_btn_style)
        self.btn_send.setIcon(create_vector_icon("send", 19, t["icon_fg"]))
        self.btn_send.setStyleSheet(icon_btn_style)

        self.msg_input.setStyleSheet(f"""
            QLineEdit {{
                background-color: {t['input_bg']};
                color: {t['input_fg']};
                border: 1px solid {t['input_border']};
                border-radius: 8px;
                padding: 0 12px;
            }}
            QLineEdit:focus {{
                border: 1px solid {t['input_focus_border']};
            }}
        """)

        self._update_tab_styles()

    def _toggle_theme(self):
        new_theme = "light" if self.current_theme_name == "dark" else "dark"
        self.current_theme_name = new_theme
        self.theme = get_theme(new_theme)
        self.db.set_theme(new_theme)
        self._apply_theme()
        self.refresh_sidebar_list()
        if self.current_chat_id:
            self.load_chat_history(self.current_chat_id, self.current_is_group, keep_scroll=True)

    def _connect_signals(self):
        self.peers_list.itemClicked.connect(self.on_sidebar_item_clicked)
        self.scroll_area.verticalScrollBar().rangeChanged.connect(self._on_chat_scroll_range_changed)
        self.net.peer_updated.connect(self._on_peer_state_changed)
        self.net.avatar_updated.connect(self._on_avatar_changed)
        self.net.group_updated.connect(self._on_group_changed)
        self.net.message_received.connect(self.on_message_received)
        self.net.error_occurred.connect(self.show_error)

    # ==================== ПОДІЄВІ ОБРОБНИКИ ОНОВЛЕННЯ ІНТЕРФЕЙСУ ====================

    def _on_peer_state_changed(self):
        self.refresh_sidebar_list()

    def _on_avatar_changed(self, peer_id: str):
        self.refresh_sidebar_list()
        if self.current_chat_id:
            if not self.current_is_group and self.current_chat_id in (peer_id, self.net.node_id):
                self.load_chat_history(self.current_chat_id, False, keep_scroll=True)
            elif self.current_is_group:
                grp = self.db.get_group(self.current_chat_id)
                if grp and peer_id in grp["members"]:
                    self.load_chat_history(self.current_chat_id, True, keep_scroll=True)

    def _on_group_changed(self, group_id: str):
        if self.current_is_group and self.current_chat_id == group_id:
            grp = self.db.get_group(group_id)
            if not grp:
                self._reset_chat_panel_to_empty()
            else:
                self.load_chat_history(group_id, True, keep_scroll=True)
        self.refresh_sidebar_list()

    def _reset_chat_panel_to_empty(self):
        self.current_chat_id = None
        self.current_is_group = False
        self._pending_scroll_target = None
        self.msg_input.setEnabled(False)
        self.btn_send.setEnabled(False)
        self.btn_attach.setEnabled(False)
        self.btn_emoji.setEnabled(False)
        self.lbl_header_avatar.setPixmap(create_avatar_pixmap("default", 38))
        self.lbl_header_name.setText("Оберіть співрозмовника або спільний чат")
        self.lbl_header_sub.setText("Очікування подій у локальній мережі...")
        while self.messages_layout.count() > 1:
            child = self.messages_layout.takeAt(1)
            if child.widget():
                child.widget().deleteLater()

    # -------------------- ВКЛАДКИ: "ЧАТИ" ТА "КОРИСТУВАЧІ ОНЛАЙН" --------------------

    def _switch_sidebar_tab(self, tab_name: str):
        if self.active_sidebar_tab == tab_name:
            return
        self.active_sidebar_tab = tab_name
        self.search_input.setPlaceholderText(
            "Пошук чатів..." if tab_name == "chats" else "Пошук користувачів онлайн..."
        )
        self._update_tab_styles()
        self.refresh_sidebar_list()

    def _update_tab_styles(self):
        t = self.theme
        active_css = f"""
            QPushButton {{
                background-color: {t['tab_active_bg']};
                color: {t['tab_active_fg']};
                border: none;
                border-radius: 7px;
                padding: 0 8px;
            }}
        """
        inactive_css = f"""
            QPushButton {{
                background-color: {t['tab_inactive_bg']};
                color: {t['tab_inactive_fg']};
                border: none;
                border-radius: 7px;
                padding: 0 8px;
            }}
            QPushButton:hover {{
                background-color: {t['tab_inactive_hover_bg']};
                color: {t['tab_inactive_hover_fg']};
            }}
        """
        self.btn_tab_chats.setStyleSheet(
            active_css if self.active_sidebar_tab == "chats" else inactive_css
        )
        self.btn_tab_online.setStyleSheet(
            active_css if self.active_sidebar_tab == "online" else inactive_css
        )

    # -------------------- МЕНЮ, АВАТАР, ТЕМА, ГРУПОВІ ДІЇ --------------------

    def _show_main_menu(self):
        menu = QMenu(self)
        act_group = menu.addAction("👥  Створити спільний чат")
        menu.addSeparator()
        act_avatar = menu.addAction("🖼️  Змінити аватар (кадрування)")
        act_name = menu.addAction(f"👤  Змінити ім'я ({self.net.username})")
        theme_label = (
            "☀️  Перемкнути на світлу тему"
            if self.current_theme_name == "dark"
            else "🌙  Перемкнути на темну тему"
        )
        act_theme = menu.addAction(theme_label)
        menu.addSeparator()
        act_net = menu.addAction("🛡️  Стан мережі та брандмауера")
        act_folder = menu.addAction("📂  Папка отриманих файлів")

        chosen = menu.exec(self.btn_menu.mapToGlobal(QPoint(0, self.btn_menu.height() + 4)))
        if chosen == act_group:
            self.open_create_group_dialog()
        elif chosen == act_avatar:
            self.open_avatar_cropper()
        elif chosen == act_name:
            self.change_username()
        elif chosen == act_theme:
            self._toggle_theme()
        elif chosen == act_net:
            self._show_network_info()
        elif chosen == act_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(self.net.download_dir)))

    def open_avatar_cropper(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Оберіть зображення для аватару",
            "",
            "Зображення (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not path:
            return

        has_existing = os.path.exists(self.net.my_avatar_path)
        try:
            dlg = AvatarCropDialog(
                path,
                has_existing_avatar=has_existing,
                theme_name=self.current_theme_name,
                parent=self,
            )
        except ValueError as e:
            QMessageBox.warning(self, "Помилка", str(e))
            return

        if dlg.exec() == QDialog.Accepted:
            if dlg.reset_requested:
                self.net.clear_my_avatar()
            elif dlg.saved_png_path:
                try:
                    self.net.set_my_avatar_file(dlg.saved_png_path)
                finally:
                    if os.path.exists(dlg.saved_png_path):
                        try:
                            os.remove(dlg.saved_png_path)
                        except OSError:
                            pass

    def open_create_group_dialog(self):
        peers = self.db.get_all_peers()
        dlg = CreateGroupDialog(peers=peers, net=self.net, theme=self.theme, parent=self)
        if dlg.exec() == QDialog.Accepted:
            group_id = self.net.create_group_chat(dlg.group_name, dlg.selected_peer_ids)
            self._switch_sidebar_tab("chats")
            self._open_chat(group_id, is_group=True)

    def _show_chat_menu(self):
        menu = QMenu(self)
        act_members = None
        act_add_members = None
        act_leave_group = None

        if self.current_is_group and self.current_chat_id:
            act_members = menu.addAction("👥  Учасники спільного чату")
            act_add_members = menu.addAction("➕  Додати учасників до чату")
            menu.addSeparator()

        act_downloads = menu.addAction("📂  Відкрити отримані файли")
        act_clear = menu.addAction("🗑️  Очистити історію чату")
        act_clear.setEnabled(self.current_chat_id is not None)

        if self.current_is_group and self.current_chat_id:
            menu.addSeparator()
            act_leave_group = menu.addAction("🚪  Вийти зі спільного чату")

        chosen = menu.exec(self.btn_chat_more.mapToGlobal(QPoint(-180, self.btn_chat_more.height() + 4)))
        if act_members and chosen == act_members and self.current_chat_id:
            self._show_group_members_dialog(self.current_chat_id)
        elif act_add_members and chosen == act_add_members and self.current_chat_id:
            self._open_add_group_members_dialog(self.current_chat_id)
        elif act_leave_group and chosen == act_leave_group and self.current_chat_id:
            self._confirm_and_leave_group(self.current_chat_id)
        elif chosen == act_downloads:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(self.net.download_dir)))
        elif chosen == act_clear and self.current_chat_id:
            self.db.clear_messages(self.current_chat_id, self.current_is_group)
            self.load_chat_history(self.current_chat_id, self.current_is_group)
            self.refresh_sidebar_list()

    def _show_group_members_dialog(self, group_id: str):
        grp = self.db.get_group(group_id)
        if not grp:
            return
        dlg = GroupMembersDialog(grp=grp, db=self.db, net=self.net, theme=self.theme, parent=self)
        dlg.open_direct_chat_requested.connect(self._open_direct_chat_with_user)
        dlg.add_members_requested.connect(lambda: self._open_add_group_members_dialog(group_id))
        dlg.leave_group_requested.connect(lambda: self._confirm_and_leave_group(group_id))
        dlg.exec()

    def _open_add_group_members_dialog(self, group_id: str):
        grp = self.db.get_group(group_id)
        if not grp:
            return
        existing_set = set(grp["members"])
        candidates = [p for p in self.db.get_all_peers() if p["node_id"] not in existing_set]
        dlg = AddGroupMembersDialog(
            group_name=grp["name"],
            candidate_peers=candidates,
            net=self.net,
            theme=self.theme,
            parent=self,
        )
        if dlg.exec() == QDialog.Accepted and dlg.selected_peer_ids:
            self.net.add_members_to_group(group_id, dlg.selected_peer_ids)

    def _confirm_and_leave_group(self, group_id: str):
        grp = self.db.get_group(group_id)
        if not grp:
            return
        reply = QMessageBox.question(
            self,
            "Вихід зі спільного чату",
            f"Ви дійсно хочете вийти зі спільного чату «{grp['name']}»?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.net.leave_group_chat(group_id)

    def _open_direct_chat_with_user(self, target_node_id: str, target_username: str = ""):
        """Відкриває область переписки з користувачем (приватний чат створюється після першого повідомлення)."""
        if not target_node_id or target_node_id == self.net.node_id:
            return
        self.db.ensure_peer_record(target_node_id, target_username)
        peer = self.db.get_peer(target_node_id)
        if peer and int(peer.get("has_chat") or 0) == 1:
            self._switch_sidebar_tab("chats")
        elif peer and (time.time() - float(peer.get("last_seen") or 0)) <= ONLINE_TIMEOUT:
            self._switch_sidebar_tab("online")
        self._open_chat(target_node_id, is_group=False)

    def _show_network_info(self):
        ips = ", ".join(self.net.get_local_ips()) or "не визначено"
        auto_state = (
            "Увімкнено (профіль переведено у Приватну мережу, порти відкрито; при виході повернуться назад)"
            if (self.configurator and self.configurator.is_configured)
            else "Вимкнено (запущено без прав адміністратора)"
        )
        info_text = (
            f"Ваше ім'я: {self.net.username}\n"
            f"Локальні IP-адреси: {ips}\n"
            f"TCP-порт прийому: {self.net.tcp_port}\n"
            f"UDP-порт виявлення: {DISCOVERY_PORT}\n\n"
            f"Автоналаштування Windows: {auto_state}"
        )
        QMessageBox.information(self, "Мережева діагностика", info_text)

    def _show_emoji_picker(self):
        t = self.theme
        emojis = ["👍", "👋", "😊", "😂", "🔥", "❤️", "✅", "📎", "🎉", "🤝", "⚡", "💻"]
        popup = QMenu(self)
        container = QWidget()
        container.setObjectName("EmojiContainer")
        container.setStyleSheet("QWidget#EmojiContainer { background: transparent; border: none; }")
        grid = QGridLayout(container)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(4)

        for idx, em in enumerate(emojis):
            btn = QPushButton(em)
            btn.setFixedSize(32, 32)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {t['emoji_btn_bg']};
                    border: none;
                    border-radius: 6px;
                    font-size: 16px;
                }}
                QPushButton:hover {{
                    background: #3584e4;
                }}
            """)
            btn.clicked.connect(lambda _=False, ch=em, m=popup: self._insert_emoji(ch, m))
            grid.addWidget(btn, idx // 4, idx % 4)

        action = QWidgetAction(popup)
        action.setDefaultWidget(container)
        popup.addAction(action)
        popup.exec(self.btn_emoji.mapToGlobal(QPoint(-90, -135)))

    def _insert_emoji(self, emoji_char: str, menu: QMenu):
        self.msg_input.insert(emoji_char)
        self.msg_input.setFocus()
        menu.close()

    def change_username(self):
        new_name, ok = QInputDialog.getText(
            self, "Зміна імені", "Введіть ваше ім'я в локальній мережі:", text=self.net.username
        )
        if ok and new_name.strip():
            clean_name = new_name.strip()
            self.net.username = clean_name
            self.db.update_username(clean_name)
            if self.current_chat_id:
                self.load_chat_history(self.current_chat_id, self.current_is_group, keep_scroll=True)

    def _on_sidebar_search(self, text: str):
        self.sidebar_filter = text.strip().lower()
        self.refresh_sidebar_list()

    def _toggle_chat_search(self):
        visible = not self.in_chat_search_bar.isVisible()
        self.in_chat_search_bar.setVisible(visible)
        if visible:
            self.in_chat_search_input.setFocus()
        else:
            self.in_chat_search_input.clear()
            self.chat_search_filter = ""
            if self.current_chat_id:
                self.load_chat_history(self.current_chat_id, self.current_is_group)

    def _on_in_chat_search(self, text: str):
        self.chat_search_filter = text.strip()
        if self.current_chat_id:
            self.load_chat_history(self.current_chat_id, self.current_is_group)

    # -------------------- СПИСОК КОРИСТУВАЧІВ І ЧАТІВ ПО ВКЛАДКАХ --------------------

    def _is_chat_online(self, chat: dict, now: float) -> bool:
        if chat.get("is_group"):
            for mid in chat.get("members", []):
                if mid == self.net.node_id:
                    continue
                p = self.db.get_peer(mid)
                if p and (now - float(p.get("last_seen") or 0)) <= ONLINE_TIMEOUT:
                    return True
            return False
        return (now - float(chat.get("last_seen") or 0)) <= ONLINE_TIMEOUT

    def refresh_sidebar_list(self):
        now = time.time()
        active_chats = self.db.get_active_chats()
        online_peers = self.db.get_online_peers(ONLINE_TIMEOUT)

        # Оновлюємо лічильник на вкладці "Користувачі онлайн"
        online_cnt = len(online_peers)
        self.btn_tab_online.setText(
            f"Користувачі онлайн ({online_cnt})" if online_cnt > 0 else "Користувачі онлайн"
        )
        total_unread = sum(int(c.get("unread_count") or 0) for c in active_chats)
        self.btn_tab_chats.setText(
            f"Чати ({total_unread})" if total_unread > 0 else "Чати"
        )

        # Оновлюємо шапку поточного чату, якщо він відкритий
        if self.current_chat_id:
            if self.current_is_group:
                grp = self.db.get_group(self.current_chat_id)
                if grp:
                    grp_view = dict(grp)
                    grp_view["is_group"] = True
                    grp_view["chat_id"] = grp["group_id"]
                    grp_view["title"] = grp["name"]
                    self._update_chat_header(grp_view, self._is_chat_online(grp_view, now), now)
            else:
                peer = self.db.get_peer(self.current_chat_id)
                if peer:
                    peer_view = dict(peer)
                    peer_view["is_group"] = False
                    peer_view["chat_id"] = peer["node_id"]
                    peer_view["title"] = peer["username"]
                    self._update_chat_header(peer_view, self._is_chat_online(peer_view, now), now)

        self.peers_list.blockSignals(True)
        self.peers_list.clear()

        if self.active_sidebar_tab == "chats":
            for chat in active_chats:
                is_group = bool(chat.get("is_group", False))
                if self.sidebar_filter:
                    haystack = (
                        f"{chat['title']} {chat.get('ip', '')} {chat.get('last_msg_content') or ''}"
                    ).lower()
                    if self.sidebar_filter not in haystack:
                        continue

                is_online = self._is_chat_online(chat, now)
                is_selected = (
                    chat["chat_id"] == self.current_chat_id
                    and is_group == self.current_is_group
                )

                item = QListWidgetItem()
                item.setData(Qt.UserRole, (chat["chat_id"], is_group, False))
                item.setSizeHint(QSize(300, 62))

                custom_av = None if is_group else self.net.get_peer_avatar_path(chat["chat_id"])
                row_widget = PeerRowWidget(
                    item_data=chat,
                    my_node_id=self.net.node_id,
                    is_online=is_online,
                    is_selected=is_selected,
                    theme=self.theme,
                    custom_avatar_path=custom_av,
                    online_directory_mode=False,
                )

                self.peers_list.addItem(item)
                self.peers_list.setItemWidget(item, row_widget)
                if is_selected:
                    item.setSelected(True)
        else:
            for peer in online_peers:
                if self.sidebar_filter:
                    haystack = f"{peer['username']} {peer.get('ip', '')}".lower()
                    if self.sidebar_filter not in haystack:
                        continue

                is_selected = (
                    peer["node_id"] == self.current_chat_id
                    and not self.current_is_group
                )

                item = QListWidgetItem()
                item.setData(Qt.UserRole, (peer["node_id"], False, True))
                item.setSizeHint(QSize(300, 62))

                row_widget = PeerRowWidget(
                    item_data=peer,
                    my_node_id=self.net.node_id,
                    is_online=True,
                    is_selected=is_selected,
                    theme=self.theme,
                    custom_avatar_path=self.net.get_peer_avatar_path(peer["node_id"]),
                    online_directory_mode=True,
                )

                self.peers_list.addItem(item)
                self.peers_list.setItemWidget(item, row_widget)
                if is_selected:
                    item.setSelected(True)

        self.peers_list.blockSignals(False)

    def _update_chat_header(self, chat: dict, is_online: bool, now: float):
        is_group = bool(chat.get("is_group", False))
        custom_av = None if is_group else self.net.get_peer_avatar_path(chat["chat_id"])

        self.lbl_header_avatar.setPixmap(
            create_avatar_pixmap(
                chat["chat_id"],
                size=38,
                is_online=is_online,
                ring_color=self.theme["chat_header_bg"],
                custom_image_path=custom_av,
                is_group=is_group,
            )
        )
        self.lbl_header_name.setText(chat["title"])

        if is_group:
            members = chat.get("members", [])
            online_cnt = 1
            for mid in members:
                if mid == self.net.node_id:
                    continue
                p = self.db.get_peer(mid)
                if p and (now - float(p.get("last_seen") or 0)) <= ONLINE_TIMEOUT:
                    online_cnt += 1
            self.lbl_header_sub.setText(
                f"Спільний чат • {len(members)} учасн. ({online_cnt} в мережі)"
            )
        else:
            if is_online:
                self.lbl_header_sub.setText(f"В мережі • {chat['ip']}")
            else:
                last_str = format_sidebar_time(chat.get("last_seen"))
                if last_str:
                    self.lbl_header_sub.setText(f"Не в мережі • був(ла) {last_str}")
                else:
                    self.lbl_header_sub.setText("Не в мережі")

    def on_sidebar_item_clicked(self, item: QListWidgetItem):
        chat_id, is_group, _ = item.data(Qt.UserRole)
        self._open_chat(chat_id, bool(is_group))

    def _open_chat(self, chat_id: str, is_group: bool):
        self.current_chat_id = chat_id
        self.current_is_group = is_group

        self.msg_input.setEnabled(True)
        self.btn_send.setEnabled(True)
        self.btn_attach.setEnabled(True)
        self.btn_emoji.setEnabled(True)
        self.msg_input.setFocus()

        # Спочатку рендеримо історію, поки в БД збережені прапорці is_read == 0
        self.load_chat_history(chat_id, is_group, highlight_unread=True)
        # Після цього позначаємо повідомлення прочитаними
        self.db.mark_as_read(chat_id, is_group)
        self.refresh_sidebar_list()

    def on_message_received(self, chat_id: str, is_group: bool):
        if self.current_chat_id == chat_id and self.current_is_group == is_group:
            sb = self.scroll_area.verticalScrollBar()
            was_at_bottom = (sb.maximum() - sb.value()) <= 80

            self.db.mark_as_read(chat_id, is_group)
            self.load_chat_history(chat_id, is_group, keep_scroll=not was_at_bottom)
        self.refresh_sidebar_list()

    # -------------------- ІСТОРІЯ ПОВІДОМЛЕНЬ І ПОЗИЦІОНУВАННЯ СКРОЛУ --------------------

    def load_chat_history(
        self,
        chat_id: str,
        is_group: bool,
        keep_scroll: bool = False,
        highlight_unread: bool = False,
    ):
        prev_scroll = self.scroll_area.verticalScrollBar().value()
        self._pending_scroll_target = None

        while self.messages_layout.count() > 1:
            child = self.messages_layout.takeAt(1)
            if child.widget():
                child.widget().deleteLater()

        peer_cache: dict[str, dict | None] = {}

        if is_group:
            grp = self.db.get_group(chat_id)
            if not grp:
                return
            member_labels = []
            for mid in grp["members"]:
                if mid == self.net.node_id:
                    member_labels.append(f"{self.net.username} (Ви)")
                else:
                    p = self.db.get_peer(mid)
                    member_labels.append(p["username"] if p else grp["member_names"].get(mid, mid[:8]))

            self.messages_layout.addWidget(
                SystemPillWidget(
                    title=grp["name"],
                    avatar_seed=grp["group_id"],
                    subtitle="Учасники: " + ", ".join(member_labels),
                    theme=self.theme,
                    is_group=True,
                )
            )
        else:
            peer = self.db.get_peer(chat_id)
            if not peer:
                return
            peer_cache[chat_id] = peer
            self.messages_layout.addWidget(
                SystemPillWidget(
                    title=peer["username"],
                    avatar_seed=peer["node_id"],
                    subtitle="підключено через локальну мережу",
                    theme=self.theme,
                    custom_avatar_path=self.net.get_peer_avatar_path(peer["node_id"]),
                    is_group=False,
                )
            )

        messages = self.db.get_messages(chat_id, is_group=is_group)
        first_unread_widget: QWidget | None = None
        unread_divider_inserted = False

        for msg in messages:
            if self.chat_search_filter and self.chat_search_filter.lower() not in msg["content"].lower():
                continue

            is_unread = highlight_unread and int(msg.get("is_read", 1)) == 0
            if is_unread and not unread_divider_inserted:
                divider = UnreadDividerWidget(self.theme)
                self.messages_layout.addWidget(divider)
                first_unread_widget = divider
                unread_divider_inserted = True

            if msg["msg_type"] == "system":
                self.messages_layout.addWidget(EventNoticeWidget(msg["content"], self.theme))
                continue

            sender_id = msg["sender_id"]
            is_mine = sender_id == self.net.node_id
            if is_mine:
                sender_name = self.net.username
            else:
                if sender_id not in peer_cache:
                    peer_cache[sender_id] = self.db.get_peer(sender_id)
                p_info = peer_cache[sender_id]
                sender_name = (
                    (p_info["username"] if p_info else None)
                    or msg.get("sender_name")
                    or sender_id[:8]
                )

            bubble = MessageBubbleWidget(
                msg=msg,
                is_mine=is_mine,
                sender_name=sender_name,
                avatar_seed=sender_id,
                theme=self.theme,
                custom_avatar_path=self.net.get_peer_avatar_path(sender_id),
                highlight_query=self.chat_search_filter,
                clickable_user=(is_group and not is_mine),
            )
            if is_group and not is_mine:
                bubble.user_clicked.connect(self._open_direct_chat_with_user)
            self.messages_layout.addWidget(bubble)

        if keep_scroll:
            QTimer.singleShot(15, lambda: self.scroll_area.verticalScrollBar().setValue(prev_scroll))
        elif first_unread_widget is not None:
            self._pending_scroll_target = first_unread_widget
            QTimer.singleShot(0, self._apply_pending_scroll)
        else:
            self._pending_scroll_target = "bottom"
            QTimer.singleShot(0, self._apply_pending_scroll)

    def _on_chat_scroll_range_changed(self, _min_val: int, _max_val: int):
        """Спрацьовує щоразу, коли Qt перераховує висоту контейнера повідомлень."""
        if self._pending_scroll_target is not None:
            self._apply_pending_scroll()

    def _apply_pending_scroll(self):
        target = self._pending_scroll_target
        if target is None:
            return

        self.messages_container.adjustSize()
        sb = self.scroll_area.verticalScrollBar()

        if target == "bottom":
            sb.setValue(sb.maximum())
        elif isinstance(target, QWidget):
            target_y = max(0, target.y() - 12)
            sb.setValue(min(target_y, sb.maximum()))

        QTimer.singleShot(30, self._finalize_pending_scroll)

    def _finalize_pending_scroll(self):
        target = self._pending_scroll_target
        if target is None:
            return
        sb = self.scroll_area.verticalScrollBar()
        if target == "bottom":
            sb.setValue(sb.maximum())
        elif isinstance(target, QWidget):
            target_y = max(0, target.y() - 12)
            sb.setValue(min(target_y, sb.maximum()))
        self._pending_scroll_target = None

    def _scroll_to_bottom(self):
        sb = self.scroll_area.verticalScrollBar()
        sb.setValue(sb.maximum())

    # -------------------- НАДСИЛАННЯ ПОВІДОМЛЕНЬ І ФАЙЛІВ --------------------

    def send_text_message(self):
        if not self.current_chat_id:
            return
        text = self.msg_input.text().strip()
        if not text:
            return

        self.msg_input.clear()
        if self.current_is_group:
            self.net.send_group_text(self.current_chat_id, text)
        else:
            peer = self.db.get_peer(self.current_chat_id)
            if peer:
                self.net.send_text(peer, text)

    def send_file_dialog(self):
        if not self.current_chat_id:
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Оберіть файл для надсилання"
        )
        if not file_path:
            return

        if self.current_is_group:
            self.net.send_group_file(self.current_chat_id, file_path)
        else:
            peer = self.db.get_peer(self.current_chat_id)
            if peer:
                self.net.send_file(peer, file_path)

    def show_error(self, text: str):
        QMessageBox.warning(self, "Мережеве сповіщення", text)

    def closeEvent(self, event):
        self.net.stop()
        if self.configurator:
            self.configurator.restore()
        event.accept()