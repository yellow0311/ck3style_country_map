"""Eliminate city-vs-county and province-vs-city ghost double-lines in modern China's admin-boundaries.json.

Rebuilds each city's geometry directly from the exact union of its counties, and each province's
geometry directly from the exact union of its cities and direct counties, preserving any valid
unmapped enclaves/islands so all three tiers share 100% identical boundary vertices.
"""

import json
from collections import defaultdict
from pathlib import Path

from shapely import set_precision, union_all
from shapely.geometry import Polygon

from prepare_qing_1820 import encode_area, polygonal, polygons
from recenter_labels import decode_ring


ROOT = Path(__file__).resolve().parents[1]
GRID = 0.001


def decode_geom(encoded):
    polys = []
    for part in encoded.split('!'):
        if not part:
            continue
        ring = decode_ring(part)
        if len(ring) >= 3:
            ring.append(ring[0])
            p = Polygon(ring)
            if not p.is_valid:
                p = p.buffer(0)
            if not p.is_empty:
                polys.append(p)
    return polygonal(union_all(polys, grid_size=GRID)) if polys else Polygon()


def _strip_seam_holes(geom, min_hole_area=2.0):
    """Drop microscopic seam slits created when unioning adjacent children while keeping real enclaves."""
    cleaned = []
    for p in polygons(geom):
        kept_holes = [r for r in p.interiors if Polygon(r).area >= min_hole_area]
        cleaned.append(Polygon(p.exterior, kept_holes))
    return polygonal(union_all(cleaned, grid_size=GRID)) if cleaned else geom


def rebuild_parent(orig_geom, child_geoms, other_geoms_union=None):
    merged = polygonal(union_all(child_geoms, grid_size=GRID))
    if merged.is_empty:
        return orig_geom
    merged = _strip_seam_holes(merged)
    # Keep only genuinely unmapped large islands/territories (area >= 8) that aren't claimed by peers
    extras = []
    diff = polygonal(orig_geom.difference(merged.buffer(0.35)))
    for part in polygons(diff):
        if part.area >= 8.0:
            if other_geoms_union is None or part.difference(other_geoms_union).area > part.area * 0.5:
                extras.append(part)
    if extras:
        merged = _strip_seam_holes(polygonal(union_all([merged, *extras], grid_size=GRID)))
    return polygonal(set_precision(merged, GRID))


def main():
    path = ROOT / 'dist/data/admin-boundaries.json'
    direct_path = ROOT / 'dist/data/direct-counties.json'
    data = json.loads(path.read_text(encoding='utf-8'))

    direct_geoms = []
    if direct_path.exists():
        dc_data = json.loads(direct_path.read_text(encoding='utf-8'))
        for rec in dc_data if isinstance(dc_data, list) else dc_data.get('county', []):
            if 'g' in rec:
                direct_geoms.append(decode_geom(rec['g']))
    direct_union = polygonal(union_all(direct_geoms, grid_size=GRID)) if direct_geoms else None

    # Decode all counties once
    counties_by_parent = defaultdict(list)
    for rec in data['county']:
        if 'g' in rec:
            counties_by_parent[rec['p']].append(decode_geom(rec['g']))

    # 1. Rebuild every city that has county polygons from exact union(counties)
    city_geoms = {}
    cities_by_prov = defaultdict(list)
    updated_cities = 0
    for city in data['city']:
        if 'g' not in city:
            continue
        orig = decode_geom(city['g'])
        children = counties_by_parent.get(city['id'], [])
        if children:
            new_geom = rebuild_parent(orig, children, direct_union)
            city['g'] = encode_area(new_geom)
            city['b'] = [round(v, 3) for v in new_geom.bounds]
            city_geoms[city['id']] = new_geom
            updated_cities += 1
        else:
            city_geoms[city['id']] = orig
        cities_by_prov[city['p']].append(city_geoms[city['id']])

    # 2. Rebuild every province that has city/direct-county polygons from exact union(children)
    updated_provs = 0
    for prov in data['province']:
        if 'g' not in prov:
            continue
        orig = decode_geom(prov['g'])
        children = list(cities_by_prov.get(prov['id'], [])) + list(counties_by_parent.get(prov['id'], []))
        if children:
            new_geom = rebuild_parent(orig, children)
            prov['g'] = encode_area(new_geom)
            prov['b'] = [round(v, 3) for v in new_geom.bounds]
            updated_provs += 1

    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'Rebuilt {updated_cities} cities and {updated_provs} provinces; '
          f'file size = {path.stat().st_size / 1024 / 1024:.2f} MB')


if __name__ == '__main__':
    main()
