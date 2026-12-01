"""Generate the Germany (de) atlas from Eurostat GISCO NUTS, Eurostat GDP/Pop, Natural Earth, and OpenFlights."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from tempfile import gettempdir
from zipfile import ZipFile

import shapefile
from shapely import make_valid
from shapely.geometry import LineString, Point, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

from prepare_de_terrain import project
from prepare_us_admin import dump, packed_polygon


def packed_lines(segments, tolerance=0.05):
    """Pack Shapely LineString/MultiLineString geometries into [minx,miny,maxx,maxy] + SVG M/L path."""
    parts, xs, ys = [], [], []
    def add_line(ls):
        s = ls.simplify(tolerance, preserve_topology=False) if tolerance else ls
        coords = list(s.coords)
        if len(coords) < 2:
            return
        xs.extend(c[0] for c in coords)
        ys.extend(c[1] for c in coords)
        parts.append("M" + " ".join(f"{c[0]:.3f},{c[1]:.3f}" for c in coords))
    for seg in segments:
        if seg.is_empty:
            continue
        if seg.geom_type == "LineString":
            add_line(seg)
        elif hasattr(seg, "geoms"):
            for g in seg.geoms:
                if g.geom_type == "LineString":
                    add_line(g)
    if not parts:
        return [0, 0, 0, 0], ""
    return [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)], " ".join(parts)


ROOT = Path(__file__).resolve().parents[1]
EUROSTAT_GDP_SRC = "https://ec.europa.eu/eurostat/databrowser/view/nama_10r_3gdp/default/table"
EUROSTAT_POP_SRC = "https://ec.europa.eu/eurostat/databrowser/view/demo_r_pjangrp3/default/table"
RAIL_SOURCE = "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/railroads/"
ROAD_SOURCE = "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/roads/"
AIR_SOURCE = "https://airportmiles.com/sources"

# 16 German Bundesländer: NUTS-1 -> (zh_name, state_type, capital_zh, cap_lon, cap_lat)
# City-states (Berlin, Hamburg, Bremen) have None capital_zh so no redundant ▣ is drawn.
STATES = {
    "DE1": ("巴登-符腾堡州", "联邦州", "斯图加特", 9.1829, 48.7758),
    "DE2": ("巴伐利亚州", "联邦州", "慕尼黑", 11.5820, 48.1351),
    "DE3": ("柏林", "州级市", None, 13.4050, 52.5200),
    "DE4": ("勃兰登堡州", "联邦州", "波茨坦", 13.0645, 52.3906),
    "DE5": ("不来梅", "州级市", None, 8.8017, 53.0793),
    "DE6": ("汉堡", "州级市", None, 9.9937, 53.5511),
    "DE7": ("黑森州", "联邦州", "威斯巴登", 8.2398, 50.0782),
    "DE8": ("梅克伦堡-前波美拉尼亚州", "联邦州", "什未林", 11.4012, 53.6355),
    "DE9": ("下萨克森州", "联邦州", "汉诺威", 9.7320, 52.3759),
    "DEA": ("北莱茵-威斯特法伦州", "联邦州", "杜塞尔多夫", 6.7735, 51.2277),
    "DEB": ("莱茵兰-普法尔茨州", "联邦州", "美因茨", 8.2473, 49.9929),
    "DEC": ("萨尔州", "联邦州", "萨尔布吕肯", 6.9969, 49.2402),
    "DED": ("萨克森州", "联邦州", "德累斯顿", 13.7373, 51.0504),
    "DEE": ("萨克森-安哈尔特州", "联邦州", "马格德堡", 11.6276, 52.1205),
    "DEF": ("石勒苏益格-荷尔斯泰因州", "联邦州", "基尔", 10.1228, 54.3233),
    "DEG": ("图林根州", "联邦州", "埃尔福特", 11.0299, 50.9848),
}

# Curated Chinese translations for major German cities & Kreise (exact & prefix matching)
PLACE_ZH = {
    "Berlin": "柏林", "Hamburg": "汉堡", "München": "慕尼黑", "Köln": "科隆",
    "Frankfurt am Main": "法兰克福", "Stuttgart": "斯图加特", "Düsseldorf": "杜塞尔多夫",
    "Leipzig": "莱比锡", "Dortmund": "多特蒙德", "Essen": "埃森", "Bremen": "不来梅",
    "Dresden": "德累斯顿", "Hannover": "汉诺威", "Nürnberg": "纽伦堡", "Duisburg": "杜伊斯堡",
    "Bochum": "波鸿", "Wuppertal": "伍珀塔尔", "Bielefeld": "比勒费尔德", "Bonn": "波恩",
    "Münster": "明斯特", "Mannheim": "曼海姆", "Karlsruhe": "卡尔斯鲁厄", "Augsburg": "奥格斯堡",
    "Wiesbaden": "威斯巴登", "Mönchengladbach": "门兴格拉德巴赫", "Gelsenkirchen": "盖尔森基兴",
    "Aachen": "亚琛", "Braunschweig": "布伦瑞克", "Kiel": "基尔", "Chemnitz": "开姆尼茨",
    "Halle (Saale)": "哈雷", "Magdeburg": "马格德堡", "Freiburg im Breisgau": "弗赖堡",
    "Krefeld": "克雷费尔德", "Mainz": "美因茨", "Lübeck": "吕贝克", "Erfurt": "埃尔福特",
    "Oberhausen": "奥伯豪森", "Rostock": "罗斯托克", "Kassel": "卡塞尔", "Hagen": "哈根",
    "Potsdam": "波茨坦", "Saarbrücken": "萨尔布吕肯", "Hamm": "哈姆", "Ludwigshafen am Rhein": "路德维希港",
    "Mülheim an der Ruhr": "鲁尔河畔米尔海姆", "Oldenburg": "奥尔登堡", "Osnabrück": "奥斯纳布吕克",
    "Leverkusen": "勒沃库森", "Solingen": "索林根", "Darmstadt": "达姆施塔特", "Heidelberg": "海德堡",
    "Herne": "黑尔讷", "Neuss": "诺伊斯", "Regensburg": "雷根斯堡", "Paderborn": "帕德博恩",
    "Ingolstadt": "因戈尔施塔特", "Offenbach am Main": "奥芬巴赫", "Fürth": "菲尔特",
    "Würzburg": "维尔茨堡", "Heilbronn": "海尔布隆", "Ulm": "乌尔姆", "Pforzheim": "普福尔茨海姆",
    "Wolfsburg": "沃尔夫斯堡", "Göttingen": "哥廷根", "Bottrop": "博特罗普", "Reutlingen": "罗伊特林根",
    "Erlangen": "埃尔朗根", "Bremerhaven": "不来梅哈芬", "Koblenz": "科布伦茨", "Remscheid": "雷姆沙伊德",
    "Trier": "特里尔", "Jena": "耶拿", "Salzgitter": "萨尔茨吉特", "Siegen": "锡根",
    "Cottbus": "科特布斯", "Schwerin": "什未林", "Gera": "格拉", "Flensburg": "弗伦斯堡",
    "Weimar": "魏玛", "Bamberg": "班贝格", "Bayreuth": "拜罗伊特", "Passau": "帕绍",
    "Konstanz": "康斯坦茨", "Tübingen": "蒂宾根", "Marburg": "马尔堡", "Gießen": "吉森",
    "Fulda": "富尔达", "Bamberg": "班贝格", "Worms": "沃尔姆斯", "Speyer": "施派尔",
    "Kaiserslautern": "凯撒斯劳滕", "Zwickau": "茨维考", "Görlitz": "格尔利茨",
    "Dessau-Roßlau": "德绍-罗斯劳", "Eisenach": "艾森纳赫", "Suhl": "苏尔",
    "Frankfurt (Oder)": "奥得河畔法兰克福", "Brandenburg an der Havel": "勃兰登堡",
    "Stralsund": "施特拉尔松德", "Greifswald": "格赖夫斯瓦尔德", "Neubrandenburg": "新勃兰登堡",
    "Lüneburg": "吕讷堡", "Celle": "策勒", "Hildesheim": "希尔德斯海姆", "Emden": "埃姆登",
    "Wilhelmshaven": "威廉港", "Delmenhorst": "代尔门霍斯特", "Neumünster": "新明斯特",
    "Baden-Baden": "巴登-巴登", "Schwäbisch Hall": "施韦比施哈尔", "Bodenseekreis": "博登湖县",
    "Schwarzwald-Baar-Kreis": "黑森林-巴尔县", "Breisgau-Hochschwarzwald": "布赖斯高-高黑森林县",
    "Rosenheim": "罗森海姆", "Landshut": "兰茨胡特", "Kempten (Allgäu)": "肯普滕",
    "Coburg": "科堡", "Hof": "霍夫", "Aschaffenburg": "阿沙芬堡", "Schweinfurt": "施韦因富特",
    "Memmingen": "梅明根", "Ansbach": "安斯巴赫", "Straubing": "施特劳宾", "Weiden i. d. OPf": "魏登",
    "Amberg": "安贝格", "Kaufbeuren": "考夫博伊伦", "Schwabach": "施瓦巴赫",
    "Pirmasens": "皮尔马森斯", "Zweibrücken": "茨魏布吕肯", "Landau in der Pfalz": "兰道",
    "Neustadt an der Weinstraße": "魏恩施特拉瑟河畔诺伊施塔特",
}

AIRPORT_LOCAL = {
    "FRA": ("法兰克福机场", "Flughafen Frankfurt am Main"),
    "MUC": ("慕尼黑机场", "Flughafen München"),
    "BER": ("柏林勃兰登堡机场", "Flughafen Berlin Brandenburg"),
    "DUS": ("杜塞尔多夫机场", "Flughafen Düsseldorf"),
    "HAM": ("汉堡机场", "Flughafen Hamburg"),
    "STR": ("斯图加特机场", "Flughafen Stuttgart"),
    "CGN": ("科隆/波恩机场", "Flughafen Köln/Bonn"),
    "HAJ": ("汉诺威机场", "Flughafen Hannover"),
    "NUE": ("纽伦堡机场", "Flughafen Nürnberg"),
    "LEJ": ("莱比锡/哈雷机场", "Flughafen Leipzig/Halle"),
    "BRE": ("不来梅机场", "Flughafen Bremen"),
    "DTM": ("多特蒙德机场", "Flughafen Dortmund"),
    "DRS": ("德累斯顿机场", "Flughafen Dresden"),
    "FMM": ("梅明根机场", "Flughafen Memmingen"),
    "FKB": ("卡尔斯鲁厄/巴登-巴登机场", "Flughafen Karlsruhe/Baden-Baden"),
    "HHN": ("法兰克福-哈恩机场", "Flughafen Frankfurt-Hahn"),
    "FMO": ("明斯特/奥斯纳布吕克机场", "Flughafen Münster/Osnabrück"),
    "PAD": ("帕德博恩/利普施塔特机场", "Flughafen Paderborn/Lippstadt"),
    "SCN": ("萨尔布吕肯机场", "Flughafen Saarbrücken"),
    "NRN": ("韦策机场", "Flughafen Weeze"),
    "FDH": ("腓特烈港机场", "Flughafen Friedrichshafen"),
    "ERF": ("埃尔福特-魏玛机场", "Flughafen Erfurt-Weimar"),
    "GWT": ("叙尔特岛机场", "Flughafen Sylt"),
    "RLG": ("罗斯托克-拉格机场", "Flughafen Rostock-Laage"),
    "KSF": ("卡塞尔机场", "Flughafen Kassel"),
}

# Major German ICE & intercity rail hubs: (id, zh, original, lon, lat, is_hub)
RAIL_STATIONS = [
    ("DE-BER", "柏林中央车站", "Berlin Hbf", 13.3694, 52.5251, True),
    ("DE-MUC", "慕尼黑中央车站", "München Hbf", 11.5583, 48.1402, True),
    ("DE-FRA", "法兰克福中央车站", "Frankfurt (Main) Hbf", 8.6638, 50.1071, True),
    ("DE-HAM", "汉堡中央车站", "Hamburg Hbf", 10.0069, 53.5530, True),
    ("DE-CGN", "科隆中央车站", "Köln Hbf", 6.9587, 50.9432, True),
    ("DE-STR", "斯图加特中央车站", "Stuttgart Hbf", 9.1816, 48.7840, True),
    ("DE-DUS", "杜塞尔多夫中央车站", "Düsseldorf Hbf", 6.7943, 51.2199, True),
    ("DE-HAJ", "汉诺威中央车站", "Hannover Hbf", 9.7410, 52.3768, True),
    ("DE-LEJ", "莱比锡中央车站", "Leipzig Hbf", 12.3821, 51.3455, True),
    ("DE-NUE", "纽伦堡中央车站", "Nürnberg Hbf", 11.0829, 49.4456, True),
    ("DE-DTM", "多特蒙德中央车站", "Dortmund Hbf", 7.4593, 51.5179, True),
    ("DE-ESS", "埃森中央车站", "Essen Hbf", 7.0148, 51.4514, True),
    ("DE-BRE", "不来梅中央车站", "Bremen Hbf", 8.8138, 53.0835, True),
    ("DE-DRS", "德累斯顿中央车站", "Dresden Hbf", 13.7320, 51.0406, True),
    ("DE-MHG", "曼海姆中央车站", "Mannheim Hbf", 8.4689, 49.4796, True),
    ("DE-KAE", "卡尔斯鲁厄中央车站", "Karlsruhe Hbf", 8.4022, 48.9935, True),
    ("DE-ERF", "埃尔福特中央车站", "Erfurt Hbf", 11.0385, 50.9726, True),
    ("DE-WUE", "维尔茨堡中央车站", "Würzburg Hbf", 9.9358, 49.8018, True),
    ("DE-KAS", "卡塞尔-威廉山站", "Kassel-Wilhelmshöhe", 9.4464, 51.3128, True),
    ("DE-FUL", "富尔达站", "Fulda", 9.6836, 50.5550, True),
    ("DE-AUG", "奥格斯堡中央车站", "Augsburg Hbf", 10.8856, 48.3654, True),
    ("DE-ULM", "乌尔姆中央车站", "Ulm Hbf", 9.9822, 48.3994, True),
    ("DE-FRB", "弗赖堡中央车站", "Freiburg (Breisgau) Hbf", 7.8414, 47.9977, True),
    ("DE-MAI", "美因茨中央车站", "Mainz Hbf", 8.2587, 50.0011, True),
    ("DE-AAC", "亚琛中央车站", "Aachen Hbf", 6.0915, 50.7678, True),
    ("DE-MSR", "明斯特中央车站", "Münster (Westf) Hbf", 7.6357, 51.9566, True),
    ("DE-BIE", "比勒费尔德中央车站", "Bielefeld Hbf", 8.5327, 52.0293, False),
    ("DE-BRA", "布伦瑞克中央车站", "Braunschweig Hbf", 10.5402, 52.2521, False),
    ("DE-MAG", "马格德堡中央车站", "Magdeburg Hbf", 11.6267, 52.1304, False),
    ("DE-HAL", "哈雷中央车站", "Halle (Saale) Hbf", 11.9870, 51.4775, True),
    ("DE-KIE", "基尔中央车站", "Kiel Hbf", 10.1319, 54.3150, False),
    ("DE-LUB", "吕贝克中央车站", "Lübeck Hbf", 10.6700, 53.8676, False),
    ("DE-ROS", "罗斯托克中央车站", "Rostock Hbf", 12.1311, 54.0783, False),
    ("DE-SBK", "萨尔布吕肯中央车站", "Saarbrücken Hbf", 6.9910, 49.2411, False),
    ("DE-KOB", "科布伦茨中央车站", "Koblenz Hbf", 7.5886, 50.3510, False),
    ("DE-REG", "雷根斯堡中央车站", "Regensburg Hbf", 12.0996, 49.0117, False),
    ("DE-ING", "因戈尔施塔特中央车站", "Ingolstadt Hbf", 11.4374, 48.7445, False),
    ("DE-GOT", "哥廷根站", "Göttingen", 9.9261, 51.5368, True),
]

# Major German ICE high-speed rail corridors (ordered station IDs)
ICE_CORRIDORS = [
    ("ICE-KRM", "科隆—莱茵/美因高速铁路", "Schnellfahrstrecke Köln–Rhein/Main", ["DE-CGN", "DE-FRA"]),
    ("ICE-HW", "汉诺威—维尔茨堡高速铁路", "Schnellfahrstrecke Hannover–Würzburg", ["DE-HAJ", "DE-GOT", "DE-KAS", "DE-FUL", "DE-WUE"]),
    ("ICE-VDE8", "柏林—埃尔福特—纽伦堡—慕尼黑高速铁路", "VDE 8 Berlin–Erfurt–Nürnberg–München", ["DE-BER", "DE-HAL", "DE-ERF", "DE-NUE", "DE-ING", "DE-MUC"]),
    ("ICE-HB", "汉堡—柏林高速铁路", "Schnellfahrstrecke Hamburg–Berlin", ["DE-HAM", "DE-BER"]),
    ("ICE-HBE", "汉诺威—柏林高速铁路", "Schnellfahrstrecke Hannover–Berlin", ["DE-HAJ", "DE-BER"]),
    ("ICE-MS", "曼海姆—斯图加特—乌尔姆—慕尼黑高速铁路", "Schnellfahrstrecke Mannheim–Stuttgart–München", ["DE-FRA", "DE-MHG", "DE-STR", "DE-ULM", "DE-AUG", "DE-MUC"]),
    ("ICE-RH", "曼海姆—卡尔斯鲁厄—弗赖堡莱茵河谷高铁", "Rheintalbahn Mannheim–Karlsruhe–Freiburg", ["DE-MHG", "DE-KAE", "DE-FRB"]),
    ("ICE-NW", "纽伦堡—维尔茨堡—法兰克福高铁", "ICE-Korridor Nürnberg–Würzburg–Frankfurt", ["DE-NUE", "DE-WUE", "DE-FRA"]),
    ("ICE-NRW", "科隆—杜塞尔多夫—埃森—多特蒙德高铁", "ICE-Korridor Köln–Ruhrgebiet", ["DE-AAC", "DE-CGN", "DE-DUS", "DE-ESS", "DE-DTM"]),
    ("ICE-HH", "汉堡—汉诺威高铁", "ICE-Korridor Hamburg–Hannover", ["DE-HAM", "DE-HAJ"]),
]

# 55 major German universities (all 11 Excellence Universities, all TU9, U15, and state flagships)
# (id, zh, original, lon, lat, city_zh, city_orig, tags, url)
UNIVERSITIES = [
    ("tum", "慕尼黑工业大学", "Technische Universität München", 11.5677, 48.1497, "慕尼黑", "München", ["excellence", "tu9", "public"], "https://www.tum.de/"),
    ("lmu", "慕尼黑大学", "Ludwig-Maximilians-Universität München", 11.5802, 48.1508, "慕尼黑", "München", ["excellence", "public"], "https://www.lmu.de/"),
    ("heidelberg", "海德堡大学", "Ruprecht-Karls-Universität Heidelberg", 8.7064, 49.4104, "海德堡", "Heidelberg", ["excellence", "public"], "https://www.uni-heidelberg.de/"),
    ("rwth", "亚琛工业大学", "RWTH Aachen", 6.0780, 50.7780, "亚琛", "Aachen", ["excellence", "tu9", "public"], "https://www.rwth-aachen.de/"),
    ("hu-berlin", "柏林洪堡大学", "Humboldt-Universität zu Berlin", 13.3935, 52.5186, "柏林", "Berlin", ["excellence", "public"], "https://www.hu-berlin.de/"),
    ("fu-berlin", "柏林自由大学", "Freie Universität Berlin", 13.2906, 52.4531, "柏林", "Berlin", ["excellence", "public"], "https://www.fu-berlin.de/"),
    ("tu-berlin", "柏林工业大学", "Technische Universität Berlin", 13.3269, 52.5125, "柏林", "Berlin", ["excellence", "tu9", "public"], "https://www.tu.berlin/"),
    ("kit", "卡尔斯鲁厄理工学院", "Karlsruher Institut für Technologie", 8.4170, 49.0119, "卡尔斯鲁厄", "Karlsruhe", ["excellence", "tu9", "public"], "https://www.kit.edu/"),
    ("tu-dresden", "德累斯顿工业大学", "Technische Universität Dresden", 13.7267, 51.0281, "德累斯顿", "Dresden", ["excellence", "tu9", "public"], "https://tu-dresden.de/"),
    ("bonn", "波恩大学", "Rheinische Friedrich-Wilhelms-Universität Bonn", 7.1023, 50.7339, "波恩", "Bonn", ["excellence", "public"], "https://www.uni-bonn.de/"),
    ("tuebingen", "蒂宾根大学", "Eberhard Karls Universität Tübingen", 9.0585, 48.5245, "蒂宾根", "Tübingen", ["excellence", "public"], "https://uni-tuebingen.de/"),
    ("konstanz", "康斯坦茨大学", "Universität Konstanz", 9.1880, 47.6894, "康斯坦茨", "Konstanz", ["excellence", "public"], "https://www.uni-konstanz.de/"),
    ("hamburg", "汉堡大学", "Universität Hamburg", 9.9840, 53.5668, "汉堡", "Hamburg", ["excellence", "public"], "https://www.uni-hamburg.de/"),
    ("tu-stuttgart", "斯图加特大学", "Universität Stuttgart", 9.1714, 48.7815, "斯图加特", "Stuttgart", ["tu9", "public"], "https://www.uni-stuttgart.de/"),
    ("tu-darmstadt", "达姆施塔特工业大学", "Technische Universität Darmstadt", 8.6565, 49.8749, "达姆施塔特", "Darmstadt", ["tu9", "public"], "https://www.tu-darmstadt.de/"),
    ("tu-braunschweig", "布伦瑞克工业大学", "Technische Universität Braunschweig", 10.5290, 52.2734, "布伦瑞克", "Braunschweig", ["tu9", "public"], "https://www.tu-braunschweig.de/"),
    ("luh", "汉诺威莱布尼茨大学", "Leibniz Universität Hannover", 9.7176, 52.3822, "汉诺威", "Hannover", ["tu9", "public"], "https://www.uni-hannover.de/"),
    ("koeln", "科隆大学", "Universität zu Köln", 6.9286, 50.9281, "科隆", "Köln", ["public"], "https://www.uni-koeln.de/"),
    ("frankfurt", "法兰克福大学", "Goethe-Universität Frankfurt am Main", 8.6675, 50.1277, "法兰克福", "Frankfurt am Main", ["public"], "https://www.uni-frankfurt.de/"),
    ("goettingen", "哥廷根大学", "Georg-August-Universität Göttingen", 9.9355, 51.5413, "哥廷根", "Göttingen", ["public"], "https://www.uni-goettingen.de/"),
    ("freiburg", "弗赖堡大学", "Albert-Ludwigs-Universität Freiburg", 7.8471, 47.9942, "弗赖堡", "Freiburg im Breisgau", ["public"], "https://uni-freiburg.de/"),
    ("muenster", "明斯特大学", "Universität Münster", 7.6131, 51.9636, "明斯特", "Münster", ["public"], "https://www.uni-muenster.de/"),
    ("leipzig", "莱比锡大学", "Universität Leipzig", 12.3787, 51.3387, "莱比锡", "Leipzig", ["public"], "https://www.uni-leipzig.de/"),
    ("fau", "埃尔朗根-纽伦堡大学", "Friedrich-Alexander-Universität Erlangen-Nürnberg", 11.0046, 49.5980, "埃尔朗根", "Erlangen", ["public"], "https://www.fau.de/"),
    ("wuerzburg", "维尔茨堡大学", "Julius-Maximilians-Universität Würzburg", 9.9350, 49.7879, "维尔茨堡", "Würzburg", ["public"], "https://www.uni-wuerzburg.de/"),
    ("mainz", "美因茨大学", "Johannes Gutenberg-Universität Mainz", 8.2414, 49.9929, "美因茨", "Mainz", ["public"], "https://www.uni-mainz.de/"),
    ("rub", "波鸿鲁尔大学", "Ruhr-Universität Bochum", 7.2610, 51.4440, "波鸿", "Bochum", ["public"], "https://www.ruhr-uni-bochum.de/"),
    ("kiel", "基尔大学", "Christian-Albrechts-Universität zu Kiel", 10.1225, 54.3388, "基尔", "Kiel", ["public"], "https://www.uni-kiel.de/"),
    ("rostock", "罗斯托克大学", "Universität Rostock", 12.1333, 54.0882, "罗斯托克", "Rostock", ["public"], "https://www.uni-rostock.de/"),
    ("greifswald", "格赖夫斯瓦尔德大学", "Universität Greifswald", 13.3746, 54.0950, "格赖夫斯瓦尔德", "Greifswald", ["public"], "https://www.uni-greifswald.de/"),
    ("jena", "耶拿大学", "Friedrich-Schiller-Universität Jena", 11.5892, 50.9293, "耶拿", "Jena", ["public"], "https://www.uni-jena.de/"),
    ("bremen", "不来梅大学", "Universität Bremen", 8.8520, 53.1070, "不来梅", "Bremen", ["public"], "https://www.uni-bremen.de/"),
    ("saarland", "萨尔大学", "Universität des Saarlandes", 7.0405, 49.2547, "萨尔布吕肯", "Saarbrücken", ["public"], "https://www.uni-saarland.de/"),
    ("potsdam", "波茨坦大学", "Universität Potsdam", 13.0119, 52.4009, "波茨坦", "Potsdam", ["public"], "https://www.uni-potsdam.de/"),
    ("magdeburg", "马格德堡大学", "Otto-von-Guericke-Universität Magdeburg", 11.6455, 52.1394, "马格德堡", "Magdeburg", ["public"], "https://www.ovgu.de/"),
    ("halle", "哈雷-维滕贝格大学", "Martin-Luther-Universität Halle-Wittenberg", 11.9690, 51.4863, "哈雷", "Halle (Saale)", ["public"], "https://www.uni-halle.de/"),
    ("mannheim", "曼海姆大学", "Universität Mannheim", 8.4622, 49.4832, "曼海姆", "Mannheim", ["public"], "https://www.uni-mannheim.de/"),
    ("ulm", "乌尔姆大学", "Universität Ulm", 9.9562, 48.4227, "乌尔姆", "Ulm", ["public"], "https://www.uni-ulm.de/"),
    ("regensburg", "雷根斯堡大学", "Universität Regensburg", 12.0942, 48.9985, "雷根斯堡", "Regensburg", ["public"], "https://www.uni-regensburg.de/"),
    ("augsburg", "奥格斯堡大学", "Universität Augsburg", 10.8980, 48.3340, "奥格斯堡", "Augsburg", ["public"], "https://www.uni-augsburg.de/"),
    ("bayreuth", "拜罗伊特大学", "Universität Bayreuth", 11.5858, 49.9288, "拜罗伊特", "Bayreuth", ["public"], "https://www.uni-bayreuth.de/"),
    ("passau", "帕绍大学", "Universität Passau", 13.4533, 48.5680, "帕绍", "Passau", ["public"], "https://www.uni-passau.de/"),
    ("marburg", "马尔堡大学", "Philipps-Universität Marburg", 8.7740, 50.8105, "马尔堡", "Marburg", ["public"], "https://www.uni-marburg.de/"),
    ("giessen", "吉森大学", "Justus-Liebig-Universität Gießen", 8.6742, 50.5806, "吉森", "Gießen", ["public"], "https://www.uni-giessen.de/"),
    ("kassel", "卡塞尔大学", "Universität Kassel", 9.5076, 51.3228, "卡塞尔", "Kassel", ["public"], "https://www.uni-kassel.de/"),
    ("duesseldorf", "杜塞尔多夫大学", "Heinrich-Heine-Universität Düsseldorf", 6.7942, 51.1904, "杜塞尔多夫", "Düsseldorf", ["public"], "https://www.hhu.de/"),
    ("tu-dortmund", "多特蒙德工业大学", "Technische Universität Dortmund", 7.4126, 51.4926, "多特蒙德", "Dortmund", ["public"], "https://www.tu-dortmund.de/"),
    ("ude", "杜伊斯堡-埃森大学", "Universität Duisburg-Essen", 7.0056, 51.4633, "埃森", "Essen", ["public"], "https://www.uni-due.de/"),
    ("bielefeld", "比勒费尔德大学", "Universität Bielefeld", 8.4932, 52.0375, "比勒费尔德", "Bielefeld", ["public"], "https://www.uni-bielefeld.de/"),
    ("paderborn", "帕德博恩大学", "Universität Paderborn", 8.7711, 51.7069, "帕德博恩", "Paderborn", ["public"], "https://www.uni-paderborn.de/"),
    ("oldenburg", "奥尔登堡大学", "Carl von Ossietzky Universität Oldenburg", 8.1818, 53.1477, "奥尔登堡", "Oldenburg", ["public"], "https://uol.de/"),
    ("osnabrueck", "奥斯纳布吕克大学", "Universität Osnabrück", 8.0434, 52.2715, "奥斯纳布吕克", "Osnabrück", ["public"], "https://www.uni-osnabrueck.de/"),
    ("trier", "特里尔大学", "Universität Trier", 6.6873, 49.7463, "特里尔", "Trier", ["public"], "https://www.uni-trier.de/"),
    ("erfurt", "埃尔福特大学", "Universität Erfurt", 11.0110, 50.9906, "埃尔福特", "Erfurt", ["public"], "https://www.uni-erfurt.de/"),
    ("tu-chemnitz", "开姆尼茨工业大学", "Technische Universität Chemnitz", 12.9278, 50.8396, "开姆尼茨", "Chemnitz", ["public"], "https://www.tu-chemnitz.de/"),
    ("whu", "WHU 奥托贝森管理学院", "WHU – Otto Beisheim School of Management", 7.6143, 50.3991, "法伦达尔", "Vallendar", ["private"], "https://www.whu.edu/"),
    ("fsfm", "法兰克福金融管理学院", "Frankfurt School of Finance & Management", 8.6836, 50.1304, "法兰克福", "Frankfurt am Main", ["private"], "https://www.frankfurt-school.de/"),
    ("hertie", "赫蒂行政学院", "Hertie School", 13.3895, 52.5125, "柏林", "Berlin", ["private"], "https://www.hertie-school.org/"),
]


def translate_kreis(raw_name):
    """Translate a German Kreis / kreisfreie Stadt name into concise Chinese."""
    clean = re.sub(r",\s*(Kreisfreie Stadt|Landkreis|Stadtkreis|Kreis|Hansestadt|Wissenschaftsstadt|Universitätsstadt)$", "", raw_name).strip()
    is_city = bool(re.search(r"Kreisfreie Stadt|Stadtkreis|Hansestadt", raw_name)) or clean in ("Berlin", "Hamburg", "Bremen")
    is_kreis = bool(re.search(r"Landkreis|Kreis$", raw_name))
    if clean in PLACE_ZH:
        base = PLACE_ZH[clean]
        if is_kreis and not base.endswith(("县", "州", "区")):
            return base + "县"
        return base
    # Try matching first token before space/comma/hyphen
    for k, v in PLACE_ZH.items():
        if clean.startswith(k + " ") or clean.startswith(k + "-"):
            return v + ("县" if is_kreis else "")
    return clean  # Keep official German name cleanly if rural Kreis without canonical Chinese exonym


def parse_eurostat(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    geo = d["dimension"]["geo"]["category"]["index"]
    time_idx = d["dimension"]["time"]["category"]["index"]
    times = sorted(time_idx.items(), key=lambda kv: kv[1], reverse=True)
    n_time = len(times)
    vals = d["value"]
    out = {}
    for code, g_i in geo.items():
        if not code.startswith("DE"):
            continue
        for t_label, t_i in times:
            v = vals.get(str(g_i * n_time + t_i))
            if v is not None:
                out[code] = (v, int(t_label))
                break
    return out


def pack_area(geometry):
    return packed_polygon(make_valid(transform(project, geometry)))


def build_admin_and_stats(cache):
    nuts = json.loads((cache / "nuts_2021.geojson").read_text(encoding="utf-8"))
    gdp = parse_eurostat(cache / "eurostat_gdp.json")
    pop = parse_eurostat(cache / "eurostat_pop.json")

    provinces, counties = [], []
    statistics, county_geoms, state_geoms = {}, {}, {}

    for feat in nuts["features"]:
        props = feat["properties"]
        if props["CNTR_CODE"] != "DE":
            continue
        lvl = props["LEVL_CODE"]
        code = props["NUTS_ID"]
        orig = props["NUTS_NAME"]
        geom = make_valid(shape(feat["geometry"]))
        if lvl == 1 and code in STATES:
            zh, kind, cap_zh, cap_lon, cap_lat = STATES[code]
            rec = dict(id=code, code=code, n=zh, original=orig, nation=code, p=None, type=kind, **pack_area(geom))
            if cap_zh:
                cx, cy = project(cap_lon, cap_lat)
                rec["capital"] = [cap_zh, round(cx, 3), round(cy, 3)]
            if code == "DE4":
                # Keep Brandenburg label clear of ★ Berlin at national overview zoom
                bx, by = project(13.85, 51.90)
                rec["x"], rec["y"] = round(bx, 3), round(by, 3)
            provinces.append(rec)
            state_geoms[code] = geom
            g_val, g_yr = gdp.get(code, (None, None))
            p_val, p_yr = pop.get(code, (None, None))
            statistics[code] = [
                round(g_val / 100, 3) if g_val is not None else None,
                round(p_val / 10000, 4) if p_val is not None else None,
                g_yr, p_yr,
            ]
        elif lvl == 3:
            parent = code[:3]
            if parent not in STATES:
                continue
            zh = translate_kreis(orig)
            kind = "非县辖市" if re.search(r"Kreisfreie Stadt|Stadtkreis|Hansestadt", orig) or orig in ("Berlin", "Hamburg", "Bremen") else "县"
            rec = dict(id=code, code=code, n=zh, original=orig, nation=parent, p=parent, type=kind, **pack_area(geom))
            counties.append(rec)
            county_geoms[code] = geom
            g_val, g_yr = gdp.get(code, (None, None))
            p_val, p_yr = pop.get(code, (None, None))
            statistics[code] = [
                round(g_val / 100, 3) if g_val is not None else None,
                round(p_val / 10000, 4) if p_val is not None else None,
                g_yr, p_yr,
            ]

    provinces.sort(key=lambda r: r["id"])
    counties.sort(key=lambda r: r["id"])
    de_union = unary_union(list(state_geoms.values()))
    return {"province": provinces, "city": [], "county": counties}, statistics, county_geoms, de_union


def build_universities(admin, county_geoms):
    ids = [r["id"] for r in admin["county"]]
    geoms = [county_geoms[i] for i in ids]
    tree = STRtree(geoms)
    schools = []
    for uid, zh, orig, lon, lat, city_zh, city_orig, tags, url in UNIVERSITIES:
        pt = Point(lon, lat)
        hits = tree.query(pt, predicate="covered_by")
        cid = ids[hits[0]] if len(hits) else min(ids, key=lambda k: county_geoms[k].distance(pt))
        schools.append(dict(
            id=uid, name=zh, original=orig, tags=tags,
            placements={cid: [["院校", url], [city_zh, "", city_orig]]},
        ))
    return {"schools": schools}


def build_airports(transport_cache):
    catalog = {row["iata"]: row for row in json.loads((transport_cache / "airports.json").read_text(encoding="utf-8"))["airports"]}
    local = {code for code, row in catalog.items() if row["country"] == "DE" and code in AIRPORT_LOCAL}
    route_data = json.loads((transport_cache / "airportmiles-routes.json").read_text(encoding="utf-8"))
    connections = defaultdict(set)
    for row in route_data["routes"]:
        a, b = row["from"], row["to"]
        if a in catalog and b in catalog and row.get("passengers"):
            if a in local:
                connections[a].add(b)
            if b in local:
                connections[b].add(a)

    # Reuse existing Chinese airport translations across us/uk/jp/fr/cn
    names_by_code = {}
    for country in ("fr", "us", "uk", "jp", ""):
        p = ROOT / "dist/data" / (f"{country}/airports.json" if country else "airports.json")
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            labels = {**data.get("foreign", {}), **{r[0]: r[1] for r in data.get("airports", [])}}
            names_by_code.update({c: lbl for c, lbl in labels.items() if re.search(r"[\u3400-\u9fff]", lbl) and not re.search(r"[A-Za-z]", lbl)})

    external = sorted(set().union(*connections.values()) - local) if connections else []
    classes = {"large": "hub", "medium": "major", "small": "regional"}
    result = []
    for code in sorted(local):
        row = catalog[code]
        zh, orig = AIRPORT_LOCAL[code]
        result.append([code, zh, classes.get(row.get("size"), "regional"), row["longitude"], row["latitude"], None, orig])
    return dict(
        date=route_data["generated"],
        airports=result,
        routes={c: sorted(v) for c, v in connections.items()},
        foreign={c: names_by_code.get(c) or catalog[c]["name"] for c in external},
        foreignEn={c: catalog[c]["name"] for c in external},
        sources={c: AIR_SOURCE for c in connections},
    )


def build_roads(cache, de_union):
    buf = de_union.buffer(0.08)
    by_route = defaultdict(lambda: {"kind": "national", "segs": []})
    with ZipFile(cache / "ne_10m_roads.zip") as zf:
        sf = shapefile.Reader(
            shp=zf.open("ne_10m_roads.shp"),
            dbf=zf.open("ne_10m_roads.dbf"),
            shx=zf.open("ne_10m_roads.shx"),
        )
        fields = [f[0] for f in sf.fields[1:]]
        for sr in sf.iterShapeRecords():
            attrs = dict(zip(fields, sr.record))
            if attrs.get("sov_a3") != "DEU" and attrs.get("adm0_a3") != "DEU":
                geom = shape(sr.shape.__geo_interface__)
                if not geom.intersects(buf):
                    continue
            else:
                geom = shape(sr.shape.__geo_interface__)
            clipped = geom.intersection(de_union.buffer(0.02))
            if clipped.is_empty:
                continue
            rtype = str(attrs.get("type") or "")
            name = str(attrs.get("name") or "").strip()
            is_exp = "Major Highway" in rtype or "Beltway" in rtype or bool(re.match(r"^A\s*\d+", name))
            kind = "expressway" if is_exp else "national"
            rid = re.sub(r"\s+", "", name) if name else f"{'A' if is_exp else 'B'}-{attrs.get('fid', len(by_route))}"
            entry = by_route[rid]
            if is_exp:
                entry["kind"] = "expressway"
            entry["segs"].append(transform(project, clipped))

    roads = []
    for rid, info in sorted(by_route.items()):
        bounds, path = packed_lines(info["segs"], 0.05)
        if not path:
            continue
        label = (f"德国 {rid} 高速公路" if info["kind"] == "expressway" else f"德国 {rid} 联邦公路")
        roads.append([rid, label, info["kind"], bounds, path])
    return {"roads": roads, "source": ROAD_SOURCE}


def build_railways(cache, de_union):
    stations = [
        dict(id=sid, n=zh, original=orig, x=round(project(lon, lat)[0], 3), y=round(project(lon, lat)[1], 3),
             passenger=True, hub=is_hub, source=RAIL_SOURCE)
        for sid, zh, orig, lon, lat, is_hub in RAIL_STATIONS
    ]
    st_by_id = {s["id"]: (s["x"], s["y"]) for s in stations}

    lines = []
    # 1. Curated ICE high-speed rail trunk corridors
    for cid, zh, orig, stop_ids in ICE_CORRIDORS:
        coords = [st_by_id[i] for i in stop_ids if i in st_by_id]
        if len(coords) < 2:
            continue
        seg = LineString(coords)
        bounds, path = packed_lines([seg], 0.01)
        lines.append(dict(id=cid, n=zh, original=orig, kind="passenger", b=bounds, d=path, stops=stop_ids, source=RAIL_SOURCE))

    # 2. Conventional DB rail network from Natural Earth 10m railroads
    buf = de_union.buffer(0.05)
    conv_segs = []
    with ZipFile(cache / "ne_10m_railroads.zip") as zf:
        sf = shapefile.Reader(
            shp=zf.open("ne_10m_railroads.shp"),
            dbf=zf.open("ne_10m_railroads.dbf"),
            shx=zf.open("ne_10m_railroads.shx"),
        )
        for idx, sr in enumerate(sf.iterShapeRecords()):
            geom = shape(sr.shape.__geo_interface__)
            if not geom.intersects(buf):
                continue
            clipped = geom.intersection(de_union.buffer(0.02))
            if clipped.is_empty:
                continue
            conv_segs.append(transform(project, clipped))

    # Group conventional segments into regional chunks for fast canvas rendering
    chunk_size = 40
    for c_i in range(0, len(conv_segs), chunk_size):
        chunk = conv_segs[c_i:c_i + chunk_size]
        bounds, path = packed_lines(chunk, 0.05)
        if not path:
            continue
        lines.append(dict(
            id=f"DB-{c_i // chunk_size + 1:02d}",
            n=f"德国联邦铁路干线网 #{c_i // chunk_size + 1}",
            original=f"DB Bahnnetz #{c_i // chunk_size + 1}",
            kind="mixed", b=bounds, d=path, stops=[], source=RAIL_SOURCE,
        ))
    return {"lines": lines, "stations": stations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, default=Path(gettempdir()) / "shanhe-de", nargs="?")
    parser.add_argument("--transport-cache", type=Path, default=Path(gettempdir()) / "shanhe-transport")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/data/de")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    admin, statistics, county_geoms, de_union = build_admin_and_stats(args.cache)
    dump(args.output / "admin-boundaries.json", admin)
    dump(args.output / "statistics.json", statistics)
    print(f"Admin: {len(admin['province'])} Bundesländer, {len(admin['county'])} Kreise", flush=True)

    unis = build_universities(admin, county_geoms)
    dump(args.output / "universities.json", unis)
    print(f"Universities: {len(unis['schools'])}", flush=True)

    air = build_airports(args.transport_cache)
    dump(args.output / "airports.json", air)
    print(f"Airports: {len(air['airports'])}, Routes: {sum(len(v) for v in air['routes'].values())}", flush=True)

    rds = build_roads(args.cache, de_union)
    dump(args.output / "roads.json", rds)
    print(f"Roads: {len(rds['roads'])}", flush=True)

    rails = build_railways(args.cache, de_union)
    dump(args.output / "railways.json", rails)
    print(f"Railways: {len(rails['lines'])} lines, {len(rails['stations'])} stations", flush=True)


if __name__ == "__main__":
    main()
