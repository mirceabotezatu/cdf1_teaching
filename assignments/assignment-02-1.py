"""Three parsley leaflets grown in rows, based on the class crochet example.

Grasshopper inputs: pt, rounds, increase, base_chain, stitch_width, stitch_height.
Outputs: leaf_mesh, initial_mesh, edge_curve, node_points, stem_curves, report.
The first row has one child per base stitch; later rows multiply by increase.
"""

import math
import random
import Rhino.Geometry as rg


def input_value(name, default, cast):
    value = globals().get(name)
    if value is None:
        return default
    result = cast(value)
    if cast is int and result != value:
        raise ValueError("{} must be a whole number.".format(name))
    return result


def leaflet_width(t):
    """A tapered, lightly toothed guide for the initial positions of rows."""
    profile = ((0.0, 0.12), (0.15, 1.0), (0.35, 0.83),
               (0.60, 0.54), (0.82, 0.29), (1.0, 0.12))
    for (t0, w0), (t1, w1) in zip(profile, profile[1:]):
        if t <= t1:
            u = (t - t0) / (t1 - t0)
            smooth = u * u * (3.0 - 2.0 * u)
            width = w0 + (w1 - w0) * smooth
            teeth = 0.5 * (1.0 + math.cos(8.0 * math.pi * t))
            return width * (1.0 - 0.18 * math.sin(math.pi * t) ** 2 * teeth)
    return profile[-1][1]


def make_mesh(points, faces):
    mesh = rg.Mesh()
    for point in points:
        mesh.Vertices.Add(point)
    for a, b, c in faces:
        mesh.Faces.AddFace(a, b, c)
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    return mesh


def grow_leaf(rounds, increase, base_chain, stitch_width, stitch_height, seed=1):
    rng = random.Random(seed)
    size = (base_chain - 1) * stitch_width
    points = [[0.0, i * stitch_width, 0.0] for i in range(base_chain)]
    initial_points = [p[:] for p in points]
    springs, linked, faces = [], set(), []
    midrib = list(range(base_chain))
    frontier = {-1: midrib, 1: midrib}
    rows = {-1: [], 1: []}
    counts = [base_chain]
    collision_distance = 0.9 * stitch_width
    relaxation_steps = 150
    max_stitches = 1500

    projected_count = base_chain
    for row_index in range(rounds):
        projected_count *= 1 if row_index == 0 else increase
        if projected_count > max_stitches:
            raise ValueError("Next row exceeds 1500 stitches per side; reduce rounds or increase.")

    def add_spring(i, j, rest, stiffness):
        springs.append((i, j, rest, stiffness))
        linked.add((min(i, j), max(i, j)))

    def relax():
        # Same sequential spring and spatial-grid collision updates as the
        # class pseudosphere; only the starting boundary is an open line.
        for _ in range(relaxation_steps):
            for i, j, rest, stiffness in springs:
                a, b = points[i], points[j]
                d = [b[k] - a[k] for k in range(3)]
                distance = math.sqrt(sum(v * v for v in d))
                if distance < 1e-9 or (i < base_chain and j < base_chain):
                    continue
                move = stiffness * (distance - rest) / distance
                if i < base_chain:
                    for k in range(3):
                        b[k] -= d[k] * move
                elif j < base_chain:
                    for k in range(3):
                        a[k] += d[k] * move
                else:
                    for k in range(3):
                        a[k] += d[k] * move * 0.5
                        b[k] -= d[k] * move * 0.5

            grid = {}
            for index, p in enumerate(points):
                key = tuple(int(math.floor(v / collision_distance)) for v in p)
                grid.setdefault(key, []).append(index)
            for (cx, cy, cz), members in grid.items():
                for ox in (-1, 0, 1):
                    for oy in (-1, 0, 1):
                        for oz in (-1, 0, 1):
                            for i in members:
                                for j in grid.get((cx + ox, cy + oy, cz + oz), ()):
                                    if j <= i or (i < base_chain and j < base_chain):
                                        continue
                                    if (i, j) in linked:
                                        continue
                                    a, b = points[i], points[j]
                                    d = [b[k] - a[k] for k in range(3)]
                                    d2 = sum(v * v for v in d)
                                    if d2 >= collision_distance ** 2 or d2 < 1e-12:
                                        continue
                                    distance = math.sqrt(d2)
                                    push = (collision_distance - distance) / distance
                                    if i < base_chain:
                                        for k in range(3):
                                            b[k] += d[k] * push
                                    elif j < base_chain:
                                        for k in range(3):
                                            a[k] -= d[k] * push
                                    else:
                                        for k in range(3):
                                            a[k] -= d[k] * push * 0.5
                                            b[k] += d[k] * push * 0.5

    for row_index in range(rounds):
        per_stitch = 1 if row_index == 0 else increase
        next_count = len(frontier[1]) * per_stitch
        for side in (-1, 1):
            previous = frontier[side]
            new_row, children_of = [], []
            for parent_index, parent in enumerate(previous):
                children = []
                for child_index in range(per_stitch):
                    t = (parent_index * per_stitch + child_index) / float(next_count - 1)
                    jitter = 0.3 * stitch_width
                    p = points[parent]
                    points.append([p[0] + side * stitch_height * leaflet_width(t)
                                   + rng.uniform(-jitter, jitter),
                                   p[1] + rng.uniform(-jitter, jitter),
                                   p[2] + rng.uniform(-jitter, jitter)])
                    initial_points.append([side * (row_index + 1) * stitch_height
                                           * leaflet_width(t), size * t, 0.0])
                    child = len(points) - 1
                    children.append(child)
                    new_row.append(child)
                    add_spring(parent, child, stitch_height, 1.0)
                children_of.append(children)

            for k in range(len(new_row) - 1):
                add_spring(new_row[k], new_row[k + 1], stitch_width, 1.0)
                if k + 2 < len(new_row):
                    add_spring(new_row[k], new_row[k + 2], 2.0 * stitch_width, 0.15)

            def add_face(a, b, c):
                faces.append((a, b, c) if side == 1 else (a, c, b))

            for j, parent in enumerate(previous):
                children = children_of[j]
                for k in range(len(children) - 1):
                    add_face(parent, children[k], children[k + 1])
                if j + 1 < len(previous):
                    next_parent = previous[j + 1]
                    next_child = children_of[j + 1][0]
                    add_face(parent, children[-1], next_child)
                    add_face(parent, next_child, next_parent)
            frontier[side] = new_row
            rows[side].append(new_row)
        counts.append(next_count)
        relax()

    if not rounds:
        boundary = list(midrib)
    else:
        left, right = rows[-1], rows[1]
        boundary = ([midrib[0]] + [r[0] for r in left]
                    + left[-1][1:] + [r[-1] for r in reversed(left[:-1])]
                    + [midrib[-1]] + [r[-1] for r in right]
                    + list(reversed(right[-1][:-1]))
                    + [r[0] for r in reversed(right[:-1])])
    return points, initial_points, faces, boundary, counts


rounds = input_value("rounds", 4, int)
increase = input_value("increase", 2, int)
base_chain = input_value("base_chain", 12, int)
stitch_width = input_value("stitch_width", 0.8, float)
stitch_height = input_value("stitch_height", 1.9, float)
origin = globals().get("pt")
if origin is None:
    origin = rg.Point3d(0, 0, 0)
if not isinstance(origin, rg.Point3d):
    raise ValueError("pt must be a Rhino point.")
if not (0 <= rounds <= 8 and 1 <= increase <= 4 and 3 <= base_chain <= 50):
    raise ValueError("Use rounds 0-8, increase 1-4 and base_chain 3-50.")
if not (math.isfinite(stitch_width) and math.isfinite(stitch_height)
        and stitch_width > 0 and stitch_height > 0):
    raise ValueError("stitch_width and stitch_height must be finite positive numbers.")

points, start_points, faces, boundary, counts = grow_leaf(
    rounds, increase, base_chain, stitch_width, stitch_height)
size = (base_chain - 1) * stitch_width
branch = rg.Point3d(origin.X, origin.Y, origin.Z + size * 0.48)
tip_base = rg.Point3d(origin.X, origin.Y, origin.Z + size * 0.98)
left_base = rg.Point3d(origin.X - size * 0.31, origin.Y, origin.Z + size * 0.68)
right_base = rg.Point3d(origin.X + size * 0.31, origin.Y, origin.Z + size * 0.68)
stem_curves = [rg.LineCurve(origin, branch), rg.LineCurve(branch, tip_base),
               rg.LineCurve(branch, left_base), rg.LineCurve(branch, right_base)]


def place_leaf(point, base, angle, scale):
    x, y, z = point
    c, s = math.cos(angle), math.sin(angle)
    return rg.Point3d(base.X + scale * (c * x + s * y),
                      base.Y + scale * z,
                      base.Z + scale * (-s * x + c * y))


leaf_mesh, initial_mesh, edge_curve, node_points = [], [], [], []
for base, angle, scale in ((tip_base, 0.0, 1.0),
                           (left_base, math.radians(-55.0), 0.72),
                           (right_base, math.radians(55.0), 0.72)):
    grown = [place_leaf(p, base, angle, scale) for p in points]
    flat = [place_leaf(p, base, angle, scale) for p in start_points]
    leaf_mesh.append(make_mesh(grown, faces))
    initial_mesh.append(make_mesh(flat, faces))
    node_points.extend(grown)
    rim = [grown[i] for i in boundary]
    edge_curve.append(rg.PolylineCurve(rim + [rim[0]] if faces else rim))

report = ("Three leaflets | stitches per side: {} | {} nodes per leaflet | "
          "first row: one stitch per base stitch; subsequent rows: {} per stitch"
          .format(" -> ".join(str(n) for n in counts), len(points), increase))
print(report)
