"""Colours and the application stylesheet."""
from pathlib import Path

ICONS = Path(__file__).resolve().parent / "icons"

BG, PANEL, RAISED, LINE = "#15171c", "#1c1f26", "#272b34", "#343944"
TEXT, MUTED, FAINT = "#eceef2", "#a0a7b4", "#6d7482"
ACCENT, ACCENT_DARK = "#ff8552", "#4a2c20"
GOOD, BAD = "#6fcf97", "#ff7b7b"

STYLE = f"""
* {{ font-family: 'Inter', 'Ubuntu Sans', 'Ubuntu', 'Noto Sans', sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page, QScrollArea, QWidget#scroll {{ background: {BG}; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-size: 16px; font-weight: 700; }}
QLabel#heading {{ font-size: 15px; font-weight: 600; }}
QLabel#start {{ font-size: 22px; font-weight: 600; }}
QProgressBar {{ background: {LINE}; border: 0; border-radius: 2px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
QProgressBar#battery::chunk {{ background: {GOOD}; }}
QProgressBar#low::chunk {{ background: {BAD}; }}
QPushButton#level {{ min-width: 26px; max-width: 26px; padding: 5px 4px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#bad {{ color: {BAD}; }}
QLabel#count {{ font-size: 22px; font-weight: 600; }}
QLabel#section {{ color: {MUTED}; font-weight: 600; padding-top: 6px; }}
QFrame#banner {{ background: {ACCENT_DARK}; border: 1px solid {ACCENT}; border-radius: 10px; }}
QLabel#value {{ color: {ACCENT}; font-weight: 600; }}
QLabel#status {{ color: {MUTED}; padding: 0 2px; }}
QLabel#status[kind="good"] {{ color: {GOOD}; }}
QLabel#status[kind="bad"] {{ color: {BAD}; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {FAINT}; background: #2e333e; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:disabled {{ color: {FAINT}; background: {PANEL}; }}
QPushButton:checked {{ background: {ACCENT_DARK}; border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: #1b110c; font-weight: 600; }}
QPushButton#primary:hover {{ background: #ff9a6f; }}
QPushButton#primary:disabled {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; color: {FAINT}; }}
QPushButton#tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent; border-radius: 0; color: {MUTED}; padding: 9px 12px; }}
QPushButton#tab:hover {{ color: {TEXT}; }}
QPushButton#tab:focus {{ color: {TEXT}; }}
QPushButton#tab:checked {{ color: {TEXT}; border-bottom-color: {ACCENT}; font-weight: 600; }}
QPushButton#round {{ border-radius: 14px; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; padding: 0; font-size: 17px; }}
QPushButton#go {{ background: transparent; border: 0; color: {ACCENT}; font-size: 22px; padding: 0 6px 3px 6px; }}
QPushButton#go:hover, QPushButton#go:focus {{ color: {TEXT}; }}
QPushButton#more {{ background: transparent; border: 0; color: {MUTED}; font-size: 17px; padding: 2px 6px; }}
QPushButton#more:hover, QPushButton#more:focus {{ color: {TEXT}; }}
QFrame#panel[click="true"]:hover {{ border-color: {FAINT}; background: #20242c; }}
QPushButton#action {{ padding: 5px 9px; }}
QPushButton#swatch {{ min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; padding: 0; border-radius: 13px; }}
QLineEdit, QComboBox, QSpinBox, QTextEdit {{ background: {BG}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px; min-height: 18px; selection-background-color: {ACCENT}; selection-color: #1b110c; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QAbstractSpinBox QLineEdit {{ background: transparent; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: 0; }}
QAbstractSpinBox QLineEdit, QTableWidget QLineEdit {{ border: 0; padding: 0 7px; min-height: 0; border-radius: 0; }}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox::down-arrow {{ image: url("{(ICONS / 'down.svg').as_posix()}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {LINE}; selection-background-color: {ACCENT_DARK}; selection-color: {TEXT}; outline: 0; }}
QCheckBox {{ background: transparent; spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {FAINT}; border-radius: 4px; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{(ICONS / 'check.svg').as_posix()}"); }}
QCheckBox::indicator:disabled {{ background: {PANEL}; border-color: {LINE}; }}
QCheckBox:disabled, QLabel:disabled {{ color: {FAINT}; }}
QCheckBox:focus {{ color: {ACCENT}; }}
QSlider {{ background: transparent; min-height: 22px; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::sub-page:horizontal:disabled {{ background: {FAINT}; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {TEXT}; }}
QSlider::handle:horizontal:focus {{ background: {ACCENT}; }}
QSlider::handle:horizontal:disabled {{ background: {FAINT}; }}
QListWidget, QTableWidget {{ background: {BG}; border: 1px solid {LINE}; border-radius: 6px; outline: 0; gridline-color: {RAISED}; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 4px; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background: {ACCENT_DARK}; color: {TEXT}; }}
QTableWidget::item {{ padding: 0 8px; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: 0; padding: 5px 8px; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 9px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: transparent; }}
QMenu {{ background: {RAISED}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_DARK}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
"""
