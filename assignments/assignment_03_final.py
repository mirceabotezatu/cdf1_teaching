"""Assignment 3: sand poured through a perforated plate (Rhino 8 Grasshopper).

ONE file for all four Grasshopper Python 3 components. Each component keeps
its own inputs and outputs and loads this file; the file reads the component's
input names to decide which part to run. Friction sets the angle of repose
of all piles (5 degrees at 0, 40 degrees at 1); the component whose outputs
include "Negative" builds the sand on the plate, the other Friction component
builds the piles on the ground:

    Simulation  inputs X, Y, PlateHeight, SpawnHeight, N, Run, Reset, Seed,
                Radius, Friction   -> Outlines, Plate, Sand, Status
    Piles       inputs Outlines (List, Curve), Volume, Friction
                                   -> Points, Cones, Piles, Status
    Negative    inputs Outlines (List, Curve), Volume, Friction
                                   -> Negative, NegativeVolume, Status
    Walls       inputs Outlines (List, Curve), Piles (List, Brep; connect the
                individual Cones), WallHeight
                                   -> Walls, GroundWalls, PlateWalls,
                                      TightPlate, ConfinedPiles, Status
"""

import math
import random
from functools import lru_cache

import Rhino.Geometry as rg
import scriptcontext as sc
from System import Guid


CELL_SIZE = 0.5
CELLS_PER_UNIT = 2
DROP_RATE = 6
STEPS_PER_SOLUTION = 8
STABLE_STEPS = 12
STATE_VERSION = 13
EPSILON = 1e-9

# Approximate photo-traced bounds (left, bottom, right, top), relative to the plate.
PHOTO_OPENINGS = (
    (0.310, 0.732, 0.410, 0.766),
    (0.492, 0.774, 0.528, 0.798),
    (0.585, 0.720, 0.685, 0.782),
    (0.311, 0.633, 0.349, 0.657),
    (0.395, 0.640, 0.465, 0.688),
    (0.611, 0.629, 0.669, 0.675),
    (0.298, 0.516, 0.342, 0.546),
    (0.440, 0.460, 0.500, 0.530),
    (0.603, 0.500, 0.667, 0.542),
    (0.286, 0.361, 0.366, 0.429),
    (0.418, 0.390, 0.452, 0.416),
    (0.582, 0.359, 0.688, 0.427),
    (0.490, 0.298, 0.536, 0.336),
    (0.303, 0.258, 0.343, 0.286),
    (0.621, 0.254, 0.663, 0.284),
)

DIAGONALS = tuple(
    (dx, dy)
    for dx in (-1, 0, 1)
    for dy in (-1, 0, 1)
    if dx or dy
)


def opening_rectangles(size_x, size_y, seed=1):
    """Scale and grid-align the fixed photo-traced pattern."""
    rectangles = []
    cells = set()
    for left, bottom, right, top in PHOTO_OPENINGS:
        width = max(1, round((right - left) * size_x))
        depth = max(1, round((top - bottom) * size_y))
        x0 = round((left + right) * size_x / 2.0 - width / 2.0)
        y0 = round((bottom + top) * size_y / 2.0 - depth / 2.0)
        x1, y1 = x0 + width, y0 + depth
        rectangle_cells = {(x, y) for x in range(x0, x1) for y in range(y0, y1)}
        if x0 < 1 or y0 < 1 or x1 >= size_x or y1 >= size_y or cells.intersection(rectangle_cells):
            raise ValueError("Opening layout overlaps or crosses the plate edge.")
        cells.update(rectangle_cells)
        rectangles.append((x0, y0, x1, y1))
    return rectangles, cells


def height_cells(plate_height, spawn_height):
    """Validate model-unit heights and convert them to voxel indices."""
    plate_height = float(plate_height)
    spawn_height = float(spawn_height)
    if not math.isfinite(plate_height) or not math.isfinite(spawn_height):
        raise ValueError("PlateHeight and SpawnHeight must be finite numbers.")
    if not (CELL_SIZE <= plate_height <= 100 and spawn_height <= 100):
        raise ValueError("PlateHeight must be between 0.5 and 100; SpawnHeight must not exceed 100.")
    if spawn_height <= plate_height:
        raise ValueError("SpawnHeight must be above PlateHeight.")
    for name, value in (("PlateHeight", plate_height), ("SpawnHeight", spawn_height)):
        if not math.isclose(value / CELL_SIZE, round(value / CELL_SIZE), abs_tol=1e-9):
            raise ValueError("{} must be a multiple of 0.5 model units.".format(name))
    return int(round(plate_height / CELL_SIZE)) - 1, int(round(spawn_height / CELL_SIZE))


def new_state(size_x, size_y, plate_height, spawn_height, max_grains, seed=1,
              radius=0.25, friction=0.0):
    if not (10 <= size_x <= 100 and 10 <= size_y <= 100):
        raise ValueError("X and Y must be between 10 and 100.")
    if max_grains < 1 or max_grains > 20000:
        raise ValueError("N must be between 1 and 20000.")
    radius = float(radius)
    friction = float(friction)
    if not math.isfinite(radius) or not 0.1 <= radius <= 1.0:
        raise ValueError("Radius must be between 0.1 and 1.0 model units.")
    if not math.isfinite(friction) or not 0.0 <= friction <= 1.0:
        raise ValueError("Friction must be between 0 and 1.")
    plate_z, spawn_z = height_cells(plate_height, spawn_height)
    grid_x, grid_y = size_x * CELLS_PER_UNIT, size_y * CELLS_PER_UNIT
    rectangles, holes = opening_rectangles(grid_x, grid_y, seed)
    return {
        "config": (STATE_VERSION, size_x, size_y, plate_height, spawn_height, max_grains, seed, radius, friction),
        "x": grid_x,
        "y": grid_y,
        "z": spawn_z + 1,
        "limit": max_grains,
        "plate_z": plate_z,
        "spawn_z": spawn_z,
        "plate_height": float(plate_height),
        "radius": radius,
        "friction": friction,
        "rectangles": rectangles,
        "holes": holes,
        "source": tuple(
            (x, y)
            for x in range(grid_x)
            for y in range(grid_y)
            if ((x + 0.5) / grid_x - 0.5) ** 2 / 0.38 ** 2
            + ((y + 0.5) / grid_y - 0.5) ** 2 / 0.38 ** 2 <= 1.0
        ),
        "sand": set(),
        "sleeping": set(),
        "released": 0,
        "stable": 0,
        "blocked": 0,
        "tick": 0,
        "finished": False,
        "was_reset": False,
        "rng": random.Random(1),
    }


def _index_sand(sand):
    columns = {}
    for x, y, z in sand:
        columns.setdefault((x, y), set()).add(z)
    return columns


@lru_cache(maxsize=32)
def _neighbor_offsets(radius):
    diameter = 2 * radius / CELL_SIZE
    reach = int(math.ceil(diameter))
    return tuple((dx, dy) for dx in range(-reach, reach + 1)
                 for dy in range(-reach, reach + 1)
                 if dx * dx + dy * dy < diameter * diameter - EPSILON)


@lru_cache(maxsize=256)
def _slide_offsets(radius, dx, dy):
    diameter = 2 * radius / CELL_SIZE
    reach = int(math.ceil(diameter))
    length_squared = dx * dx + dy * dy
    result = []
    for ax in range(min(0, dx) - reach, max(0, dx) + reach + 1):
        for ay in range(min(0, dy) - reach, max(0, dy) + reach + 1):
            t = max(0.0, min(1.0, (ax * dx + ay * dy) / length_squared))
            if (t * dx - ax) ** 2 + (t * dy - ay) ** 2 < diameter ** 2 - EPSILON:
                result.append((ax, ay, (t * dx - ax) ** 2 + (t * dy - ay) ** 2))
    return tuple(result)


def _neighbors(state, columns, x, y):
    for dx, dy in _neighbor_offsets(state["radius"]):
        for z in columns.get((x + dx, y + dy), ()):
            yield x + dx, y + dy, z


def _inside_sides(state, x, y):
    r = state["radius"] / CELL_SIZE
    return (r - EPSILON <= x + 0.5 <= state["x"] - r + EPSILON
            and r - EPSILON <= y + 0.5 <= state["y"] - r + EPSILON)


def _opening_at(state, x, y):
    key = (state["radius"], tuple(state["rectangles"]))
    if state.get("opening_cache_key") != key:
        state["opening_cache_key"] = key
        state["opening_cache"] = {}
    cache = state["opening_cache"]
    if (x, y) in cache:
        return cache[(x, y)]
    r = state["radius"] / CELL_SIZE
    result = any(x0 <= x + 0.5 - r + EPSILON
                 and x + 0.5 + r <= x1 + EPSILON
                 and y0 <= y + 0.5 - r + EPSILON
                 and y + 0.5 + r <= y1 + EPSILON
                 for x0, y0, x1, y1 in state["rectangles"])
    cache[(x, y)] = result
    return result


def is_free(state, x, y, z, ignore=None, columns=None):
    """Test a grain position; z is its bottom height in cell units."""
    if not _inside_sides(state, x, y) or z < -EPSILON or z > state["spawn_z"] + EPSILON:
        return False
    diameter = 2 * state["radius"] / CELL_SIZE
    plate = state["plate_height"] / CELL_SIZE
    if z < plate - EPSILON and z + diameter > plate + EPSILON and not _opening_at(state, x, y):
        return False
    if columns is None:
        columns = _index_sand(state["sand"])
    for nx, ny, nz in _neighbors(state, columns, x, y):
        if (nx, ny, nz) != ignore and (x - nx) ** 2 + (y - ny) ** 2 + (z - nz) ** 2 < diameter ** 2 - EPSILON:
            return False
    return True


def _fall_height(state, columns, x, y, z, ignore):
    """Lowest height reachable by a vertical fall, in cell units."""
    diameter = 2 * state["radius"] / CELL_SIZE
    plate = state["plate_height"] / CELL_SIZE
    height = 0.0
    if z >= plate - EPSILON and not _opening_at(state, x, y):
        height = plate
    for nx, ny, nz in _neighbors(state, columns, x, y):
        if (nx, ny, nz) == ignore or nz > z + EPSILON:
            continue
        horizontal_squared = (x - nx) ** 2 + (y - ny) ** 2
        if horizontal_squared < diameter ** 2 - EPSILON:
            contact = nz + math.sqrt(max(0.0, diameter ** 2 - horizontal_squared))
            if contact <= z + EPSILON:
                height = max(height, contact)
    return max(0.0, height)


def _can_slide(state, columns, x, y, z, dx, dy):
    nx, ny = x + dx, y + dy
    if not _inside_sides(state, nx, ny):
        return False
    diameter = 2 * state["radius"] / CELL_SIZE
    plate = state["plate_height"] / CELL_SIZE
    if z < plate - EPSILON and z + diameter > plate + EPSILON:
        r = state["radius"] / CELL_SIZE
        if not any(
            x0 <= min(x, nx) + 0.5 - r + EPSILON
            and max(x, nx) + 0.5 + r <= x1 + EPSILON
            and y0 <= min(y, ny) + 0.5 - r + EPSILON
            and max(y, ny) + 0.5 + r <= y1 + EPSILON
            for x0, y0, x1, y1 in state["rectangles"]
        ):
            return False
    for ox, oy, horizontal_squared in _slide_offsets(state["radius"], dx, dy):
        ax, ay = x + ox, y + oy
        for az in columns.get((ax, ay), ()):
            if (ax, ay, az) != (x, y, z) and horizontal_squared + (z - az) ** 2 < diameter ** 2 - EPSILON:
                return False
    return True


def release_grain(state, columns=None):
    # A distributed pour across the middle of the plate, rather than a fixed
    # nozzle, approximates sprinkling sand across the photographed model.
    z = state["spawn_z"]
    if columns is None:
        columns = _index_sand(state["sand"])
    for _ in range(32):
        x, y = state["rng"].choice(state["source"])
        if is_free(state, x, y, z, columns=columns):
            state["sand"].add((x, y, z))
            columns.setdefault((x, y), set()).add(z)
            state["released"] += 1
            return True
    available = [(x, y) for x, y in state["source"] if is_free(state, x, y, z, columns=columns)]
    if not available:
        return False
    x, y = state["rng"].choice(available)
    state["sand"].add((x, y, z))
    columns.setdefault((x, y), set()).add(z)
    state["released"] += 1
    return True


def step(state, columns=None):
    sand = state["sand"]
    sleeping = state["sleeping"]
    sleeping.intersection_update(sand)
    if columns is None:
        columns = _index_sand(sand)
    rng = state["rng"]
    ordered = list(sand - sleeping)
    rng.shuffle(ordered)
    ordered.sort(key=lambda position: position[2])
    moved = 0
    for x, y, z in ordered:
        bottom = _fall_height(state, columns, x, y, z, (x, y, z))
        target = (x, y, max(bottom, z - 1.0))
        if target[2] >= z - EPSILON:
            directions = list(DIAGONALS)
            rng.shuffle(directions)
            target = None
            resistance = ((x * 73856093 ^ y * 19349663 ^ int(z * 1000) * 83492791) % 10000) / 10000.0
            on_plate = (abs(z * CELL_SIZE - state["plate_height"]) <= EPSILON
                        and not _opening_at(state, x, y))
            if not on_plate and resistance < state["friction"]:
                sleeping.add((x, y, z))
                continue
            for dx, dy in directions:
                bottom = _fall_height(state, columns, x + dx, y + dy, z, (x, y, z))
                if bottom < z - EPSILON and _can_slide(state, columns, x, y, z, dx, dy):
                    target = (x + dx, y + dy, max(bottom, z - 1.0))
                    break
        if target is not None:
            sand.remove((x, y, z))
            columns[(x, y)].remove(z)
            sand.add(target)
            columns.setdefault((target[0], target[1]), set()).add(target[2])
            moved += 1
            # A moved grain can remove support or clear a neighboring slide.
            reach = int(math.ceil(2 * state["radius"] / CELL_SIZE)) + 1
            vertical_reach = 2 * state["radius"] / CELL_SIZE + 1
            for dx in range(-reach, reach + 1):
                for dy in range(-reach, reach + 1):
                    for nz in columns.get((x + dx, y + dy), ()):
                        if abs(nz - z) <= vertical_reach + EPSILON:
                            sleeping.discard((x + dx, y + dy, nz))
        else:
            sleeping.add((x, y, z))
    state["tick"] += 1
    return moved


def advance(state):
    if state["finished"]:
        return
    columns = _index_sand(state["sand"])
    for _ in range(STEPS_PER_SOLUTION):
        added = 0
        while added < DROP_RATE and state["released"] < state["limit"]:
            if not release_grain(state, columns):
                break
            added += 1
        state["blocked"] = 0 if added else state["blocked"] + 1
        moved = step(state, columns)
        state["stable"] = 0 if moved else state["stable"] + 1
        if (
            (state["released"] >= state["limit"] or state["blocked"] >= STABLE_STEPS)
            and state["stable"] >= STABLE_STEPS
        ):
            state["finished"] = True
            break


def status(state, running):
    below = sum(1 for _, _, z in state["sand"]
                if z * CELL_SIZE + 2 * state["radius"] <= state["plate_height"] + EPSILON)
    if state["finished"]:
        phase = "Finished" if state["released"] == state["limit"] else "Finished: source blocked"
    elif not running:
        phase = "Paused"
    elif state["released"] < state["limit"]:
        phase = "Pouring"
    else:
        phase = "Settling"
    return "{} | released {}/{} | below plate {} | on/above plate {}".format(
        phase, state["released"], state["limit"], below, len(state["sand"]) - below
    )


def make_geometry(state):
    scale = CELL_SIZE
    ox = -state["x"] * scale / 2.0
    oy = -state["y"] * scale / 2.0
    pz = state["plate_z"]
    plate_key = (state["x"], state["y"], pz, frozenset(state["holes"]),
                 tuple(state["rectangles"]))
    if state.get("plate_geometry_key") != plate_key:
        plate = rg.Mesh()

        def add_quad(x0, y0, x1, y1):
            start = plate.Vertices.Count
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                plate.Vertices.Add(ox + x * scale, oy + y * scale, (pz + 1) * scale)
            plate.Faces.AddFace(start, start + 1, start + 2, start + 3)

        active = {}
        for y in range(state["y"]):
            runs = []
            x = 0
            while x < state["x"]:
                if (x, y) in state["holes"]:
                    x += 1
                    continue
                start = x
                while x < state["x"] and (x, y) not in state["holes"]:
                    x += 1
                runs.append((start, x))
            current = set(runs)
            for run in set(active) - current:
                add_quad(run[0], active.pop(run), run[1], y)
            for run in runs:
                if run not in active:
                    active[run] = y
        for run, start_y in active.items():
            add_quad(run[0], start_y, run[1], state["y"])

        outlines = []
        for x0, y0, x1, y1 in [(0, 0, state["x"], state["y"])] + state["rectangles"]:
            points = [
                rg.Point3d(ox + x * scale, oy + y * scale, (pz + 1) * scale)
                for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
            ]
            outlines.append(rg.PolylineCurve(points))
        if plate.Faces.Count:
            plate.Normals.ComputeNormals()
            plate.Compact()
        state["plate_geometry_key"] = plate_key
        state["plate_geometry"] = (outlines, plate)

    outlines, plate = state["plate_geometry"]
    sand_key = (state["radius"], state["x"], state["y"], frozenset(state["sand"]))
    if state.get("sand_geometry_key") == sand_key:
        return outlines, plate, state["sand_geometry"]
    sand_mesh = rg.Mesh()
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    unit = 1.0 / math.sqrt(1.0 + phi * phi)
    vertices = ((-1, phi, 0), (1, phi, 0), (-1, -phi, 0), (1, -phi, 0),
                (0, -1, phi), (0, 1, phi), (0, -1, -phi), (0, 1, -phi),
                (phi, 0, -1), (phi, 0, 1), (-phi, 0, -1), (-phi, 0, 1))
    triangles = ((0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
                 (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
                 (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
                 (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1))
    radius = state["radius"]
    for x, y, z in state["sand"]:
        cx = ox + (x + 0.5) * scale
        cy = oy + (y + 0.5) * scale
        cz = z * scale + radius
        start = sand_mesh.Vertices.Count
        for vx, vy, vz in vertices:
            sand_mesh.Vertices.Add(cx + vx * unit * radius,
                                   cy + (phi * vy - vz) * unit * unit * radius,
                                   cz + (vy + phi * vz) * unit * unit * radius)
        for a, b, c in triangles:
            sand_mesh.Faces.AddFace(start + a, start + b, start + c)
    if sand_mesh.Faces.Count:
        sand_mesh.Normals.ComputeNormals()
        sand_mesh.Compact()
    state["sand_geometry_key"] = sand_key
    state["sand_geometry"] = sand_mesh
    return outlines, plate, sand_mesh




# ---------------------------------------------------------------------------
# Geometric piles below the plate
# ---------------------------------------------------------------------------

_BASE_ANGLE = 34.0
_MAX_ANGLE = 40.0
_MIN_ANGLE = 5.0

def repose_angle(friction):
    """Angle of repose: 5 degrees with no friction up to 40 degrees at full friction."""
    return _MIN_ANGLE + (_MAX_ANGLE - _MIN_ANGLE) * friction
_CORNER_SEGMENTS = 6
_TOP_ROUNDING_SEGMENTS = 10


def pile_profile(width, depth, height, slope):
    rounding = min(0.6 * min(width, depth), 1.5 * height / slope)
    profile = [(0.0, height)]
    for step in range(1, _TOP_ROUNDING_SEGMENTS + 1):
        t = step / float(_TOP_ROUNDING_SEGMENTS)
        profile.append((rounding * t, height - slope * rounding * t * t / 2.0))
    profile.append((height / slope + rounding / 2.0, 0.0))
    return profile


def profile_volume(width, depth, profile):
    corner_area = 2 * _CORNER_SEGMENTS * math.sin(math.pi / (2 * _CORNER_SEGMENTS))

    def area(spread):
        return width * depth + 2 * (width + depth) * spread + corner_area * spread * spread

    return sum((z0 - z1) * (area(r0) + 4 * area((r0 + r1) / 2.0) + area(r1)) / 6.0
               for (r0, z0), (r1, z1) in zip(profile, profile[1:]))


def pile_height(width, depth, volume, slope):
    low, high = 0.0, volume / (width * depth)
    for _ in range(60):
        height = (low + high) / 2.0
        estimated = profile_volume(width, depth, pile_profile(width, depth, height, slope))
        if estimated < volume:
            low = height
        else:
            high = height
    return (low + high) / 2.0


def make_pile(bounds, height, slope):
    x0, y0, x1, y1 = bounds
    corners = ((x1, y0), (x1, y1), (x0, y1), (x0, y0))
    profile = pile_profile(x1 - x0, y1 - y0, height, slope)
    mesh = rg.Mesh()
    for x, y in corners:
        mesh.Vertices.Add(x, y, height)
    rings = []
    for spread, z in profile[1:]:
        ring = []
        for index, (x, y) in enumerate(corners):
            for step in range(_CORNER_SEGMENTS + 1):
                angle = -math.pi / 2 + index * math.pi / 2 + step * math.pi / (2 * _CORNER_SEGMENTS)
                ring.append(mesh.Vertices.Count)
                mesh.Vertices.Add(x + spread * math.cos(angle), y + spread * math.sin(angle), z)
        rings.append(ring)
    bottom_center = mesh.Vertices.Count
    mesh.Vertices.Add((x0 + x1) / 2, (y0 + y1) / 2, 0.0)
    mesh.Faces.AddFace(0, 1, 2, 3)
    for index in range(4):
        first = index * (_CORNER_SEGMENTS + 1)
        next_first = ((index + 1) % 4) * (_CORNER_SEGMENTS + 1)
        for step in range(_CORNER_SEGMENTS):
            a, b = rings[0][first + step], rings[0][first + step + 1]
            mesh.Faces.AddFace(index, a, b)
        mesh.Faces.AddFace(index, rings[0][first + _CORNER_SEGMENTS],
                           rings[0][next_first], (index + 1) % 4)
    for upper, lower in zip(rings, rings[1:]):
        for index in range(len(upper)):
            following = (index + 1) % len(upper)
            mesh.Faces.AddFace(upper[index], lower[index], lower[following], upper[following])
    for index in range(len(rings[-1])):
        mesh.Faces.AddFace(bottom_center, rings[-1][(index + 1) % len(rings[-1])],
                           rings[-1][index])
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    brep = rg.Brep.CreateFromMesh(mesh, True)
    if brep is None or not brep.IsValid or not brep.IsSolid:
        raise RuntimeError("Could not create a closed pile from an opening.")
    return brep




# ---------------------------------------------------------------------------
# Sand remaining on the plate
# ---------------------------------------------------------------------------

_GRID_SPACING = 0.5
_SMOOTHING_PASSES = 8
_CREASE_THRESHOLD = 0.005
_SURFACE_TOLERANCE = 1e-6
_WALL_MARGIN = 2.0


def rectangle_bounds(curve, name):
    if not isinstance(curve, rg.Curve):
        raise TypeError("{} must be a Curve; use the Curve type hint.".format(name))
    box = curve.GetBoundingBox(True)
    values = (box.Min.X, box.Min.Y, box.Min.Z, box.Max.X, box.Max.Y, box.Max.Z)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("{} has invalid bounds.".format(name))
    x0, y0, z0, x1, y1, z1 = values
    if x1 <= x0 or y1 <= y0 or abs(z1 - z0) > _SURFACE_TOLERANCE:
        raise ValueError("{} must be a horizontal rectangle.".format(name))
    properties = rg.AreaMassProperties.Compute(curve)
    if properties is None or not math.isclose(
        properties.Area, (x1 - x0) * (y1 - y0), rel_tol=1e-6, abs_tol=_SURFACE_TOLERANCE
    ):
        raise ValueError("{} must be an axis-aligned rectangular outline.".format(name))
    return x0, y0, x1, y1, z0


def grid_coordinates(start, end, boundaries):
    anchors = sorted(set([start, end] + list(boundaries)))
    result = []
    for left, right in zip(anchors, anchors[1:]):
        count = max(1, int(math.ceil((right - left) / _GRID_SPACING)))
        result.extend(left + (right - left) * index / count for index in range(count))
    result.append(end)
    return result


def clip_polygon(polygon, bounds):
    for axis, edge, sign in ((0, bounds[0], 1), (0, bounds[2], -1),
                             (1, bounds[1], 1), (1, bounds[3], -1)):
        if not polygon:
            break
        clipped = []
        previous = polygon[-1]
        previous_inside = sign * (previous[axis] - edge) >= 0
        for current in polygon:
            inside = sign * (current[axis] - edge) >= 0
            if inside != previous_inside:
                fraction = (edge - previous[axis]) / (current[axis] - previous[axis])
                clipped.append(tuple(a + fraction * (b - a) for a, b in zip(previous, current)))
            if inside:
                clipped.append(current)
            previous, previous_inside = current, inside
        polygon = clipped
    return polygon


def vertex_index(mesh, vertices, x, y, z):
    key = (round(x, 9), round(y, 9), round(z, 9))
    if key not in vertices:
        vertices[key] = mesh.Vertices.Count
        mesh.Vertices.Add(*key)
    return vertices[key]


def limit_slope(heights, xs, ys, slope):
    """Cap the surface so neighbouring points never rise steeper than the repose slope."""
    limited = [row[:] for row in heights]
    rows, columns = len(ys), len(xs)
    for _ in range(60):
        changed = False
        for direction in (1, -1):
            row_order = range(rows) if direction == 1 else range(rows - 1, -1, -1)
            column_order = range(columns) if direction == 1 else range(columns - 1, -1, -1)
            for j in row_order:
                for i in column_order:
                    for nj in (j - 1, j, j + 1):
                        for ni in (i - 1, i, i + 1):
                            if (nj, ni) == (j, i) or not (0 <= nj < rows and 0 <= ni < columns):
                                continue
                            allowed = limited[nj][ni] + slope * math.hypot(
                                xs[i] - xs[ni], ys[j] - ys[nj])
                            if limited[j][i] > allowed + 1e-12:
                                limited[j][i] = allowed
                                changed = True
        if not changed:
            break
    return limited


def fit_volume(weights, xs, ys, triangles, areas, volume, angle):
    """Scale the sand up to the requested volume without exceeding the repose angle.

    When the slope limit saturates, extra sand spreads wider instead of steeper.
    """
    slope = math.tan(math.radians(angle))

    def evaluate(scale):
        heights = limit_slope([[value * scale for value in row] for row in weights],
                              xs, ys, slope)
        total = sum(area * sum(heights[y][x] for x, y in triangle) / 3.0
                    for area, triangle in zip(areas, triangles))
        return heights, total

    low = volume / sum(area * sum(weights[y][x] for x, y in triangle) / 3.0
                       for area, triangle in zip(areas, triangles))
    heights, total = evaluate(low)
    if total >= volume * (1.0 - 1e-6):
        return heights
    high = low
    for _ in range(14):
        low, high = high, high * 2.0
        heights, total = evaluate(high)
        if total >= volume:
            break
    else:
        return heights
    best = heights
    for _ in range(20):
        middle = (low + high) / 2.0
        heights, total = evaluate(middle)
        if total >= volume:
            high, best = middle, heights
        else:
            low = middle
    return best


def make_negative(plate, holes, volume, bounds, angle):
    x0, y0, x1, y1, z = plate
    xs = grid_coordinates(x0, x1, [value for hole in holes for value in (hole[0], hole[2])])
    ys = grid_coordinates(y0, y1, [value for hole in holes for value in (hole[1], hole[3])])
    width, depth = x1 - x0, y1 - y0
    center_x, center_y = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    depression_width = max(0.5, min(width, depth) * 0.06)

    weights = []
    for y in ys:
        row = []
        for x in xs:
            envelope = max(0.0, 1.0 - ((x - center_x) / (width / 2.0)) ** 2
                           - ((y - center_y) / (depth / 2.0)) ** 2)
            distance = min(
                math.hypot(max(hx0 - x, 0.0, x - hx1), max(hy0 - y, 0.0, y - hy1))
                for hx0, hy0, hx1, hy1, _ in holes
            )
            row.append(envelope * (1.0 - math.exp(-distance / depression_width)))
        weights.append(row)

    # Round only sharp creases: points whose value differs strongly from their
    # neighbours move partway to the neighbour average; gentle slopes are untouched.
    peak = max(max(row) for row in weights)
    threshold = peak * _CREASE_THRESHOLD
    for _ in range(_SMOOTHING_PASSES):
        relaxed = [row[:] for row in weights]
        for j in range(1, len(ys) - 1):
            for i in range(1, len(xs) - 1):
                average = (weights[j][i - 1] + weights[j][i + 1]
                           + weights[j - 1][i] + weights[j + 1][i]) / 4.0
                difference = average - weights[j][i]
                if abs(difference) > threshold and weights[j][i] > 0.0:
                    relaxed[j][i] = weights[j][i] + 0.5 * difference
        weights = relaxed
    new_peak = max(max(row) for row in weights)
    if new_peak > 0.0:
        weights = [[value * peak / new_peak for value in row] for row in weights]

    triangles = []
    triangle_areas = []
    weighted_volume = 0.0
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            cx, cy = (xs[i] + xs[i + 1]) / 2.0, (ys[j] + ys[j + 1]) / 2.0
            if any(hx0 < cx < hx1 and hy0 < cy < hy1 for hx0, hy0, hx1, hy1, _ in holes):
                continue
            area = (xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j]) / 2.0
            for triangle in (((i, j), (i + 1, j), (i + 1, j + 1)),
                             ((i, j), (i + 1, j + 1), (i, j + 1))):
                weight_sum = sum(weights[y][x] for x, y in triangle)
                if weight_sum > 0.0:
                    triangles.append(triangle)
                    triangle_areas.append(area)
                    weighted_volume += area * weight_sum / 3.0
    if weighted_volume <= 0.0:
        raise ValueError("Cannot create sand on this plate and opening layout.")

    weights = fit_volume(weights, xs, ys, triangles, triangle_areas, volume, angle)
    mesh = rg.Mesh()
    vertices = {}
    top_faces = []
    clipped_volume = 0.0
    for triangle in triangles:
        polygon = clip_polygon([(xs[i], ys[j], weights[j][i])
                                for i, j in triangle], bounds)
        for i in range(1, len(polygon) - 1):
            a, b, c = polygon[0], polygon[i], polygon[i + 1]
            area = abs((b[0] - a[0]) * (c[1] - a[1])
                       - (b[1] - a[1]) * (c[0] - a[0])) / 2.0
            if area <= 1e-15:
                continue
            indices = [vertex_index(mesh, vertices, x, y, z + height)
                       for x, y, height in (a, b, c)]
            mesh.Faces.AddFace(*indices)
            top_faces.append((indices, [(x, y) for x, y, _ in (a, b, c)]))
            clipped_volume += area * (a[2] + b[2] + c[2]) / 3.0
    if mesh.Faces.Count == 0:
        raise ValueError("No sand surface remains inside the walls.")

    # Close the solid: a flat bottom on the plate and walls along every open edge.
    directed = set()
    for indices, _ in top_faces:
        for k in range(3):
            directed.add((indices[k], indices[(k + 1) % 3]))
    for indices, flat in top_faces:
        bottom = [vertex_index(mesh, vertices, x, y, z) for x, y in flat]
        if len(set(bottom)) == 3:
            mesh.Faces.AddFace(bottom[0], bottom[2], bottom[1])
    for indices, flat in top_faces:
        for k in range(3):
            start, end = indices[k], indices[(k + 1) % 3]
            if (end, start) in directed:
                continue
            (ax, ay), (bx, by) = flat[k], flat[(k + 1) % 3]
            low_start = vertex_index(mesh, vertices, ax, ay, z)
            low_end = vertex_index(mesh, vertices, bx, by, z)
            if low_start != start and low_end != end:
                mesh.Faces.AddFace(start, low_start, low_end)
                mesh.Faces.AddFace(start, low_end, end)
            elif low_start != start:
                mesh.Faces.AddFace(start, low_start, end)
            elif low_end != end:
                mesh.Faces.AddFace(start, low_end, end)
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    return mesh, clipped_volume




# ---------------------------------------------------------------------------
# Walls, tight plate and confined piles
# ---------------------------------------------------------------------------

_WALL_TOLERANCE = 0.001
_WALL_THICKNESS = 0.2


def opening_bounds(curve, index):
    if not isinstance(curve, rg.Curve):
        raise TypeError("Opening {} must be a Curve; use the Curve type hint.".format(index))
    box = curve.GetBoundingBox(True)
    x0, y0, x1, y1 = box.Min.X, box.Min.Y, box.Max.X, box.Max.Y
    z0, z1 = box.Min.Z, box.Max.Z
    props = rg.AreaMassProperties.Compute(curve)
    if (not all(math.isfinite(v) for v in (x0, y0, x1, y1, z0, z1))
            or x1 <= x0 or y1 <= y0 or abs(z1 - z0) > 1e-6
            or props is None or not math.isclose(props.Area, (x1 - x0) * (y1 - y0),
                                                 rel_tol=1e-6, abs_tol=1e-6)):
        raise ValueError("Opening {} must be a horizontal axis-aligned rectangle.".format(index))
    return x0, y0, x1, y1, z0


def make_frame(bounds, holes, z, height):
    x0, y0, x1, y1 = bounds
    t = _WALL_THICKNESS
    inner = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    outer = ((x0 - t, y0 - t), (x1 + t, y0 - t), (x1 + t, y1 + t), (x0 - t, y1 + t))

    def make_walls(base):
        # Closed ring: inner face on the pile boundary, thickness added outward.
        walls = rg.Mesh()
        for x, y in inner + outer:
            walls.Vertices.Add(x, y, base)
            walls.Vertices.Add(x, y, base + height)
        for i in range(4):
            j = (i + 1) % 4
            for a, b in ((i, j), (4 + j, 4 + i)):
                walls.Faces.AddFace(2 * a, 2 * b, 2 * b + 1, 2 * a + 1)
            walls.Faces.AddFace(2 * i + 1, 2 * j + 1, 2 * (4 + j) + 1, 2 * (4 + i) + 1)
            walls.Faces.AddFace(2 * i, 2 * (4 + i), 2 * (4 + j), 2 * j)
        walls.Normals.ComputeNormals()
        walls.Compact()
        return walls

    ground_walls = make_walls(0.0)
    plate_walls = make_walls(z)
    xs = sorted(set([x0, x1] + [v for h in holes for v in (h[0], h[2])]))
    ys = sorted(set([y0, y1] + [v for h in holes for v in (h[1], h[3])]))
    plate = rg.Mesh()
    for left, right in zip(xs, xs[1:]):
        for bottom, top in zip(ys, ys[1:]):
            x, y = (left + right) / 2, (bottom + top) / 2
            if any(h[0] < x < h[2] and h[1] < y < h[3] for h in holes):
                continue
            start = plate.Vertices.Count
            for px, py in ((left, bottom), (right, bottom), (right, top), (left, top)):
                plate.Vertices.Add(px, py, z)
            plate.Faces.AddFace(start, start + 1, start + 2, start + 3)
    plate.Normals.ComputeNormals()
    plate.Compact()
    return ground_walls, plate_walls, plate


def volume_of(brep, index):
    properties = rg.VolumeMassProperties.Compute(brep)
    if properties is None or not math.isfinite(properties.Volume) or properties.Volume <= 0:
        raise ValueError("Cannot measure volume of pile {}.".format(index))
    return properties.Volume


def confine(pile, bounds, index):
    if isinstance(pile, Guid):
        import rhinoscriptsyntax as rs
        reference = pile
        pile = rs.coercebrep(reference)
        if pile is None:
            raise ValueError(
                "Pile {} is a Guid that cannot be resolved to a Brep. "
                "Set the Piles input to List Access with a Brep type hint, "
                "and connect the geometric model's Cones output.".format(index)
            )
    if not isinstance(pile, rg.Brep):
        raise TypeError(
            "Pile {} has type {}, not Brep. Connect the geometric model's "
            "individual Cones output to Piles; set Piles to List Access and "
            "the Brep type hint.".format(index, type(pile).__name__)
        )
    if not pile.IsValid:
        raise ValueError("Pile {} is an invalid Brep. Recompute the geometric pile component.".format(index))
    if not pile.IsSolid:
        raise ValueError("Pile {} is an open Brep, not a closed solid. "
                         "Connect the geometric model's individual Cones output.".format(index))
    original_volume = volume_of(pile, index)
    box = pile.GetBoundingBox(True)
    if abs(box.Min.Z) > _WALL_TOLERANCE:
        raise ValueError("Pile {} must rest on the Z=0 ground.".format(index))
    if (box.Min.X >= bounds[0] and box.Max.X <= bounds[2]
            and box.Min.Y >= bounds[1] and box.Max.Y <= bounds[3]):
        return pile, False
    margin = max(1.0, _WALL_TOLERANCE * 10)
    clip_box = rg.BoundingBox(rg.Point3d(bounds[0], bounds[1], -margin),
                              rg.Point3d(bounds[2], bounds[3], box.Max.Z + margin))
    cutter = rg.Brep.CreateFromBox(clip_box)
    if cutter is None or not cutter.IsSolid:
        raise RuntimeError("Could not create the wall clipping box.")
    pieces = rg.Brep.CreateBooleanIntersection(pile, cutter, _WALL_TOLERANCE)
    if not pieces or len(pieces) != 1 or not pieces[0].IsValid or not pieces[0].IsSolid:
        raise RuntimeError("Could not confine pile {}; try a different Volume.".format(index))
    result = pieces[0]
    ratio = original_volume / volume_of(result, index)
    if not result.Transform(rg.Transform.Scale(rg.Plane.WorldXY, 1.0, 1.0, ratio)):
        raise RuntimeError("Could not restore the volume of pile {}.".format(index))
    if not math.isclose(volume_of(result, index), original_volume, rel_tol=1e-5, abs_tol=1e-8):
        raise RuntimeError("Pile {} did not retain its volume.".format(index))
    return result, True


# ---------------------------------------------------------------------------
# Component entry points
# ---------------------------------------------------------------------------

def build_piles(outlines, total_volume, friction, guid):
    if outlines is None or len(outlines) != 16:
        raise ValueError("Expected the plate outline plus 15 opening outlines.")
    if not math.isfinite(total_volume) or total_volume <= 0:
        raise ValueError("Volume must be positive and finite.")
    if not math.isfinite(friction) or not 0.0 <= friction <= 1.0:
        raise ValueError("Friction must be between 0 and 1.")

    areas = []
    bounds_list = []
    plate_height = None
    for index, curve in enumerate(outlines[1:], 1):
        properties = rg.AreaMassProperties.Compute(curve)
        if properties is None or not math.isfinite(properties.Area) or properties.Area <= 0:
            raise ValueError("Could not measure the area of opening {}.".format(index))
        point = properties.Centroid
        box = curve.GetBoundingBox(True)
        x0, y0, x1, y1 = box.Min.X, box.Min.Y, box.Max.X, box.Max.Y
        if (x1 <= x0 or y1 <= y0 or abs(box.Max.Z - box.Min.Z) > 1e-6
                or not math.isclose(properties.Area, (x1 - x0) * (y1 - y0),
                                    rel_tol=1e-6, abs_tol=1e-6)):
            raise ValueError("Opening {} must be a horizontal axis-aligned rectangle.".format(index))
        if not math.isfinite(point.Z) or point.Z <= 0:
            raise ValueError("Opening heights must be finite and above the Z=0 floor.")
        if plate_height is None:
            plate_height = point.Z
        elif not math.isclose(point.Z, plate_height, rel_tol=0.0, abs_tol=1e-6):
            raise ValueError("All openings must be at the same plate height.")
        areas.append(properties.Area)
        bounds_list.append((x0, y0, x1, y1))

    volumes = [total_volume * area / sum(areas) for area in areas]
    angles = [repose_angle(friction)] * len(areas)
    heights = [pile_height(x1 - x0, y1 - y0, volume, math.tan(math.radians(angle)))
               for (x0, y0, x1, y1), volume, angle in zip(bounds_list, volumes, angles)]

    cache_key = "assignment-03-piles-{}".format(guid)
    signature = ("rounded-flat-piles-v3", tuple(bounds_list), tuple(volumes), tuple(angles))
    cached = sc.sticky.get(cache_key)
    if cached is None or cached["signature"] != signature:
        cones = [make_pile(bounds, height, math.tan(math.radians(angle)))
                 for bounds, height, angle in zip(bounds_list, heights, angles)]
        union = rg.Brep.CreateBooleanUnion(cones, 0.001)
        piles = [brep for brep in union if brep is not None] if union else []
        if piles:
            union_status = "Solid union succeeded: {} Brep(s) from {} pile(s).".format(
                len(piles), len(cones))
        else:
            piles = cones
            union_status = "Warning: solid union failed; returning {} individual pile(s).".format(
                len(cones))
        cached = {"signature": signature, "cones": cones, "piles": piles,
                  "union_status": union_status}
        sc.sticky[cache_key] = cached
    message = "{} | total input volume {:.3f}".format(cached["union_status"], total_volume)
    if max(heights) > plate_height:
        message += " | Warning: some piles extend above the plate."
    points = [rg.Point3d((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0, 0.0) for b in bounds_list]
    return points, cached["cones"], cached["piles"], message


def build_negative(outlines, total_volume, friction, guid):
    plate = rectangle_bounds(outlines[0], "Plate outline")
    holes = [rectangle_bounds(curve, "Opening {}".format(index))
             for index, curve in enumerate(outlines[1:], 1)]
    plate_area = (plate[2] - plate[0]) * (plate[3] - plate[1])
    for index, hole in enumerate(holes):
        if (abs(hole[4] - plate[4]) > _SURFACE_TOLERANCE
                or hole[0] < plate[0] or hole[1] < plate[1]
                or hole[2] > plate[2] or hole[3] > plate[3]):
            raise ValueError("All openings must be inside and at the height of the plate.")
        for other in holes[:index]:
            if (hole[0] < other[2] and hole[2] > other[0]
                    and hole[1] < other[3] and hole[3] > other[1]):
                raise ValueError("Openings must not overlap.")
    open_area = sum((hole[2] - hole[0]) * (hole[3] - hole[1]) for hole in holes)
    if open_area >= plate_area:
        raise ValueError("The openings must leave some plate area for sand.")
    estimated_volume = total_volume * (1.0 - open_area / plate_area)
    wall_bounds = (min(h[0] for h in holes) - _WALL_MARGIN,
                   min(h[1] for h in holes) - _WALL_MARGIN,
                   max(h[2] for h in holes) + _WALL_MARGIN,
                   max(h[3] for h in holes) + _WALL_MARGIN)
    signature = ("wall-clipped-solid-creases-v6", plate, tuple(holes),
                 estimated_volume, wall_bounds, friction)
    cache_key = "assignment-03-negative-{}".format(guid)
    cached = sc.sticky.get(cache_key)
    if cached is None or cached["signature"] != signature:
        mesh, clipped_volume = make_negative(plate, holes, estimated_volume, wall_bounds,
                                              repose_angle(friction))
        cached = {"signature": signature, "mesh": mesh, "volume": clipped_volume}
        sc.sticky[cache_key] = cached
    return cached["mesh"], cached["volume"]


def build_walls(outlines, piles, wall_height, guid):
    holes = [opening_bounds(curve, index) for index, curve in enumerate(outlines[1:], 1)]
    plate_z = holes[0][4]
    if plate_z <= 0 or any(abs(h[4] - plate_z) > 1e-6 for h in holes):
        raise ValueError("All openings must be at the same positive plate height.")
    height = plate_z if wall_height is None else float(wall_height)
    if not math.isfinite(height) or height <= 0:
        raise ValueError("WallHeight must be a positive, finite height for each wall set.")
    bounds = (min(h[0] for h in holes) - _WALL_MARGIN, min(h[1] for h in holes) - _WALL_MARGIN,
              max(h[2] for h in holes) + _WALL_MARGIN, max(h[3] for h in holes) + _WALL_MARGIN)

    key = "assignment-03-walls-{}".format(guid)
    cached = sc.sticky.get(key)
    if (cached is None or cached.get("version") != 3
            or any(isinstance(pile, Guid) for pile in piles)
            or cached["holes"] != tuple(holes) or cached["height"] != height
            or any(a is not b for a, b in zip(cached["input_piles"], piles))):
        confined = []
        changed = 0
        for index, pile in enumerate(piles, 1):
            result, clipped = confine(pile, bounds, index)
            confined.append(result)
            changed += int(clipped)
        ground_walls, plate_walls, plate = make_frame(bounds, holes, plate_z, height)
        cached = {"version": 3, "holes": tuple(holes), "height": height,
                  "input_piles": tuple(piles), "piles": confined,
                  "ground_walls": ground_walls, "plate_walls": plate_walls,
                  "plate": plate, "changed": changed}
        sc.sticky[key] = cached

    note = "{} of 15 piles confined; individual volumes preserved.".format(cached["changed"])
    if height < plate_z - _WALL_TOLERANCE:
        note += " Warning: a gap separates the two wall sets."
    elif height > plate_z + _WALL_TOLERANCE:
        note += " Warning: the two wall sets overlap."
    if any(pile.GetBoundingBox(True).Max.Z > height for pile in cached["piles"]):
        note += " Warning: some piles extend above the ground walls."
    if any(pile.GetBoundingBox(True).Max.Z > plate_z for pile in cached["piles"]):
        note += " Warning: some piles extend above the plate."
    return cached, note


def run_simulation(guid, size_x, size_y, plate_height, spawn_height, grains, running,
                   reset, seed, radius, friction):
    height_cells(plate_height, spawn_height)
    key = "assignment-03-sand-{}".format(guid)
    state = sc.sticky.get(key)
    config = (STATE_VERSION, size_x, size_y, plate_height, spawn_height, grains, seed,
              radius, friction)
    if state is None or state["config"] != config:
        state = new_state(size_x, size_y, plate_height, spawn_height, grains, seed,
                          radius, friction)
    if reset and not state["was_reset"]:
        state = new_state(size_x, size_y, plate_height, spawn_height, grains, seed,
                          radius, friction)
    state["was_reset"] = reset
    if running and not reset:
        advance(state)
    sc.sticky[key] = state
    outlines, plate, sand = make_geometry(state)
    return outlines, plate, sand, status(state, running and not reset)


def _value(value, default, cast):
    return default if value is None else cast(value)


def _component_role():
    names = {parameter.NickName for parameter in ghenv.Component.Params.Input}
    if "X" in names:
        return "simulation"
    if "Piles" in names:
        return "walls"
    if "Friction" in names:
        outputs = {parameter.NickName for parameter in ghenv.Component.Params.Output}
        return "negative" if "Negative" in outputs else "piles"
    if "Volume" in names:
        return "negative"
    raise ValueError(
        "Cannot tell which component this is. Inputs must be named as in the "
        "README (X/Y..., Outlines/Volume/Friction, Outlines/Volume, or Outlines/Piles/WallHeight)."
    )


def _require_outlines(outlines):
    if outlines is None or len(outlines) != 16:
        raise ValueError("Connect all 16 Outlines with List Access and a Curve type hint.")
    for index, curve in enumerate(outlines):
        if not isinstance(curve, rg.Curve):
            raise TypeError("Outline {} is not a curve; set the Outlines type hint to Curve."
                            .format(index))


# One file serves all four Grasshopper components; the role is read from the
# component's input names, so the existing wiring stays unchanged.
_guid = ghenv.Component.InstanceGuid
_role = _component_role()

if _role == "simulation":
    _running = bool(Run) and not bool(Reset)
    Outlines, Plate, Sand, Status = run_simulation(
        _guid,
        _value(X, 48, int), _value(Y, 32, int),
        _value(PlateHeight, 10.0, float), _value(SpawnHeight, 20.0, float),
        _value(N, 2000, int), _running, bool(Reset),
        _value(Seed, 1, int), _value(Radius, 0.25, float), _value(Friction, 0.0, float),
    )
elif _role == "piles":
    _require_outlines(Outlines)
    Points, Cones, Piles, Status = build_piles(
        Outlines, _value(Volume, 300.0, float), _value(Friction, 0.0, float), _guid)
elif _role == "negative":
    _require_outlines(Outlines)
    _total = _value(Volume, 300.0, float)
    if not math.isfinite(_total) or _total <= 0:
        raise ValueError("Volume must be positive and finite.")
    _friction = _value(globals().get("Friction"), 1.0, float)
    if not math.isfinite(_friction) or not 0.0 <= _friction <= 1.0:
        raise ValueError("Friction must be between 0 and 1.")
    Negative, NegativeVolume = build_negative(Outlines, _total, _friction, _guid)
    Status = "Estimated sand on plate: {:.3f} cubic model units".format(NegativeVolume)
else:
    _require_outlines(Outlines)
    if Piles is None or len(Piles) != 15:
        raise ValueError("Connect all 15 individual Cones using List Access and a Brep type hint.")
    _walls, Status = build_walls(Outlines, Piles, WallHeight, _guid)
    GroundWalls = _walls["ground_walls"]
    PlateWalls = _walls["plate_walls"]
    Walls = [GroundWalls, PlateWalls]
    TightPlate = _walls["plate"]
    ConfinedPiles = _walls["piles"]


