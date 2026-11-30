"""Build the Qin Dynasty 210 BCE (Shihuang 37) commandery-and-county atlas from CCTS bc0210 and CHGIS V6."""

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
from song_1208_reference import from_pixels, to_pixels
from song_1208_topology import GRID_SIZE, _absorb_enclaves, partition, update_polygon


ROOT = Path(__file__).resolve().parents[1]
YEAR = -210
GRID = (60, 10, 145, 55)
QIN_Z7 = (7, 96, 46, 16, 12)

# All 49 Qin commanderies (内史 + 48 郡) + 6 Southwestern tribal regions (西南夷) on CCTS bc0210 z7 (Vol. 2 pp. 3–12).
# Format: (key, name, kind, pages, seat_name, seat_lon, seat_lat, seed_points)
COMMANDERIES = [
    ('neishi', '内史', '京畿', '5–6', '咸阳', 108.870, 34.400, [(109.413, 34.588)]),
    ('longxi', '陇西郡', '郡', '5–6', '狄道', 103.859, 35.377, [(103.887, 35.371)]),
    ('beidi', '北地郡', '郡', '5–6', '义渠', 107.538, 35.709, [(107.205, 36.227)]),
    ('shangjun', '上郡', '郡', '5–6', '肤施', 109.847, 37.991, [(109.841, 39.011)]),
    ('jiuyuan', '九原郡', '郡', '5–6', '九原', 109.750, 40.630, [(107.281, 40.455)]),
    ('yunzhong', '云中郡', '郡', '5–6', '云中', 111.190, 40.270, [(111.544, 40.002)]),
    ('yanmen', '雁门郡', '郡', '5–6', '善无', 112.303, 39.952, [(112.994, 40.413)]),
    ('daijun', '代郡', '郡', '5–6', '代县', 114.672, 39.891, [(114.357, 39.538)]),
    ('shanggu', '上谷郡', '郡', '5–6', '沮阳', 115.682, 40.306, [(115.159, 40.905)]),
    ('yuyang', '渔阳郡', '郡', '5–6', '渔阳', 116.840, 40.370, [(116.840, 40.872)]),
    ('youbeiping', '右北平郡', '郡', '5–6', '无终', 117.400, 40.050, [(119.323, 41.220)]),
    ('liaoxi', '辽西郡', '郡', '5–6', '阳乐', 119.860, 40.550, [(120.641, 41.212)]),
    ('liaodong', '辽东郡', '郡', '5–6', '襄平', 123.173, 41.273, [(123.563, 41.038)]),
    ('guangyang', '广阳郡', '郡', '5–6', '蓟', 116.349, 39.920, [(116.158, 39.749)]),
    ('hengshan_hb', '恒山郡', '郡', '7–8', '东垣', 114.580, 38.100, [(114.456, 38.065)]),
    ('julu', '巨鹿郡', '郡', '7–8', '巨鹿', 114.912, 36.982, [(115.708, 37.318)]),
    ('taiyuan', '太原郡', '郡', '7–8', '晋阳', 112.488, 37.740, [(111.456, 37.597)]),
    ('hedong', '河东郡', '郡', '7–8', '安邑', 111.080, 35.140, [(111.072, 36.395)]),
    ('shangdang', '上党郡', '郡', '7–8', '长子', 113.103, 36.184, [(112.928, 35.809)]),
    ('handan', '邯郸郡', '郡', '7–8', '邯郸', 114.516, 36.591, [(114.137, 37.038)]),
    ('henei', '河内郡', '郡', '7–8', '怀县', 113.280, 35.100, [(114.016, 35.773)]),
    ('dongjun', '东郡', '郡', '7–8', '濮阳', 115.030, 35.760, [(115.697, 35.871)]),
    ('jibei', '济北郡', '郡', '7–8', '博阳', 117.132, 36.178, [(117.367, 36.465)]),
    ('linzi', '临淄郡', '郡', '7–8', '临淄', 118.344, 36.851, [(118.575, 36.554)]),
    ('jiaodong', '胶东郡', '郡', '7–8', '即墨', 120.030, 36.820, [(119.784, 36.668)]),
    ('langya', '琅邪郡', '郡', '7–8', '琅邪', 119.853, 35.689, [(118.762, 35.201)]),
    ('xuejun', '薛郡', '郡', '7–8', '鲁县', 116.990, 35.600, [(117.213, 35.111)]),
    ('sanchuan', '三川郡', '郡', '7–8', '洛阳', 112.586, 34.728, [(111.259, 34.198)]),
    ('yingchuan', '颍川郡', '郡', '7–8', '阳翟', 113.466, 34.162, [(113.708, 33.706)]),
    ('dangjun', '砀郡', '郡', '7–8', '砀县', 116.505, 34.180, [(116.060, 34.116)]),
    ('chenjun', '陈郡', '郡', '7–8', '陈县', 114.885, 33.726, [(115.521, 32.963)]),
    ('sishui', '泗水郡', '郡', '7–8', '沛县', 116.790, 33.994, [(116.752, 33.257)]),
    ('donghai', '东海郡', '郡', '7–8', '郯县', 118.340, 34.637, [(119.213, 32.852)]),
    ('hanzhong', '汉中郡', '郡', '9–10', '南郑', 107.036, 33.073, [(109.841, 32.713)]),
    ('nanyang', '南阳郡', '郡', '9–10', '宛县', 112.535, 33.002, [(113.071, 32.259)]),
    ('nanjun', '南郡', '郡', '9–10', '江陵', 112.191, 30.350, [(113.643, 30.657)]),
    ('hengshan_cj', '衡山郡', '郡', '9–10', '邾县', 114.844, 30.487, [(115.258, 30.420)]),
    ('jiujiang', '九江郡', '郡', '9–10', '寿春', 116.780, 32.570, [(117.466, 32.269)]),
    ('zhangjun', '鄣郡', '郡', '9–10', '故鄣', 119.605, 30.902, [(119.015, 30.098)]),
    ('kuaiji', '会稽郡', '郡', '9–10', '吴县', 120.619, 31.313, [(119.509, 29.210)]),
    ('shujun', '蜀郡', '郡', '9–10', '成都', 104.075, 30.666, [(104.095, 30.212)]),
    ('bajun', '巴郡', '郡', '9–10', '江州', 106.552, 29.577, [(106.875, 31.625)]),
    ('qianzhong', '黔中郡', '郡', '9–10', '临沅', 111.680, 29.030, [(110.072, 29.879)]),
    ('changsha', '长沙郡', '郡', '11–12', '临湘', 112.978, 28.198, [(112.269, 25.988)]),
    ('lujiang', '庐江郡', '郡', '11–12', '番阳', 116.670, 29.000, [(115.280, 26.480)]),
    ('minzhong', '闽中郡', '郡', '11–12', '东冶', 119.322, 26.074, [(117.499, 25.612)]),
    ('nanhai', '南海郡', '郡', '11–12', '番禺', 113.256, 23.135, [(113.357, 24.036)]),
    ('guilin', '桂林郡', '郡', '11–12', '布山', 109.927, 23.215, [(110.786, 23.956)]),
    ('xiangjun', '象郡', '郡', '11–12', '临尘', 107.355, 22.420, [(107.073, 22.726)]),
    # Southwestern tribal regions inside the Qin outer line on Vol. 2
    ('baima', '白马', '部族', '9–10', '白马', 104.293, 32.361, [(104.293, 32.361)]),
    ('zuodu', '徙筰', '部族', '9–10', '徙筰', 102.711, 30.012, [(102.711, 30.012), (104.150, 28.950)]),
    ('qiongdu', '邛都', '部族', '9–10', '邛都', 102.260, 27.880, [(101.876, 26.746), (101.525, 25.404)]),
    ('yelang', '夜郎', '部族', '11–12', '夜郎', 106.545, 27.586, [(106.545, 27.586)]),
    ('dian', '滇', '部族', '11–12', '滇', 102.700, 24.700, [(102.415, 24.087)]),
    ('gouting', '句町', '部族', '11–12', '句町', 104.200, 23.500, [(103.579, 23.514)]),
]


def extract_commanderies(ccts_dir):
    """Extract all 55 Qin commanderies & southwestern regions directly from CCTS bc0210 z7."""
    rgba = load_ccts_rgba(ccts_dir, QIN_Z7)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land
    grey = (r >= 115) & (r <= 215) & (np.abs(r.astype(int) - g.astype(int)) < 16) & (np.abs(g.astype(int) - b.astype(int)) < 16) & land
    water = (b.astype(int) - r.astype(int) > 12) & (b > 170) & land

    barrier = cv2.dilate(
        cv2.morphologyEx((orange | grey | water).astype('uint8'), cv2.MORPH_CLOSE,
                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
    )
    _, lab, stats, _ = cv2.connectedComponentsWithStats((land & (barrier == 0)).astype('uint8'), connectivity=4)

    lookup = np.zeros(len(stats), np.uint8)
    for idx, (*_, seeds) in enumerate(COMMANDERIES, 1):
        for slon, slat in seeds:
            px, py = to_pixels([slon], [slat], QIN_Z7)[0]
            if 0 <= py < lab.shape[0] and 0 <= px < lab.shape[1]:
                patch = lab[max(0, py - 5):py + 6, max(0, px - 5):px + 6].ravel()
                nz = patch[patch != 0]
                if len(nz):
                    lookup[int(np.bincount(nz).argmax())] = idx

    marked = lookup[lab]
    distance, nearest = cv2.distanceTransformWithLabels((marked == 0).astype('uint8'), cv2.DIST_L2, 5,
                                                        labelType=cv2.DIST_LABEL_PIXEL)
    owner = np.zeros(nearest.max() + 1, np.uint8)
    valid = marked > 0
    owner[nearest[valid]] = marked[valid]
    coverage = np.where(land & ((marked > 0) | ((lab == 0) & (distance < 18))), owner[nearest], 0)

    smoothed = smooth_raster_coverage(coverage, len(COMMANDERIES), tolerance=1.8)
    return {
        row[0]: polygonal(transform(geom, lambda x, y: from_pixels(x, y, QIN_Z7), interleaved=False))
        for row, geom in zip(COMMANDERIES, smoothed)
    }


def refine_coasts(cmds, root, cache):
    modern, shore = coast_reference(root, cache)
    old = polygonal(union_all(list(cmds.values())))
    domain = old.buffer(.78)
    coastal_band = (shore.buffer(.86)
                    .intersection(box(108.15, 17.95, 124.15, 41.3))
                    .intersection(modern.buffer(.35))
                    .intersection(domain))
    land = _clean_land(old.difference(coastal_band).union(modern.intersection(coastal_band)), min_area=.001)
    fragments = {k: [] for k in cmds}
    for part in polygons(land.difference(old)):
        pt = part.representative_point()
        owner = min(cmds, key=lambda k: cmds[k].distance(pt))
        fragments[owner].append(part)
    output = {}
    for k, orig in cmds.items():
        geom = union_all([orig.intersection(land), *fragments[k]])
        output[k] = _clean_land(geom, min_area=.001)
    return output


def build_admin(ccts_dir, chgis, elevation_cache):
    import time
    t0 = time.time()
    cmds = extract_commanderies(ccts_dir)
    print(f'[{time.time()-t0:.1f}s] extracted {len(cmds)} Qin commanderies', flush=True)
    cmds = refine_coasts(cmds, ROOT, elevation_cache)
    print(f'[{time.time()-t0:.1f}s] refined coasts', flush=True)
    keys = [row[0] for row in COMMANDERIES]
    empire = polygonal(union_all(list(cmds.values())))

    proj_cmds = {k: polygonal(set_precision(project_geom(cmds[k]), GRID_SIZE)) for k in keys}
    proj_outline = polygonal(union_all(list(proj_cmds.values()), grid_size=GRID_SIZE))
    proj_cmds = _absorb_enclaves(proj_outline, partition(proj_outline, proj_cmds, complete=True))
    colors = route_colors([proj_cmds[k] for k in keys])

    province = []
    for (key, name, kind, pages, seat_name, slon, slat, _), color in zip(COMMANDERIES, colors):
        pid = 'qin210-p-' + key
        desc = (f'秦始皇三十七年（前 210 年）{name}辖区，治{seat_name}。' if kind != '部族'
                else f'秦朝时期西南夷{name}部族地区，秦开五尺道置吏通辖。')
        item = area_record(pid, name, kind, cmds[key], nation=pid, color=color, sourcePage=pages, description=desc)
        update_polygon(item, proj_cmds[key])
        if key == 'neishi':
            item['x'], item['y'] = xy(109.75, 34.70)  # Clear of ★ 咸阳
            item['aliases'] = ['关中', '咸阳']
        elif key == 'linzi':
            item['aliases'] = ['齐郡']
        province.append(item)

    # Assign CHGIS -210 county seats to Qin commanderies
    cmd_geoms = [cmds[k] for k in keys]
    cmd_tree = STRtree(cmd_geoms)
    page_by_key = {row[0]: row[3] for row in COMMANDERIES}
    county = []
    for attrs, pt in snapshot(chgis / 'county-points.zip', YEAR):
        name, kind = attrs['NAME_CH'].strip(), attrs['TYPE_CH'].strip() or '县'
        if not name or empire.distance(pt) > .28:
            continue
        hits = [i for i in cmd_tree.query(pt, predicate='covered_by')]
        if hits:
            idx = min(hits, key=lambda i: cmd_geoms[i].area)
        else:
            idx = min(range(len(keys)), key=lambda i: cmd_geoms[i].distance(pt))
        pk = keys[idx]
        pid = 'qin210-p-' + pk
        cx, cy = xy(pt.x, pt.y)
        county.append({
            'id': f'qin210-c-{attrs["SYS_ID"]}', 'n': name, 'type': kind, 'seat': True,
            'x': round(cx, 3), 'y': round(cy, 3), 'p': pid, 'nation': pid,
            'sourcePage': page_by_key[pk],
        })

    # Tag governing commandery seats (◎ in county view)
    for key, name, kind, _, seat_name, slon, slat, _ in COMMANDERIES:
        if kind == '部族':
            continue
        sx, sy = xy(slon, slat)
        best_c, best_d = None, 2.5
        for c in county:
            d = ((c['x'] - sx) ** 2 + (c['y'] - sy) ** 2) ** 0.5
            if d < best_d:
                best_d, best_c = d, c
        if best_c is not None and not best_c.get('prefSeat'):
            best_c['prefSeat'] = True
            best_c['seatOf'] = name

    outline = encode_area(proj_outline)
    return {'province': province, 'city': [], 'county': county, 'outline': outline}, cmds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ccts_tiles', type=Path, help='Directory containing CCTS bc0210 zoom 6/7 tiles')
    parser.add_argument('chgis', type=Path, help='Directory with CHGIS V6 archives')
    parser.add_argument('water_source', type=Path, help='CHGIS V4 water tables')
    parser.add_argument('--elevation-cache', type=Path, default=Path(gettempdir()) / 'shanhe-atlas-elevation')
    parser.add_argument('--vectors-only', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'dist/data/qin-210bc'
    (output / 'terrain').mkdir(parents=True, exist_ok=True)

    admin, cmds = build_admin(args.ccts_tiles, args.chgis, args.elevation_cache)
    save(output / 'admin-boundaries.json', admin)

    water, lakes = build_song_water(args.water_source, args.elevation_cache)
    save(output / 'terrain/water.json', water)

    print(f"Commanderies: {len(admin['province'])}, Counties: {len(admin['county'])}, "
          f"PrefSeats: {sum(c.get('prefSeat', False) for c in admin['county'])}", flush=True)

    if not args.vectors_only:
        areas = [(part.bounds, [list(r.coords) for r in (part.exterior, *part.interiors)])
                 for geom in cmds.values() for part in polygons(geom)]
        height = load_height(GRID, 30, 5, args.elevation_cache)
        save_grid(output / 'terrain/overview.hgt.gz', height.clip(min=0), GRID[0], GRID[3], 30, areas, lakes)


if __name__ == '__main__':
    main()
