# Assignment 3: sand through a perforated plate

All code lives in [assignment_03_final.py](assignment_03_final.py). Open
`assignment-03.gh` in Rhino 8 Grasshopper (Save the file in this folder) and use
four **Python 3 Script** components. Each one contains only this loader, and
the file decides what to run from the component's input names:

```python
import os

document = ghenv.Component.OnPingDocument()
if document is None or not document.FilePath:
    raise ValueError("Save the Grasshopper file in the assignments folder first.")

path = os.path.join(os.path.dirname(document.FilePath), "assignment_03_final.py")

with open(path, "rb") as source:
    exec(compile(source.read(), path, "exec"))
```

| Component | Inputs (exact names, type hints) | Outputs |
| --- | --- | --- |
| 1. Simulation | X, Y, PlateHeight, SpawnHeight, N, Run, Reset, Seed, Radius, Friction | Outlines, Plate, Sand, Status |
| 2. Plate and side walls | Outlines (List, Curve), Piles (List, Brep; the 15 individual Cones), WallHeight | Walls, GroundWalls, PlateWalls, TightPlate, ConfinedPiles, Status |
| 3. Piles on the ground | Outlines (List, Curve), Volume, Friction | Points, Cones, Piles, Status |
| 4. Sand on the plate | Outlines (List, Curve), Volume, Friction | Negative, NegativeVolume, Status |

Component 4 is told apart from 3 by having an output called `Negative`.

## Behaviour

- **Simulation:** drives a timer; press Reset after changing code. Outlines
  hold the plate and 15 openings, which feed components 2 to 4.
- **Angle of repose:** `Friction` 0 gives 5 degrees, 1 gives 40 degrees, linear
  in between. It applies to the piles on the ground and the sand on the plate.
- **Saturation:** more volume never steepens a pile past its angle. Ground
  piles get wider; the sand on the plate stops growing once it is full
  (`NegativeVolume` then stays constant).
- **Walls:** a thin wall from the ground and one from the plate, both of
  height `WallHeight`; sand, piles and plate outside them are trimmed
  (`ConfinedPiles`, `TightPlate`).
- Piles have rounded tops and the plate sand is smoothed along creases.

Tests use mocked Rhino geometry:
`python -m unittest discover -s tests -p 'test_assignment_03*.py'`.
