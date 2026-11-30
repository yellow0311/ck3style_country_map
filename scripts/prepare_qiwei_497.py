"""Build the Qi-Wei 497 (Southern Qi Jianwu 4 / Northern Wei Taihe 21) atlas from CCTS ad0497 and CHGIS V6."""

import argparse
from collections import defaultdict
from pathlib import Path
from tempfile import gettempdir

import cv2
import numpy as np
from shapely import STRtree, transform, union_all
from shapely.geometry import Point, box

from prepare_boundaries import save
from prepare_ming_1582 import snapshot
from prepare_qing_1820 import area_record, polygonal, polygons, xy
from prepare_sanguo_262 import smooth_raster_coverage
from prepare_song_1111 import load_ccts_rgba
from prepare_song_1208 import build_song_water, route_colors
from prepare_terrain import load_height, save_grid
from song_1208_coast import _clean_land, coast_reference
from song_1208_reference import OVERVIEW_FRAME, from_pixels, to_pixels
from song_1208_topology import build_topology


ROOT = Path(__file__).resolve().parents[1]
YEAR = 497
GRID = (45, 10, 150, 62)
QIWEI_Z7 = (7, 96, 46, 16, 12)

# All 6 colored polities/regions on Vol. 4 pp. 19–20 (齐魏时期全图, 497 CE).
STATES = {
    'wei': ('魏', '政权', '46–55', '#d9ca8e', '州级', [(112.5, 35.5), (105.0, 38.0)]),
    'qi': ('齐', '政权', '25–35', '#93b699', '州级', [(115.0, 27.5), (104.0, 30.0), (109.8, 19.2)]),
    'rouran': ('柔然', '政权', '19–20', '#dfc0cb', '主要城邑与部族', [(100.0, 48.0), (90.0, 52.0)]),
    'tuyuhun': ('吐谷浑', '政权与青藏诸部', '19–20', '#dfd28e', '主要城邑与部族', [(96.0, 35.0), (88.0, 31.0)]),
    'xiyu': ('西域诸国', '政权与诸部', '19–20', '#b5c2ce', '主要城邑与部族', [(83.0, 41.0), (77.0, 39.0)]),
    'dongbei': ('东北诸部', '部族地区', '19–20', '#e3d886', '主要城邑与部族', [(128.0, 47.0), (122.0, 45.0)]),
}

STATE_ANCHORS = {
    'wei': (109.5, 39.2),
    'qi': (112.2, 27.5),
    'rouran': (102.5, 48.5),
    'tuyuhun': (93.5, 34.5),
    'xiyu': (82.0, 41.0),
    'dongbei': (127.5, 47.5),
}

STATE_NOTES = {
    'wei': '北魏太和二十一年（497 年）疆域，孝文帝已迁都洛阳，辖司、豫、兖、青、齐、徐、冀、定、相、瀛、幽、并、肆、恒、雍、秦、凉、荆等州及北疆军镇。',
    'qi': '南齐建武四年（497 年）疆域，都建康，辖扬、南徐、南兖、豫、江、荆、郢、湘、司、雍、梁、益、宁、广、交、越等州。',
    'rouran': '柔然汗国（含高车/敕勒、契骨诸部），控扼漠北蒙古高原至贝加尔湖一带。',
    'tuyuhun': '吐谷浑及青藏高原诸部，吐谷浑王庭据青海湖西伏俟城，控扼青海、柴达木与西域南道。',
    'xiyu': '西域诸国（高车、高昌、龟兹、焉耆、疏勒、于阗等），分布于天山南北及塔里木盆地。',
    'dongbei': '东北诸部（室韦、勿吉、地豆于、契丹、库莫奚等），分布于大兴安岭、松嫩平原至黑龙江流域。',
}

# Northern Wei (46 provinces/garrisons) & Southern Qi (20 provinces) in 497 CE,
# matched 1-to-1 to the sealed CCTS ad0497 zoom-7 province polygons (Tan Qixiang Vol. 4).
# Format: (state_key, prov_name, seat_name, seat_lon, seat_lat, pages, seed_points)
PROVINCES = [
    # --- 北魏 (Wei) ---
    ('wei', '司州', '洛阳', 112.454, 34.620, '46–47', [(112.67, 34.95)]),
    ('wei', '豫州', '悬瓠', 114.358, 33.004, '46–47', [(115.08, 33.24), (116.70, 33.08)]),
    ('wei', '东豫州', '广陵城', 114.729, 32.342, '46–47', [(114.401, 32.482)]),
    ('wei', '荆州', '穰', 112.080, 32.683, '46–47', [(112.09, 33.61)]),
    ('wei', '兖州', '瑕丘', 116.833, 35.553, '46–47', [(116.69, 35.50)]),
    ('wei', '济州', '碻磝', 116.207, 36.378, '46–47', [(115.93, 35.88), (116.18, 36.66)]),
    ('wei', '齐州', '历城', 116.976, 36.666, '46–47', [(117.31, 36.79)]),
    ('wei', '青州', '东阳', 118.485, 36.685, '46–47', [(119.02, 36.58)]),
    ('wei', '光州', '掖县', 119.938, 37.176, '46–47', [(120.83, 37.06)]),
    ('wei', '南青州', '团城', 118.640, 35.750, '46–47', [(118.73, 35.61)]),
    ('wei', '徐州', '彭城', 117.188, 34.270, '46–47', [(117.19, 34.22), (118.53, 33.64)]),
    ('wei', '相州', '邺', 114.480, 36.280, '48–49', [(114.87, 36.59)]),
    ('wei', '冀州', '信都', 115.564, 37.566, '48–49', [(116.49, 37.60)]),
    ('wei', '定州', '卢奴', 114.990, 38.516, '48–49', [(114.63, 38.34)]),
    ('wei', '瀛州', '赵都军城', 116.090, 38.440, '48–49', [(116.58, 38.58)]),
    ('wei', '幽州', '蓟', 116.349, 39.920, '50–51', [(116.88, 39.71)]),
    ('wei', '燕州', '广宁', 115.220, 40.370, '50–51', [(115.23, 40.28)]),
    ('wei', '安州', '方城', 117.150, 40.500, '50–51', [(117.66, 40.92)]),
    ('wei', '平州', '肥如', 118.880, 39.880, '50–51', [(118.97, 39.96)]),
    ('wei', '营州', '龙城', 120.452, 41.579, '50–51', [(120.36, 41.14)]),
    ('wei', '并州', '晋阳', 112.488, 37.740, '48–49', [(113.06, 37.08)]),
    ('wei', '汾州', '蒲子', 110.931, 36.692, '48–49', [(111.27, 37.61)]),
    ('wei', '肆州', '九原', 112.724, 38.397, '48–49', [(112.91, 38.65)]),
    ('wei', '恒州', '平城', 113.296, 40.093, '50–51', [(113.19, 40.02)]),
    ('wei', '朔州', '盛乐', 111.820, 40.480, '50–51', [(111.19, 40.27)]),
    ('wei', '怀朔镇', '怀朔镇', 109.900, 41.200, '50–51', [(109.62, 41.29)]),
    ('wei', '武川镇', '武川镇', 111.450, 41.100, '50–51', [(110.93, 41.15)]),
    ('wei', '抚冥镇', '抚冥镇', 111.200, 41.800, '50–51', [(111.434, 41.919)]),
    ('wei', '柔玄镇', '柔玄镇', 113.200, 41.800, '50–51', [(112.313, 43.477)]),
    ('wei', '怀荒镇', '怀荒镇', 114.700, 41.150, '50–51', [(114.57, 42.64)]),
    ('wei', '御夷镇', '御夷镇', 116.000, 41.550, '50–51', [(116.31, 42.31)]),
    ('wei', '夏州', '统万', 108.850, 37.992, '52–53', [(109.00, 38.70)]),
    ('wei', '西安州', '大兴', 107.601, 37.593, '52–53', [(107.56, 37.84)]),
    ('wei', '薄骨律镇', '薄骨律镇', 106.174, 38.005, '52–53', [(105.49, 38.41)]),
    ('wei', '高平镇', '高平镇', 106.280, 36.007, '52–53', [(105.24, 36.61)]),
    ('wei', '东秦州', '杏城', 109.241, 35.469, '52–53', [(109.21, 35.81)]),
    ('wei', '豳州', '三水', 108.150, 35.250, '52–53', [(107.985, 35.755)]),
    ('wei', '泾州', '临泾', 107.352, 35.350, '52–53', [(107.25, 35.41)]),
    ('wei', '雍州', '长安', 108.937, 34.318, '52–53', [(108.88, 34.38)]),
    ('wei', '华州', '李润堡', 109.858, 34.999, '52–53', [(110.105, 35.398)]),
    ('wei', '岐州', '雍', 107.389, 34.524, '52–53', [(107.39, 34.48)]),
    ('wei', '洛州', '上洛', 109.932, 33.870, '52–53', [(110.24, 33.76)]),
    ('wei', '秦州', '上邽', 105.720, 34.581, '54–55', [(105.39, 35.02)]),
    ('wei', '梁州', '洛谷', 105.655, 33.849, '54–55', [(105.73, 33.59)]),
    ('wei', '河州', '枹罕', 103.098, 35.512, '54–55', [(103.56, 35.46)]),
    ('wei', '凉州·沃野镇', '姑臧', 102.632, 37.927, '54–55', [(103.64, 40.69)]),
    ('wei', '敦煌镇', '敦煌镇', 94.525, 40.052, '54–55', [(96.15, 41.69)]),
    # --- 南齐 (Qi) ---
    ('qi', '扬州', '建康', 118.780, 32.042, '25–26', [(119.81, 29.52)]),
    ('qi', '南徐州', '京口', 119.450, 32.200, '25–26', [(119.89, 31.84)]),
    ('qi', '南豫州', '姑孰', 118.490, 31.570, '25–26', [(118.28, 30.66), (117.27, 31.43)]),
    ('qi', '豫州', '寿春', 116.780, 32.570, '25–26', [(116.14, 31.53)]),
    ('qi', '北徐州', '钟离', 117.560, 32.920, '25–26', [(117.444, 32.750)]),
    ('qi', '南兖州', '广陵', 119.437, 32.391, '25–26', [(119.73, 32.85), (118.81, 32.39)]),
    ('qi', '北兖州', '淮阴', 119.030, 33.580, '25–26', [(118.993, 33.441)]),
    ('qi', '青冀二州', '郁洲', 119.350, 34.620, '25–26', [(118.95, 34.17)]),
    ('qi', '司州', '义阳', 114.072, 32.128, '27–28', [(113.98, 31.62)]),
    ('qi', '雍州', '襄阳', 112.144, 32.012, '27–28', [(112.18, 32.58)]),
    ('qi', '荆州', '江陵', 112.191, 30.350, '27–28', [(110.51, 30.46)]),
    ('qi', '郢州', '夏口', 114.305, 30.545, '27–28', [(112.994, 30.789), (113.851, 29.554), (109.149, 27.401)]),
    ('qi', '湘州', '临湘', 112.978, 28.198, '27–28', [(112.30, 26.23)]),
    ('qi', '江州', '寻阳', 115.990, 29.710, '27–28', [(116.59, 27.05), (115.741, 29.993)]),
    ('qi', '梁秦二州', '南郑', 107.036, 33.073, '29–30', [(108.05, 32.28)]),
    ('qi', '益州', '成都', 104.066, 30.659, '29–30', [(104.82, 29.43)]),
    ('qi', '宁州', '建宁', 103.664, 25.031, '31–32', [(102.86, 25.15)]),
    ('qi', '广州', '番禺', 113.256, 23.135, '33–34', [(111.08, 23.50)]),
    ('qi', '越州', '临漳', 109.470, 21.913, '33–34', [(110.02, 21.92), (109.74, 19.19)]),
    ('qi', '交州', '龙编', 105.834, 21.028, '33–34', [(105.82, 21.36)]),
]

# Major cities/khanates/tribes for the 4 outer polities (柔然, 吐谷浑, 西域诸国, 东北诸部)
OUTER_CITIES = [
    ('rouran', '柔然可汗庭', '汗廷', 102.600, 47.400, ['漠北汗廷']),
    ('rouran', '高车（敕勒）', '部族', 97.000, 50.200, ['敕勒']),
    ('rouran', '契骨', '部族', 91.500, 53.500, ['坚昆']),
    ('rouran', '乌兰巴托（古漠北）', '地名', 106.900, 47.900, []),
    ('tuyuhun', '伏俟城', '都城', 99.780, 36.900, ['吐谷浑王庭']),
    ('tuyuhun', '树敦城', '城邑', 100.350, 36.500, []),
    ('tuyuhun', '鄯善', '城邑', 88.170, 39.020, ['楼兰']),
    ('tuyuhun', '且末', '城邑', 85.530, 38.140, []),
    ('tuyuhun', '匹播城', '城邑', 91.770, 29.240, ['雅隆']),
    ('tuyuhun', '象雄', '部族', 80.100, 32.500, []),
    ('xiyu', '高昌', '城邑', 89.533, 42.852, ['交河城']),
    ('xiyu', '焉耆', '城邑', 86.570, 42.060, []),
    ('xiyu', '龟兹', '城邑', 82.960, 41.720, ['库车']),
    ('xiyu', '疏勒', '城邑', 75.989, 39.472, ['喀什']),
    ('xiyu', '于阗', '城邑', 79.914, 37.111, ['和田']),
    ('xiyu', '高车（阿伏至罗）', '政权', 84.500, 44.300, ['副伏罗高车']),
    ('dongbei', '室韦', '部族', 124.500, 50.800, []),
    ('dongbei', '勿吉', '部族', 127.800, 45.600, ['靺鞨']),
    ('dongbei', '地豆于', '部族', 120.500, 45.200, []),
    ('dongbei', '契丹', '部族', 120.200, 43.200, []),
    ('dongbei', '库莫奚', '部族', 118.400, 42.200, []),
]


def extract_states(ccts_dir):
    """Extract all 6 colored polities from CCTS ad0497 zoom 6 with noded Chaikin smoothing."""
    rgba = load_ccts_rgba(ccts_dir, OVERVIEW_FRAME)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land
    closed = cv2.morphologyEx(orange.astype('uint8'), cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    strokes = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((land & (strokes == 0)).astype('uint8'), connectivity=4)

    # Exclude Taiwan & Sakhalin
    tw_x, tw_y = to_pixels([119.7], [25.8])[0]
    tw_mask = np.zeros_like(land)
    tw_mask[tw_y:, tw_x:] = True

    keys = list(STATES)
    lookup = np.zeros(len(stats), np.uint8)
    for idx, sk in enumerate(keys, 1):
        for lon, lat in STATES[sk][5]:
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

    smoothed = smooth_raster_coverage(coverage, len(keys), tolerance=1.9)
    return {
        sk: polygonal(transform(geom, from_pixels, interleaved=False))
        for sk, geom in zip(keys, smoothed)
    }


def refine_coasts(states, root, cache):
    modern, shore = coast_reference(root, cache)
    old = polygonal(union_all(list(states.values())))
    domain = old.buffer(.78)
    coastal_band = (shore.buffer(.86)
                    .intersection(box(108.15, 17.95, 124.15, 41.3))
                    .intersection(modern.buffer(.35))
                    .intersection(domain))
    land = _clean_land(old.difference(coastal_band).union(modern.intersection(coastal_band)), min_area=.001)
    fragments = {k: [] for k in states}
    for part in polygons(land.difference(old)):
        pt = part.representative_point()
        owner = min(states, key=lambda k: states[k].distance(pt))
        fragments[owner].append(part)
    output = {}
    for k, orig in states.items():
        geom = union_all([orig.intersection(land), *fragments[k]])
        output[k] = _clean_land(geom, min_area=.001)
    return output


def extract_provinces_for_state(ccts_dir, state_key, state_geom):
    """Extract exact Tan Qixiang province polygons inside Wei or Qi directly from CCTS ad0497 z7."""
    prov_list = [p for p in PROVINCES if p[0] == state_key]
    rgba = load_ccts_rgba(ccts_dir, QIWEI_Z7)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land
    grey = (r >= 115) & (r <= 215) & (np.abs(r.astype(int) - g.astype(int)) < 16) & (np.abs(g.astype(int) - b.astype(int)) < 16) & land
    # Include blue rivers/lakes painted over grey borders so every river-bounded province seals cleanly
    water = (b.astype(int) - r.astype(int) > 12) & (b > 170) & land
    barrier = cv2.morphologyEx((orange | grey | water).astype('uint8'), cv2.MORPH_CLOSE,
                               cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    barrier = cv2.dilate(barrier, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, lab, stats, _ = cv2.connectedComponentsWithStats((land & (barrier == 0)).astype('uint8'), connectivity=4)

    lookup = np.zeros(len(stats), np.uint8)
    for idx, (_, pname, _, _, _, _, seeds) in enumerate(prov_list, 1):
        for slon, slat in seeds:
            px, py = to_pixels([slon], [slat], QIWEI_Z7)[0]
            if 0 <= py < lab.shape[0] and 0 <= px < lab.shape[1]:
                patch = lab[max(0, py - 5):py + 6, max(0, px - 5):px + 6].ravel()
                nz = patch[patch != 0]
                if len(nz):
                    comp = int(np.bincount(nz).argmax())
                    lookup[comp] = idx

    marked = lookup[lab]
    # Fill only the thin barrier/river strokes and tiny unclaimed slivers from the sealed component pixels
    _, nearest = cv2.distanceTransformWithLabels((marked == 0).astype('uint8'), cv2.DIST_L2, 5,
                                                 labelType=cv2.DIST_LABEL_PIXEL)
    owner = np.zeros(nearest.max() + 1, np.uint8)
    valid_seeds = marked > 0
    owner[nearest[valid_seeds]] = marked[valid_seeds]

    # Mask to outer-padded state_geom in z7 pixel space so neighboring states never bleed in
    h, w = lab.shape
    state_mask = np.zeros((h, w), np.uint8)
    for poly in polygons(state_geom.buffer(.22)):
        pts = np.asarray(poly.exterior.coords)
        pxpy = to_pixels(pts[:, 0], pts[:, 1], QIWEI_Z7)
        cv2.fillPoly(state_mask, [pxpy.astype(np.int32)], 255)
    coverage = np.where(state_mask > 0, owner[nearest], 0)

    smoothed = smooth_raster_coverage(coverage, len(prov_list), tolerance=1.6)
    out = {}
    for (_, pname, _, _, _, _, _), geom in zip(prov_list, smoothed):
        geo = polygonal(transform(geom, lambda x, y: from_pixels(x, y, QIWEI_Z7), interleaved=False))
        out[pname] = polygonal(geo.intersection(state_geom))
    return out


def build_admin(ccts_dir, chgis, elevation_cache):
    import time
    t0 = time.time()
    states = extract_states(ccts_dir)
    print(f'[{time.time()-t0:.1f}s] extracted {len(states)} polities', flush=True)
    states = refine_coasts(states, ROOT, elevation_cache)
    print(f'[{time.time()-t0:.1f}s] refined coasts', flush=True)
    wei_qi = polygonal(union_all([states['wei'], states['qi']]))

    # Build Wei & Qi provinces (routes)
    route_records = []
    route_shapes = {}
    route_id_by_key = {}
    for sk in ('wei', 'qi'):
        prov_geoms_map = extract_provinces_for_state(ccts_dir, sk, states[sk])
        prov_list = [p for p in PROVINCES if p[0] == sk]
        geoms = [prov_geoms_map[p[1]] for p in prov_list]
        missing = polygonal(states[sk].difference(union_all(geoms)))
        for part in polygons(missing):
            idx = min(range(len(geoms)), key=lambda i: geoms[i].distance(part.representative_point()))
            geoms[idx] = polygonal(geoms[idx].union(part))
        colors = route_colors(geoms)
        nation = 'qiwei497-p-' + sk
        for idx, ((_, pname, seat_name, slon, slat, pages, _), geom, color) in enumerate(zip(prov_list, geoms, colors)):
            rid = f'qiwei497-r-{sk}-{idx}'
            spx, spy = xy(slon, slat)
            rec = area_record(
                rid, pname, '镇' if pname.endswith('镇') else '州', geom,
                p=nation, nation=nation, sourcePage=pages, color=color,
                description=f'南北朝时期（497 年）{STATES[sk][0]}{pname}辖区，治{seat_name}。',
            )
            rec['capital'] = [seat_name, round(spx, 3), round(spy, 3)]
            route_records.append(rec)
            route_shapes[rid] = geom
            route_id_by_key[sk, pname] = rid
    print(f'[{time.time()-t0:.1f}s] built {len(route_records)} Wei/Qi provinces', flush=True)

    # Gather Wei & Qi commanderies (CHGIS 497) + outer polity major cities
    chgis_polys = {}
    for attrs, area in snapshot(chgis / 'dataverse-2966510.zip', YEAR):
        if attrs['TYPE_CH'] == '非政区国土':
            continue
        chgis_polys.setdefault(attrs['NAME_CH'].strip(), []).append(polygonal(area))

    city = []
    final_prefectures = {}
    seat_records = []
    seen = set()
    for attrs, pt in snapshot(chgis / 'dataverse-2970286.zip', YEAR):
        name = attrs['NAME_CH'].strip()
        kind = attrs['TYPE_CH'].strip() or '郡'
        if not name or kind in ('州', '镇') or wei_qi.distance(pt) > .35:
            continue
        sk = 'wei' if states['wei'].distance(pt) <= states['qi'].distance(pt) else 'qi'
        if (sk, name) in seen:
            continue
        seen.add((sk, name))
        cands = [(rid, route_shapes[rid]) for (k, _), rid in route_id_by_key.items() if k == sk]
        rid = min(cands, key=lambda item: item[1].distance(pt))[0]
        nation = 'qiwei497-p-' + sk
        sx, sy = xy(pt.x, pt.y)
        cid = f'qiwei497-f-{attrs["SYS_ID"]}'
        rec = {
            'id': cid, 'n': name, 'type': kind, 'p': rid, 'nation': nation,
            'x': round(sx, 3), 'y': round(sy, 3), 'sourcePage': STATES[sk][2],
        }
        if name in chgis_polys:
            geom = polygonal(union_all(chgis_polys[name], grid_size=.00001).intersection(route_shapes[rid]))
            if not geom.is_empty and geom.area > .01:
                final_prefectures[cid] = geom
            else:
                rec['seat'] = True
        else:
            rec['seat'] = True
        city.append(rec)
        seat_records.append((cid, name, sk, rid, sx, sy, pt))

    # Add major cities/khanates for 柔然, 吐谷浑, 西域诸国, 东北诸部
    for idx, (sk, name, kind, lon, lat, aliases) in enumerate(OUTER_CITIES):
        nation = 'qiwei497-p-' + sk
        sx, sy = xy(lon, lat)
        rec = {
            'id': f'qiwei497-o-{idx}', 'n': name, 'type': kind, 'seat': True,
            'p': nation, 'nation': nation, 'x': round(sx, 3), 'y': round(sy, 3),
            'sourcePage': '19–20',
        }
        if aliases:
            rec['aliases'] = aliases
        city.append(rec)

    # Assign CHGIS 497 county seats to Wei & Qi commanderies, and tag prefSeat for ◎ markers
    pref_ids = list(final_prefectures)
    pref_geoms = [final_prefectures[i] for i in pref_ids]
    pref_tree = STRtree(pref_geoms) if pref_geoms else None
    county = []
    for attrs, pt in snapshot(chgis / 'county-points.zip', YEAR):
        name, kind = attrs['NAME_CH'].strip(), attrs['TYPE_CH'].strip() or '县'
        if not name or wei_qi.distance(pt) > .28:
            continue
        sk = 'wei' if states['wei'].distance(pt) <= states['qi'].distance(pt) else 'qi'
        hits = [i for i in pref_tree.query(pt, predicate='covered_by')] if pref_tree is not None else []
        same_hits = [i for i in hits if next(c['nation'] for c in city if c['id'] == pref_ids[i]) == 'qiwei497-p-' + sk]
        if same_hits:
            pid = pref_ids[min(same_hits, key=lambda i: pref_geoms[i].area)]
        else:
            cands = [sr for sr in seat_records if sr[2] == sk]
            pid = min(cands, key=lambda sr: sr[6].distance(pt))[0]
        cx, cy = xy(pt.x, pt.y)
        county.append({
            'id': f'qiwei497-c-{attrs["SYS_ID"]}', 'n': name, 'type': kind, 'seat': True,
            'x': round(cx, 3), 'y': round(cy, 3), 'p': pid, 'nation': 'qiwei497-p-' + sk,
            'sourcePage': STATES[sk][2],
        })

    # Tag county seats that serve as their parent commandery seat (◎ in county view)
    for _, pref_name, _, _, sx, sy, _ in seat_records:
        best_c, best_d = None, 2.2
        for c in county:
            d = ((c['x'] - sx) ** 2 + (c['y'] - sy) ** 2) ** 0.5
            if d < best_d:
                best_d, best_c = d, c
        if best_c is not None and not best_c.get('prefSeat'):
            best_c['prefSeat'] = True
            best_c['seatOf'] = pref_name

    # Top-level polity records
    province = []
    for sk, (name, kind, pages, color, level, _) in STATES.items():
        ident = 'qiwei497-p-' + sk
        item = area_record(ident, name, kind, states[sk], nation=ident, color=color, sourcePage='19–20',
                           detailLevel=level, description=STATE_NOTES[sk])
        pt = Point(STATE_ANCHORS[sk])
        if states[sk].covers(pt):
            item['x'], item['y'] = xy(pt.x, pt.y)
            item['pinned'] = True
        if sk == 'wei':
            item['aliases'] = ['北魏', '拓跋魏', '元魏']
        elif sk == 'qi':
            item['aliases'] = ['南齐', '萧齐']
        province.append(item)

    outline, linework = build_topology(
        province, route_records, city,
        {'qiwei497-p-' + k: g for k, g in states.items()},
        route_shapes, final_prefectures,
    )
    # Remove temporary pinned key before saving
    for p in province:
        p.pop('pinned', None)
    return {'province': province, 'route': route_records, 'city': city, 'county': county,
            'outline': outline, 'linework': linework}, states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ccts_tiles', type=Path, help='Directory containing CCTS ad0497 zoom 6/7 tiles')
    parser.add_argument('chgis', type=Path, help='Directory with CHGIS V6 archives')
    parser.add_argument('water_source', type=Path, help='CHGIS V4 water tables')
    parser.add_argument('--elevation-cache', type=Path, default=Path(gettempdir()) / 'shanhe-atlas-elevation')
    parser.add_argument('--vectors-only', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'dist/data/qiwei-497'
    (output / 'terrain').mkdir(parents=True, exist_ok=True)

    admin, states = build_admin(args.ccts_tiles, args.chgis, args.elevation_cache)
    save(output / 'admin-boundaries.json', admin)

    water, lakes = build_song_water(args.water_source, args.elevation_cache)
    save(output / 'terrain/water.json', water)

    for st in admin['province']:
        counts = [sum(r['nation'] == st['id'] for r in admin[k]) for k in ('route', 'city', 'county')]
        polys = sum(r['nation'] == st['id'] and 'g' in r for r in admin['city'])
        print(f"{st['n']:6s}: provinces={counts[0]:2d}, commanderies/cities={counts[1]:3d} (polys={polys:2d}), counties={counts[2]:4d}", flush=True)

    if not args.vectors_only:
        areas = [(part.bounds, [list(r.coords) for r in (part.exterior, *part.interiors)])
                 for geom in states.values() for part in polygons(geom)]
        height = load_height(GRID, 30, 5, args.elevation_cache)
        save_grid(output / 'terrain/overview.hgt.gz', height.clip(min=0), GRID[0], GRID[3], 30, areas, lakes)


if __name__ == '__main__':
    main()
