"""Lay out a topologically ordered Git log in lanes, one row per commit."""
from PyQt6 import QtCore, QtGui, QtWidgets

from design.colors import workbench_accent

ROLE = QtCore.Qt.ItemDataRole.UserRole
GRAPH = ROLE + 1


def commit_rows(lines):
    # A lane tracks a parent still to be drawn. A merge forks the current
    # lane, and paths meet again when they point at the same ancestor.
    lanes = []
    for line in lines:
        fields = line.split("\t", 4)
        if len(fields) != 5:
            continue
        revision, parents, refs, author, subject = fields
        parents = parents.split()
        before = list(lanes)
        if revision not in lanes:
            lanes.append(revision)
        column = lanes.index(revision)
        lanes.pop(column)
        for parent in reversed(parents):
            if parent not in lanes:
                lanes.insert(column, parent)
        links = [(i, lanes.index(sha)) for i, sha in enumerate(before) if sha != revision]
        outgoing = [lanes.index(sha) for sha in parents]
        head = refs.startswith("HEAD")
        ref = refs.split(", ", 1)[0].removeprefix("HEAD -> ")
        graph = (column, revision in before, links, outgoing, head, ref)
        yield revision, subject, refs, author, graph


class CommitDelegate(QtWidgets.QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), option.fontMetrics.height() + 13))
        return size

    def paint(self, painter, option, index):
        child = index.parent().isValid()
        graph = (index.parent() if child else index).data(GRAPH)
        if not graph:
            return super().paint(painter, option, index)
        column, incoming, links, outgoing, head, ref = graph
        opt = QtWidgets.QStyleOptionViewItem(option)
        if child:
            opt.rect.adjust(-opt.widget.indentation(), 0, 0, 0)
        self.initStyleOption(opt, index)
        title = opt.text
        opt.text = ""
        if not child:
            opt.widget.style().drawControl(QtWidgets.QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        rect = opt.rect
        step = max(10, opt.fontMetrics.height() * .68)
        limit = max(1, min(5, int(rect.width() * .27 / step)))
        last = min(limit, max([column, *outgoing, *(max(pair) for pair in links)]))
        palette = (workbench_accent(), "#77AB97", "#A692CF", "#CA9D59", "#749FC8")

        def x(lane):
            return rect.x() + step * (min(lane, limit) + .6)

        def color(lane):
            return QtGui.QColor(palette[lane % len(palette)])

        top, mid, bottom = rect.top(), rect.center().y(), rect.bottom() + 1
        if child:
            # File rows occupy the space between this commit and its parents.
            # Carry each outgoing lane through them before drawing the file.
            lanes = set(outgoing) | {end for _, end in links}
            file_opt = QtWidgets.QStyleOptionViewItem(option)
            file_opt.rect.setLeft(round(x(max(lanes, default=0)) + step))
            super().paint(painter, file_opt, index)
            painter.save()
            painter.setClipRect(rect)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for lane in lanes:
                painter.setPen(QtGui.QPen(color(lane), 1.5))
                painter.drawLine(QtCore.QPointF(x(lane), top), QtCore.QPointF(x(lane), bottom))
            painter.restore()
            return
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        for start, end in links:
            path = QtGui.QPainterPath(QtCore.QPointF(x(start), top))
            path.cubicTo(x(start), mid, x(end), mid, x(end), bottom)
            painter.setPen(QtGui.QPen(color(start), 1.5))
            painter.drawPath(path)
        center = QtCore.QPointF(x(column), mid)
        painter.setPen(QtGui.QPen(color(column), 1.5))
        if incoming:
            painter.drawLine(QtCore.QPointF(x(column), top), center)
        for end in outgoing:
            path = QtGui.QPainterPath(center)
            path.cubicTo(x(column), bottom - 5, x(end), mid + 2, x(end), bottom)
            painter.setPen(QtGui.QPen(color(end), 1.5))
            painter.drawPath(path)
        painter.setPen(QtGui.QPen(color(column), 1.5))
        painter.setBrush(color(column) if head or len(outgoing) > 1 else opt.palette.base())
        radius = step * (.33 if head else .26)
        painter.drawEllipse(center, radius, radius)

        text_rect = rect.adjusted(round(x(last) - rect.x() + step), 0, -6, 0)
        flags = QtCore.Qt.AlignmentFlag
        if text_rect.width() > 172:
            short = ref if ref and len(ref) <= 14 else index.data(ROLE)[:7]
            font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
            font.setPixelSize(max(10, round(opt.fontMetrics.height() * .66)))
            painter.setFont(font)
            muted = color(column) if ref else opt.palette.text().color()
            if not ref:
                muted.setAlpha(175)
            painter.setPen(muted)
            painter.drawText(text_rect, flags.AlignRight | flags.AlignVCenter, short)
            text_rect.adjust(0, 0, -QtGui.QFontMetrics(font).horizontalAdvance(short) - 9, 0)
        opt.font.setBold(head)
        painter.setFont(opt.font)
        painter.setPen(opt.palette.text().color())
        label = QtGui.QFontMetrics(opt.font).elidedText(title, QtCore.Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, flags.AlignLeft | flags.AlignVCenter, label)
        painter.restore()
