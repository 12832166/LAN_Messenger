THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "name": "dark",
        "window_bg": "#222222",
        "window_border": "#141414",
        "titlebar_bg": "#242424",
        "titlebar_border": "#181818",
        "title_fg": "#ffffff",
        "subtitle_fg": "#9a9996",
        "win_btn_bg": "#363636",
        "win_btn_hover": "#484848",
        "win_btn_icon": "#deddda",
        "sidebar_bg": "#2b2b2b",
        "sidebar_border": "#181818",
        "sidebar_item_border": "#242424",
        "sidebar_item_hover": "#343434",
        "sidebar_item_selected": "#256bb8",
        "sidebar_btn_hover": "#3a3a3a",
        "icon_fg": "#deddda",
        "muted_icon_fg": "#9a9996",
        "input_bg": "#383838",
        "input_fg": "#ffffff",
        "input_border": "#454545",
        "input_focus_border": "#3584e4",
        "tab_active_bg": "#3584e4",
        "tab_active_fg": "#ffffff",
        "tab_inactive_bg": "#363636",
        "tab_inactive_fg": "#b0afac",
        "tab_inactive_hover_bg": "#424242",
        "tab_inactive_hover_fg": "#ffffff",
        "chat_header_bg": "#2b2b2b",
        "chat_header_border": "#181818",
        "search_bar_bg": "#282828",
        "input_bar_bg": "#2b2b2b",
        "input_bar_border": "#181818",
        "text_primary": "#ffffff",
        "text_secondary": "#9a9996",
        "text_preview": "#b0afac",
        "selected_sub_fg": "#dceafe",
        "selected_preview_fg": "#e6f0fd",
        "bubble_mine_bg": "#256bb8",
        "bubble_mine_fg": "#ffffff",
        "bubble_mine_sender": "#ffffff",
        "bubble_mine_ts": "#cfe3fa",
        "bubble_other_bg": "#3a3a3a",
        "bubble_other_fg": "#f6f5f4",
        "bubble_other_sender": "#99c1f1",
        "bubble_other_sender_hover": "#ffffff",
        "bubble_other_ts": "#9a9996",
        "file_btn_mine_bg": "rgba(0, 0, 0, 0.22)",
        "file_btn_mine_hover": "rgba(0, 0, 0, 0.35)",
        "file_btn_mine_fg": "#ffffff",
        "file_btn_mine_border": "rgba(255, 255, 255, 0.18)",
        "file_btn_other_bg": "rgba(0, 0, 0, 0.22)",
        "file_btn_other_hover": "rgba(0, 0, 0, 0.35)",
        "file_btn_other_fg": "#ffffff",
        "file_btn_other_border": "rgba(255, 255, 255, 0.18)",
        "system_card_bg": "#3c3c3c",
        "system_card_title": "#ffffff",
        "system_card_sub": "#deddda",
        "event_pill_bg": "#303030",
        "event_pill_fg": "#b0afac",
        "menu_bg": "#303030",
        "menu_fg": "#f6f5f4",
        "menu_border": "#454545",
        "menu_sep": "#424242",
        "scrollbar_handle": "#4f4f4f",
        "scrollbar_hover": "#686868",
        "dialog_bg": "#2b2b2b",
        "dialog_scroll_bg": "#242424",
        "dialog_scroll_border": "#3c3c3c",
        "dialog_row_bg": "#2e2e2e",
        "dialog_row_hover": "#383838",
        "dialog_btn_bg": "#383838",
        "dialog_btn_hover": "#464646",
        "dialog_btn_border": "#484848",
        "danger_btn_bg": "#4a2528",
        "danger_btn_border": "#7a3238",
        "danger_btn_fg": "#ffb4b8",
        "danger_btn_hover": "#692c31",
        "link_fg": "#62a0ea",
        "check_unselected_bg": "#deddda",
        "check_unselected_fg": "#2b2b2b",
        "online_badge_fg": "#57e389",
        "online_badge_bg": "rgba(46, 194, 126, 0.16)",
        "highlight_fg": "#fff3bf",
        "highlight_bg": "rgba(255, 212, 59, 0.22)",
        "emoji_btn_bg": "#383838",
        "cropper_canvas_bg": "#181818",
        "slider_groove": "#424242",
    },
    "light": {
        "name": "light",
        "window_bg": "#fafafa",
        "window_border": "#cccccc",
        "titlebar_bg": "#ebebeb",
        "titlebar_border": "#d6d6d6",
        "title_fg": "#1e1e1e",
        "subtitle_fg": "#686868",
        "win_btn_bg": "#dcdcdc",
        "win_btn_hover": "#cccccc",
        "win_btn_icon": "#2e2e2e",
        "sidebar_bg": "#f2f2f2",
        "sidebar_border": "#dcdcdc",
        "sidebar_item_border": "#e6e6e6",
        "sidebar_item_hover": "#e5e5e5",
        "sidebar_item_selected": "#3584e4",
        "sidebar_btn_hover": "#e2e2e2",
        "icon_fg": "#3d3d3d",
        "muted_icon_fg": "#77767b",
        "input_bg": "#ffffff",
        "input_fg": "#1e1e1e",
        "input_border": "#cccccc",
        "input_focus_border": "#3584e4",
        "tab_active_bg": "#3584e4",
        "tab_active_fg": "#ffffff",
        "tab_inactive_bg": "#e3e3e3",
        "tab_inactive_fg": "#555555",
        "tab_inactive_hover_bg": "#d6d6d6",
        "tab_inactive_hover_fg": "#1e1e1e",
        "chat_header_bg": "#f5f5f5",
        "chat_header_border": "#dcdcdc",
        "search_bar_bg": "#efefef",
        "input_bar_bg": "#f5f5f5",
        "input_bar_border": "#dcdcdc",
        "text_primary": "#1e1e1e",
        "text_secondary": "#686868",
        "text_preview": "#5e5e5e",
        "selected_sub_fg": "#dceafe",
        "selected_preview_fg": "#e6f0fd",
        "bubble_mine_bg": "#3584e4",
        "bubble_mine_fg": "#ffffff",
        "bubble_mine_sender": "#ffffff",
        "bubble_mine_ts": "#dceafe",
        "bubble_other_bg": "#e9e9ec",
        "bubble_other_fg": "#1e1e1e",
        "bubble_other_sender": "#1c71d8",
        "bubble_other_sender_hover": "#1a5fb4",
        "bubble_other_ts": "#6e6e6e",
        "file_btn_mine_bg": "rgba(255, 255, 255, 0.20)",
        "file_btn_mine_hover": "rgba(255, 255, 255, 0.32)",
        "file_btn_mine_fg": "#ffffff",
        "file_btn_mine_border": "rgba(255, 255, 255, 0.35)",
        "file_btn_other_bg": "rgba(0, 0, 0, 0.05)",
        "file_btn_other_hover": "rgba(0, 0, 0, 0.10)",
        "file_btn_other_fg": "#1e1e1e",
        "file_btn_other_border": "rgba(0, 0, 0, 0.12)",
        "system_card_bg": "#ededf0",
        "system_card_title": "#1e1e1e",
        "system_card_sub": "#555555",
        "event_pill_bg": "#eaeaea",
        "event_pill_fg": "#5e5e5e",
        "menu_bg": "#ffffff",
        "menu_fg": "#1e1e1e",
        "menu_border": "#cccccc",
        "menu_sep": "#e4e4e4",
        "scrollbar_handle": "#c4c4c4",
        "scrollbar_hover": "#a6a6a6",
        "dialog_bg": "#f6f6f6",
        "dialog_scroll_bg": "#ececec",
        "dialog_scroll_border": "#d4d4d4",
        "dialog_row_bg": "#ffffff",
        "dialog_row_hover": "#e8f0fa",
        "dialog_btn_bg": "#e6e6e6",
        "dialog_btn_hover": "#dadada",
        "dialog_btn_border": "#cccccc",
        "danger_btn_bg": "#fdebec",
        "danger_btn_border": "#e09b9f",
        "danger_btn_fg": "#a51d24",
        "danger_btn_hover": "#fad5d7",
        "link_fg": "#1c71d8",
        "check_unselected_bg": "#9a9996",
        "check_unselected_fg": "#ffffff",
        "online_badge_fg": "#1b7f46",
        "online_badge_bg": "rgba(46, 194, 126, 0.16)",
        "highlight_fg": "#5c3c00",
        "highlight_bg": "rgba(245, 194, 17, 0.35)",
        "emoji_btn_bg": "#ececec",
        "cropper_canvas_bg": "#e4e4e4",
        "slider_groove": "#d0d0d0",
    },
}


def get_theme(theme_name: str | None) -> dict[str, str]:
    if theme_name in THEMES:
        return THEMES[theme_name]
    return THEMES["dark"]


def build_dialog_stylesheet(theme: dict[str, str]) -> str:
    return f"""
        QDialog {{
            background-color: {theme['dialog_bg']};
            color: {theme['text_primary']};
        }}
        QLabel {{
            color: {theme['text_primary']};
            background: transparent;
            border: none;
        }}
        QLineEdit {{
            background-color: {theme['input_bg']};
            color: {theme['input_fg']};
            border: 1px solid {theme['input_border']};
            border-radius: 8px;
            padding: 8px 12px;
            font-size: 13px;
        }}
        QLineEdit:focus {{
            border: 1px solid {theme['input_focus_border']};
        }}
        QPushButton {{
            background-color: {theme['dialog_btn_bg']};
            color: {theme['text_primary']};
            border: 1px solid {theme['dialog_btn_border']};
            border-radius: 7px;
            padding: 7px 14px;
            font-size: 12px;
        }}
        QPushButton:hover {{
            background-color: {theme['dialog_btn_hover']};
        }}
        QPushButton#PrimaryBtn {{
            background-color: #3584e4;
            color: #ffffff;
            border: none;
            font-weight: bold;
        }}
        QPushButton#PrimaryBtn:hover {{
            background-color: #256bb8;
        }}
        QPushButton#DangerBtn {{
            background-color: {theme['danger_btn_bg']};
            border: 1px solid {theme['danger_btn_border']};
            color: {theme['danger_btn_fg']};
        }}
        QPushButton#DangerBtn:hover {{
            background-color: {theme['danger_btn_hover']};
        }}
        QScrollArea {{
            background-color: {theme['dialog_scroll_bg']};
            border: 1px solid {theme['dialog_scroll_border']};
            border-radius: 8px;
        }}
        QCheckBox {{
            background: transparent;
            border: none;
        }}
    """