"""Build the Eastern Jin & Sixteen Kingdoms 382 (Taiyuan 7 / Jianyuan 18) atlas from CCTS ad0382 and CHGIS V6."""

import argparse
import json
from pathlib import Path
from tempfile import gettempdir

import cv2
import numpy as np
from shapely import STRtree, set_precision, transform, union_all
from shapely.geometry import Point, Polygon, box

from prepare_boundaries import save
from prepare_ming_1582 import snapshot
from prepare_qing_1820 import area_record, polygonal, polygons, project_geom, xy
from prepare_sanguo_262 import smooth_raster_coverage
from prepare_song_1111 import load_ccts_rgba
from prepare_song_1208 import build_song_water, route_colors
from prepare_terrain import load_height, save_grid
from song_1208_coast import _clean_land, coast_reference
from song_1208_reference import OVERVIEW_FRAME, from_pixels, to_pixels
from song_1208_topology import GRID_SIZE, _absorb_enclaves, build_topology, partition


ROOT = Path(__file__).resolve().parents[1]
YEAR = 382
GRID = (45, 10, 150, 62)

# All 5 colored polities/regions on Vol. 4 pp. 3–4 (东晋十六国时期全图, 382 CE).
# Format: key -> (name, kind, pages, color, detailLevel, z6_seed_points)
STATES = {
    'qin': ('前秦', '政权', '11–12', '#d9ca8e', '州级', [(109.0, 36.5), (116.0, 38.0), (104.0, 31.0)]),
    'jin': ('东晋', '政权', '5–6', '#93b699', '州级', [
        (119.5, 32.8), (115.6, 31.9), (118.5, 30.2), (116.5, 27.0),
        (111.0, 29.0), (103.5, 25.5), (111.0, 23.5), (106.0, 21.2), (109.8, 19.2),
    ]),
    'tuyuhun': ('吐谷浑', '政权与青藏诸部', '3–4', '#dfd28e', '主要城邑与部族', [(96.0, 35.0), (88.0, 31.0)]),
    'xiyu': ('西域诸国', '政权与诸部', '3–4', '#b5c2ce', '主要城邑与部族', [(83.0, 40.5), (79.0, 44.3)]),
    'mobei': ('高车·契丹等部', '部族地区', '3–4', '#dfc0cb', '主要城邑与部族', [(105.0, 48.0), (125.0, 47.0)]),
}

STATE_ANCHORS = {
    'qin': (111.0, 37.8),
    'jin': (113.5, 27.5),
    'tuyuhun': (92.5, 33.8),
    'xiyu': (82.0, 40.5),
    'mobei': (108.0, 49.0),
}

STATE_NOTES = {
    'qin': '前秦建元十八年（382 年）疆域，苻坚灭前燕、前凉、代国并取巴蜀襄阳，短暂统一北方，都长安，时值淝水之战前夕。',
    'jin': '东晋太元七年（382 年）疆域，都建康，辖扬、徐、豫、江、荆、宁、广、交等州，与前秦隔淮水、汉水南北对峙。',
    'tuyuhun': '吐谷浑及青藏高原诸部，吐谷浑据青海湖西伏俟城，控扼青海、柴达木与吐蕃故地。',
    'xiyu': '西域诸国（鄯善、焉耆、龟兹、疏勒、于阗及乌孙等），382 年前秦遣吕光西征龟兹，西域局势剧变。',
    'mobei': '漠北与东北诸部（高车/敕勒、柔然、契丹、库莫奚、室韦、高句丽、夫余等），分布于蒙古高原至辽东以北。',
}

# Eastern Jin (8 exact sealed CCTS ad0382 provinces):
# (prov_name, seat_name, seat_lon, seat_lat, pages, z6_seed_points)
JIN_PROVINCES = [
    ('扬州', '建康', 118.780, 32.042, '5–6', [(118.8, 29.8), (117.2, 31.3)]),
    ('徐州', '京口', 119.450, 32.200, '5–6', [(119.8, 32.8)]),
    ('豫州', '历阳', 118.350, 31.680, '5–6', [(115.6, 31.9)]),
    ('江州', '寻阳', 115.990, 29.710, '5–6', [(116.5, 27.0)]),
    ('荆州', '江陵', 112.191, 30.350, '5–6', [(111.0, 29.0)]),
    ('宁州', '建宁', 103.664, 25.031, '5–6', [(103.5, 25.5)]),
    ('广州', '番禺', 113.256, 23.135, '5–6', [(111.0, 23.5)]),
    ('交州', '龙编', 105.834, 21.028, '5–6', [(106.0, 21.2), (109.8, 19.2)]),
]

# Former Qin (17 historical provinces in 382 CE) built from curved Western Jin 281 + Northern Wei 497
# historical province polygons clipped watertightly to Former Qin's ad0382 outer boundary.
# Format: (prov_name, seat_name, seat_lon, seat_lat, pages, source_refs)
# source_refs is list of (dataset, name) from jin-281 provinces or qiwei-497 routes.
QIN_PROVINCES = [
    ('司隶', '长安', 108.937, 34.318, '11–12', [('jin', '雍州')]),
    ('洛州', '洛阳', 112.454, 34.620, '11–12', [('jin', '司州')]),
    ('豫州', '许昌', 113.850, 34.035, '11–12', [('jin', '豫州')]),
    ('兖州', '仓垣', 114.680, 34.800, '11–12', [('jin', '兖州')]),
    ('青州', '广固', 118.485, 36.685, '11–12', [('jin', '青州')]),
    ('徐州', '彭城', 117.188, 34.270, '11–12', [('jin', '徐州')]),
    ('冀州', '邺', 114.480, 36.280, '11–12', [('jin', '冀州')]),
    ('幽州', '蓟', 116.349, 39.920, '11–12', [('jin', '幽州')]),
    ('平州', '和龙', 120.452, 41.579, '11–12', [('jin', '平州')]),
    ('并州', '晋阳', 112.488, 37.740, '11–12', [('jin', '并州')]),
    ('朔州', '盛乐', 111.820, 40.480, '11–12', [
        ('wei', '朔州'), ('wei', '恒州'), ('wei', '夏州'), ('wei', '怀朔镇'),
        ('wei', '武川镇'), ('wei', '抚冥镇'), ('wei', '柔玄镇'), ('wei', '薄骨律镇'),
        ('wei', '西安州'),
    ]),
    ('秦州', '上邽', 105.720, 34.581, '11–12', [('jin', '秦州')]),
    ('河州', '枹罕', 103.098, 35.512, '11–12', [('wei', '河州')]),
    ('凉州', '姑臧', 102.632, 37.927, '11–12', [('jin', '凉州'), ('wei', '敦煌镇')]),
    ('梁州', '南郑', 107.036, 33.073, '11–12', [('jin', '梁州')]),
    ('益州', '成都', 104.066, 30.659, '11–12', [('jin', '益州')]),
    ('荆州', '襄阳', 112.144, 32.012, '11–12', [('jin', '荆州'), ('wei', '荆州')]),
]

# Major cities/tribes for the 3 outer regions (吐谷浑, 西域诸国, 高车·契丹等部)
OUTER_CITIES = [
    ('tuyuhun', '伏俟城', '都城', 99.780, 36.900, ['吐谷浑王庭']),
    ('tuyuhun', '树敦城', '城邑', 100.350, 36.500, []),
    ('tuyuhun', '匹播城', '城邑', 91.770, 29.240, ['雅隆']),
    ('tuyuhun', '象雄', '部族', 80.100, 32.500, []),
    ('xiyu', '鄯善', '城邑', 88.170, 39.020, ['楼兰']),
    ('xiyu', '焉耆', '城邑', 86.570, 42.060, []),
    ('xiyu', '龟兹', '城邑', 82.960, 41.720, ['库车']),
    ('xiyu', '疏勒', '城邑', 75.989, 39.472, ['喀什']),
    ('xiyu', '于阗', '城邑', 79.914, 37.111, ['和田']),
    ('xiyu', '赤谷城（乌孙）', '城邑', 78.200, 42.500, ['乌孙']),
    ('mobei', '高车（敕勒）', '部族', 98.500, 49.500, ['敕勒']),
    ('mobei', '柔然', '部族', 106.500, 47.000, []),
    ('mobei', '室韦', '部族', 124.500, 50.800, []),
    ('mobei', '契丹', '部族', 120.200, 43.200, []),
    ('mobei', '库莫奚', '部族', 118.400, 42.200, []),
    ('mobei', '夫余', '政权', 125.300, 44.500, []),
    ('mobei', '丸都（高句丽）', '都城', 126.180, 41.150, ['高句丽']),
]


def _decode_area_to_geo(g):
    """Decode polyline-encoded projected area string in admin-boundaries.json back to lon/lat MultiPolygon."""
    from recenter_labels import decode_ring
    rings = []
    for part in g.split('!'):
        if not part:
            continue
        ring = decode_ring(part)
        if len(ring) >= 3:
            pts = [(x / 14.0 + 62.0, 57.0 - y / 17.0) for x, y in ring]
            pts.append(pts[0])
            p = Polygon(pts)
            if not p.is_valid:
                p = p.buffer(0)
            if not p.is_empty:
                rings.append(p)
    return polygonal(union_all(rings)) if rings else polygonal(Polygon())


def extract_states_and_jin_provinces(ccts_dir):
    """Extract all 5 polities and the 8 sealed Eastern Jin provinces from CCTS ad0382 zoom 6."""
    rgba = load_ccts_rgba(ccts_dir, OVERVIEW_FRAME)
    r, g, b, a = rgba.transpose(2, 0, 1)
    land = a > 100
    orange = (r >= 145) & (g >= 90) & (g < 190) & (b <= 40) & land
    water = (b.astype(int) - r.astype(int) > 12) & (b > 170) & land

    # 1. Top-level 5 polities (orange only so rivers don't split states)
    closed = cv2.morphologyEx(orange.astype('uint8'), cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    strokes = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((land & (strokes == 0)).astype('uint8'), connectivity=4)

    # Exclude Taiwan (夷洲)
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
    states = {
        sk: polygonal(transform(geom, from_pixels, interleaved=False))
        for sk, geom in zip(keys, smoothed)
    }

    # 2. Extract Eastern Jin's 8 sealed provinces (orange | water so Yangtze separates 徐州/扬州)
    cl_j = cv2.morphologyEx((orange | water).astype('uint8'), cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    st_j = cv2.dilate(cl_j, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, lab_j, stats_j, _ = cv2.connectedComponentsWithStats((land & (st_j == 0)).astype('uint8'), connectivity=4)

    j_lookup = np.zeros(len(stats_j), np.uint8)
    for idx, (*_, pts) in enumerate(JIN_PROVINCES, 1):
        for lon, lat in pts:
            px, py = to_pixels([lon], [lat])[0]
            patch = lab_j[py - 5:py + 6, px - 5:px + 6].ravel()
            nz = patch[patch != 0]
            if len(nz):
                j_lookup[int(np.bincount(nz).argmax())] = idx

    j_marked = j_lookup[lab_j]
    _, j_nearest = cv2.distanceTransformWithLabels((j_marked == 0).astype('uint8'), cv2.DIST_L2, 5,
                                                   labelType=cv2.DIST_LABEL_PIXEL)
    j_owner = np.zeros(j_nearest.max() + 1, np.uint8)
    j_seeds = j_marked > 0
    j_owner[j_nearest[j_seeds]] = j_marked[j_seeds]
    jin_idx = keys.index('jin') + 1
    j_cov = np.where(coverage == jin_idx, j_owner[j_nearest], 0)
    j_smooth = smooth_raster_coverage(j_cov, len(JIN_PROVINCES), tolerance=1.8)
    jin_provs = {
        row[0]: polygonal(transform(geom, from_pixels, interleaved=False))
        for row, geom in zip(JIN_PROVINCES, j_smooth)
    }
    return states, jin_provs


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


def build_qin_provinces(qin_geom):
    """Build Former Qin's 17 curved historical provinces from Western Jin 281 + Northern Wei 497 geometries."""
    jin_data = json.loads((ROOT / 'dist/data/jin-281/admin-boundaries.json').read_text(encoding='utf-8'))
    wei_data = json.loads((ROOT / 'dist/data/qiwei-497/admin-boundaries.json').read_text(encoding='utf-8'))
    ref_polys = {}
    for p in jin_data['province']:
        if 'g' in p:
            ref_polys[('jin', p['n'])] = _decode_area_to_geo(p['g'])
    for r in wei_data['route']:
        if r.get('nation') == 'qiwei497-p-wei' and 'g' in r:
            ref_polys[('wei', r['n'])] = _decode_area_to_geo(r['g'])

    cands = {}
    for pname, _, _, _, _, refs in QIN_PROVINCES:
        parts = [ref_polys[ref] for ref in refs if ref in ref_polys]
        if parts:
            g = polygonal(union_all(parts).intersection(qin_geom))
            if not g.is_empty:
                cands[pname] = polygonal(set_precision(project_geom(g), GRID_SIZE))

    proj_qin = polygonal(set_precision(project_geom(qin_geom), GRID_SIZE))
    parted = _absorb_enclaves(proj_qin, partition(proj_qin, cands, complete=True))

    # Convert back to geographic lon/lat for uniform downstream handling
    out = {}
    for pname, geom in parted.items():
        geo = polygonal(transform(geom, lambda x, y: (x / 14.0 + 62.0, 57.0 - y / 17.0), interleaved=False))
        out[pname] = polygonal(geo.intersection(qin_geom))
    return out


def build_admin(ccts_dir, chgis, elevation_cache):
    import time
    t0 = time.time()
    states, raw_jin_provs = extract_states_and_jin_provinces(ccts_dir)
    print(f'[{time.time()-t0:.1f}s] extracted {len(states)} polities & {len(raw_jin_provs)} Jin provinces', flush=True)
    states = refine_coasts(states, ROOT, elevation_cache)
    print(f'[{time.time()-t0:.1f}s] refined coasts', flush=True)
    qin_jin = polygonal(union_all([states['qin'], states['jin']]))

    # Partition Eastern Jin's 8 provinces watertightly inside refined states['jin']
    proj_jin = polygonal(set_precision(project_geom(states['jin']), GRID_SIZE))
    jin_cands = {
        k: polygonal(set_precision(project_geom(g.intersection(states['jin'])), GRID_SIZE))
        for k, g in raw_jin_provs.items() if not g.intersection(states['jin']).is_empty
    }
    jin_parted = _absorb_enclaves(proj_jin, partition(proj_jin, jin_cands, complete=True))
    jin_provs = {
        k: polygonal(transform(g, lambda x, y: (x / 14.0 + 62.0, 57.0 - y / 17.0), interleaved=False).intersection(states['jin']))
        for k, g in jin_parted.items()
    }
    qin_provs = build_qin_provinces(states['qin'])
    print(f'[{time.time()-t0:.1f}s] built {len(qin_provs)} Qin + {len(jin_provs)} Jin provinces', flush=True)

    # Assemble route (州级) records for 前秦 and 东晋
    route_records = []
    route_shapes = {}
    route_id_by_key = {}
    for sk, prov_rows, prov_geoms in [
        ('qin', QIN_PROVINCES, qin_provs),
        ('jin', JIN_PROVINCES, jin_provs),
    ]:
        geoms = [prov_geoms[row[0]] for row in prov_rows]
        colors = route_colors(geoms)
        nation = 'dongjin382-p-' + sk
        for idx, (row, geom, color) in enumerate(zip(prov_rows, geoms, colors)):
            pname, seat_name, slon, slat, pages = row[:5]
            rid = f'dongjin382-r-{sk}-{idx}'
            spx, spy = xy(slon, slat)
            rec = area_record(
                rid, pname, '州', geom,
                p=nation, nation=nation, sourcePage=pages, color=color,
                description=f'东晋十六国时期（382 年）{STATES[sk][0]}{pname}辖区，治{seat_name}。',
            )
            rec['capital'] = [seat_name, round(spx, 3), round(spy, 3)]
            if sk == 'qin' and pname == '司隶':
                # Nudge 司隶 slightly northwest of ★ 长安 so both labels show cleanly
                rec['x'], rec['y'] = xy(108.1, 34.7)
            route_records.append(rec)
            route_shapes[rid] = geom
            route_id_by_key[sk, pname] = rid

    # Gather Former Qin & Eastern Jin commanderies (CHGIS 382) + outer polity major cities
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
        if not name or kind in ('州', '都督') or qin_jin.distance(pt) > .35:
            continue
        sk = 'qin' if states['qin'].distance(pt) <= states['jin'].distance(pt) else 'jin'
        if (sk, name) in seen:
            continue
        seen.add((sk, name))
        cands = [(rid, route_shapes[rid]) for (k, _), rid in route_id_by_key.items() if k == sk]
        rid = min(cands, key=lambda item: item[1].distance(pt))[0]
        nation = 'dongjin382-p-' + sk
        sx, sy = xy(pt.x, pt.y)
        cid = f'dongjin382-f-{attrs["SYS_ID"]}'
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

    # Add major cities/tribes for 吐谷浑, 西域诸国, 高车·契丹等部
    for idx, (sk, name, kind, lon, lat, aliases) in enumerate(OUTER_CITIES):
        nation = 'dongjin382-p-' + sk
        sx, sy = xy(lon, lat)
        rec = {
            'id': f'dongjin382-o-{idx}', 'n': name, 'type': kind, 'seat': True,
            'p': nation, 'nation': nation, 'x': round(sx, 3), 'y': round(sy, 3),
            'sourcePage': '3–4',
        }
        if aliases:
            rec['aliases'] = aliases
        city.append(rec)

    # Assign CHGIS 382 county seats to commanderies & tag governing commandery seats (◎)
    pref_ids = list(final_prefectures)
    pref_geoms = [final_prefectures[i] for i in pref_ids]
    pref_tree = STRtree(pref_geoms) if pref_geoms else None
    county = []
    for attrs, pt in snapshot(chgis / 'county-points.zip', YEAR):
        name, kind = attrs['NAME_CH'].strip(), attrs['TYPE_CH'].strip() or '县'
        if not name or kind == '州' or qin_jin.distance(pt) > .28:
            continue
        sk = 'qin' if states['qin'].distance(pt) <= states['jin'].distance(pt) else 'jin'
        hits = [i for i in pref_tree.query(pt, predicate='covered_by')] if pref_tree is not None else []
        same_hits = [i for i in hits if next(c['nation'] for c in city if c['id'] == pref_ids[i]) == 'dongjin382-p-' + sk]
        if same_hits:
            pid = pref_ids[min(same_hits, key=lambda i: pref_geoms[i].area)]
        else:
            cands = [sr for sr in seat_records if sr[2] == sk]
            pid = min(cands, key=lambda sr: sr[6].distance(pt))[0]
        cx, cy = xy(pt.x, pt.y)
        county.append({
            'id': f'dongjin382-c-{attrs["SYS_ID"]}', 'n': name, 'type': kind, 'seat': True,
            'x': round(cx, 3), 'y': round(cy, 3), 'p': pid, 'nation': 'dongjin382-p-' + sk,
            'sourcePage': STATES[sk][2],
        })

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
        ident = 'dongjin382-p-' + sk
        item = area_record(ident, name, kind, states[sk], nation=ident, color=color, sourcePage='3–4',
                           detailLevel=level, description=STATE_NOTES[sk])
        pt = Point(STATE_ANCHORS[sk])
        if states[sk].covers(pt):
            item['x'], item['y'] = xy(pt.x, pt.y)
            item['pinned'] = True
        if sk == 'qin':
            item['aliases'] = ['苻秦']
        elif sk == 'jin':
            item['aliases'] = ['晋', '司马晋']
        province.append(item)

    outline, linework = build_topology(
        province, route_records, city,
        {'dongjin382-p-' + k: g for k, g in states.items()},
        route_shapes, final_prefectures,
    )
    for p in province:
        p.pop('pinned', None)
    return {'province': province, 'route': route_records, 'city': city, 'county': county,
            'outline': outline, 'linework': linework}, states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ccts_tiles', type=Path, help='Directory containing CCTS ad0382 zoom 6/7 tiles')
    parser.add_argument('chgis', type=Path, help='Directory with CHGIS V6 archives')
    parser.add_argument('water_source', type=Path, help='CHGIS V4 water tables')
    parser.add_argument('--elevation-cache', type=Path, default=Path(gettempdir()) / 'shanhe-atlas-elevation')
    parser.add_argument('--vectors-only', action='store_true')
    args = parser.parse_args()
    output = ROOT / 'dist/data/dongjin-382'
    (output / 'terrain').mkdir(parents=True, exist_ok=True)

    admin, states = build_admin(args.ccts_tiles, args.chgis, args.elevation_cache)
    save(output / 'admin-boundaries.json', admin)

    water, lakes = build_song_water(args.water_source, args.elevation_cache)
    save(output / 'terrain/water.json', water)

    for st in admin['province']:
        counts = [sum(r['nation'] == st['id'] for r in admin[k]) for k in ('route', 'city', 'county')]
        polys = sum(r['nation'] == st['id'] and 'g' in r for r in admin['city'])
        print(f"{st['n']:8s}: provinces={counts[0]:2d}, commanderies/cities={counts[1]:3d} (polys={polys:2d}), counties={counts[2]:4d}", flush=True)

    if not args.vectors_only:
        areas = [(part.bounds, [list(r.coords) for r in (part.exterior, *part.interiors)])
                 for geom in states.values() for part in polygons(geom)]
        height = load_height(GRID, 30, 5, args.elevation_cache)
        save_grid(output / 'terrain/overview.hgt.gz', height.clip(min=0), GRID[0], GRID[3], 30, areas, lakes)


if __name__ == '__main__':
    main()
