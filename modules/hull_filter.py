#!/usr/bin/env python3

# Investment Portfolio Optimizer
# Copyright (C) 2024  Vladimir Looze
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# it at your option any later version. See LICENSE.
"""
Numpy/scipy equivalent of data_filter.multilayer_convex_hull.

Semantics preserved from the pyhull version:
  * for each layer: if 3 or fewer points remain — all remaining points are
    appended to the layers result and the loop breaks, but the remaining
    points list is NOT emptied (edge filter still sees them, duplicates
    are possible);
  * layer points are collected in ascending vertex index order
    (pyhull returned a set of facet endpoints, iterating a set of small
    ints yields ascending order in practice);
  * edge points are taken from what is left after layer peeling,
    in original insertion order.
"""

import numpy
from scipy.spatial import ConvexHull, QhullError


def multilayer_hull_indices(xy: numpy.ndarray, num_assets: numpy.ndarray,
                            hull_layers: int, edge_layers: int) -> list[int]:
    """xy: (m, 2) float64 points (x, y). num_assets: (m,) nonzero weight count.
    Returns indices into the input arrays, in the same order the pyhull
    pipeline would have produced them."""
    remaining = numpy.arange(xy.shape[0], dtype=numpy.int64)
    kept: list[int] = []
    if hull_layers > 0:
        for _ in range(hull_layers):
            if remaining.size <= 3:
                kept.extend(remaining.tolist())
                # scalar version breaks WITHOUT removing the points:
                # the edge filter below still sees them (duplicates possible)
                break
            hull_points = xy[remaining]
            try:
                hull = ConvexHull(hull_points)
            except QhullError:
                # degenerate input (collinear/duplicate heavy) — joggle,
                # closest behavior to what older Qhull tolerated
                hull = ConvexHull(hull_points, qhull_options='QJ')
            vertices = sorted({int(v) for v in hull.vertices})
            removed = numpy.zeros(remaining.size, dtype=bool)
            removed[vertices] = True
            kept.extend(remaining[vertices].tolist())
            remaining = remaining[~removed]
    else:
        # hull_layers == 0: scalar version returns ALL points as the layer result,
        # and edge points are then appended again (duplicated)
        kept.extend(remaining.tolist())
    if edge_layers > 0:
        edge_mask = num_assets[remaining] <= edge_layers
        kept.extend(remaining[edge_mask].tolist())
    return kept
