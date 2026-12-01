# 山河舆图 · Shanhe Atlas 项目总览与开发维护规范

> 本文档用于总结「山河舆图（Shanhe Atlas）」的整体架构、已完成内容、制图与交互规则、本地开发环境及避坑指南，方便在新对话窗口中无缝继续开发与维护。

---

## 1. 项目定位与基础架构

- **项目名称**：山河舆图 · Shanhe Atlas（CK3 羊皮纸/古典舆图风格的交互式多国分层地理与历史图集）
- **本地仓库路径**：`d:\OneDrive - HKUST (Guangzhou)\Project\ck3_style_countries_map_gmn\shanhe-atlas-github`
- **GitHub 远端**：`https://github.com/yellow0311/ck3style_country_map.git`（原 `ck3style_CHN_map.git` 自动重定向）
- **在线部署**：通过 `.github/workflows/pages.yml` 自动将 `dist/` 发布至 GitHub Pages（**所有静态数据文件含历史朝代 `dist/data/<era>/` 必须纳入 Git 追踪**）
- **技术栈**：纯静态原生 HTML5 Canvas + ES6 JS（零前端构建步骤，直接运行 `dist/index.html`）+ Python 3.11 GIS 离线数据管线（`scripts/*.py`）

### 目录结构速查
```text
shanhe-atlas-github/
├── CHANGELOG.md                # 每次推送至 GitHub 必须同步更新的中文更新日志
├── PROJECT_GUIDE.md            # 本文档（项目总览与维护规则）
├── .github/workflows/pages.yml # GitHub Pages 自动部署流程
├── scripts/                    # Python 离线制图、拓扑、海岸线、地形与治所管线
│   ├── prepare_<era>.py        # 各历史朝代独立数据构建脚本（14 个）
│   ├── prepare_<country>*.py   # 中/法/日/英/美现代行政、交通、地形、专题脚本
│   ├── song_1208_topology.py   # 共享拓扑分区（partition / _absorb_enclaves / build_topology / update_polygon）
│   ├── song_1208_coast.py      # 精细现代海岸线对齐（coast_reference / _clean_land）
│   ├── song_1208_reference.py  # CCTS 投影换算（OVERVIEW_FRAME / to_pixels / from_pixels）
│   ├── recenter_labels.py      # 全朝代多边形标注 polylabel 视觉居中
│   ├── tag_pref_seats.py       # 县级治所视图 ◎ 郡国/府州治所首县批量打标
│   ├── add_prov_capitals.py    # 州治/道治/路治/省治 ▣ 坐标批量写入
│   ├── fix_china_detailed.py   # 现代中国 WGS-84 精细分片补洞与去重叠
│   └── fix_china_seams.py      # 现代中国底图由下级精确合并重建（去重影/去裂隙）
└── dist/                       # 完整前端静态站点（直接发布至 GitHub Pages）
    ├── index.html              # 主页面（修改 JS 后需同步递增 ?v= 版本号清缓存）
    ├── style.css               # 羊皮纸古典主题样式与图例样式
    ├── country.js              # 5 国配置（atlasCountries）与 14 个历史朝代注册表（atlasPeriods）
    ├── atlas.js                # 核心 Canvas 渲染引擎、四级下钻、治所符号与图例逻辑
    ├── themes.js               # 图层配置与历史山川地名（terrainNames）
    ├── terrain.js              # 高程晕渲（overview.hgt.gz）与水系（water.json）渲染
    ├── china-boundaries.js     # 现代中国高倍缩放 WGS-84 分省精细边界加载器
    ├── search.js / locale.js / transport.js / railways.js / universities.js / parks.js
    ├── notes.html              # 中文图志手记（含全部 14 个历史朝代的数据来源说明与返回链接白名单）
    └── data/                   # 全部静态矢量、统计与地形数据
        ├── admin-boundaries.json       # 现代中国基础底图
        ├── china-boundaries/*.json     # 现代中国分省 WGS-84 精细边界
        ├── fr/ jp/ uk/ us/             # 法国、日本、英国、美国数据
        └── <era>/                      # 14 个历史朝代数据目录（admin-boundaries.json + terrain/）
```

---

## 2. 已完成的地图内容清单

### 2.1 现代六国专题图集
- **中国（`cn`）**：省 / 地 / 县三级行政疆域（含 WGS-84 精细分省边界）、山川地势、人文地理、饮食风物、GDP、常住人口、民族自治、大学分布、铁路网络、民航机场、公路网络。
- **德国（`de`）、法国（`fr`）、日本（`jp`）、英国（`uk`）、美国（`us`）**：多级行政疆域、山川地势、统计（GDP/常住人口）与交通/大学专题（德国含 16 联邦州 + 401 县与非县辖市、Eurostat 统计、58 所重点高校、ICE/DB 铁路、25 座机场、724 条公路与 `▣ 州府` 标示），均支持中/外双语切换。

### 2.2 中国历史朝代图集（共 14 个核心时期，按年代自动排序）

所有历史朝代均配备**行政疆域 + 高程山川地势（`overview.hgt.gz`）+ 精简层级水系（`water.json`）**，并对照谭其骧《中国历史地图集》、中研院 CCTS 6/7 级配准图层与 CHGIS V6 构建：

| 时代 ID | 显示名称 | 基准年份 | 层级结构（`levels`） | 顶层单元 / 政权特点 | 构建脚本 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `qin-210bc` | 秦朝 前210 | 前 210 年 | 郡级 → 县级治所（二级制） | 内史 + 48 郡 + 西南夷 6 部（55 单元），都 `★ 咸阳` | `prepare_qin_210bc.py` |
| `whan-7bc` | 西汉 前7 | 前 7 年 | 州级 → 郡国 → 县级治所 | 司隶部 + 13 刺史部（含朔方、交趾）+ 西域都护府（15 单元），都 `★ 长安` | `prepare_whan_7bc.py` |
| `han-140` | 东汉 140 | 140 年 | 州级 → 郡国 → 县级治所 | 司隶 + 12 州 + 西域长史府（14 单元），都 `★ 洛阳` | `prepare_han_140.py` |
| `sanguo-262` | 三国时期 262 | 262 年 | 政权 → 州级 → 郡国 → 县级治所 | 魏（洛阳）、蜀汉（成都）、吴（建业），共 17 州 | `prepare_sanguo_262.py` |
| `jin-281` | 西晋 281 | 281 年 | 州级 → 郡国 → 县级治所 | 19 州 + 西域长史府（20 单元），都 `★ 洛阳` | `prepare_jin_281.py` |
| `dongjin-382` | 东晋十六国 382 | 382 年 | 政权与诸部 → 州级 → 郡级 → 县级治所 | 前秦（长安，17 州）、东晋（建康，8 州）详绘 + 吐谷浑/西域/高车契丹轮廓 | `prepare_dongjin_382.py` |
| `qiwei-497` | 南北朝时期 497 | 497 年 | 政权与诸部 → 州级 → 郡级 → 县级治所 | 北魏（洛阳，47 州镇）、南齐（建康，20 州）详绘 + 柔然/吐谷浑/西域/东北轮廓 | `prepare_qiwei_497.py` |
| `sui-612` | 隋朝 612 | 612 年 | 郡级 → 县级治所（二级制） | 191 郡/辖区，都 `★ 大兴` | `prepare_sui_612.py` |
| `tang-741` | 唐朝 741 | 741 年 | 道级 → 府州 → 县级治所 | 开元十五道 + 安西/北庭都护府（17 单元），都 `★ 长安` | `prepare_tang_741.py` |
| `song-1111` | 北宋 1111 | 1111 年 | 政权 → 路道 → 府州 → 县级治所 | 北宋、辽、西夏、大理、吐蕃、喀喇汗等 9 政权（宋路按转运使路） | `prepare_song_1111.py` |
| `song-1208` | 南宋 1208 | 1208 年 | 政权 → 路 → 府州 → 县级治所 | 南宋、金、西夏、大理、西辽、蒙古等政权（宋路按转运使路） | `prepare_song_1208.py` |
| `yuan-1330` | 元朝 1330 | 1330 年 | 省区 → 路府州 → 县级治所 | 中书省 + 10 行省 + 宣政院，都 `★ 大都` | `prepare_yuan_1330.py` |
| `ming-1582` | 明朝 1582 | 1582 年 | 省区 → 府州卫 → 县级治所 | 两京十三布政使司 + 奴儿干/乌思藏等，都 `★ 顺天府` | `prepare_ming_1582.py` |
| `qing-1820` | 清朝 1820 | 1820 年 | 省区 → 府州厅 → 县级治所 | 内地十八省 + 东北/蒙古/新疆/西藏将军办事大臣辖区，都 `★ 京师` | `prepare_qing_1820.py` |

---

## 3. 核心制图与交互规则（开发铁律）

以下规则是前序多轮打磨沉淀下来的统一规范，后续新增朝代或修改功能时**必须严格遵守**：

### 3.1 四级治所图标与交互规范（全时期统一）
1. **`★` 国家首都 / 政权都城**：朱红色五角星，始终优先显示；若某省/州治所与都城重合（如洛阳、长安、建康、北京），**保留 `★`，不重复叠绘 `▣`**。
2. **`▣` 省会 / 州治 / 道治 / 路治 / 省治 / 刺史部治**：
   - 样式：深棕墨色双层方框（外框 `#594230`、浅羊皮纸底 `#f4ebd6`、内实心块 `#594230`），地名文字采用常规墨色 `#403728`（**不得用红色**）。
   - 左侧图例使用与画布一致的矢量 SVG 图标，按朝代动态显示标签（`刺史部治 / 州治 / 道治 / 路道治所 / 路治 / 省治 / 省会／首府`；秦/隋二级制无此项）。
   - **定位口径区分**：
     - **一级治所为二级政区（三级制）**的时期（**现代中国、唐、北宋、南宋、元、明、清**）：点进一级区划时，`▣` 标在对应二级政区（地级市/府/州/路）多边形的**几何/视觉中心**，而非细碎的三级县区坐标。
     - **一级治所为三级县级**的时期（**西汉、东汉、三国、西晋、东晋十六国、南北朝**）：`▣` 标在精确的**县级治所坐标**。
     - **宋代路治口径**：北宋与南宋全部路治**统一采用转运使司治所**（不混用提刑司/安抚司）。
   - **下钻淡化与直辖市规则**：
     - 点进省会或倒数第二级政区（`focusedCity` 激活）后，`▣` 图标与文字自动**淡化至 `alpha = 0.28`**，且**不占用 `occupied` 碰撞盒**，避免遮挡下级区县。
     - 现代中国四个**直辖市（京津沪渝）及港澳特区**点进后不额外叠加 `▣` 标记。
3. **`◎` 郡国 / 府州治所首县**：在 `县级治所` 视图下，对作为上级郡/府/州治所的首县写入 `prefSeat: true` 与 `seatOf: "<上级名>"`，以经典同心双圆 `◎` 绘制并赋予高标注优先级。
4. **`●` 普通县及同级治所**：小圆点标示。

### 3.2 标注居中与层级按钮规范
- **面状多边形标注居中**：所有面状政区（省、州、郡、府）的 `(x, y)` 必须落在多边形最大内切圆视觉中心（`polylabel`，`song_1208_topology.py` 的 `update_polygon` 已默认采用），仅在明确避让都城星标（如 `司隶`/`司州`/`内史`/`魏`/`前秦`）时手动微调。
- **底部层级按钮简洁命名**：中层按钮统一精简（如 `郡国`、`府州`、`路府州`、`府州卫`、`府州厅`），不带冗长的「及治所」「等」后缀。
- **公元前年份显示**：`country.js` 中用负数表示公元前年份（如 `year: -210`、`year: -7`），`atlas.js` 会自动按时间排序并格式化为「秦朝 前210」「西汉 前7」。
- **多政权并立时期的详略原则**：中原/核心政权（如魏蜀吴、前秦东晋、北魏南齐、宋辽金夏）详绘至州/路、郡/府、县级；周边草原、西域、青藏、东北诸部（如柔然、吐谷浑、西域诸国、东北诸部）绘出完整疆域轮廓并标注主要汗廷、城邑与部族即可。

### 3.3 GIS 几何、拓扑与防坑铁律
1. **严禁使用纯点 Voronoi 切分州界**：
   - 从 CCTS 瓦片提取带水系的州/郡界时，必须使用 **`orange | grey | water`（橙界 + 灰界 + 蓝水）** 联合作为封闭屏障，防止沿长江/黄河/洞庭湖/鄱阳湖的政区串通漏水。
   - 跨河被拆成多个连通片的政区（如南齐郢州、南豫州、济州等），通过多个内部 `seed_points` 合并归属。
   - 若某政权在 CCTS 上无内部灰界（如 382 年前秦），应借用相邻时期真实曲线历史州界（如西晋 281 + 北魏 497）裁切拼合，绝不退回直线 Voronoi。
2. **禁止像素锯齿与平行双线重影**：
   - 栅格转矢量一律调用 `prepare_sanguo_262.py` 中的 `smooth_raster_coverage`（`node(union_all(boundaries))` + `polygonize` + `coverage_simplify` + 二阶 Chaikin 平滑），确保 `coverage_is_valid` 恒为真。
   - Zoom-7 郡界提取前须对 `land` 外扩 40px（`outer_pad`），再在投影空间内用 `partition(parent, cands, complete=True)` + `_absorb_enclaves` 做单线共边严密剖分，彻底杜绝外缘双线包边。
   - 海岸线精修 `coastal_band` 西界须限制在 **`108.15°E`（北仑河口以东）** 且与 `modern.buffer(.35)` 求交，防止在越南北部湾或朝鲜半岛切出垂直断崖。
3. **`nation` 字段必设**：历史 JSON 中每一条 `province`、`route`、`city`、`county` 记录都**必须写入正确的 `nation`（顶层 `province.id`）**，否则 `atlas.js` 的 `isFocused()` 无法识别，点进某州后「县级治所」按钮会变灰失效。
4. **现代中国边界防重影**：
   - 高倍缩放加载 `dist/data/china-boundaries/*.json`（WGS-84），低倍加载 `dist/data/admin-boundaries.json`。两套边界必须同源（由 `fix_china_detailed.py` + `fix_china_seams.py` 维护），且重建省级多边形时须调用 `_strip_seam_holes(min_hole_area=2.0)` 消除省级总览下的微米级内部缝隙线。
   - 每次修改几何数据后，务必同步递增 `dist/country.js` 中对应项的 `geometryVersion`（以及若改了 JS，递增 `dist/index.html` 的 `?v=` 查询参数）以清除浏览器缓存。

---

## 4. 本地开发环境与数据资源

### 4.1 Python 3.11 GIS 运行环境（Windows PowerShell）
系统 PATH 默认 `python` 为 3.14（不含 GIS 轮子），运行任何 `scripts/*.py` 均需使用 uv 管理的 **Python 3.11** 与已缓存的依赖目录：
```powershell
$py = "$env:APPDATA\uv\python\cpython-3.11.15-windows-x86_64-none\python.exe"
$pilDir = (Get-ChildItem "$env:LOCALAPPDATA\uv\cache\archive-v0" -Directory | Where-Object { Test-Path "$($_.FullName)\PIL" } | Select-Object -First 1 -ExpandProperty FullName)
$env:PYTHONPATH = "$pilDir;$env:TEMP\shanhe-atlas-town-deps;$env:TEMP\shanhe-qing-1820\deps;$env:TEMP\shanhe-ming-1582\image-deps;$env:TEMP\shanhe-atlas-terrain-deps;shanhe-atlas-github\scripts"
```
> 注：Windows PowerShell 5.1 不支持 `&&`，串行命令请使用 `; if ($LASTEXITCODE -eq 0) { ... }`；内联多行 Python 建议用 `@'...'@ | & $py -`。

### 4.2 本地数据缓存路径
- **《中国历史地图集》PDF 全套（第 1–8 册）**：`D:\Yellow\Books\中国历史地图集\`
- **CHGIS V6 矢量与点位压缩包**：`%TEMP%\shanhe-ming-1582\`（`dataverse-2966510.zip`、`dataverse-2970286.zip`、`county-points.zip`）
- **CHGIS V4 水系表**：`%TEMP%\shanhe-qing-1820\`
- **Mapzen DEM 高程瓦片缓存**：`%TEMP%\shanhe-atlas-elevation\`
- **中研院 CCTS 历史配准瓦片缓存**（全部 14 个图层已下载缓存于 `%TEMP%`）：
  `shanhe-qin-210bc` (`bc0210`)、`shanhe-whan-7bc` (`bc0007`)、`shanhe-han-140` (`ad0140`)、`shanhe-sanguo-262` (`ad0262`)、`shanhe-jin-281` (`ad0281`)、`shanhe-dongjin-382` (`ad0382`)、`shanhe-qiwei-497` (`ad0497`)、`shanhe-sui-612` (`ad0612`)、`shanhe-tang-741` (`ad0741`)、`shanhe-song-1111` (`ad1111`)、`shanhe-song-1208` (`ad1208`)。

### 4.3 本地预览与 GitHub 推送规范
1. **本地预览**：启动本地静态服务后先让用户预览确认，**确认无误再推送 GitHub**：
   ```powershell
   python -m http.server 8799 --bind 127.0.0.1 --directory shanhe-atlas-github\dist
   ```
   访问 `http://127.0.0.1:8799/?history=<era>` 或 `&view=terrain`。
2. **推送前 Checklist**：
   - 更新 `shanhe-atlas-github/CHANGELOG.md` 顶部记录。
   - 检查 `dist/country.js` 的 `geometryVersion` 与 `dist/index.html` 的 `?v=` 已递增。
   - 检查 `dist/notes.html` 已补充资料说明且返回链接白名单数组包含新 `era` ID。
   - 提交并推送（遇到大体积二进制地形文件触发 `curl 55` 断连时，使用 HTTP/1.1 与大缓冲）：
     ```powershell
     git -C shanhe-atlas-github -c http.version=HTTP/1.1 -c http.postBuffer=524288000 push origin main
     ```
   - 推送完成后关闭本地 `8799` 预览进程。

---

## 5. 后续扩展方向参考

当前中国历史主线已完整覆盖**秦（前 210）至清（1820）全部 14 个核心时期 + 现代中国**，后续开启新对话时可按需扩展：
1. **先秦图组**（第一册：春秋、战国等时期，需结合第一册 PDF 配准与诸侯国/城邑资料重建）。
2. **细分历史切片**（如五代十国、十六国 409 年十国并立、南明/清初、民国时期等）。
3. **历史专题图层扩展**（如历代运河/丝绸之路/长城/重要战役、历代人口密度热力图、更多外国历史地图等）。
4. **前端体验打磨**（移动端适配、跨朝代同地点古今地名对照、时间轴滑动切换等）。

> **新对话快捷起手提示**：在新窗口中直接告知 AI「请先阅读 `shanhe-atlas-github/PROJECT_GUIDE.md`，遵循其中的制图规则和开发环境继续……」，即可立刻进入高效开发状态。
