"""Assignment 2.2: an algorithmic floor pattern of marks and bubbles.

Inputs: grid_points, spacing, seed, pt.
Outputs: marks, bubbles, barriers, floor_surface, report.
The floor is in the XY plane. Grid points are vertices, not cell centres.
"""

import math
import random
import Rhino
import Rhino.Geometry as rg


def input_value(name, default, cast):
    value = globals().get(name)
    return default if value is None else cast(value)


def integer_input(name, default):
    value = globals().get(name)
    if value is None:
        return default
    result = int(value)
    if result != value:
        raise ValueError("{} must be a whole number.".format(name))
    return result


def build_pattern(count, seed_value):
    """Return seeded marks and functions describing closed cell edges."""
    random_source = random.Random(seed_value)
    # 0: empty, 1: horizontal, 2: vertical, 3: plus.
    # Three of six equally likely choices are empty; each mark has one choice.
    choices = (0, 0, 0, 1, 2, 3)
    kinds = [[random_source.choice(choices) for x in range(count)]
             for y in range(count)]

    def horizontal(x, y):
        return bool(kinds[y][x] & 1 or kinds[y][x + 1] & 1)

    def vertical(x, y):
        return bool(kinds[y][x] & 2 or kinds[y + 1][x] & 2)

    return kinds, horizontal, vertical


def bubble_rectangles(cell_count, horizontal, vertical):
    """Pack the largest open, reasonably proportioned cell rectangles first."""
    candidates = []
    for y in range(cell_count):
        for x in range(cell_count):
            for width in range(1, cell_count - x + 1):
                if width > 1 and vertical(x + width - 1, y):
                    break
                for height in range(1, cell_count - y + 1):
                    row = y + height - 1
                    if height > 1 and (
                        any(horizontal(cx, row) for cx in range(x, x + width))
                        or any(vertical(cx, row) for cx in range(x + 1, x + width))
                    ):
                        break
                    if width <= 2 * height and height <= 2 * width:
                        candidates.append((x, y, width, height))
    candidates.sort(key=lambda rect: (-rect[2] * rect[3],
                                      abs(rect[2] - rect[3]),
                                      rect[1], rect[0], rect[2]))
    occupied = set()
    rectangles = []
    for x, y, width, height in candidates:
        cells = {(cx, cy) for cy in range(y, y + height)
                 for cx in range(x, x + width)}
        if not cells.isdisjoint(occupied):
            continue
        occupied.update(cells)
        rectangles.append((x, y, width, height))
        if len(occupied) == cell_count * cell_count:
            break
    if len(occupied) != cell_count * cell_count:
        raise RuntimeError("Could not assign every grid cell to a bubble.")
    return rectangles


count = integer_input("grid_points", 20)
spacing = input_value("spacing", 1.0, float)
seed = integer_input("seed", 1)
origin = globals().get("pt")
if origin is None:
    origin = rg.Point3d(0, 0, 0)
if not isinstance(origin, rg.Point3d):
    raise ValueError("pt must be a Rhino point.")
if not 20 <= count <= 40:
    raise ValueError("grid_points must be an integer from 20 to 40.")
if not math.isfinite(spacing) or spacing <= 0:
    raise ValueError("spacing must be a finite positive number.")


def point(x, y):
    return rg.Point3d(origin.X + x * spacing, origin.Y + y * spacing, origin.Z)


kinds, horizontal, vertical = build_pattern(count, seed)
marks = []
barriers = []
for y in range(count):
    for x in range(count):
        kind = kinds[y][x]
        if kind & 1:
            marks.append(rg.LineCurve(point(x - 0.5, y), point(x + 0.5, y)))
        if kind & 2:
            marks.append(rg.LineCurve(point(x, y - 0.5), point(x, y + 0.5)))

for y in range(count):
    for x in range(count - 1):
        if y == 0 or y == count - 1 or horizontal(x, y):
            barriers.append(rg.LineCurve(point(x, y), point(x + 1, y)))
for y in range(count - 1):
    for x in range(count):
        if x == 0 or x == count - 1 or vertical(x, y):
            barriers.append(rg.LineCurve(point(x, y), point(x, y + 1)))

rectangles = bubble_rectangles(count - 1, horizontal, vertical)
bubbles = []
for x, y, width, height in rectangles:
    centre = point(x + width * 0.5, y + height * 0.5)
    plane = rg.Plane(centre, rg.Vector3d.ZAxis)
    if width == height:
        bubbles.append(rg.Circle(plane, 0.425 * width * spacing).ToNurbsCurve())
    else:
        bubbles.append(rg.Ellipse(plane, 0.425 * width * spacing,
                                  0.425 * height * spacing).ToNurbsCurve())

document = Rhino.RhinoDoc.ActiveDoc
if document is None:
    raise RuntimeError("An active Rhino document is required to create the floor surface.")
grid_edge = count - 1
boundary = rg.PolylineCurve([
    point(0, 0), point(grid_edge, 0), point(grid_edge, grid_edge),
    point(0, grid_edge), point(0, 0)
])
floor_surface = rg.Brep.CreatePlanarBreps([boundary] + bubbles,
                                          document.ModelAbsoluteTolerance)
if not floor_surface or any(not surface.IsValid for surface in floor_surface):
    raise RuntimeError("Rhino could not create the floor surface around the bubbles.")
loop_count = sum(face.Loops.Count for surface in floor_surface for face in surface.Faces)
if loop_count != len(bubbles) + 1:
    raise RuntimeError("Rhino could not include every bubble boundary in the floor surface. "
                       "Try a larger spacing or a smaller document tolerance.")

blank_count = sum(kind == 0 for row in kinds for kind in row)
report = ("{} x {} grid points; {} cells; {} circles and ellipses. "
          "{} blank points; {} floor surface pieces. "
          "Open areas may be split into several bubbles to keep them round."
          .format(count, count, (count - 1) ** 2, len(bubbles),
                  blank_count, len(floor_surface)))
print(report)
