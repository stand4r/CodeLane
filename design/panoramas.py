"""Vector landscapes for the two start screens, in an 800 × 248 logical canvas."""
from math import cos, sin
from random import Random

from PyQt6 import QtCore, QtGui

w, h = 800, 248
point = QtCore.QPointF
color = QtGui.QColor


def tint(hex_color, opacity):
    ink = color(hex_color)
    ink.setAlphaF(opacity)
    return ink

def gradient(top, bottom, stops):
    fill = QtGui.QLinearGradient(0, top, 0, bottom)
    for t, ink in stops:
        fill.setColorAt(t, color(ink))
    return fill

def polygon(p, ink, *points):
    p.setBrush(ink if isinstance(ink, QtGui.QGradient) else color(ink))
    p.drawPolygon(QtGui.QPolygonF([point(x, y) for x, y in points]))


def glow(p, x, y, radius, ink, opacity):
    fill = QtGui.QRadialGradient(point(x, y), radius)
    for at, strength in ((0, 1), (.3, .58), (.7, .14), (1, 0)):
        fill.setColorAt(at, tint(ink, opacity * strength))
    p.fillRect(0, 0, w, h, fill)


def stroke(p, path, ink, width=1):
    pen = QtGui.QPen(color(ink), width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    p.strokePath(path, pen)


def stars(p, rng, count, height, ink="#dfeaff"):
    for _ in range(count):
        x, y = rng.uniform(182, w), rng.uniform(3, height)
        r = rng.uniform(.35, 1.16)
        p.setBrush(tint(ink, rng.uniform(.22, .94)))
        p.drawEllipse(point(x, y), r, r)
    for x, y, r in ((345, 66, 3.6), (637, 40, 3.4), (588, 117, 2.5), (278, 103, 2.8)):
        polygon(p, ink, (x, y-r), (x+.6, y-.6), (x+r, y), (x+.6, y+.6),
                (x, y+r), (x-.6, y+.6), (x-r, y), (x-.6, y-.6))


def birds(p, ink, flock):
    p.setPen(QtGui.QPen(color(ink), 1.35, QtCore.Qt.PenStyle.SolidLine,
                       QtCore.Qt.PenCapStyle.RoundCap))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    for x, y, radius in flock:
        bird = QtGui.QPainterPath(point(x-radius, y-radius*.44))
        bird.quadTo(x-radius*.3, y-radius*.4, x, y)
        bird.quadTo(x+radius*.3, y-radius*.75, x+radius, y-radius*.8)
        p.drawPath(bird)


def ridge(p, rng, knots, shade, base, rough, trees=0):
    points = []
    def segment(a, b):
        if b[0] - a[0] < 3:
            points.append(point(*a))
            return
        x = (a[0] + b[0]) / 2
        y = (a[1] + b[1]) / 2 + rng.uniform(-1, 1) * rough * (b[0] - a[0]) ** .48
        segment(a, (x, y))
        segment((x, y), b)
    for a, b in zip(knots, knots[1:]):
        segment(a, b)
    points.append(point(*knots[-1]))
    p.setBrush(color(shade))
    p.drawPolygon(QtGui.QPolygonF(points + [point(knots[-1][0], base), point(knots[0][0], base)]))
    if trees:
        for tip in points:
            x, y = tip.x(), tip.y() + 1
            size = rng.uniform(.2, 1.4) * trees
            size *= min(1, (base - y + 4) / 18)
            if size < 1:
                continue
            for j in range(3):
                dx = size * (.105 + j * .042)
                level = y - size + size * j * .23
                p.drawPolygon(QtGui.QPolygonF([point(x, level), point(x-dx, level+size*.56),
                                              point(x+dx, level+size*.56)]))


def _sunset(p, rng):
    # A wide halo above the lake. The transparent edges pick up the IDE canvas.
    center = point(514, 92)
    sky = QtGui.QRadialGradient(center, 372)
    for t, shade, opacity in ((0, "#f99b62", .92), (.23, "#cd6946", .68),
                              (.54, "#89504a", .39), (.84, "#645275", .14), (1, "#523f50", 0)):
        sky.setColorAt(t, tint(shade, opacity))
    p.fillRect(0, 0, w, h, sky)
    stars(p, rng, 74, 121, "#ffdfb8")

    sun = gradient(48, 136, [(0, "#fff2c6"), (.56, "#ffbe81"), (1, "#fa8759")])
    p.setBrush(sun)
    p.drawEllipse(center, 44, 44)
    for _ in range(40):
        x, y = rng.uniform(208, 740), rng.uniform(63, 139)
        length = rng.uniform(9, 103)
        p.setBrush(tint("#ffd2a2", rng.uniform(.07, .32)))
        p.drawEllipse(point(x, y), length / 2, rng.uniform(.22, .95))

    tones = ("#c67b5f", "#97564c", "#663e3e", "#402d32", "#251f23")
    ridge(p, rng, [(0, 140), (208, 104), (281, 120), (376, 86), (463, 126), (498, 113),
           (557, 124), (640, 79), (720, 116), (800, 88)], tones[0], 172, .78)
    ridge(p, rng, [(0, 109), (206, 128), (305, 89), (398, 135), (441, 119), (518, 145),
           (605, 109), (643, 122), (705, 74), (800, 126)], tones[1], 172, .63)
    ridge(p, rng, [(0, 124), (303, 147), (358, 120), (436, 149), (524, 161),
           (571, 137), (590, 144), (685, 100), (800, 160)], tones[2], 172, .46, 4)
    ridge(p, rng, [(0, 118), (178, 105), (300, 138), (407, 157), (472, 170),
           (551, 172), (639, 153), (716, 120), (800, 138)], tones[3], 174, .34, 8)

    lake = gradient(174, h, [(0, "#bd7763"), (.42, "#704851"), (1, "#382d38")])
    p.fillRect(0, 174, w, h-174, lake)
    for _ in range(180):
        y = rng.uniform(174, 236)
        x = rng.uniform(280, 732)
        p.fillRect(QtCore.QRectF(x, y, rng.uniform(1, 45), rng.uniform(.4, 1.2)),
                   tint("#372a39", rng.uniform(.12, .46)))
    for _ in range(91):
        y = rng.uniform(174, 238)
        x = rng.gauss(center.x(), 11 + (y-174) / 5)
        p.fillRect(QtCore.QRectF(x, y, rng.uniform(2, 24), rng.uniform(.45, 1.2)),
                   tint("#ffcc8b", rng.uniform(.3, .9)))
    ridge(p, rng, [(0, 122), (198, 117), (298, 150), (361, 173), (442, 187)], tones[4], 188, .29, 15)
    ridge(p, rng, [(552, 197), (634, 172), (694, 154), (751, 116), (800, 143)], tones[4], 197, .26, 20)
    ridge(p, rng, [(0, 168), (237, 150), (344, 204), (475, 230), (534, 246),
           (615, 222), (705, 208), (800, 155)], "#19181b", 250, .32, 17)

    birds(p, "#492f32", ((430, 76, 6), (447, 71, 4), (439, 65, 3), (548, 52, 4.5)))


def _orbit(p, rng):
    # A high desert observatory underneath a ringed planet.
    p.fillRect(0, 0, w, h, gradient(0, 200, [
        (0, "#0c1329"), (.5, "#1a2855"), (.82, "#56487e"), (1, "#bd89a5")]))
    glow(p, 400, 80, 182, "#395570", .65)
    glow(p, 574, 143, 187, "#7868ca", .63)
    for _ in range(420):
        x = rng.uniform(270, 755)
        y = rng.gauss(272 - x * .35, 15)
        r = rng.uniform(.2, .85)
        p.setBrush(tint("#e3e1ff", rng.uniform(.1, .63)))
        p.drawEllipse(point(x, y), r, r)
    stars(p, rng, 146, 160)
    meteor = QtGui.QLinearGradient(382, 87, 463, 39)
    meteor.setColorAt(0, color("#d8f5ff"))
    meteor.setColorAt(1, tint("#88c3ff", 0))
    polygon(p, meteor, (380, 88), (464, 37), (396, 80))
    glow(p, 380, 88, 9, "#a8deff", .56)
    glow(p, 519, 95, 101, "#608efa", .68)

    p.save()
    p.translate(519, 95)
    p.rotate(-19)
    # The inner edge of the ring disappears behind the sphere.
    planet = QtGui.QPainterPath()
    planet.addEllipse(point(0, 0), 55, 55)
    lighting = QtGui.QRadialGradient(point(-32, -51), 117)
    for at, shade in ((0, "#eeffff"), (.22, "#9ddcff"), (.56, "#5d7ede"),
                      (.83, "#353572"), (1, "#1c1d4b")):
        lighting.setColorAt(at, color(shade))
    p.fillPath(planet, lighting)
    p.save()
    p.setClipPath(planet)
    for _ in range(33):
        y = rng.uniform(-54, 54)
        band = QtGui.QPainterPath(point(-65, y))
        band.quadTo(0, y+14, 65, y)
        stroke(p, band, tint(rng.choice(("#b1d8ff", "#222c67")), rng.uniform(.04, .18)), rng.uniform(.4, 3))
    p.restore()
    stroke(p, planet, tint("#b4eaff", .62), 1.1)
    # Mask the back half of each ring where it passes behind the planet.
    visible = QtGui.QPainterPath()
    visible.addRect(-112, -60, 224, 120)
    visible.moveTo(55, 0)
    visible.arcTo(planet.boundingRect(), 0, 180)
    visible.closeSubpath()
    p.setClipPath(visible)
    for radius, thickness, ink in ((82, 6, "#889ce4"), (87, 1.4, "#b7d9fe"),
                                    (94, 8, "#b7c9fc"), (100, 1.7, "#e2eeff"), (107, .8, "#a2baff")):
        orbit = QtGui.QPainterPath()
        orbit.addEllipse(point(0, 0), radius, radius * .176)
        stroke(p, orbit, tint(ink, .88 if thickness < 2 else .55), thickness)
    p.restore()
    p.setBrush(gradient(68, 91, [(0, "#dacdff"), (1, "#665895")]))
    p.drawEllipse(point(663, 79), 11, 11)
    ridge(p, rng, [(0, 146), (256, 119), (411, 170), (465, 144), (538, 179),
                   (633, 133), (650, 143), (728, 108), (800, 141)], "#484775", 226, .65)
    ridge(p, rng, [(0, 125), (266, 163), (338, 143), (455, 193), (542, 169),
                   (592, 178), (714, 140), (800, 153)], "#2b3158", 232, .46)
    ridge(p, rng, [(0, 125), (260, 196), (361, 176), (511, 216), (602, 152),
                   (648, 152), (725, 176), (800, 115)], "#161d36", 249, .53, 5)
    p.fillRect(598, 134, 45, 21, color("#131c35"))
    p.setBrush(color("#212845"))
    p.drawPie(QtCore.QRectF(598, 113, 45, 44), 0, 180*16)
    p.fillRect(596, 134, 50, 3, color("#464964"))
    polygon(p, "#0e172c", (606, 119), (587, 100), (592, 95), (616, 115))
    polygon(p, "#142039", (583, 101), (593, 91), (596, 94), (586, 104))
    for x in (604, 611, 618):
        p.fillRect(x, 143, 4, 5, color("#ffd298"))
    glow(p, 611, 145, 17, "#f1a165", .27)
    ridge(p, rng, [(0, 182), (315, 183), (463, 204), (582, 227),
                   (735, 169), (800, 183)], "#10172a", 250, .42, 10)


def _city(p, rng):
    # Layers of windows on a blue-hour waterfront.
    p.fillRect(0, 0, w, h, gradient(4, 185, [
        (0, "#121832"), (.46, "#294674"), (.78, "#537ea8"), (1, "#edab89")]))
    glow(p, 499, 151, 198, "#ee948d", .45)
    stars(p, rng, 68, 108)
    glow(p, 581, 76, 78, "#d7e1ff", .48)
    p.setBrush(gradient(47, 103, [(0, "#fffbed"), (1, "#ffdabe")]))
    p.drawEllipse(point(581, 76), 25, 25)
    for _ in range(31):
        p.setBrush(tint("#fbbca2", rng.uniform(.08, .21)))
        p.drawEllipse(point(rng.uniform(170, 767), rng.uniform(88, 130)), rng.uniform(8, 60), .8)

    def tower(x, y, width, ink, lights):
        p.fillRect(x, y, width, 186-y, color(ink))
        p.fillRect(x, y, 3, 186-y, tint("#96b5e9", .15))
        if lights:
            for row in range(y+5, 181, 7):
                for col in range(x+4, x+width-2, 5):
                    if rng.random() < .48:
                        light = rng.choice(("#ffe0a4", "#84c7fc", "#ffb170", "#cde5ff"))
                        p.fillRect(col, row, 2, 3, tint(light, rng.uniform(.35, .98)))

    for far in (True, False):
        x = 152
        while x < w:
            width = rng.randrange(10, 29)
            y = rng.randrange(104, 144) if far else rng.randrange(128, 174)
            tower(x, y, width, "#48567b" if far else "#263655", not far)
            x += width + rng.randint(0, 3)
    for x, y, width in ((318, 91, 32), (359, 124, 24), (416, 105, 25),
                        (451, 77, 38), (495, 112, 24), (611, 89, 28), (675, 97, 40)):
        tower(x+6, y-8, width-12, "#192840", False)
        tower(x, y, width, "#1b2b49", True)
        p.fillRect(x+4, y, width-8, 1, color("#7ea5ce"))
    for x, y, length in ((470, 69, 43), (625, 81, 14), (336, 83, 23)):
        p.fillRect(x, y-length, 1, length, color("#181c30"))
        p.fillRect(x-3, y-10, 7, 11, color("#202c4a"))
        p.setBrush(color("#fc9778"))
        p.drawEllipse(point(x+.5, y-length), 1.7, 1.7)
    for x in (451, 487):
        p.fillRect(x, 78, 2, 81, tint("#97ccff", .77))
    p.fillRect(0, 180, w, 8, color("#0f1a2d"))
    p.fillRect(0, 188, w, 60, gradient(188, 246, [(0, "#364b68"), (1, "#101729")]))
    for x in range(210, 780, 9):
        ink = rng.choice(("#88b6ed", "#fbb578", "#11182f", "#f7cd92"))
        for y in range(190, rng.randrange(199, 249), 3):
            p.fillRect(x+rng.randint(-5, 3), y, rng.randint(1, 12), 1,
                       tint(ink, rng.uniform(.1, .72) * (250-y)/60))
    # Suspension bridge, two pylons, individual stringers and street lights.
    for x in (380, 655):
        p.fillRect(x-5, 103, 10, 98, color("#0f1929"))
        p.fillRect(x-8, 196, 16, 6, color("#101526"))
        p.fillRect(x-3, 110, 2, 81, color("#354363"))
    for left, right in ((105, 380), (380, 655), (655, 930)):
        cable = QtGui.QPainterPath(point(left, 105))
        cable.quadTo((left+right)/2, 215, right, 105)
        stroke(p, cable, "#0c1a30", 1.8)
        for i in range(1, 27):
            t = i / 27
            x = round(left + t * (right-left))
            y = round(105 + 220*t*(1-t))
            p.fillRect(x, y, 1, 175-y, color("#162036"))
            p.fillRect(x, 172, 2, 2, color("#fed99b"))
    p.fillRect(0, 175, w, 6, color("#0c172c"))
    p.fillRect(0, 175, w, 1, tint("#fec993", .8))


def _aurora(p, rng):
    p.fillRect(0, 0, w, h, gradient(0, 172, [
        (0, "#202643"), (.6, "#2c536d"), (1, "#87bfc2")]))
    # Overlapping ribbons of light, tapered at both ends.
    for offset, ink, tilt in ((-7, "#ad9dff", .28), (16, "#48f1cc", .12), (27, "#a2ffcd", .08)):
        path = QtGui.QPainterPath()
        for x in range(203, 780, 3):
            z = (x-235) / 495
            y = 58+offset - 28*sin(z*6.65) + 12*sin(z*13.7) + 16*cos(z*4.5)
            if x == 203:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
            depth = (65 + 29*sin(z*10) + rng.uniform(-10, 12))
            ray = QtGui.QLinearGradient(x, y+25, x+depth*tilt, y-depth)
            amount = (.36 + .25*cos(z*16)) * rng.uniform(.7, 1)
            amount *= min(1, (x - 203) / 70, (780 - x) / 70)
            for distance, opacity in ((0, 0), (.18, .52), (.24, 1), (.4, .59), (1, 0)):
                ray.setColorAt(distance, tint(ink, opacity * amount))
            dx = depth*tilt
            polygon(p, ray, (x-3, y+25), (x+2, y+25), (x+dx+3, y-depth), (x+dx-3, y-depth))
        stroke(p, path, tint(ink, .13), 1.4)
    stars(p, rng, 118, 143, "#f1f8ff")
    ridge(p, rng, [(0, 150), (315, 104), (392, 149), (498, 117), (535, 146),
                   (657, 82), (732, 140), (800, 110)], "#64839d", 216, .8)

    def peak(x, y, size):
        p.save()
        p.translate(x, y)
        p.scale(size, size)
        polygon(p, "#4a6883", (-135, 114), (-54, 39), (-40, 37), (0, 0),
                (23, 21), (30, 21), (104, 114))
        polygon(p, "#304762", (0, 0), (23, 21), (30, 21), (104, 114), (-12, 114),
                (10, 83), (-7, 73), (6, 45), (-4, 38), (4, 24))
        polygon(p, "#d3eff6", (-84, 67), (-54, 39), (-40, 37), (0, 0), (4, 24),
                (-11, 40), (-8, 25), (-40, 67), (-26, 37), (-55, 54), (-51, 45))
        polygon(p, "#92b5cc", (0, 0), (23, 21), (30, 21), (62, 60), (26, 32),
                (12, 30), (15, 24))
        p.restore()

    peak(342, 95, .83)
    peak(572, 116, .72)
    peak(432, 73, 1.26)
    peak(684, 93, .99)
    ridge(p, rng, [(0, 194), (305, 161), (414, 188), (529, 166),
                   (600, 176), (699, 138), (800, 174)], "#253c53", 236, .4, 10)
    ridge(p, rng, [(0, 220), (340, 164), (493, 193), (600, 186),
                   (702, 164), (800, 195)], "#95b5cd", 250, .15)
    # A single lit cabin on the snow.
    polygon(p, "#383c51", (534, 188), (534, 169), (550, 154), (591, 169), (591, 188))
    polygon(p, "#1e2b41", (550, 154), (579, 154), (596, 171), (565, 171))
    polygon(p, "#cfebf4", (529, 171), (548, 151), (580, 151), (596, 168),
            (565, 168), (550, 154), (533, 171))
    p.fillRect(576, 145, 5, 12, color("#2e3549"))
    smoke = QtGui.QPainterPath(point(578, 144))
    smoke.cubicTo(591, 134, 561, 130, 589, 118)
    stroke(p, smoke, tint("#c7eaf3", .32), 3)
    for x in (543, 566, 579):
        p.fillRect(x, 174, 7, 8, color("#ffdb90"))
        glow(p, x+3, 178, 14, "#ffb452", .4)
    ridge(p, rng, [(0, 200), (298, 168), (414, 199), (555, 190),
                   (661, 196), (800, 154)], "#b9d5e5", 250, .09)
    ridge(p, rng, [(0, 159), (310, 158), (408, 191), (495, 213),
                   (638, 239), (740, 191), (800, 197)], "#203247", 250, .24, 21)
    ridge(p, rng, [(585, 249), (659, 209), (711, 186), (800, 185)], "#172438", 250, .19, 32)


def _coast(p, rng):
    p.fillRect(0, 0, w, h, gradient(2, 156, [(0, "#87c8f1"), (.6, "#b9e3f6"), (1, "#fff1d0")]))
    p.setBrush(color("#fff9de"))
    p.drawEllipse(point(437, 79), 29, 29)
    glow(p, 437, 79, 77, "#fff5c3", .61)
    for x, y, scale in ((322, 94, 1.1), (540, 65, .75), (691, 82, 1.25), (480, 117, .62)):
        p.setBrush(color("#fffdfa"))
        for dx, radius in ((-41, 8), (-24, 17), (-5, 25), (16, 12), (29, 8)):
            p.drawEllipse(point(x+dx*scale, y), radius*scale, radius*.75*scale)
        p.setBrush(color("#e1f2fa"))
        p.drawEllipse(point(x, y+scale*5), 69*scale, 6*scale)
    ridge(p, rng, [(0, 68), (296, 104), (407, 146), (456, 149), (519, 130),
                   (577, 148), (676, 96), (800, 108)], "#91bdd2", 159, .4)
    ridge(p, rng, [(0, 105), (291, 129), (390, 154), (432, 160),
                   (520, 154), (598, 135), (800, 135)], "#609caf", 164, .27)
    p.fillRect(0, 158, w, h-158, gradient(158, 240, [(0, "#428fba"), (.62, "#64cbd0"), (1, "#b1e1d3")]))
    for _ in range(280):
        x = rng.uniform(226, 747)
        y = rng.uniform(158, 237)
        p.fillRect(QtCore.QRectF(x, y, rng.uniform(2, 21), rng.uniform(.5, 1.6)),
                   tint("#fffbdb" if abs(x-437) < 32 else "#ecffff", rng.uniform(.2, .9)))
    for x, y, size in ((478, 194, .82), (401, 176, .37)):
        p.save()
        p.translate(x, y)
        p.scale(size, size)
        polygon(p, "#224963", (-23, -5), (25, -5), (17, 1), (-15, 1))
        polygon(p, "#fffdf3", (-1, -49), (-1, -8), (-22, -8))
        polygon(p, "#ffeed1", (2, -42), (21, -8), (2, -8))
        p.fillRect(-2, -52, 2, 48, color("#376377"))
        p.restore()
    # Red and white lighthouse above a rocky headland.
    polygon(p, "#427785", (533, 209), (565, 172), (582, 147), (633, 133),
            (673, 153), (741, 115), (800, 151), (800, 250), (682, 235))
    polygon(p, "#79a392", (527, 207), (580, 150), (619, 142), (590, 196), (611, 215))
    polygon(p, "#e0b485", (564, 176), (581, 146), (629, 136), (669, 147),
            (626, 149), (592, 157))
    p.fillRect(633, 121, 37, 23, color("#fffaf0"))
    polygon(p, "#c4604b", (629, 123), (641, 112), (663, 112), (676, 123))
    p.fillRect(653, 129, 8, 15, color("#365a72"))
    polygon(p, "#fff9eb", (598, 143), (607, 77), (625, 77), (635, 143))
    for y in (89, 119):
        dx = 9 + (y-77)*.14
        polygon(p, "#e2634d", (616-dx, y), (616+dx, y), (618+dx, y+13), (614-dx, y+13))
    polygon(p, tint("#375789", .22), (619, 77), (625, 77), (635, 143), (624, 143))
    p.fillRect(602, 75, 28, 5, color("#224961"))
    p.fillRect(607, 59, 18, 16, color("#345671"))
    p.fillRect(610, 60, 9, 13, color("#ffda86"))
    p.fillRect(615, 39, 2, 12, color("#224961"))
    polygon(p, "#b7463d", (603, 59), (616, 46), (629, 59))
    for y in (104, 132):
        p.fillRect(611, y, 5, 9, color("#244660"))
    ridge(p, rng, [(0, 150), (305, 180), (351, 218), (490, 248), (620, 215),
                   (713, 162), (800, 151)], "#31707a", 250, .65, 4)
    birds(p, "#355d72", ((512, 97, 8), (531, 86, 6), (534, 103, 4), (389, 69, 6)))


_SCENES = {
    "graphite": _sunset,
    "midnight": _orbit,
    "dark": _city,
    "nord": _aurora,
    "light": _coast,
}


def panorama(theme, ratio):
    """Both pages share the rendered artwork for a given preset and display density."""
    key = f"kvelyra.horizon.{theme}.{ratio}"
    cached = QtGui.QPixmapCache.find(key)
    if cached is not None:
        return cached
    canvas = QtGui.QPixmap(round(w * ratio), round(h * ratio))
    canvas.setDevicePixelRatio(ratio)
    canvas.fill(QtCore.Qt.GlobalColor.transparent)
    with QtGui.QPainter(canvas) as p:
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        _SCENES.get(theme, _sunset)(p, Random(37))
        p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_DestinationIn)
        for horizontal, stops in ((True, ((0, 0), (.21, 0), (.39, .45), (.56, 1), (.85, 1), (1, 0))),
                                  (False, ((0, 0), (.12, .57), (.22, 1), (.78, 1), (.94, .32), (1, 0)))):
            mask = QtGui.QLinearGradient(0, 0, w if horizontal else 0, 0 if horizontal else h)
            for at, alpha in stops:
                mask.setColorAt(at, tint("#ffffff", alpha))
            p.fillRect(0, 0, w, h, mask)
    QtGui.QPixmapCache.insert(key, canvas)
    return canvas
