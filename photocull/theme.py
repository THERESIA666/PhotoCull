"""Refined darkroom stylesheet for PhotoCull (Lightroom / Capture One inspired)."""

DARKROOM_QSS = """
QMainWindow, QDialog {
    background-color: #16171a;
    color: #e4e6eb;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #e4e6eb;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
}

/* Panels & Splitters */
QSplitter::handle {
    background-color: #23252b;
}
QSplitter::handle:horizontal {
    width: 2px;
}
QSplitter::handle:vertical {
    height: 2px;
}
QSplitter::handle:hover {
    background-color: #4f8cff;
}

QFrame#SidebarPanel {
    background-color: #1c1e22;
    border: none;
}

QFrame#TopToolbar {
    background-color: #1b1d21;
    border-bottom: 1px solid #2a2d35;
}

QFrame#SectionCard {
    background-color: #22252b;
    border: 1px solid #2d313a;
    border-radius: 8px;
}

/* Labels */
QLabel#SectionTitle {
    color: #9aa3b2;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
}

QLabel#MutedLabel {
    color: #8b93a1;
    font-size: 12px;
}

QLabel#HeroPill {
    background-color: #282c34;
    border: 1px solid #353a45;
    border-radius: 6px;
    padding: 5px 8px;
    color: #f2f4f8;
    font-weight: 600;
    font-size: 12px;
}

/* Buttons */
QPushButton {
    background-color: #282c34;
    color: #e4e6eb;
    border: 1px solid #363b47;
    border-radius: 6px;
    padding: 5px 11px;
    font-size: 12px;
}
QPushButton:hover {
    background-color: #323743;
    border-color: #4a5162;
}
QPushButton:pressed {
    background-color: #20232a;
}
QPushButton:disabled {
    color: #5c6370;
    background-color: #1f2127;
    border-color: #282b32;
}

QPushButton#PrimaryButton {
    background-color: #3b7cff;
    border: 1px solid #4d88ff;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover {
    background-color: #4e89ff;
}

QPushButton#CopyModeBtn {
    background-color: #1d4d3e;
    border: 1px solid #2b7a62;
    color: #7df5c7;
    font-weight: 700;
}
QPushButton#CopyModeBtn:hover {
    background-color: #24614e;
}

QPushButton#MoveModeBtn {
    background-color: #593318;
    border: 1px solid #9c5927;
    color: #ffbe76;
    font-weight: 700;
}
QPushButton#MoveModeBtn:hover {
    background-color: #6e3f1e;
}

QPushButton#ToggleChip {
    background-color: #24272f;
    border: 1px solid #343945;
    border-radius: 5px;
    padding: 4px 6px;
    min-width: 0px;
    color: #b4bcc9;
    font-size: 12px;
}
QPushButton#ToggleChip:hover {
    background-color: #2f3440;
    color: #eef1f6;
}
QPushButton#ToggleChip:checked {
    background-color: #274472;
    border: 1px solid #4c82d6;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#StarButton {
    background-color: #252830;
    border: 1px solid #343945;
    border-radius: 5px;
    padding: 4px 2px;
    min-width: 0px;
    font-size: 14px;
    color: #6c7382;
}
QPushButton#StarButton:hover {
    border-color: #f5b942;
    color: #f5b942;
}
QPushButton#StarButton[active="true"] {
    background-color: #3b321c;
    border-color: #f5b942;
    color: #ffc94d;
}

QPushButton#FavButton {
    background-color: #252830;
    border: 1px solid #343945;
    border-radius: 5px;
    padding: 4px 10px;
    font-size: 13px;
    color: #9aa3b2;
}
QPushButton#FavButton:hover {
    border-color: #ff5c7a;
    color: #ff7a92;
}
QPushButton#FavButton[active="true"] {
    background-color: #4a1e2a;
    border-color: #ff5c7a;
    color: #ff6b86;
    font-weight: 700;
}

QPushButton#SlotButton {
    background-color: #252831;
    border: 1px solid #353a47;
    border-radius: 6px;
    padding: 7px 10px;
    text-align: left;
    color: #e4e6eb;
}
QPushButton#SlotButton:hover {
    background-color: #2e3340;
    border-color: #4f8cff;
}

/* Inputs, Combos, Lists, Tables */
QLineEdit, QComboBox, QSpinBox {
    background-color: #16181c;
    border: 1px solid #333844;
    border-radius: 5px;
    padding: 5px 8px;
    color: #e4e6eb;
    selection-background-color: #3b7cff;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #4f8cff;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #22252c;
    border: 1px solid #3a404e;
    selection-background-color: #3b7cff;
    color: #e4e6eb;
}

QListWidget, QTableWidget {
    background-color: #181a1f;
    border: 1px solid #2c303a;
    border-radius: 6px;
    alternate-background-color: #1d2026;
    gridline-color: #292d36;
    outline: none;
}
QListWidget::item {
    padding: 5px 6px;
    border-radius: 4px;
}
QListWidget::item:selected {
    background-color: #294575;
    color: #ffffff;
}
QListWidget::item:hover:!selected {
    background-color: #232730;
}

QHeaderView::section {
    background-color: #22252c;
    color: #9aa3b2;
    border: none;
    border-bottom: 1px solid #313642;
    border-right: 1px solid #2b2f39;
    padding: 6px 8px;
    font-weight: 600;
    font-size: 12px;
}

/* Tabs */
QTabWidget::pane {
    border: 1px solid #2d313a;
    border-radius: 6px;
    background-color: #1b1d22;
}
QTabBar::tab {
    background-color: #22252c;
    color: #9aa3b2;
    border: 1px solid #2d313a;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 15px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background-color: #2c3240;
    color: #ffffff;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background-color: #282c35;
}

/* Checkboxes */
QCheckBox {
    spacing: 7px;
    color: #dce0e8;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #484f60;
    background-color: #16181c;
}
QCheckBox::indicator:checked {
    background-color: #3b7cff;
    border-color: #4f8cff;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #17191d;
    width: 9px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #353a46;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #4d5566;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0;
    width: 0;
}
QScrollBar:horizontal {
    background: #17191d;
    height: 9px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: #353a46;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #4d5566;
}

/* Status Bar */
QStatusBar {
    background-color: #141619;
    border-top: 1px solid #262930;
    color: #9aa3b2;
    font-size: 12px;
}
"""
