"""Lahar inundation zones after LaharZ (Schilling, 1998; Blair, 2024).

A package of its own: it takes arrays and plain numbers, uses only NumPy and Numba, and
imports nothing else from titan3d. Row 0 is the northern row, as in LaharZ; NaN marks
gaps in the terrain.

Derived from LaharZ 2.1.4 by Keith Blair, Apache License 2.0, and changed for titan3d:
see ``LICENSE-LAHARZ.txt``.
"""
