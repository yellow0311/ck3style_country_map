"""Recenter polygon-bearing prefecture/commandery labels to their polylabel visual centers.

Also automatically keeps labels inside capital-hosting polygons clear of capital stars.
"""

import json
import math
from pathlib import Path

from shapely.algorithms.polylabel import polylabel
from shapely.geometry import Point, Polygon


ROOT = Path(__file__).resolve().parents[1]

# (dataset_id, tier, west, north, lon_scale, lat_scale, capitals[(lon, lat)])
DATASETS = [
    ('han-140', 'city', 62.0, 57.0, 14.0, 17.0, [(112.454, 34.620)]),
    ('sanguo-262', 'city', 62.0, 57.0, 14.0, 17.0, [(112.454, 34.620), (104.066, 30.659), (118.780, 32.042)]),
    ('sui-612', 'province', 62.0, 57.0, 14.0, 17.0, [(108.940, 34.265)]),
    ('tang-741', 'city', 62.0, 57.0, 14.0, 17.0, [(108.940, 34.265)]),
    ('song-1111', 'city', 62.0, 57.0, 14.0, 17.0, [
        (114.307, 34.797), (119.380, 43.980), (106.278, 38.466), (100.165, 25.695),
    ]),
    ('song-1208', 'city', 62.0, 57.0, 14.0, 17.0, [
        (120.155, 30.274), (116.360, 39.880), (106.278, 38.466), (100.165, 25.695),
        (75.300, 42.750), (102.840, 47.200),
    ]),
]


def decode_ring(text):
    pts = []
    i = x = y = 0
    n = len(text)
    while i < n:
        for axis in (0, 1):
            shift = result = 0
            while True:
                b = ord(text[i]) - 63
                i += 1
                result |= (b & 31) << shift
                shift += 5
                if b < 32:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if axis == 0:
                x += delta
            else:
                y += delta
        pts.append((x / 1000.0, y / 1000.0))
    return pts


def largest_polygon(encoded):
    best = None
    for part in encoded.split('!'):
        if not part:
            continue
        ring = decode_ring(part)
        if len(ring) >= 3:
            ring.append(ring[0])
            p = Polygon(ring)
            if not p.is_valid:
                p = p.buffer(0)
            if p.geom_type == 'MultiPolygon':
                p = max(p.geoms, key=lambda g: g.area)
            if p.area > (best.area if best else 0):
                best = p
    return best


def pick_label_point(poly, cap_pts):
    center = polylabel(poly, tolerance=0.2)
    # Check if any capital star is very close to the polylabel center
    close_caps = [cp for cp in cap_pts if cp.distance(center) < 11.0]
    if not close_caps:
        return center
    cap = close_caps[0]
    best_pt = center
    best_score = -1.0
    # Sample interior points around the capital (preferring north/above capital, y < cap.y)
    for radius in (8.0, 11.0, 14.0, 18.0, 22.0):
        for deg in range(0, 360, 15):
            rad = math.radians(deg)
            cand = Point(cap.x + radius * math.cos(rad), cap.y + radius * math.sin(rad))
            if not poly.covers(cand):
                continue
            d_edge = poly.exterior.distance(cand)
            d_cap = cand.distance(cap)
            # Small preference for placing slightly north of capital (smaller y)
            north_bonus = 0.8 if cand.y < cap.y else 0.0
            score = min(d_edge * 1.4, d_cap) + north_bonus
            if score > best_score:
                best_score = score
                best_pt = cand
    return best_pt


def main():
    for ds, tier, west, north, lon_scale, lat_scale, caps in DATASETS:
        path = ROOT / f'dist/data/{ds}/admin-boundaries.json'
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        cap_pts = [Point((lon - west) * lon_scale, (north - lat) * lat_scale) for lon, lat in caps]
        moved = 0
        total = 0
        for rec in data.get(tier, []):
            if 'g' not in rec or rec.get('seat'):
                continue
            poly = largest_polygon(rec['g'])
            if poly is None or poly.is_empty:
                continue
            total += 1
            pt = pick_label_point(poly, cap_pts)
            nx, ny = round(pt.x, 3), round(pt.y, 3)
            if abs(nx - rec['x']) > 0.05 or abs(ny - rec['y']) > 0.05:
                moved += 1
            rec['x'], rec['y'] = nx, ny
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        print(f'{ds:12s} ({tier:8s}): recentered {moved:3d}/{total:3d} polygon labels')


if __name__ == '__main__':
    main()
