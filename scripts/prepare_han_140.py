"""Build the Eastern Han 140 (Yonghe 5) atlas from CCTS ad0140 and CHGIS V6."""

import argparse
from collections import defaultdict
from pathlib import Path
from tempfile import gettempdir

import cv2
import numpy as np
from shapely import STRtree, set_precision, transform, union_all
from shapely.geometry import Point, box

from prepare_boundaries import save
from prepare_ming_1582 import snapshot
from prepare_qing_1820 import area_record, encode_area, polygonal, polygons, project_geom, xy
from prepare_sanguo_262 import smooth_raster_coverage
from prepare_song_1111 import load_ccts_rgba
from prepare_song_1208 import build_song_water, route_colors
from prepare_terrain import load_height, save_grid
from song_1208_coast import _clean_land, coast_reference
from song_1208_reference import OVERVIEW_FRAME, from_pixels, to_pixels
from song_1208_topology import GRID_SIZE, _absorb_enclaves, partition, update_polygon


ROOT = Path(__file__).resolve().parents[1]
YEAR = 140
GRID = (60, 10, 145, 55)
HAN_Z7 = (7, 96, 46, 16, 12)

# Eastern Han 13 provinces (十三州部) + Western Regions (西域长史府), Yonghe 5 (140 CE).
PROVINCES = [
    ('sili', '司隶', '州部', '42–43', [(112.4, 34.8), (109.0, 34.4)]),
    ('yuzhou', '豫州', '州', '44–45', [(114.6, 33.5)]),
    ('yanzhou', '兖州', '州', '44–45', [(115.6, 35.4)]),
    ('xuzhou', '徐州', '州', '44–45', [(118.5, 34.4)]),
    ('qingzhou', '青州', '州', '44–45', [(118.8, 36.7)]),
    ('jingzhou', '荆州', '州', '49–50', [(112.2, 28.5), (112.3, 32.5)]),
    ('yangzhou', '扬州', '州', '51–52', [(118.5, 29.5), (116.8, 31.8)]),
    ('yizhou', '益州', '州', '53–54', [(104.1, 30.6), (102.5, 25.5)]),
    ('liangzhou', '凉州', '州', '57–58', [(103.5, 35.8), (100.3, 38.9), (94.5, 40.0)]),
    ('bingzhou', '并州', '州', '59–60', [(112.5, 37.5), (109.8, 39.5)]),
    ('jizhou', '冀州', '州', '47–48', [(115.6, 37.8)]),
    ('youzhou', '幽州', '州', '61–62', [(117.5, 40.0), (123.2, 41.2), (125.8, 39.0)]),
    ('jiaozhou', '交州', '州', '55–56', [(110.5, 23.0), (105.8, 21.0), (109.8, 19.2)]),
    ('xiyu', '西域长史府', '都护辖区', '65–66', [(88.0, 41.5), (80.0, 40.0)]),
]

PROVINCE_ANCHORS = {
    'sili': (110.8, 34.85),  # Offset west of ★ 洛阳 so both labels display cleanly
}

PROVINCE_NOTES = {
    'sili': '司隶校尉部，辖河南尹、京兆尹、左冯翊、右扶风及河内、河东、弘农七郡，都洛阳。',
    'xiyu': '东汉延光二年（123 年）置西域长史府，治柳中，统辖天山南北西域诸国。',
}

# Rename Western Han legacy names in CHGIS 140 to canonical Eastern Han (Hou Hanshu) names.
NAME_MAP = {
    '砀郡': ('梁国', '国'),
}
SKIP_SEATS = {'益州', '并州'}

# Supplemental Eastern Han 140 commanderies/kingdoms & Western Regions centers missing from CHGIS 140.
EXTRA_COMMANDERIES = [
    ('sili', '左冯翊', '郡', 109.090, 34.530, ['高陵']),
    ('sili', '右扶风', '郡', 108.480, 34.300, ['槐里']),
    ('yuzhou', '沛国', '国', 116.790, 33.970, ['相县']),
    ('yuzhou', '鲁国', '国', 116.990, 35.600, ['曲阜']),
    ('yanzhou', '东郡', '郡', 115.030, 35.760, ['濮阳']),
    ('jingzhou', '江夏郡', '郡', 114.550, 30.820, ['西陵']),
    ('yangzhou', '九江郡', '郡', 116.780, 32.570, ['阴陵', '寿春']),
    ('yangzhou', '庐江郡', '郡', 117.280, 31.260, ['舒县']),
    ('yizhou', '广汉属国', '属国', 105.250, 32.950, ['阴平道']),
    ('liangzhou', '张掖属国', '属国', 101.200, 38.300, ['日勒']),
    ('liangzhou', '张掖居延属国', '属国', 101.070, 42.020, ['居延']),
    ('bingzhou', '西河郡', '郡', 111.140, 37.520, ['离石']),
    ('bingzhou', '五原郡', '郡', 109.750, 40.630, ['九原']),
    ('bingzhou', '云中郡', '郡', 111.190, 40.270, ['云中']),
    ('bingzhou', '朔方郡', '郡', 107.180, 40.820, ['临戎']),
    ('youzhou', '辽西郡', '郡', 119.860, 40.550, ['阳乐']),
    ('youzhou', '辽东属国', '属国', 121.240, 41.530, ['昌黎']),
    ('youzhou', '辽东郡', '郡', 123.173, 41.273, ['襄平', '辽阳']),
    ('youzhou', '玄菟郡', '郡', 124.220, 41.890, ['高句丽']),
    ('youzhou', '乐浪郡', '郡', 125.750, 39.010, ['朝鲜县', '平壤']),
    ('jiaozhou', '交趾郡', '郡', 105.834, 21.028, ['龙编', '河内']),
    ('jiaozhou', '九真郡', '郡', 105.780, 19.810, ['胥浦']),
    ('jiaozhou', '日南郡', '郡', 106.450, 17.550, ['西卷']),
    ('xiyu', '柳中', '治所', 89.700, 42.850, ['西域长史府治']),
    ('xiyu', '高昌', '城邑', 89.533, 42.852, ['戊己校尉']),
    ('xiyu', '伊吾', '城邑', 93.515, 42.826, ['哈密']),
    ('xiyu', '车师前部', '城邑', 89.060, 42.950, ['交河']),
    ('xiyu', '车师后部', '城邑', 89.180, 44.000, ['务涂谷']),
    ('xiyu', '鄯善', '城邑', 88.170, 39.020, ['扜泥', '楼兰']),
    ('xiyu', '焉耆', '城邑', 86.570, 42.060, ['员渠']),
    ('xiyu', '龟兹', '城邑', 82.960, 41.720, ['库车']),
    ('xiyu', '疏勒', '城邑', 75.989, 39.472, ['喀什']),
    ('xiyu', '于阗', '城邑', 79.914, 37.111, ['和田']),
]


def extract_provinces(ccts_dir):
    """Extract the 13 Eastern Han provinces + Western Regions from CCTS ad0140 zoom 6."""
    rgba = load_ccts_rgba(ccts_dir, OVERVIEW_FRAME)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land

    closed = cv2.morphologyEx(orange.astype('uint8'), cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    strokes = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((land & (strokes == 0)).astype('uint8'), connectivity=4)

    # Exclude Taiwan (夷洲)
    tw_x, tw_y = to_pixels([119.7], [25.8])[0]
    tw_mask = np.zeros_like(land)
    tw_mask[tw_y:, tw_x:] = True

    lookup = np.zeros(len(stats), np.uint8)
    for idx, (_, _, _, _, pts) in enumerate(PROVINCES, 1):
        for lon, lat in pts:
            px, py = to_pixels([lon], [lat])[0]
            patch = labels[py - 4:py + 5, px - 4:px + 5].ravel()
            nz = patch[patch != 0]
            if len(nz):
                lookup[int(np.bincount(nz).argmax())] = idx

    marked = lookup[labels]
    marked[tw_mask] = 0
    distance, nearest = cv2.distanceTransformWithLabels((marked == 0).astype('uint8'), cv2.DIST_L2, 5,
                                                        labelType=cv2.DIST_LABEL_PIXEL)
    owner = np.zeros(nearest.max() + 1, np.uint8)
    seeds = marked > 0
    owner[nearest[seeds]] = marked[seeds]
    coverage = np.where(land & (~tw_mask) & ((marked > 0) | ((labels == 0) & (distance < 14))), owner[nearest], 0)

    smoothed = smooth_raster_coverage(coverage, len(PROVINCES), tolerance=1.9)
    return {
        key: polygonal(transform(geom, from_pixels, interleaved=False))
        for (key, *_), geom in zip(PROVINCES, smoothed)
    }


def refine_coasts(provs, root, cache):
    modern, shore = coast_reference(root, cache)
    old = polygonal(union_all(list(provs.values())))
    domain = old.buffer(.78)
    coastal_band = (shore.buffer(.86)
                    .intersection(box(108.15, 17.95, 124.15, 41.3))
                    .intersection(modern.buffer(.35))
                    .intersection(domain))
    land = _clean_land(old.difference(coastal_band).union(modern.intersection(coastal_band)), min_area=.001)
    fragments = {k: [] for k in provs}
    for part in polygons(land.difference(old)):
        pt = part.representative_point()
        owner = min(provs, key=lambda k: provs[k].distance(pt))
        fragments[owner].append(part)
    output = {}
    for k, orig in provs.items():
        geom = union_all([orig.intersection(land), *fragments[k]])
        output[k] = _clean_land(geom, min_area=.001)
    return output


def extract_commandery_polygons(ccts_dir, seats, empire):
    """Extract commandery polygons from CCTS ad0140 zoom 7 with noded Chaikin smoothing."""
    rgba = load_ccts_rgba(ccts_dir, HAN_Z7)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land
    grey = (r >= 115) & (r <= 215) & (np.abs(r.astype(int) - g.astype(int)) < 16) & (np.abs(g.astype(int) - b.astype(int)) < 16) & land
    blue = (b.astype(int) - r.astype(int) > 15) & (b > 170) & land
    barrier = orange | grey | blue

    closed = cv2.morphologyEx(barrier.astype('uint8'), cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    strokes = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((land & (strokes == 0)).astype('uint8'), connectivity=4)

    cell_to_seat = {}
    matched = []
    for seat in seats:
        px, py = to_pixels([seat['lon']], [seat['lat']], HAN_Z7)[0]
        if not (0 <= py < labels.shape[0] and 0 <= px < labels.shape[1]):
            continue
        patch = labels[max(0, py - 4):py + 5, max(0, px - 4):px + 5].ravel()
        nz = patch[patch != 0]
        if not len(nz):
            continue
        comp = int(np.bincount(nz).argmax())
        if comp in cell_to_seat or stats[comp, cv2.CC_STAT_AREA] > 260000:
            continue
        cell_to_seat[comp] = len(matched) + 1
        matched.append(seat)

    lookup = np.zeros(len(stats), np.uint16)
    for comp, idx in cell_to_seat.items():
        lookup[comp] = idx
    marked = lookup[labels]
    distance, nearest = cv2.distanceTransformWithLabels((marked == 0).astype('uint8'), cv2.DIST_L2, 5,
                                                        labelType=cv2.DIST_LABEL_PIXEL)
    owner = np.zeros(nearest.max() + 1, np.uint16)
    seeds = marked > 0
    owner[nearest[seeds]] = marked[seeds]
    outer_pad = cv2.dilate(land.astype('uint8'), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (81, 81))) > 0
    coverage = np.where(outer_pad & ((marked > 0) | (distance < 48)), owner[nearest], 0)

    smoothed = smooth_raster_coverage(coverage, len(matched), tolerance=2.4)
    polys = {}
    empire_pad = empire.buffer(.45)
    for seat, geom in zip(matched, smoothed):
        poly = polygonal(transform(geom, lambda x, y: from_pixels(x, y, HAN_Z7), interleaved=False).intersection(empire_pad))
        if not poly.is_empty and poly.area > .005:
            polys[seat['id']] = poly
    return polys


def build_admin(ccts_dir, chgis, elevation_cache):
    import time
    t0 = time.time()
    provs = extract_provinces(ccts_dir)
    print(f"[{time.time()-t0:.1f}s] extracted {len(provs)} provinces", flush=True)
    provs = refine_coasts(provs, ROOT, elevation_cache)
    print(f"[{time.time()-t0:.1f}s] refined coasts", flush=True)
    keys = [k for k, *_ in PROVINCES]
    empire = polygonal(union_all(list(provs.values())))

    # Topology-clean shared-edge partition of the 14 provinces in projected space
    proj_provs = {k: polygonal(set_precision(project_geom(provs[k]), GRID_SIZE)) for k in keys}
    proj_outline = polygonal(union_all(list(proj_provs.values()), grid_size=GRID_SIZE))
    proj_provs = _absorb_enclaves(proj_outline, partition(proj_outline, proj_provs, complete=True))
    print(f"[{time.time()-t0:.1f}s] partitioned provinces", flush=True)
    prov_map = provs
    colors = route_colors([proj_provs[k] for k in keys])

    province = []
    for (key, name, kind, pages, _), color in zip(PROVINCES, colors):
        pid = 'han140-p-' + key
        desc = PROVINCE_NOTES.get(key, f'东汉永和五年（140 年）{name}辖区，依《中国历史地图集》第二册配准复原。')
        item = area_record(pid, name, kind, prov_map[key], nation=pid, color=color, sourcePage=pages, description=desc)
        update_polygon(item, proj_provs[key])
        if key in PROVINCE_ANCHORS:
            pt = Point(PROVINCE_ANCHORS[key])
            if prov_map[key].covers(pt):
                item['x'], item['y'] = xy(pt.x, pt.y)
        if key == 'sili':
            item['aliases'] = ['司隶校尉部', '司州']
        province.append(item)

    # Gather all commandery seats (CHGIS 140 + curated frontier/missing commanderies)
    seats = []
    seen = set()
    for attrs, pt in snapshot(chgis / 'dataverse-2970286.zip', YEAR):
        raw_name = attrs['NAME_CH'].strip()
        if not raw_name or raw_name in SKIP_SEATS or empire.distance(pt) > .35:
            continue
        name, kind = NAME_MAP.get(raw_name, (raw_name, attrs['TYPE_CH'].strip() or '郡'))
        if name in seen:
            continue
        seen.add(name)
        pk = min(keys, key=lambda k: prov_map[k].distance(pt))
        seats.append({
            'id': f'han140-f-{attrs["SYS_ID"]}',
            'n': name, 'type': kind, 'pk': pk,
            'lon': pt.x, 'lat': pt.y, 'aliases': [],
        })

    for i, (pk, name, kind, lon, lat, aliases) in enumerate(EXTRA_COMMANDERIES):
        if name in seen:
            for s in seats:
                if s['n'] == name:
                    s['aliases'] = aliases
            continue
        seen.add(name)
        seats.append({
            'id': f'han140-f-ex-{i}',
            'n': name, 'type': kind, 'pk': pk,
            'lon': lon, 'lat': lat, 'aliases': aliases,
        })

    cmd_polys = extract_commandery_polygons(ccts_dir, seats, empire)
    print(f"[{time.time()-t0:.1f}s] extracted {len(cmd_polys)} commandery polys", flush=True)

    # Enforce watertight, single-line shared-edge commandery partitions inside each of the 13 provinces
    tiled_proj_cmds = {}
    for pk in keys:
        if pk == 'xiyu':
            continue
        cands = {}
        for s in seats:
            if s['pk'] == pk and s['id'] in cmd_polys:
                pg = polygonal(set_precision(project_geom(cmd_polys[s['id']]), GRID_SIZE))
                if not pg.is_empty:
                    cands[s['id']] = pg
        if cands:
            parted = partition(proj_provs[pk], cands, complete=True)
            tiled_proj_cmds.update(_absorb_enclaves(proj_provs[pk], parted))
    print(f"[{time.time()-t0:.1f}s] tiled {len(tiled_proj_cmds)} commanderies watertightly inside provinces", flush=True)

    page_by_key = {k: pages for k, _, _, pages, _ in PROVINCES}
    city = []
    final_prefectures = {}
    for s in seats:
        pid = 'han140-p-' + s['pk']
        sx, sy = xy(s['lon'], s['lat'])
        if s['n'] == '河南尹':
            sx, sy = xy(112.45, 34.95)
        rec = {
            'id': s['id'], 'n': s['n'], 'type': s['type'], 'p': pid, 'nation': pid,
            'x': round(sx, 3), 'y': round(sy, 3), 'sourcePage': page_by_key[s['pk']],
        }
        if s['aliases']:
            rec['aliases'] = s['aliases']
        if s['id'] in tiled_proj_cmds and not tiled_proj_cmds[s['id']].is_empty:
            update_polygon(rec, tiled_proj_cmds[s['id']])
            # Keep geographic polygon for county-to-commandery point-in-polygon assignment
            final_prefectures[s['id']] = polygonal(cmd_polys[s['id']].intersection(prov_map[s['pk']]))
        else:
            rec['seat'] = True
        city.append(rec)

    # Assign CHGIS 140 county seats
    pref_ids = list(final_prefectures)
    pref_geoms = [final_prefectures[i] for i in pref_ids]
    pref_tree = STRtree(pref_geoms) if pref_geoms else None
    seat_pts = [(s, Point(s['lon'], s['lat'])) for s in seats]
    county = []
    for attrs, pt in snapshot(chgis / 'county-points.zip', YEAR):
        name, kind = attrs['NAME_CH'].strip(), attrs['TYPE_CH'].strip() or '县'
        if not name or kind == '州' or empire.distance(pt) > .28:
            continue
        hits = [i for i in pref_tree.query(pt, predicate='covered_by')] if pref_tree is not None else []
        if hits:
            pid = pref_ids[min(hits, key=lambda i: pref_geoms[i].area)]
            pk = next(s['pk'] for s in seats if s['id'] == pid)
        else:
            closest, _ = min(seat_pts, key=lambda item: item[1].distance(pt))
            pid, pk = closest['id'], closest['pk']
        cx, cy = xy(pt.x, pt.y)
        county.append({
            'id': f'han140-c-{attrs["SYS_ID"]}', 'n': name, 'type': kind, 'seat': True,
            'x': round(cx, 3), 'y': round(cy, 3), 'p': pid, 'nation': 'han140-p-' + pk,
            'sourcePage': page_by_key[pk],
        })

    outline = encode_area(proj_outline)
    return {'province': province, 'city': city, 'county': county, 'outline': outline}, prov_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ccts_tiles', type=Path, help='Directory containing CCTS ad0140 zoom 6/7 tiles')
    parser.add_argument('chgis', type=Path, help='Directory with CHGIS V6 archives')
    parser.add_argument('water_source', type=Path, help='CHGIS V4 water tables')
    parser.add_argument('--elevation-cache', type=Path, default=Path(gettempdir()) / 'shanhe-atlas-elevation')
    parser.add_argument('--vectors-only', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'dist/data/han-140'
    (output / 'terrain').mkdir(parents=True, exist_ok=True)

    admin, prov_map = build_admin(args.ccts_tiles, args.chgis, args.elevation_cache)
    save(output / 'admin-boundaries.json', admin)

    water, lakes = build_song_water(args.water_source, args.elevation_cache)
    save(output / 'terrain/water.json', water)

    print(f"provinces={len(admin['province'])}, commanderies={len(admin['city'])} "
          f"(polys={sum('g' in c for c in admin['city'])}), counties={len(admin['county'])}", flush=True)

    if not args.vectors_only:
        areas = [(part.bounds, [list(r.coords) for r in (part.exterior, *part.interiors)])
                 for geom in prov_map.values() for part in polygons(geom)]
        height = load_height(GRID, 30, 5, args.elevation_cache)
        save_grid(output / 'terrain/overview.hgt.gz', height.clip(min=0), GRID[0], GRID[3], 30, areas, lakes)


if __name__ == '__main__':
    main()
