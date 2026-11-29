"""Fill all missing counties/cities in dist/data/china-boundaries/*.json (WGS-84) and eliminate overlaps.

Missing counties in china-boundaries/*.json previously fell back to GCJ-02 polygons in
admin-boundaries.json when zoom >= 3.4, causing ~500m shifted ghost outlines over WGS-84 neighbors.
"""

import json
import math
from collections import defaultdict
from pathlib import Path

from shapely import STRtree, difference, intersection, set_precision, transform, union_all
from shapely.geometry import Polygon

from prepare_qing_1820 import encode_area, polygonal, polygons
from recenter_labels import decode_ring
from song_1208_topology import partition


ROOT = Path(__file__).resolve().parents[1]
GRID = 0.001
WEST, NORTH, LON_SCALE, LAT_SCALE = 73.0, 54.0, 14.0, 17.0


def _transform_lat(x, y):
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x, y):
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lon, lat):
    a = 6378245.0
    ee = 0.00669342162296594323
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1.0 - ee * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1.0 - ee)) / (magic * sqrtmagic) * math.pi)
    dlon = (dlon * 180.0) / (a / sqrtmagic * math.cos(radlat) * math.pi)
    return lon + dlon, lat + dlat


def gcj02_to_wgs84(lon, lat):
    """Iterative inverse of GCJ-02 -> WGS-84 (< 1m accuracy)."""
    wlon, wlat = lon, lat
    for _ in range(4):
        glon, glat = wgs84_to_gcj02(wlon, wlat)
        wlon -= (glon - lon)
        wlat -= (glat - lat)
    return wlon, wlat


def gcj_proj_to_wgs_proj(geom):
    def fn(xs, ys):
        out_x, out_y = [], []
        for px, py in zip(xs, ys):
            lon = px / LON_SCALE + WEST
            lat = NORTH - py / LAT_SCALE
            wlon, wlat = gcj02_to_wgs84(lon, lat)
            out_x.append((wlon - WEST) * LON_SCALE)
            out_y.append((NORTH - wlat) * LAT_SCALE)
        return out_x, out_y
    return polygonal(set_precision(transform(geom, fn, interleaved=False), GRID))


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


def main():
    base = json.loads((ROOT / 'dist/data/admin-boundaries.json').read_text(encoding='utf-8'))
    cb_dir = ROOT / 'dist/data/china-boundaries'
    managed_path = ROOT / 'dist/data/managed-districts.json'
    managed_detail = set()
    if managed_path.exists():
        md = json.loads(managed_path.read_text(encoding='utf-8'))
        for row in md.get('boundaries', {}).get('detail', []):
            managed_detail.add(row[0])

    # Load overview provinces (WGS-84) so direct municipalities (11/12/31/50) have parent shapes
    ov = json.loads((cb_dir / 'overview.json').read_text(encoding='utf-8'))
    ov_provs = {row[0]: decode_geom(row[1]) for row in ov.get('provinces', [])}

    base_cities_by_prov = defaultdict(list)
    for c in base['city']:
        if 'g' in c:
            base_cities_by_prov[c['p']].append(c)
    base_counties_by_prov = defaultdict(list)
    for c in base['county']:
        if 'g' in c:
            base_counties_by_prov[c['id'][:2] + '0000'].append(c)

    total_added = 0
    total_deoverlapped = 0

    for fp in sorted(cb_dir.glob('[0-9]*.json')):
        prov_id = fp.stem
        entries = json.loads(fp.read_text(encoding='utf-8'))
        geoms = {code: decode_geom(g) for code, g, _ in entries}
        order = [code for code, _, _ in entries]
        changed = False

        # 1. Add any missing cities (e.g. 舟山市, 三沙市) via GCJ-02 -> WGS-84
        for c in base_cities_by_prov.get(prov_id, []):
            cid = c['id']
            if cid not in geoms and cid not in managed_detail:
                geoms[cid] = gcj_proj_to_wgs_proj(decode_geom(c['g']))
                order.append(cid)
                total_added += 1
                changed = True

        # 2. Group missing counties by parent (city_id or prov_id for direct municipalities)
        missing_by_parent = defaultdict(list)
        for c in base_counties_by_prov.get(prov_id, []):
            cid = c['id']
            if cid not in geoms and cid not in managed_detail:
                missing_by_parent[c['p']].append(c)

        for parent_id, missing_list in missing_by_parent.items():
            # Convert all missing counties in this parent from GCJ-02 -> WGS-84
            converted = {c['id']: gcj_proj_to_wgs_proj(decode_geom(c['g'])) for c in missing_list}
            parent_geom = geoms.get(parent_id) or ov_provs.get(parent_id)
            # Existing WGS-84 sibling counties under this parent
            sibling_ids = [
                c['id'] for c in base_counties_by_prov.get(prov_id, [])
                if c['p'] == parent_id and c['id'] in geoms
            ]
            sib_union = polygonal(union_all([geoms[s] for s in sibling_ids], grid_size=GRID)) if sibling_ids else Polygon()

            if parent_geom is not None and not parent_geom.is_empty:
                hole = polygonal(difference(parent_geom, sib_union, grid_size=GRID)) if not sib_union.is_empty else parent_geom
                # Check how well the hole covers the converted missing counties
                conv_union = polygonal(union_all(list(converted.values()), grid_size=GRID))
                overlap_ratio = hole.intersection(conv_union).area / max(conv_union.area, 1e-6)
                if overlap_ratio > 0.65 and not hole.is_empty:
                    # Partition the exact WGS-84 hole cleanly among the missing counties!
                    if len(converted) == 1:
                        only_id = next(iter(converted))
                        # Keep hole components that actually intersect the county (avoid distant coastal slivers)
                        kept = [p for p in polygons(hole) if p.intersects(converted[only_id].buffer(0.15))]
                        filled = polygonal(union_all(kept, grid_size=GRID)) if kept else converted[only_id]
                        geoms[only_id] = filled
                        order.append(only_id)
                        total_added += 1
                        changed = True
                    else:
                        # Only keep hole components near any missing county
                        near_hole = [p for p in polygons(hole) if p.intersects(conv_union.buffer(0.15))]
                        hole_clean = polygonal(union_all(near_hole, grid_size=GRID)) if near_hole else hole
                        parted = partition(hole_clean, converted, complete=True)
                        for cid, g in converted.items():
                            geoms[cid] = parted.get(cid, g)
                            order.append(cid)
                            total_added += 1
                            changed = True
                else:
                    # Island / coastal counties outside parent_geom: use WGS-84 converted polygons clipped against siblings
                    for cid, g in converted.items():
                        cleaned = polygonal(difference(g, sib_union, grid_size=GRID)) if not sib_union.is_empty else g
                        geoms[cid] = cleaned if not cleaned.is_empty else g
                        order.append(cid)
                        total_added += 1
                        changed = True
            else:
                for cid, g in converted.items():
                    geoms[cid] = g
                    order.append(cid)
                    total_added += 1
                    changed = True

        # 3. Eliminate county-to-county overlaps inside this province's detailed bundle via STRtree
        county_ids = [code for code in order if not code.endswith('00') and code in geoms and not geoms[code].is_empty]
        county_ids.sort(key=lambda cid: geoms[cid].area)
        c_list = [geoms[cid] for cid in county_ids]
        tree = STRtree(c_list)
        for idx, cid in enumerate(county_ids):
            g = geoms[cid]
            nbr_indices = [j for j in tree.query(g) if j < idx]
            overlappers = []
            for j in nbr_indices:
                other = geoms[county_ids[j]]
                if g.intersects(other) and g.intersection(other).area > 0.002:
                    overlappers.append(other)
            if overlappers:
                trimmed = polygonal(difference(g, union_all(overlappers, grid_size=GRID), grid_size=GRID))
                if not trimmed.is_empty:
                    geoms[cid] = trimmed
                    total_deoverlapped += 1
                    changed = True

        if changed:
            out = []
            seen = set()
            for code in order:
                if code in seen or code not in geoms or geoms[code].is_empty:
                    continue
                seen.add(code)
                g = polygonal(set_precision(geoms[code], GRID))
                out.append([code, encode_area(g), [round(v, 3) for v in g.bounds]])
            fp.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            print(f'Updated {fp.name}: {len(out)} entries', flush=True)

    print(f'Done! Added {total_added} missing WGS-84 districts/cities; resolved {total_deoverlapped} overlapping counties.')


if __name__ == '__main__':
    main()
