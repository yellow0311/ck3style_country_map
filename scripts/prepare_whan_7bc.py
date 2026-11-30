"""Build the Western Han 7 BCE (Suihe 2) atlas from CCTS bc0007 and CHGIS V6."""

import argparse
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
YEAR = -7
GRID = (60, 10, 145, 55)
WHAN_Z7 = (7, 96, 46, 16, 12)

# Western Han 14 provinces (司隶部 + 十三刺史部, incl. 朔方刺史部 & 交趾刺史部) + 西域都护府, 7 BCE.
# Format: (key, name, kind, pages, seat_name, seat_lon, seat_lat, seed_points)
PROVINCES = [
    ('sili', '司隶部', '州部', '15–16', '长安', 108.937, 34.318, [(109.2, 34.4), (112.4, 34.7)]),
    ('yuzhou', '豫州刺史部', '刺史部', '19–20', '谯', 115.778, 33.878, [(114.8, 33.4)]),
    ('yanzhou', '兖州刺史部', '刺史部', '19–20', '昌邑', 116.050, 35.140, [(115.6, 35.4)]),
    ('qingzhou', '青州刺史部', '刺史部', '19–20', '临淄', 118.344, 36.851, [(118.8, 36.7)]),
    ('xuzhou', '徐州刺史部', '刺史部', '19–20', '郯', 118.340, 34.637, [(118.4, 34.3)]),
    ('jizhou', '冀州刺史部', '刺史部', '25–26', '鄗', 114.610, 37.610, [(115.5, 37.8)]),
    ('youzhou', '幽州刺史部', '刺史部', '27–28', '蓟', 116.349, 39.920, [(117.5, 40.0), (123.2, 41.2), (125.8, 39.0)]),
    ('bingzhou', '并州刺史部', '刺史部', '17–18', '晋阳', 112.488, 37.740, [(112.5, 37.8)]),
    ('shuofang', '朔方刺史部', '刺史部', '17–18', '三封', 106.950, 40.750, [(109.5, 38.0)]),
    ('liangzhou', '凉州刺史部', '刺史部', '33–34', '陇', 106.220, 34.990, [(103.5, 35.8), (100.3, 38.9), (94.5, 40.0)]),
    ('yizhou', '益州刺史部', '刺史部', '29–30', '雒', 104.280, 30.980, [(104.2, 30.2), (102.5, 25.5)]),
    ('jingzhou', '荆州刺史部', '刺史部', '21–22', '汉寿', 111.970, 28.900, [(112.2, 28.5), (112.3, 32.5)]),
    ('yangzhou', '扬州刺史部', '刺史部', '23–24', '历阳', 118.350, 31.680, [(118.5, 29.5), (116.8, 31.8)]),
    ('jiaozhi', '交趾刺史部', '刺史部', '31–32', '广信', 111.298, 23.480, [(111.0, 23.2), (105.8, 21.0), (106.45, 17.55)]),
    ('xiyu', '西域都护府', '都护府', '37–38', '乌垒城', 84.250, 41.780, [(86.0, 41.0), (79.0, 40.0)]),
]

PROVINCE_ANCHORS = {
    'sili': (111.3, 34.95),  # Offset east of ★ 长安 so both labels display cleanly
}

PROVINCE_NOTES = {
    'sili': '西汉司隶校尉部，都长安，辖京兆尹、左冯翊、右扶风（三辅）及弘农、河内、河南、河东四郡。',
    'shuofang': '西汉武帝元封五年（前 106 年）置朔方刺史部，辖朔方、五原、北地、上郡、西河等塞北诸郡；东汉建武十一年并入并州。',
    'jiaozhi': '西汉置交趾刺史部，辖南海、郁林、苍梧、交趾、合浦、九真、日南七郡（西汉元帝初元三年已罢珠崖、儋耳二郡）。',
    'xiyu': '西汉神爵二年（前 60 年）置西域都护府，治乌垒城，统辖天山南北西域三十六国及乌孙诸部。',
}

# Supplemental Western Han commanderies/kingdoms & Western Regions centers missing from CHGIS -7.
EXTRA_COMMANDERIES = [
    ('sili', '京兆尹', '尹', 108.937, 34.318, ['长安']),
    ('sili', '左冯翊', '郡', 109.090, 34.530, ['高陵']),
    ('sili', '右扶风', '郡', 108.480, 34.300, ['槐里']),
    ('sili', '河南郡', '郡', 112.454, 34.620, ['洛阳']),
    ('sili', '河内郡', '郡', 113.280, 35.100, ['怀县']),
    ('sili', '河东郡', '郡', 111.080, 35.140, ['安邑']),
    ('sili', '弘农郡', '郡', 110.890, 34.520, ['弘农']),
    ('shuofang', '朔方郡', '郡', 107.180, 40.820, ['三封', '临戎']),
    ('shuofang', '五原郡', '郡', 109.750, 40.630, ['九原']),
    ('shuofang', '西河郡', '郡', 110.700, 38.800, ['平定']),
    ('shuofang', '上郡', '郡', 109.847, 37.991, ['肤施']),
    ('shuofang', '北地郡', '郡', 107.538, 35.709, ['马领']),
    ('bingzhou', '云中郡', '郡', 111.190, 40.270, ['云中']),
    ('bingzhou', '定襄郡', '郡', 111.820, 40.480, ['成乐']),
    ('youzhou', '辽西郡', '郡', 119.860, 40.550, ['且虑']),
    ('youzhou', '辽东郡', '郡', 123.173, 41.273, ['襄平']),
    ('youzhou', '玄菟郡', '郡', 124.220, 41.890, ['高句丽']),
    ('youzhou', '乐浪郡', '郡', 125.750, 39.010, ['朝鲜县', '平壤']),
    ('jiaozhi', '交趾郡', '郡', 105.834, 21.028, ['羸𨻻', '龙编']),
    ('jiaozhi', '九真郡', '郡', 105.780, 19.810, ['胥浦']),
    ('jiaozhi', '日南郡', '郡', 106.450, 17.550, ['西卷']),
    ('xiyu', '乌垒城', '治所', 84.250, 41.780, ['西域都护府治']),
    ('xiyu', '高昌壁', '城邑', 89.533, 42.852, ['戊己校尉']),
    ('xiyu', '车师前国', '城邑', 89.060, 42.950, ['交河城']),
    ('xiyu', '鄯善', '城邑', 88.170, 39.020, ['扜泥城', '楼兰']),
    ('xiyu', '焉耆', '城邑', 86.570, 42.060, ['员渠城']),
    ('xiyu', '龟兹', '城邑', 82.960, 41.720, ['延城', '库车']),
    ('xiyu', '疏勒', '城邑', 75.989, 39.472, ['喀什']),
    ('xiyu', '于阗', '城邑', 79.914, 37.111, ['西城', '和田']),
    ('xiyu', '赤谷城（乌孙）', '城邑', 78.200, 42.500, ['乌孙']),
]


def extract_provinces(ccts_dir):
    """Extract the 14 Western Han provinces + Western Regions Protectorate from CCTS bc0007 z6."""
    rgba = load_ccts_rgba(ccts_dir, OVERVIEW_FRAME)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land

    closed = cv2.morphologyEx(orange.astype('uint8'), cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    strokes = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((land & (strokes == 0)).astype('uint8'), connectivity=4)

    tw_x, tw_y = to_pixels([119.7], [25.8])[0]
    tw_mask = np.zeros_like(land)
    tw_mask[tw_y:, tw_x:] = True

    lookup = np.zeros(len(stats), np.uint8)
    for idx, (*_, pts) in enumerate(PROVINCES, 1):
        for lon, lat in pts:
            px, py = to_pixels([lon], [lat])[0]
            patch = labels[py - 5:py + 6, px - 5:px + 6].ravel()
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
    """Extract commandery polygons from CCTS bc0007 zoom 7 with noded Chaikin smoothing."""
    rgba = load_ccts_rgba(ccts_dir, WHAN_Z7)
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
        px, py = to_pixels([seat['lon']], [seat['lat']], WHAN_Z7)[0]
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
        poly = polygonal(transform(geom, lambda x, y: from_pixels(x, y, WHAN_Z7), interleaved=False).intersection(empire_pad))
        if not poly.is_empty and poly.area > .005:
            polys[seat['id']] = poly
    return polys


def build_admin(ccts_dir, chgis, elevation_cache):
    import time
    t0 = time.time()
    provs = extract_provinces(ccts_dir)
    print(f'[{time.time()-t0:.1f}s] extracted {len(provs)} provinces', flush=True)
    provs = refine_coasts(provs, ROOT, elevation_cache)
    print(f'[{time.time()-t0:.1f}s] refined coasts', flush=True)
    keys = [p[0] for p in PROVINCES]
    empire = polygonal(union_all(list(provs.values())))

    proj_provs = {k: polygonal(set_precision(project_geom(provs[k]), GRID_SIZE)) for k in keys}
    proj_outline = polygonal(union_all(list(proj_provs.values()), grid_size=GRID_SIZE))
    proj_provs = _absorb_enclaves(proj_outline, partition(proj_outline, proj_provs, complete=True))
    print(f'[{time.time()-t0:.1f}s] partitioned provinces', flush=True)
    prov_map = provs
    colors = route_colors([proj_provs[k] for k in keys])

    province = []
    for (key, name, kind, pages, seat_name, slon, slat, _), color in zip(PROVINCES, colors):
        pid = 'whan7bc-p-' + key
        desc = PROVINCE_NOTES.get(key, f'西汉绥和二年（前 7 年）{name}辖区，治{seat_name}，依《中国历史地图集》第二册配准复原。')
        item = area_record(pid, name, kind, prov_map[key], nation=pid, color=color, sourcePage=pages, description=desc)
        update_polygon(item, proj_provs[key])
        spx, spy = xy(slon, slat)
        item['capital'] = [seat_name, round(spx, 3), round(spy, 3)]
        if key in PROVINCE_ANCHORS:
            pt = Point(PROVINCE_ANCHORS[key])
            if prov_map[key].covers(pt):
                item['x'], item['y'] = xy(pt.x, pt.y)
        if key == 'sili':
            item['aliases'] = ['司隶校尉部', '司隶']
        province.append(item)

    # Gather Western Han commandery seats (CHGIS -7 + frontier/Western Regions supplement)
    seats = []
    seen = set()
    for attrs, pt in snapshot(chgis / 'dataverse-2970286.zip', YEAR):
        raw_name = attrs['NAME_CH'].strip()
        kind = attrs['TYPE_CH'].strip() or '郡'
        if not raw_name or kind == '州' or empire.distance(pt) > .35:
            continue
        if raw_name in seen:
            continue
        seen.add(raw_name)
        pk = min(keys, key=lambda k: prov_map[k].distance(pt))
        seats.append({
            'id': f'whan7bc-f-{attrs["SYS_ID"]}',
            'n': raw_name, 'type': kind, 'pk': pk,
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
            'id': f'whan7bc-f-ex-{i}',
            'n': name, 'type': kind, 'pk': pk,
            'lon': lon, 'lat': lat, 'aliases': aliases,
        })

    cmd_polys = extract_commandery_polygons(ccts_dir, seats, empire)
    print(f'[{time.time()-t0:.1f}s] extracted {len(cmd_polys)} commandery polys', flush=True)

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
    print(f'[{time.time()-t0:.1f}s] tiled {len(tiled_proj_cmds)} commanderies watertightly inside provinces', flush=True)

    page_by_key = {p[0]: p[3] for p in PROVINCES}
    city = []
    final_prefectures = {}
    for s in seats:
        pid = 'whan7bc-p-' + s['pk']
        sx, sy = xy(s['lon'], s['lat'])
        rec = {
            'id': s['id'], 'n': s['n'], 'type': s['type'], 'p': pid, 'nation': pid,
            'x': round(sx, 3), 'y': round(sy, 3), 'sourcePage': page_by_key[s['pk']],
        }
        if s['aliases']:
            rec['aliases'] = s['aliases']
        if s['id'] in tiled_proj_cmds and not tiled_proj_cmds[s['id']].is_empty:
            update_polygon(rec, tiled_proj_cmds[s['id']])
            final_prefectures[s['id']] = polygonal(cmd_polys[s['id']].intersection(prov_map[s['pk']]))
        else:
            rec['seat'] = True
        city.append(rec)

    # Assign CHGIS -7 county seats & tag governing commandery seats (◎)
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
            'id': f'whan7bc-c-{attrs["SYS_ID"]}', 'n': name, 'type': kind, 'seat': True,
            'x': round(cx, 3), 'y': round(cy, 3), 'p': pid, 'nation': 'whan7bc-p-' + pk,
            'sourcePage': page_by_key[pk],
        })

    for s in seats:
        if s['pk'] == 'xiyu':
            continue
        sx, sy = xy(s['lon'], s['lat'])
        best_c, best_d = None, 2.2
        for c in county:
            d = ((c['x'] - sx) ** 2 + (c['y'] - sy) ** 2) ** 0.5
            if d < best_d:
                best_d, best_c = d, c
        if best_c is not None and not best_c.get('prefSeat'):
            best_c['prefSeat'] = True
            best_c['seatOf'] = s['n']

    outline = encode_area(proj_outline)
    return {'province': province, 'city': city, 'county': county, 'outline': outline}, prov_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ccts_tiles', type=Path, help='Directory containing CCTS bc0007 zoom 6/7 tiles')
    parser.add_argument('chgis', type=Path, help='Directory with CHGIS V6 archives')
    parser.add_argument('water_source', type=Path, help='CHGIS V4 water tables')
    parser.add_argument('--elevation-cache', type=Path, default=Path(gettempdir()) / 'shanhe-atlas-elevation')
    parser.add_argument('--vectors-only', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'dist/data/whan-7bc'
    (output / 'terrain').mkdir(parents=True, exist_ok=True)

    admin, provs = build_admin(args.ccts_tiles, args.chgis, args.elevation_cache)
    save(output / 'admin-boundaries.json', admin)

    water, lakes = build_song_water(args.water_source, args.elevation_cache)
    save(output / 'terrain/water.json', water)

    print(f"Provinces: {len(admin['province'])}, Commanderies: {len(admin['city'])} "
          f"(polys: {sum('g' in c for c in admin['city'])}), Counties: {len(admin['county'])}, "
          f"PrefSeats: {sum(c.get('prefSeat', False) for c in admin['county'])}", flush=True)

    if not args.vectors_only:
        areas = [(part.bounds, [list(r.coords) for r in (part.exterior, *part.interiors)])
                 for geom in provs.values() for part in polygons(geom)]
        height = load_height(GRID, 30, 5, args.elevation_cache)
        save_grid(output / 'terrain/overview.hgt.gz', height.clip(min=0), GRID[0], GRID[3], 30, areas, lakes)


if __name__ == '__main__':
    main()
