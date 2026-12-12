from math import cos, pi, sin

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF

THEME_SCHEMES = {
    "System": Qt.ColorScheme.Unknown,
    "Light": Qt.ColorScheme.Light,
    "Dark": Qt.ColorScheme.Dark,
}


def theme_palette(*, dark):
    role = QPalette.ColorRole
    palette = QPalette(QColor("#35383e"), QColor("#2b2e34")) if dark else QPalette(QColor("#efefef"))
    for color_role, light, dark_color in (
        (role.Base, "#ffffff", "#202228"),
        (role.AlternateBase, "#f5f6f7", "#272a30"),
        (role.Highlight, "#2168a0", "#316d9e"),
        (role.Accent, "#2168a0", "#316d9e"),
        (role.HighlightedText, "#ffffff", "#ffffff"),
        (role.Link, "#15598e", "#8ac6ff"),
        (role.LinkVisited, "#6e3ba4", "#d8b8ff"),
        (role.ToolTipBase, "#fffae5", "#34373e"),
        (role.ToolTipText, "#202228", "#ffffff"),
        (role.PlaceholderText, "#61656b", "#adb3bd"),
    ):
        palette.setColor(color_role, QColor(dark_color if dark else light))
    return palette


def toolbar_icon(symbol, color):
    pixmap = QPixmap(36, 36)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))

    strokes = {
        "check": [((15.5, 3), (15.5, 7), (11.5, 7))],
        "download": [((9, 2.5), (9, 11)), ((5.5, 7.5), (9, 11), (12.5, 7.5)),
                     ((3, 12.5), (3, 15.5), (15, 15.5), (15, 12.5))],
        "add": [((9, 3), (9, 15)), ((3, 9), (15, 9))],
        "import": [((9, 4), (15, 4), (15, 14), (9, 14)),
                   ((2.5, 9), (11.5, 9)), ((8.5, 6), (11.5, 9), (8.5, 12))],
        "history": [((9, 5.5), (9, 9), (11.5, 10.5))],
        "settings": [],
        "info": [((9, 8.5), (9, 12.5))],
        "folder-override": [((4.5, 7), (4.5, 3.5), (9, 3.5), (11, 5.5), (16, 5.5),
                             (16, 14.5), (4.5, 14.5), (4.5, 13.5)),
                            ((2, 8.5), (2, 10.75), (11.75, 10.75)),
                            ((9, 8), (11.75, 10.75), (9, 13.5))],
    }
    for stroke in strokes[symbol]:
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in stroke]))
    if symbol == "check":
        painter.drawArc(QRectF(2.5, 2.5, 13, 13), 37 * 16, 303 * 16)
    elif symbol == "history":
        painter.drawEllipse(QRectF(2.5, 2.5, 13, 13))
    elif symbol == "info":
        painter.drawEllipse(QRectF(2.5, 2.5, 13, 13))
        painter.drawPoint(QPointF(9, 5.75))
    elif symbol == "settings":
        painter.drawEllipse(QRectF(4.1, 4.1, 9.8, 9.8))
        painter.drawEllipse(QRectF(7.1, 7.1, 3.8, 3.8))
        for index in range(8):
            angle = index * pi / 4
            dx, dy = cos(angle), sin(angle)
            painter.drawLine(QLineF(9 + 5 * dx, 9 + 5 * dy, 9 + 7 * dx, 9 + 7 * dy))
    painter.end()
    return QIcon(pixmap)


