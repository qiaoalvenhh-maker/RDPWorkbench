"""界面主题：黑夜 / 白天 / 按时间自动切换的样式与调色板。"""

from __future__ import annotations

from datetime import datetime

from PyQt6.QtGui import QColor, QPalette

from config_store import resource_path

AUTO_LIGHT_START_HOUR = 6
AUTO_LIGHT_END_HOUR = 18  # [6:00, 18:00) 白天，其余时间黑夜

DARK_TOKENS = {
    "bg": "#0B1220",
    "sidebar_bg": "#0D1626",
    "topbar_bg": "#0E1829",
    "footer_bg": "#0C1524",
    "surface": "#16253B",
    "surface_alt": "#101C2F",
    "surface_hover": "#1D3049",
    "surface_press": "#132238",
    "surface_selected": "#16304A",
    "card_bg": "#122036",
    "menu_bg": "#142238",
    "menu_hover": "#1F3550",
    "border": "#24364F",
    "border_soft": "#1B2A40",
    "border_strong": "#34506F",
    "text": "#E6EDF7",
    "text_strong": "#F8FAFC",
    "text_soft": "#DCE7F5",
    "text_muted": "#8FA3BC",
    "text_dim": "#6F86A3",
    "placeholder": "#5C728E",
    "disabled": "#5A6E88",
    "group_name": "#D6E2F0",
    "conn_name": "#E8F0FA",
    "conn_host": "#7F95B0",
    "icon": "#C7D5E6",
    "accent": "#2DD4BF",
    "accent_hover": "#5EEAD4",
    "accent_pressed": "#14B8A6",
    "accent_text": "#052E2B",
    "accent_soft": "#173B47",
    "accent_border": "#2C7C86",
    "scroll": "#2A3B55",
    "scroll_hover": "#3C5373",
    "rdp_scroll_track": "#1E2A3C",
    "rdp_scroll": "#6E93BE",
    "rdp_scroll_hover": "#93B8E3",
    "danger_bg": "#3A1B23",
    "danger_border": "#7F2A3A",
    "danger_text": "#FCA5B5",
    "toast_bg": "#16273F",
    "toast_text": "#EAF7F6",
    "tooltip_bg": "#1A2B43",
    "tooltip_text": "#E8F0FA",
    "tooltip_border": "#34506F",
    "spinner_track": "#1F3A55",
    "overlay_bg1": "#0D1A2D",
    "overlay_bg2": "#0B1424",
    "overlay_bg3": "#0A1220",
    "overlay_icon_bg": "#12263C",
    "overlay_icon_border": "#23425F",
    "overlay_icon": "#7DD3FC",
    "overlay_dot": "#2B4563",
    "empty_icon_bg": "#102235",
    "empty_icon_border": "#21405A",
    "empty_icon": "#5EEAD4",
    "badge_bg": "#3B2F14",
    "badge_border": "#6B531C",
    "badge_text": "#FDE68A",
    "close_icon": "tab_close.png",
    "close_hover_icon": "tab_close_hover.png",
    "chevron_icon": "chevron_down.png",
    "check_icon": "check.png",
}

LIGHT_TOKENS = {
    "bg": "#EEF3F9",
    "sidebar_bg": "#F8FAFD",
    "topbar_bg": "#FFFFFF",
    "footer_bg": "#F4F7FB",
    "surface": "#FFFFFF",
    "surface_alt": "#F7F9FC",
    "surface_hover": "#EAF2FB",
    "surface_press": "#DDE9F7",
    "surface_selected": "#DDF4F1",
    "card_bg": "#FFFFFF",
    "menu_bg": "#FFFFFF",
    "menu_hover": "#E4F2F4",
    "border": "#CBD8E6",
    "border_soft": "#E1E8F0",
    "border_strong": "#9DB3CC",
    "text": "#1E293B",
    "text_strong": "#0F172A",
    "text_soft": "#334155",
    "text_muted": "#5B6B82",
    "text_dim": "#6B7C93",
    "placeholder": "#94A3B8",
    "disabled": "#A3B1C2",
    "group_name": "#243247",
    "conn_name": "#1E293B",
    "conn_host": "#64748B",
    "icon": "#334155",
    "accent": "#0D9488",
    "accent_hover": "#0F766E",
    "accent_pressed": "#115E59",
    "accent_text": "#FFFFFF",
    "accent_soft": "#CCFBF1",
    "accent_border": "#5EEAD4",
    "scroll": "#B8C7D9",
    "scroll_hover": "#94A9C0",
    "rdp_scroll_track": "#DCE6F2",
    "rdp_scroll": "#7F9AB8",
    "rdp_scroll_hover": "#5E7E9F",
    "danger_bg": "#FEE2E2",
    "danger_border": "#FCA5A5",
    "danger_text": "#B91C1C",
    "toast_bg": "#FFFFFF",
    "toast_text": "#1E293B",
    "tooltip_bg": "#1E293B",
    "tooltip_text": "#F8FAFC",
    "tooltip_border": "#334155",
    "spinner_track": "#C7D9EA",
    "overlay_bg1": "#F8FBFF",
    "overlay_bg2": "#EEF5FC",
    "overlay_bg3": "#E6F0FA",
    "overlay_icon_bg": "#FFFFFF",
    "overlay_icon_border": "#B9D5E8",
    "overlay_icon": "#0D9488",
    "overlay_dot": "#B6CBDF",
    "empty_icon_bg": "#FFFFFF",
    "empty_icon_border": "#BFD8E8",
    "empty_icon": "#0D9488",
    "badge_bg": "#FEF3C7",
    "badge_border": "#FCD34D",
    "badge_text": "#92400E",
    "close_icon": "tab_close_light.png",
    "close_hover_icon": "tab_close_hover_light.png",
    "chevron_icon": "chevron_down_light.png",
    "check_icon": "check.png",
}

_current_theme = "dark"


def resolve_theme(mode: str, when: datetime | None = None) -> str:
    """把 auto / light / dark 解析为实际使用的 light 或 dark。"""
    if mode == "light":
        return "light"
    if mode == "dark":
        return "dark"
    hour = (when or datetime.now()).hour
    return "light" if AUTO_LIGHT_START_HOUR <= hour < AUTO_LIGHT_END_HOUR else "dark"


def set_current_theme(theme: str) -> str:
    global _current_theme
    _current_theme = "light" if theme == "light" else "dark"
    return _current_theme


def current_theme() -> str:
    return _current_theme


def is_light_theme() -> bool:
    return _current_theme == "light"


def is_dark_theme() -> bool:
    return _current_theme != "light"


def theme_tokens(theme: str | None = None) -> dict:
    name = theme or _current_theme
    return LIGHT_TOKENS if name == "light" else DARK_TOKENS


def theme_color(key: str, theme: str | None = None) -> str:
    tokens = theme_tokens(theme)
    return tokens.get(key, tokens["text"])


def build_palette(theme: str | None = None) -> QPalette:
    t = theme_tokens(theme)
    pal = QPalette()
    colors = {
        QPalette.ColorRole.Window: t["bg"],
        QPalette.ColorRole.WindowText: t["text"],
        QPalette.ColorRole.Base: t["surface_alt"],
        QPalette.ColorRole.AlternateBase: t["surface"],
        QPalette.ColorRole.ToolTipBase: t["tooltip_bg"],
        QPalette.ColorRole.ToolTipText: t["tooltip_text"],
        QPalette.ColorRole.Text: t["text"],
        QPalette.ColorRole.Button: t["surface"],
        QPalette.ColorRole.ButtonText: t["text_soft"],
        QPalette.ColorRole.BrightText: t["text_strong"],
        QPalette.ColorRole.Highlight: t["accent"],
        QPalette.ColorRole.HighlightedText: t["accent_text"],
        QPalette.ColorRole.Link: t["accent"],
        QPalette.ColorRole.PlaceholderText: t["placeholder"],
    }
    for role, value in colors.items():
        pal.setColor(role, QColor(value))
    for role in (
        QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.WindowText,
    ):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["disabled"]))
    return pal


def build_stylesheet(theme: str | None = None) -> str:
    t = theme_tokens(theme)
    assets = resource_path("assets").as_posix()
    close_icon = f"{assets}/{t['close_icon']}"
    close_hover_icon = f"{assets}/{t['close_hover_icon']}"
    check_icon = f"{assets}/{t['check_icon']}"
    chevron_icon = f"{assets}/{t['chevron_icon']}"
    accent = t["accent"]
    accent_hover = t["accent_hover"]
    return f"""
* {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    outline: none;
}}
QWidget {{
    color: {t['text']};
    font-size: 13px;
}}
QMainWindow, QWidget#Root {{
    background-color: {t['bg']};
}}
QWidget#Sidebar {{
    background-color: {t['sidebar_bg']};
    border-right: 1px solid {t['border_soft']};
}}
QLabel#BrandTitle {{
    font-size: 18px;
    font-weight: bold;
    color: {t['text_strong']};
}}
QLabel#BrandSubtitle {{
    font-size: 11px;
    color: {t['text_dim']};
}}
QLabel#SectionTitle {{
    font-size: 12px;
    font-weight: bold;
    color: {t['text_dim']};
}}
QLabel#GroupName {{
    font-size: 14px;
    font-weight: bold;
    color: {t['group_name']};
}}
QLabel#GroupCount {{
    font-size: 11px;
    color: {t['text_muted']};
    background-color: {t['surface_alt']};
    border: 1px solid {t['border_soft']};
    border-radius: 9px;
    padding: 1px 8px;
}}
QFrame#GroupHeader {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}}
QFrame#GroupHeader:hover {{
    background-color: {t['surface_hover']};
}}
QFrame#GroupHeader[selected="true"] {{
    background-color: {t['surface_selected']};
    border: 1px solid {t['accent_border']};
    border-left: 3px solid {accent};
}}
QFrame#GroupHeader[dragOver="true"] {{
    background-color: {t['accent_soft']};
    border: 1px solid {accent};
}}
QFrame#GroupHeader[groupDrop="before"] {{
    border-top: 2px solid {accent};
}}
QFrame#GroupHeader[groupDrop="after"] {{
    border-bottom: 2px solid {accent};
}}
QFrame#ConnectionItem {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
}}
QFrame#ConnectionItem:hover {{
    background-color: {t['surface_hover']};
    border: 1px solid {t['border_soft']};
}}
QFrame#ConnectionItem[selected="true"] {{
    background-color: {t['surface_selected']};
    border: 1px solid {t['accent_border']};
    border-left: 3px solid {accent};
}}
QLabel#ConnName {{
    font-size: 12px;
    font-weight: bold;
    color: {t['conn_name']};
}}
QLabel#ConnHost {{
    font-size: 11px;
    color: {t['conn_host']};
}}
QLabel#EmptyGroupHint {{
    font-size: 11px;
    color: {t['text_dim']};
    padding: 6px 0 6px 6px;
}}
QPushButton#SubgroupAddButton {{
    min-height: 26px;
    padding: 0 10px;
    border: 1px dashed transparent;
    border-radius: 7px;
    background-color: transparent;
    color: {t['text_dim']};
    font-size: 11px;
    font-weight: normal;
    text-align: left;
}}
QPushButton#SubgroupAddButton:hover {{
    background-color: {t['surface_hover']};
    border: 1px dashed {t['border']};
    color: {t['accent']};
}}
QLineEdit, QSpinBox, QComboBox {{
    background-color: {t['surface_alt']};
    border: 1px solid {t['border']};
    border-radius: 9px;
    padding: 0 10px;
    min-height: 34px;
    color: {t['text_strong']};
    selection-background-color: {t['accent']};
    selection-color: {t['accent_text']};
}}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{
    border-color: {t['border_strong']};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border-color: {accent};
    background-color: {t['card_bg']};
}}
QLineEdit:read-only {{
    color: {t['text']};
}}
QLineEdit::placeholder {{
    color: {t['placeholder']};
}}
QLineEdit#SearchEdit {{
    border-radius: 10px;
    padding-left: 8px;
    background-color: {t['surface_alt']};
}}
QLineEdit#HotkeyEdit {{
    font-weight: bold;
    color: {t['text_strong']};
    background-color: {t['surface_alt']};
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox::down-arrow {{
    image: url({chevron_icon});
    width: 12px;
    height: 12px;
}}
QComboBox QAbstractItemView {{
    background-color: {t['menu_bg']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {t['menu_hover']};
    selection-color: {t['text_strong']};
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 18px;
    border: none;
    background: transparent;
}}
QPushButton {{
    min-height: 34px;
    padding: 0 14px;
    border-radius: 9px;
    border: 1px solid {t['border']};
    background-color: {t['surface']};
    color: {t['text_soft']};
    font-weight: normal;
}}
QPushButton:hover {{
    background-color: {t['surface_hover']};
    border-color: {t['border_strong']};
}}
QPushButton:pressed {{
    background-color: {t['surface_press']};
}}
QPushButton:focus {{
    border-color: {accent};
}}
QPushButton:disabled {{
    color: {t['disabled']};
    background-color: {t['surface_alt']};
    border-color: {t['border_soft']};
}}
QPushButton#PrimaryButton {{
    background-color: {accent};
    border: 1px solid {accent};
    color: {t['accent_text']};
    font-weight: bold;
}}
QPushButton#PrimaryButton:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton#PrimaryButton:pressed {{
    background-color: {t['accent_pressed']};
}}
QPushButton#PrimaryButton:disabled {{
    background-color: {t['accent_soft']};
    border-color: {t['accent_soft']};
    color: {t['disabled']};
}}
QPushButton#SecondaryButton {{
    background-color: {t['surface']};
}}
QPushButton#GhostButton {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t['text_muted']};
}}
QPushButton#GhostButton:hover {{
    background-color: {t['surface_hover']};
    color: {t['text_strong']};
}}
QPushButton#DangerButton {{
    background-color: {t['danger_bg']};
    border: 1px solid {t['danger_border']};
    color: {t['danger_text']};
}}
QPushButton#DangerButton:hover {{
    border-color: {t['danger_text']};
}}
QToolButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 5px;
}}
QToolButton:hover {{
    background-color: {t['surface_hover']};
}}
QToolButton:pressed {{
    background-color: {t['surface_press']};
}}
QToolButton:disabled {{
    background-color: transparent;
}}
QWidget#TopBar {{
    background-color: {t['topbar_bg']};
    border-bottom: 1px solid {t['border_soft']};
}}
QFrame#TopSeparator {{
    background-color: {t['border']};
}}
QFrame#SidebarDivider {{
    background-color: {t['border_soft']};
}}
QWidget#TabPanel {{
    background-color: {t['sidebar_bg']};
    border-right: 1px solid {t['border_soft']};
}}
QFrame#TabRow {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
}}
QFrame#TabRow:hover {{
    background-color: {t['surface_hover']};
    border: 1px solid {t['border_soft']};
}}
QFrame#TabRow[selected="true"] {{
    background-color: {t['surface_selected']};
    border: 1px solid {t['accent_border']};
    border-left: 3px solid {accent};
}}
QLabel#TabRowName {{
    font-size: 13px;
    font-weight: bold;
}}
QToolButton#TabCloseButton {{
    padding: 3px;
    border-radius: 6px;
}}
QToolButton#TabCloseButton:hover {{
    background-color: {t['surface_press']};
}}
QWidget#FooterBar {{
    background-color: {t['footer_bg']};
    border-top: 1px solid {t['border_soft']};
}}
QLabel#FooterText {{
    font-size: 11px;
    color: {t['text_dim']};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {t['scroll']};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t['scroll_hover']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t['scroll']};
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {t['scroll_hover']};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}
QScrollArea#RdpScroll QScrollBar:vertical {{
    background: {t['rdp_scroll_track']};
    width: 16px;
    margin: 0px;
    border-radius: 8px;
}}
QScrollArea#RdpScroll QScrollBar::handle:vertical {{
    background: {t['rdp_scroll']};
    border-radius: 6px;
    min-height: 48px;
    margin: 2px;
}}
QScrollArea#RdpScroll QScrollBar::handle:vertical:hover {{
    background: {t['rdp_scroll_hover']};
}}
QScrollArea#RdpScroll QScrollBar:horizontal {{
    background: {t['rdp_scroll_track']};
    height: 16px;
    margin: 0px;
    border-radius: 8px;
}}
QScrollArea#RdpScroll QScrollBar::handle:horizontal {{
    background: {t['rdp_scroll']};
    border-radius: 6px;
    min-width: 48px;
    margin: 2px;
}}
QScrollArea#RdpScroll QScrollBar::handle:horizontal:hover {{
    background: {t['rdp_scroll_hover']};
}}
QPushButton#FloatingCaptureButton, QPushButton#FloatingExitButton {{
    background-color: rgba(13, 22, 38, 165);
    border: 1px solid rgba(45, 212, 191, 150);
    border-radius: 17px;
    color: rgba(230, 237, 247, 235);
    padding: 0 12px;
    font-size: 12px;
}}
QPushButton#FloatingCaptureButton:hover, QPushButton#FloatingExitButton:hover {{
    background-color: rgba(22, 48, 74, 215);
    border-color: rgba(45, 212, 191, 230);
    color: #F8FAFC;
}}
QPushButton#FloatingCaptureButton:pressed, QPushButton#FloatingExitButton:pressed {{
    background-color: rgba(19, 34, 56, 235);
}}
QFrame#Toast {{
    background-color: {t['toast_bg']};
    border: 1px solid {t['accent_border']};
    border-radius: 10px;
}}
QLabel#ToastText {{
    color: {t['toast_text']};
    font-size: 13px;
}}
QDialog {{
    background-color: {t['bg']};
}}
QLabel#DialogTitle {{
    font-size: 18px;
    font-weight: bold;
    color: {t['text_strong']};
}}
QLabel#DialogSubtitle {{
    font-size: 12px;
    color: {t['text_muted']};
}}
QLabel#DialogMessage {{
    color: {t['text_soft']};
    font-size: 13px;
}}
QLabel#FieldLabel {{
    font-size: 12px;
    color: {t['text_soft']};
}}
QLabel#FormHint {{
    font-size: 11px;
    color: {t['text_dim']};
}}
QLabel#ErrorLabel {{
    font-size: 12px;
    color: {t['danger_text']};
}}
QFrame#DialogCard {{
    background-color: {t['card_bg']};
    border: 1px solid {t['border']};
    border-radius: 12px;
}}
QCheckBox {{
    spacing: 8px;
    color: {t['text_soft']};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t['border_strong']};
    background-color: {t['surface_alt']};
}}
QCheckBox::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
    image: url({check_icon});
}}
QMenu {{
    background-color: {t['menu_bg']};
    border: 1px solid {t['border']};
    border-radius: 9px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 26px 7px 12px;
    border-radius: 6px;
    color: {t['text_soft']};
}}
QMenu::item:selected {{
    background-color: {t['menu_hover']};
    color: {t['text_strong']};
}}
QMenu::item:disabled {{
    color: {t['disabled']};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t['border_soft']};
    margin: 5px 8px;
}}
QToolTip {{
    background-color: {t['tooltip_bg']};
    color: {t['tooltip_text']};
    border: 1px solid {t['tooltip_border']};
    padding: 5px 8px;
}}
QWidget#SessionOverlay {{
    background-color: {t['overlay_bg2']};
}}
QLabel#OverlayTitle {{
    font-size: 20px;
    font-weight: bold;
    color: {t['text_strong']};
}}
QLabel#OverlaySubtitle {{
    font-size: 13px;
    color: {t['text_muted']};
}}
QLabel#OverlayMeta {{
    font-size: 12px;
    color: {t['text_dim']};
}}
QLabel#OverlayBadge {{
    font-size: 11px;
    color: {t['badge_text']};
    background-color: {t['badge_bg']};
    border: 1px solid {t['badge_border']};
    border-radius: 10px;
    padding: 3px 10px;
}}
QFrame#OverlayIconCircle {{
    background-color: {t['overlay_icon_bg']};
    border: 1px solid {t['overlay_icon_border']};
    border-radius: 42px;
}}
QFrame#EmptyIconCircle {{
    background-color: {t['empty_icon_bg']};
    border: 1px solid {t['empty_icon_border']};
    border-radius: 54px;
}}
QLabel#EmptyTitle {{
    font-size: 24px;
    font-weight: bold;
    color: {t['text_strong']};
}}
QLabel#EmptySubtitle {{
    font-size: 13px;
    color: {t['text_muted']};
}}
QLabel#EmptyTip {{
    font-size: 12px;
    color: {t['text_dim']};
}}
"""
