"""A recording stand-in for the badge firmware's ``picovector``.

It implements only what ``loco.render`` uses. Every image records what is
drawn on it as ``Op`` entries, which snapshot the pen, alpha, clip and
transform at draw time, so a test can look at a frame after the fact.
``measure_text`` is deterministic (half the font size per character), so
layout and ellipsis are predictable.

Importing this module installs it as ``picovector``.
"""

import copy
import math
import sys


class Colour:
    __slots__ = ("r", "g", "b", "a")

    def __init__(self, r, g, b, a=255):
        self.r, self.g, self.b, self.a = r, g, b, a

    def rgba(self):
        return (self.r, self.g, self.b, self.a)

    def __eq__(self, other):
        return isinstance(other, Colour) and self.rgba() == other.rgba()

    def __hash__(self):
        return hash(self.rgba())

    def __repr__(self):
        return "Colour%r" % (self.rgba(),)


class color:
    @staticmethod
    def rgb(r, g, b, a=255):
        return Colour(r, g, b, a)


class vec2:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x, self.y = x, y

    def __eq__(self, other):
        return isinstance(other, vec2) and (self.x, self.y) == (other.x, other.y)

    def __hash__(self):
        return hash((self.x, self.y))

    def __repr__(self):
        return "vec2(%r, %r)" % (self.x, self.y)


class rect:
    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h

    def box(self):
        return (self.x, self.y, self.w, self.h)

    def __eq__(self, other):
        return isinstance(other, rect) and self.box() == other.box()

    def __hash__(self):
        return hash(self.box())

    def __repr__(self):
        return "rect%r" % (self.box(),)


class mat3:
    """An affine matrix ``(a, b, c, d, e, f)``: ``x' = a x + b y + c`` and
    ``y' = d x + e y + f``. ``translate``, ``scale`` and ``rotate`` apply in
    the local frame (``m.translate(t)`` is ``m * T``) and return a new
    matrix, so a recorded transform never changes afterwards."""

    def __init__(self, m=(1, 0, 0, 0, 1, 0)):
        self.m = tuple(m)

    def __mul__(self, other):
        a, b, c, d, e, f = self.m
        g, h, i, j, k, l_ = other.m
        return mat3(
            (a * g + b * j, a * h + b * k, a * i + b * l_ + c, d * g + e * j, d * h + e * k, d * i + e * l_ + f)
        )

    def translate(self, v):
        return self * mat3((1, 0, v.x, 0, 1, v.y))

    def scale(self, x, y=None):
        y = x if y is None else y
        return self * mat3((x, 0, 0, 0, y, 0))

    def rotate(self, degrees):
        r = math.radians(degrees)
        cos, sin = math.cos(r), math.sin(r)
        return self * mat3((cos, -sin, 0, sin, cos, 0))

    def apply(self, x, y):
        a, b, c, d, e, f = self.m
        return (a * x + b * y + c, d * x + e * y + f)

    def angle(self):
        """The rotation in degrees, 0 to 360."""
        return math.degrees(math.atan2(self.m[3], self.m[0])) % 360

    def __repr__(self):
        return "mat3%r" % (self.m,)


class Gradient:
    def __init__(self, kind, x0, y0, x1, y1, stops, transform=None):
        self.kind = kind
        self.points = (x0, y0, x1, y1)
        self.stops = stops
        self.transform = transform

    def geometry(self, x0, y0, x1, y1):
        self.points = (x0, y0, x1, y1)

    def __repr__(self):
        return "Gradient(%s, %r)" % (self.kind, self.points)


class ImageBrush:
    def __init__(self, img, transform, filter):
        self.img = img
        self.transform = transform
        self.filter = filter


class brush:
    RADIAL = "radial"
    LINEAR = "linear"
    CONICAL = "conical"

    @staticmethod
    def gradient(kind, x0, y0, x1, y1, stops, transform=None):
        return Gradient(kind, x0, y0, x1, y1, stops, transform)

    @staticmethod
    def image(img, transform, filter):
        return ImageBrush(img, transform, filter)


class Shape:
    def __init__(self, kind, args, stroke=None, paths=None):
        self.kind = kind
        self.args = args
        # A custom shape's contours, each a tuple of (x, y); its args are
        # all their points in one run.
        self.paths = paths
        # (width, flags) for an outline, None for a filled shape.
        self.stroke_args = stroke
        self.transform = None

    def stroke(self, width, flags):
        return Shape(self.kind, self.args, (width, flags), self.paths)

    def __repr__(self):
        return "Shape(%s, %r, %r)" % (self.kind, self.args, self.stroke_args)


class shape:
    ALIGN_INNER = 1
    ALIGN_OUTER = 2
    ALIGN_CENTER = 4
    PATH_CLOSED = 8
    PATH_OPEN = 16
    JOIN_MITER = 32
    JOIN_ROUND = 64
    CAP_BUTT = 128
    CAP_ROUND = 256

    @staticmethod
    def rounded_rectangle(x, y, w, h, *radii):
        return Shape("rrect", (x, y, w, h) + tuple(radii))

    @staticmethod
    def circle(centre, r):
        return Shape("circle", (centre.x, centre.y, r))

    @staticmethod
    def custom(*paths):
        """One shape of one or more contours. The firmware takes each as a
        list of vec2 (or a float array, which the app never uses) and
        rejects a tuple or an iterator, so this does too."""
        if not paths:
            raise TypeError("custom() needs at least one path")
        for path in paths:
            if not isinstance(path, list) or not all(isinstance(p, vec2) for p in path):
                raise TypeError("custom() paths must be lists of vec2")
        contours = tuple(tuple((p.x, p.y) for p in path) for path in paths)
        return Shape("custom", tuple(p for path in contours for p in path), paths=contours)

    @staticmethod
    def arc(centre, r_in, r_out, start, end):
        return Shape("arc", (centre.x, centre.y, r_in, r_out, start, end))


class Op:
    """One drawing call and the state it was drawn with."""

    def __init__(self, kind, target, **fields):
        self.kind = kind
        self.pen = target.pen if not isinstance(target.pen, Gradient) else copy.copy(target.pen)
        self.alpha = target.alpha
        self.clip = target.clip
        self.__dict__.update(fields)

    def __repr__(self):
        fields = {k: v for k, v in self.__dict__.items() if k not in ("kind",)}
        return "Op(%s, %r)" % (self.kind, fields)


class image:
    X4 = "x4"
    OFF = "off"
    BILINEAR = "bilinear"

    # Every image made, oldest first, and the sizes that raise MemoryError.
    created = []
    fail_sizes = set()

    def __init__(self, width, height):
        if (width, height) in image.fail_sizes:
            raise MemoryError("no room for %dx%d" % (width, height))
        self.width = width
        self.height = height
        self.pen = None
        self.antialias = None
        self.font = None
        self.alpha = 255
        self.clip = None
        self.ops = []
        image.created.append(self)

    # -- drawing

    def rectangle(self, x, y, w, h):
        self.ops.append(Op("rect", self, box=(x, y, w, h)))

    def shape(self, shapes):
        if isinstance(shapes, Shape):
            shapes = [shapes]
        for s in shapes:
            self.ops.append(Op("shape", self, shape=s, transform=s.transform))

    def text(self, text, pos, size, transform=None):
        self.ops.append(Op("text", self, text=text, x=pos.x, y=pos.y, size=size, transform=transform))

    def blit(self, img, pos):
        self.ops.append(Op("blit", self, img=img, x=pos.x, y=pos.y))

    def blur(self, radius):
        self.ops.append(Op("blur", self, radius=radius))

    def measure_text(self, text, font_size=None):
        return (0.5 * font_size * len(text), font_size)

    def get(self, pos):
        """The colour of the last plain rectangle under ``pos``."""
        for op in reversed(self.ops):
            if op.kind == "rect" and isinstance(op.pen, Colour):
                x, y, w, h = op.box
                if x <= pos.x < x + w and y <= pos.y < y + h:
                    return op.pen
        return Colour(0, 0, 0, 0)

    # -- for the tests

    def of(self, kind):
        return [op for op in self.ops if op.kind == kind]

    def shapes(self, kind=None):
        return [op for op in self.of("shape") if kind is None or op.shape.kind == kind]

    def texts(self):
        return [op.text for op in self.of("text")]

    def text_ops(self, text):
        return [op for op in self.of("text") if op.text == text]

    def __repr__(self):
        return "image(%d, %d)" % (self.width, self.height)


sys.modules.setdefault("picovector", sys.modules[__name__])
