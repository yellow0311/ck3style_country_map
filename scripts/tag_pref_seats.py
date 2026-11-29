"""Tag county seats that serve as their parent prefecture/commandery seat across all 9 historical dynasties."""

import json
from pathlib import Path
from tempfile import gettempdir

from prepare_ming_1582 import snapshot


ROOT = Path(__file__).resolve().parents[1]
WEST, NORTH, LON_SCALE, LAT_SCALE = 62.0, 57.0, 14.0, 17.0

DYNASTIES = [
    ('han-140', 140),
    ('sanguo-262', 262),
    ('sui-612', 612),
    ('tang-741', 741),
    ('song-1111', 1111),
    ('song-1208', 1208),
    ('yuan-1330', 1330),
    ('ming-1582', 1582),
    ('qing-1820', 1820),
]


def load_extra_seats(ds):
    """Load curated supplemental commandery/prefecture seats for dynasties that define them."""
    extras = []
    if ds == 'han-140':
        from prepare_han_140 import EXTRA_COMMANDERIES
        for _, name, kind, lon, lat, _ in EXTRA_COMMANDERIES:
            if kind in ('郡', '国', '属国'):
                extras.append(((lon - WEST) * LON_SCALE, (NORTH - lat) * LAT_SCALE, name))
    elif ds == 'sanguo-262':
        from prepare_sanguo_262 import EXTRA_COMMANDERIES
        for _, _, name, kind, lon, lat, _ in EXTRA_COMMANDERIES:
            if kind in ('郡', '国'):
                extras.append(((lon - WEST) * LON_SCALE, (NORTH - lat) * LAT_SCALE, name))
    elif ds == 'sui-612':
        from prepare_sui_612 import EXTRA_COMMANDERIES
        for name, kind, lon, lat, _ in EXTRA_COMMANDERIES:
            if kind == '郡':
                extras.append(((lon - WEST) * LON_SCALE, (NORTH - lat) * LAT_SCALE, name))
    elif ds == 'tang-741':
        from tang_741_data import EXTRA_PREFECTURES
        for row in EXTRA_PREFECTURES:
            name, kind, lon, lat = row[1], row[2], row[3], row[4]
            if kind in ('州', '府', '都护府'):
                extras.append(((lon - WEST) * LON_SCALE, (NORTH - lat) * LAT_SCALE, name))
    return extras


def main():
    chgis = Path(gettempdir()) / 'shanhe-ming-1582'
    for ds, year in DYNASTIES:
        path = ROOT / f'dist/data/{ds}/admin-boundaries.json'
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        counties = data.get('county', [])
        if not counties:
            continue
        # Clear any prior tags
        for c in counties:
            c.pop('prefSeat', None)
            c.pop('seatOf', None)

        seats = []
        for attrs, pt in snapshot(chgis / 'dataverse-2970286.zip', year):
            name = attrs['NAME_CH'].strip()
            kind = attrs['TYPE_CH'].strip()
            if not name or kind in ('州', '都督') and year in (140, 262):
                continue
            seats.append(((pt.x - WEST) * LON_SCALE, (NORTH - pt.y) * LAT_SCALE, name))
        seats.extend(load_extra_seats(ds))

        # Match each prefectural/commandery seat to its closest county seat within 2.2 projected units (~0.14 deg)
        tagged = 0
        for sx, sy, pref_name in seats:
            best_c = None
            best_d = 2.2
            for c in counties:
                d = ((c['x'] - sx) ** 2 + (c['y'] - sy) ** 2) ** 0.5
                if d < best_d:
                    best_d = d
                    best_c = c
            if best_c is not None and not best_c.get('prefSeat'):
                best_c['prefSeat'] = True
                best_c['seatOf'] = pref_name
                tagged += 1

        path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        print(f'{ds:12s} ({year}): tagged {tagged:3d} prefectural/commandery seats among {len(counties):4d} counties')


if __name__ == '__main__':
    main()
